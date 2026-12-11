"""Regresión de la reverificación de la ronda 3 (ronda 4) en el verificador. Cada prueba falla con el código de antes del
arreglo y pasa con el de ahora.

B-1: la regla estática eximía una llamada nueva si la función ya llamaba a ese destino en otra rama del antes. Ahora
salta cada sitio de llamada (y cada efecto) que cae en una línea añadida o cambiada.
"""
import subprocess
import sys
from pathlib import Path

import pytest

import casos_oro5_r4 as c
from conftest import HERR

CALCULOS = (Path(__file__).resolve().parents[1] / "miniapps" / "mini_flask" / "mini_flask" / "calculos.py")
BASE = c.base(CALCULOS.read_text(encoding="utf-8").replace("\r\n", "\n"))
CASOS = {n: (BASE, f(BASE)) for n, f in c.CASOS.items() if f}
SIN_RAMA = BASE.replace("        registro.apuntar(precio)\n", "", 1)
CASOS["control_otro_modulo_sin_rama"] = (SIN_RAMA, c.con("registro.apuntar(precio)")(SIN_RAMA))


def _estado(tmp_path, antes, despues):
    for lado, texto in (("a", antes), ("b", despues)):
        d = tmp_path / lado / "mini_flask"
        d.mkdir(parents=True)
        (d / "calculos.py").write_text(texto, encoding="utf-8")
        (d / "registro.py").write_text(c.REGISTRO, encoding="utf-8")
    r = subprocess.run([sys.executable, str(HERR / "estado_proceso.py"), "--antes", str(tmp_path / "a"),
                        "--despues", str(tmp_path / "b")], capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


@pytest.mark.parametrize("nombre", sorted(CASOS))
def test_llamada_nueva_aunque_la_funcion_ya_la_hiciera_en_otra_rama(tmp_path, nombre):
    antes, despues = CASOS[nombre]
    codigo, salida = _estado(tmp_path, antes, despues)
    assert codigo == 1, salida


def test_reformatear_una_linea_sin_llamadas_con_estado_no_salta(tmp_path):
    """Especificidad: la regla por línea no salta por tocar una línea con solo aritmética y funciones puras."""
    despues = BASE.replace(c.RET, "    return round(precio*(100-descuento)/100, 2)", 1)
    assert despues != BASE
    codigo, salida = _estado(tmp_path, BASE, despues)
    assert codigo == 0, salida
