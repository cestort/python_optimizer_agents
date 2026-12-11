"""Regresión de la reverificación de la ronda 5 (ronda 6) en el verificador. Las pruebas de estado fallan con el código
de antes del arreglo y pasan con el de ahora; las inocentes pasan con los dos.

B-1: la regla no seguía los métodos de un parámetro. Ahora, en una línea añadida o cambiada, la llamada a un método de
un parámetro (también self) o de un valor que viene de él cuenta como origen no resuelto (posible estado), salvo los
métodos claramente puros de un tipo básico seguro y los de un atributo de self que su __init__ crea con un literal.
"""
import subprocess
import sys
from pathlib import Path

import pytest

import casos_d_r6 as d
from conftest import HERR

CALCULOS = (Path(__file__).resolve().parents[1] / "miniapps" / "mini_flask" / "mini_flask" / "calculos.py")
BASE_D = d.base(CALCULOS.read_text(encoding="utf-8").replace("\r\n", "\n"))

BASE = '''from __future__ import annotations

from base_calc import Base


def precio_con(precio: float, descuento: int, politica: Politica) -> float:
    tope = politica.tope()
    if descuento > tope:
        descuento = tope
    return round(precio * (100 - descuento) / 100, 2)


def precio_lista(precio: float, descuento: int, politicas: list) -> float:
    return round(precio * (100 - descuento) / 100, 2)


def precio_tarifa(precio: float, descuento: int, tarifa: Tarifa) -> float:
    return round(precio * (100 - descuento) / 100, 2)


def etiqueta(texto: str) -> str:
    return texto


class Calculadora(Base):
    def __init__(self):
        self.vistos = []

    def precio(self, precio: float, descuento: int) -> float:
        return round(precio * (100 - descuento) / 100, 2)
'''
R = "return round(precio * (100 - descuento) / 100, 2)"


def _en(funcion, nuevo, base=BASE):
    i = base.index(f"def {funcion}(")
    j = base.index(R, i)
    return base[:j] + nuevo + base[j + len(R):]


ESTADO = {
    "caso_exacto_min": _en("precio_con", "return round(precio * (100 - min(descuento, politica.tope_auditado())) / 100, 2)"),
    "variante_de_la_tupla": _en("precio_con", "return (politica.tope_auditado(), round(precio * (100 - descuento) / 100, 2))[1]"),
    "metodo_de_un_objeto_en_una_lista": _en("precio_lista", "return (politicas[0].tope_auditado(), round(precio * (100 - descuento) / 100, 2))[1]"),
    "self_metodo_de_la_clase_base_de_otro_modulo": _en("precio", "return (self._auditar(), round(precio * (100 - descuento) / 100, 2))[1]"),
    "objeto_de_otra_clase_del_proyecto": _en("precio_tarifa", "return round(tarifa.aplicar(precio) * (100 - descuento) / 100, 2)"),
}
INOCENTES = {
    "metodo_puro_ya_existente_y_refactor": BASE.replace("    if descuento > tope:\n        descuento = tope\n",
                                                        "    descuento = min(descuento, tope)\n"),
    "metodos_puros_de_str_de_un_parametro_anotado": BASE.replace("def etiqueta(texto: str) -> str:\n    return texto\n",
                                                                 "def etiqueta(texto: str) -> str:\n    return texto.strip().upper()\n"),
    "self_lista_append_de_un_atributo_de_init": _en("precio", "self.vistos.append(precio)\n        " + R),
}


def _estado(tmp_path, antes, despues, modulos=None, paquete=None):
    for lado, texto in (("a", antes), ("b", despues)):
        dd = tmp_path / lado / paquete if paquete else tmp_path / lado
        dd.mkdir(parents=True)
        (dd / "calculos.py").write_text(texto, encoding="utf-8")
        for f, m in (modulos or {}).items():
            (dd / f).write_text(m, encoding="utf-8")
    r = subprocess.run([sys.executable, str(HERR / "estado_proceso.py"), "--antes", str(tmp_path / "a"),
                        "--despues", str(tmp_path / "b")], capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


@pytest.mark.parametrize("caso", sorted(d.CASOS))
def test_base_d_de_la_reverificacion_salta(tmp_path, caso):
    codigo, salida = _estado(tmp_path, BASE_D, d.CASOS[caso](BASE_D), d.MODULOS, "mini_flask")
    assert codigo == 1, salida


@pytest.mark.parametrize("caso", sorted(ESTADO))
def test_metodo_de_un_valor_recibido_salta(tmp_path, caso):
    codigo, salida = _estado(tmp_path, BASE, ESTADO[caso])
    assert codigo == 1, salida


@pytest.mark.parametrize("caso", sorted(INOCENTES))
def test_inocente_con_objetos_recibidos_no_salta(tmp_path, caso):
    codigo, salida = _estado(tmp_path, BASE, INOCENTES[caso])
    assert codigo == 0, salida


def test_la_autoprueba_prueba_los_metodos_de_parametros():
    r = subprocess.run([sys.executable, str(HERR / "estado_proceso.py"), "--autoprueba"], capture_output=True,
                       text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout
    for caso in ("método de un parámetro (origen no resuelto)", "método de un elemento de una lista recibida",
                 "métodos puros de str de un parámetro anotado"):
        assert caso in r.stdout, r.stdout
