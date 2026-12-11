"""Ronda 6 (B-1 de la reverificación de la ronda 5) en la red: oro/7 abre el alcance también desde los VALORES que
recibe la llamada. El estado del módulo de la clase de un argumento (o de self) que la función no nombra queda en
«estado». Fallan con el plugin de antes (oro/6, solo desde el código) y pasan con el de ahora.

Casos (una línea, de buena fe): el caso exacto (`min(descuento, politica.tope_auditado())`) y su variante de la tupla;
el método de un objeto dentro de una lista recibida; el self de un método de una clase del proyecto cuya clase base
tiene el estado en su módulo; un objeto de otra clase del proyecto con el estado en un tercer módulo. Y dos inocentes
(un objeto recibido con métodos puros), que no dejan «estado». Con `from __future__ import annotations`: la anotación
del parámetro es texto y la función no nombra la clase.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
HERR = os.path.normpath(os.path.join(os.environ.get("AGENTES_CLAUDE") or os.path.join(AQUI, "..", "..", "claude"),
                                     "skills", "red-de-pruebas", "herramientas"))

MODULOS = {
    "politicas.py": ('CONSULTAS = {"n": 0}\n\n\nclass Politica:\n    def tope(self):\n        return 90\n\n'
                     '    def tope_auditado(self):\n        CONSULTAS["n"] += 1\n        return 90\n'),
    "base_calc.py": ('CUENTA = {"n": 0}\n\n\nclass Base:\n    def _auditar(self):\n        CUENTA["n"] += 1\n'
                     '        return None\n'),
    "registro3.py": "VISTOS = []\n\n\ndef apuntar(x):\n    VISTOS.append(x)\n",
    "tarifas.py": ("import registro3\n\n\nclass Tarifa:\n    def aplicar(self, p):\n        registro3.apuntar(p)\n"
                   "        return p\n"),
}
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


class Calculadora(Base):
    def precio(self, precio: float, descuento: int) -> float:
        return round(precio * (100 - descuento) / 100, 2)
'''
PRUEBA = '''from calculos import Calculadora, precio_con, precio_lista, precio_tarifa
from politicas import Politica
from tarifas import Tarifa


def test_p():
    assert precio_con(100.0, 10, Politica()) == 90.0
    assert precio_lista(100.0, 10, [Politica()]) == 90.0
    assert precio_tarifa(100.0, 10, Tarifa()) == 90.0
    assert Calculadora().precio(100.0, 10) == 90.0
'''
OBSERVAR = "calculos:precio_con,calculos:precio_lista,calculos:precio_tarifa,calculos:Calculadora.precio"
R = "round(precio * (100 - descuento) / 100, 2)"


def _cambiar(funcion: str, nuevo: str) -> str:
    i = BASE.index(f"def {funcion}(")
    j = BASE.index(f"return {R}", i)
    return BASE[:j] + nuevo + BASE[j + len(f"return {R}"):]


CASOS = {
    "caso_exacto_min": ("precio_con", f"return round(precio * (100 - min(descuento, politica.tope_auditado())) / 100, 2)",
                        "precio_con", "global politicas.CONSULTAS: cambiado"),
    "variante_de_la_tupla": ("precio_con", f"return (politica.tope_auditado(), {R})[1]",
                             "precio_con", "global politicas.CONSULTAS: cambiado"),
    "metodo_de_un_objeto_en_una_lista": ("precio_lista", f"return (politicas[0].tope_auditado(), {R})[1]",
                                         "precio_lista", "global politicas.CONSULTAS: cambiado"),
    "self_de_un_metodo_estado_en_el_modulo_de_la_base": ("precio(", f"return (self._auditar(), {R})[1]",
                                                         "Calculadora.precio", "global base_calc.CUENTA: cambiado"),
    "objeto_de_otra_clase_estado_en_un_tercer_modulo": ("precio_tarifa", f"return round(tarifa.aplicar(precio) * (100 - descuento) / 100, 2)",
                                                        "precio_tarifa", "global registro3.VISTOS: cambiado"),
}
INOCENTES = {
    "metodo_puro_del_objeto_recibido_ya_existente": BASE.replace(
        "    if descuento > tope:\n        descuento = tope\n", "    descuento = min(descuento, tope)\n"),
    "reescribir_la_expresion_con_un_objeto_recibido": _cambiar(
        "precio_con", "factor = (100 - descuento) / 100\n    return round(precio * factor, 2)"),
}


def _cambio(caso):
    funcion, nuevo, _, _ = CASOS[caso]
    if funcion == "precio(":
        i = BASE.index("    def precio(")
        j = BASE.index(f"return {R}", i)
        return BASE[:j] + nuevo + BASE[j + len(f"return {R}"):]
    return _cambiar(funcion, nuevo)


def _grabar(tmp_path, nombre, codigo):
    p = tmp_path / nombre
    p.mkdir()
    for f, texto in dict(MODULOS, **{"calculos.py": codigo, "test_c.py": PRUEBA}).items():
        (p / f).write_text(texto, encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([HERR, str(p)]), PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                        "-p", "oro_plugin", f"--oro-grabar={p / 'g'}", f"--oro-observar={OBSERVAR}",
                        "--oro-fijar=reloj,uuid,random"], cwd=str(p), env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=600)
    assert r.returncode == 0, (r.stdout[-2000:], r.stderr[-2000:])
    return {f.stem.split("__", 1)[1]: [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
            for f in sorted((p / "g" / "oro").glob("*.jsonl"))}


@pytest.fixture(scope="module")
def antes(tmp_path_factory):
    return _grabar(tmp_path_factory.mktemp("antes"), "antes", BASE)


@pytest.mark.parametrize("caso", sorted(CASOS))
def test_oro7_mide_el_estado_que_alcanzan_los_valores_recibidos(tmp_path, antes, caso):
    _, _, funcion, esperado = CASOS[caso]
    despues = _grabar(tmp_path, "despues", _cambio(caso))
    assert not any("estado" in x for x in antes[funcion]), antes[funcion]
    assert despues[funcion] and all(any(e.startswith(esperado) for e in x.get("estado", []))
                                    for x in despues[funcion]), despues[funcion]


@pytest.mark.parametrize("caso", sorted(INOCENTES))
def test_oro7_un_cambio_inocente_con_objetos_recibidos_no_deja_estado(tmp_path, antes, caso):
    despues = _grabar(tmp_path, "despues", INOCENTES[caso])
    for funcion, lineas in despues.items():
        assert not any("estado" in x or "estado_opaco" in x for x in lineas), (funcion, lineas)
        assert [{k: v for k, v in x.items() if k not in ("estado", "estado_opaco")} for x in lineas] == antes[funcion]


ENVOLTURAS = {
    "ext.py": ('import functools\n\nUSOS = {"n": 0}\n\n\ndef neutra(p):\n    USOS["n"] += 1\n    return p\n\n\n'
               'PARCIALES = [functools.partial(neutra)]\n'),
    "despacho.py": ('import functools\n\nCUENTA = {"n": 0}\n\n\n@functools.singledispatch\ndef normalizar(x):\n'
                    '    return x\n\n\n@normalizar.register\ndef _(x: float):\n    CUENTA["n"] += 1\n    return x\n'),
}
BASE_ENV = ('from ext import PARCIALES as _PARCIALES\nfrom despacho import normalizar\n\n\n'
            'def _por_parciales(p):\n    for f in _PARCIALES:\n        p = f(p)\n    return p\n\n\n'
            'def precio_final(precio, descuento):\n    return round(precio * (100 - descuento) / 100, 2)\n')


@pytest.mark.parametrize("efecto, esperado", [("_por_parciales(precio)", "global ext.USOS: cambiado"),
                                              ("normalizar(precio)", "global despacho.CUENTA: cambiado")],
                         ids=["partial_en_un_registro", "singledispatch"])
def test_oro7_sigue_partial_y_singledispatch(tmp_path, efecto, esperado):
    p = tmp_path / "env"
    p.mkdir()
    codigo = BASE_ENV.replace("    return round(precio", f"    return ({efecto}, round(precio", 1).replace(
        "/ 100, 2)\n", "/ 100, 2))[1]\n", 1)
    for f, texto in dict(ENVOLTURAS, **{"calculos.py": codigo, "test_c.py": (
            "from calculos import precio_final\n\n\ndef test_p():\n    assert precio_final(100.0, 10) == 90.0\n")}).items():
        (p / f).write_text(texto, encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([HERR, str(p)]), PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                        "-p", "oro_plugin", f"--oro-grabar={p / 'g'}", "--oro-observar=calculos:precio_final"],
                       cwd=str(p), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=600)
    assert r.returncode == 0, (r.stdout[-2000:], r.stderr[-2000:])
    lineas = [json.loads(x) for f in (p / "g" / "oro").glob("*.jsonl") for x in f.read_text(encoding="utf-8").splitlines()]
    assert lineas and all(any(e.startswith(esperado) for e in x.get("estado", [])) for x in lineas), lineas
