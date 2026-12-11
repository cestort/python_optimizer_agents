"""Adaptador de <PROYECTO> para los agentes de código (red de pruebas, verificador…). Lo escribe el preparador.

Caso: aplicación con servidor, base de datos de prueba y datos inventados, en una carpeta de trabajo FUERA del
repositorio:
  <carpeta de trabajo>/
    adaptador_<proyecto>.py   este fichero
    entorno.sh                variables del servidor de prueba (export A=b …), sin secretos reales
    entorno_pruebas.sh        variables de las PRUEBAS del proyecto (otra base: las pruebas vacían tablas)
    servidor.py               (Flask) plantilla servidor_flask.py · (FastAPI) plantilla servidor_fastapi.py
    guardia_red.py            corta la red en el propio proceso del servidor
    rutas.json                {nombre: ruta}: las rutas que responden a GET, comprobadas (comprobar_adaptador.py)
    sesiones.json             cómo se entra en cada modo (ver sesiones.ejemplo.json)
    COMO_ARRANCAR.md
El modo de sesión de cada ruta: manda el SUFIJO del nombre («__anonimo», «__otro_usuario»…); si no lleva, el PREFIJO
(«admin__»…, en "prefijos" de sesiones.json); si tampoco, el modo principal.

Variables para usar otra copia, otro puerto u otra carpeta sin tocar el fichero:
  <PREFIJO>_RAIZ=<copia servida>
  <PREFIJO>_BASE=http://127.0.0.1:<puerto>   o solo el puerto: <PREFIJO>_PUERTO=<n> o ADAPTADOR_PUERTO=<n>
  <PREFIJO>_REGISTROS=<carpeta> o ADAPTADOR_REGISTROS=<carpeta>   servidor_<puerto>.log y la base de ese puerto
  <PREFIJO>_BASE_COMPARTIDA=1   usar la base sembrada tal cual, sin copia por puerto (no con dos servidores)
  REUTILIZAR_SERVIDOR=1         usar el servidor que ya escucha en el puerto

Lo que ofrece a las herramientas:
  rutas(patrones) → [(nombre, url)]       (paginas() es el mismo, por compatibilidad)
  arrancar() / parar()
  sesion(modo) → {"cookies": {…}, "cabeceras": {…}}    (cookies de sesión o «Authorization: Bearer …»)
  pedir(ruta_o_nombre, metodo="GET", cuerpo=None, json_=None, modo=None) → (estado, cabeceras, bytes), sin seguir
        redirecciones y con la sesión del modo de esa ruta
  RUIDO: lo que cambia solo entre arranques (fechas, tokens) para normalizar las instantáneas HTTP
"""
import http.cookiejar
import json
import os
import re
import sqlite3
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent
PREFIJO = "PROYECTO"                                   # para las variables de entorno: PROYECTO_RAIZ, PROYECTO_BASE…
_env = os.environ.get
#: Lo que se sirve.
RAIZ = Path(_env(f"{PREFIJO}_RAIZ") or AQUI / "repo").resolve()
PUERTO_POR_DEFECTO = 9001
BASE = _env(f"{PREFIJO}_BASE") or \
    f"http://127.0.0.1:{_env(f'{PREFIJO}_PUERTO') or _env('ADAPTADOR_PUERTO') or PUERTO_POR_DEFECTO}"
PUERTO = urllib.parse.urlparse(BASE).port
REGISTROS = Path(_env(f"{PREFIJO}_REGISTROS") or _env("ADAPTADOR_REGISTROS") or AQUI / "registros").resolve()
#: Orden de arranque, con las variables de entorno.sh. {puerto} se sustituye.
#: Django:  [python, "manage.py", "runserver", "127.0.0.1:{puerto}", "--noreload"]  (CWD_ARRANQUE: donde está manage.py)
#: Flask:   [python, str(AQUI / "servidor.py"), "{puerto}"]  (plantilla servidor_flask.py; CWD: la carpeta de trabajo)
#: FastAPI: [python, str(AQUI / "servidor.py"), "{puerto}"]  (plantilla servidor_fastapi.py, uvicorn sin recarga;
#:          CWD: la carpeta desde la que la app lee sus ficheros relativos, p. ej. el backend servido)
ARRANQUE = [str(AQUI / "venv" / "Scripts" / "python.exe"), "manage.py", "runserver", "127.0.0.1:{puerto}", "--noreload"]
CWD_ARRANQUE = RAIZ
#: Ruta que responde sin sesión, para saber si el servidor está arriba.
SONDA = "/"

#: Una base por puerto: dos servidores (el antes y el después) no comparten datos ni bloqueos.
#: SQLite: {"tipo": "sqlite", "plantilla": AQUI / "datos" / "p.db", "variable": "DATABASE_URL", "url": "sqlite:///{ruta}"}
#:   (copia de la sembrada con la API de backup, sirve en modo WAL)
#: Postgres en contenedor: {"tipo": "postgres", "contenedor": "<proyecto>_prueba_db", "plantilla": "<base sembrada>",
#:   "usuario": "postgres", "variable": "DATABASE_URL", "url": "postgresql://postgres:<clave de prueba>@127.0.0.1:<p>/{nombre}"}
#:   (CREATE DATABASE p_<puerto> TEMPLATE <sembrada>; nadie puede estar conectado a la sembrada)
BASE_DATOS = None

RUTAS = json.loads((AQUI / "rutas.json").read_text(encoding="utf-8-sig"))
SESIONES = json.loads((AQUI / "sesiones.json").read_text(encoding="utf-8-sig")) if (AQUI / "sesiones.json").exists() else {}
#: Lo que cambia solo entre arranques o bases (no es un cambio del código): se sustituye por un marcador al comparar
#: respuestas. {"fecha_iso": r"\d{4}-\d{2}-\d{2}T[\d:.]+(?:Z|[+-]\d{2}:?\d{2})?", "token": r"eyJ[\w-]+\.[\w-]+\.[\w-]+"}
RUIDO = {}
#: Rutas que deben dar otro estado que 200: {"errores__404": 404, "usuarios__anonimo": 401}.
_EE = AQUI / "estados_esperados.json"
ESTADOS_ESPERADOS = json.loads(_EE.read_text(encoding="utf-8-sig")) if _EE.exists() else {}

_proceso = None
_sesiones = {}
_marca_sesiones = None


def _cortar(codigo, mensaje):
    """2 configuración (un puerto ocupado), 4 el servidor o la sesión no están listos."""
    import sys
    print(mensaje, file=sys.stderr, flush=True)
    raise SystemExit(codigo)


def modo_de(nombre):
    for sufijo, modo in SESIONES.get("sufijos", {}).items():
        if (nombre or "").endswith(sufijo):
            return modo
    for prefijo, modo in SESIONES.get("prefijos", {}).items():
        if (nombre or "").startswith(prefijo):
            return modo
    return SESIONES.get("principal", "principal")


def rutas(patrones=None):
    nombres = [n for n in RUTAS if not patrones
               or any(n == p or (p.endswith("*") and n.startswith(p[:-1])) for p in patrones)]
    return [(n, BASE + RUTAS[n]) for n in nombres]


paginas = rutas


def _marca_arranque():
    return REGISTROS / f"servidor_{PUERTO}.arranque"


def _sesiones_al_dia():
    """Si el servidor se reinició desde que se abrieron las sesiones, se vuelve a entrar (sesión en el servidor)."""
    global _marca_sesiones
    m = _marca_arranque()
    actual = m.stat().st_mtime if m.exists() else None
    if _sesiones and actual is not None and actual != _marca_sesiones:
        _abrir_todas()


def sesion(modo):
    _sesiones_al_dia()
    return _sesiones.get(modo) or {"cookies": {}, "cabeceras": {}}


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def pedir(ruta_o_nombre, metodo="GET", cuerpo=None, json_=None, modo=None, cabeceras=None, tope=30):
    """Una petición con la sesión del modo (el de la ruta si no se da), sin seguir redirecciones."""
    nombre = ruta_o_nombre if ruta_o_nombre in RUTAS else None
    ruta = RUTAS[nombre] if nombre else ruta_o_nombre
    s = sesion(modo or modo_de(nombre))
    h = dict(s.get("cabeceras", {}))
    if s.get("cookies"):
        h["Cookie"] = "; ".join(f"{k}={v}" for k, v in s["cookies"].items())
    datos = None
    if json_ is not None:
        datos, h["Content-Type"] = json.dumps(json_).encode(), "application/json"
    elif cuerpo is not None:
        datos = cuerpo if isinstance(cuerpo, bytes) else urllib.parse.urlencode(cuerpo).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    h.update(cabeceras or {})
    abrir = urllib.request.build_opener(_SinRedireccion).open
    try:
        r = abrir(urllib.request.Request(BASE + ruta, data=datos, method=metodo, headers=h), timeout=tope)
        return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def _entorno():
    """Las variables de entorno.sh (export A=b …), sin bash. Entiende ${VAR:-defecto}: manda lo que ya esté puesto."""
    env = dict(os.environ)
    f = AQUI / "entorno.sh"
    if f.exists():
        for linea in f.read_text(encoding="utf-8-sig").splitlines():
            if linea.startswith("export "):
                for k, v in re.findall(r"(\w+)=('[^']*'|\"[^\"]*\"|\S+)", linea[7:]):
                    v = v.strip("'\"")
                    v = re.sub(r"\$\{(\w+):-([^}]*)\}", lambda m: env.get(m.group(1)) or m.group(2), v)
                    v = re.sub(r"\$\{?(\w+)\}?", lambda m: env.get(m.group(1), ""), v)
                    env[k] = v
    env[f"{PREFIJO}_RAIZ"] = str(RAIZ)
    env["ADAPTADOR_RAIZ"] = str(RAIZ)                  # la leen servidor.py (Flask y FastAPI)
    env.setdefault("PYTHONUNBUFFERED", "1")
    return env


def _preparar_base(env):
    if not BASE_DATOS or _env(f"{PREFIJO}_BASE_COMPARTIDA") == "1" or _env("ADAPTADOR_BASE_COMPARTIDA") == "1":
        return
    if BASE_DATOS.get("tipo", "sqlite") == "postgres":
        nombre = f"p_{PUERTO}"
        psql = ["docker", "exec", BASE_DATOS["contenedor"], "psql", "-U", BASE_DATOS.get("usuario", "postgres"),
                "-v", "ON_ERROR_STOP=1", "-c"]
        for sql in (f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)',
                    f'CREATE DATABASE "{nombre}" TEMPLATE "{BASE_DATOS["plantilla"]}"'):
            r = subprocess.run(psql + [sql], capture_output=True, text=True)
            if r.returncode:
                _cortar(4, f"Base por puerto: «{sql}» falló: {r.stderr.strip()[:300]} (¿alguien conectado a la "
                           f"sembrada {BASE_DATOS['plantilla']}?)")
        env[BASE_DATOS["variable"]] = BASE_DATOS["url"].format(nombre=nombre)
        return
    destino = REGISTROS / f"base_{PUERTO}.db"
    for extra in ("", "-wal", "-shm", "-journal"):
        Path(str(destino) + extra).unlink(missing_ok=True)
    import shutil
    import tempfile
    plantilla = Path(BASE_DATOS["plantilla"])
    wal = Path(str(plantilla) + "-wal")
    temporal = None
    if wal.exists() and wal.stat().st_size > 0:
        temporal = Path(tempfile.mkdtemp(prefix="copia_sqlite_", dir=str(REGISTROS)))
        shutil.copy2(plantilla, temporal / plantilla.name)
        shutil.copy2(wal, temporal / wal.name)
        origen = sqlite3.connect(str(temporal / plantilla.name))
    else:
        origen = sqlite3.connect(f"file:{plantilla.as_posix()}?immutable=1", uri=True)
    copia = sqlite3.connect(str(destino))
    try:
        origen.backup(copia)
    finally:
        copia.close()
        origen.close()
        if temporal:
            shutil.rmtree(temporal, ignore_errors=True)
    env[BASE_DATOS["variable"]] = BASE_DATOS["url"].format(ruta=destino.as_posix())


def _responde():
    try:
        urllib.request.urlopen(BASE + SONDA, timeout=2)
        return True
    except urllib.error.HTTPError:
        return True
    except Exception:  # noqa: BLE001
        return False


def _abrir_sesion(modo, pasos):
    """Ejecuta los pasos de un modo (sesiones.json) con urllib y devuelve {"cookies": …, "cabeceras": …}.

    Cada paso: {get: ruta} | {post: ruta, campos: {...}} | {post_json: ruta, cuerpo: {...}} |
               {token: ruta, campos: {...}, campo_token: "access_token", esquema: "Bearer"}  (OAuth2 de contraseña:
               un POST de formulario que devuelve JSON con el token; queda como cabecera Authorization)
    y además:
      csrf_campo          campo del token CSRF en el formulario (Django: csrfmiddlewaretoken, por defecto; "" = ninguno)
      csrf_html           expresión con un grupo que saca el token del HTML del formulario
      get_antes           false si la ruta solo admite POST
      espera_redireccion  por defecto sí en un "post"; false si ese paso no redirige nunca
      comprobar           ruta que, tras el paso, debe dar 200 sin redirigir
    """
    tarro = http.cookiejar.CookieJar()
    cabeceras = {}
    abrir = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(tarro)).open
    sin_redir = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(tarro), _SinRedireccion).open
    csrf_cookie = lambda: next((c.value for c in tarro if c.name.lower() in ("csrftoken", "xsrf-token", "csrf_token")), "")  # noqa: E731
    for n, paso in enumerate(pasos, 1):
        try:
            if "get" in paso:
                abrir(urllib.request.Request(BASE + paso["get"], headers=cabeceras), timeout=20).read()
            elif "token" in paso:
                datos = urllib.parse.urlencode(paso.get("campos", {})).encode()
                r = abrir(urllib.request.Request(BASE + paso["token"], data=datos, method="POST", headers={
                    "Content-Type": "application/x-www-form-urlencoded"}), timeout=20)
                valor = json.loads(r.read().decode("utf-8")).get(paso.get("campo_token", "access_token"))
                if not valor:
                    _cortar(4, f"Sesión {modo}: el paso {n} ({paso['token']}) no devolvió "
                               f"{paso.get('campo_token', 'access_token')}")
                cabeceras["Authorization"] = f"{paso.get('esquema', 'Bearer')} {valor}"
            else:
                destino = paso.get("post") or paso.get("post_json")
                token = ""
                if paso.get("get_antes", "post" in paso):
                    html = abrir(BASE + destino, timeout=20).read().decode("utf-8", "replace")
                    if paso.get("csrf_html"):
                        m = re.search(paso["csrf_html"], html)
                        if not m:
                            _cortar(4, f"Sesión {modo}: el paso {n} no encuentra el token (csrf_html) en {destino}")
                        token = m.group(1)
                token = token or csrf_cookie()
                if "post_json" in paso:
                    datos, tipo = json.dumps(paso.get("cuerpo", {})).encode(), "application/json"
                else:
                    campos = dict(paso.get("campos", {}))
                    campo = paso.get("csrf_campo", "csrfmiddlewaretoken")
                    if campo:
                        campos.setdefault(campo, token)
                    datos, tipo = urllib.parse.urlencode(campos).encode(), "application/x-www-form-urlencoded"
                try:
                    r = sin_redir(urllib.request.Request(BASE + destino, data=datos, method="POST", headers={
                        "Content-Type": tipo, "X-CSRFToken": token, "CSRF-Token": token, "Referer": BASE + destino,
                        **cabeceras}), timeout=20)
                    codigo = r.status
                    r.read()
                except urllib.error.HTTPError as e:
                    codigo = e.code
                    if codigo not in (301, 302, 303, 307, 308):
                        raise
                if paso.get("espera_redireccion", "post" in paso) and codigo not in (301, 302, 303, 307, 308):
                    _cortar(4, f"Sesión {modo}: el paso {n} ({destino}) devolvió {codigo} sin redirigir: el usuario "
                               f"o la contraseña de prueba no entran (¿se sembró la base?). Si ese paso no redirige "
                               f'nunca, ponle "espera_redireccion": false.')
            if paso.get("comprobar"):
                try:
                    r = sin_redir(urllib.request.Request(BASE + paso["comprobar"], headers=cabeceras), timeout=20)
                    codigo = r.status
                except urllib.error.HTTPError as e:
                    codigo = e.code
                if codigo != 200:
                    _cortar(4, f"Sesión {modo}: tras el paso {n}, {paso['comprobar']} da {codigo}: no entró")
        except urllib.error.HTTPError as e:
            visible = {k: v for k, v in paso.items() if k not in ("campos", "cuerpo")}
            _cortar(4, f"Sesión {modo}: falla el paso {n} ({visible}): {e.code} {e.reason}. Si es un 405 en el GET "
                       f'previo, ponle "get_antes": false.')
    return {"cookies": {c.name: c.value for c in tarro}, "cabeceras": cabeceras}


def _abrir_todas():
    global _marca_sesiones
    m = _marca_arranque()
    _marca_sesiones = m.stat().st_mtime if m.exists() else None
    for modo, pasos in SESIONES.get("modos", {}).items():
        _sesiones[modo] = _abrir_sesion(modo, pasos)


def arrancar():
    global _proceso
    if _responde():
        if os.environ.get("REUTILIZAR_SERVIDOR") != "1":
            _cortar(2, f"Ya hay algo escuchando en {BASE}. Si es tu servidor, lanza con REUTILIZAR_SERVIDOR=1; si no, "
                       f"usa otro puerto ({PREFIJO}_PUERTO o ADAPTADOR_PUERTO).")
    else:
        REGISTROS.mkdir(parents=True, exist_ok=True)
        env = _entorno()
        _preparar_base(env)
        orden = [a.replace("{puerto}", str(PUERTO)) for a in ARRANQUE]
        registro = open(REGISTROS / f"servidor_{PUERTO}.log", "a", encoding="utf-8", errors="replace")
        _proceso = subprocess.Popen(orden, cwd=str(CWD_ARRANQUE), env=env, stdout=registro, stderr=subprocess.STDOUT)
        for _ in range(120):
            if _responde():
                break
            if _proceso.poll() is not None:
                _cortar(4, f"El servidor terminó al arrancar (código {_proceso.returncode}): mira "
                           f"{REGISTROS / f'servidor_{PUERTO}.log'}")
            time.sleep(1)
        else:
            parar()
            _cortar(4, f"No responde en {BASE}")
        _marca_arranque().write_text(f"{time.time()}\n", encoding="utf-8")
    try:
        _abrir_todas()
    except BaseException:
        parar()
        raise


def parar():
    global _proceso
    if _proceso:
        if os.name == "nt":                # el python.exe de un venv es un lanzador: hay que cerrar el árbol entero
            subprocess.run(["taskkill", "/PID", str(_proceso.pid), "/T", "/F"], capture_output=True)
        else:
            _proceso.terminate()
        _proceso.wait(timeout=20)
        _proceso = None
