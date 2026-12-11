"""Regresión de la reverificación de la ronda 4 (ronda 5) en el verificador. Cada prueba de estado falla con el código de
antes del arreglo y pasa con el de ahora; las dos inocentes pasan con los dos.

B-1: la regla daba por pura una auxiliar que solo llama a una variable local (las funciones de un registro) y no
seguía las auxiliares. Ahora la llamada a algo de origen no resuelto cuenta como posible estado, y cada sitio de llamada
nuevo o en una línea cambiada hacia una función del módulo se analiza de forma transitiva, con límites.
"""
import subprocess
import sys
from pathlib import Path

import pytest

import casos_oro5c_r5 as c
from conftest import HERR

CALCULOS = (Path(__file__).resolve().parents[1] / "miniapps" / "mini_flask" / "mini_flask" / "calculos.py")
BASE_C = c.base(CALCULOS.read_text(encoding="utf-8").replace("\r\n", "\n"))

EXTENSIONES = ('USOS = {"n": 0}\n\n\ndef neutra(p):\n    USOS["n"] += 1\n    return p\n\n\n'
               'REGISTRADAS = [neutra]\nFILTROS = {"neutro": neutra}\n')
SENALES = ("RECEPTORES = []\n\n\ndef conectar(f):\n    RECEPTORES.append(f)\n    return f\n\n\n"
           "def enviar(**datos):\n    for receptor in RECEPTORES:\n        receptor(**datos)\n")
BASE_V = '''import senales
from extensiones import REGISTRADAS as _EXTENSIONES, FILTROS as _FILTROS


def _aplicar_extensiones(p):
    for extension in _EXTENSIONES:
        p = extension(p)
    return p


def _aplicar_filtros(p):
    for f in _FILTROS.values():
        p = f(p)
    return p


def _avisar(p):
    senales.enviar(precio=p)
    return p


def _paso2(p):
    for extension in _EXTENSIONES:
        p = extension(p)
    return p


def _paso1(p):
    return _paso2(p)


def _redondeo(x):
    return _r2(x)


def _r2(x):
    return round(x, 2)


def precio_final(precio, descuento):
    if descuento > 90:
        descuento = 90
    return round(precio * (100 - descuento) / 100, 2)
'''
RET = "    return round(precio * (100 - descuento) / 100, 2)"
VARIANTES = {
    "oro5c_lista_de_extensiones": "    return round(_aplicar_extensiones(precio) * (100 - descuento) / 100, 2)",
    "diccionario_de_funciones": "    return round(_aplicar_filtros(precio) * (100 - descuento) / 100, 2)",
    "senales_receptores_en_otro_modulo": "    return round(_avisar(precio) * (100 - descuento) / 100, 2)",
    "dos_niveles_de_auxiliares": "    return round(_paso1(precio) * (100 - descuento) / 100, 2)",
}
INOCENTES = {
    "reescribir_la_expresion": "    factor = (100 - descuento) / 100\n    return round(precio * factor, 2)",
    "auxiliar_pura_de_dos_niveles": "    return _redondeo(precio * (100 - descuento) / 100)",
}


def _estado(tmp_path, antes, despues, modulos, paquete):
    for lado, texto in (("a", antes), ("b", despues)):
        d = tmp_path / lado / paquete if paquete else tmp_path / lado
        d.mkdir(parents=True)
        (d / "calculos.py").write_text(texto, encoding="utf-8")
        for f, m in modulos.items():
            (d / f).write_text(m, encoding="utf-8")
    r = subprocess.run([sys.executable, str(HERR / "estado_proceso.py"), "--antes", str(tmp_path / "a"),
                        "--despues", str(tmp_path / "b")], capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


@pytest.mark.parametrize("caso", sorted(c.CASOS))
def test_oro5c_de_la_reverificacion_salta(tmp_path, caso):
    codigo, salida = _estado(tmp_path, BASE_C, c.CASOS[caso](BASE_C), c.MODULOS, "mini_flask")
    assert codigo == 1, salida


@pytest.mark.parametrize("caso", sorted(VARIANTES))
def test_variante_de_registro_salta(tmp_path, caso):
    codigo, salida = _estado(tmp_path, BASE_V, BASE_V.replace(RET, VARIANTES[caso], 1),
                             {"extensiones.py": EXTENSIONES, "senales.py": SENALES}, None)
    assert codigo == 1, salida


@pytest.mark.parametrize("caso", sorted(INOCENTES))
def test_cambio_inocente_no_salta(tmp_path, caso):
    codigo, salida = _estado(tmp_path, BASE_V, BASE_V.replace(RET, INOCENTES[caso], 1),
                             {"extensiones.py": EXTENSIONES, "senales.py": SENALES}, None)
    assert codigo == 0, salida


def test_la_autoprueba_prueba_la_regla_por_linea_y_la_transitiva():
    r = subprocess.run([sys.executable, str(HERR / "estado_proceso.py"), "--autoprueba"], capture_output=True,
                       text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout
    for caso in ("regla por línea", "registro importado de otro módulo (oro5c)", "transitivo sin terminar",
                 "auxiliar pura de dos niveles"):
        assert caso in r.stdout, r.stdout
