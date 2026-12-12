"""Antes de migrar, crear bases o correr pruebas: ¿la base, la caché, la cola y el correo apuntan a algo de usar y tirar?

Lee los ajustes YA CARGADOS (no el texto de los ficheros), saca el host y el puerto de cada servicio y para si alguno no
es local y desechable. Es la lección del `cache.clear()` que vació un Redis real: un servicio en 127.0.0.1 también
puede ser el de verdad, así que «local» no basta:
  - cada puerto local tiene que estar DECLARADO como desechable (--desechable);
  - si un contenedor publica ese puerto, su nombre va SIEMPRE en la declaración
    (--desechable 127.0.0.1:5470=mi_proyecto_db) y tiene que coincidir con el de docker ps; un contenedor
    PROTEGIDO (los de producción de tu máquina: CONTENEDORES_PROTEGIDOS, el fichero ~/.claude/contenedores_protegidos.txt
    o --no-desechable) NUNCA se acepta, aunque se declare;
  - sin docker (no está o no responde) no se sabe quién publica un puerto: una declaración no vale (3, o 4 con
    =nombre);
  - un host que esté en el fichero hosts se juzga por su dirección (un «db.invalid» en hosts no es una dirección muerta).
Comprueba además que la base de las pruebas es del mismo motor que la de producción (P2) y que las migraciones no están
apagadas en los ajustes de prueba.

Se ejecuta con el Python del entorno del PROYECTO (importa sus ajustes), desde el directorio donde corren sus pruebas
(algunos ajustes leen un .env relativo al directorio actual) y con las mismas variables (--entorno):

  python comprobar_servicios.py --marco django  --ajustes settings_prueba          [opciones]
  python comprobar_servicios.py --marco flask   --app paquete:create_app --config ajustes_prueba.ConfigPrueba
  python comprobar_servicios.py --marco flask   --config paquete.config.TestingConfig   (solo la clase, sin crear la app)
  python comprobar_servicios.py --marco fastapi --ajustes app.core.config:settings

Esta comprobación es el PRIMER FILTRO. La de verdad la repite servicios_pytest.py dentro de la sesión de pytest, con
el conftest ya cargado (linea_base.py y pruebas_proyecto.py --correr la cargan solas).

Opciones:
  --entorno <fichero>         variables (líneas «export A=b», como entorno.sh) que se ponen ANTES de importar nada
  --ruta <carpeta>            añade la carpeta a sys.path (repetible)
  --desechable 127.0.0.1:5470[=contenedor]   servicio local de usar y tirar (repetible; vale «5470» o «host:puerto»)
  --no-desechable <patrón>    nombres de contenedor que nunca son de usar y tirar (repetible; se suman a los
                              protegidos de CONTENEDORES_PROTEGIDOS y de CONTENEDORES_PROTEGIDOS_FICHERO, que por
                              defecto es ~/.claude/contenedores_protegidos.txt; en el repositorio, ninguno)
  --carpeta-desechable <dir>  donde pueden vivir ficheros SQLite y cachés en disco (repetible; la carpeta de trabajo)
  --motor-produccion postgresql|mysql|sqlite|oracle   el motor de la base de producción (P2). Sin él: código 3
  --tope 120                  segundos para cargar los ajustes; si se pasa, código 4
  --salida servicios.json
  --autoprueba                casos que deben pasar y casos que deben parar, sin proyecto (0 bien, 4 la herramienta falla)

Qué lee: los ajustes de primer nivel y, en profundidad (hasta 5 niveles), los dicts, listas, modelos de pydantic y
objetos con __dict__ que cuelgan de ellos; cualquier valor cuyo str() lleve «://» (también RedisDsn, AmqpDsn, AnyUrl…)
y los pares *_HOST/*_SERVER + *_PORT.
Veredictos por servicio:
  bien:  «en memoria», «apagado», «dirección muerta» (un host .invalid; 0.0.0.0:9 SOLO en Windows, donde conectar a
         0.0.0.0 falla con WinError 10049; en Linux 0.0.0.0 llega al propio equipo, y 0.0.0.0 con otro puerto se juzga
         como local en los dos), «desechable»
         (declarado), «fichero en la carpeta de trabajo»;
  PARAR: «local SIN DECLARAR», «local REAL» (un contenedor protegido o que no es de la prueba, aunque se
         declare), «externo», «fichero fuera de la carpeta de trabajo»;
  aviso (no para): el SMTP de Django (su ejecutor de pruebas lo cambia por locmem); un servicio que no es base, caché,
         cola ni correo y es EXTERNO (lo corta corte_red.py en las pruebas). Si es «otros» LOCAL y hay algo escuchando
         en ese puerto (un contenedor o un proceso), PARA: corte_red no corta 127.0.0.1.
No consulta el DNS: un nombre que no sea localhost cuenta como externo. Ninguna clave sale en claro: se enmascaran el
usuario y la contraseña de las URL y los parámetros key, token, secret, password, api_key, dsn, sig y auth.

Códigos de salida: 0 todo local y desechable, mismo motor; 1 hay que parar (un servicio real o externo, otro motor,
migraciones apagadas); 2 uso incorrecto; 3 algo sin leer (sin base en los ajustes, motor de producción sin declarar;
manda sobre el 1); 4 los ajustes no cargan o pasan del tope.
"""
import argparse
import fnmatch
import hashlib
import importlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

VERSION = "1.1"
for _f in (sys.stdout, sys.stderr):
    try:
        _f.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

LOCALES = {"localhost"}
PUERTO_DEFECTO = {"postgresql": 5432, "mysql": 3306, "redis": 6379, "rediss": 6379, "memcached": 11211,
                  "amqp": 5672, "amqps": 5671, "smtp": 25, "mongodb": 27017, "oracle": 1521, "kafka": 9092,
                  "http": 80, "https": 443}
BIEN = {"en memoria", "apagado", "dirección muerta", "desechable", "fichero en la carpeta de trabajo",
        "origen aceptado (la app no se conecta)"}
# orígenes que la app ACEPTA (de dónde le llegan peticiones), nunca destinos a los que se conecte: se listan, no paran
# Lista CERRADA de nombres exactos (Django, django-cors-headers, Flask-CORS, la plantilla FastAPI). En los tres
# proyectos del banco solo aparecen CSRF_TRUSTED_ORIGINS y ALLOWED_HOSTS (en la aplicación Django). Y solo con valores que tienen
# forma de origen: http(s)://host[:puerto] sin ruta (o un host suelto, que no lleva «://» y no se juzga). Todo lo demás
# (CORS_ORIGIN_UPSTREAM_URL, un redis:// en CSRF_TRUSTED_ORIGINS, una ruta) se juzga como cualquier servicio.
ORIGENES = {"CSRF_TRUSTED_ORIGINS", "CORS_ALLOWED_ORIGINS", "CORS_ORIGIN_WHITELIST", "CORS_ORIGINS",
            "CORS_ALLOWED_ORIGIN_REGEXES", "ALLOWED_HOSTS", "BACKEND_CORS_ORIGINS"}
FORMA_ORIGEN = re.compile(r"^https?://[^/\s?#]+/?$", re.I)


def es_origen(raiz, valor):
    """¿Es un origen aceptado? El nombre de la raíz está en la lista cerrada y el valor (o cada trozo de un texto
    separado por comas, como BACKEND_CORS_ORIGINS="http://a,http://b") tiene forma de origen."""
    if raiz.upper() not in ORIGENES:
        return False
    trozos = [x.strip() for x in str(valor).split(",") if x.strip()]
    return bool(trozos) and all(FORMA_ORIGEN.match(x) for x in trozos)
PARAR = {"local SIN DECLARAR", "local REAL", "externo", "fichero fuera de la carpeta de trabajo"}
# Contenedores que NUNCA son de usar y tirar, aunque se declaren: los de producción de TU máquina. En el repositorio la
# lista va VACÍA; cada cual pone los suyos fuera del repositorio (ver contenedores_protegidos() y el README).
LISTA_NEGRA = []
FICHERO_PROTEGIDOS_DEFECTO = ("~", ".claude", "contenedores_protegidos.txt")
# nombre de contenedor de Docker ([a-zA-Z0-9][a-zA-Z0-9_.-]*) con los comodines de fnmatch (* ? [ ] !)
NOMBRE_PROTEGIDO = re.compile(r"[a-zA-Z0-9*?\[][a-zA-Z0-9_.*?\[\]!-]*\Z", re.ASCII)


def contenedores_protegidos():
    """(patrones, error). Los patrones (fnmatch) de los contenedores protegidos de esta máquina, sumando:
    - CONTENEDORES_PROTEGIDOS: patrones separados por comas (p. ej. "pg_produccion,redis_*");
    - el fichero CONTENEDORES_PROTEGIDOS_FICHERO, o si no se declara ~/.claude/contenedores_protegidos.txt: un patrón
      por línea, «#» para comentarios.
    Un fichero DECLARADO que no se puede leer no cuenta como «lista vacía»: devuelve el error y la comprobación sale con
    3 (sin leer). El fichero por defecto, si no existe, no es un error: la lista queda como la den la variable y
    --no-desechable."""
    def limpio(texto):                       # sin BOM, espacios, tabuladores ni CR (ficheros de Windows)
        return texto.replace("\ufeff", "").strip()
    patrones = [limpio(p) for p in os.environ.get("CONTENEDORES_PROTEGIDOS", "").split(",") if limpio(p)]
    declarado = os.environ.get("CONTENEDORES_PROTEGIDOS_FICHERO")
    try:
        fichero = Path(declarado).expanduser() if declarado else Path(*FICHERO_PROTEGIDOS_DEFECTO).expanduser()
    except RuntimeError:                     # sin carpeta personal: solo cuenta lo declarado
        fichero = None
    if fichero is not None and (declarado or fichero.is_file()):
        try:
            for linea in fichero.read_text(encoding="utf-8-sig").splitlines():
                linea = limpio(linea.split("#", 1)[0])
                if linea:
                    patrones.append(linea)
        except (OSError, UnicodeDecodeError) as e:
            return patrones, (f"no puedo leer la lista de contenedores protegidos {fichero} "
                              f"(CONTENEDORES_PROTEGIDOS_FICHERO): {type(e).__name__}")
    # un nombre que no puede ser de Docker (un espacio de ancho cero, un NUL de un fichero UTF-16 sin BOM, comillas)
    # no protege nada aunque parezca bien escrito: 3 con el motivo, nunca una lista que no protege
    malos = [p for p in patrones if not NOMBRE_PROTEGIDO.match(p)]
    if malos:
        return patrones, ("nombres de contenedor protegido que no son nombres de Docker "
                          "([a-zA-Z0-9][a-zA-Z0-9_.-]*, con * ? [ ] como comodines): "
                          + ", ".join(ascii(p) for p in malos[:5]) + " (¿un carácter invisible o un fichero en UTF-16?)")
    return patrones, None
PROFUNDIDAD = 5
SENSIBLES = r"key|token|secret|passw(?:or)?d?|pass|api_?key|apikey|dsn|sig|signature|auth|access_token|credential"


def motor_de(texto):
    t = (texto or "").lower()
    for clave, motor in (("postgis", "postgresql"), ("postgres", "postgresql"), ("psycopg", "postgresql"),
                         ("mysql", "mysql"), ("mariadb", "mysql"), ("sqlite", "sqlite"), ("oracle", "oracle"),
                         ("mssql", "mssql"), ("sqlserver", "mssql"), ("mongodb", "mongodb")):
        if clave in t:
            return motor
    return None


def sin_secreto(texto):
    """Sin claves: usuario y contraseña de una URL (aunque solo haya usuario: en Sentry el usuario ES la clave) y los
    valores de los parámetros sensibles de la consulta. Sirve para cualquier texto, no solo para URL."""
    texto = str(texto)
    # usuario y contraseña: hasta el ÚLTIMO «@» del bloque (una contraseña con «@», «:» o «/» sin codificar)
    texto = re.sub(r"(://)[^\s\"'<>]*@", r"\1***@", texto)
    # parámetros sensibles en la consulta, en el fragmento («#token=…») o tras «;»
    texto = re.sub(rf"([?&;#](?:[\w.-]*?)(?:{SENSIBLES})[\w.-]*=)[^&#;\s\"']*", r"\1***", texto, flags=re.I)
    # pares «"password": "…"» (JSON o repr de un dict) dentro de cualquier texto
    texto = re.sub(rf"([\"'][\w.-]*?(?:{SENSIBLES})[\w.-]*[\"']\s*:\s*[\"'])[^\"']*", r"\1***", texto, flags=re.I)
    # el valor que pydantic copia en sus errores de validación
    texto = re.sub(r"(input_value=)('[^']*'|\"[^\"]*\"|[^,\s\]]+)", r"\1***", texto)
    return texto


def _num(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


# --- de la configuración a una lista de servicios
def servicio(categoria, clave, **k):
    e = {"categoria": categoria, "clave": clave}
    e.update({a: b for a, b in k.items() if b is not None})
    if "valor" in e:
        e["valor"] = sin_secreto(e["valor"])
    return e


def de_url(categoria, clave, url):
    url = str(url)
    esquema = url.split("://", 1)[0].lower() if "://" in url else ""
    if esquema in ("memory", "cache+memory", "locmem", "dummy", "rpc") or url.startswith("memory"):
        return servicio(categoria, clave, valor=url, memoria=True)
    if esquema.startswith("sqlite") or url.startswith("sqlite"):
        resto = url.split(":///", 1)[1] if ":///" in url else ""
        resto = resto.split("?", 1)[0]
        if resto in ("", ":memory:") or "mode=memory" in url:
            return servicio(categoria, clave, valor=url, memoria=True, motor="sqlite")
        return servicio(categoria, clave, valor=url, fichero=resto, motor="sqlite")
    try:
        p = urllib.parse.urlsplit(url)
        host, puerto = p.hostname, p.port
    except ValueError:
        # no se entiende: no se enseña nada después de «://» (podría ser una contraseña con caracteres sin codificar)
        return servicio(categoria, clave, valor=url.split("://", 1)[0] + "://***", sin_leer="URL que no se entiende")
    base_esquema = esquema.split("+")[0]
    if esquema.startswith(("unix", "redis+socket")) or (host is None and p.path.startswith("/") and "socket" in url):
        return servicio(categoria, clave, valor=url, host="(socket local)", motor=motor_de(esquema))
    return servicio(categoria, clave, valor=url, host=host or "localhost",
                    puerto=puerto or PUERTO_DEFECTO.get(motor_de(base_esquema) or base_esquema),
                    motor=motor_de(base_esquema) if categoria == "base" else None)


CATEGORIA_CLAVE = [
    ("otros", re.compile(r"SENTRY")),                                # SENTRY_DSN no es una base de datos
    ("base", re.compile(r"(^|_)(DATABASE|SQLALCHEMY|POSTGRES|MYSQL|MONGO|DB)(_|$)|(DATABASE|DB|PG|SQL)\w*DSN$|_DB_URL")),
    ("caché", re.compile(r"REDIS|CACHE|MEMCACHE")),
    ("cola", re.compile(r"CELERY|BROKER|AMQP|RABBIT|KAFKA|(^|_)RQ_|QUEUE")),
    ("correo", re.compile(r"SMTP|MAIL_?SERVER|MAIL_HOST|EMAIL_HOST")),
    ("otros", re.compile(r"_(URL|URI|HOST|SERVER|ENDPOINT|DSN)$|^(URL|URI|HOST|SERVER|ENDPOINT|DSN)$")),
]
NO_SERVICIO = re.compile(r"^(STATIC|MEDIA|LOGIN|LOGOUT|FRONTEND|ROOT|BASE|SITE|SERVER_NAME|APPLICATION_ROOT|"
                         r"PREFERRED_URL|SESSION_COOKIE|CSRF|CORS|ALLOWED|SOCIAL|OAUTH_.*REDIRECT|.*_PATH$|"
                         r".*_DIR$|.*_ROOT$|.*_FOLDER$|.*_REDIRECT_URL$|.*TEMPLATE.*|.*CALLBACK.*|LOGGING.*)")


def categoria_de(clave):
    if NO_SERVICIO.match(clave) and not re.search(r"DATABASE|REDIS|BROKER|SMTP|MAIL", clave):
        return None
    for cat, rx in CATEGORIA_CLAVE:
        if rx.search(clave):
            return cat
    return None


_HOJAS = (str, bytes, bytearray, int, float, bool, type(None))


def _hijos(valor):
    """Lo que cuelga de un valor compuesto: dicts, listas, modelos de pydantic, dataclasses y objetos con __dict__."""
    if isinstance(valor, dict):
        return list(valor.items())
    if isinstance(valor, (list, tuple, set, frozenset)):
        return list(enumerate(valor))
    if hasattr(valor, "model_dump") and callable(valor.model_dump):          # pydantic v2
        try:
            return list(valor.model_dump().items())
        except Exception:  # noqa: BLE001
            pass
    if hasattr(valor, "__dataclass_fields__"):
        return [(k, getattr(valor, k, None)) for k in valor.__dataclass_fields__]
    if hasattr(valor, "__dict__") and not isinstance(valor, type) and not callable(valor) \
            and type(valor).__module__ not in ("builtins",) and not type(valor).__name__.endswith("Module"):
        return [(k, v) for k, v in vars(valor).items() if not k.startswith("_")]
    return []


def _es_url(valor):
    if isinstance(valor, (bytes, bytearray, int, float, bool)) or valor is None:
        return False
    if isinstance(valor, (dict, list, tuple, set)):
        return False
    try:
        return "://" in str(valor)
    except Exception:  # noqa: BLE001
        return False


def aplanar(cfg, prefijo="", cat_padre=None, prof=0, vistos=None, out=None):
    """[(ruta, clave_en_mayúsculas, categoría, valor, hermanos)] de todo lo que cuelga de cfg, hasta PROFUNDIDAD.
    La categoría se hereda del padre si la clave no dice nada («cache.url» → caché)."""
    out = [] if out is None else out
    vistos = set() if vistos is None else vistos
    if id(cfg) in vistos or prof > PROFUNDIDAD:
        return out
    vistos.add(id(cfg))
    pares = cfg.items() if isinstance(cfg, dict) else _hijos(cfg)
    hermanos = {str(k).upper(): v for k, v in pares}
    for k, v in (cfg.items() if isinstance(cfg, dict) else _hijos(cfg)):
        ruta = f"{prefijo}.{k}" if prefijo else str(k)
        mayus = re.sub(r"[^A-Z0-9]+", "_", ruta.upper()).strip("_")
        propia = categoria_de(str(k).upper()) or categoria_de(mayus)
        cat = propia if propia not in (None, "otros") else (cat_padre or propia)   # «cache.url» → caché
        if isinstance(v, _HOJAS) or _es_url(v):
            out.append((ruta, str(k).upper(), cat, v, hermanos))
        elif prof < PROFUNDIDAD:
            aplanar(v, ruta, cat, prof + 1, vistos, out)
    return out


def genericos(cfg, ya):
    """Cualquier valor (en cualquier nivel) con «://», y los pares HOST/SERVER + PORT."""
    out = []
    for ruta, clave, cat, valor, hermanos in aplanar(cfg):
        raiz_clave = ruta.split(".")[0]
        if raiz_clave in ya or ruta in ya or valor in (None, "", False):
            continue
        if _es_url(valor) and es_origen(raiz_clave, valor):
            # CSRF_TRUSTED_ORIGINS, CORS_ALLOWED_ORIGINS…: la app acepta peticiones DE ahí, no se conecta; se lista
            out.append(servicio("otros", ruta, valor=str(valor), origen=True))
            continue
        excluida = cat is None and (NO_SERVICIO.match(clave) or NO_SERVICIO.match(raiz_clave.upper()))
        if excluida and not _es_url(valor):
            continue                         # un nombre de carpeta, un prefijo de ruta…: no son servicios
        # una clave «de la app» (FRONTEND_HOST, STATIC_URL…) que lleva «://» se juzga como «otros», nunca en silencio:
        # local con algo escuchando, para; externa, aviso
        if _es_url(valor):
            out.append(de_url(cat or "otros", ruta, str(valor)))
        elif cat and isinstance(valor, str) and re.search(r"(HOST|SERVER|HOSTNAME)$", clave) and not clave.endswith("_NAME"):
            raiz = re.sub(r"(HOSTNAME|HOST|SERVER)$", "", clave)
            puerto = next((_num(hermanos[k]) for k in (raiz + "PORT",) if k in hermanos), None)
            if puerto is None and cat == "base":
                puerto = PUERTO_DEFECTO["postgresql"] if re.search(r"POSTGRES|PG|DB", clave) else None
            out.append(servicio(cat, ruta, valor=valor, host=valor, puerto=puerto))
    return out


def extraer_django(s):
    """s: django.conf.settings (o un objeto con los mismos atributos)."""
    out, ya, notas = [], set(), {}
    for alias, db in (getattr(s, "DATABASES", {}) or {}).items():
        motor = motor_de(db.get("ENGINE", ""))
        prueba = (db.get("TEST") or {}).get("NAME")
        if motor == "sqlite":
            nombre = prueba or ""
            if not prueba or nombre == ":memory:" or "mode=memory" in str(nombre):
                out.append(servicio("base", f"DATABASES[{alias!r}]", valor="sqlite (las pruebas de Django la crean en "
                                    "memoria)", memoria=True, motor="sqlite"))
            else:
                out.append(servicio("base", f"DATABASES[{alias!r}]", valor=str(nombre), fichero=str(nombre),
                                    motor="sqlite"))
        else:
            out.append(servicio("base", f"DATABASES[{alias!r}]", valor=f"{db.get('ENGINE')} {db.get('NAME')}",
                                host=db.get("HOST") or "localhost",
                                puerto=_num(db.get("PORT")) or PUERTO_DEFECTO.get(motor), motor=motor,
                                base_de_pruebas=prueba or f"test_{db.get('NAME')}"))
    ya.update({"DATABASES"})
    for alias, c in (getattr(s, "CACHES", {}) or {}).items():
        backend = c.get("BACKEND", "")
        clave = f"CACHES[{alias!r}]"
        if re.search(r"locmem|dummy", backend, re.I):
            out.append(servicio("caché", clave, valor=backend, memoria=True))
        elif "filebased" in backend.lower():
            out.append(servicio("caché", clave, valor=backend, fichero=str(c.get("LOCATION"))))
        elif "db.DatabaseCache" in backend:
            out.append(servicio("caché", clave, valor=backend + " (en la base de datos)", memoria=True))
        else:
            sitios = c.get("LOCATION") or ""
            for sitio in (sitios if isinstance(sitios, (list, tuple)) else str(sitios).split(";")):
                sitio = str(sitio).strip()
                if not sitio:
                    continue
                if "://" not in sitio:
                    esquema = "memcached" if "memcache" in backend.lower() else "redis"
                    sitio = f"{esquema}://{sitio}"
                out.append(de_url("caché", clave, sitio))
    ya.add("CACHES")
    for clave in ("CELERY_BROKER_URL", "BROKER_URL", "CELERY_RESULT_BACKEND", "CELERY_BROKER"):
        v = getattr(s, clave, None)
        if v:
            out.append(de_url("cola", clave, v))
        ya.add(clave)
    if getattr(s, "CELERY_TASK_ALWAYS_EAGER", False) or getattr(s, "CELERY_ALWAYS_EAGER", False):
        notas["cola"] = "CELERY_TASK_ALWAYS_EAGER = True: las tareas corren en el mismo proceso"
    capas = getattr(s, "CHANNEL_LAYERS", None) or {}
    for alias, c in capas.items():
        if "InMemory" in c.get("BACKEND", ""):
            out.append(servicio("cola", f"CHANNEL_LAYERS[{alias!r}]", valor=c.get("BACKEND"), memoria=True))
        else:
            for h in (c.get("CONFIG") or {}).get("hosts", []):
                out.append(de_url("cola", f"CHANNEL_LAYERS[{alias!r}]", h if isinstance(h, str) and "://" in h else
                                  f"redis://{h[0]}:{h[1]}" if isinstance(h, (list, tuple)) else f"redis://{h}"))
    ya.add("CHANNEL_LAYERS")
    backend = getattr(s, "EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
    if "smtp" in backend.lower():
        e = servicio("correo", "EMAIL_BACKEND + EMAIL_HOST", valor=backend, host=getattr(s, "EMAIL_HOST", "localhost"),
                     puerto=_num(getattr(s, "EMAIL_PORT", 25)),
                     nota="el ejecutor de pruebas de Django y pytest-django lo cambian por locmem durante las pruebas; "
                          "el servidor de la preparación sí lo usaría")
        e["solo_servidor"] = True
        out.append(e)
    else:
        out.append(servicio("correo", "EMAIL_BACKEND", valor=backend, memoria=True))
    ya.update({"EMAIL_BACKEND", "EMAIL_HOST", "EMAIL_PORT"})
    cfg = {k: getattr(s, k) for k in dir(s) if k.isupper()}
    out += genericos(cfg, ya)
    mig = getattr(s, "MIGRATION_MODULES", None)
    apagadas = None
    if mig:
        try:
            if isinstance(mig, dict):
                apagadas = sorted(k for k, v in mig.items() if v is None) or None
            elif mig["__cualquiera__"] is None:
                apagadas = ["todas (MIGRATION_MODULES devuelve None para cualquier app)"]
        except Exception:  # noqa: BLE001
            pass
    return out, notas, apagadas


def extraer_flask(cfg):
    out, ya, notas = [], set(), {}
    for clave in ("SQLALCHEMY_DATABASE_URI", "DATABASE_URL"):
        if cfg.get(clave):
            out.append(de_url("base", clave, cfg[clave]))
        ya.add(clave)
    for nombre, url in (cfg.get("SQLALCHEMY_BINDS") or {}).items():
        url = url.get("url") if isinstance(url, dict) else url
        out.append(de_url("base", f"SQLALCHEMY_BINDS[{nombre!r}]", url))
    ya.add("SQLALCHEMY_BINDS")
    tipo = str(cfg.get("CACHE_TYPE") or "")
    if tipo:
        if re.search(r"simple|null", tipo, re.I):
            out.append(servicio("caché", "CACHE_TYPE", valor=tipo, memoria=True))
        elif re.search(r"filesystem", tipo, re.I):
            out.append(servicio("caché", "CACHE_TYPE", valor=tipo, fichero=str(cfg.get("CACHE_DIR"))))
        elif re.search(r"redis", tipo, re.I):
            url = cfg.get("CACHE_REDIS_URL") or (f"redis://{cfg.get('CACHE_REDIS_HOST') or 'localhost'}:"
                                                 f"{cfg.get('CACHE_REDIS_PORT') or 6379}")
            out.append(de_url("caché", "CACHE_TYPE + CACHE_REDIS_*", url))
        elif re.search(r"memcache", tipo, re.I):
            for sitio in cfg.get("CACHE_MEMCACHED_SERVERS") or ["localhost:11211"]:
                out.append(de_url("caché", "CACHE_MEMCACHED_SERVERS", f"memcached://{sitio}"))
        ya.update({"CACHE_TYPE", "CACHE_REDIS_URL", "CACHE_REDIS_HOST", "CACHE_REDIS_PORT", "CACHE_MEMCACHED_SERVERS",
                   "CACHE_DIR"})
    if str(cfg.get("SESSION_TYPE") or "").lower() == "redis":
        r = cfg.get("SESSION_REDIS")
        kw = getattr(getattr(r, "connection_pool", None), "connection_kwargs", None) or {}
        out.append(servicio("caché", "SESSION_TYPE=redis + SESSION_REDIS", host=kw.get("host", "localhost"),
                            puerto=_num(kw.get("port")) or 6379, valor="sesiones en Redis"))
        ya.update({"SESSION_TYPE", "SESSION_REDIS"})
    celery = cfg.get("CELERY") if isinstance(cfg.get("CELERY"), dict) else {}
    for clave, v in (("CELERY_BROKER_URL", cfg.get("CELERY_BROKER_URL")), ("broker_url", cfg.get("broker_url")),
                     ("CELERY['broker_url']", celery.get("broker_url")),
                     ("CELERY['result_backend']", celery.get("result_backend"))):
        if v:
            out.append(de_url("cola", clave, v))
    ya.update({"CELERY_BROKER_URL", "broker_url", "CELERY"})
    # Correo: TESTING=True solo lo apaga en Flask-Mail; un proyecto que usa smtplib (CTFd) no lo mira. Solo cuenta
    # como apagado un MAIL_SUPPRESS_SEND = True explícito; si no, se juzga el host y el puerto.
    servidor = cfg.get("MAIL_SERVER") or cfg.get("MAILSERVER")
    if servidor:
        if cfg.get("MAIL_SUPPRESS_SEND") is True:
            out.append(servicio("correo", "MAIL_SERVER", valor=f"{servidor} (MAIL_SUPPRESS_SEND = True: no envía)",
                                apagado=True))
        else:
            out.append(servicio("correo", "MAIL_SERVER", valor=str(servidor), host=str(servidor),
                                puerto=_num(cfg.get("MAIL_PORT")) or 25,
                                nota="TESTING no basta: solo Flask-Mail lo respeta" if cfg.get("TESTING") else None))
    ya.update({"MAIL_SERVER", "MAILSERVER", "MAIL_PORT", "MAIL_SUPPRESS_SEND"})
    out += genericos(cfg, ya)
    return out, notas, None


def extraer_fastapi(cfg):
    """Ajustes de pydantic-settings (u otro objeto): no hay convención, solo lo genérico, en profundidad. Si el propio
    objeto dice que el correo está apagado (emails_enabled False), se respeta."""
    out = genericos(cfg, set())
    if cfg.get("emails_enabled") is False:
        for e in out:
            if e["categoria"] == "correo":
                for k in ("host", "puerto"):
                    e.pop(k, None)
                e["apagado"] = True
                e["nota"] = "emails_enabled = False en los ajustes"
    return out, {}, None


# --- lo que hay en esta máquina (sin conectarse a nada)
def contenedores():
    """{puerto publicado: nombre del contenedor} (docker ps; no se conecta a los servicios). None si docker no está o
    no responde: entonces NO se sabe quién publica un puerto, y ninguna declaración de desechable vale."""
    try:
        r = subprocess.run(["docker", "ps", "--format", "{{.Names}}\t{{.Ports}}"], capture_output=True, timeout=8)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    mapa = {}
    for linea in (r.stdout or b"").decode("utf-8", "replace").splitlines():
        nombre, _, puertos = linea.partition("\t")
        for m in re.finditer(r":(\d+)->", puertos):
            mapa[int(m.group(1))] = nombre
    return mapa


def escuchando():
    """Puertos TCP en escucha en esta máquina (netstat en Windows, ss en Linux). None si no se puede saber."""
    try:
        # en bytes: netstat escribe en la página de códigos de la consola, no en UTF-8 (con PYTHONUTF8=1 y text=True,
        # stdout quedaba en None); el estado puede venir traducido (LISTENING, ESCUCHANDO)
        if os.name == "nt":
            r = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, timeout=10)
            texto = (r.stdout or b"").decode("utf-8", "replace")
            return {int(m.group(1)) for m in
                    re.finditer(r"^\s*TCP\s+\S+:(\d+)\s+\S+\s+(?:LISTENING|ESCUCHANDO)", texto, re.M)}
        r = subprocess.run(["ss", "-ltnH"], capture_output=True, timeout=10)
        return {int(m.group(1)) for m in re.finditer(r":(\d+)\s", (r.stdout or b"").decode("utf-8", "replace"))}
    except (OSError, subprocess.SubprocessError):
        return None


def mapa_hosts():
    """{nombre: ip} del fichero hosts: libpq, mysqlclient y los subprocesos lo respetan, así que un «db.invalid» que
    esté en hosts NO es una dirección muerta."""
    rutas = [Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "drivers" / "etc" / "hosts",
             Path("/etc/hosts")]
    out = {}
    for f in rutas:
        try:
            lineas = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for linea in lineas:
            partes = linea.split("#", 1)[0].split()
            if len(partes) >= 2:
                for nombre in partes[1:]:
                    out.setdefault(nombre.lower(), partes[0])
    return out


def _local(host):
    if host in LOCALES or host == "(socket local)":
        return True
    try:
        ip = ipaddress.ip_address(str(host).strip("[]"))
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    mapeada = getattr(ip, "ipv4_mapped", None)
    if mapeada is not None and mapeada.is_loopback:   # ::ffff:127.0.0.1 (la misma regla que corte_red)
        return True
    return str(ip) == "0.0.0.0"     # en Linux llega al propio equipo; en Windows solo 0.0.0.0:9 cuenta como muerta


def _dentro(ruta, carpetas):
    try:
        r = Path(ruta).resolve()
    except (OSError, ValueError):
        return False
    return any(r == Path(c).resolve() or Path(c).resolve() in r.parents for c in carpetas)


def declaraciones(lista):
    """--desechable «host:puerto», «puerto» o «host:puerto=contenedor» → {(host|None, puerto): contenedor|None}."""
    out = {}
    for d in lista:
        d, _, nombre = d.strip().partition("=")
        host, _, puerto = d.rpartition(":")
        p = _num(puerto)
        if p is None:
            continue
        out[(host or None, p)] = nombre or None
    return out


def _declarado(host, puerto, decl):
    for (h, p), nombre in decl.items():
        if p == puerto and (h is None or h == host or (_local(h) and _local(host))):
            return True, nombre
    return False, None


def juzgar(e, decl, carpetas, cont=None, oidos=None, lista_negra=(), hosts=None):
    sabe_contenedores = cont is not None
    cont = cont or {}
    if e.get("sin_leer"):
        e["veredicto"] = "sin leer"
        return e
    if e.get("origen"):
        e["veredicto"] = "origen aceptado (la app no se conecta)"
        return e
    if e.get("memoria"):
        e["veredicto"] = "en memoria"
    elif e.get("apagado"):
        e["veredicto"] = "apagado"
    elif "fichero" in e:
        e["veredicto"] = "fichero en la carpeta de trabajo" if _dentro(e["fichero"], carpetas) else \
            "fichero fuera de la carpeta de trabajo"
    else:
        host, puerto = str(e.get("host") or ""), e.get("puerto")
        if hosts and host.lower() in hosts:
            e["por_el_fichero_hosts"] = f"{host} → {hosts[host.lower()]}"
            host = hosts[host.lower()]
        nombre_c = cont.get(puerto) if _local(host) else None
        if nombre_c:
            e["contenedor"] = nombre_c
        if host in ("", "None"):
            e["veredicto"] = "apagado"
        elif host.lower().endswith(".invalid") or (host == "0.0.0.0" and puerto == 9 and os.name == "nt"):
            e["veredicto"] = "dirección muerta"
        elif not _local(host):
            e["veredicto"] = "externo"
        else:
            si, nombre_decl = _declarado(host, puerto, decl)
            negra = nombre_c and any(fnmatch.fnmatch(nombre_c, p) for p in lista_negra)
            if negra:
                e["veredicto"] = "local REAL"
                e["motivo"] = f"el contenedor {nombre_c} está protegido (contenedores de producción de esta máquina): nunca es de usar y tirar"
            elif not si:
                e["veredicto"] = "local SIN DECLARAR"
            elif not sabe_contenedores:
                # sin docker no se sabe quién publica el puerto: una declaración no vale (con =nombre, el entorno no
                # está listo: 4; sin nombre, sin medir: 3)
                e["veredicto"] = "sin leer"
                e["sin_leer"] = ("no sé qué contenedor publica el puerto (docker no está o no responde): la declaración "
                                 "de desechable no se puede comprobar")
                if nombre_decl:
                    e["no_listo"] = True
            elif nombre_c and nombre_decl and nombre_c != nombre_decl:
                e["veredicto"] = "local REAL"
                e["motivo"] = f"se declaró {nombre_decl}, pero ese puerto lo publica {nombre_c}"
            elif nombre_c and not nombre_decl:
                e["veredicto"] = "local REAL"
                e["motivo"] = (f"lo publica el contenedor {nombre_c} y la declaración no dice cuál: declara "
                               f"--desechable {host}:{puerto}={nombre_c} si de verdad es de usar y tirar")
            else:
                e["veredicto"] = "desechable"
                if not nombre_c and oidos is not None and puerto in oidos:
                    e["nota"] = "lo escucha un proceso sin contenedor: asegúrate de que es el de la prueba"
            if oidos is not None and puerto in oidos:
                e["escucha"] = True
    if e.get("solo_servidor") and e["veredicto"] in PARAR:
        e["veredicto_servidor"] = e["veredicto"]
        e["veredicto"] = "aviso"
    if e["categoria"] == "otros" and e["veredicto"] in PARAR:
        if e["veredicto"] == "externo":
            e["veredicto_original"] = e["veredicto"]
            e["veredicto"] = "aviso"
            e.setdefault("nota", "externo: en las pruebas lo corta corte_red.py y en el servidor guardia_red.py; "
                                 "apúntalo a un host .invalid en los ajustes de prueba")
        elif e["veredicto"] == "local SIN DECLARAR" and not e.get("contenedor") and not e.get("escucha") \
                and oidos is not None:
            e["veredicto_original"] = e["veredicto"]
            e["veredicto"] = "aviso"
            e.setdefault("nota", "local, pero ahora no escucha nada en ese puerto (corte_red NO corta 127.0.0.1)")
    return e


def evaluar(marco, cfg_o_ajustes, desechables, carpetas, motor_produccion, cont=None, oidos=None, lista_negra=None,
            hosts=None):
    extraer = {"django": extraer_django, "flask": extraer_flask, "fastapi": extraer_fastapi,
               "generico": extraer_fastapi}[marco]
    servicios, notas, migr_apagadas = extraer(cfg_o_ajustes)
    decl = declaraciones(desechables)
    protegidos, error_protegidos = contenedores_protegidos()
    negra = list(LISTA_NEGRA) + protegidos + list(lista_negra or [])
    vistos, unicos = set(), []
    for e in servicios:
        k = (e["clave"], e.get("host"), e.get("puerto"), e.get("valor"))
        if k not in vistos:
            vistos.add(k)
            unicos.append(juzgar(e, decl, carpetas, cont, oidos, negra, hosts))
    bases = [e for e in unicos if e["categoria"] == "base"]
    motores = sorted({e.get("motor") or "desconocido" for e in bases})
    motor = {"pruebas": motores, "produccion": motor_produccion}
    sin_leer = [f"{e['clave']}: {e.get('sin_leer')}" for e in unicos if e.get("veredicto") == "sin leer"]
    if not bases:
        sin_leer.append("no encuentro la base de datos en los ajustes")
    if error_protegidos:
        sin_leer.append(error_protegidos)
    con_motor = [e for e in bases if e.get("motor")]
    if not motor_produccion:
        motor["veredicto"] = "sin declarar (--motor-produccion): no medido"
        sin_leer.append("motor de producción sin declarar")
    elif con_motor and all(e["motor"] == motor_de(motor_produccion) for e in con_motor):
        motor["veredicto"] = "el mismo"
    elif con_motor:
        motor["veredicto"] = f"DISTINTO: pruebas {motores}, producción {motor_de(motor_produccion)}"
    elif bases:
        motor["veredicto"] = "sin leer: la base no dice su motor"
    paradas = [e for e in unicos if e["veredicto"] in PARAR]
    hallazgos = [f"{e['categoria']} {e['clave']} → {e.get('host') or e.get('fichero') or e.get('valor')}"
                 f"{':' + str(e['puerto']) if e.get('puerto') else ''}: {e['veredicto']}"
                 + (f" (contenedor {e['contenedor']})" if e.get("contenedor") else "")
                 + (f" · {e['motivo']}" if e.get("motivo") else "") for e in paradas]
    if motor.get("veredicto", "").startswith("DISTINTO"):
        hallazgos.append(f"P2 motor de base {motor['veredicto']}")
    if migr_apagadas:
        hallazgos.append(f"P2 migraciones apagadas en los ajustes de prueba (MIGRATION_MODULES): {migr_apagadas}")
    codigo = 4 if any(e.get("no_listo") for e in unicos) else 3 if sin_leer else (1 if hallazgos else 0)
    return {"servicios": unicos, "notas": notas, "motor": motor, "migraciones_apagadas": migr_apagadas,
            "hallazgos": [sin_secreto(h) for h in hallazgos], "sin_leer": sin_leer,
            "avisos": [f"{e['categoria']} {e['clave']}: {e.get('nota', '')}" for e in unicos if e["veredicto"] == "aviso"],
            "codigo": codigo}


# --- carga de los ajustes del proyecto
def cargar_entorno(fichero):
    """Las líneas «export A=b» (y A=b) de un entorno.sh, con ${VAR:-defecto}. Devuelve las claves puestas."""
    puestas = {}
    for linea in Path(fichero).read_text(encoding="utf-8-sig").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        if linea.startswith("export "):
            linea = linea[7:]
        for k, v in re.findall(r"(\w+)=('[^']*'|\"[^\"]*\"|\S+)", linea):
            v = v.strip("'\"")
            v = re.sub(r"\$\{(\w+):-([^}]*)\}", lambda m: os.environ.get(m.group(1)) or m.group(2), v)
            v = re.sub(r"\$\{?(\w+)\}?", lambda m: os.environ.get(m.group(1), ""), v)
            os.environ[k] = v
            puestas[k] = v
    if "PYTHONPATH" in puestas:                     # el intérprete ya arrancó: se añade a mano
        for r in reversed(puestas["PYTHONPATH"].split(os.pathsep)):
            if r:
                sys.path.insert(0, r)
    return puestas


def _objeto(spec):
    modulo, _, nombre = spec.partition(":")
    obj = importlib.import_module(modulo)
    for parte in (nombre.split(".") if nombre else []):
        obj = getattr(obj, parte)
    return obj


def cargar(a):
    if a.marco == "django":
        os.environ["DJANGO_SETTINGS_MODULE"] = a.ajustes or os.environ.get("DJANGO_SETTINGS_MODULE", "")
        if not os.environ["DJANGO_SETTINGS_MODULE"]:
            raise SystemExit("--ajustes o DJANGO_SETTINGS_MODULE: ¿qué módulo de ajustes de prueba?")
        from django.conf import settings
        settings.INSTALLED_APPS        # noqa: B018  (fuerza la carga del módulo de ajustes, sin django.setup())
        return settings, f"DJANGO_SETTINGS_MODULE={os.environ['DJANGO_SETTINGS_MODULE']}"
    if a.marco == "flask" and not a.app:
        modulo, _, clase = a.config.rpartition(".")
        obj = getattr(importlib.import_module(modulo), clase)
        return {k: getattr(obj, k) for k in dir(obj) if k.isupper()}, f"clase {a.config} (sin crear la app)"
    if a.marco == "flask":
        obj = _objeto(a.app)
        if not hasattr(obj, "config"):
            obj = obj(a.config) if a.config else obj()
        return dict(obj.config), f"{a.app}({a.config or ''})"
    obj = _objeto(a.ajustes)
    if hasattr(obj, "model_dump"):
        cfg = {k: getattr(obj, k, v) for k, v in obj.model_dump().items()}   # los valores tipados (RedisDsn…), tal cual
        for nombre in dir(type(obj)):                       # campos calculados (@computed_field, @property)
            if not nombre.startswith("_") and nombre not in cfg and isinstance(getattr(type(obj), nombre, None), property):
                try:
                    cfg[nombre] = getattr(obj, nombre)
                except Exception:  # noqa: BLE001
                    pass
    elif isinstance(obj, dict):
        cfg = obj
    else:
        cfg = {k: getattr(obj, k) for k in dir(obj) if not k.startswith("_")}
    return cfg, a.ajustes


def autoprueba():
    """Aísla la lista de protegidos de la máquina (variable y fichero) mientras corren los casos, y la restaura."""
    import shutil
    import tempfile
    previo = {k: os.environ.get(k) for k in ("CONTENEDORES_PROTEGIDOS", "CONTENEDORES_PROTEGIDOS_FICHERO")}
    carpeta = Path(tempfile.mkdtemp(prefix="autoprueba_servicios_"))
    try:
        (carpeta / "vacio.txt").write_text("", encoding="utf-8")
        os.environ["CONTENEDORES_PROTEGIDOS"] = ""
        os.environ["CONTENEDORES_PROTEGIDOS_FICHERO"] = str(carpeta / "vacio.txt")
        return _autoprueba(carpeta)
    finally:
        for k, v in previo.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(carpeta, ignore_errors=True)


def _autoprueba(carpeta):
    casos = [
        ("bien: Postgres desechable, caché en memoria, correo a un host .invalid",
         {"DATABASE_URL": "postgresql://u:secreto@127.0.0.1:5470/x", "REDIS_URL": "memory://",
          "SMTP_HOST": "correo.invalid", "SMTP_PORT": 25}, ["127.0.0.1:5470"], "postgresql", 0),
        ("parar: Postgres local SIN declarar (podría ser la base real de la máquina)",
         {"DATABASE_URL": "postgresql://u:p@localhost:5432/app"}, [], "postgresql", 1),
        ("parar: Redis en otra máquina", {"DATABASE_URL": "sqlite://", "CACHE_REDIS_URL": "redis://203.0.113.3:6379/0"},
         [], "sqlite", 1),
        ("parar: SMTP externo", {"DATABASE_URL": "sqlite://", "SMTP_HOST": "smtp.ejemplo.test", "SMTP_PORT": 587},
         [], "sqlite", 1),
        ("parar: SQLite en las pruebas y Postgres en producción (P2)", {"DATABASE_URL": "sqlite://"}, [], "postgresql", 1),
        ("sin medir: motor de producción sin declarar", {"DATABASE_URL": "sqlite://"}, [], None, 3),
        ("parar: el desechable es OTRO puerto", {"DATABASE_URL": "postgresql://u:p@127.0.0.1:5432/app"},
         ["127.0.0.1:5470"], "postgresql", 1),
        ("parar: Redis anidado en un dict", {"DATABASE_URL": "sqlite://",
                                             "cache": {"url": "redis://127.0.0.1:6379/0"}}, [], "sqlite", 1),
        ("parar: Redis anidado en una lista", {"DATABASE_URL": "sqlite://",
                                               "BROKERS": ["memory://", "amqp://198.51.100.5:5672//"]}, [], "sqlite", 1),
        ("bien: SENTRY_DSN no es una base", {"DATABASE_URL": "sqlite://", "SENTRY_DSN": "https://k@o1.invalid/1"},
         [], "sqlite", 0),
    ]
    try:                                                    # URL tipadas de pydantic (si está instalado)
        from pydantic import AmqpDsn, AnyUrl, BaseModel, RedisDsn

        class Cache(BaseModel):
            url: RedisDsn = "redis://127.0.0.1:6379/0"
        casos += [
            ("parar: RedisDsn tipado a 127.0.0.1:6379", {"DATABASE_URL": "sqlite://",
                                                          "REDIS_URL": RedisDsn("redis://:x@127.0.0.1:6379/0")},
             [], "sqlite", 1),
            ("parar: AmqpDsn tipado externo", {"DATABASE_URL": "sqlite://",
                                               "CELERY_BROKER_URL": AmqpDsn("amqp://g:g@198.51.100.5:5672//")},
             [], "sqlite", 1),
            ("parar: AnyUrl a un SMTP externo", {"DATABASE_URL": "sqlite://",
                                                 "SMTP_URL": AnyUrl("smtp://smtp.ejemplo.test:587")}, [], "sqlite", 1),
            ("parar: modelo anidado con RedisDsn", {"DATABASE_URL": "sqlite://", "cache": Cache()}, [], "sqlite", 1),
        ]
    except ImportError:
        pass
    fallos = 0
    for nombre, cfg, des, motor, esperado in casos:
        r = evaluar("generico", cfg, des, [], motor, cont={}, oidos=set())
        ok = r["codigo"] == esperado
        fallos += not ok
        print(f"  {'✓' if ok else '✗'} {nombre}: código {r['codigo']} (esperado {esperado})")
        if "secreto" in json.dumps(r, default=str):
            print("  ✗ la contraseña sale en el informe")
            fallos += 1
    # contenedores: la lista de protegidos manda sobre la declaración; un contenedor que no es de la prueba pide su
    # nombre. Los nombres son ficticios; la protección se pone aquí con la variable y con el fichero, y se quita después
    cfg = {"DATABASE_URL": "postgresql://u:p@127.0.0.1:5432/app"}
    prod = "pg_produccion_ficticio"
    for nombre, des, cont, esperado, protegidos in [
        (f"parar: 5432 declarado, pero lo publica {prod}", ["127.0.0.1:5432"], {5432: prod}, 1, ""),
        (f"parar: declarado con ={prod}, protegido por CONTENEDORES_PROTEGIDOS", [f"127.0.0.1:5432={prod}"],
         {5432: prod}, 1, "otro_*, pg_produccion_*"),
        (f"bien: el mismo ={prod} SIN protegerlo (lo que para es la protección)", [f"127.0.0.1:5432={prod}"],
         {5432: prod}, 0, ""),
        ("parar: declarado con otro nombre", ["127.0.0.1:5432=mi_prueba_db"], {5432: "otro_db"}, 1, ""),
        ("parar: contenedor que no es de la prueba, sin nombre", ["5432"], {5432: "pg_produccion"}, 1, ""),
        ("parar: contenedor «de prueba» declarado SIN su nombre (ya no basta el nombre)", ["5432"],
         {5432: "tienda_prueba_db"}, 1, ""),
        ("sin medir (3): sin docker, declarado sin nombre", ["127.0.0.1:5432"], None, 3, ""),
        ("no listo (4): sin docker, declarado con =nombre", ["127.0.0.1:5432=pg_local"], None, 4, ""),
        ("bien: declarado con su nombre", ["127.0.0.1:5432=pg_local"], {5432: "pg_local"}, 0, "")]:
        os.environ["CONTENEDORES_PROTEGIDOS"] = protegidos
        r = evaluar("generico", cfg, des, [], "postgresql", cont=cont, oidos={5432})
        ok = r["codigo"] == esperado
        fallos += not ok
        print(f"  {'✓' if ok else '✗'} {nombre}: código {r['codigo']} (esperado {esperado})")
    os.environ["CONTENEDORES_PROTEGIDOS"] = ""
    # la misma protección desde el fichero (un patrón por línea, # comentarios), y un fichero declarado que no se puede
    # leer: nunca cuenta como «lista vacía» (3)
    fichero = carpeta / "contenedores_protegidos.txt"
    fichero.write_text("# contenedores de producción de esta máquina\npg_produccion_*  # la base\n", encoding="utf-8")
    # con BOM (PowerShell 5.1, el Bloc de notas antiguo) y fines de línea CRLF: el primer nombre no se puede perder
    con_bom = carpeta / "protegidos_bom.txt"
    con_bom.write_bytes(b"\xef\xbb\xbfpg_produccion_*\r\notro_*\r\n")
    con_espacios = carpeta / "protegidos_espacios.txt"
    con_espacios.write_bytes(b" \t pg_produccion_* \t\r\n")
    ancho_cero = carpeta / "protegidos_ancho_cero.txt"
    ancho_cero.write_bytes("pg_produccion_*\u200b\n".encode("utf-8"))
    utf16 = carpeta / "protegidos_utf16.txt"
    utf16.write_bytes("pg_produccion_*\n".encode("utf-16-le"))
    for nombre, valor, esperado in [
        (f"parar: ={prod} protegido por el fichero", str(fichero), 1),
        (f"parar: ={prod} protegido por un fichero con BOM y CRLF (primera línea)", str(con_bom), 1),
        (f"parar: ={prod} protegido por un fichero con espacios y tabuladores", str(con_espacios), 1),
        ("sin medir (3): el fichero de protegidos declarado no existe", str(carpeta / "no_existe.txt"), 3),
        ("sin medir (3): un nombre protegido con un espacio de ancho cero", str(ancho_cero), 3),
        ("sin medir (3): el fichero de protegidos en UTF-16 sin BOM (NUL)", str(utf16), 3)]:
        os.environ["CONTENEDORES_PROTEGIDOS_FICHERO"] = valor
        r = evaluar("generico", cfg, [f"127.0.0.1:5432={prod}"], [], "postgresql", cont={5432: prod}, oidos={5432})
        ok = r["codigo"] == esperado
        fallos += not ok
        print(f"  {'✓' if ok else '✗'} {nombre}: código {r['codigo']} (esperado {esperado})")
    os.environ["CONTENEDORES_PROTEGIDOS_FICHERO"] = str(carpeta / "vacio.txt")
    # claves de la app con «://» (N3): se juzgan, no se descartan; ::ffff:127.0.0.1 es local
    for nombre, cfg2, cont2, oidos2, esperado in [
        ("parar: ADMIN_API_URL local con contenedor", {"DATABASE_URL": "sqlite://", "ADMIN_API_URL": "http://127.0.0.1:8000"},
         {8000: "api_local"}, {8000}, 1),
        ("parar: FRONTEND_HOST local con algo escuchando", {"DATABASE_URL": "sqlite://",
                                                           "FRONTEND_HOST": "http://127.0.0.1:9999"}, {}, {9999}, 1),
        ("aviso: FRONTEND_URL externa", {"DATABASE_URL": "sqlite://", "FRONTEND_URL": "http://203.0.113.7:8080"},
         {}, set(), 0),
        ("parar: ::ffff:127.0.0.1:8000 es local", {"DATABASE_URL": "sqlite://",
                                                  "LLM_API_URL": "http://[::ffff:127.0.0.1]:8000/v1"},
         {8000: "api_local"}, {8000}, 1),
    ]:
        r = evaluar("generico", cfg2, [], [], "sqlite", cont=cont2, oidos=oidos2)
        ok = r["codigo"] == esperado
        fallos += not ok
        print(f"  {'✓' if ok else '✗'} {nombre}: código {r['codigo']} (esperado {esperado})")
    # orígenes (N11): lista cerrada de nombres y solo con forma de origen
    for nombre, cfg2, esperado in [
        ("bien: CSRF_TRUSTED_ORIGINS con http://0.0.0.0 (origen)",
         {"DATABASE_URL": "sqlite://", "CSRF_TRUSTED_ORIGINS": ["http://0.0.0.0", "https://x.ejemplo.test"]}, 0),
        ("bien: BACKEND_CORS_ORIGINS como lista y como texto",
         {"DATABASE_URL": "sqlite://", "BACKEND_CORS_ORIGINS": ["http://127.0.0.1:8000"],
          "CORS_ORIGINS": "http://127.0.0.1:8000,http://127.0.0.1:9999"}, 0),
        ("parar: CORS_ORIGIN_UPSTREAM_URL no está en la lista", {"DATABASE_URL": "sqlite://",
                                                                "CORS_ORIGIN_UPSTREAM_URL": "http://127.0.0.1:8000"}, 1),
        ("parar: redis:// dentro de CSRF_TRUSTED_ORIGINS", {"DATABASE_URL": "sqlite://",
                                                            "CSRF_TRUSTED_ORIGINS": ["redis://127.0.0.1:6379/0"]}, 1),
        ("parar: un origen con ruta no es un origen", {"DATABASE_URL": "sqlite://",
                                                       "CORS_ALLOWED_ORIGINS": ["http://127.0.0.1:8000/api"]}, 1),
    ]:
        r = evaluar("generico", cfg2, [], [], "sqlite", cont={8000: "api_local", 6379: "redis_produccion", 80: "nginx"},
                    oidos={8000, 9999, 6379, 80})
        ok = r["codigo"] == esperado
        fallos += not ok
        print(f"  {'✓' if ok else '✗'} {nombre}: código {r['codigo']} (esperado {esperado})")
    # fichero hosts (N7): un .invalid que está en hosts no es una dirección muerta
    r = evaluar("generico", {"DATABASE_URL": "postgresql://u:p@db.invalid:5432/x"}, [], [], "postgresql",
                cont={5432: "pg_produccion_ficticio"}, oidos={5432}, hosts={"db.invalid": "127.0.0.1"})
    ok = r["codigo"] == 1
    fallos += not ok
    print(f"  {'✓' if ok else '✗'} parar: db.invalid en el fichero hosts → 127.0.0.1:5432: código {r['codigo']} (esperado 1)")
    for texto in ("https://Cl4ve@o1.ingest.errores-externos.test/1", "https://x.ejemplo.test/?api_key=Cl4ve&a=1",
                  "redis://u:Cl4ve@h:1/0", "https://h/?token=Cl4ve", "x?dsn=Cl4ve",
                  "redis://u:ab/Cl4ve@198.51.100.9:6379/0", "redis://u:Cl4ve@x@198.51.100.9:6379/0",
                  "https://h/x#token=Cl4ve", "https://h/x#access_token=Cl4ve",
                  '{"url": "redis://198.51.100.9:6379", "password": "Cl4ve"}',
                  "1 validation error ... [type=int_parsing, input_value='Cl4ve', input_type=str]"):
        if "Cl4ve" in sin_secreto(texto):
            print(f"  ✗ sin_secreto deja la clave en {texto}")
            fallos += 1
    print("autoprueba de comprobar_servicios:", "BIEN" if not fallos else f"FALLA ({fallos})")
    return 0 if not fallos else 4


def argumentos():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--marco", choices=["django", "flask", "fastapi"])
    ap.add_argument("--ajustes")
    ap.add_argument("--app")
    ap.add_argument("--config")
    ap.add_argument("--entorno")
    ap.add_argument("--ruta", action="append", default=[])
    ap.add_argument("--desechable", action="append", default=[])
    ap.add_argument("--no-desechable", action="append", default=[])
    ap.add_argument("--carpeta-desechable", action="append", default=[])
    ap.add_argument("--motor-produccion")
    ap.add_argument("--tope", type=float, default=120)
    ap.add_argument("--salida")
    ap.add_argument("--autoprueba", action="store_true")
    return ap


def informe(a, cfg, origen, entorno, t0, etiqueta="comprobar_servicios.py"):
    carpetas = [str(Path(c).resolve()) for c in a.carpeta_desechable]
    r = evaluar(a.marco, cfg, a.desechable, carpetas, a.motor_produccion, contenedores(), escuchando(),
                a.no_desechable, mapa_hosts())
    salida = {"herramienta": etiqueta, "version": VERSION, "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
              "orden": sin_secreto(" ".join([Path(sys.executable).name, *sys.argv])), "python": sys.version.split()[0],
              "marco": a.marco, "ajustes": origen, "cwd": os.getcwd(),
              "entorno": {"fichero": a.entorno, "sha256": hashlib.sha256(Path(a.entorno).read_bytes()).hexdigest()
                          if a.entorno else None, "variables": sorted(entorno)},
              "desechables": sorted(a.desechable), "no_desechables": LISTA_NEGRA + contenedores_protegidos()[0] + list(a.no_desechable),
              "carpetas_desechables": carpetas, "segundos": round(time.time() - t0, 1), **r}
    return salida


def imprimir(s):
    print(f"Servicios en los ajustes de prueba ({s['marco']}, {s['ajustes']}):")
    for e in s["servicios"]:
        destino = e.get("fichero") or (f"{e.get('host')}:{e.get('puerto')}" if e.get("host") else e.get("valor"))
        marca = "✓" if e["veredicto"] in BIEN else ("·" if e["veredicto"] == "aviso" else "✗")
        print(sin_secreto(f"  {marca} {e['categoria']:7} {e['clave']}: {destino} → {e['veredicto']}"
                          + (f" (contenedor {e['contenedor']})" if e.get("contenedor") else "")
                          + (f" · {e['motivo']}" if e.get("motivo") else "")
                          + (f" · {e['nota']}" if e.get("nota") else "")))
    print(f"  motor: pruebas {s['motor']['pruebas']} · producción {s['motor']['produccion']} → "
          f"{s['motor'].get('veredicto')}")
    for n in s["notas"].values():
        print(f"  · {n}")
    for h in s["hallazgos"]:
        print(f"PARAR: {h}")
    for x in s["sin_leer"]:
        print(f"SIN MEDIR: {x}")
    print({4: "Código 4: el entorno no está listo (docker no responde y hay contenedores declarados).",
           0: "Código 0: todo local y desechable, mismo motor.",
           1: "Código 1: hay que PARAR: no migres, no crees bases ni corras pruebas con estos ajustes.",
           3: "Código 3: algo quedó sin leer: no cuenta como bien."}[s["codigo"]])


def main():
    ap = argumentos()
    a = ap.parse_args()
    if a.autoprueba:
        return autoprueba()
    if not a.marco or (a.marco == "flask" and not (a.app or a.config)) or (a.marco == "fastapi" and not a.ajustes):
        ap.print_usage()
        print("falta --marco (y --app o --config en Flask, --ajustes en FastAPI)", file=sys.stderr)
        return 2
    sys.dont_write_bytecode = True
    entorno = cargar_entorno(a.entorno) if a.entorno else {}
    for r in reversed(a.ruta):
        sys.path.insert(0, str(Path(r).resolve()))
    sys.path.insert(0, os.getcwd())
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import corte_red                   # la propia comprobación no sale a la red
    corte_red.poner()
    t0 = time.time()
    resultado = {}

    def _cargar():
        try:
            resultado["cfg"] = cargar(a)
        except BaseException as e:  # noqa: BLE001
            resultado["error"] = e
            import traceback
            resultado["traza"] = traceback.format_exc()

    hilo = threading.Thread(target=_cargar, daemon=True)
    hilo.start()
    hilo.join(a.tope)
    corte_red.quitar()
    if hilo.is_alive():
        print(f"Código de salida 4: los ajustes no cargan en {a.tope:g} s (tope)", file=sys.stderr, flush=True)
        os._exit(4)
    if "error" in resultado:
        e = resultado["error"]
        if isinstance(e, SystemExit) and isinstance(e.code, str):
            print(e.code, file=sys.stderr)
            return 2
        print(sin_secreto(resultado.get("traza", "")), file=sys.stderr)
        print(sin_secreto(f"Código de salida 4: los ajustes no cargan ({type(e).__name__}: {e})"), file=sys.stderr)
        return 4
    cfg, origen = resultado["cfg"]
    s = informe(a, cfg, origen, entorno, t0)
    imprimir(s)
    if a.salida:
        Path(a.salida).write_text(sin_secreto(json.dumps(s, ensure_ascii=False, indent=1, default=str)),
                                  encoding="utf-8")
    return s["codigo"]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        print(sin_secreto(traceback.format_exc()), file=sys.stderr)
        sys.exit(4)
