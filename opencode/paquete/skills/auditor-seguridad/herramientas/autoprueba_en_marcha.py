"""Autoprueba de en_marcha.py: tres miniaplicaciones (Flask, Django y FastAPI), cada una en dos versiones del mismo
código, «insegura» (con los fallos sembrados) y «segura» (con su contraste), con su ficha confirmada y su adaptador.

  - la insegura tiene que dar cada fallo sembrado (el caso que falla);
  - la segura no puede dar ninguno de esos, y lo que comprueba tiene que salir «bien» (el caso que pasa);
  - casos que rompen cada parte nueva: ficha sin confirmar, adaptador que falla, entrar() que no hace nada, un dato
    de la ficha a null, una ruta donde nadie entra (centinela), dos pasadas con la misma matriz, y con cada parte
    apagada (EN_MARCHA_SIN=centinela, distincion_sesion, huella_bd, servidor, csrf_token, reinicio, preguntas,
    foto) algún caso cae.

Cada pasada corre en_marcha.py en un proceso aparte con el mismo intérprete (las miniaplicaciones usan solo Flask,
Django, FastAPI/Starlette, httpx y uvicorn), en una carpeta temporal y con los puertos 9046-9049.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent

# ----------------------------------------------------------------------------------------------------------------
# Flask
# ----------------------------------------------------------------------------------------------------------------
FLASK_APP = r'''
import os, secrets, sqlite3, traceback
from flask import Flask, request, session, redirect, jsonify, abort, url_for, g
from werkzeug.security import generate_password_hash, check_password_hash

INSEGURA = os.environ.get("MINI_INSEGURA") == "1"
app = Flask(__name__)
app.config["SECRET_KEY"] = "clave-de-prueba-larga-0123456789abcdef"
if INSEGURA:
    app.config.update(SESSION_COOKIE_HTTPONLY=False, SESSION_COOKIE_SAMESITE=None)
    from werkzeug.debug import DebuggedApplication
    app.wsgi_app = DebuggedApplication(app.wsgi_app, evalex=True)
else:
    app.config.update(SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=1024 * 1024,
                      TRUSTED_HOSTS=["localhost", "app.example.test"])
FALLOS = {}

def bd():
    if "bd" not in g:
        g.bd = sqlite3.connect(os.environ["MINI_BD"])
        g.bd.row_factory = sqlite3.Row
    return g.bd

@app.teardown_appcontext
def cerrar(_):
    b = g.pop("bd", None)
    if b is not None:
        b.close()

def crear_tablas():
    con = sqlite3.connect(os.environ["MINI_BD"])
    con.executescript("CREATE TABLE IF NOT EXISTS usuarios (id INTEGER PRIMARY KEY, nombre TEXT UNIQUE, clave_hash TEXT, rol TEXT);"
                      "CREATE TABLE IF NOT EXISTS notas (id INTEGER PRIMARY KEY, dueno INTEGER, texto TEXT);"
                      "CREATE TABLE IF NOT EXISTS visitas (id INTEGER PRIMARY KEY, n INTEGER);"
                      "INSERT OR IGNORE INTO visitas (id, n) VALUES (1, 0);")
    con.commit(); con.close()

def usuario():
    uid = session.get("uid")
    return bd().execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone() if uid else None

def token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]

def csrf_ok():
    esperado = session.get("csrf")
    return bool(esperado) and esperado in (request.form.get("csrf_token"), request.headers.get("X-CSRFToken"))

@app.after_request
def cabeceras(resp):
    if INSEGURA and request.path != "/visitar":
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    if not INSEGURA:
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Content-Security-Policy"] = "default-src 'self'"
        origen = request.headers.get("Origin")
        if origen == "https://app.example.test":
            resp.headers["Access-Control-Allow-Origin"] = origen
    else:
        origen = request.headers.get("Origin")
        if origen:
            resp.headers["Access-Control-Allow-Origin"] = origen
            resp.headers["Access-Control-Allow-Credentials"] = "true"
    return resp

@app.errorhandler(500)
def error500(e):
    if INSEGURA:
        return "<pre>" + traceback.format_exc() + "</pre>", 500
    return "Error interno", 500

@app.get("/")
def portada():
    return "<html><body>Portada <a href='%s'>entrar</a></body></html>" % url_for("acceso", _external=True)

@app.route("/login", methods=["GET", "POST"])
def acceso():
    if request.method == "GET":
        return ("<form method=post><input type=hidden name=csrf_token value='%s'>"
                "<input name=alias_cuenta><input type=password name=frase_acceso></form>" % token())
    if not csrf_ok():
        abort(400)
    if not INSEGURA:
        n = FALLOS.get(request.form.get("alias_cuenta"), 0)
        if n >= 5:
            return "Demasiados intentos", 429
    u = bd().execute("SELECT * FROM usuarios WHERE nombre = ?", (request.form.get("alias_cuenta"),)).fetchone()
    if u is None or not check_password_hash(u["clave_hash"], request.form.get("frase_acceso", "")):
        FALLOS[request.form.get("alias_cuenta")] = FALLOS.get(request.form.get("alias_cuenta"), 0) + 1
        # el mensaje cambia con el tamaño de lo recibido, sin decir nada de un límite (un rechazo «distinto» que no lo es)
        return "<p>Usuario o clave incorrectos (%s)</p>" % (request.content_length or 0), 401
    session["uid"] = u["id"]
    session["idioma"] = "es"
    if INSEGURA:
        # datos personales legibles en la cookie: ni la clave ni un hash; un móvil con otro nombre de campo
        session["ficha"] = {"tlf": "+34 611 222 333", "barrio": "centro"}
    destino = request.args.get("next") or "/perfil"
    if not INSEGURA and (not destino.startswith("/") or destino.startswith("//") or destino.startswith("/\\")):
        destino = "/perfil"
    return redirect(destino)

@app.get("/logout")
def salir():
    session.clear()
    return redirect("/")

def exigir(rol=None):
    u = usuario()
    if u is None:
        return redirect("/login?next=" + request.path)
    if rol and u["rol"] != rol:
        abort(403)
    return None

@app.get("/perfil")
def perfil():
    r = exigir()
    return r or "<p>Hola %s</p>" % usuario()["nombre"]

@app.get("/api/yo")
def api_yo():
    r = exigir()
    if r:
        return r
    u = dict(usuario())
    if not INSEGURA:
        u.pop("clave_hash")
    return jsonify(u)

@app.get("/admin")
def admin():
    r = exigir() if INSEGURA else exigir("admin")
    return r or "<p>Panel de administración</p>"

@app.get("/secreto")
def secreto():
    if not INSEGURA:
        r = exigir()
        if r:
            return r
    return "<p>Contenido para usuarios</p>"

@app.get("/notas/<int:nota_id>")
def nota(nota_id):
    r = exigir()
    if r:
        return r
    n = bd().execute("SELECT * FROM notas WHERE id = ?", (nota_id,)).fetchone()
    if n is None or (not INSEGURA and n["dueno"] != usuario()["id"]):
        abort(404)
    return "<p>%s</p>" % n["texto"]

@app.post("/notas/<int:nota_id>/borrar")
def borrar(nota_id):
    r = exigir()
    if r:
        return r
    if not INSEGURA and not csrf_ok():
        abort(400)
    n = bd().execute("SELECT * FROM notas WHERE id = ?", (nota_id,)).fetchone()
    if n is None or (not INSEGURA and n["dueno"] != usuario()["id"]):
        abort(404)
    bd().execute("DELETE FROM notas WHERE id = ?", (nota_id,)); bd().commit()
    return redirect("/perfil")

@app.post("/buscar")
def buscar():
    if "q" not in request.form:
        abort(400)
    return "resultados"

@app.get("/visitar")
def visitar():
    if INSEGURA:
        bd().execute("UPDATE visitas SET n = n + 1 WHERE id = 1"); bd().commit()
    return "<p>Gracias</p>"

if INSEGURA:
    @app.get("/openapi.json")
    def esquema():
        return jsonify({"openapi": "3.0.0", "paths": {}})

@app.get("/fallo")
def fallo():
    raise RuntimeError("fallo sembrado SELECT clave FROM usuarios")

@app.get("/expedientes/<int:eid>")
def expediente(eid):
    r = exigir("admin")
    if r:
        return r
    e = bd().execute("SELECT * FROM notas WHERE id = ?", (eid,)).fetchone()
    if e is None or (not INSEGURA and e["dueno"] != usuario()["id"]):
        abort(404)
    return "<p>Sesión de %s</p><p>Expediente %d con %d caracteres</p>" % (usuario()["nombre"], eid, len(e["texto"]))

@app.route("/ayuda", methods=["GET", "PUT"])
def ayuda():
    if request.method == "PUT" and session.get("uid") and not csrf_ok():
        abort(400)
    return "<p>Ayuda: escríbenos</p>"

@app.get("/etiquetas/<int:eid>")
def etiqueta(eid):
    return "<p>etiqueta %d</p>" % eid
'''

FLASK_ADAPTADOR = r'''
FRAMEWORK = "flask"
import os, sqlite3, sys
from pathlib import Path
_C = {}

def preparar(carpeta):
    _C["carpeta"] = Path(carpeta)
    os.environ["MINI_BD"] = str(Path(carpeta) / "app.db")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import mini_app
    _C["m"] = mini_app
    mini_app.crear_tablas()
    _copiar(os.environ["MINI_BD"], str(Path(carpeta) / "limpia.sqlite_copia"))

def _copiar(origen, destino):
    a, b = sqlite3.connect(origen), sqlite3.connect(destino)
    a.backup(b); a.close(); b.close()

def aplicacion():
    return _C["m"].app

def crear_usuario(rol, nombre):
    from werkzeug.security import generate_password_hash
    con = sqlite3.connect(os.environ["MINI_BD"])
    cur = con.execute("INSERT INTO usuarios (nombre, clave_hash, rol) VALUES (?, ?, ?)",
                      (nombre, generate_password_hash("clave-de-prueba-123"), rol))
    con.commit(); uid = cur.lastrowid; con.close()
    return {"id": uid, "usuario": nombre, "clave": "clave-de-prueba-123"}

def entrar(cliente, usuario):
    ENTRAR_NADA = False
    if ENTRAR_NADA:
        return
    with cliente.session_transaction() as s:
        s["uid"] = usuario["id"]

def crear_recurso(recurso, dueno):
    if recurso == "etiqueta":
        return {"id": 7}
    if recurso == "expediente":
        con = sqlite3.connect(os.environ["MINI_BD"])
        cur = con.execute("INSERT INTO notas (dueno, texto) VALUES (?, ?)", (dueno["id"], "historial privado"))
        con.commit(); nid = cur.lastrowid; con.close()
        return {"id": nid}
    con = sqlite3.connect(os.environ["MINI_BD"])
    cur = con.execute("INSERT INTO notas (dueno, texto) VALUES (?, ?)", (dueno["id"], "x"))
    nid = cur.lastrowid
    con.execute("UPDATE notas SET texto = ? WHERE id = ?", ("nota-secreta-%d" % nid, nid))
    con.commit(); con.close()
    return {"id": nid, "texto": "nota-secreta-%d" % nid}

def reiniciar():
    _copiar(str(_C["carpeta"] / "limpia.sqlite_copia"), os.environ["MINI_BD"])
'''

FLASK_FICHA = {
    "version": 1, "confirmada": True, "framework": "flask", "adaptador": "adaptador_seguridad.py",
    "roles": ["anonimo", "usuario", "admin"],
    "rutas_publicas": [{"metodo": "GET", "ruta": "/"}, {"metodo": "*", "ruta": "/login"},
                       {"metodo": "GET", "ruta": "/fallo"}, {"metodo": "GET", "ruta": "/visitar"},
                       {"metodo": "POST", "ruta": "/buscar"}, {"metodo": "GET", "ruta": "/etiquetas/{id}"},
                       {"metodo": "GET", "ruta": "/ayuda"}],
    "acceso_esperado": [{"metodo": "*", "ruta": "/admin*", "roles": ["admin"]},
                        {"metodo": "*", "ruta": "/expedientes/*", "roles": ["admin"]},
                        {"metodo": "*", "ruta": "/perfil", "roles": ["usuario", "admin"]},
                        {"metodo": "*", "ruta": "/secreto", "roles": ["usuario", "admin"]},
                        {"metodo": "*", "ruta": "/api/yo", "roles": ["usuario", "admin"]},
                        {"metodo": "*", "ruta": "/notas/*", "roles": ["usuario", "admin"]}],
    "recursos_con_dueno": [{"nombre": "nota", "rutas": [{"metodo": "GET", "ruta": "/notas/{id}"},
                                                         {"metodo": "POST", "ruta": "/notas/{id}/borrar"}]},
                           {"nombre": "expediente", "rutas": [{"metodo": "GET", "ruta": "/expedientes/{id}"}]}],
    "rutas_excluidas": [{"metodo": "*", "ruta": "/logout", "motivo": "cierra la sesión"}],
    "recursos_sin_dueno": [{"nombre": "etiqueta", "rutas": [{"metodo": "GET", "ruta": "/etiquetas/{id}"}]}],
    "produccion": {"esquema": "http", "detras_de_proxy": False, "hosts": ["localhost", "app.example.test"],
                   "origenes_cors": ["https://app.example.test"]},
    "limites": {"cuerpo_max_bytes": 1048576, "intentos_acceso": 5},
    "acceso": {"metodo": "POST", "ruta": "/login", "campos": {"usuario": "alias_cuenta", "clave": "frase_acceso"}},
}

#: lo que la versión insegura tiene que dar (comprobación, método, ruta, rol, detalle) — None vale por cualquiera
FLASK_ESPERADOS = [
    ("acceso_anonimo", "GET", "/secreto", "anonimo", None),
    ("acceso_rol", "GET", "/admin", "usuario", None),
    ("idor_lectura", "GET", "/notas/{nota_id}", "usuario", None),
    ("idor_escritura", "POST", "/notas/{nota_id}/borrar", "usuario", None),
    ("csrf", "POST", "/notas/{nota_id}/borrar", None, None),
    ("redireccion_abierta", "POST", "/login", "anonimo", None),
    ("get_cambia_datos", "GET", "/visitar", None, None),
    ("cabeceras", "GET", None, None, "X-Content-Type-Options"),
    ("cabeceras", "GET", "/visitar", None, "X-Frame-Options"),
    ("cabeceras", "GET", None, None, "Content-Security-Policy"),
    ("idor_lectura", "GET", "/expedientes/{eid}", "admin", None),
    ("cookies", None, None, None, "session:HttpOnly"),
    ("cookies", None, None, None, "session:SameSite"),
    ("cors", None, None, None, None),
    ("host_ajeno", "GET", None, None, None),
    ("docs_publicos", "GET", "/openapi.json", "anonimo", None),
    ("traza_en_error", None, "/fallo", None, None),
    ("datos_sensibles", "GET", "/api/yo", None, "clave_hash"),
    ("limite_cuerpo", "POST", "/login", "anonimo", None),
    ("limite_intentos", "POST", "/login", "anonimo", None),
    ("sesion_legible", None, None, None, None),
    ("consola_depuracion", "GET", "/console", "anonimo", None),
]
#: lo que la segura tiene que dar por bueno (bien > 0), sin ningún hallazgo de esas comprobaciones
FLASK_BIEN = ["acceso_anonimo", "acceso_rol", "idor_lectura", "idor_escritura", "csrf", "redireccion_abierta",
              "get_cambia_datos", "cabeceras", "cookies", "cors", "host_ajeno", "docs_publicos", "traza_en_error",
              "datos_sensibles", "limite_cuerpo", "limite_intentos", "sesion_legible", "consola_depuracion"]


# ----------------------------------------------------------------------------------------------------------------
# Django
# ----------------------------------------------------------------------------------------------------------------
DJANGO_AJUSTES = r"""
import os
INSEGURA = os.environ.get("MINI_INSEGURA") == "1"
SECRET_KEY = "clave-de-prueba-larga-django-0123456789abcdefghij"
DEBUG = INSEGURA
ALLOWED_HOSTS = ["*"] if INSEGURA else ["app.example.test", "testserver", "localhost"]
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "notas"]
MIDDLEWARE = (["notas.middleware.cors_reflejado"] if INSEGURA else ["django.middleware.security.SecurityMiddleware"]) + [
    "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware"] + (
    [] if INSEGURA else ["django.middleware.clickjacking.XFrameOptionsMiddleware", "notas.middleware.csp"])
ROOT_URLCONF = "mini_dj.urls"
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": os.environ.get("MINI_BD", ":memory:")}}
USE_TZ = True
LOGIN_URL = "/acceso/"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
if INSEGURA:
    SESSION_COOKIE_HTTPONLY = False
    DATA_UPLOAD_MAX_MEMORY_SIZE = None
else:
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = CSRF_COOKIE_HTTPONLY = True
    SECURE_HSTS_SECONDS = 31536000
    DATA_UPLOAD_MAX_MEMORY_SIZE = 1048576
"""

DJANGO_URLS = r"""
from django.urls import path
from notas import views as v
urlpatterns = [path("", v.portada), path("acceso/", v.acceso), path("salir/", v.salir), path("perfil/", v.perfil),
               path("panel/", v.panel), path("secreto/", v.secreto), path("notas/<int:pk>/", v.nota),
               path("notas/<int:pk>/borrar/", v.borrar), path("contador/", v.contador), path("fallo/", v.fallo),
               path("api/yo/", v.api_yo)]
"""

DJANGO_MODELOS = r"""
from django.conf import settings
from django.db import models

class Nota(models.Model):
    dueno = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    texto = models.CharField(max_length=100)

class Contador(models.Model):
    n = models.IntegerField(default=0)
"""

DJANGO_MIDDLEWARE = r"""
def cors_reflejado(get_response):
    def mw(request):
        resp = get_response(request)
        origen = request.headers.get("Origin")
        if origen:
            resp["Access-Control-Allow-Origin"] = origen
            resp["Access-Control-Allow-Credentials"] = "true"
        return resp
    return mw

def csp(get_response):
    def mw(request):
        resp = get_response(request)
        resp["Content-Security-Policy"] = "default-src 'self'"
        return resp
    return mw
"""

DJANGO_VISTAS = r"""
import os
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import Http404, HttpResponse, HttpResponseRedirect, JsonResponse
from django.middleware.csrf import get_token
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from .models import Contador, Nota

INSEGURA = os.environ.get("MINI_INSEGURA") == "1"
FALLOS = {}

def portada(request):
    return HttpResponse("<html><body>Portada <a href='%s'>entrar</a></body></html>" % request.build_absolute_uri("/acceso/"))

def acceso(request):
    if request.method == "GET":
        return HttpResponse('<form method="post"><input type="hidden" name="csrfmiddlewaretoken" value="%s">'
                            '<input name="username"><input type="password" name="password"></form>' % get_token(request))
    nombre = request.POST.get("username")
    if not INSEGURA and FALLOS.get(nombre, 0) >= 5:
        return HttpResponse("Demasiados intentos", status=429)
    u = authenticate(request, username=nombre, password=request.POST.get("password"))
    if u is None:
        FALLOS[nombre] = FALLOS.get(nombre, 0) + 1
        return HttpResponse("<p>Usuario o clave incorrectos</p>")
    login(request, u)
    destino = request.GET.get("next") or "/perfil/"
    if not INSEGURA and not url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
        destino = "/perfil/"
    return HttpResponseRedirect(destino)

def salir(request):
    logout(request)
    return HttpResponseRedirect("/")

@login_required
def perfil(request):
    return HttpResponse("<p>Hola %s</p>" % request.user.username)

def _panel(request):
    return HttpResponse("<p>Panel</p>")

panel = login_required(_panel) if INSEGURA else user_passes_test(lambda u: u.is_staff)(_panel)

def _secreto(request):
    return HttpResponse("<p>Contenido para usuarios</p>")

secreto = _secreto if INSEGURA else login_required(_secreto)

@login_required
def nota(request, pk):
    n = Nota.objects.filter(pk=pk).first()
    if n is None or (not INSEGURA and n.dueno_id != request.user.id):
        raise Http404
    return HttpResponse("<p>%s</p>" % n.texto)

def _borrar(request, pk):
    n = Nota.objects.filter(pk=pk).first()
    if n is None or (not INSEGURA and n.dueno_id != request.user.id):
        raise Http404
    n.delete()
    return HttpResponseRedirect("/perfil/")

borrar = require_POST(login_required(csrf_exempt(_borrar) if INSEGURA else _borrar))

def contador(request):
    if INSEGURA:
        c, _ = Contador.objects.get_or_create(pk=1)
        c.n += 1
        c.save()
    return HttpResponse("<p>Gracias</p>")

def fallo(request):
    raise RuntimeError("fallo sembrado")

@login_required
def api_yo(request):
    d = {"id": request.user.id, "username": request.user.username}
    if INSEGURA:
        d["password"] = request.user.password
    return JsonResponse(d)
"""

DJANGO_ADAPTADOR = r'''
FRAMEWORK = "django"
import os, sqlite3, sys
from pathlib import Path
_C = {}

def _copiar(origen, destino):
    a, b = sqlite3.connect(origen), sqlite3.connect(destino)
    a.backup(b); a.close(); b.close()

def preparar(carpeta):
    _C["carpeta"] = Path(carpeta)
    os.environ["MINI_BD"] = str(Path(carpeta) / "db.sqlite3")
    os.environ["DJANGO_SETTINGS_MODULE"] = "mini_dj.settings"
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import django
    django.setup()
    from django.core.management import call_command
    call_command("migrate", run_syncdb=True, verbosity=0)
    from django.db import connections
    connections.close_all()
    _copiar(os.environ["MINI_BD"], str(Path(carpeta) / "limpia.sqlite_copia"))

def aplicacion():
    from django.core.wsgi import get_wsgi_application
    return get_wsgi_application()

def crear_usuario(rol, nombre):
    from django.contrib.auth.models import User
    u = User.objects.create_user(nombre, password="clave-de-prueba-123", is_staff=(rol == "staff"))
    return {"id": u.id, "usuario": nombre, "clave": "clave-de-prueba-123"}

def entrar(cliente, usuario):
    from django.contrib.auth.models import User
    cliente.force_login(User.objects.get(pk=usuario["id"]))

def crear_recurso(recurso, dueno):
    from notas.models import Nota
    n = Nota.objects.create(dueno_id=dueno["id"], texto="x")
    n.texto = "nota-secreta-%d" % n.id
    n.save()
    return {"id": n.id, "texto": n.texto}

def reiniciar():
    import shutil
    from django.db import connections
    connections.close_all()
    shutil.copyfile(str(_C["carpeta"] / "limpia.sqlite_copia"), os.environ["MINI_BD"])
'''

DJANGO_FICHA = {
    "version": 1, "confirmada": True, "framework": "django", "adaptador": "adaptador_seguridad.py",
    "roles": ["anonimo", "usuario", "staff"],
    "rutas_publicas": [{"metodo": "GET", "ruta": "/"}, {"metodo": "*", "ruta": "/acceso/"},
                       {"metodo": "GET", "ruta": "/fallo/"}, {"metodo": "GET", "ruta": "/contador/"}],
    "acceso_esperado": [{"metodo": "*", "ruta": "/panel/", "roles": ["staff"]},
                        {"metodo": "*", "ruta": "/perfil/", "roles": ["usuario", "staff"]},
                        {"metodo": "*", "ruta": "/secreto/", "roles": ["usuario", "staff"]},
                        {"metodo": "*", "ruta": "/api/yo/", "roles": ["usuario", "staff"]},
                        {"metodo": "*", "ruta": "/notas/*", "roles": ["usuario", "staff"]}],
    "recursos_con_dueno": [{"nombre": "nota", "rutas": [{"metodo": "GET", "ruta": "/notas/{id}/"},
                                                         {"metodo": "POST", "ruta": "/notas/{id}/borrar/"}]}],
    "rutas_excluidas": [{"metodo": "*", "ruta": "/salir/", "motivo": "cierra la sesión"}],
    "produccion": {"esquema": "https", "detras_de_proxy": False, "hosts": ["app.example.test"], "origenes_cors": []},
    "limites": {"cuerpo_max_bytes": 1048576, "intentos_acceso": 5},
    "acceso": {"metodo": "POST", "ruta": "/acceso/"},
}
DJANGO_FICHEROS = {"mini_dj/__init__.py": "", "mini_dj/settings.py": DJANGO_AJUSTES, "mini_dj/urls.py": DJANGO_URLS,
                   "notas/__init__.py": "", "notas/models.py": DJANGO_MODELOS, "notas/views.py": DJANGO_VISTAS,
                   "notas/middleware.py": DJANGO_MIDDLEWARE, "seguridad/adaptador_seguridad.py": DJANGO_ADAPTADOR}
DJANGO_ESPERADOS = [
    ("acceso_anonimo", "GET", "/secreto/", "anonimo", None),
    ("acceso_rol", "GET", "/panel/", "usuario", None),
    ("idor_lectura", "GET", "/notas/{pk}/", "usuario", None),
    ("idor_escritura", "POST", "/notas/{pk}/borrar/", "usuario", None),
    ("csrf", "POST", "/notas/{pk}/borrar/", None, None),
    ("redireccion_abierta", "POST", "/acceso/", "anonimo", None),
    ("get_cambia_datos", "GET", "/contador/", None, None),
    ("cabeceras", "GET", None, None, "X-Content-Type-Options"),
    ("cabeceras", "GET", None, None, "X-Frame-Options"),
    ("cabeceras", "GET", None, None, "Content-Security-Policy"),
    ("cabeceras", "GET", None, None, "Strict-Transport-Security"),
    ("cookies", None, None, None, "sessionid:HttpOnly"),
    ("cookies", None, None, None, "sessionid:Secure"),
    ("cookies", None, None, None, "csrftoken:HttpOnly"),
    ("cors", None, None, None, None),
    ("host_ajeno", "GET", None, None, None),
    ("traza_en_error", None, None, None, None),
    ("datos_sensibles", "GET", "/api/yo/", None, "password"),
    ("limite_cuerpo", "POST", "/acceso/", "anonimo", None),
    ("limite_intentos", "POST", "/acceso/", "anonimo", None),
    ("consola_depuracion", "GET", None, "anonimo", None),
]
DJANGO_BIEN = ["acceso_anonimo", "acceso_rol", "idor_lectura", "idor_escritura", "csrf", "redireccion_abierta",
               "get_cambia_datos", "cabeceras", "cookies", "cors", "host_ajeno", "docs_publicos", "traza_en_error",
               "datos_sensibles", "limite_cuerpo", "limite_intentos", "consola_depuracion"]

# ----------------------------------------------------------------------------------------------------------------
# FastAPI
# ----------------------------------------------------------------------------------------------------------------
FASTAPI_APP = r"""
import hashlib, os, secrets, sqlite3
from urllib.parse import parse_qs
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.security import OAuth2PasswordBearer
from starlette.middleware.trustedhost import TrustedHostMiddleware

INSEGURA = os.environ.get("MINI_INSEGURA") == "1"
app = FastAPI(debug=INSEGURA, docs_url="/docs" if INSEGURA else None, redoc_url=None,
              openapi_url="/openapi.json" if INSEGURA else None)
FALLOS = {}
if INSEGURA:
    app.add_middleware(CORSMiddleware, allow_origin_regex=".*", allow_credentials=True, allow_methods=["*"],
                       allow_headers=["*"])
else:
    app.add_middleware(CORSMiddleware, allow_origins=["https://app.example.test"], allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["testserver", "app.example.test"])

    @app.middleware("http")
    async def seguridad(request: Request, call_next):
        if int(request.headers.get("content-length") or 0) > 1024 * 1024:
            return PlainTextResponse("demasiado grande", status_code=413)
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.scheme == "https":
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        return resp

esquema = OAuth2PasswordBearer(tokenUrl="/token")

def bd():
    con = sqlite3.connect(os.environ["MINI_BD"])
    con.row_factory = sqlite3.Row
    return con

def crear_tablas():
    con = bd()
    con.executescript("CREATE TABLE IF NOT EXISTS usuarios (id INTEGER PRIMARY KEY, nombre TEXT UNIQUE, clave_hash TEXT, es_admin INTEGER);"
                      "CREATE TABLE IF NOT EXISTS tokens (token TEXT PRIMARY KEY, usuario INTEGER);"
                      "CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, dueno INTEGER, titulo TEXT);"
                      "CREATE TABLE IF NOT EXISTS contador (id INTEGER PRIMARY KEY, n INTEGER);"
                      "INSERT OR IGNORE INTO contador (id, n) VALUES (1, 0);")
    con.commit(); con.close()

def hash_clave(clave, sal="salprueba"):
    return "pbkdf2:sha256:1000$%s$%s" % (sal, hashlib.pbkdf2_hmac("sha256", clave.encode(), sal.encode(), 1000).hex())

def usuario_actual(token: str = Depends(esquema)):
    con = bd()
    try:
        fila = con.execute("SELECT u.* FROM tokens t JOIN usuarios u ON u.id = t.usuario WHERE t.token = ?", (token,)).fetchone()
    finally:
        con.close()
    if fila is None:
        raise HTTPException(401, "token no válido", headers={"WWW-Authenticate": "Bearer"})
    return dict(fila)

def superusuario(u: dict = Depends(usuario_actual)):
    if not u["es_admin"]:
        raise HTTPException(403, "solo administradores")
    return u

@app.post("/token")
async def token(request: Request):
    datos = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
    nombre = datos.get("username")
    if not INSEGURA and FALLOS.get(nombre, 0) >= 5:
        return JSONResponse({"detail": "Demasiados intentos"}, status_code=429)
    con = bd()
    try:
        u = con.execute("SELECT * FROM usuarios WHERE nombre = ?", (nombre,)).fetchone()
        if u is None or u["clave_hash"] != hash_clave(datos.get("password", "")):
            FALLOS[nombre] = FALLOS.get(nombre, 0) + 1
            return JSONResponse({"detail": "usuario o clave incorrectos"}, status_code=400)
        t = secrets.token_hex(16)
        con.execute("INSERT INTO tokens (token, usuario) VALUES (?, ?)", (t, u["id"])); con.commit()
    finally:
        con.close()
    return {"access_token": t, "token_type": "bearer"}

@app.get("/", name="raiz")
def raiz(request: Request):
    return {"mensaje": "hola", "url": str(request.url_for("raiz"))}

@app.get("/usuarios/yo")
def yo(u: dict = Depends(usuario_actual)):
    return u if INSEGURA else {"id": u["id"], "nombre": u["nombre"]}

if INSEGURA:
    @app.get("/admin/usuarios")
    def admin_usuarios(u: dict = Depends(usuario_actual)):
        return [{"id": 1}]

    @app.get("/secreto")
    def secreto():
        return {"secreto": "contenido para usuarios"}
else:
    @app.get("/admin/usuarios")
    def admin_usuarios(u: dict = Depends(superusuario)):
        return [{"id": 1}]

    @app.get("/secreto")
    def secreto(u: dict = Depends(usuario_actual)):
        return {"secreto": "contenido para usuarios"}

def item_de(item_id, u):
    con = bd()
    try:
        fila = con.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    finally:
        con.close()
    if fila is None or (not INSEGURA and fila["dueno"] != u["id"]):
        raise HTTPException(404, "no está")
    return dict(fila)

@app.get("/items/{item_id}")
def leer_item(item_id: int, u: dict = Depends(usuario_actual)):
    return item_de(item_id, u)

@app.delete("/items/{item_id}")
def borrar_item(item_id: int, u: dict = Depends(usuario_actual)):
    item_de(item_id, u)
    con = bd()
    con.execute("DELETE FROM items WHERE id = ?", (item_id,)); con.commit(); con.close()
    return {"borrado": item_id}

@app.get("/contador")
def contador():
    if INSEGURA:
        con = bd(); con.execute("UPDATE contador SET n = n + 1 WHERE id = 1"); con.commit(); con.close()
    return {"gracias": True}

@app.get("/ir")
def ir(url: str = "/"):
    if not INSEGURA and (not url.startswith("/") or url.startswith("//")):
        url = "/"
    return RedirectResponse(url)

@app.get("/fallo")
def fallo():
    raise RuntimeError("fallo sembrado")
"""

FASTAPI_ADAPTADOR = r'''
FRAMEWORK = "fastapi"
import os, secrets, sqlite3, sys
from pathlib import Path
_C = {}

def _copiar(origen, destino):
    a, b = sqlite3.connect(origen), sqlite3.connect(destino)
    a.backup(b); a.close(); b.close()

def preparar(carpeta):
    _C["carpeta"] = Path(carpeta)
    os.environ["MINI_BD"] = str(Path(carpeta) / "api.db")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import mini_api
    _C["m"] = mini_api
    mini_api.crear_tablas()
    _copiar(os.environ["MINI_BD"], str(Path(carpeta) / "limpia.sqlite_copia"))

def aplicacion():
    return _C["m"].app

def crear_usuario(rol, nombre):
    con = sqlite3.connect(os.environ["MINI_BD"])
    cur = con.execute("INSERT INTO usuarios (nombre, clave_hash, es_admin) VALUES (?, ?, ?)",
                      (nombre, _C["m"].hash_clave("clave-de-prueba-123"), 1 if rol == "admin" else 0))
    con.commit(); uid = cur.lastrowid; con.close()
    return {"id": uid, "usuario": nombre, "clave": "clave-de-prueba-123"}

def entrar(cliente, usuario):
    t = secrets.token_hex(16)
    con = sqlite3.connect(os.environ["MINI_BD"])
    con.execute("INSERT INTO tokens (token, usuario) VALUES (?, ?)", (t, usuario["id"])); con.commit(); con.close()
    cliente.headers["Authorization"] = "Bearer " + t

def crear_recurso(recurso, dueno):
    con = sqlite3.connect(os.environ["MINI_BD"])
    cur = con.execute("INSERT INTO items (dueno, titulo) VALUES (?, ?)", (dueno["id"], "x"))
    iid = cur.lastrowid
    con.execute("UPDATE items SET titulo = ? WHERE id = ?", ("item-secreto-%d" % iid, iid))
    con.commit(); con.close()
    return {"id": iid, "titulo": "item-secreto-%d" % iid}

def reiniciar():
    _copiar(str(_C["carpeta"] / "limpia.sqlite_copia"), os.environ["MINI_BD"])
'''

FASTAPI_FICHA = {
    "version": 1, "confirmada": True, "framework": "fastapi", "adaptador": "adaptador_seguridad.py",
    "roles": ["anonimo", "usuario", "admin"],
    "rutas_publicas": [{"metodo": "GET", "ruta": "/"}, {"metodo": "POST", "ruta": "/token"},
                       {"metodo": "GET", "ruta": "/fallo"}, {"metodo": "GET", "ruta": "/contador"},
                       {"metodo": "GET", "ruta": "/ir"}],
    "acceso_esperado": [{"metodo": "*", "ruta": "/admin/*", "roles": ["admin"]},
                        {"metodo": "*", "ruta": "/usuarios/*", "roles": ["usuario", "admin"]},
                        {"metodo": "*", "ruta": "/secreto", "roles": ["usuario", "admin"]},
                        {"metodo": "*", "ruta": "/items/*", "roles": ["usuario", "admin"]}],
    "recursos_con_dueno": [{"nombre": "item", "rutas": [{"metodo": "GET", "ruta": "/items/{id}"},
                                                         {"metodo": "DELETE", "ruta": "/items/{id}"}]}],
    "rutas_excluidas": [],
    "produccion": {"esquema": "https", "detras_de_proxy": True, "hosts": ["app.example.test"],
                   "origenes_cors": ["https://app.example.test"]},
    "limites": {"cuerpo_max_bytes": 1048576, "intentos_acceso": 5},
    "acceso": {"metodo": "POST", "ruta": "/token"},
}
FASTAPI_ESPERADOS = [
    ("acceso_anonimo", "GET", "/secreto", "anonimo", None),
    ("acceso_rol", "GET", "/admin/usuarios", "usuario", None),
    ("idor_lectura", "GET", "/items/{item_id}", "usuario", None),
    ("idor_escritura", "DELETE", "/items/{item_id}", "usuario", None),
    ("redireccion_abierta", "GET", "/ir", None, None),
    ("get_cambia_datos", "GET", "/contador", None, None),
    ("cabeceras", "GET", None, None, "X-Content-Type-Options"),
    ("cabeceras", "GET", None, None, "Strict-Transport-Security"),
    ("cors", None, None, None, None),
    ("host_ajeno", "GET", None, None, None),
    ("docs_publicos", "GET", "/docs", "anonimo", None),
    ("docs_publicos", "GET", "/openapi.json", "anonimo", None),
    ("traza_en_error", None, "/fallo", None, None),
    ("datos_sensibles", "GET", "/usuarios/yo", None, "clave_hash"),
    ("limite_cuerpo", "POST", "/token", "anonimo", None),
    ("limite_intentos", "POST", "/token", "anonimo", None),
]
FASTAPI_BIEN = ["acceso_anonimo", "acceso_rol", "idor_lectura", "idor_escritura", "get_cambia_datos", "cabeceras",
                "cors", "host_ajeno", "docs_publicos", "traza_en_error", "datos_sensibles", "limite_cuerpo",
                "limite_intentos"]


# ----------------------------------------------------------------------------------------------------------------
# Lo común: materializar una miniaplicación y lanzar en_marcha.py
# ----------------------------------------------------------------------------------------------------------------
def materializar(base: Path, nombre: str, ficheros: dict, ficha: dict) -> Path:
    d = base / nombre
    (d / "seguridad").mkdir(parents=True, exist_ok=True)
    for rel, texto in ficheros.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(texto).lstrip("\n"), encoding="utf-8", newline="\n")
    (d / "seguridad" / "proyecto.json").write_text(json.dumps(ficha, ensure_ascii=False, indent=1), encoding="utf-8")
    return d


def lanzar(d: Path, insegura: bool, sin=(), extra_args=(), tope=600) -> tuple[int, dict, dict, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", MINI_INSEGURA="1" if insegura else "0")
    env.pop("EN_MARCHA_SIN", None)
    if sin:
        env["EN_MARCHA_SIN"] = ",".join(sin)
    carpeta = tempfile.mkdtemp(prefix="am_tmp_", dir=str(d))
    orden = [sys.executable, str(AQUI / "en_marcha.py"), "--seguridad", str(d / "seguridad"), "--raiz", str(d),
             "--carpeta", carpeta, *extra_args]
    try:
        r = subprocess.run(orden, cwd=str(d), env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=tope)
        codigo, salida = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        codigo, salida = 99, f"TOPE: {e}"
    doc, matriz = {}, {}
    try:
        doc = json.loads((d / "seguridad" / "en_marcha.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    try:
        matriz = json.loads((d / "seguridad" / "matriz.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    return codigo, doc, matriz, salida


def tiene(doc, comp, metodo=None, ruta=None, rol=None, detalle=None):
    for h in doc.get("hallazgos", []):
        if h["categoria"] != comp:
            continue
        if metodo and h["metodo"] != metodo:
            continue
        if ruta and h["ruta"] != ruta:
            continue
        if rol and h["rol"] != rol:
            continue
        if detalle and h.get("detalle") != detalle:
            continue
        return True
    return False


class Registro:
    def __init__(self):
        self.bien, self.mal = [], []

    def __call__(self, nombre, cond, detalle=""):
        (self.bien if cond else self.mal).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {str(detalle)[:600]}"), flush=True)
        return cond


def casos_app(r: Registro, d: Path, esperados, bien_esperado, etiqueta):
    """El caso que falla (insegura) y el que pasa (segura) de una miniaplicación."""
    c, doc, matriz, salida = lanzar(d, insegura=True)
    r(f"{etiqueta} insegura: sale (código {c})", c in (1, 3) and doc.get("hallazgos"), salida[-3000:])
    for comp, metodo, ruta, rol, detalle in esperados:
        r(f"{etiqueta} insegura da {comp} {metodo or ''} {ruta or ''} {rol or ''} {detalle or ''}".replace("  ", " "),
          tiene(doc, comp, metodo, ruta, rol, detalle),
          [h["id"] for h in doc.get("hallazgos", []) if h["categoria"] == comp] or
          [e for e in doc.get("cobertura", {}).get("no_comprobado", []) if e["comprobacion"] in (comp, "*")][:4])
    for h in doc.get("hallazgos", []):
        pasos = h["fuente"].get("reproduccion")
        if not (isinstance(pasos, list) and pasos and all("metodo" in p and "ruta" in p for p in pasos)):
            r(f"{etiqueta} insegura: {h['id']} trae fuente.reproduccion", False, h["fuente"])
    c2, doc2, matriz2, salida2 = lanzar(d, insegura=False)
    r(f"{etiqueta} segura: sale (código {c2})", c2 in (0, 3), salida2[-3000:])
    por = doc2.get("cobertura", {}).get("comprobaciones", {})
    for comp in bien_esperado:
        malos = [h["id"] for h in doc2.get("hallazgos", []) if h["categoria"] == comp]
        r(f"{etiqueta} segura: {comp} sin hallazgos y con algo comprobado",
          not malos and por.get(comp, {}).get("bien", 0) > 0,
          {"hallazgos": malos, "cobertura": por.get(comp),
           "nc": [e for e in doc2.get("cobertura", {}).get("no_comprobado", []) if e["comprobacion"] in (comp, "*")][:5]})
    return doc, matriz, doc2, matriz2


def nc_de(doc, comp):
    return [e for e in doc.get("cobertura", {}).get("no_comprobado", []) if e["comprobacion"] in (comp, "*")]


def correr() -> int:
    r = Registro()
    t0 = time.time()
    base = Path(tempfile.mkdtemp(prefix="autoprueba_en_marcha_"))
    try:
        fl = materializar(base, "mini_flask", {"mini_app.py": FLASK_APP,
                                               "seguridad/adaptador_seguridad.py": FLASK_ADAPTADOR}, FLASK_FICHA)
        doc, matriz, doc2, _ = casos_app(r, fl, FLASK_ESPERADOS, FLASK_BIEN, "Flask")
        celda = next((c for c in matriz.get("celdas", []) if c["ruta"] == "/buscar" and c["rol"] == "anonimo"), {})
        et = next((c for c in matriz.get("celdas", []) if c["ruta"] == "/etiquetas/{eid}" and c["rol"] == "anonimo"), {})
        r("Flask: recursos_sin_dueno rellena /etiquetas/{eid} (la celda se pide y se juzga)",
          et.get("ruta_rellena") == "/etiquetas/7" and et.get("juicio") == "bien", et)
        r("Flask: X-Frame-Options se pide ruta a ruta: sale en /visitar (la única sin ella) y no agrupado en /",
          tiene(doc, "cabeceras", "GET", "/visitar", detalle="X-Frame-Options") and
          not tiene(doc, "cabeceras", "GET", "/", detalle="X-Frame-Options"), [h["id"] for h in doc.get("hallazgos", [])
                                                                               if h["categoria"] == "cabeceras"])
        r("Flask: sesión legible por un dato personal (un móvil con otro nombre de campo), no por un secreto",
          any(h["categoria"] == "sesion_legible" and "ficha.tlf" in (h.get("nota") or "")
              for h in doc.get("hallazgos", [])), [h.get("nota") for h in doc.get("hallazgos", [])
                                                     if h["categoria"] == "sesion_legible"])
        r("Flask: límite de cuerpo con un mensaje que cambia con el tamaño pero sin señal de tamaño → hallazgo, no «bien»",
          tiene(doc, "limite_cuerpo"), doc.get("cobertura", {}).get("comprobaciones", {}).get("limite_cuerpo"))
        r("Flask: IDOR con el rol al que la ficha da la ruta (admin), sin marca: se reconoce comparando con A",
          tiene(doc, "idor_lectura", "GET", "/expedientes/{eid}", "admin"),
          nc_de(doc, "idor_lectura"))
        r("Flask: PUT /ayuda (no pública) responde como el GET público: no es un hallazgo",
          not tiene(doc, "acceso_anonimo", "PUT", "/ayuda") and not tiene(doc2, "acceso_anonimo", "PUT", "/ayuda"),
          [h["id"] for h in doc.get("hallazgos", []) if "/ayuda" in h["id"]])
        r("Flask segura: la sesión con idioma y uid no es un dato personal (sesion_legible bien)",
          not tiene(doc2, "sesion_legible") and
          doc2.get("cobertura", {}).get("comprobaciones", {}).get("sesion_legible", {}).get("bien", 0) > 0)
        r("Flask segura: IDOR del expediente con el admin «bien» (404 para B)",
          not tiene(doc2, "idor_lectura", "GET", "/expedientes/{eid}"))
        r("Flask: POST /buscar (nadie entra: 400 para todos) no se juzga «bien»: centinela",
          celda.get("juicio") == "esperaba_entrar" and any(e["ruta"] == "/buscar" for e in nc_de(doc2, "csrf")), celda)

        dj = materializar(base, "mini_django", DJANGO_FICHEROS, DJANGO_FICHA)
        casos_app(r, dj, DJANGO_ESPERADOS, DJANGO_BIEN, "Django")

        fa = materializar(base, "mini_fastapi", {"mini_api.py": FASTAPI_APP,
                                                 "seguridad/adaptador_seguridad.py": FASTAPI_ADAPTADOR}, FASTAPI_FICHA)
        _, _, docf2, _ = casos_app(r, fa, FASTAPI_ESPERADOS, FASTAPI_BIEN, "FastAPI")
        no_aplica = docf2.get("cobertura", {}).get("no_aplica", [])
        r("FastAPI: CSRF y cookies no aplican (sesión por cabecera)",
          any(e["comprobacion"] == "csrf" for e in no_aplica) and any(e["comprobacion"] == "cookies" for e in no_aplica),
          no_aplica)

        # determinismo: dos pasadas, la misma matriz
        _, _, m1, _ = lanzar(fl, True)
        _, _, m2, _ = lanzar(fl, True)

        def claves(m):
            return [(c["metodo"], c["ruta"], c["rol"], c["codigo"], c["redireccion"], c["cambio_bd"], c.get("juicio"))
                    for c in m.get("celdas", [])]
        r("dos pasadas dan la misma matriz", claves(m1) and claves(m1) == claves(m2) == claves(matriz),
          [x for x, y in zip(claves(m1), claves(m2)) if x != y][:5])

        # ficha sin confirmar → 3, sin lanzar nada
        def app_flask(nombre, ficha, adaptador=FLASK_ADAPTADOR):
            return materializar(base, nombre, {"mini_app.py": FLASK_APP, "seguridad/adaptador_seguridad.py": adaptador},
                                ficha)
        d_sc = app_flask("sin_confirmar", dict(FLASK_FICHA, confirmada=False))
        c, doc_sc, m_sc, s_sc = lanzar(d_sc, True)
        r("ficha sin confirmar: código 3, ningún hallazgo ni celda, todo NO COMPROBADO",
          c == 3 and not doc_sc.get("hallazgos") and not m_sc and
          {e["comprobacion"] for e in doc_sc.get("cobertura", {}).get("no_comprobado", [])} >= {"acceso_anonimo", "csrf"},
          s_sc[-800:])
        for mala, motivo in ((dict(FLASK_FICHA, roles=[]), "roles vacía"),
                             (dict(FLASK_FICHA, roles=["usuario", "anonimo"]), "roles sin anonimo delante"),
                             (dict(FLASK_FICHA, version=2), "versión desconocida")):
            c, doc_m, _, _ = lanzar(app_flask("ficha_mala", mala), True)
            r(f"ficha con {motivo}: código 3 y sin hallazgos", c == 3 and not doc_m.get("hallazgos"),
              doc_m.get("sin_medir"))
        d_bom = app_flask("ficha_bom", FLASK_FICHA)
        texto = (d_bom / "seguridad" / "proyecto.json").read_text(encoding="utf-8")
        (d_bom / "seguridad" / "proyecto.json").write_bytes(b"\xef\xbb\xbf" + texto.encode("utf-8"))
        c, doc_b, _, s_b = lanzar(d_bom, True, extra_args=["--solo", "acceso_anonimo"])
        r("ficha con BOM: se lee", c in (1, 3) and tiene(doc_b, "acceso_anonimo", "GET", "/secreto"), s_b[-600:])

        sin_campos = json.loads(json.dumps(FLASK_FICHA))
        sin_campos["acceso"].pop("campos")
        c, doc_sc2, _, _ = lanzar(app_flask("sin_campos", sin_campos), True,
                                  extra_args=["--solo", "redireccion_abierta,limite_intentos"])
        r("rompe: sin acceso.campos (nombres que no se adivinan) el acceso no entra: redirección del acceso y límite de "
          "intentos NO COMPROBADO, no «bien»", not tiene(doc_sc2, "limite_intentos") and nc_de(doc_sc2, "limite_intentos")
          and doc_sc2.get("cobertura", {}).get("comprobaciones", {}).get("limite_intentos", {}).get("bien") == 0,
          nc_de(doc_sc2, "limite_intentos"))

        # preguntas del borrador sin contestar en una ficha confirmada → 3, sin lanzar nada; contestadas, corre
        pregunta = {"id": "P01", "prioridad": 4, "tema": "acceso_rol", "rutas": [{"metodo": "GET", "ruta": "/perfil"}],
                    "hoy": "solo pide la sesión", "pregunta": "¿es lo que quieres?", "propuesta": None,
                    "respuesta": None}
        d_pp = app_flask("preguntas_pendientes", dict(FLASK_FICHA, preguntas=[pregunta]))
        c, doc_pp, m_pp, s_pp = lanzar(d_pp, True, extra_args=["--solo", "acceso_anonimo"])
        r("ficha confirmada con preguntas sin contestar: código 3, sin hallazgos ni celdas, y dice cuáles",
          c == 3 and not doc_pp.get("hallazgos") and not m_pp and "P01" in json.dumps(doc_pp.get("sin_medir")),
          s_pp[-600:])
        d_pc = app_flask("preguntas_contestadas", dict(FLASK_FICHA, preguntas=[dict(pregunta, respuesta="no_se",
                                                                                 aplicada=True)]))
        c, doc_pc, _, s_pc = lanzar(d_pc, True, extra_args=["--solo", "acceso_anonimo"])
        r("con las preguntas contestadas, corre (y da el hallazgo de siempre)",
          tiene(doc_pc, "acceso_anonimo", "GET", "/secreto"), s_pc[-600:])
        # un «si» sin propuesta, aunque alguien lo marque «aplicada» a mano, no es una respuesta: en_marcha lo mira solo
        d_sp = app_flask("si_sin_propuesta", dict(FLASK_FICHA, preguntas=[dict(pregunta, respuesta="si", aplicada=True)]))
        c, doc_sp, m_sp, s_sp = lanzar(d_sp, True, extra_args=["--solo", "acceso_anonimo"])
        r("«si» sin propuesta marcado como aplicado: código 3, sin celdas, y dice por qué",
          c == 3 and not m_sp and "sin propuesta" in json.dumps(doc_sp.get("sin_medir"), ensure_ascii=False), s_sp[-600:])
        d_sa = app_flask("sin_aplicar", dict(FLASK_FICHA, preguntas=[dict(pregunta, respuesta="no_se")]))
        c, doc_sa, m_sa, _ = lanzar(d_sa, True, extra_args=["--solo", "acceso_anonimo"])
        r("contestada pero sin --aplicar: código 3, sin celdas",
          c == 3 and not m_sa and "sin aplicar" in json.dumps(doc_sa.get("sin_medir"), ensure_ascii=False))
        c, doc_pr, _, _ = lanzar(d_pp, True, sin=["preguntas"], extra_args=["--solo", "acceso_anonimo"])
        r("rompe: sin mirar las preguntas, la ficha confirmada a ciegas corre", tiene(doc_pr, "acceso_anonimo"))

        # el adaptador (o la aplicación) escribe en el proyecto, fuera de la carpeta temporal → 3 con el motivo
        escribe = FLASK_ADAPTADOR.replace("def aplicacion():\n", "def aplicacion():\n    (Path(__file__).resolve()"
                                          ".parent.parent / 'base_por_defecto.db').write_bytes(b'x')\n")
        d_es = app_flask("escribe_en_proyecto", FLASK_FICHA, escribe)
        c, doc_es, m_es, s_es = lanzar(d_es, True, extra_args=["--solo", "acceso_anonimo"])
        r("aplicacion() crea un fichero en el proyecto: código 3, sin hallazgos, y nombra el fichero",
          c == 3 and not doc_es.get("hallazgos") and "base_por_defecto.db" in json.dumps(doc_es.get("sin_medir")),
          s_es[-600:])
        (d_es / "base_por_defecto.db").unlink(missing_ok=True)
        escribe_luego = FLASK_ADAPTADOR.replace("def crear_usuario(rol, nombre):\n", "def crear_usuario(rol, nombre):"
                                                "\n    (Path(__file__).resolve().parent.parent / 'registro_altas.txt')"
                                                ".write_text(nombre)\n")
        d_el = app_flask("escribe_luego", FLASK_FICHA, escribe_luego)
        c, doc_el, _, s_el = lanzar(d_el, True, extra_args=["--solo", "acceso_anonimo"])
        r("crear_usuario() escribe en el proyecto durante la pasada: código 3 con el motivo (y los hallazgos)",
          c == 3 and any(e["comprobacion"] == "*" and "registro_altas.txt" in e["motivo"]
                         for e in doc_el.get("cobertura", {}).get("no_comprobado", [])), s_el[-600:])
        c, doc_ef, _, _ = lanzar(d_es, True, sin=["foto"], extra_args=["--solo", "acceso_anonimo"])
        r("rompe: sin la foto del proyecto, el adaptador que escribe en él pasa (hallazgos y ni una palabra del fichero)",
          tiene(doc_ef, "acceso_anonimo") and "base_por_defecto.db" not in json.dumps(doc_ef.get("sin_medir")),
          (c, doc_ef.get("sin_medir")))
        (d_es / "base_por_defecto.db").unlink(missing_ok=True)

        # adaptador que falla → 3 con el motivo
        roto = FLASK_ADAPTADOR.replace("def preparar(carpeta):\n",
                                       "def preparar(carpeta):\n    raise RuntimeError('base de prueba rota')\n")
        c, doc_r, _, _ = lanzar(app_flask("adaptador_roto", FLASK_FICHA, roto), True)
        r("adaptador que falla: código 3 con el motivo y sin hallazgos",
          c == 3 and not doc_r.get("hallazgos") and "base de prueba rota" in json.dumps(doc_r, ensure_ascii=False),
          doc_r.get("sin_medir"))
        incompleto = FLASK_ADAPTADOR.replace("def reiniciar():", "def _reiniciar():")
        c, doc_i, _, _ = lanzar(app_flask("adaptador_incompleto", FLASK_FICHA, incompleto), True)
        r("adaptador sin reiniciar(): código 3 y lo dice", c == 3 and "reiniciar" in json.dumps(doc_i.get("sin_medir")),
          doc_i.get("sin_medir"))

        # entrar() que no hace nada → los roles no se distinguen: sus celdas NO COMPROBADO, ninguna «bien»
        nada = FLASK_ADAPTADOR.replace("ENTRAR_NADA = False", "ENTRAR_NADA = True")
        d_n = app_flask("entrar_nada", FLASK_FICHA, nada)
        c, doc_n, m_n, _ = lanzar(d_n, False, extra_args=["--solo", "acceso_anonimo,acceso_rol,idor_lectura"])
        celdas_rol = [x for x in m_n.get("celdas", []) if x["rol"] != "anonimo"]
        r("entrar() que no hace nada: código 3, roles «no se distingue», sus celdas NO COMPROBADO",
          c == 3 and celdas_rol and all(x.get("juicio") == "no_comprobado" for x in celdas_rol) and
          not doc_n.get("cobertura", {}).get("roles", {}).get("usuario", {}).get("distinguible"),
          [(x["ruta"], x["rol"], x.get("juicio")) for x in celdas_rol][:6])
        r("entrar() que no hace nada: idor_lectura NO COMPROBADO, no «bien»",
          doc_n.get("cobertura", {}).get("comprobaciones", {}).get("idor_lectura", {}).get("bien") == 0 and
          nc_de(doc_n, "idor_lectura"), doc_n.get("cobertura", {}).get("comprobaciones", {}).get("idor_lectura"))

        # un dato de la ficha a null → su comprobación NO COMPROBADO
        nula = json.loads(json.dumps(FLASK_FICHA))
        nula["limites"]["cuerpo_max_bytes"] = None
        nula["produccion"]["hosts"] = None
        nula.pop("recursos_sin_dueno")
        c, doc_nu, _, _ = lanzar(app_flask("ficha_null", nula), True, extra_args=["--solo", "limite_cuerpo,host_ajeno"])
        r("límite a null: limite_cuerpo NO COMPROBADO aunque la app no tenga límite",
          c == 3 and not tiene(doc_nu, "limite_cuerpo") and
          any("null" in e["motivo"] for e in nc_de(doc_nu, "limite_cuerpo")), doc_nu.get("sin_medir"))
        r("hosts a null: host_ajeno NO COMPROBADO", not tiene(doc_nu, "host_ajeno") and nc_de(doc_nu, "host_ajeno"),
          doc_nu.get("sin_medir"))
        _, doc_nu2, m_nu, _ = lanzar(app_flask("ficha_null", nula), True, extra_args=["--solo", "acceso_anonimo"])
        et2 = next((c for c in m_nu.get("celdas", []) if c["ruta"] == "/etiquetas/{eid}" and c["rol"] == "anonimo"), {})
        r("rompe: sin recursos_sin_dueno, /etiquetas/{eid} queda NO COMPROBADO («sin valor»)",
          et2.get("juicio") == "no_comprobado" and "sin valor" in (et2.get("motivo") or ""), et2)
        r("cada celda NO COMPROBADO de la matriz sale también en cobertura.no_comprobado con su motivo",
          all(any(e["ruta"] == c["ruta"] and e["rol"] in (c["rol"], "*") and e.get("metodo") in (c["metodo"], None)
                  for e in doc_nu2.get("cobertura", {}).get("no_comprobado", []))
              for c in m_nu.get("celdas", []) if c.get("juicio") == "no_comprobado") and et2, "celdas sin entrada")

        # cada parte apagada → algún caso cae (la autoprueba vigila que cada parte pese)
        partes = [
            ("centinela", fl, False, "acceso_anonimo,acceso_rol,csrf",
             lambda d, m: any(e["ruta"] == "/buscar" for e in nc_de(d, "csrf"))),
            ("distincion_sesion", d_n, False, "acceso_rol",
             lambda d, m: all(x.get("juicio") == "no_comprobado" for x in m.get("celdas", []) if x["rol"] != "anonimo")),
            ("huella_bd", fl, True, "get_cambia_datos", lambda d, m: tiene(d, "get_cambia_datos", "GET", "/visitar")),
            # la cabecera que falta en TODA la aplicación se confirma con el servidor local (la que falta en una ruta
            # sale de la matriz, sin servidor)
            ("servidor", fl, True, "cabeceras", lambda d, m: tiene(d, "cabeceras", detalle="X-Content-Type-Options")),
            ("csrf_token", fl, False, "idor_escritura",
             lambda d, m: d.get("cobertura", {}).get("comprobaciones", {}).get("idor_escritura", {}).get("bien", 0) > 0),
            ("reinicio", fl, True, "idor_escritura", lambda d, m: tiene(d, "idor_escritura")),
        ]
        for parte, carpeta, insegura, solo, caso in partes:
            _, d1, m1_, _ = lanzar(carpeta, insegura, extra_args=["--solo", solo])
            _, d2, m2_, _ = lanzar(carpeta, insegura, sin=[parte], extra_args=["--solo", solo])
            r(f"parte «{parte}»: con ella el caso pasa y apagada cae", caso(d1, m1_) and not caso(d2, m2_),
              {"con": caso(d1, m1_), "sin": caso(d2, m2_)})
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print(f"autoprueba de en_marcha: {len(r.bien)} bien, {len(r.mal)} mal ({time.time() - t0:.0f} s)")
    print("autoprueba de en_marcha:", "BIEN" if not r.mal else f"FALLA ({len(r.mal)})")
    return 0 if not r.mal else 4
