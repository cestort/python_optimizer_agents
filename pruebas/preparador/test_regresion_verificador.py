"""Regresión de los fallos que encontró la verificación independiente del preparador. Los proyectos de
regresion/proyectos_linea_base/ y los casos de regresion/ son copias de los suyos.

Los 40 casos de comprobar_servicios del verificador y los 33 ataques de la tercera verificación (que incluyen los
25 de la segunda) dependían de los contenedores de la máquina donde se escribieron. Están en regresion/ataques/,
sobre una máquina simulada (maquina_simulada.py), y los corre test_ronda2.py.

Cada prueba copia el proyecto a tmp_path antes de correrlo: linea_base y pytest escriben dentro de la copia."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import HERRAMIENTAS, PY, correr

REG = Path(__file__).resolve().parent / "regresion"
PROY = REG / "proyectos_linea_base"


def _linea(tmp_path, proyecto, *extra, marco=("--marco", "flask", "--config", "cfg.Prueba", "--motor-produccion", "sqlite")):
    copia = tmp_path / proyecto
    shutil.copytree(PROY / proyecto, copia)
    codigo, salida = correr("linea_base.py", "--python", PY, "--copia", copia, "--salida", tmp_path / "r", *marco,
                            "--commit", "regresion", *extra, tope=900)
    inf = json.loads((tmp_path / "r" / "linea_base.json").read_text(encoding="utf-8")) \
        if (tmp_path / "r" / "linea_base.json").exists() else {}
    return codigo, salida, inf


# --- fallo 6: un fichero que no se recoge es «sin medir» (3), no «falla en las dos» (1)
def test_recogida_rota_es_sin_medir(tmp_path):
    codigo, salida, inf = _linea(tmp_path, "recogida_rota")
    assert codigo == 3, salida[-1500:]
    assert any("test_roto" in s for s in inf["sin_medir"]), inf["sin_medir"]
    assert not any("test_roto" in k for k in inf["comparacion"]["fallan_en_las_dos"])


# --- fallo 18: -p no:randomly en addopts: se dice y la pasada B lo desbloquea (no sale 4)
def test_addopts_sin_randomly(tmp_path):
    codigo, salida, inf = _linea(tmp_path, "addopts_sin_randomly")
    assert codigo == 0, salida[-1500:]
    assert any("no:randomly" in n for n in inf["notas"])
    assert "-p randomly" in inf["pasada_B"]["orden"]


# --- fallo 17: el registro se escribe sobre la marcha (una corrida cortada deja lo que llevaba)
def test_registro_sobre_la_marcha(tmp_path):
    codigo, salida, inf = _linea(tmp_path, "colgada", "--tope", "15")
    assert codigo == 3, salida[-1500:]
    assert "test_cuelga" in (tmp_path / "r" / "A.log").read_text(encoding="utf-8") or \
        "test_cuelga.py" in (tmp_path / "r" / "A.log").read_text(encoding="utf-8")


# --- fallo 7: --repetir clasifica; sin él, la nota dice que solo se detecta
def test_mezcla_con_repetir(tmp_path):
    codigo, salida, inf = _linea(tmp_path, "mezcla", "--repetir", "3", "--semilla", "7")
    assert codigo == 1, salida[-1500:]
    assert any("solo se DETECTA" in n for n in inf["notas"])
    if inf["comparacion"]["inestables"]:
        clases = {k: v["clase"] for k, v in inf["repeticion"]["pruebas"].items()}
        assert all(not ("test_b_" in k and v.startswith("intermitente")) for k, v in clases.items()), clases


# --- fallo 9: lo que cambia el conftest lo ve servicios_pytest y aborta antes de la primera prueba
CFG_FA = '''from pydantic_settings import BaseSettings
class Ajustes(BaseSettings):
    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5470/app"
settings = Ajustes()
'''


def test_conftest_que_cambia_la_base(tmp_path):
    p = tmp_path / "fa"
    (p / "tests").mkdir(parents=True)
    (p / "cfg.py").write_text(CFG_FA, encoding="utf-8")
    (p / "conftest.py").write_text('import os\nos.environ["DATABASE_URL"] = "postgresql://u:p@127.0.0.1:5432/app"\n',
                                   encoding="utf-8")
    (p / "tests" / "test_x.py").write_text("from pathlib import Path\n\ndef test_x():\n"
                                           "    Path(__file__).with_name('CORRIO').write_text('si')\n", encoding="utf-8")
    (p / "pytest.ini").write_text("[pytest]\ntestpaths = tests\npythonpath = .\n", encoding="utf-8")
    codigo, salida = correr("linea_base.py", "--python", PY, "--copia", p, "--salida", tmp_path / "r",
                            "--marco", "fastapi", "--ajustes", "cfg:settings", "--motor-produccion", "postgresql",
                            "--desechable", "127.0.0.1:5470=mi_proyecto_db", "--commit", "x", tope=600)
    assert codigo == 4, salida[-2000:]
    assert "servicios_pytest abortó" in salida, salida[-2000:]
    assert not (p / "tests" / "CORRIO").exists(), "corrió una prueba con la base cambiada por el conftest"


# --- fallo 3: pruebas_proyecto --correr comprueba servicios y corta la red; sin poder comprobar, 4
def test_pruebas_proyecto_correr_sin_marco_es_4(tmp_path):
    copia = tmp_path / "bien"
    shutil.copytree(PROY / "bien", copia)
    codigo, salida = correr("pruebas_proyecto.py", "--repo", copia, "--python", PY, "--copia", copia, "--correr",
                            "--salida", tmp_path / "p.json")
    assert codigo == 4, salida[-1500:]


def test_pruebas_proyecto_correr_con_servicios(tmp_path):
    copia = tmp_path / "bien"
    shutil.copytree(PROY / "bien", copia)
    codigo, salida = correr("pruebas_proyecto.py", "--repo", copia, "--python", PY, "--copia", copia, "--correr",
                            "--marco", "flask", "--config", "cfg.Prueba", "--motor-produccion", "sqlite",
                            "--salida", tmp_path / "p.json")
    assert codigo == 0, salida[-1500:]
    d = json.loads((tmp_path / "p.json").read_text(encoding="utf-8"))
    assert "-p corte_red" in d["correr"]["orden"] and "-p servicios_pytest" in d["correr"]["orden"]
    assert d["servicios"]["codigo"] == 0


# --- fallo 4: el corte de red, con los casos del verificador (asyncio, httpx asíncrono, UDP, gethostbyname)
def test_corte_red_casos_verificador():
    env_py = str(HERRAMIENTAS)
    r = subprocess.run([PY, "-m", "pytest", "-p", "corte_red", "-p", "no:randomly", "-p", "no:cacheprovider", "-q",
                        "--rootdir", str(REG), str(REG / "test_red_verif.py")],
                       env={**__import__("os").environ, "PYTHONPATH": env_py, "PYTHONDONTWRITEBYTECODE": "1"},
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert r.returncode == 0, r.stdout[-2000:]


def test_guardia_red_es_el_mismo_codigo_que_corte_red():
    plantilla = HERRAMIENTAS.parent / "plantilla_adaptador" / "guardia_red.py"
    if not plantilla.exists() or not (HERRAMIENTAS / "corte_red.py").exists():
        pytest.skip("no hay guardia_red/corte_red")
    def cuerpo(f):
        t = f.read_text(encoding="utf-8")
        t = t[t.index('"""', 3) + 3:]
        return t.replace('_ETIQUETA = "guardia_red"', '_ETIQUETA = "corte_red"').replace(
            "_AVISAR = True                           # imprime cada corte en el registro del servidor",
            "_AVISAR = False                          # guardia_red: True (imprime cada corte en el registro del servidor)")
    assert cuerpo(plantilla) == cuerpo(HERRAMIENTAS / "corte_red.py")


# --- menores: servidor_fastapi --help (0), rutas_fastapi y la autenticación a mano
def test_servidor_fastapi_help():
    plantilla = HERRAMIENTAS.parent / "plantilla_adaptador" / "servidor_fastapi.py"
    r = subprocess.run([PY, str(plantilla), "--help"], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_rutas_fastapi_autenticacion_a_mano(tmp_path):
    shutil.copy(REG / "rutas_app_mia.py", tmp_path / "app_mia.py")
    codigo, salida = correr("rutas_fastapi.py", "--app", "app_mia:app", "--carpeta", tmp_path, cwd=tmp_path)
    filas = {f["ruta"]: f for f in json.loads((tmp_path / "urls_proyecto.json").read_text(encoding="utf-8"))}
    for ruta in ("/manual_cabecera", "/manual_cookie"):
        f = next((v for k, v in filas.items() if k.endswith(ruta)), None)
        assert f is not None, list(filas)
        assert f.get("autenticacion_posible_a_mano"), f


# ===================== tercera ronda (segunda verificación independiente) =====================
R2 = REG / "r2"


def _script(nombre, *args, tope=900):
    r = subprocess.run([PY, str(R2 / nombre), *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=tope,
                       env={**__import__("os").environ, "CASOS_HERRAMIENTAS": str(HERRAMIENTAS),
                            "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    return r.returncode, r.stdout + r.stderr


# N2: los 9 proyectos que cambian la URL en distintos momentos abortan antes de que la prueba la vea
def test_r2_sesion_nueve_proyectos():
    codigo, salida = _script("sesion_correr.py", str(HERRAMIENTAS))
    assert codigo == 0, salida[-3000:]


# N2 (defensa de base): una fixture que conecta a un puerto local no declarado queda cortada por corte_red. Se usa el
# 9032 (de las pruebas, sin nada escuchando): si el corte fallara, el sistema rechaza la conexión sin «corte_red»
def test_r2_fixture_que_conecta_a_un_puerto_local_no_declarado(tmp_path):
    p = tmp_path / "p"
    (p / "tests").mkdir(parents=True)
    (p / "cfg.py").write_text("class Prueba:\n    SQLALCHEMY_DATABASE_URI = 'sqlite://'\n", encoding="utf-8")
    (p / "conftest.py").write_text(
        "import socket, pytest\nfrom pathlib import Path\n@pytest.fixture(autouse=True)\ndef redis_real():\n"
        "    try:\n        socket.create_connection(('127.0.0.1', 9032), timeout=3).close()\n        r = 'CONECTO'\n"
        "    except OSError as e:\n        r = repr(e)\n    Path(__file__).with_name('visto.txt').write_text(r)\n    yield\n",
        encoding="utf-8")
    (p / "tests" / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    (p / "pytest.ini").write_text("[pytest]\ntestpaths = tests\npythonpath = .\n", encoding="utf-8")
    codigo, salida = correr("linea_base.py", "--python", PY, "--copia", p, "--salida", tmp_path / "r", "--marco", "flask",
                            "--config", "cfg.Prueba", "--motor-produccion", "sqlite", "--commit", "x", tope=600)
    visto = (p / "visto.txt").read_text(encoding="utf-8")
    assert "corte_red" in visto and "CONECTO" not in visto, visto


# N4: una prueba colgada y cortada por el tope en --repetir no cuenta como «passed»
def test_r2_repetir_con_tope():
    codigo, salida = _script("repetir_correr.py", str(HERRAMIENTAS))
    assert codigo == 0, salida[-3000:]


# ===================== arreglos finales (tercera verificación independiente) =====================
R3 = REG / "r3"


# N10: un bind UDP al mismo número o un bind TCP en 127.0.0.2 ya no abren el TCP de otro proceso (escucha.py en 9033)
def test_r3_puertos_propios_no_abren_otro_proceso():
    r = subprocess.run([PY, str(R3 / "puertos_correr.py"), str(HERRAMIENTAS)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-1000:]


# N10: el servidor de pruebas del propio proceso (http.server/live_server, uvicorn en un hilo, TestClient) sigue
# funcionando con la lista de puertos vacía, y al cerrarlo su puerto vuelve a cortarse
def test_r3_servidor_propio_sigue_funcionando():
    r = subprocess.run([PY, "-W", "ignore", str(R3 / "servidor_propio.py")], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300,
                       env={**__import__("os").environ, "PYTHONPATH": str(HERRAMIENTAS),
                            "CORTE_RED_PUERTOS_LOCALES": "ninguno", "PYTHONDONTWRITEBYTECODE": "1"})
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-1000:]
