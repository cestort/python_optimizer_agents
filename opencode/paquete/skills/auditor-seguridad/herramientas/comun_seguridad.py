"""Lo común de las herramientas del auditor de seguridad: el formato del hallazgo (contrato 5, parte de herramienta),
las categorías de la investigación (tablas C, D, F y A), qué ficheros se esperan escanear, la escritura de JSON y el
sumidero de red (un oyente propio en 127.0.0.1:9041-9049 al que se apuntan los proxies de los escáneres para ver si
alguno intenta salir).

No es una herramienta: no tiene --autoprueba propia. Cada parte se prueba en la autoprueba de la herramienta que la
usa (escanear.py prueba el sumidero, la enumeración y el formato).
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import socket
import threading
import time
from pathlib import Path

VERSION_FORMATO = 1

#: Códigos de las tablas de la investigación (A_seguridad.md §3.1), con su nombre corto
CATEGORIAS = {
    "C1": "inyección SQL", "C2": "inyección de órdenes", "C3": "deserialización insegura",
    "C4": "eval/exec o plantilla desde texto del usuario", "C5": "secreto en el código",
    "C6": "valor inseguro por defecto (secreto de reserva o control que falla abierto)",
    "C7": "criptografía débil", "C8": "TLS sin verificar", "C9": "SSRF", "C10": "XXE", "C11": "dependencia vulnerable",
    "C12": "recorrido de rutas", "C15": "GET que cambia estado", "C16": "cabeceras de seguridad", "C17": "cookies",
    "C18": "trazas visibles", "C19": "CORS permisivo", "C20": "tamaño del cuerpo sin límite", "C21": "frecuencia",
    "C22": "IP tras un proxy", "C23": "texto renderizado sin escapar",
    "D-M5": "redirección abierta (?next=…); la tabla D la pone en marcha, aquí también se busca en el código",
    "D1": "check --deploy", "D2": "csrf_exempt", "D3": "mark_safe, |safe o autoescape off", "D4": "SQL crudo de Django",
    "D5": "vista sin autenticación", "D6": "DRF AllowAny", "D7": "escapejs en <script>", "D8": "DATA_UPLOAD_MAX_* a None",
    "F1": "depuración de Flask", "F2": "SECRET_KEY de Flask", "F3": "sin CSRF global en Flask",
    "F4": "render_template_string, Markup o autoescape apagado", "F5": "send_file con ruta del usuario",
    "F6": "cookie de sesión de Flask", "F7": "MAX_CONTENT_LENGTH sin poner",
    "A1": "FastAPI(debug=True)", "A2": "CORS * con credenciales", "A4": "JWT sin algoritmos fijos",
    "A6": "OpenAPI público", "A7": "autenticación por cookie sin CSRF", "A8": "--forwarded-allow-ips '*'",
    "sin_categoria": "no casa con ninguna fila de las tablas",
}

#: Carpetas que no son del proyecto (se anotan en «excluidos», no cuentan como saltadas). Además, toda carpeta que
#: tenga un pyvenv.cfg (un entorno virtual con cualquier nombre).
CARPETAS_EXCLUIDAS = [".git", ".hg", ".svn", "venv", ".venv", ".tox", ".nox", "node_modules", "__pycache__",
                      ".mypy_cache", ".pytest_cache", ".ruff_cache", "site-packages", ".eggs"]
EXT_PLANTILLAS = {".html", ".htm", ".jinja", ".jinja2", ".j2", ".djhtml", ".txt"}
DEPENDENCIAS = re.compile(r"^(requirements[\w.-]*\.txt|requirements\.in|Pipfile\.lock|poetry\.lock|uv\.lock|pdm\.lock|"
                          r"pylock(\.[\w-]+)?\.toml)$", re.I)
#: tamaño máximo de un fichero que se espera que lean todos los escáneres (semgrep se lanza con este límite)
MAX_BYTES = 20_000_000


#: Nombres de secreto, en español y en inglés (se buscan dentro del nombre, sin distinguir mayúsculas). Las reglas
#: propias de semgrep copian estas mismas expresiones; la autoprueba de escanear.py comprueba que no se separan.
RE_SECRETO = (r"(secret|passw|pwd|token|api_?key|apikey|private_?key|signing|salt|credential|jwt|clave|llave|"
              r"contrase(n|ñ)a|secreto|credencial|firma)")
#: Nombres con palabra de secreto que NO guardan un secreto (la URL del token, la duración de la clave…)
RE_NO_SECRETO = (r"(_url|_uri|_ttl|_timeout|_expire|_expires|_expiry|_len|_length|_type|_name|_header|_field|_param|"
                 r"_algorithm|_algoritmo|_nombre|_campo|_cabecera|_tipo|_longitud|_duracion|_caducidad|_expira|_min|"
                 r"_max|_file|_fichero|_path|_ruta|_dir|_prefix|_prefijo|_endpoint|_cookie_name)$")
#: Controles de seguridad (activarlos protege), en español y en inglés
RE_CONTROL = (r"(auth|login|csrf|ssl|tls|verify|verif|secure|signature|2fa|mfa|https|protect|enforce|require|"
              r"autentic|autoriz|comprob|exig|requer|proteg|segur|firma|acceso|permis)")
#: Interruptores que, encendidos, DESACTIVAN un control
RE_DESACTIVA = (r"(disable|skip|insecure|no|bypass|desactiv|deshabilit|omit|saltar|sin|ignor)(ar|ir|e|ed|ing|ado|ada|a)?[_-]?"
                r"(auth|login|csrf|ssl|tls|verify|verif|signature|2fa|mfa|https|check|autentic|autoriz|comprob|"
                r"verific|firma|seguridad|acceso|permis)")
#: Funciones de control (deciden si algo se permite), por su nombre
RE_FUNCION_CONTROL = (r"(auth|login|permi|verif|comprob|check|valid|autoriz|autentic|acceso|access|allow|require|"
                      r"requiere|exig|puede|tiene_|^es_|^is_|^has_|^can_|token|firma|signature|csrf|admin|rol)")


#: Segmentos de un nombre que dicen que guarda una ETIQUETA (un nombre de campo, de cabecera, un tipo), no un secreto:
#: CAMPO_CONTRASENA, CABECERA_TOKEN, TIPO_TOKEN, PASSWORD_FIELD_NAME. En cualquier posición del nombre.
SEGMENTOS_ETIQUETA = {"campo", "cabecera", "nombre", "tipo", "etiqueta", "field", "header", "name", "kind", "label",
                      "param", "parametro", "columna", "column", "attr", "atributo", "key_name", "formato", "format",
                      "regex", "patron", "pattern", "mensaje", "message", "msg", "texto", "text", "titulo", "title",
                      "ayuda", "help", "placeholder", "esquema", "scheme", "type", "modo", "mode"}
#: valores que son palabras de protocolo o esquemas, no secretos
PALABRAS_DE_PROTOCOLO = {"bearer", "basic", "digest", "token", "jwt", "oauth", "oauth2", "password", "secret", "apikey",
                         "api_key", "hmac", "none", "null", "true", "false", "changeit"}


def segmentos(nombre: str) -> list[str]:
    """CampoContrasena, CAMPO_CONTRASENA, campo-contrasena → [campo, contrasena]."""
    nombre = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", nombre)
    return [s for s in re.split(r"[_\-.\s]+", nombre.lower()) if s]


def es_nombre_secreto(nombre: str) -> bool:
    if not re.search(RE_SECRETO, nombre, re.I) or re.search(RE_NO_SECRETO, nombre, re.I):
        return False
    return not (set(segmentos(nombre)) & SEGMENTOS_ETIQUETA)


def entropia(v: str) -> float:
    import math
    from collections import Counter
    n = len(v)
    return -sum(c / n * math.log2(c / n) for c in Counter(v).values()) if n else 0.0


def parece_secreto(valor: str) -> bool:
    """Un literal con forma de secreto: no un nombre de variable o de clave, una URL, una plantilla, un nombre de
    cabecera (X-Api-Token), un esquema (bearer) ni una palabra corriente; con algo de entropía."""
    v = valor.strip()
    if len(v) < 6 or re.search(r"\s", v) or v.lower() in PALABRAS_DE_PROTOCOLO:
        return False
    if re.fullmatch(r"[a-z0-9]+(_[a-z0-9]+)+", v) or re.fullmatch(r"[A-Z][A-Z0-9_]+", v):
        return False                                       # un nombre de clave o de variable de entorno
    if v.startswith(("http://", "https://", "/", "{", "<", "%(", "$", "${", ".", "#")):
        return False
    if re.fullmatch(r"[A-Za-z]+(-[A-Za-z]+)+", v):
        return False                                       # un nombre de cabecera HTTP: X-Api-Token
    if re.fullmatch(r"[A-Za-z]+", v) and len(v) < 20 and not re.search(r"[a-z][A-Z]", v):
        return False                                       # una palabra corriente: password, Bearer, ADMIN
    return entropia(v) >= 2.5


# ----------------------------------------------------------------------------------------------------------------
# Tabla única de fuentes, saneadores y sumideros. La usan el motor de flujo de por_defecto.py (flujo.py) y las reglas
# taint de semgrep, que genera generar_reglas.py a partir de esta misma tabla (la autoprueba comprueba que el fichero
# de cada regla es el que sale de la tabla).
# ----------------------------------------------------------------------------------------------------------------
#: nombres de la petición y sus atributos que traen datos del usuario
NOMBRES_PETICION = ["request", "req", "peticion", "solicitud"]
ATRIBUTOS_FUENTE = ["args", "form", "values", "json", "data", "files", "cookies", "headers", "GET", "POST", "COOKIES",
                    "META", "body", "query_params", "path_params", "view_args", "query_string", "stream", "FILES"]
METODOS_FUENTE = ["get_json", "get_data", "json", "form", "body"]
#: decoradores de ruta: sus parámetros (salvo la petición, self y las dependencias) vienen del usuario
METODOS_RUTA = ["get", "post", "put", "patch", "delete", "route", "api_route", "websocket"]
#: comprobaciones que, aplicadas a un valor, lo dan por revisado desde ahí (por efecto): ruta.is_relative_to(BASE)
#: anclada al principio del nombre: is_safe_url, url_has_allowed_host_and_scheme, es_segura… pero no mark_safe
RE_COMPROBACION = (r"^(is_|es_|has_|tiene_|check|comprob|valid|verif|allowed|permit|url_has_allowed|url_is_safe|"
                   r"safe_url|startswith|relative_to|commonpath|urlparse|urlsplit)")
#: métodos que comprueban su RECEPTOR (ruta.is_relative_to(BASE), url.startswith("/")); is_valid() de un formulario no
METODOS_COMPROBACION_RECEPTOR = ["startswith", "is_relative_to", "relative_to"]

SUMIDEROS = {
    "ruta-de-fichero-del-usuario": {
        "categoria": "C12", "severidad": "ERROR",
        "mensaje": "Una ruta de fichero que sale de la petición llega a una apertura, lectura, envío o borrado. Alguien "
                   "puede pedir «../../» y leer (o borrar) cualquier fichero que el servidor alcance. Usa "
                   "send_from_directory o resuelve la ruta y comprueba que queda dentro de la carpeta permitida.",
        "llamadas": ["open", "io.open", "codecs.open", "aiofiles.open", "os.open", "send_file", "flask.send_file",
                     "FileResponse", "starlette.responses.FileResponse", "django.http.FileResponse", "os.remove",
                     "os.unlink", "os.rmdir", "os.rename", "os.listdir", "os.scandir", "os.stat", "shutil.rmtree",
                     "shutil.copy", "shutil.copyfile", "shutil.copytree", "shutil.move", "tarfile.open",
                     "zipfile.ZipFile", "pathlib.Path.open", "glob.glob"],
        "modulos": ["builtins", "io", "codecs", "aiofiles", "os", "shutil", "pathlib", "flask", "starlette",
                    "tarfile", "zipfile"],
        "metodos": ["open", "read_text", "read_bytes", "write_text", "write_bytes", "unlink", "rmdir", "iterdir"],
        "saneadores": ["secure_filename", "safe_join", "os.path.basename", "basename"],
        "comprobaciones": True,
    },
    "orden-de-shell": {
        "categoria": "C2", "severidad": "ERROR",
        "mensaje": "Una orden de shell lleva datos que no son fijos. Si alguno sale del usuario, puede añadir «; rm …» y "
                   "ejecutar lo que quiera en el servidor. Pasa la orden como lista, sin shell, o shlex.quote.",
        "llamadas": ["os.system", "os.popen", "os.popen2", "os.spawnl", "os.spawnlp", "os.spawnv", "os.spawnvp",
                     "os.execl", "os.execlp", "os.execv", "os.execvp", "subprocess.getoutput",
                     "subprocess.getstatusoutput", "asyncio.create_subprocess_shell", "commands.getoutput",
                     "pty.spawn"],
        "modulos": ["os", "subprocess", "asyncio", "pty"],
        "con_shell": ["subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
                      "subprocess.Popen"],
        "saneadores": ["shlex.quote", "pipes.quote"],
        "sin_fuente": True,          # también sin una fuente probada: basta con que la orden no sea un literal
    },
    "redireccion-abierta": {
        "categoria": "D-M5", "severidad": "WARNING",
        "mensaje": "El destino de una redirección sale de la petición sin comprobar que es de este sitio. Alguien manda "
                   "un enlace del sitio legítimo que lleva a una página suya. Usa url_has_allowed_host_and_scheme() o "
                   "acepta solo rutas relativas («/…» pero no «//…»).",
        "llamadas": ["redirect", "flask.redirect", "django.shortcuts.redirect", "HttpResponseRedirect",
                     "HttpResponsePermanentRedirect", "RedirectResponse", "starlette.responses.RedirectResponse"],
        "modulos": ["flask", "django", "starlette"],
        "palabras_clave": ["url", "location", "redirect_to"],
        "saneadores": ["url_for", "reverse", "reverse_lazy"],
        "comprobaciones": True,
    },
    "ssrf-con-url-del-usuario": {
        "categoria": "C9", "severidad": "WARNING",
        "mensaje": "El servidor hace una petición a una URL que sale del usuario. Alguien puede hacerle pedir servicios "
                   "internos (metadatos de la nube, la base, el panel de administración). Usa una lista de destinos.",
        "llamadas": ["requests.get", "requests.post", "requests.put", "requests.delete", "requests.head",
                     "requests.patch", "requests.request", "httpx.get", "httpx.post", "httpx.put", "httpx.delete",
                     "httpx.request", "httpx.stream", "urllib.request.urlopen", "urlopen", "urllib.request.Request",
                     "urllib3.request", "http.client.HTTPConnection", "http.client.HTTPSConnection"],
        "metodos_cliente": ["get", "post", "put", "delete", "patch", "head", "request", "fetch", "urlopen", "stream",
                            "ws_connect"],
        "modulos": ["requests", "httpx", "urllib.request", "aiohttp", "urllib3", "http.client"],
        "palabras_clave": ["url"],
        "saneadores": [],
        "comprobaciones": True,
    },
    "sql-con-datos-del-usuario": {
        "categoria": "C1", "severidad": "ERROR",
        "mensaje": "La sentencia SQL se construye con datos del usuario. Alguien puede leer, cambiar o borrar datos de "
                   "la base. Pasa los valores como parámetros (execute(sql, (valor,))).",
        "llamadas": ["text", "sqlalchemy.text", "RawSQL", "django.db.models.expressions.RawSQL"],
        "modulos": ["sqlite3", "sqlalchemy", "django"],
        "metodos": [],
        "metodos_argumento": ["execute", "executemany", "executescript", "raw", "extra", "exec_driver_sql"],
        "saneadores": ["int", "float", "uuid.UUID", "bool"],
        "comprobaciones": False,
    },
    "eval-con-datos-del-usuario": {
        "categoria": "C4", "severidad": "ERROR",
        "mensaje": "Se evalúa como código Python algo que sale del usuario: puede ejecutar lo que quiera en el servidor.",
        "llamadas": ["eval", "exec", "compile"],
        "modulos": ["builtins"],
        "saneadores": ["int", "float", "ast.literal_eval"],
        "comprobaciones": False,
    },
    "plantilla-con-datos-del-usuario": {
        "categoria": "F4", "severidad": "ERROR",
        "mensaje": "Una plantilla se construye con texto del usuario (SSTI): puede ejecutar código en el servidor. "
                   "Pasa los datos como variables de una plantilla fija.",
        "llamadas": ["render_template_string", "flask.render_template_string", "jinja2.Template",
                     "django.template.Template", "mako.template.Template", "Template", "Environment.from_string"],
        "metodos_argumento": ["from_string"],
        "saneadores": ["escape", "markupsafe.escape"],
        "comprobaciones": True,
        "modulos": ["flask", "jinja2", "django.template", "mako.template"],
    },
    "deserializacion-de-datos-del-usuario": {
        "categoria": "C3", "severidad": "ERROR",
        "mensaje": "Se deserializa con pickle, marshal o yaml sin SafeLoader algo que sale del usuario: puede ejecutar "
                   "código en el servidor. Usa JSON o yaml.safe_load.",
        "llamadas": ["pickle.loads", "pickle.load", "pickle.Unpickler", "cPickle.loads", "marshal.loads",
                     "marshal.load", "yaml.load", "yaml.unsafe_load", "yaml.load_all", "yaml.full_load",
                     "jsonpickle.decode", "dill.loads", "shelve.open"],
        "modulos": ["pickle", "marshal", "yaml", "jsonpickle", "dill"],
        "saneadores": [],
        "comprobaciones": False,
    },
    "html-sin-escapar-con-datos-del-usuario": {
        "categoria": "C23", "severidad": "WARNING",
        "mensaje": "Texto del usuario se marca como HTML seguro o se devuelve como HTML sin escapar (XSS): alguien puede "
                   "meter un <script> que corre con la sesión de quien mira la página.",
        "llamadas": ["mark_safe", "django.utils.safestring.mark_safe", "Markup", "markupsafe.Markup",
                     "HTMLResponse", "starlette.responses.HTMLResponse", "SafeString"],
        # escapar antes de marcar como seguro es el patrón correcto: format_html, escape, Markup.escape…
        "saneadores": ["escape", "html.escape", "markupsafe.escape", "Markup.escape", "markupsafe.Markup.escape",
                       "django.utils.html.escape", "conditional_escape", "format_html", "format_html_join",
                       "strip_tags", "bleach.clean", "nh3.clean"],
        "modulos": ["django.utils.safestring", "markupsafe", "starlette"],
        "comprobaciones": False,
    },
    "xml-de-datos-del-usuario": {
        "categoria": "C10", "severidad": "WARNING",
        "mensaje": "Se analiza como XML algo que sale del usuario con un analizador que puede resolver entidades o "
                   "cargar la DTD (XXE: leer ficheros del servidor, pedir URLs internas, agotar la memoria). Usa "
                   "defusedxml, o lxml con XMLParser(resolve_entities=False, no_network=True).",
        "llamadas": ["lxml.etree.fromstring", "lxml.etree.XML", "lxml.etree.parse", "lxml.etree.iterparse",
                     "lxml.objectify.fromstring", "lxml.objectify.XML", "lxml.objectify.parse",
                     "xml.dom.minidom.parseString", "xml.dom.minidom.parse", "xml.dom.pulldom.parseString",
                     "xml.dom.pulldom.parse", "xml.sax.parseString", "xml.sax.parse",
                     "xml.etree.ElementTree.fromstring", "xml.etree.ElementTree.XML", "xml.etree.ElementTree.parse",
                     "xml.etree.cElementTree.fromstring", "xmltodict.parse"],
        "saneadores": [],
        "comprobaciones": False,
        "modulos": ["lxml.etree", "lxml.objectify", "xml.dom.minidom", "xml.dom.pulldom", "xml.sax",
                    "xml.etree.ElementTree"],
    },
    "jwt-algoritmo-de-la-entrada": {
        "categoria": "A4", "severidad": "ERROR",
        "mensaje": "El algoritmo con que se valida el JWT sale del propio token (get_unverified_header) o de la "
                   "petición: quien hace el token decide cómo se comprueba. Fija algorithms=[\"HS256\"] en el código.",
        "llamadas": [],
        "palabras_clave_de": {"jwt.decode": ["algorithms"], "jose.jwt.decode": ["algorithms"],
                              "decode": ["algorithms"]},
        "fuentes_extra": ["jwt.get_unverified_header", "get_unverified_header", "jws.get_unverified_header",
                          "jose.jwt.get_unverified_header"],
        "modulos": ["jwt", "jose.jwt"],
        "saneadores": [],
        "comprobaciones": False,
    },
}


def rel_posix(ruta: str | os.PathLike, raiz: Path) -> str:
    """Ruta relativa a la raíz, con barras /. Acepta rutas relativas al directorio de la raíz o absolutas."""
    p = Path(ruta)
    if not p.is_absolute():
        p = raiz / p
    try:
        return Path(os.path.relpath(os.path.normpath(str(p)), str(raiz))).as_posix()
    except ValueError:                                     # otra unidad en Windows
        return Path(p).as_posix()


def clave(rel: str) -> str:
    """Para comparar rutas: en Windows, sin distinguir mayúsculas."""
    return os.path.normcase(rel.replace("/", os.sep)).replace(os.sep, "/")


def enumerar(raiz: Path) -> dict:
    """Qué ficheros del proyecto debería leer cada escáner. Devuelve rutas relativas posix."""
    py, plantillas, texto, deps, excluidos = [], [], [], [], []
    for actual, carpetas, ficheros in os.walk(raiz):
        base = Path(actual)
        quedan = []
        for c in sorted(carpetas):
            d = base / c
            if c in CARPETAS_EXCLUIDAS or (d / "pyvenv.cfg").exists():
                excluidos.append(rel_posix(d, raiz))
            elif d.is_symlink():
                excluidos.append(rel_posix(d, raiz) + " (enlace)")
            else:
                quedan.append(c)
        carpetas[:] = quedan
        for f in sorted(ficheros):
            p = base / f
            if p.is_symlink():
                continue
            rel = rel_posix(p, raiz)
            texto.append(rel)
            if p.suffix == ".py":
                py.append(rel)
            elif p.suffix.lower() in EXT_PLANTILLAS:
                plantillas.append(rel)
            if DEPENDENCIAS.match(f):
                deps.append(rel)
    return {"py": py, "plantillas": plantillas, "texto": texto, "dependencias": deps, "excluidos": excluidos}


def globs_excluidos(excluidos: list[str]) -> list[str]:
    """Las carpetas excluidas como patrones para los escáneres que aceptan globs."""
    nombres = sorted(set(CARPETAS_EXCLUIDAS))
    rutas = sorted({e.split(" (")[0] for e in excluidos if e.split(" (")[0].split("/")[-1] not in CARPETAS_EXCLUIDAS})
    return nombres + rutas


def hallazgo(regla: str, herramienta: str, conjunto: str | None, fichero: str, linea: int, categoria: str,
             orden: list[str], version: str, salida: str, **extra) -> dict:
    """El formato mínimo fijo que lee el banco (no se quitan ni se renombran estos campos)."""
    # una AUSENCIA (algo que debería estar y no está) va con «linea»: null y «ausencia»: true
    ausencia = linea is None
    h = {"id": f"{regla}:{fichero}:{'ausente' if ausencia else int(linea)}", "regla": regla,
         "herramienta": herramienta, "conjunto_reglas": conjunto, "fichero": fichero,
         "linea": None if ausencia else int(linea), "categoria": categoria, "prioridad": None, "triaje": "sin_triar",
         "fuente": {"orden": list(orden), "version": version, "salida": salida[:2000]}, "ficha": None}
    if ausencia:
        h["ausencia"] = True
    h.update(extra)
    return h


def documento(raiz: Path, hallazgos: list[dict], **extra) -> dict:
    d = {"version": VERSION_FORMATO, "raiz": raiz.as_posix(), "app": raiz.name, "hallazgos": hallazgos}
    d.update(extra)
    return d


def escribir_json(ruta: Path, datos) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".parcial")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8",
                   newline="\n")
    os.replace(tmp, ruta)


def leer_config(ruta: Path) -> dict:
    """Configuración en JSON, leída con utf-8-sig (el BOM de Windows no se come la primera clave)."""
    return json.loads(Path(ruta).read_text(encoding="utf-8-sig"))


def dentro_de(hijo: Path, padre: Path) -> bool:
    try:
        hijo.resolve().relative_to(padre.resolve())
        return True
    except ValueError:
        return False


def coincide(rel: str, patrones: list[str]) -> bool:
    return any(fnmatch.fnmatch(rel, p) or rel.startswith(p.rstrip("/") + "/") for p in patrones)


# ----------------------------------------------------------------------------------------------------------------
# Sumidero de red: los escáneres corren con HTTP(S)_PROXY apuntando aquí. Lo que respete el proxy y quiera salir,
# llega a este oyente, se apunta y se corta. No ve lo que ignora el proxy (DNS directo, sockets propios).
# ----------------------------------------------------------------------------------------------------------------
class Sumidero:
    PUERTOS = range(9041, 9050)

    def __init__(self):
        self.intentos: list[dict] = []
        self.puerto = None
        self._srv = None
        self._parar = threading.Event()

    def __enter__(self):
        for p in self.PUERTOS:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                s.bind(("127.0.0.1", p))
            except OSError:
                s.close()
                continue
            s.listen(16)
            s.settimeout(0.2)
            self._srv, self.puerto = s, p
            break
        else:
            raise RuntimeError("los puertos 9041-9049 están ocupados: no hay sumidero de red")
        threading.Thread(target=self._bucle, daemon=True).start()
        return self

    def _bucle(self):
        while not self._parar.is_set():
            try:
                c, _ = self._srv.accept()
            except (socket.timeout, OSError):
                continue
            try:
                c.settimeout(1)
                datos = c.recv(512).decode("latin-1", "replace")
                self.intentos.append({"hora": time.strftime("%H:%M:%S"), "peticion": datos.split("\r\n", 1)[0][:200]})
                c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                self.intentos.append({"hora": time.strftime("%H:%M:%S"), "peticion": "(conexión sin datos)"})
            finally:
                c.close()

    def entorno(self) -> dict:
        u = f"http://127.0.0.1:{self.puerto}"
        return {"HTTP_PROXY": u, "HTTPS_PROXY": u, "http_proxy": u, "https_proxy": u, "ALL_PROXY": u, "all_proxy": u,
                "NO_PROXY": "", "no_proxy": ""}

    def __exit__(self, *a):
        self._parar.set()
        if self._srv is not None:
            self._srv.close()
