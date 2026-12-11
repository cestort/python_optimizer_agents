"""Regresión de la reverificación (ronda 3) en el verificador. Cada prueba falla con el código de antes del arreglo y
pasa con el de ahora."""
import json
import subprocess
import sys

import pytest

from casos_estado_r3 import ESTADO, INOCENTES, INOCENTES_QUE_SALTAN
from conftest import HERR


def _estado(tmp_path, antes, despues):
    a, b = tmp_path / "a" / "mini_flask", tmp_path / "b" / "mini_flask"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    (a / "calculos.py").write_text(antes, encoding="utf-8")
    (b / "calculos.py").write_text(despues, encoding="utf-8")
    r = subprocess.run([sys.executable, str(HERR / "estado_proceso.py"), "--antes", str(tmp_path / "a"),
                        "--despues", str(tmp_path / "b")], capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


# --------------------------------------------------------------------------------------------- regla estática (2)

@pytest.mark.parametrize("nombre, antes, despues", ESTADO, ids=[c[0] for c in ESTADO])
def test_regla_estatica_salta_en_los_28_casos_de_estado(tmp_path, nombre, antes, despues):
    codigo, salida = _estado(tmp_path, antes, despues)
    assert codigo == 1, salida


@pytest.mark.parametrize("nombre, antes, despues", INOCENTES, ids=[c[0] for c in INOCENTES])
def test_regla_estatica_en_refactors_inocentes(tmp_path, nombre, antes, despues):
    """Especificidad: de los 28 refactors inocentes, solo los dos que la regla marca ante la duda salen 1."""
    codigo, salida = _estado(tmp_path, antes, despues)
    assert codigo == (1 if nombre in INOCENTES_QUE_SALTAN else 0), salida


# --------------------------------------------------------------------------------------------- oro/5 en C (1)

def test_oro5_estado_opaco_de_una_funcion_cambiada_no_da_conserva(tmp_path):
    from verificar import estado_opaco_tocadas
    (tmp_path / "oro").mkdir()
    (tmp_path / "oro" / "m__f.jsonl").write_text(json.dumps({"prueba": "t", "orden": 1, "estado_opaco": ["app"]})
                                                 + "\n", encoding="utf-8")
    (tmp_path / "oro" / "m__g.jsonl").write_text(json.dumps({"prueba": "t", "orden": 1}) + "\n", encoding="utf-8")
    assert estado_opaco_tocadas(tmp_path, {("m", "f")}) == ["m:f (app)"]
    assert estado_opaco_tocadas(tmp_path, {("m", "g")}) == []        # otra función cambiada: no la afecta


def test_oro5_equivalencia_compara_el_estado_y_no_mezcla_formatos():
    r = subprocess.run([sys.executable, str(HERR / "equivalencia.py"), "--autoprueba"], capture_output=True,
                       text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout
    for caso in ("oro/5: un efecto de estado solo en el después → NO EQUIVALENTE", "oro/4 frente a oro/5 → SIN MEDIR"):
        assert caso in r.stdout, r.stdout


# --------------------------------------------------------------------------------------------- fines de línea (3)

def _arboles_eol(tmp_path, eol_sh: bytes, eol_csv: bytes, comentario: str):
    """El caso r2/eol de la reverificación: un comentario cambiado en m.py y CRLF en un .sh y un .csv."""
    a, b = tmp_path / "antes", tmp_path / "despues"
    for d, sh, csv, com in ((a, b"\n", b"\n", "el doble"), (b, eol_sh, eol_csv, comentario)):
        d.mkdir()
        (d / "m.py").write_bytes(f"def doble(x):\n    # {com}\n    return x * 2\n".encode())
        (d / "arrancar.sh").write_bytes(b"#!/bin/sh" + sh + b"set -e" + sh + b"exec python -m m" + sh)
        (d / "datos.csv").write_bytes(b"a;1" + csv + b"b;2" + csv)
    return a, b


def _verificar(tmp_path, a, b):
    subprocess.run([sys.executable, str(HERR / "verificar.py"), "--antes", str(a), "--despues", str(b), "--salida",
                    str(tmp_path / "v"), "--sin-autoprueba", "--sin-mutacion"], capture_output=True, text=True,
                   encoding="utf-8", timeout=900)
    return json.loads((tmp_path / "v" / "veredicto.json").read_text(encoding="utf-8"))


def test_eol_solo_en_ficheros_no_py_no_es_conserva(tmp_path):
    """BLOQUEA-2: antes salía «CONSERVA (mismo AST)»; un .sh con CRLF no corre en bash."""
    v = _verificar(tmp_path, *_arboles_eol(tmp_path, b"\r\n", b"\r\n", "multiplica por dos"))
    assert v["veredicto"] == "NO COMPROBADO", v["veredicto"]
    assert any(m.startswith("cambian los fines de línea de ") and "arrancar.sh" in m and "datos.csv" in m
               for m in v["motivos_sin_medir"]), v["motivos_sin_medir"]


def test_eol_solo_en_un_py_sigue_siendo_mismo_ast(tmp_path):
    a, b = _arboles_eol(tmp_path, b"\n", b"\n", "multiplica por dos")
    (b / "m.py").write_bytes((b / "m.py").read_bytes().replace(b"\n", b"\r\n"))
    v = _verificar(tmp_path, a, b)
    assert v["veredicto"] == "CONSERVA (mismo AST)", (v["veredicto"], v["motivos_sin_medir"])


def test_la_autoprueba_de_la_regla_estatica():
    r = subprocess.run([sys.executable, str(HERR / "estado_proceso.py"), "--autoprueba"], capture_output=True,
                       text=True, encoding="utf-8")
    assert r.returncode == 0 and "os.environ" in r.stdout and "random.seed" in r.stdout, r.stdout
