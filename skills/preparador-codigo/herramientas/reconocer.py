"""Reconocimiento de un proyecto web en Python: lo que hay que saber antes de prepararlo para los agentes de código.

Uso:
  reconocer.py <carpeta del proyecto> [--salida reconocimiento.json]

Solo lee. Saca, con el fichero de donde sale cada dato:
- **pila:** Django (manage.py con django), Flask (Flask(__name__), create_app, FlaskGroup, blueprints, cargadores de
  plantillas con prefijo), FastAPI (FastAPI(), APIRouter, include_router, lifespan, ajustes de pydantic-settings y su
  env_file, alembic, [tool.fastapi] entrypoint), Node (package.json); la base de datos y los
  servicios de docker-compose; **el Python que pide** (requires-python, .python-version y `distutils`, que no existe
  desde 3.12);
- **cómo se arranca:** scripts, comandos de package.json, Dockerfile, serve.py/wsgi.py, .flaskenv; recarga y gevent;
- **pruebas y datos de ejemplo:** settings de pruebas, conftest, factorías, fixtures, comandos de sembrado y scripts
  sueltos (populate.py, seed*.py), órdenes de la CLI de Flask, Faker; **dependencias `dev`** (dependency-groups,
  extras, requirements-dev…) con la orden exacta para instalarlas; **la orden de las pruebas** (Makefile, pytest) y
  si usa xdist;
- **acceso:** formularios con contraseña, variables de contraseña (solo el nombre), CSRF en el HTML (nonce,
  csrf_token) y sesiones guardadas en el servidor (caché, Redis, Flask-Session);
- **servicios externos:** variables de URL, host o API (las de la base de datos van aparte: no son un servicio
  externo) y puertos locales escritos en el código: pueden ser servicios reales de ESTA máquina;
- **llamadas salientes:** requests, httpx, urlopen, boto3, smtplib… con el destino si está escrito, en qué función,
  qué variable de configuración la condiciona y si se llama al arrancar (desde create_app);
- **escribe dentro del repositorio:** rutas por defecto junto a `__file__`/BASE_DIR (base SQLite, subidas,
  registros, caché), ficheros que se abren para escribir con ruta relativa (en el directorio actual) y lo que el
  `.gitignore` reconoce como datos;
- **hilos al arrancar:** apps.py cuyo ready() arranca hilos o planificadores;
- **secretos publicados:** ficheros con aspecto de secreto. Solo el nombre: el contenido NO se lee;
- **cómo están hechas las pruebas:** conftest con TestClient sin `with`, ASGITransport sin LifespanManager,
  dependency_overrides sin clear() (P5), --nomigrations o MIGRATION_MODULES o SQLite en los ajustes de prueba (P2),
  conftest que BORRA datos (delete, TRUNCATE, flushdb, cache.clear: P3), pytest-randomly y pytest-cov (P1, P7), la
  fuente de la cobertura;
- **motor de producción probable** (P2): imágenes de compose, URL por defecto y ENGINE de los ajustes;
- **trampas:** flujos de eventos (SSE: un GET que no termina), SQLite en WAL (copiar con la API de backup), plantillas
  en caché, sesión en caché del servidor, env_file relativo al directorio actual, alembic sin aplicar.
Imprime un resumen y propone valores para comprobar_servicios.py y linea_base.py (marco, motor de producción).
"""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

for _f in (sys.stdout, sys.stderr):
    try:
        _f.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


# Códigos de salida (SKILL.md, «Códigos de salida»): 0 todo medido y sin hallazgos · 1 hallazgos o regresiones ·
# 2 uso incorrecto · 3 algo quedó sin medir (manda sobre el 1) · 4 se colgó, falló o el servidor no estaba listo.
def _salir(codigo, mensaje=None):
    if mensaje:
        print(mensaje, file=sys.stderr, flush=True)
    sys.exit(codigo)


def _error_inesperado(tipo, valor, traza):
    """Una traza sin capturar sale con 4 (falló), no con el 1 de Python, que un guion leería como «hay hallazgos». Un
    fichero o un módulo que no existen son de uso o de instalación: 2."""
    import os
    sys.__excepthook__(tipo, valor, traza)
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.flush()
        except Exception:  # noqa: BLE001
            pass
    os._exit(2 if issubclass(tipo, (FileNotFoundError, ModuleNotFoundError)) else 4)


sys.excepthook = _error_inesperado

if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
    print(__doc__)
    sys.exit(0 if len(sys.argv) > 1 else 2)
raiz = Path(sys.argv[1]).resolve()
salida = Path(sys.argv[sys.argv.index("--salida") + 1]) if "--salida" in sys.argv else None
FUERA = {".git", "node_modules", "venv", ".venv", "env", "__pycache__", "staticfiles", "dist", "build", ".next", "vendor",
         ".tox", ".mypy_cache", ".pytest_cache", "site-packages"}
_cache = {}


def ficheros(*patrones):
    vistos = set()
    for patron in patrones:
        for f in raiz.glob(patron):
            if f in vistos:
                continue
            vistos.add(f)
            if f.is_file() and not (set(f.relative_to(raiz).parts) & FUERA):
                yield f


def rel(f):
    return f.relative_to(raiz).as_posix()


def leer(f, limite=400_000):
    if f not in _cache:
        try:
            _cache[f] = f.read_text(encoding="utf-8", errors="replace")[:limite]
        except OSError:
            _cache[f] = ""
    return _cache[f]


def es_prueba(f):
    partes = f.relative_to(raiz).parts
    return any(p in ("tests", "test", "testing") for p in partes[:-1]) or f.name.startswith("test_") \
        or f.name.endswith("_test.py") or f.name == "conftest.py"


def es_tercero(f):
    """Bibliotecas copiadas en el repositorio (minificadas o en carpetas de terceros): no son el proyecto."""
    p = rel(f).lower()
    return ".min." in p or re.search(r"(^|/)(vendor|vendors|lib|libs|third[_-]?party|plugins/[^/]+/vendor)/", p) is not None


r = {"raiz": str(raiz), "pila": [], "python_requerido": [], "arranque": [], "pruebas_y_datos": [],
     "dependencias_dev": {}, "pruebas": {}, "acceso": [], "servicios_externos": [], "variables_de_base_de_datos": [],
     "llamadas_salientes": [], "escribe_en_el_repositorio": [], "hilos_al_arrancar": [], "secretos_publicados": [],
     "flask": {}, "fastapi": {}, "trampas": [], "motor_produccion_probable": [], "propuesta_comprobacion": {}}

PY = [f for f in ficheros("**/*.py")]
PY_CODIGO = [f for f in PY if not es_prueba(f)]

# --- pila
for f in ficheros("**/manage.py"):
    t = leer(f)
    if re.search(r"django|DJANGO_SETTINGS_MODULE|execute_from_command_line", t):
        r["pila"].append(f"Django: {rel(f)}")
    elif re.search(r"FlaskGroup|flask\.cli|from flask", t):
        r["pila"].append(f"Flask: {rel(f)} (manage.py con FlaskGroup: la CLI de Flask, no Django)")
    else:
        r["pila"].append(f"manage.py sin marco reconocido: {rel(f)}")
for f in ficheros("**/settings*.py"):
    t = leer(f)
    for m in re.finditer(r"ENGINE['\"]?\s*[:=,]\s*[^'\"]*['\"]([\w.]+)['\"]", t):
        r["pila"].append(f"base de datos {m.group(1)} ({rel(f)})")
    if "pgvector" in t or "VectorField" in t:
        r["pila"].append(f"pgvector ({rel(f)})")
    for v in sorted(set(re.findall(r"['\"]?([A-Z_]*(?:PASSWORD|ACCESS|TOKEN)[A-Z_]*)['\"]?\s*=", t))):
        if "AUTH_PASSWORD_VALIDATORS" not in v:
            r["acceso"].append(f"variable {v} ({rel(f)}) — valor no leído")

# --- Flask
fl = r["flask"]
apps_flask, fabricas, blueprints, cargadores = [], [], 0, []
for f in PY_CODIGO:
    t = leer(f)
    if re.search(r"\bFlask\(\s*__name__", t) or re.search(r"class \w+\(Flask\)", t):
        apps_flask.append(rel(f))
    if re.search(r"^def (create_app|make_app)\(", t, re.M):
        fabricas.append(f"{rel(f)}: " + ", ".join(re.findall(r"^def ((?:create|make)_app\([^)]*\))", t, re.M)))
    blueprints += len(re.findall(r"\bBlueprint\(", t))
    for m in re.finditer(r"(PrefixLoader|ChoiceLoader|class \w+\((?:jinja2\.)?FileSystemLoader\)|jinja_loader\s*=)", t):
        cargadores.append(f"{rel(f)}: {m.group(1)}")
    if "template_folder=" in t:
        cargadores.append(f"{rel(f)}: template_folder=")
if apps_flask or fabricas:
    fl["aplicacion"] = apps_flask[:8]
    fl["fabricas"] = fabricas[:8]
    fl["blueprints"] = blueprints
    fl["cargadores_de_plantillas"] = sorted(set(cargadores))[:12]
    for f in ficheros(".flaskenv", "**/.flaskenv"):
        fl["flaskenv"] = [l for l in leer(f).splitlines() if l.strip() and not l.startswith("#")]
    if not any(p.startswith("Flask") for p in r["pila"]):
        r["pila"].append("Flask: " + (fabricas[0] if fabricas else apps_flask[0]))
    if cargadores:
        r["trampas"].append("Plantillas con prefijo o cargador propio (" + "; ".join(sorted(set(cargadores))[:4]) +
                            "): las carpetas del INVENTARIO salen de rutas_flask.py (raices_plantillas.json). "
                            "Nada de uniones de directorio para el inventario.")

for f in ficheros("**/package.json"):
    try:
        pj = json.loads(leer(f))
    except json.JSONDecodeError:
        continue
    deps = {**pj.get("dependencies", {}), **pj.get("devDependencies", {})}
    marcos = [k for k in ("react", "vue", "next", "nuxt", "svelte", "@angular/core", "vite", "tailwindcss", "alpinejs",
                          "bootstrap") if k in deps]
    r["pila"].append(f"Node {rel(f)}: {', '.join(marcos) or 'sin marco conocido'}")
    for k, v in pj.get("scripts", {}).items():
        if k in ("dev", "start", "serve", "preview", "build"):
            r["arranque"].append(f"npm run {k} → {v} ({rel(f)})")
for f in ficheros("**/requirements*.txt", "**/pyproject.toml", "Gemfile", "composer.json"):
    t = leer(f).lower()
    for marco in ("flask", "fastapi", "rails", "laravel", "django"):
        if re.search(rf"(^|[\s\"'])({marco})([\s=<>~!\[\"';,]|$)", t, re.M):
            r["pila"].append(f"{marco} ({rel(f)})")
for f in ficheros("**/docker-compose*.yml", "**/compose*.yml"):
    imagenes = re.findall(r"image:\s*([^\s]+)", leer(f))
    r["pila"].append(f"compose {rel(f)}: {', '.join(imagenes)}")
for f in ficheros("**/start*.sh", "**/start*.bat", "**/iniciar*.sh", "**/iniciar*.bat", "**/run*.sh", "**/Dockerfile",
                  "serve.py", "wsgi.py", "run.py", "app.py", "**/Procfile"):
    t = leer(f)
    notas = []
    if re.search(r"monkey\.patch_all|gevent", t):
        notas.append("gevent")
    if re.search(r"debug\s*=\s*True|use_reloader\s*=\s*True|--reload\b", t):
        notas.append("recarga/depuración")
    if re.search(r"\.run\([^)]*port\s*=\s*(\d+)", t):
        notas.append("puerto " + re.search(r"\.run\([^)]*port\s*=\s*(\d+)", t).group(1))
    r["arranque"].append(rel(f) + (f" ({', '.join(notas)}: para la prueba, un servidor.py propio sin eso)" if notas else ""))

# --- Python requerido
for f in ficheros("pyproject.toml", "setup.cfg", "setup.py"):
    m = re.search(r"""(?:requires-python|python_requires)\s*=\s*["']([^"']+)["']""", leer(f))
    if m:
        r["python_requerido"].append(f"{m.group(1)} ({rel(f)})")
for f in ficheros(".python-version", "runtime.txt", ".tool-versions"):
    r["python_requerido"].append(f"{leer(f).strip()[:40]} ({rel(f)})")
for f in ficheros("**/Dockerfile"):
    for m in re.findall(r"^FROM\s+(python:[\w.\-]+)", leer(f), re.M):
        r["python_requerido"].append(f"{m} ({rel(f)})")
con_distutils = [rel(f) for f in PY_CODIGO if re.search(r"^\s*(from|import)\s+distutils\b", leer(f), re.M)]
if con_distutils:
    r["python_requerido"].append("≤ 3.11: importa distutils, que no existe desde Python 3.12 (" +
                                 ", ".join(con_distutils[:4]) + (" …" if len(con_distutils) > 4 else "") + ")")

# --- pruebas y datos
for f in ficheros("**/settings_test*.py", "**/conftest.py", "**/factories.py", "**/fixtures/*.json",
                  "**/management/commands/*seed*.py", "**/management/commands/*demo*.py",
                  "**/management/commands/*restore*.py", "**/*.sql", "**/*.dump",
                  "populate*.py", "**/populate*.py", "seed*.py", "**/seed*.py", "**/*sembrar*.py", "**/*fixtures*.py",
                  "import.py", "export.py"):
    if f.name == "conftest.py" and len(f.relative_to(raiz).parts) > 3:
        continue
    nota = ""
    t = leer(f) if f.suffix == ".py" else ""
    if re.search(r"^\s*(from faker|import faker)", t, re.M | re.I):
        nota = " (usa Faker: ¿está en las dependencias que se instalan?)"
    if f.name in ("import.py", "export.py"):
        nota = " (copias de seguridad del proyecto: no son datos de prueba)"
    r["pruebas_y_datos"].append(rel(f) + nota)
for f in PY_CODIGO:
    for m in re.finditer(r"@(?:\w+\.)?(?:cli\.)?command\((?:['\"]([\w-]+)['\"])?[^)]*\)\s*\n(?:@.*\n)*def (\w+)", leer(f)):
        nombre = m.group(1) or m.group(2)
        if re.search(r"seed|popul|demo|sample|fake|fixture|sembr|datos", nombre, re.I):
            r["pruebas_y_datos"].append(f"orden de la CLI «{nombre}» ({rel(f)})")

# dependencias de desarrollo y orden de las pruebas
dev = r["dependencias_dev"]
try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None
for f in ficheros("pyproject.toml", "*/pyproject.toml"):
    if not tomllib:
        break
    try:
        pp = tomllib.loads(leer(f))
    except Exception:  # noqa: BLE001
        continue
    for grupo, deps in (pp.get("dependency-groups") or {}).items():
        dev[f"{rel(f)} [dependency-groups] {grupo}"] = [d for d in deps if isinstance(d, str)]
    for grupo, deps in ((pp.get("project") or {}).get("optional-dependencies") or {}).items():
        if re.search(r"dev|test", grupo, re.I):
            dev[f"{rel(f)} [project.optional-dependencies] {grupo}"] = deps
    poetry = (pp.get("tool") or {}).get("poetry") or {}
    for grupo, cfg in (poetry.get("group") or {}).items():
        dev[f"{rel(f)} [tool.poetry.group] {grupo}"] = sorted((cfg.get("dependencies") or {}).keys())
    if poetry.get("dev-dependencies"):
        dev[f"{rel(f)} [tool.poetry.dev-dependencies]"] = sorted(poetry["dev-dependencies"].keys())
for f in ficheros("requirements-dev*.txt", "requirements_dev*.txt", "dev-requirements*.txt", "requirements-test*.txt",
                  "test-requirements*.txt", "development.txt", "requirements/dev*.txt", "requirements/test*.txt",
                  "**/requirements-dev*.txt"):
    dev[rel(f)] = [l.strip() for l in leer(f).splitlines() if l.strip() and not l.startswith(("#", "-r"))]
for f in ficheros("Pipfile"):
    m = re.search(r"\[dev-packages\](.*?)(\n\[|$)", leer(f), re.S)
    if m:
        dev[f"{rel(f)} [dev-packages]"] = re.findall(r"^([\w\-.\[\]]+)\s*=", m.group(1), re.M)
pr = r["pruebas"]
for f in ficheros("pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml", "*/pytest.ini", "*/setup.cfg", "*/pyproject.toml"):
    t = leer(f)
    if re.search(r"^\[(pytest|tool:pytest|tool\.pytest\.ini_options)\]", t, re.M):
        pr.setdefault("configuracion", []).append(rel(f))
for f in ficheros("Makefile"):
    m = re.search(r"^(test\w*):[^\n]*\n((?:\t.*\n?)+)", leer(f), re.M)
    if m:
        pr["makefile"] = f"make {m.group(1)}: " + " ".join(l.strip().rstrip("\\").strip() for l in m.group(2).splitlines())
todas_dev = " ".join(" ".join(v) for v in dev.values()).lower()
pr["xdist"] = ("pytest-xdist en las dependencias dev" if "xdist" in todas_dev else "sin pytest-xdist") + \
    ("; el Makefile ya usa -n" if re.search(r"\s-n\s", pr.get("makefile", "")) else "")
if any(p.startswith("Django") for p in r["pila"]) and "pytest" not in todas_dev:
    pr["orden_probable"] = "python manage.py test (con los ajustes de prueba)"
elif dev or pr.get("configuracion") or list(ficheros("tests/**/*.py", "**/tests/test_*.py")):
    pr["orden_probable"] = "pytest" + (" -n 4" if "xdist" in todas_dev else "") + \
        "  (en una copia del repositorio: las pruebas pueden escribir dentro del árbol)"
if dev:
    grupos = [k for k in dev if "dependency-groups" in k]
    pr["instalar_dev"] = (
        "pip >= 25.1: <venv>/python -m pip install --group dev  (en la carpeta del pyproject)" if grupos else
        "pip install -e .[dev]  o  pip install -r <fichero dev>") + \
        "; o la lista literal de dependencias_dev (versiones fijadas del proyecto)"

# --- servicios externos (las variables de la base de datos van aparte)
ES_BD = re.compile(r"DATABASE|SQLALCHEMY|^DB_|_DB_|^POSTGRES|^MYSQL|^SQLITE|^PG(HOST|PORT|USER|DATABASE)")
VAR_SERVICIO = re.compile(r"""(?:os\.environ\.get|os\.getenv|environ\[|config|env)\(?\s*\[?['"]([A-Z0-9_]*(?:URL|URI|API|HOST|ENDPOINT|BASE)[A-Z0-9_]*)['"]""")
vistas_var = set()
for f in PY:
    t = leer(f)
    prueba = es_prueba(f)
    for v in VAR_SERVICIO.findall(t):
        if v in vistas_var:
            continue
        vistas_var.add(v)
        if ES_BD.search(v):
            r["variables_de_base_de_datos"].append(f"{v} ({rel(f)})")
        elif not prueba:
            r["servicios_externos"].append(f"{v} ({rel(f)})")
    if prueba:
        continue
    for m in re.findall(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|[\d.]+):(\d{2,5})", t):
        r["servicios_externos"].append(f"puerto {m} escrito en {rel(f)} (¿un servicio de esta máquina? apúntalo a 0.0.0.0:9)")
    if f.name == "apps.py" and "def ready" in t and re.search(r"Thread\(|threading|scheduler|start\(", t):
        r["hilos_al_arrancar"].append(f"{rel(f)}: ready() arranca algo (hilo o planificador): apágalo en los ajustes de prueba")
r["servicios_externos"] = sorted(set(r["servicios_externos"]))
r["variables_de_base_de_datos"] = sorted(set(r["variables_de_base_de_datos"]))

# --- llamadas salientes: dónde, a qué destino, en qué función, qué variable la condiciona, si se llama al arrancar
LLAMADA = re.compile(r"\b(requests\.(?:get|post|put|patch|delete|head|request|Session)\(|httpx\.(?:get|post|put|patch|"
                     r"delete|request|Client|AsyncClient)\(|urlopen\(|aiohttp\.ClientSession\(|boto3\.(?:client|resource|"
                     r"session\.Session)\(|smtplib\.SMTP(?:_SSL)?\(|urllib3\.PoolManager\(|http\.client\.HTTPS?Connection\()")
CONFIG_VAR = re.compile(r"""(?:get_app_config|config\.get|app\.config\.get|config\[|getenv|environ\.get|environ\[)\(?\s*\[?["']([A-Z][A-Z0-9_]{2,})["']""")
arranque_txt = "\n".join(leer(f) for f in PY_CODIGO if re.search(r"^def (create_app|make_app)\(", leer(f), re.M))
for f in PY_CODIGO:
    t = leer(f)
    if not LLAMADA.search(t):
        continue
    lineas = t.splitlines()
    for n, linea in enumerate(lineas):
        m = LLAMADA.search(linea)
        if not m or linea.lstrip().startswith("#"):
            continue
        ventana = "\n".join(lineas[max(0, n - 3):n + 6])
        destino = re.search(r"https?://[^\s\"'/]+", ventana)
        funcion, ini = None, 0
        for k in range(n, -1, -1):
            mf = re.match(r"\s*(?:async\s+)?def (\w+)\(", lineas[k])
            if mf:
                funcion, ini = mf.group(1), k
                break
        cuerpo = "\n".join(lineas[ini:n + 1])
        condiciones = sorted(set(CONFIG_VAR.findall(cuerpo)) - {"SQLALCHEMY_DATABASE_URI"})
        al_arrancar = bool(funcion and re.search(rf"\b{funcion}\(", arranque_txt))
        r["llamadas_salientes"].append(
            f"{rel(f)}:{n + 1} {m.group(1).rstrip('(')}" + (f" → {destino.group(0)}" if destino else "")
            + (f" en {funcion}()" if funcion else "") + (f"; condicionada por {', '.join(condiciones[:4])}" if condiciones else "")
            + ("; SE LLAMA AL ARRANCAR (create_app): apágala en los ajustes de prueba" if al_arrancar else ""))
r["llamadas_salientes"].sort(key=lambda x: ("ARRANCAR" not in x, x))

# --- lo que escribe dentro del repositorio
ESCRIBE_VAR = re.compile(r"(UPLOAD|LOG|MEDIA|CACHE|DATA|DATABASE|SQLITE|SECRET|STATIC_ROOT|TMP|TEMP|STORAGE|FILES_)")
ESCRIBE_LITERAL = re.compile(r"""["'][^"']*(upload|media|logs?\b|\.data|cache|\.db\b|\.sqlite|secret|tmp)[^"']*["']""", re.I)
for f in PY_CODIGO:
    t = leer(f)
    lineas = t.splitlines()
    for n, linea in enumerate(lineas):
        if ("__file__" in linea or "BASE_DIR" in linea) and not linea.lstrip().startswith("#"):
            ini = n
            while ini > max(0, n - 3) and not re.match(r"\s*[\w.\[\]\"']+\s*(:\s*\w+\s*)?=", lineas[ini]):
                ini -= 1
            sentencia = " ".join(l.strip() for l in lineas[ini:n + 2])
            m = re.match(r"\s*([\w.\[\]\"']+)\s*(?::\s*\w+\s*)?=", lineas[ini])
            nombre = m.group(1) if m else ""
            nombre_var = nombre.split(".")[-1].strip("[]\"'")
            if (ESCRIBE_VAR.search(nombre_var) or ESCRIBE_LITERAL.search(sentencia)) and re.search(
                    r"(join|/\s*['\"]|sqlite:///|f['\"])", sentencia) and not re.search(
                    r"(templates|themes|static|\.ini|\.json|\.ya?ml|locale|translations|fixtures)['\"/]", sentencia):
                r["escribe_en_el_repositorio"].append(f"{rel(f)}:{ini + 1} {nombre or sentencia[:60]} (por defecto, "
                                                      f"junto al código: llévalo a la carpeta de trabajo en los ajustes)")
        m = re.search(r"""\bopen\(\s*["']([^"'/\\:]+)["']\s*,\s*["']([wa]b?\+?)["']""", linea)
        if m:
            r["escribe_en_el_repositorio"].append(f"{rel(f)}:{n + 1} open('{m.group(1)}', '{m.group(2)}') escribe en el "
                                                  f"DIRECTORIO ACTUAL: arranca con cwd en la carpeta de trabajo (CWD_ARRANQUE)")
for f in ficheros(".gitignore"):
    datos = [l.strip() for l in leer(f).splitlines() if l.strip() and not l.startswith(("#", "!"))
             and re.search(r"(\.db$|\.sqlite3?$|upload|media|logs?/?$|\.log$|\.data|cache/?$|secret|instance)", l.strip(), re.I)
             and not re.search(r"(pytest|mypy|ruff|\.coverage|pip-log|_cache/$)", l)]
    if datos:
        r["escribe_en_el_repositorio"].append(f"{rel(f)} ignora datos que la app escribe en el árbol: {', '.join(datos[:10])}")
r["escribe_en_el_repositorio"] = list(dict.fromkeys(r["escribe_en_el_repositorio"]))

# secretos publicados: solo el nombre del fichero, nunca su contenido
for f in ficheros("**/.env", "**/.env.*", "**/*token*", "**/*secret*", "**/*.pem", "**/*.key", "**/id_rsa*", "**/*_key",
                  "**/credentials*.json", "**/*ssh*/*", "**/id_ed25519*"):
    if not f.name.endswith((".example", ".sample", ".template")) and f.suffix not in (".py", ".md", ".html", ".js"):
        r["secretos_publicados"].append(f"{rel(f)} — fichero con aspecto de secreto en el repositorio (valor no leído)")

# --- acceso (plantillas: formularios de contraseña y CSRF en el HTML)
plantillas = list(ficheros("**/templates/**/*.html", "**/*.jinja", "**/*.jinja2", "**/*.j2", "**/*.vue", "**/*.jsx",
                           "**/*.tsx"))
for f in plantillas:
    t = leer(f)
    if re.search(r"""type=["']password["']""", t):
        r["acceso"].append(f"formulario con contraseña: {rel(f)} (¿una puerta de inicio de sesión?)")
csrf_html = Counter()
for f in plantillas:
    t = leer(f)
    for m in re.findall(r"""name=["'](csrf_token|nonce|_csrf_token|csrfmiddlewaretoken|authenticity_token|_token)["']""", t):
        csrf_html[m] += 1
    if "csrf_token()" in t:
        csrf_html["csrf_token()"] += 1
if csrf_html:
    campo = next(c for c, _ in csrf_html.most_common() if c != "csrf_token()") if any(c != "csrf_token()" for c in csrf_html) else "csrf_token"
    if campo != "csrfmiddlewaretoken":
        r["acceso"].append(f"token CSRF en el HTML ({dict(csrf_html)}): en sesiones.json, \"csrf_campo\": \"{campo}\", "
                           f"\"csrf_html\": \"name=\\\"{campo}\\\"[^>]*value=\\\"([^\\\"]+)\\\"\"")
sesion_servidor = []
for f in PY_CODIGO:
    t = leer(f)
    if re.search(r"SESSION_TYPE|flask_session|Flask-Session|session_interface\s*=|class \w+\((?:\w+\.)?SessionInterface\)", t):
        sesion_servidor.append(rel(f))
if sesion_servidor:
    r["acceso"].append(f"sesión guardada en el servidor ({', '.join(sesion_servidor[:4])}): si el servidor se reinicia "
                       "o se vacía su caché, las cookies dejan de valer")
    r["trampas"].append("Sesión en el servidor (caché/Redis): un reinicio invalida las sesiones; el adaptador vuelve a "
                        "entrar en arrancar(). No vacíes la caché entre peticiones (cierra todas las sesiones).")

# flujos de eventos y otras trampas
JS = [f for f in ficheros("**/*.js", "**/*.ts") if not es_tercero(f)]
sse = [rel(f) for f in PY_CODIGO if "text/event-stream" in leer(f)] + \
      [rel(f) for f in JS + plantillas if "EventSource(" in leer(f) and not es_tercero(f)]
if sse:
    r["trampas"].append(f"Flujo de eventos (SSE) en {', '.join(sorted(set(sse))[:4])}: un GET a esa ruta no termina "
                        "nunca; sácala de rutas.json (o apágala en los ajustes de prueba: SERVER_SENT_EVENTS o parecida) "
                        "o las instantáneas HTTP agotarán su tope.")
wal = [rel(f) for f in PY_CODIGO if re.search(r"journal_mode\s*=?\s*['\"]?WAL", leer(f), re.I)]
sqlite = any("sqlite" in x.lower() and "test" not in x.lower() for x in r["pila"]) or \
    any("sqlite://" in leer(f) for f in PY_CODIGO if "config" in f.name or "settings" in f.name)
if wal or sqlite:
    r["trampas"].append("Base SQLite" + (f" en modo WAL ({', '.join(wal[:3])})" if wal else "") + ": cópiala con la "
                        "API de backup de sqlite3 (la plantilla del adaptador lo hace), nunca con cp: con WAL la copia "
                        "puede salir incompleta. Una base por puerto.")
if any(p.startswith("Flask") for p in r["pila"]):
    auto = [rel(f) for f in PY_CODIGO if "TEMPLATES_AUTO_RELOAD" in leer(f)]
    r["trampas"].append("Plantillas en caché: sin depuración, Flask no relee las plantillas. En los ajustes de prueba, "
                        "TEMPLATES_AUTO_RELOAD = True" + (f" (el proyecto ya la lee en {auto[0]})" if auto else ""))
if any(p.startswith("Django") for p in r["pila"]):
    r["trampas"].append("Plantillas en caché: con runserver --noreload el cargador en caché no relee las plantillas. En "
                        "settings_prueba, loaders sin caché (ver SKILL.md).")

# --- FastAPI
fa = r["fastapi"]
apps_fa, routers, includes, overrides_codigo, ajustes_pyd, ciclo = [], 0, 0, [], [], []
for f in PY_CODIGO:
    t = leer(f)
    if re.search(r"\bFastAPI\(", t):
        apps_fa.append(rel(f))
    routers += len(re.findall(r"\bAPIRouter\(", t))
    includes += len(re.findall(r"\.include_router\(", t))
    if re.search(r"class \w+\((?:pydantic_settings\.)?BaseSettings\)", t):
        ajustes_pyd.append(rel(f))
    if re.search(r"lifespan\s*=|@app\.on_event\(", t):
        ciclo.append(rel(f) + (" (on_event: obsoleto)" if "on_event(" in t else " (lifespan)"))
    if "dependency_overrides" in t:
        overrides_codigo.append(rel(f))
for f in ficheros("pyproject.toml", "*/pyproject.toml"):
    m = re.search(r"\[tool\.fastapi\][^\[]*?entrypoint\s*=\s*[\"']([^\"']+)", leer(f), re.S)
    if m:
        fa["entrypoint"] = f"{m.group(1)} ({rel(f)})"
if apps_fa:
    fa.update(aplicacion=apps_fa[:6], routers=routers, include_router=includes,
              ajustes_pydantic=ajustes_pyd[:6], ciclo_de_vida=ciclo[:6],
              alembic=[rel(f) for f in ficheros("**/alembic.ini")][:3])
    if not any(p.startswith("FastAPI") for p in r["pila"]):
        r["pila"].append("FastAPI: " + (fa.get("entrypoint") or apps_fa[0]))
    for f in ajustes_pyd:
        m = re.search(r"env_file\s*=\s*[\"']([^\"']+)", leer(raiz / f))
        if m:
            r["trampas"].append(f"Ajustes de pydantic-settings con env_file={m.group(1)!r} ({f}): es RELATIVO AL "
                                "DIRECTORIO ACTUAL. Lo que diga ese .env entra en las pruebas y en el servidor si no "
                                "lo tapan las variables: comprueba los servicios con comprobar_servicios.py desde el "
                                "mismo directorio y con las mismas variables.")
    if fa.get("alembic"):
        r["trampas"].append("Alembic: las pruebas no migran solas si el conftest no lo hace; aplica `alembic upgrade "
                            "head` a la base de PRUEBAS (del mismo motor que producción) antes de la línea base.")

# --- pruebas: cómo están hechas (P2, P5, P6) y qué falta para la línea base (P1, P7)
pc = r["pruebas"]
conftests = [f for f in ficheros("**/conftest.py")]
avisos = pc.setdefault("avisos", [])
for f in conftests:
    t = leer(f)
    for n, linea in enumerate(t.splitlines(), 1):
        if re.search(r"\bTestClient\(", linea) and not re.search(r"\bwith\b", linea) and "import" not in linea:
            avisos.append(f"P5 {rel(f)}:{n} TestClient(...) sin `with`: no se ejecuta el ciclo de vida (lifespan) de "
                          "la app; con `with TestClient(app) as c:` sí")
    if "ASGITransport" in t and "LifespanManager" not in t:
        avisos.append(f"P5 {rel(f)}: ASGITransport sin LifespanManager: el lifespan no se ejecuta")
    if "dependency_overrides[" in t and "dependency_overrides.clear()" not in t and "dependency_overrides = {}" not in t:
        avisos.append(f"P5 {rel(f)}: dependency_overrides sin .clear(): una sustitución se queda para las pruebas "
                      "siguientes (y el orden cambia el resultado)")
    if "pytest_asyncio" in t and re.search(r"mark\.anyio|anyio_backend", t):
        avisos.append(f"P5 {rel(f)}: mezcla pytest-asyncio y anyio")
    if re.search(r"\bengine\b|SessionLocal|get_db", t) and "dependency_overrides" not in t and fa:
        avisos.append(f"P5 {rel(f)}: las pruebas usan la base de los AJUSTES (engine o sesión del proyecto) sin "
                      "dependency_overrides: la base de pruebas es la que digan las variables; compruébala antes "
                      "(comprobar_servicios.py) y dale una base PROPIA, distinta de la del servidor")
    if re.search(r"delete\(|TRUNCATE|drop_all|flushdb|flushall|cache\.clear\(\)", t):
        avisos.append(f"P3 {rel(f)}: el conftest BORRA datos (delete/TRUNCATE/drop_all/flushdb/cache.clear): si los "
                      "ajustes apuntan a un servicio real, lo vacía")
textos_config = []
for f in ficheros("pytest.ini", "setup.cfg", "tox.ini", "pyproject.toml", "**/pytest.ini"):
    t = leer(f)
    m = re.findall(r"addopts\s*=\s*(.+)", t)
    textos_config += [f"{rel(f)}: {x.strip()}" for x in m]
    if re.search(r"--no-?migrations", t):
        avisos.append(f"P2 {rel(f)}: --nomigrations en la configuración de pytest: la base de pruebas no sale de las "
                      "migraciones (linea_base.py fuerza --migrations)")
    m = re.search(r"DJANGO_SETTINGS_MODULE\s*=\s*([\w.]+)", t)
    if m:
        pc["django_settings_de_pruebas"] = f"{m.group(1)} ({rel(f)})"
if textos_config:
    pc["addopts"] = textos_config[:6]
ajustes_de_pruebas = []
for f in ficheros("**/settings_test*.py", "**/test_settings*.py", "**/settings/test*.py", "**/settings_tests*.py"):
    # un fichero de pruebas (tests/…/test_settings.py: prueba la pantalla de ajustes) NO son ajustes de pruebas
    if f.name.startswith("test_") and any(p in ("tests", "test") for p in f.relative_to(raiz).parts[:-1]):
        continue
    if "def test_" in leer(f) and not re.search(r"^[A-Z_]+\s*=", leer(f), re.M):
        continue
    ajustes_de_pruebas.append(rel(f))
    t = leer(f)
    if "MIGRATION_MODULES" in t:
        avisos.append(f"P2 {rel(f)}: MIGRATION_MODULES en los ajustes de prueba (¿migraciones apagadas?)")
    if re.search(r"sqlite3", t):
        avisos.append(f"P2 {rel(f)}: SQLite en los ajustes de prueba: ¿es el motor de producción?")
pc["pytest_randomly"] = "en las dependencias dev" if "randomly" in todas_dev else \
    "NO está: linea_base.py --instalar lo pone en el venv de prueba (pasada aleatoria, P1)"
pc["pytest_cov"] = "en las dependencias dev" if "pytest-cov" in todas_dev or "pytest_cov" in todas_dev else \
    ("coverage sí, pytest-cov no" if "coverage" in todas_dev else "NO está") + \
    ": linea_base.py --instalar lo pone (cobertura de ramas, P7)"
pc["pytest_django"] = "sí" if "pytest-django" in todas_dev else "no"
fuentes = []
for f in ficheros("pyproject.toml", "setup.cfg", ".coveragerc", "*/pyproject.toml", "*/setup.cfg", "*/.coveragerc"):
    m = re.search(r"\[(?:tool\.coverage\.run|coverage:run|run)\][^\[]*?source\s*=\s*(\[[^\]]*\]|.+)", leer(f), re.S)
    if m:
        fuentes.append(f"{m.group(1).strip()} ({rel(f)})")
pc["cobertura_fuente"] = fuentes or "sin [coverage:run] source: pasa --cov <paquete> a linea_base.py"

# --- motor de producción (P2): de compose, Dockerfile, ajustes y URL por defecto
motores = []
for f in ficheros("**/docker-compose*.yml", "**/compose*.yml"):
    for img in re.findall(r"image:\s*([^\s]+)", leer(f)):
        for clave, motor in (("postgis", "postgresql"), ("postgres", "postgresql"), ("pgvector", "postgresql"),
                             ("mysql", "mysql"), ("mariadb", "mysql")):
            if clave in img:
                motores.append(f"{motor} (imagen {img} en {rel(f)})")
                break
for f in ficheros("**/settings.py", "**/settings/*.py", "**/config.py", "**/config/*.py", "**/.env.example", ".env.sample"):
    t = leer(f)
    for m in re.finditer(r"(postgres(?:ql)?|mysql|mariadb|sqlite)(?:\+\w+)?://", t):
        motores.append(f"{'postgresql' if m.group(1).startswith('postgres') else 'mysql' if m.group(1) in ('mysql', 'mariadb') else 'sqlite'} (URL en {rel(f)})")
    for m in re.finditer(r"django\.db\.backends\.(\w+)", t):
        motores.append(f"{m.group(1)} (ENGINE en {rel(f)})")
r["motor_produccion_probable"] = sorted(set(motores))[:8]

# --- propuesta para comprobar_servicios.py y linea_base.py (comprobar a mano)
prop = r["propuesta_comprobacion"]
marco = "django" if any(p.startswith("Django") for p in r["pila"]) else \
    "fastapi" if apps_fa else "flask" if (apps_flask or fabricas) else None
prop["marco"] = marco
candidatos = [m.split(" ")[0] for m in motores if not m.startswith("sqlite")] or [m.split(" ")[0] for m in motores]
if candidatos:
    prop["motor_produccion"] = Counter(candidatos).most_common(1)[0][0]
if ajustes_de_pruebas:
    prop["ajustes_de_pruebas_del_proyecto"] = ajustes_de_pruebas[:6]
    prop["ajustes_de_pruebas_nota"] = ("los ajustes de la línea base HEREDAN de estos (quitan middlewares, manifiestos, "
                                       "servicios…), no de los del servidor de prueba: con los del servidor, muchas "
                                       "pruebas fallan por el entorno y no por el código")
prop["recordatorio"] = ("comprobar_servicios.py antes de correr nada (base, caché, cola y correo de PRUEBA locales y "
                        "declarados desechables); después linea_base.py (dos pasadas, ramas)")

for _clave, _v in list(r.items()):                  # sin entradas repetidas
    if isinstance(_v, list):
        r[_clave] = list(dict.fromkeys(_v))
print(f"Proyecto: {raiz}")
for clave in ("pila", "python_requerido", "arranque", "pruebas_y_datos", "acceso", "servicios_externos",
              "variables_de_base_de_datos", "llamadas_salientes", "escribe_en_el_repositorio", "hilos_al_arrancar",
              "secretos_publicados", "motor_produccion_probable", "trampas"):
    valores = r[clave]
    print(f"- {clave}: {len(valores)}")
    for v in valores[:12]:
        print(f"    {v}")
    if len(valores) > 12:
        print(f"    … y {len(valores) - 12} más")
for grupo in ("flask", "fastapi"):
    if r[grupo]:
        print(f"- {grupo}:")
        for k, v in r[grupo].items():
            print(f"    {k}: {v}")
print(f"- dependencias_dev: {len(dev)} grupos")
for k, v in dev.items():
    print(f"    {k}: {', '.join(v[:12])}{' …' if len(v) > 12 else ''}")
print("- pruebas:")
for k, v in pr.items():
    if k == "avisos":
        print(f"    avisos: {len(v)}")
        for x in v[:15]:
            print(f"      {x}")
    else:
        print(f"    {k}: {v}")
print("- propuesta para comprobar_servicios.py y linea_base.py (comprobar a mano):")
for k, v in prop.items():
    print(f"    {k} = {v}")
if salida:
    salida.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
