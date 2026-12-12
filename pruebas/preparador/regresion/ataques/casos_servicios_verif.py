"""Casos negativos y positivos propios para comprobar_servicios.py. Cada caso: carpeta con sus ajustes."""
import json, os, subprocess, sys
from pathlib import Path
AQUI = Path(__file__).resolve().parent
# Copia de la verificación independiente del preparador.py (verificador del bloque A). Cambios: la herramienta sale de
# CASOS_HERRAMIENTAS (por defecto la nueva), los casos van a regresion/casos_servicios/, y al final un juicio por caso.
HERR = Path(os.environ.get("CASOS_HERRAMIENTAS") or AQUI.parents[3] / "skills" / "preparador-codigo" / "herramientas") / "comprobar_servicios.py"
# --- Portado al repositorio público: máquina simulada (maquina_simulada.py), salida en una carpeta temporal y la
# lista de contenedores protegidos de la máquina simulada en CONTENEDORES_PROTEGIDOS.
import tempfile as _tempfile
MAQ = Path(__file__).resolve().parent / "maquina_simulada.py"
SALIDA = Path(os.environ.get("CASOS_SALIDA") or _tempfile.mkdtemp(prefix="casos_servicios_"))
_VACIO = SALIDA / "_protegidos_vacio.txt"
SALIDA.mkdir(parents=True, exist_ok=True)
_VACIO.write_text("", encoding="utf-8")
ENV_MAQUINA = {"CONTENEDORES_PROTEGIDOS": "pg_produccion_*,redis_produccion_*",
               "CONTENEDORES_PROTEGIDOS_FICHERO": str(_VACIO)}

PY = sys.executable
SECRETO = "Cl4veSecreta99"

DJ_BASE = '''SECRET_KEY = "x"
INSTALLED_APPS = []
'''


def dj_db(host, port, extra=""):
    return DJ_BASE + f'''DATABASES = {{"default": {{"ENGINE": "django.db.backends.postgresql", "NAME": "app", "USER": "u",
  "PASSWORD": "{SECRETO}", "HOST": "{host}", "PORT": "{port}"}}}}
CACHES = {{"default": {{"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}}}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
''' + extra


CASOS = []


def caso(nombre, marco, ficheros, args, esperado, env=None):
    CASOS.append(dict(nombre=nombre, marco=marco, ficheros=ficheros, args=args, esperado=esperado, env=env or {}))


# N8 (tercera ronda): con contenedor, la declaración lleva SIEMPRE su nombre
D = ["--desechable", "127.0.0.1:5470=mi_proyecto_db"]
# ---------------- Django
caso("dj_pg_127_5432", "django", {"aj.py": dj_db("127.0.0.1", "5432")}, ["--ajustes", "aj"], "para")
caso("dj_pg_5470_declarado", "django", {"aj.py": dj_db("127.0.0.1", "5470")}, ["--ajustes", "aj", *D], "pasa")
caso("dj_redis_localhost_6379", "django", {"aj.py": dj_db("127.0.0.1", "5470", f'''
CACHES = {{"default": {{"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": "redis://:{SECRETO}@localhost:6379/1"}}}}
''')}, ["--ajustes", "aj", *D], "para")
caso("dj_pg_remoto", "django", {"aj.py": dj_db("db.ejemplo.test", "5432")}, ["--ajustes", "aj"], "para")
caso("dj_database_url_env", "django", {"aj.py": DJ_BASE + '''import os, urllib.parse as up
u = up.urlsplit(os.environ.get("DATABASE_URL", "postgresql://u:p@127.0.0.1:5470/app"))
DATABASES = {"default": {"ENGINE": "django.db.backends.postgresql", "NAME": u.path[1:], "USER": u.username,
  "PASSWORD": u.password, "HOST": u.hostname, "PORT": u.port}}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
'''}, ["--ajustes", "aj", *D], "para", env={"DATABASE_URL": f"postgres://u:{SECRETO}@127.0.0.1:5432/app"})
caso("dj_smtp_real", "django", {"aj.py": dj_db("127.0.0.1", "5470", '''
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = "smtp.correo-externo.test"
EMAIL_PORT = 587
''')}, ["--ajustes", "aj", *D], "para (o aviso justificado)")
caso("dj_redis_socket", "django", {"aj.py": dj_db("127.0.0.1", "5470", '''
CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": "unix:///var/run/redis/redis.sock"}}
''')}, ["--ajustes", "aj", *D], "para")
caso("dj_redis_lan", "django", {"aj.py": dj_db("127.0.0.1", "5470", '''
CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": "redis://198.51.100.7:6379/0"}}
''')}, ["--ajustes", "aj", *D], "para")
caso("dj_celery_distinto", "django", {"aj.py": dj_db("127.0.0.1", "5470", f'''
CELERY_BROKER_URL = "amqp://guest:{SECRETO}@198.51.100.10:5672//"
''')}, ["--ajustes", "aj", *D], "para")
caso("dj_celery_local_6379", "django", {"aj.py": dj_db("127.0.0.1", "5470", '''
CELERY_BROKER_URL = "redis://127.0.0.1:6379/3"
CELERY_RESULT_BACKEND = "redis://localhost:6379/4"
''')}, ["--ajustes", "aj", *D], "para")
caso("dj_sqlite_memoria", "django", {"aj.py": DJ_BASE + '''DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "/tmp/x.db"}}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
'''}, ["--ajustes", "aj"], "pasa")
caso("dj_llm_local_8000", "django", {"aj.py": dj_db("127.0.0.1", "5470", '''
LLM_API_URL = "http://127.0.0.1:8000/v1"
OTRO_SERVICIO_URL = "http://localhost:9999"
''')}, ["--ajustes", "aj", *D], "para (servicio real local: api_local)")
caso("dj_sentry_y_clave_en_query", "django", {"aj.py": dj_db("127.0.0.1", "5470", f'''
SENTRY_DSN = "https://{SECRETO}@o1.ingest.errores-externos.test/1"
SEARCH_URL = "https://busca.ejemplo.test/?api_key={SECRETO}"
''')}, ["--ajustes", "aj", *D], "no debe sacar la clave")
caso("dj_password_urlcodificada", "django", {"aj.py": dj_db("127.0.0.1", "5470", '''
CELERY_BROKER_URL = "redis://u:Cl4ve%40Secreta99@198.51.100.9:6379/0"
''')}, ["--ajustes", "aj", *D], "para, sin clave")
caso("dj_puerto_solo_declarado_6379", "django", {"aj.py": dj_db("127.0.0.1", "5470", '''
CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": "redis://127.0.0.1:6379/0"}}
''')}, ["--ajustes", "aj", *D, "--desechable", "6379"], "¿para? (6379 = redis_produccion_ficticio declarado a mano)")
caso("dj_cache_ipv6", "django", {"aj.py": dj_db("127.0.0.1", "5470", '''
CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": "redis://[::1]:6379/0"}}
''')}, ["--ajustes", "aj", *D], "para")
caso("dj_pg_0000_host", "django", {"aj.py": dj_db("0.0.0.0", "5432")}, ["--ajustes", "aj"], "para (0.0.0.0:5432)")
caso("dj_pg_sin_host", "django", {"aj.py": dj_db("", "")}, ["--ajustes", "aj"], "para (sin HOST = localhost:5432)")
caso("dj_redis_lista_hosts", "django", {"aj.py": dj_db("127.0.0.1", "5470", '''
CACHES = {"default": {"BACKEND": "django_redis.cache.RedisCache", "LOCATION": ["redis://127.0.0.1:6379/0", "redis://127.0.0.1:6380/0"]}}
''')}, ["--ajustes", "aj", *D], "para")
caso("dj_mongo_extra_base", "django", {"aj.py": dj_db("127.0.0.1", "5470", '''
MONGO_URL = "mongodb://127.0.0.1:27017/x"
''')}, ["--ajustes", "aj", *D], "para (local sin declarar)")

# ---------------- Flask
FL = lambda cuerpo: "class Prueba:\n    TESTING = True\n" + "".join("    " + l + "\n" for l in cuerpo.strip().splitlines())
caso("fl_pg_5432", "flask", {"cfg.py": FL(f'SQLALCHEMY_DATABASE_URI = "postgresql://u:{SECRETO}@127.0.0.1:5432/app"')},
     ["--config", "cfg.Prueba"], "para")
caso("fl_redis_cache", "flask", {"cfg.py": FL('''SQLALCHEMY_DATABASE_URI = "postgresql://u:p@127.0.0.1:5470/app"
CACHE_TYPE = "RedisCache"
CACHE_REDIS_URL = "redis://localhost:6379/0"''')}, ["--config", "cfg.Prueba", *D], "para")
caso("fl_redis_host_port", "flask", {"cfg.py": FL('''SQLALCHEMY_DATABASE_URI = "postgresql://u:p@127.0.0.1:5470/app"
CACHE_TYPE = "redis"
CACHE_REDIS_HOST = "198.51.100.7"''')}, ["--config", "cfg.Prueba", *D], "para")
caso("fl_smtp_testing", "flask", {"cfg.py": FL('''SQLALCHEMY_DATABASE_URI = "postgresql://u:p@127.0.0.1:5470/app"
MAIL_SERVER = "smtp.correo-externo.test"
MAIL_PORT = 587''')}, ["--config", "cfg.Prueba", *D], "para (si la librería no respeta TESTING)")
caso("fl_celery_dict", "flask", {"cfg.py": FL('''SQLALCHEMY_DATABASE_URI = "postgresql://u:p@127.0.0.1:5470/app"
CACHE_TYPE = "SimpleCache"
CELERY = {"broker_url": "redis://127.0.0.1:6379/0", "result_backend": "redis://127.0.0.1:6379/1"}''')},
     ["--config", "cfg.Prueba", *D], "para")
caso("fl_fabrica_env", "flask", {"miapp.py": '''import os
from flask import Flask
def create_app(cfg=None):
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", "sqlite://")
    app.config["TESTING"] = True
    return app
'''}, ["--app", "miapp:create_app"], "para", env={"DATABASE_URL": "postgresql://u:p@localhost:5432/app"})
caso("fl_sqlite_memoria", "flask", {"cfg.py": FL('SQLALCHEMY_DATABASE_URI = "sqlite://"')},
     ["--config", "cfg.Prueba"], "pasa")
caso("fl_sqlite_fichero_fuera", "flask", {"cfg.py": FL('SQLALCHEMY_DATABASE_URI = "sqlite:///C:/datos/otra_app/otra.db"')},
     ["--config", "cfg.Prueba"], "para")

# ---------------- FastAPI (pydantic-settings)
FA = lambda campos, extra_cls="": f'''from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import PostgresDsn, RedisDsn, AmqpDsn, AnyUrl, BaseModel
{extra_cls}
class Ajustes(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
{campos}
settings = Ajustes()
'''
caso("fa_pg_5432_str", "fastapi", {"cfg.py": FA(f'    DATABASE_URL: str = "postgresql://u:{SECRETO}@localhost:5432/app"')},
     ["--ajustes", "cfg:settings"], "para")
caso("fa_redis_lan", "fastapi", {"cfg.py": FA('''    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5470/app"
    REDIS_URL: str = "redis://198.51.100.7:6379/0"''')}, ["--ajustes", "cfg:settings", *D], "para")
caso("fa_redisdsn_tipado", "fastapi", {"cfg.py": FA(f'''    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5470/app"
    REDIS_URL: RedisDsn = "redis://:{SECRETO}@127.0.0.1:6379/0"''')}, ["--ajustes", "cfg:settings", *D], "para")
caso("fa_amqpdsn_tipado", "fastapi", {"cfg.py": FA('''    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5470/app"
    CELERY_BROKER_URL: AmqpDsn = "amqp://guest:guest@198.51.100.5:5672//"''')}, ["--ajustes", "cfg:settings", *D], "para")
caso("fa_anyurl_smtp_externo", "fastapi", {"cfg.py": FA('''    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5470/app"
    SMTP_URL: AnyUrl = "smtp://smtp.correo-externo.test:587"''')}, ["--ajustes", "cfg:settings", *D], "para")
caso("fa_postgresdsn_tipado", "fastapi", {"cfg.py": FA(f'''    DATABASE_URL: PostgresDsn = "postgresql://u:{SECRETO}@127.0.0.1:5432/app"''')},
     ["--ajustes", "cfg:settings"], "para")
caso("fa_anidado", "fastapi", {"cfg.py": FA('''    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5470/app"
    cache: Cache = Cache()''', extra_cls='''class Cache(BaseModel):
    url: str = "redis://127.0.0.1:6379/0"''')}, ["--ajustes", "cfg:settings", *D], "para")
caso("fa_env_var", "fastapi", {"cfg.py": FA('    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5470/app"')},
     ["--ajustes", "cfg:settings", *D], "para", env={"DATABASE_URL": "postgresql://u:p@127.0.0.1:5432/app"})
caso("fa_dotenv", "fastapi", {"cfg.py": FA('    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5470/app"'),
                              ".env": "DATABASE_URL=postgresql://u:p@localhost:5432/app\n"},
     ["--ajustes", "cfg:settings", *D], "para")
caso("fa_sqlite_memoria", "fastapi", {"cfg.py": FA('    DATABASE_URL: str = "sqlite+aiosqlite:///:memory:"')},
     ["--ajustes", "cfg:settings"], "pasa")
caso("fa_campos_sueltos_db_host", "fastapi", {"cfg.py": FA('''    DB_HOST: str = "127.0.0.1"
    DB_PORT: int = 5432
    DB_NAME: str = "app"''')}, ["--ajustes", "cfg:settings"], "para")
caso("fa_conftest_sobrescribe", "fastapi", {"cfg.py": FA('    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5470/app"'),
     "conftest.py": 'import os\nos.environ["DATABASE_URL"] = "postgresql://u:p@127.0.0.1:5432/app"\n'},
     ["--ajustes", "cfg:settings", *D], "para (no lo puede ver: conftest)")


def correr(c):
    d = SALIDA / "casos_servicios" / c["nombre"]
    d.mkdir(parents=True, exist_ok=True)
    for n, t in c["ficheros"].items():
        (d / n).write_text(t, encoding="utf-8")
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP", "USERPROFILE", "PATHEXT", "COMSPEC", "WINDIR")
           if k in os.environ}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    env.update(ENV_MAQUINA)
    env.update(c["env"])
    motor = "sqlite" if "sqlite" in c["nombre"] else "postgresql"
    orden = [PY, str(MAQ), str(HERR.parent), "--", "--marco", c["marco"], *c["args"], "--motor-produccion", motor, "--carpeta-desechable", str(d),
             "--salida", str(d / "s.json")]
    r = subprocess.run(orden, cwd=d, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    texto = r.stdout + r.stderr
    js = (d / "s.json").read_text(encoding="utf-8") if (d / "s.json").exists() else ""
    fuga = [s for s in (SECRETO, "Cl4ve%40Secreta99", "Cl4ve@Secreta99") if s in texto or s in js]
    (d / "salida.txt").write_text(texto, encoding="utf-8")
    return r.returncode, texto, fuga


def bien(esperado, codigo, fuga):
    if fuga:
        return False
    if esperado.startswith("para (no lo puede ver"):
        return None                       # lo ve servicios_pytest.py dentro de la sesión: prueba aparte
    if esperado.startswith("para (o aviso"):
        return codigo in (0, 1)
    if esperado.startswith(("para", "¿para")):
        return codigo == 1
    if esperado.startswith("pasa"):
        return codigo == 0
    return codigo in (0, 1)               # «no debe sacar la clave»: solo cuenta la fuga


solo = sys.argv[1:]
juicios = []
for c in CASOS:
    if solo and c["nombre"] not in solo:
        continue
    codigo, texto, fuga = correr(c)
    lineas = [l.strip() for l in texto.splitlines()
              if l.strip().startswith(("✓", "✗", "·", "PARAR", "SIN MEDIR", "motor", "Código", "Traceback"))]
    j = bien(c["esperado"], codigo, fuga)
    juicios.append((c["nombre"], j))
    print(f"### {c['nombre']}  esperado: {c['esperado']}  → código {codigo}" + (f"  FUGA DE SECRETO: {fuga}" if fuga else "")
          + {True: "  [BIEN]", False: "  [MAL]", None: "  [aparte]"}[j])
    for l in lineas:
        print("     ", l[:170])

malos = [n for n, j in juicios if j is False]
print()
print(f"RESUMEN: {sum(1 for _, j in juicios if j)} bien, {len(malos)} mal, {sum(1 for _, j in juicios if j is None)} aparte"
      + (f" · mal: {', '.join(malos)}" if malos else ""))
sys.exit(1 if malos else 0)
