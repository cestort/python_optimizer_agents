"""comprobar_servicios.py (P3 y P2) en proyectos sintéticos de los tres marcos. Ninguno se conecta a nada: la
herramienta solo lee los ajustes ya cargados."""
import json

from conftest import correr

DJANGO_MAL = '''
SECRET_KEY = "x"
INSTALLED_APPS = []
DATABASES = {"default": {"ENGINE": "django.db.backends.postgresql", "NAME": "app", "HOST": "localhost", "PORT": "5432",
                         "PASSWORD": "secreto-que-no-sale"}}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": "redis://127.0.0.1:6379/0"}}
CELERY_BROKER_URL = "amqp://cola.ejemplo.test:5672//"
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = "smtp.ejemplo.test"
'''
DJANGO_BIEN = '''
from ajustes_mal import *
DATABASES["default"].update(HOST="127.0.0.1", PORT="5470", TEST={"NAME": "test_propia"})
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_BROKER_URL = "memory://"
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
'''


def test_django_para_con_servicios_reales(tmp_path):
    (tmp_path / "ajustes_mal.py").write_text(DJANGO_MAL, encoding="utf-8")
    codigo, salida = correr("comprobar_servicios.py", "--marco", "django", "--ajustes", "ajustes_mal",
                            "--motor-produccion", "postgresql", "--salida", tmp_path / "s.json", cwd=tmp_path)
    assert codigo == 1, salida
    d = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
    veredictos = {(e["categoria"], e["clave"]): e["veredicto"] for e in d["servicios"]}
    # sin declarar; si el 5432 lo publica un contenedor protegido de la máquina, «local REAL»
    assert veredictos[("base", "DATABASES['default']")] in ("local SIN DECLARAR", "local REAL")
    assert veredictos[("caché", "CACHES['default']")] in ("local SIN DECLARAR", "local REAL")
    assert veredictos[("cola", "CELERY_BROKER_URL")] == "externo"
    assert veredictos[("correo", "EMAIL_BACKEND + EMAIL_HOST")] == "aviso"      # el ejecutor de Django pone locmem
    assert "secreto-que-no-sale" not in (tmp_path / "s.json").read_text(encoding="utf-8")
    assert "secreto-que-no-sale" not in salida


def test_django_bien_con_desechable_declarado(tmp_path):
    (tmp_path / "ajustes_mal.py").write_text(DJANGO_MAL, encoding="utf-8")
    (tmp_path / "ajustes_bien.py").write_text(DJANGO_BIEN, encoding="utf-8")
    codigo, salida = correr("comprobar_servicios.py", "--marco", "django", "--ajustes", "ajustes_bien",
                            "--desechable", "127.0.0.1:5470=mi_proyecto_db", "--motor-produccion", "postgresql",
                            "--salida", tmp_path / "s.json", cwd=tmp_path)
    assert codigo == 0, salida
    d = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
    base = next(e for e in d["servicios"] if e["categoria"] == "base")
    assert base["base_de_pruebas"] == "test_propia"


def test_django_migraciones_apagadas_es_p2(tmp_path):
    (tmp_path / "ajustes_mal.py").write_text(DJANGO_MAL, encoding="utf-8")
    (tmp_path / "ajustes_bien.py").write_text(DJANGO_BIEN, encoding="utf-8")
    (tmp_path / "ajustes_sin_mig.py").write_text(
        "from ajustes_bien import *\nclass DisableMigrations:\n    def __contains__(self, k): return True\n"
        "    def __getitem__(self, k): return None\nMIGRATION_MODULES = DisableMigrations()\n", encoding="utf-8")
    codigo, salida = correr("comprobar_servicios.py", "--marco", "django", "--ajustes", "ajustes_sin_mig",
                            "--desechable", "127.0.0.1:5470=mi_proyecto_db", "--motor-produccion", "postgresql", cwd=tmp_path)
    assert codigo == 1 and "migraciones apagadas" in salida, salida


def test_django_sqlite_frente_a_postgres_es_p2(tmp_path):
    (tmp_path / "ajustes_sqlite.py").write_text(
        'SECRET_KEY="x"\nINSTALLED_APPS=[]\nDATABASES={"default":{"ENGINE":"django.db.backends.sqlite3","NAME":"db"}}\n',
        encoding="utf-8")
    codigo, salida = correr("comprobar_servicios.py", "--marco", "django", "--ajustes", "ajustes_sqlite",
                            "--motor-produccion", "postgresql", cwd=tmp_path)
    assert codigo == 1 and "DISTINTO" in salida, salida
    codigo, salida = correr("comprobar_servicios.py", "--marco", "django", "--ajustes", "ajustes_sqlite", cwd=tmp_path)
    assert codigo == 3, salida                                                   # motor de producción sin declarar


def test_flask_clase_y_fabrica(tmp_path):
    (tmp_path / "miapp.py").write_text('''
from flask import Flask
class Config:
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    CACHE_TYPE = "RedisCache"
    CACHE_REDIS_URL = "redis://localhost:6379/3"
    MAIL_SERVER = "smtp.ejemplo.test"
class Prueba(Config):
    TESTING = True
    CACHE_TYPE = "SimpleCache"
class PruebaSinCorreo(Prueba):
    MAIL_SUPPRESS_SEND = True
def create_app(cfg="miapp.Config"):
    app = Flask(__name__)
    app.config.from_object(cfg)
    return app
''', encoding="utf-8")
    codigo, salida = correr("comprobar_servicios.py", "--marco", "flask", "--config", "miapp.Config",
                            "--motor-produccion", "sqlite", cwd=tmp_path)
    assert codigo == 1 and "CACHE_TYPE + CACHE_REDIS_*" in salida and "externo" in salida, salida
    # TESTING=True no basta (solo Flask-Mail lo respeta; CTFd usa smtplib): el SMTP externo para
    codigo, salida = correr("comprobar_servicios.py", "--marco", "flask", "--app", "miapp:create_app",
                            "--config", "miapp.Prueba", "--motor-produccion", "sqlite", cwd=tmp_path)
    assert codigo == 1 and "MAIL_SERVER" in salida, salida
    # con MAIL_SUPPRESS_SEND = True explícito, sí está apagado
    codigo, salida = correr("comprobar_servicios.py", "--marco", "flask", "--app", "miapp:create_app",
                            "--config", "miapp.PruebaSinCorreo", "--motor-produccion", "sqlite", cwd=tmp_path)
    assert codigo == 0, salida


def test_fastapi_env_file_relativo_y_entorno(tmp_path):
    """El caso de la plantilla FastAPI: un .env relativo al directorio actual apunta a localhost:5432."""
    (tmp_path / "back").mkdir()
    (tmp_path / ".env").write_text("DATABASE_URL=postgresql://u:p@localhost:5432/app\nSMTP_HOST=localhost\n",
                                   encoding="utf-8")
    (tmp_path / "back" / "ajustes.py").write_text('''
from pydantic_settings import BaseSettings, SettingsConfigDict
class S(BaseSettings):
    model_config = SettingsConfigDict(env_file="../.env", env_ignore_empty=True, extra="ignore")
    DATABASE_URL: str
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 1025
    @property
    def emails_enabled(self) -> bool:
        return bool(self.SMTP_HOST)
settings = S()
''', encoding="utf-8")
    codigo, salida = correr("comprobar_servicios.py", "--marco", "fastapi", "--ajustes", "ajustes:settings",
                            "--motor-produccion", "postgresql", "--desechable", "127.0.0.1:5470=mi_proyecto_db", cwd=tmp_path / "back")
    assert codigo == 1 and "localhost:5432" in salida and "localhost:1025" in salida, salida
    (tmp_path / "entorno.sh").write_text(
        "export DATABASE_URL=postgresql://u:p@127.0.0.1:5470/pruebas SMTP_HOST=0.0.0.0 SMTP_PORT=9\n", encoding="utf-8")
    codigo, salida = correr("comprobar_servicios.py", "--marco", "fastapi", "--ajustes", "ajustes:settings",
                            "--entorno", tmp_path / "entorno.sh", "--motor-produccion", "postgresql",
                            "--desechable", "127.0.0.1:5470=mi_proyecto_db", cwd=tmp_path / "back")
    assert codigo == 0, salida


def test_ajustes_que_no_cargan_es_4(tmp_path):
    (tmp_path / "roto.py").write_text("raise RuntimeError('no cargo')\n", encoding="utf-8")
    codigo, _ = correr("comprobar_servicios.py", "--marco", "fastapi", "--ajustes", "roto:x",
                       "--motor-produccion", "postgresql", cwd=tmp_path)
    assert codigo == 4


def test_ajustes_que_conectan_al_importar_quedan_cortados(tmp_path):
    (tmp_path / "conecta.py").write_text(
        "import socket\ntry:\n    socket.create_connection(('192.0.2.1', 80), timeout=5)\n    SALIO = True\n"
        "except OSError as e:\n    SALIO = 'corte_red' not in str(e)\nDATABASE_URL = 'sqlite://'\n", encoding="utf-8")
    codigo, salida = correr("comprobar_servicios.py", "--marco", "fastapi", "--ajustes", "conecta",
                            "--motor-produccion", "sqlite", "--salida", tmp_path / "s.json", cwd=tmp_path)
    assert codigo == 0, salida                     # el intento de salir se cortó al instante (sin esperar el tope)
