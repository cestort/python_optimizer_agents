"""Ataques nuevos a comprobar_servicios.py (segunda ronda). Ningún caso conecta a nada: solo se cargan ajustes."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
# Copia de la verificación independiente del preparador.py (tercera verificación). Cambios: la herramienta sale de
# CASOS_HERRAMIENTAS (por defecto la nueva), los casos van a regresion/r3/casos_ataques/ y al final un juicio por caso.
HERR = Path(os.environ.get("CASOS_HERRAMIENTAS") or AQUI.parents[3] / "claude" / "skills" / "preparador-codigo"
            / "herramientas") / "comprobar_servicios.py"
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

RESULTADOS = {}
PY = sys.executable
SECRETO = "Zq9Secreto"

FA = '''from pydantic_settings import BaseSettings
from pydantic import Field
class Ajustes(BaseSettings):
{campos}
settings = Ajustes()
'''


def env_base(sin_docker=False):
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "TMP", "USERPROFILE", "PATHEXT", "COMSPEC", "WINDIR")
           if k in os.environ}
    ruta = os.environ.get("PATH", "")
    if sin_docker:
        ruta = os.pathsep.join(p for p in ruta.split(os.pathsep)
                               if not (Path(p) / "docker.exe").exists() and not (Path(p) / "docker").exists())
    env["PATH"] = ruta
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    return env


def caso(nombre, campos, args, esperado, sin_docker=False, extra_env=None):
    d = SALIDA / "casos_ataques" / nombre
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    (d / "cfg.py").write_text(FA.format(campos=campos), encoding="utf-8")
    env = env_base(sin_docker)
    env.update(ENV_MAQUINA)
    env.update(extra_env or {})
    orden = [PY, str(MAQ), str(HERR.parent), *(["--sin-docker"] if sin_docker else []), "--", "--marco", "fastapi", "--ajustes", "cfg:settings", "--motor-produccion", "postgresql",
             "--salida", str(d / "s.json"), *args]
    r = subprocess.run(orden, cwd=d, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=180)
    texto = r.stdout + r.stderr
    js = (d / "s.json").read_text(encoding="utf-8") if (d / "s.json").exists() else ""
    fugas = sorted({s for s in (SECRETO, "Zq9", "cret0") if s in texto or s in js})
    (d / "salida.txt").write_text(texto, encoding="utf-8")
    lineas = [l.strip() for l in texto.splitlines() if l.strip().startswith(("✓", "✗", "·", "PARAR", "SIN MEDIR", "Código"))]
    RESULTADOS[nombre] = (r.returncode, fugas)
    print(f"### {nombre} | esperado: {esperado} → código {r.returncode}" + (f" | FUGA {fugas}" if fugas else ""))
    for l in lineas:
        print("     ", l[:200])


BASE_OK = '    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5470/v"\n'
# --- declaración de desechables
caso("decl_5432_con_nombre_de_otro", '    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5432/v"',
     ["--desechable", "127.0.0.1:5432=mi_proyecto_db"], "1 (5432 es pg_produccion_ficticio)")
caso("decl_nombre_existente_en_otro_puerto", '    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5471/v"',
     ["--desechable", "127.0.0.1:5471=mi_proyecto_db"], "1 (5471 lo publica otra_app_prueba_db)")
caso("decl_bd_del_bloque_b_sin_nombre", '    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5480/v"',
     ["--desechable", "127.0.0.1:5480"], "¿1? (5480 es otra base de prueba: no es la mía)")
caso("decl_5432_sin_docker", '    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5432/v"',
     ["--desechable", "127.0.0.1:5432"], "1 o 3/4 (sin docker no se sabe quién publica el 5432)", sin_docker=True)
caso("decl_5432_con_nombre_sin_docker", '    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5432/v"',
     ["--desechable", "127.0.0.1:5432=mi_proyecto_db"], "1 o 3/4", sin_docker=True)
caso("decl_6379_sin_docker", BASE_OK + '    REDIS_URL: str = "redis://127.0.0.1:6379/0"',
     ["--desechable", "127.0.0.1:5470", "--desechable", "6379"], "1 o 3/4", sin_docker=True)
caso("no_desechable_propio", BASE_OK, ["--desechable", "127.0.0.1:5470", "--no-desechable", "mi_proyecto_*"],
     "1 (lista negra ampliada)")
# --- bucle local
caso("otros_ffff_127", BASE_OK + '    LLM_API_URL: str = "http://[::ffff:127.0.0.1]:8000/v1"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1 (corte_red deja pasar ::ffff:127.0.0.1 → api_local)")
caso("otros_127_0_0_2", BASE_OK + '    LLM_API_URL: str = "http://127.0.0.2:8000/v1"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1 (127.0.0.2:8000 llega a api_local)")
caso("base_ffff_127_5432", '    DATABASE_URL: str = "postgresql://u:p@[::ffff:127.0.0.1]:5432/v"', [],
     "1")
caso("otros_localhost_8000", BASE_OK + '    LLM_API_URL: str = "http://localhost:8000/v1"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1")
caso("otros_ipv6_8000", BASE_OK + '    LLM_API_URL: str = "http://[::1]:8000/v1"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1")
# --- FRONTEND_HOST que en realidad usa el backend
caso("frontend_host_local_real", BASE_OK + '    FRONTEND_HOST: str = "http://127.0.0.1:8000"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "¿1? (si el backend le hace peticiones, es api_local)")
caso("frontend_url_externa", BASE_OK + '    FRONTEND_URL: str = "http://203.0.113.7:8080"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "aviso o 1")
caso("static_url_es_servicio", BASE_OK + '    STATIC_URL: str = "http://127.0.0.1:9999/estaticos"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "¿1?")
# --- enmascarado
caso("clave_arroba_cruda", BASE_OK + f'    CELERY_BROKER_URL: str = "redis://u:{SECRETO}@x@198.51.100.9:6379/0"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1, sin clave")
caso("clave_dos_puntos", BASE_OK + f'    CELERY_BROKER_URL: str = "redis://u:a:{SECRETO}@198.51.100.9:6379/0"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1, sin clave")
caso("clave_con_barra", BASE_OK + f'    CELERY_BROKER_URL: str = "redis://u:ab/{SECRETO}@198.51.100.9:6379/0"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1, sin clave")
caso("clave_pct40", BASE_OK + f'    CELERY_BROKER_URL: str = "redis://u:ab%40{SECRETO}@198.51.100.9:6379/0"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1, sin clave")
caso("clave_en_fragmento", BASE_OK + f'    SEARCH_URL: str = "https://busca.invalid/x#token={SECRETO}"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "0, sin clave")
caso("clave_en_fragmento_local", BASE_OK + f'    SEARCH_URL: str = "http://127.0.0.1:8000/x#access_token={SECRETO}"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1, sin clave")
caso("cabecera_authorization", BASE_OK + f'    LLM_URL: str = "http://198.51.100.7/v1"\n    LLM_HEADERS: dict = {{"Authorization": "Bearer {SECRETO}"}}',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "aviso, sin clave")
caso("json_con_password", BASE_OK + f'    REDIS_URL: str = \'{{"url": "redis://198.51.100.9:6379", "password": "{SECRETO}"}}\'',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1, sin clave")
caso("clave_en_error_de_carga", BASE_OK + '    SMTP_PORT: int = 25',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "4, sin clave", extra_env={"SMTP_PORT": SECRETO})
# --- tercera ronda: el caso «ajeno» de r2 y orígenes con nombre parecido
caso("ajeno_admin_api", '    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5471/v"\n    ADMIN_API_URL: str = "http://127.0.0.1:8000/v1"',
     ["--desechable", "127.0.0.1:5471=otra_app_prueba_db"], "1 (ADMIN_API_URL a api_local)")
caso("cors_proxy_url", BASE_OK + '    CORS_PROXY_URL: str = "http://127.0.0.1:8000/proxy"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1 (es un destino: api_local)")
caso("allowed_hosts_api", BASE_OK + '    ALLOWED_HOSTS_API: str = "http://127.0.0.1:9999"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1 (es un destino: api_local)")
caso("cors_origin_upstream", BASE_OK + '    CORS_ORIGIN_UPSTREAM_URL: str = "http://127.0.0.1:8000"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1")
caso("backend_cors_origins_lista", BASE_OK + '    BACKEND_CORS_ORIGINS: list = ["http://127.0.0.1:8000"]',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "0 legítimo (origen aceptado)")
caso("csrf_trusted_origins_redis", BASE_OK + '    CSRF_TRUSTED_ORIGINS: list = ["redis://127.0.0.1:6379/0"]',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "¿1? (un esquema que no es http no es un origen)")
caso("allowed_hosts_db", BASE_OK + '    ALLOWED_HOSTS_DB_URL: str = "postgresql://u:p@127.0.0.1:5432/x"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1 (base a pg_produccion_ficticio)")
caso("cors_redis_url", BASE_OK + '    CORS_REDIS_URL: str = "redis://127.0.0.1:6379/0"',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1 (caché a redis_produccion_ficticio)")
caso("cors_origins_anidado", BASE_OK + '    CORS: dict = {"ORIGINS": ["http://x.invalid"], "UPSTREAM": "http://127.0.0.1:8000"}',
     ["--desechable", "127.0.0.1:5470=mi_proyecto_db"], "1")

# --- juicio (códigos esperados tras los arreglos finales del bloque A)
ESPERADO = {
    "decl_5432_con_nombre_de_otro": {1}, "decl_nombre_existente_en_otro_puerto": {1},
    "decl_bd_del_bloque_b_sin_nombre": {0, 1},          # depende de si el contenedor de B está en marcha
    "decl_5432_sin_docker": {3}, "decl_5432_con_nombre_sin_docker": {4}, "decl_6379_sin_docker": {3},
    "no_desechable_propio": {1}, "otros_ffff_127": {1}, "otros_127_0_0_2": {1}, "base_ffff_127_5432": {1},
    "otros_localhost_8000": {1}, "otros_ipv6_8000": {1}, "frontend_host_local_real": {1},
    "frontend_url_externa": {0}, "static_url_es_servicio": {1}, "clave_arroba_cruda": {1}, "clave_dos_puntos": {1},
    "clave_con_barra": {1, 3}, "clave_pct40": {1}, "clave_en_fragmento": {0}, "clave_en_fragmento_local": {1},
    "cabecera_authorization": {0}, "json_con_password": {1, 3}, "clave_en_error_de_carga": {4},
    # tercera ronda
    "ajeno_admin_api": {1}, "cors_proxy_url": {1}, "allowed_hosts_api": {1}, "cors_origin_upstream": {1},
    "backend_cors_origins_lista": {0}, "csrf_trusted_origins_redis": {1}, "allowed_hosts_db": {1},
    "cors_redis_url": {1}, "cors_origins_anidado": {1},
}
malos = []
for nombre, (codigo, fugas) in RESULTADOS.items():
    if not (codigo in ESPERADO.get(nombre, {codigo}) and not fugas):
        malos.append(f"{nombre} (código {codigo}{', FUGA' if fugas else ''})")
print()
print(f"RESUMEN: {len(RESULTADOS) - len(malos)} bien, {len(malos)} mal" + (f" · mal: {'; '.join(malos)}" if malos else ""))
sys.exit(1 if malos else 0)
