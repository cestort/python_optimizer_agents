"""Las pruebas de ataque generadas de lo que da en_marcha.py de verdad (fase 2, S3): en las miniaplicaciones Flask,
Django y FastAPI de la autoprueba de en_marcha.py, cada hallazgo de la versión insegura da una prueba (ninguna a mano)
que falla hoy por la propiedad (con lo normal visto) y pasa en la versión segura, que es el mismo código con los fallos
arreglados. Cubre las plantillas de las 18 comprobaciones.

Usa los puertos 9046-9049 de 127.0.0.1 (el servidor local de las comprobaciones) y carpetas temporales. Tarda unos
diez minutos.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

AQUI = Path(__file__).resolve().parent
RAIZ = Path(os.environ.get("AGENTES_CLAUDE") or AQUI.parents[1])
AUD = RAIZ / "skills" / "auditor-seguridad" / "herramientas"
RED = RAIZ / "skills" / "red-de-pruebas" / "herramientas"


def _autoprueba_en_marcha():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("autoprueba_en_marcha_s3", AUD / "autoprueba_en_marcha.py")
    am = importlib.util.module_from_spec(spec)
    if str(AUD) not in sys.path:
        sys.path.insert(0, str(AUD))
    spec.loader.exec_module(am)
    return am


@pytest.mark.parametrize("marco", ["flask", "django", "fastapi"])
def test_pruebas_generadas_fallan_en_la_insegura_y_pasan_en_la_segura(marco, tmp_path):
    am = _autoprueba_en_marcha()
    apps = {"flask": ("mini_flask", {"mini_app.py": am.FLASK_APP,
                                     "seguridad/adaptador_seguridad.py": am.FLASK_ADAPTADOR}, am.FLASK_FICHA),
            "django": ("mini_django", am.DJANGO_FICHEROS, am.DJANGO_FICHA),
            "fastapi": ("mini_fastapi", {"mini_api.py": am.FASTAPI_APP,
                                         "seguridad/adaptador_seguridad.py": am.FASTAPI_ADAPTADOR}, am.FASTAPI_FICHA)}
    nombre, ficheros, ficha = apps[marco]
    d = am.materializar(tmp_path, nombre, ficheros, ficha)
    _, segura, _, _ = am.lanzar(d, insegura=False)
    quedan = {h["id"] for h in segura.get("hallazgos", [])}
    _, insegura, _, salida = am.lanzar(d, insegura=True)
    ids = [h["id"] for h in insegura.get("hallazgos", [])]
    assert len(ids) >= 15, salida[-2000:]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    seg = d / "seguridad"
    r = subprocess.run([sys.executable, str(RED / "prueba_ataque.py"), "--generar", "--seguridad", str(seg),
                        "--hallazgos", ",".join(ids)], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, timeout=300)
    gen = json.loads((seg / "ataques" / "generadas.json").read_text(encoding="utf-8"))
    assert r.returncode == 0 and not gen["a_mano"] and len(gen["generadas"]) == len(ids), r.stdout[-2000:]
    r = subprocess.run([sys.executable, str(RED / "prueba_ataque.py"), "--comprobar", "--seguridad", str(seg), "--raiz",
                        str(d), "--python", sys.executable], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=dict(env, MINI_INSEGURA="1"), timeout=1800)
    assert r.returncode == 0, r.stdout[-3000:]
    sys.path.insert(0, str(RED))
    import prueba_ataque as pa
    os.environ["MINI_INSEGURA"] = "0"
    try:
        malos = []
        for g in gen["generadas"]:
            res = pa.correr_una(seg / "ataques" / g["fichero"], d, sys.executable)
            esperado = "falla_propiedad" if g["hallazgo"] in quedan else "pasa"
            if res["resultado"] != esperado:
                malos.append((g["hallazgo"], res["resultado"], res["motivo"][:200]))
    finally:
        os.environ.pop("MINI_INSEGURA", None)
    assert not malos, malos
