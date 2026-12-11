"""instantaneas: recorre rutas con el cliente de pruebas del framework y graba sus respuestas (contrato 2).

Fichero por respuesta: `<SALIDA>/instantaneas/<metodo>__<ruta-saneada>__<modo>.json` con
  estado; cabeceras relevantes (content-type, location, set-cookie: solo nombres y atributos); cuerpo normalizado
  (JSON ordenado, o texto/HTML con tokens CSRF, fechas, uuid e identificadores extensos sustituidos por marcadores)
y `<SALIDA>/instantaneas/indice.json` con la fecha, el commit, la orden y la lista.

Frameworks:
  django   --settings MODULO (o DJANGO_SETTINGS_MODULE). Crea las bases de PRUEBA con la utilidad de Django
           (test_<nombre>, mismo motor, con migraciones), siembra, pide y las destruye. Nunca usa la base real.
  flask    --app paquete.modulo:create_app (fábrica) o paquete.modulo:app, con --config-json '{"TESTING": true}'.
           La base la pone la fábrica: el llamante le pasa una base de usar y tirar (o una copia).
  fastapi  --app paquete.modulo:app. TestClient dentro de `with` (arranque y parada de la aplicación).
           --sembrar puede poner `app.dependency_overrides` para la base de prueba.

Ganchos (funciones `paquete.modulo:funcion`):
  --sembrar F   django: F(); flask/fastapi: F(app). Se llama una vez, antes de las peticiones.
  --entrar F    F(cliente): inicia sesión para el modo dado (--modo). Sin él, el modo es «anonimo».
La variable INSTANTANEAS_TMP apunta a una carpeta temporal propia que se borra al terminar.
Todo corre con la red cortada (red_cortada.Guardia): solo 127.0.0.1 y, con --puertos-locales, solo esos puertos.

Rutas (`--rutas FICHERO.json`): lista de {"ruta": "/x?a=1", "metodo": "GET", "json": {...}, "datos": {...},
"modo": "anonimo"} o un objeto {nombre: "/ruta"} (como el rutas.json de los adaptadores). `--listar` muestra las
rutas del proyecto; `--rutas-de paquete.modulo:funcion` muestra las que usan esa función (la vista misma o una vista
cuyo código la nombra: un solo nivel, por `ast`; lo demás hay que dárselo a mano).

Fijado (`--fijar reloj,uuid,random`, por defecto los tres): se fija alrededor de cada petición con el mismo
mecanismo que oro_plugin. Los marcadores (<csrf>, <fecha>, <uuid>, <hex>) se ponen SIEMPRE y se anotan en
«normalizado».

Uso:
    python instantaneas.py --framework flask --app mini_flask:create_app --config-json '{"TESTING":true}' \
        --rutas rutas.json --salida CARPETA [--sembrar mod:f] [--modo anonimo] [--raiz PROYECTO]
    python instantaneas.py --autoprueba | --help

Códigos: 0 todas grabadas; 2 uso incorrecto; 3 alguna ruta sin grabar (error de la herramienta, no de la
aplicación: un 500 o una excepción de la vista SÍ se graban); 4 entorno (no se pudo importar o arrancar).
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import inspect
import json
import os
import re
import shutil
import sys
import tempfile
import time
import traceback

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import _comun  # noqa: E402
import oro_plugin  # noqa: E402

VERSION = "2.0.0"
FORMATO = "instantaneas/2"

RE_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
RE_FECHA_ISO = re.compile(
    r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?\b")
RE_FECHA_HTTP = re.compile(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d{2} \w{3} \d{4} \d{2}:\d{2}:\d{2} GMT\b")
RE_HEX = re.compile(r"\b[0-9a-fA-F]{32,}\b")
# marcas de versión de estáticos que cambian en cada arranque (p. ej. CTFd: favicon.ico?d=2760ffe0)
RE_VERSION_ESTATICO = re.compile(
    r"(\.(?:css|js|ico|png|jpe?g|gif|svg|webp|woff2?|ttf|map)\?[A-Za-z_]+=)([0-9A-Za-z._-]{6,})")
RE_CSRF = [
    re.compile(r'(name=["\']csrfmiddlewaretoken["\']\s+value=["\'])([^"\']+)(["\'])'),
    re.compile(r'(value=["\'])([^"\']+)(["\']\s+name=["\']csrfmiddlewaretoken["\'])'),
    re.compile(r'(name=["\'](?:csrf_token|csrf-token|_csrf|nonce)["\']\s+(?:value|content)=["\'])([^"\']+)(["\'])'),
    re.compile(r'((?:csrfNonce|csrf_nonce|csrfToken|csrf_token|nonce)["\']?\s*[:=]\s*["\'])([^"\']+)(["\'])'),
]
CLAVES_CSRF = {"csrf", "csrftoken", "csrf_token", "csrfmiddlewaretoken", "nonce", "csrfnonce"}


# ----------------------------------------------------------------------------------------------------------------
# Normalización
# ----------------------------------------------------------------------------------------------------------------

class Normalizador:
    """Contrato 2. Lo que ya está FIJADO no se sustituye (se vería un cambio real: una fecha un día después, otro
    UUID válido): con `reloj` las fechas quedan tal cual, con `uuid` los UUID, con `hashes` (os.urandom fijo) los
    hex extensos. Siempre se sustituyen los tokens CSRF/nonce y las marcas de versión de estáticos, que no se pueden
    fijar. En el JSON solo se ordena y se tapan las claves CSRF; las demás sustituciones, solo si no se fijó lo suyo.
    Cada sustitución se apunta en «normalizado»."""

    def __init__(self, fijado=()):
        self.marcas: set[str] = set()
        self.fijado = set(fijado)

    def _sustituciones(self, html: bool):
        lista = []
        if "uuid" not in self.fijado:
            lista.append((RE_UUID, "<uuid>", "uuid"))
        if "reloj" not in self.fijado:
            lista += [(RE_FECHA_ISO, "<fecha>", "fecha"), (RE_FECHA_HTTP, "<fecha>", "fecha")]
        if html and "hashes" not in self.fijado:
            lista.append((RE_HEX, "<hex>", "identificador"))
        return lista

    def texto(self, s: str, html: bool = True) -> str:
        if html:
            for patron in RE_CSRF:
                nuevo = patron.sub(r"\1<csrf>\3", s)
                if nuevo != s:
                    self.marcas.add("csrf")
                s = nuevo
            nuevo = RE_VERSION_ESTATICO.sub(r"\1<version>", s)
            if nuevo != s:
                self.marcas.add("version_estatico")
            s = nuevo
        for patron, marca, nombre in self._sustituciones(html):
            nuevo = patron.sub(marca, s)
            if nuevo != s:
                self.marcas.add(nombre)
            s = nuevo
        return s

    def json(self, v, clave: str | None = None):
        if isinstance(v, dict):
            return {k: self.json(x, k) for k, x in sorted(v.items())}
        if isinstance(v, list):
            return [self.json(x) for x in v]
        if isinstance(v, str):
            if clave and clave.lower().replace("-", "_") in CLAVES_CSRF:
                self.marcas.add("csrf")
                return "<csrf>"
            return self.texto(v, html=False)
        return v

    def cookies(self, cabeceras: list[str]) -> list[dict]:
        salida = []
        for c in cabeceras:
            partes = [p.strip() for p in c.split(";")]
            nombre = partes[0].split("=", 1)[0]
            atributos = {}
            for p in partes[1:]:
                if not p:
                    continue
                k, _, v = p.partition("=")
                k = k.strip().lower()
                if k == "expires" and "reloj" not in self.fijado:
                    v = "<fecha>"
                    self.marcas.add("fecha")
                atributos[k] = v if v else True
            salida.append({"nombre": nombre, "atributos": dict(sorted(atributos.items()))})
        return sorted(salida, key=lambda x: (x["nombre"], json.dumps(x["atributos"], sort_keys=True)))


def sanear(ruta: str) -> str:
    s = ruta.strip("/") or "raiz"
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_") or "raiz"
    if len(s) > 120:
        s = s[:100] + "_" + hashlib.sha256(ruta.encode()).hexdigest()[:10]
    return s


def nombre_fichero(metodo: str, ruta: str, modo: str) -> str:
    return f"{metodo.upper()}__{sanear(ruta)}__{sanear(modo)}.json"


# Cabeceras que varían por naturaleza y se sustituyen (instantaneas/2). Las demás se graban TODAS, tal cual.
CABECERAS_VARIABLES = {"date": "<fecha>", "etag": "<etag>", "last-modified": "<fecha>", "expires": "<fecha>"}


def cabeceras_normalizadas(n: "Normalizador", cabeceras, ctype, location, set_cookies) -> dict:
    """Todas las cabeceras, con el nombre en minúsculas y ordenadas. Si una se repite, lista de valores.
    `set-cookie`: nombre y atributos, sin valor. `location` como el JSON. Siempre están content-type, location y
    set-cookie (None o [] si faltan), como en instantaneas/1."""
    salida: dict = {}
    for k, v in cabeceras or []:
        k = k.lower()
        if k == "set-cookie":
            continue
        if k in CABECERAS_VARIABLES:
            n.marcas.add(f"cabecera_{k}")
            v = CABECERAS_VARIABLES[k]
        elif k == "location":
            v = n.texto(v, html=False)
        if k in salida:
            salida[k] = (salida[k] if isinstance(salida[k], list) else [salida[k]]) + [v]
        else:
            salida[k] = v
    salida.setdefault("content-type", ctype)
    if "location" not in salida:
        salida["location"] = n.texto(location, html=False) if location else None
    salida["set-cookie"] = n.cookies(set_cookies)
    return dict(sorted(salida.items()))


def construir(metodo, ruta, modo, estado, ctype, location, set_cookies, cuerpo_bytes, excepcion=None,
              fijado=(), cabeceras=None) -> dict:
    n = Normalizador(fijado)
    registro = {"metodo": metodo.upper(), "ruta": ruta, "modo": modo, "estado": estado,
                "cabeceras": cabeceras_normalizadas(n, cabeceras, ctype, location, set_cookies)}
    marcas_cabeceras = set(n.marcas)
    if excepcion is not None:
        registro["estado"] = None
        registro["excepcion"] = {"tipo": type(excepcion).__name__,
                                 "args": [n.texto(str(a)) if isinstance(a, str) else repr(a) for a in excepcion.args]}
        registro["cuerpo_tipo"] = None
        registro["cuerpo"] = None
    else:
        tipo = (ctype or "").split(";")[0].strip().lower()
        if tipo.endswith("json"):
            try:
                registro["cuerpo"] = n.json(json.loads(cuerpo_bytes.decode("utf-8")))
                registro["cuerpo_tipo"] = "json"
            except Exception:  # noqa: BLE001
                registro["cuerpo"] = n.texto(cuerpo_bytes.decode("utf-8", "replace"))
                registro["cuerpo_tipo"] = "texto (json inválido)"
        elif tipo.startswith("text/") or tipo in ("", "application/xml", "application/javascript",
                                                 "application/xhtml+xml"):
            registro["cuerpo"] = n.texto(cuerpo_bytes.decode("utf-8", "replace"))
            registro["cuerpo_tipo"] = "texto"
        else:
            registro["cuerpo"] = {"sha256": hashlib.sha256(cuerpo_bytes).hexdigest(), "bytes": len(cuerpo_bytes)}
            registro["cuerpo_tipo"] = "binario"
    # content-length: solo se tapa si el cuerpo grabado se normalizó (su longitud real ya no es comparable)
    sustituido_en_cuerpo = n.marcas - marcas_cabeceras - {"version_estatico"} or ("version_estatico" in n.marcas)
    if "content-length" in registro["cabeceras"] and sustituido_en_cuerpo:
        registro["cabeceras"]["content-length"] = "<longitud>"
        n.marcas.add("cabecera_content-length")
    registro["normalizado"] = sorted(n.marcas)
    return registro


# ----------------------------------------------------------------------------------------------------------------
# Clientes por framework
# ----------------------------------------------------------------------------------------------------------------

def cargar(objetivo: str):
    modulo, _, nombre = objetivo.partition(":")
    m = importlib.import_module(modulo)
    obj = m
    for p in nombre.split("."):
        obj = getattr(obj, p)
    return obj


class Adaptador:
    framework = ""

    def abrir(self):
        raise NotImplementedError

    def cerrar(self):
        pass

    def pedir(self, peticion: dict) -> dict:
        raise NotImplementedError

    def listar(self) -> list[dict]:
        raise NotImplementedError


class AdaptadorDjango(Adaptador):
    framework = "django"

    def __init__(self, args):
        self.args = args
        self.antiguas = None

    def abrir(self):
        if self.args.settings:
            os.environ["DJANGO_SETTINGS_MODULE"] = self.args.settings
        import django
        from django.test.utils import setup_databases, setup_test_environment

        django.setup()
        setup_test_environment()
        if not self.args.sin_base:
            self.antiguas = setup_databases(verbosity=0, interactive=False, keepdb=self.args.conservar_base)
            # Como TestCase: todo (siembra y peticiones) dentro de una transacción que se deshace al cerrar, para
            # que una base de pruebas conservada (--conservar-base) quede limpia para la siguiente pasada.
            from django.db import connections, transaction

            self.atomicos = []
            for alias in connections:
                bloque = transaction.atomic(using=alias)
                bloque.__enter__()
                self.atomicos.append((alias, bloque))
                # secuencias a cero: con una base conservada, los id autoincrementales seguirían donde se quedaron
                # y las instantáneas cambiarían de una pasada a otra
                self._reiniciar_secuencias(connections[alias])
        if self.args.sembrar:
            cargar(self.args.sembrar)()
        from django.test import Client

        self.cliente = Client(raise_request_exception=True)
        if self.args.entrar:
            cargar(self.args.entrar)(self.cliente)

    @staticmethod
    def _reiniciar_secuencias(conexion):
        from django.core.management.color import no_style

        try:
            secuencias = conexion.introspection.sequence_list()
            sql = conexion.ops.sequence_reset_by_name_sql(no_style(), secuencias)
        except Exception:  # noqa: BLE001 (motor sin secuencias)
            return
        if sql:
            with conexion.cursor() as cursor:
                for sentencia in sql:
                    cursor.execute(sentencia)

    def cerrar(self):
        from django.db import transaction
        from django.test.utils import teardown_databases, teardown_test_environment

        for alias, bloque in reversed(getattr(self, "atomicos", [])):
            transaction.set_rollback(True, using=alias)
            bloque.__exit__(None, None, None)
        if self.antiguas is not None:
            teardown_databases(self.antiguas, verbosity=0, keepdb=self.args.conservar_base)
        teardown_test_environment()

    def pedir(self, p):
        metodo = p["metodo"].lower()
        kwargs = {"follow": False}
        if p.get("json") is not None:
            kwargs.update(data=json.dumps(p["json"]), content_type="application/json")
        elif p.get("datos") is not None:
            kwargs["data"] = p["datos"]
        for k, v in (p.get("cabeceras") or {}).items():
            kwargs["HTTP_" + k.upper().replace("-", "_")] = v
        r = getattr(self.cliente, metodo)(p["ruta"], **kwargs)
        cuerpo = b"".join(r.streaming_content) if getattr(r, "streaming", False) else r.content
        cookies = [m.OutputString() for m in r.cookies.values()]
        return dict(estado=r.status_code, ctype=r.get("Content-Type"), location=r.get("Location"),
                    set_cookies=cookies, cuerpo=cuerpo, cabeceras=list(r.items()))

    def listar(self):
        from django.urls import get_resolver
        from django.urls.resolvers import URLPattern, URLResolver

        salida = []

        def recorrer(patrones, prefijo=""):
            for p in patrones:
                if isinstance(p, URLResolver):
                    recorrer(p.url_patterns, prefijo + str(p.pattern))
                elif isinstance(p, URLPattern):
                    salida.append({"ruta": "/" + prefijo + str(p.pattern), "vista": p.callback})

        recorrer(get_resolver().url_patterns)
        return salida


class AdaptadorFlask(Adaptador):
    framework = "flask"

    def __init__(self, args):
        self.args = args

    def abrir(self):
        obj = cargar(self.args.app)
        config = json.loads(self.args.config_json) if self.args.config_json else None
        if callable(obj) and not hasattr(obj, "test_client"):
            self.app = obj(config) if config is not None else obj()
        else:
            self.app = obj
            if config:
                self.app.config.update(config)
        if self.args.sembrar:
            cargar(self.args.sembrar)(self.app)
        self.cliente = self.app.test_client()
        if self.args.entrar:
            cargar(self.args.entrar)(self.cliente)

    def pedir(self, p):
        kwargs = {"follow_redirects": False, "headers": p.get("cabeceras") or {}}
        if p.get("json") is not None:
            kwargs["json"] = p["json"]
        elif p.get("datos") is not None:
            kwargs["data"] = p["datos"]
        r = self.cliente.open(p["ruta"], method=p["metodo"].upper(), **kwargs)
        return dict(estado=r.status_code, ctype=r.headers.get("Content-Type"), location=r.headers.get("Location"),
                    set_cookies=r.headers.getlist("Set-Cookie"), cuerpo=r.get_data(),
                    cabeceras=[(k, v) for k, v in r.headers.items() if k.lower() != "set-cookie"])

    def listar(self):
        salida = []
        for regla in self.app.url_map.iter_rules():
            salida.append({"ruta": str(regla.rule), "metodos": sorted(regla.methods - {"HEAD", "OPTIONS"}),
                           "vista": self.app.view_functions.get(regla.endpoint)})
        return salida


class AdaptadorFastAPI(Adaptador):
    framework = "fastapi"

    def __init__(self, args):
        self.args = args
        self._ctx = None

    def abrir(self):
        from fastapi.testclient import TestClient

        self.app = cargar(self.args.app)
        if self.args.sembrar:
            cargar(self.args.sembrar)(self.app)
        self._ctx = TestClient(self.app, raise_server_exceptions=True, follow_redirects=False)
        self.cliente = self._ctx.__enter__()
        if self.args.entrar:
            cargar(self.args.entrar)(self.cliente)

    def cerrar(self):
        if self._ctx is not None:
            self._ctx.__exit__(None, None, None)
        try:
            self.app.dependency_overrides.clear()
        except Exception:  # noqa: BLE001
            pass

    def pedir(self, p):
        kwargs = {"headers": p.get("cabeceras") or {}}
        if p.get("json") is not None:
            kwargs["json"] = p["json"]
        elif p.get("datos") is not None:
            kwargs["data"] = p["datos"]
        r = self.cliente.request(p["metodo"].upper(), p["ruta"], **kwargs)
        return dict(estado=r.status_code, ctype=r.headers.get("content-type"), location=r.headers.get("location"),
                    set_cookies=r.headers.get_list("set-cookie"), cuerpo=r.content,
                    cabeceras=[(k, v) for k, v in r.headers.multi_items() if k.lower() != "set-cookie"])

    def listar(self):
        salida = []

        def recorrer(rutas, prefijo=""):
            for ruta in rutas:
                # FastAPI 0.165: include_router deja un _IncludedRouter (sin path) con original_router y su prefijo
                original = getattr(ruta, "original_router", None)
                if original is not None:
                    contexto = getattr(ruta, "include_context", None)
                    recorrer(original.routes, prefijo + (getattr(contexto, "prefix", "") or ""))
                    continue
                vista = getattr(ruta, "endpoint", None)
                salida.append({"ruta": prefijo + getattr(ruta, "path", str(ruta)),
                               "metodos": sorted(getattr(ruta, "methods", None) or []), "vista": vista})

        recorrer(self.app.routes)
        return salida


ADAPTADORES = {"django": AdaptadorDjango, "flask": AdaptadorFlask, "fastapi": AdaptadorFastAPI}


# ----------------------------------------------------------------------------------------------------------------
# Rutas que usan una función
# ----------------------------------------------------------------------------------------------------------------

def _nombra(vista, nombre: str) -> bool:
    destino = vista
    for _ in range(10):
        if hasattr(destino, "__wrapped__"):
            destino = destino.__wrapped__
        else:
            break
    if hasattr(destino, "view_class"):
        destino = destino.view_class
    try:
        fuente = inspect.getsource(destino)
    except (OSError, TypeError):
        return False
    import textwrap

    try:
        arbol = ast.parse(textwrap.dedent(fuente))
    except SyntaxError:
        return False
    for n in ast.walk(arbol):
        if isinstance(n, ast.Name) and n.id == nombre:
            return True
        if isinstance(n, ast.Attribute) and n.attr == nombre:
            return True
    return False


def rutas_de(adaptador: Adaptador, objetivo: str) -> list[dict]:
    funcion, _, _ = oro_plugin.resolver_objetivo(objetivo)
    nombre = objetivo.split(":", 1)[1].split(".")[-1]
    salida = []
    for r in adaptador.listar():
        vista = r.get("vista")
        if vista is None:
            continue
        directa = vista is funcion or getattr(vista, "__wrapped__", None) is funcion
        if directa or _nombra(vista, nombre):
            salida.append({"ruta": r["ruta"], "metodos": r.get("metodos"),
                           "relacion": "es la vista" if directa else "la vista la nombra"})
    return salida


# ----------------------------------------------------------------------------------------------------------------
# Programa
# ----------------------------------------------------------------------------------------------------------------

def leer_rutas(ruta: str, modo_defecto: str) -> list[dict]:
    with open(ruta, encoding="utf-8-sig") as f:
        datos = json.load(f)
    if isinstance(datos, dict):
        datos = [{"ruta": v, "nombre": k} for k, v in datos.items()]
    salida = []
    for d in datos:
        if isinstance(d, str):
            d = {"ruta": d}
        d = dict(d)
        d.setdefault("metodo", "GET")
        d.setdefault("modo", modo_defecto)
        salida.append(d)
    return salida


def grabar(args) -> int:
    adaptador = ADAPTADORES[args.framework](args)
    carpeta = os.path.join(os.path.abspath(args.salida), "instantaneas")
    os.makedirs(carpeta, exist_ok=True)
    fijar = [x for x in (args.fijar or "").split(",") if x]
    fijador = oro_plugin.Fijador(fijar)
    tmp = tempfile.mkdtemp(prefix="instantaneas_")
    os.environ["INSTANTANEAS_TMP"] = tmp
    rutas = leer_rutas(args.rutas, args.modo)
    argumentos = {k: v for k, v in sorted(vars(args).items())
                  if k not in ("salida", "autoprueba", "listar", "rutas_de")}
    indice = {"formato": FORMATO, "version": VERSION, "framework": args.framework,
              "fecha": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "commit": oro_plugin._commit(args.raiz or os.getcwd()),
              "orden": "python instantaneas.py " + " ".join(oro_plugin._citar(a) for a in sys.argv[1:]),
              "argumentos": argumentos, "cwd": os.getcwd(),
              "fijado": fijar, "rutas": [], "errores": []}
    codigo = 0
    import red_cortada

    guardia = red_cortada.Guardia(red_cortada._puertos(args.puertos_locales))
    guardia.instalar()
    vigia = Vigia(args.tope, args.tope_peticion, carpeta, indice)
    try:
        try:
            # 1) se IMPORTA la aplicación sin congelar el reloj: freezegun cambia datetime.date por una clase propia
            #    y una clase que herede de date al importarse (pydantic v1) rompe.
            # 2) se ABRE (siembra, entrada) con todo fijado, para que lo sembrado (fechas, uuid) no cambie de una
            #    pasada a otra: así no hace falta tapar fechas ni UUID en el JSON.
            vigia.etapa("importar la aplicación")
            preimportar(args)
            fijador.preparar()
            vigia.etapa("abrir la aplicación (base, siembra, entrada)")
            fijador.empezar("instantaneas::abrir")
            try:
                adaptador.abrir()
            finally:
                fijador.terminar()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            indice["errores"].append(f"no se pudo abrir la aplicación: {type(exc).__name__}: {exc}")
            codigo = 4
            return codigo
        if fijador.errores:
            indice["errores"].extend(fijador.errores)
            codigo = 3
        vistos = set()
        for p in rutas:
            nombre = nombre_fichero(p["metodo"], p["ruta"], p["modo"])
            if nombre in vistos:
                indice["errores"].append(f"ruta repetida: {nombre}")
                codigo = max(codigo, 3)
                continue
            vistos.add(nombre)
            vigia.etapa(f"{p['metodo']} {p['ruta']}", peticion=True)
            fijador.empezar(f"{p['metodo']} {p['ruta']} {p['modo']}")
            try:
                try:
                    r = adaptador.pedir(p)
                    reg = construir(p["metodo"], p["ruta"], p["modo"], r["estado"], r["ctype"], r["location"],
                                    r["set_cookies"], r["cuerpo"], fijado=fijar, cabeceras=r.get("cabeceras"))
                except Exception as exc:  # noqa: BLE001  (excepción de la vista: es comportamiento, se graba)
                    reg = construir(p["metodo"], p["ruta"], p["modo"], None, None, None, [], b"", excepcion=exc,
                                    fijado=fijar)
            except Exception as exc:  # noqa: BLE001
                indice["errores"].append(f"{nombre}: {type(exc).__name__}: {exc}")
                codigo = max(codigo, 3)
                continue
            finally:
                fijador.terminar()
            if fijar:
                reg["normalizado"] = sorted(set(reg["normalizado"]) | set(fijador.marcas()))
            with open(os.path.join(carpeta, nombre), "w", encoding="utf-8", newline="\n") as f:
                json.dump(reg, f, ensure_ascii=False, indent=1, sort_keys=True)
                f.write("\n")
            indice["rutas"].append({"fichero": nombre, "estado": reg["estado"],
                                    "excepcion": reg.get("excepcion", {}).get("tipo") if reg.get("excepcion") else None})
            print(f"  {reg['estado']}  {p['metodo']} {p['ruta']} [{p['modo']}] -> {nombre}")
        return codigo
    finally:
        vigia.parar()
        try:
            adaptador.cerrar()
        except Exception as exc:  # noqa: BLE001
            indice["errores"].append(f"al cerrar: {exc}")
        fijador.deshacer()
        guardia.desinstalar()
        indice["red_cortada"] = {"puertos_locales": sorted(guardia.efectivos) if guardia.efectivos is not None else "todos",
                                 "corte_quitado_por_el_proyecto": guardia.quitado_por_el_proyecto,
                                 "bloqueos": guardia.bloqueos}
        shutil.rmtree(tmp, ignore_errors=True)
        indice["completo"] = not indice["errores"]
        with open(os.path.join(carpeta, "indice.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(indice, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")


class Vigia:
    """Tope total (--tope) y por petición (--tope-peticion). Si se agota, escribe el índice con el error y sale
    con 4 (os._exit: una vista colgada no se puede interrumpir desde dentro)."""

    def __init__(self, tope_total: float, tope_peticion: float, carpeta: str, indice: dict):
        import threading

        self.fin_total = time.monotonic() + tope_total
        self.tope_peticion = tope_peticion
        self.fin_etapa = None
        self.nombre = "inicio"
        self.carpeta, self.indice = carpeta, indice
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._vigilar, daemon=True)
        self._hilo.start()

    def etapa(self, nombre: str, peticion: bool = False) -> None:
        self.nombre = nombre
        self.fin_etapa = time.monotonic() + self.tope_peticion if peticion else None

    def parar(self) -> None:
        self._parar.set()

    def _vigilar(self) -> None:
        while not self._parar.wait(1.0):
            ahora = time.monotonic()
            causa = None
            if ahora > self.fin_total:
                causa = "tope total agotado"
            elif self.fin_etapa is not None and ahora > self.fin_etapa:
                causa = "tope por petición agotado"
            if causa:
                self.indice["errores"].append(f"{causa} en «{self.nombre}»")
                self.indice["completo"] = False
                try:
                    with open(os.path.join(self.carpeta, "indice.json"), "w", encoding="utf-8") as f:
                        json.dump(self.indice, f, ensure_ascii=False, indent=2, sort_keys=True, default=str)
                except Exception:  # noqa: BLE001
                    pass
                sys.stderr.write(f"instantaneas: {causa} en «{self.nombre}»; salida 4\n")
                sys.stderr.flush()
                os._exit(4)


def preimportar(args) -> None:
    """Importa la aplicación (y en Django hace django.setup()) antes de fijar nada. Importa también pydantic si está
    instalado: una fábrica que importa por dentro (CTFd importa CTFd.api dentro de create_app) llegaría a pydantic v1
    con el reloj ya congelado, y pydantic v1 define clases que heredan de date (conflicto de metaclase)."""
    for previo in ("pydantic", "pydantic.types"):
        try:
            importlib.import_module(previo)
        except Exception:  # noqa: BLE001 (no está instalado)
            pass
    if args.framework == "django":
        if args.settings:
            os.environ["DJANGO_SETTINGS_MODULE"] = args.settings
        import django

        django.setup()
    elif args.app:
        importlib.import_module(args.app.partition(":")[0])


def listar(args) -> int:
    adaptador = ADAPTADORES[args.framework](args)
    args.sembrar = None
    args.entrar = None
    args.sin_base = True
    adaptador.abrir()
    try:
        if args.rutas_de:
            res = rutas_de(adaptador, args.rutas_de)
            print(json.dumps(res, ensure_ascii=False, indent=1))
            return 0 if res else 3
        for r in adaptador.listar():
            vista = r.get("vista")
            nombre = f"{getattr(vista, '__module__', '?')}.{getattr(vista, '__qualname__', '?')}" if vista else "-"
            print(f"{r['ruta']}  {r.get('metodos') or ''}  {nombre}")
        return 0
    finally:
        adaptador.cerrar()


# ----------------------------------------------------------------------------------------------------------------
# Autoprueba
# ----------------------------------------------------------------------------------------------------------------

_APP_AUTOPRUEBA = '''
import random, uuid
from datetime import datetime, timezone
from flask import Flask, jsonify


def create_app(config=None):
    app = Flask(__name__)
    if config:
        app.config.update(config)

    @app.get("/datos")
    def datos():
        return jsonify(id=str(uuid.uuid4()), hora=datetime.now(timezone.utc).isoformat(), n=random.randint(1, 10**9),
                       csrf_token="abc123secreto")

    @app.get("/html")
    def html():
        return ('<form><input type="hidden" name="csrfmiddlewaretoken" value="Zx9Zx9Zx9Zx9Zx9Zx9Zx9Zx9Zx9Zx9Zx9Z">'
                f'<p>{uuid.uuid4()}</p></form>')

    @app.get("/redir")
    def redir():
        r = jsonify(ok=True)
        r.status_code = 302
        r.headers["Location"] = "/destino"
        r.set_cookie("sesion", "valor-secreto", httponly=True, samesite="Lax")
        return r

    @app.get("/roto")
    def roto():
        raise ValueError("vista rota")

    @app.get("/lenta")
    def lenta():
        import time
        time.sleep(60)
        return "tarde"

    return app
'''


def autoprueba() -> int:
    import subprocess

    fallos = []
    raiz = tempfile.mkdtemp(prefix="instantaneas_auto_")
    try:
        with open(os.path.join(raiz, "app_auto.py"), "w", encoding="utf-8") as f:
            f.write(_APP_AUTOPRUEBA)
        with open(os.path.join(raiz, "rutas.json"), "w", encoding="utf-8") as f:
            json.dump(["/datos", "/html", "/redir", "/roto"], f)
        entorno = dict(os.environ, PYTHONIOENCODING="utf-8",
                       PYTHONPATH=os.pathsep.join([raiz, os.environ.get("PYTHONPATH", "")]))

        def correr(salida, extra=()):
            return subprocess.run([sys.executable, os.path.abspath(__file__), "--framework", "flask",
                                   "--app", "app_auto:create_app", "--config-json", '{"TESTING": true}',
                                   "--rutas", "rutas.json", "--salida", salida, *extra], cwd=raiz, env=entorno,
                                  capture_output=True, text=True, encoding="utf-8", timeout=300)

        a = correr("s1")
        b = correr("s2")
        if a.returncode != 0 or b.returncode != 0:
            fallos.append(f"grabación: salida {a.returncode}/{b.returncode}: {a.stdout[-1500:]}{a.stderr[-1500:]}")
        else:
            d1 = os.path.join(raiz, "s1", "instantaneas")
            for n in sorted(os.listdir(d1)):
                if n == "indice.json":
                    continue
                with open(os.path.join(d1, n), encoding="utf-8") as x, \
                        open(os.path.join(raiz, "s2", "instantaneas", n), encoding="utf-8") as y:
                    if x.read() != y.read():
                        fallos.append(f"{n}: dos grabaciones distintas")
            with open(os.path.join(d1, "GET__datos__anonimo.json"), encoding="utf-8") as f:
                datos = json.load(f)
            # reloj y uuid fijados: en el JSON NO se tapan (se vería un cambio real); el CSRF sí
            cuerpo = datos["cuerpo"]
            if cuerpo["csrf_token"] != "<csrf>" or cuerpo["hora"] != "2026-01-01T12:00:00+00:00" or \
                    not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}", cuerpo["id"]):
                fallos.append(f"normalización JSON con reloj y uuid fijados: {cuerpo}")
            with open(os.path.join(d1, "GET__html__anonimo.json"), encoding="utf-8") as f:
                html = json.load(f)
            if "<csrf>" not in html["cuerpo"] or "<uuid>" in html["cuerpo"] or "Zx9" in html["cuerpo"]:
                fallos.append(f"normalización HTML: {html['cuerpo']}")
            with open(os.path.join(d1, "GET__redir__anonimo.json"), encoding="utf-8") as f:
                redir = json.load(f)
            ck = redir["cabeceras"]["set-cookie"]
            if redir["estado"] != 302 or redir["cabeceras"]["location"] != "/destino" or ck[0]["nombre"] != "sesion" \
                    or "valor-secreto" in json.dumps(redir):
                fallos.append(f"cabeceras: {redir['cabeceras']}")
            with open(os.path.join(d1, "GET__roto__anonimo.json"), encoding="utf-8") as f:
                roto = json.load(f)
            if roto["excepcion"] != {"tipo": "ValueError", "args": ["vista rota"]}:
                fallos.append(f"excepción de la vista: {roto}")
        # sin fijar nada, el JSON sí lleva marcadores (y se apuntan en «normalizado»)
        e = correr("s4", ["--fijar", ""])
        if e.returncode != 0:
            fallos.append(f"sin fijar: salida {e.returncode}")
        else:
            with open(os.path.join(raiz, "s4", "instantaneas", "GET__datos__anonimo.json"), encoding="utf-8") as f:
                d4 = json.load(f)
            if d4["cuerpo"]["id"] != "<uuid>" or d4["cuerpo"]["hora"] != "<fecha>" or \
                    not {"uuid", "fecha", "csrf"} <= set(d4["normalizado"]):
                fallos.append(f"sin fijar debía sustituir uuid y fecha: {d4['cuerpo']} {d4['normalizado']}")
        # debe fallar: aplicación que no se puede importar -> 4
        c = correr("s3", ["--app", "no_existe:create_app"])
        if c.returncode != 4:
            fallos.append(f"app inexistente debía salir 4 y salió {c.returncode}")
        # debe fallar: una vista que se cuelga -> tope por petición, salida 4
        with open(os.path.join(raiz, "rutas_lenta.json"), "w", encoding="utf-8") as f:
            json.dump(["/datos", "/lenta"], f)
        t = correr("s5", ["--rutas", "rutas_lenta.json", "--tope-peticion", "3"])
        if t.returncode != 4:
            fallos.append(f"vista colgada debía salir 4 por tope y salió {t.returncode}")
    finally:
        shutil.rmtree(raiz, ignore_errors=True)
    for f in fallos:
        print("FALLO:", f)
    print("autoprueba de instantaneas: " + ("BIEN" if not fallos else f"{len(fallos)} fallo(s)"))
    return 0 if not fallos else 1


def main(argv=None) -> int:
    _comun.utf8()
    p = argparse.ArgumentParser(description="Instantáneas HTTP normalizadas (contrato 2).")
    p.add_argument("--framework", choices=sorted(ADAPTADORES))
    p.add_argument("--app", help="flask/fastapi: paquete.modulo:create_app o paquete.modulo:app")
    p.add_argument("--settings", help="django: módulo de ajustes")
    p.add_argument("--config-json", default=None, help="flask: configuración para la fábrica")
    p.add_argument("--rutas", help="fichero JSON con las rutas")
    p.add_argument("--salida", help="carpeta (se escribe <salida>/instantaneas/)")
    p.add_argument("--modo", default="anonimo")
    p.add_argument("--sembrar", default=None)
    p.add_argument("--entrar", default=None)
    p.add_argument("--fijar", default="reloj,uuid,random")
    p.add_argument("--tope", type=float, default=900, help="tope total en segundos (salida 4 si se agota)")
    p.add_argument("--tope-peticion", type=float, default=120, help="tope por petición en segundos")
    p.add_argument("--raiz", default=None, help="raíz del proyecto (para el commit)")
    p.add_argument("--conservar-base", action="store_true", help="django: keepdb")
    p.add_argument("--sin-base", action="store_true", help="django: no crear bases de prueba")
    p.add_argument("--listar", action="store_true")
    p.add_argument("--rutas-de", default=None)
    p.add_argument("--lib", action="append", default=[], help="carpeta extra AL FINAL de sys.path (freezegun...)")
    p.add_argument("--puertos-locales", default=None,
                   help="puertos de 127.0.0.1 permitidos (red_cortada); sin la opción, los de CORTE_RED_PUERTOS_LOCALES "
                        "o, si no hay, cualquier puerto local; vacía, ninguno")
    p.add_argument("--autoprueba", action="store_true")
    p.add_argument("--version", action="version", version=VERSION)
    a = p.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    sys.path.insert(0, os.getcwd())
    for lib in a.lib:
        sys.path.append(os.path.abspath(lib))
    if not a.framework:
        p.print_usage(sys.stderr)
        return 2
    if a.framework in ("flask", "fastapi") and not a.app:
        print("falta --app", file=sys.stderr)
        return 2
    if a.listar or a.rutas_de:
        return listar(a)
    if not a.rutas or not a.salida:
        print("faltan --rutas y --salida", file=sys.stderr)
        return 2
    malos = [x for x in a.fijar.split(",") if x and x not in oro_plugin.Fijador.VALIDOS]
    if malos:
        print(f"--fijar no admite {malos}", file=sys.stderr)
        return 2
    return grabar(a)


if __name__ == "__main__":
    sys.exit(main())
