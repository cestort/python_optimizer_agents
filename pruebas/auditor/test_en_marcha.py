"""Pruebas de las comprobaciones en marcha (fase 2, S2): la autoprueba de en_marcha.py, el módulo común idéntico en
las tres skills que lo usan, y que lo que da en_marcha.py lo reproduce reproducir.py (el verificador) con los pasos
de `fuente.reproduccion`.

Usan los puertos 9046-9049 de 127.0.0.1 (el servidor local de las comprobaciones) y carpetas temporales.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from conftest import HERRAMIENTAS, correr

C = HERRAMIENTAS.parents[2]
COPIAS = [C / "skills" / s / "herramientas" / "marcha_comun.py"
          for s in ("auditor-seguridad", "preparador-codigo", "verificador-codigo", "red-de-pruebas")]


def test_marcha_comun_es_el_mismo_en_las_cuatro_skills():
    """Cada skill se instala como una carpeta aparte: el módulo común va copiado (desde S3 también en la red de
    pruebas, para las pruebas de ataque). Cae si falta una copia o difieren."""
    contenidos = {p.parent.parent.name: p.read_bytes() for p in COPIAS if p.exists()}
    assert len(contenidos) == 4, sorted(contenidos)
    assert len(set(contenidos.values())) == 1, "las copias de marcha_comun.py no son idénticas"


def test_autoprueba_en_marcha():
    codigo, salida = correr("en_marcha.py", "--autoprueba", tope=2400)
    assert codigo == 0 and "BIEN" in salida, salida[-4000:]


def test_ayuda_y_uso():
    assert correr("en_marcha.py", "--help")[0] == 0
    assert correr("en_marcha.py")[0] == 2
    assert correr("en_marcha.py", "--seguridad", str(Path(tempfile.gettempdir()) / "no_existe_en_marcha"))[0] == 2


def test_lo_que_da_en_marcha_lo_reproduce_reproducir(tmp_path):
    """La miniaplicación Flask insegura de la autoprueba: cada hallazgo de en_marcha.py trae pasos que reproducir.py
    repite con el mismo adaptador y dan lo mismo."""
    sys.dont_write_bytecode = True                     # nada de __pycache__ dentro de la skill
    spec = importlib.util.spec_from_file_location("autoprueba_en_marcha", HERRAMIENTAS / "autoprueba_en_marcha.py")
    a = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(HERRAMIENTAS))
    spec.loader.exec_module(a)
    d = a.materializar(tmp_path, "mini_flask", {"mini_app.py": a.FLASK_APP,
                                                "seguridad/adaptador_seguridad.py": a.FLASK_ADAPTADOR}, a.FLASK_FICHA)
    codigo, doc, _, salida = a.lanzar(d, insegura=True)
    assert codigo in (1, 3) and len(doc.get("hallazgos", [])) >= 15, salida[-2000:]
    res = tmp_path / "verif_resultados"
    res.mkdir()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", MINI_INSEGURA="1",
               VERIFICADOR_RESULTADOS=str(res))
    r = subprocess.run([sys.executable, str(C / "skills" / "verificador-codigo" / "herramientas" / "reproducir.py"),
                        "--seguridad", str(d / "seguridad"), "--todos", "--salida", str(res / "reproduccion.json"),
                        "--carpeta", str(tmp_path / "tmp_rep")], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, timeout=900, cwd=str(d))
    rep = json.loads((res / "reproduccion.json").read_text(encoding="utf-8"))
    no = [x for x in rep["resultados"] if x["resultado"] != "reproduce"]
    assert not no and rep["resumen"]["reproduce"] == len(doc["hallazgos"]) and r.returncode == 0, no[:5]


@pytest.mark.parametrize("parte", ["juntar.py"])
def test_juntar_acepta_en_marcha(parte):
    codigo, salida = correr(parte, "--autoprueba")
    assert codigo == 0 and "en_marcha entra" in salida, salida[-2000:]
