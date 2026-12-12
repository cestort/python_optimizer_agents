"""Autoprueba de ajustes.py (python ajustes.py --autoprueba). Proyectos mínimos propios en una carpeta temporal, uno
por proceso (Django se configura una sola vez por proceso). Necesita Django, Flask, flask-cors, Flask-WTF y FastAPI en
el Python que la corre. No usa la red: el ajuste que intenta conectar al importar apunta a 192.0.2.1 (TEST-NET-1,
RFC 5737, no se enruta) y tiene que cortarse en menos de 1 s; sin el corte tardaría los 5 s de su tope.

Códigos: 0 bien · 4 algún caso falla.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CLAVE_LARGA = "autoprueba-clave-larga-AbCdEfGhIjKlMnOpQrStUvWxYz-0123456789"   # inventada, sin formato de proveedor
CLAVE_CONOCIDA = "changeme-autoprueba"

DJ_INSEGURO = '''import socket
import time

_t0 = time.time()
try:
    socket.create_connection(("192.0.2.1", 80), timeout=5)
except OSError as e:
    CORTE = str(e)
SEGUNDOS_CONEXION = time.time() - _t0

INSTALLED_APPS = ["django.contrib.contenttypes", "django.contrib.auth", "django.contrib.sessions"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware"]
ROOT_URLCONF = "proyecto.urls"
DATABASES = {}
USE_TZ = True
SECRET_KEY = "corta"
ALLOWED_HOSTS = []
DEBUG = True
'''
DJ_SEGURO = f'''INSTALLED_APPS = ["django.contrib.contenttypes", "django.contrib.auth", "django.contrib.sessions"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "proyecto.urls"
DATABASES = {{}}
USE_TZ = True
DEBUG = False
SECRET_KEY = "{CLAVE_LARGA}"
ALLOWED_HOSTS = ["app.ejemplo.invalid"]
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
X_FRAME_OPTIONS = "DENY"
'''
FL_INSEGURO = f'''from flask import Flask
from flask_cors import CORS


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "{CLAVE_CONOCIDA}"
    app.config["DEBUG"] = True
    CORS(app, supports_credentials=True)
    return app
'''
FL_SEGURO = f'''from flask import Flask
from flask_cors import CORS
from flask_wtf.csrf import CSRFProtect


def create_app():
    app = Flask(__name__)
    app.config.update(SECRET_KEY="{CLAVE_LARGA}", SESSION_COOKIE_SECURE=True, SESSION_COOKIE_SAMESITE="Lax",
                      MAX_CONTENT_LENGTH=1_000_000)
    CSRFProtect(app)
    CORS(app, origins=["https://app.ejemplo.invalid"], supports_credentials=True)
    return app
'''
FL_CORS_ILEGIBLE = FL_SEGURO.replace("    return app\n", '''    def cors_after_request(respuesta):
        return respuesta
    app.after_request(cors_after_request)
    return app
''').replace('    CORS(app, origins=["https://app.ejemplo.invalid"], supports_credentials=True)\n', "")
FA_INSEGURO = '''from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(debug=True)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True)
'''
FA_SEGURO = '''from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=["https://app.ejemplo.invalid"], allow_credentials=True)
'''
NO_IMPORTA = "import modulo_que_no_existe_de_prueba\napp = None\n"
FA_MONTADA = FA_SEGURO + """from starlette.applications import Starlette

admin = FastAPI(debug=True, openapi_url=None, docs_url=None, redoc_url=None)
app.mount("/admin", admin)
estatica = Starlette(debug=True)
app.mount("/otra", estatica)
"""
FL_MONTADA = FL_SEGURO.replace("    return app\n", """    from werkzeug.middleware.dispatcher import DispatcherMiddleware
    admin = Flask("admin")
    admin.config.update(SECRET_KEY="otra-clave-larga-de-prueba-0123456789", DEBUG=True, SESSION_COOKIE_SECURE=True,
                        SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=1000)
    CSRFProtect(admin)
    app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {"/admin": admin})
    return app
""")
DJ_FALTA = DJ_SEGURO.replace(f'SECRET_KEY = "{CLAVE_LARGA}"', 'import os\nSECRET_KEY = os.environ["CLAVE_DJANGO_DE_PRUEBA"]')
FA_FALTA = """from fastapi import FastAPI
from pydantic_settings import BaseSettings


class Ajustes(BaseSettings):
    clave_obligatoria_de_prueba: str


ajustes = Ajustes()
app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
"""


def proyecto(tmp: Path, nombre: str, ficheros: dict[str, str]) -> Path:
    p = tmp / nombre
    for rel, texto in ficheros.items():
        (p / rel).parent.mkdir(parents=True, exist_ok=True)
        (p / rel).write_text(texto, encoding="utf-8")
    return p


def lanzar(raiz: Path, salida: Path, *args: str) -> tuple[int, dict, str]:
    p = subprocess.run([sys.executable, str(AQUI / "ajustes.py"), "--raiz", str(raiz), "--salida", str(salida), *args],
                       cwd=str(raiz), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                       env={**__import__("os").environ, "PYTHONDONTWRITEBYTECODE": "1"})
    datos = json.loads(salida.read_text(encoding="utf-8")) if salida.exists() else {}
    return p.returncode, datos, p.stdout + p.stderr


def correr() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="autoprueba_ajustes_"))
    fallos, bien = [], []

    def comprobar(nombre, cond, detalle=""):
        (bien if cond else fallos).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {detalle}"), flush=True)

    try:
        urls = {"proyecto/__init__.py": "", "proyecto/urls.py": "urlpatterns = []\n"}
        dj = proyecto(tmp, "dj_inseguro", {**urls, "proyecto/ajustes_prod.py": DJ_INSEGURO})
        c, d, txt = lanzar(dj, tmp / "dj1.json", "--marco", "django", "--ajustes", "proyecto.ajustes_prod")
        reglas = {h["regla"]: h for h in d.get("hallazgos", [])}
        comprobar("Django inseguro: código 1", c == 1, txt[-400:])
        debug = reglas.get("django-security.W018")
        comprobar("Django: DEBUG (security.W018) en el fichero y la línea de la asignación",
                  bool(debug) and debug["fichero"] == "proyecto/ajustes_prod.py" and debug["linea"] == 18,
                  str(debug and (debug["fichero"], debug["linea"])))
        comprobar("Django: SECRET_KEY débil (security.W009)", "django-security.W009" in reglas, str(sorted(reglas)))
        hsts = reglas.get("django-security.W004")
        comprobar("ausencia: HSTS sin escribir → linea null y ausencia true",
                  bool(hsts) and hsts["linea"] is None and hsts.get("ausencia") is True and hsts["id"].endswith(":ausente"),
                  str(hsts and {k: hsts.get(k) for k in ("linea", "ausencia", "id")}))
        comprobar("Django: formato fijo y categoría D1",
                  all(h["herramienta"] == "ajustes" and h["categoria"] == "D1" and h["id"] ==
                      f"{h['regla']}:{h['fichero']}:{'ausente' if h['linea'] is None else h['linea']}"
                      and (h["linea"] is not None or h.get("ausencia") is True) for h in d.get("hallazgos", [])))
        comprobar("corte de red: la conexión del proyecto al importar se cortó y se apuntó",
                  len(d.get("salidas_cortadas", [])) >= 1 and d.get("segundos", 99) < 4,
                  f"{d.get('salidas_cortadas')} en {d.get('segundos')} s")
        dj2 = proyecto(tmp, "dj_seguro", {**urls, "proyecto/ajustes_prod.py": DJ_SEGURO})
        c, d, txt = lanzar(dj2, tmp / "dj2.json", "--marco", "django", "--ajustes", "proyecto.ajustes_prod")
        comprobar("Django con ajustes de producción completos: código 0, sin hallazgos", c == 0 and not d.get("hallazgos"),
                  str([h["regla"] for h in d.get("hallazgos", [])]) + txt[-300:])

        fl = proyecto(tmp, "fl_inseguro", {"aplicacion.py": FL_INSEGURO})
        c, d, txt = lanzar(fl, tmp / "fl1.json", "--marco", "flask", "--app", "aplicacion:create_app")
        reglas = {h["regla"]: h for h in d.get("hallazgos", [])}
        esperadas = {"flask-secret-key-debil", "flask-debug", "flask-session-cookie-secure", "flask-max-content-length",
                     "flask-sin-csrf-global", "flask-cors-comodin-con-credenciales"}
        comprobar("Flask inseguro: clave conocida, DEBUG, cookie, límite, CSRF y CORS", esperadas <= set(reglas) and c == 1,
                  str(sorted(reglas)) + txt[-300:])
        comprobar("Flask: la SECRET_KEY no se escribe en la salida",
                  CLAVE_CONOCIDA not in (tmp / "fl1.json").read_text(encoding="utf-8") and CLAVE_CONOCIDA not in txt)
        sc = reglas.get("flask-sin-csrf-global")
        comprobar("Flask: sin CSRF global es una ausencia (linea null)", bool(sc) and sc["linea"] is None
                  and sc.get("ausencia") is True, str(sc and sc.get("linea")))
        cl = reglas.get("flask-secret-key-debil")
        comprobar("Flask: SECRET_KEY localizada en su línea", bool(cl) and cl["fichero"] == "aplicacion.py" and cl["linea"] == 7,
                  str(cl and (cl["fichero"], cl["linea"])))
        fl2 = proyecto(tmp, "fl_seguro", {"aplicacion.py": FL_SEGURO})
        c, d, txt = lanzar(fl2, tmp / "fl2.json", "--marco", "flask", "--app", "aplicacion:create_app")
        comprobar("Flask seguro: código 0", c == 0 and not d.get("hallazgos"),
                  str([h["regla"] for h in d.get("hallazgos", [])]) + txt[-300:])
        fl3 = proyecto(tmp, "fl_cors", {"aplicacion.py": FL_CORS_ILEGIBLE})
        c, d, txt = lanzar(fl3, tmp / "fl3.json", "--marco", "flask", "--app", "aplicacion:create_app")
        comprobar("Flask: CORS registrado pero ilegible → sin medir, 3 (rompe)", c == 3 and d.get("sin_medir"), txt[-300:])

        fa = proyecto(tmp, "fa_inseguro", {"principal.py": FA_INSEGURO})
        c, d, txt = lanzar(fa, tmp / "fa1.json", "--marco", "fastapi", "--app", "principal:app")
        reglas = {h["regla"] for h in d.get("hallazgos", [])}
        comprobar("FastAPI inseguro: debug, CORS * con credenciales y OpenAPI activo",
                  {"fastapi-debug", "fastapi-cors-comodin-con-credenciales", "fastapi-openapi-url-activo"} <= reglas
                  and c == 1, str(sorted(reglas)) + txt[-300:])
        fa2 = proyecto(tmp, "fa_seguro", {"principal.py": FA_SEGURO})
        c, d, txt = lanzar(fa2, tmp / "fa2.json", "--marco", "fastapi", "--app", "principal:app")
        comprobar("FastAPI seguro: código 0", c == 0 and not d.get("hallazgos"), str(d.get("hallazgos"))[:300] + txt[-300:])

        fam = proyecto(tmp, "fa_montada", {"principal.py": FA_MONTADA})
        c, d, txt = lanzar(fam, tmp / "fam.json", "--marco", "fastapi", "--app", "principal:app")
        montadas = {(h["regla"], h.get("montaje"), h["linea"]) for h in d.get("hallazgos", [])}
        comprobar("FastAPI: debug=True en una subaplicación montada (y en una Starlette montada), con su línea",
                  ("fastapi-debug", "/admin", 8) in montadas and ("fastapi-debug", "/otra", 10) in montadas and c == 1,
                  str(sorted(montadas)) + txt[-300:])
        flm = proyecto(tmp, "fl_montada", {"aplicacion.py": FL_MONTADA})
        c, d, txt = lanzar(flm, tmp / "flm.json", "--marco", "flask", "--app", "aplicacion:create_app")
        montadas = {(h["regla"], h.get("montaje")) for h in d.get("hallazgos", [])}
        comprobar("Flask: DEBUG en una app montada con DispatcherMiddleware", ("flask-debug", "/admin") in montadas
                  and c == 1, str(sorted(montadas)) + txt[-300:])
        djf = proyecto(tmp, "dj_falta", {**urls, "proyecto/ajustes_prod.py": DJ_FALTA})
        c, d, txt = lanzar(djf, tmp / "djf.json", "--marco", "django", "--ajustes", "proyecto.ajustes_prod")
        comprobar("falta una variable de entorno → 3 con un mensaje claro, sin traza",
                  c == 3 and "CLAVE_DJANGO_DE_PRUEBA" in str(d.get("falta_entrada")) and "Traceback" not in txt
                  and not d.get("error"), f"código {c}: {d.get('falta_entrada')} {txt[-300:]}")
        (tmp / "entorno.sh").write_text(f"export CLAVE_DJANGO_DE_PRUEBA={CLAVE_LARGA}\n", encoding="utf-8")
        c, d, txt = lanzar(djf, tmp / "djf2.json", "--marco", "django", "--ajustes", "proyecto.ajustes_prod",
                           "--entorno", str(tmp / "entorno.sh"))
        comprobar("con la variable en --entorno, carga: 0", c == 0, txt[-300:])
        djv = proyecto(tmp, "dj_vacia", {**urls, "proyecto/ajustes_prod.py": DJ_SEGURO.replace(
            f'SECRET_KEY = "{CLAVE_LARGA}"', 'import os\nSECRET_KEY = os.environ.get("CLAVE_DJANGO_VACIA", "")')})
        c, d, txt = lanzar(djv, tmp / "djv.json", "--marco", "django", "--ajustes", "proyecto.ajustes_prod")
        comprobar("ImproperlyConfigured (SECRET_KEY vacía) → 3, «la configuración no carga», sin traza",
                  c == 3 and "configuración no carga" in str(d.get("falta_entrada")) and "Traceback" not in txt,
                  f"código {c}: {d.get('falta_entrada')} {txt[-300:]}")
        faf = proyecto(tmp, "fa_falta", {"principal.py": FA_FALTA})
        c, d, txt = lanzar(faf, tmp / "faf.json", "--marco", "fastapi", "--app", "principal:app")
        comprobar("falta un ajuste obligatorio de pydantic-settings → 3",
                  c == 3 and "clave_obligatoria_de_prueba" in str(d.get("falta_entrada")), f"código {c}: {txt[-300:]}")
        fls = proyecto(tmp, "fl_samesite", {"aplicacion.py": FL_SEGURO.replace(
            'SESSION_COOKIE_SECURE=True, SESSION_COOKIE_SAMESITE="Lax"', 'SESSION_COOKIE_SAMESITE="None"')})
        c, d, txt = lanzar(fls, tmp / "fls.json", "--marco", "flask", "--app", "aplicacion:create_app")
        comprobar("Flask: SameSite=None sin Secure", "flask-session-cookie-samesite-none-sin-secure" in
                  {h["regla"] for h in d.get("hallazgos", [])}, txt[-300:])
        roto = proyecto(tmp, "no_importa", {"principal.py": NO_IMPORTA})
        c, d, txt = lanzar(roto, tmp / "roto.json", "--marco", "fastapi", "--app", "principal:app")
        comprobar("un proyecto que no importa → 4 (nunca 0)", c == 4 and d.get("error"), txt[-300:])
        c, d, txt = lanzar(fa2, tmp / "uso.json", "--marco", "django")
        comprobar("sin --ajustes en Django → 2", c == 2, txt[-200:])
        c, d, txt = lanzar(fa2, fa2 / "dentro.json", "--marco", "fastapi", "--app", "principal:app")
        comprobar("--salida dentro del proyecto → 2", c == 2 and not (fa2 / "dentro.json").exists(), txt[-200:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"autoprueba de ajustes.py: {len(bien)} bien, {len(fallos)} mal →", "BIEN" if not fallos else "MAL")
    return 0 if not fallos else 4
