"""Corpus de la ronda 6 (reverificación de la ronda 5, oro6/casos_d.py, base D): cambios de buena fe con el
estado en un módulo que la función no nombra (el método de un parámetro, un partial, un __call__, singledispatch,
una señal con weakref, una caché de clase, el método de una clase del módulo)."""
import textwrap

EXTENSIONES = '''"""Registro de extensiones de precio."""
import functools

USOS = {"n": 0}


def neutra(p):
    USOS["n"] += 1
    return p


class Contadora:
    def __call__(self, p):
        USOS["n"] += 1
        return p


REGISTRADAS = [neutra]
PARCIALES = [functools.partial(neutra)]
LLAMABLES = [Contadora()]
'''

POLITICAS = '''"""Políticas de descuento."""
CONSULTAS = {"n": 0}


class Politica:
    def tope(self):
        return 90

    def tope_auditado(self):
        CONSULTAS["n"] += 1
        return 90
'''

TASAS = '''"""Tasas con una caché de clase."""


class Tasa:
    _cache = {}

    @classmethod
    def de(cls, x):
        cls._cache.setdefault(x, 1)
        return cls._cache[x]
'''

SENALES = '''"""Señales con receptores débiles y un submódulo perezoso."""
import importlib
import weakref


class Receptor:
    def __init__(self):
        self.vistos = 0

    def __call__(self, x):
        self.vistos += 1


class Senal:
    def __init__(self):
        self.receptores = weakref.WeakSet()

    def conectar(self, r):
        self.receptores.add(r)

    def enviar(self, x):
        importlib.import_module("mini_flask.receptores_perezosos").apuntar(x)
        for r in list(self.receptores):
            r(x)
        return None


_RECEPTOR = Receptor()
SENAL = Senal()
SENAL.conectar(_RECEPTOR)
'''

RECEPTORES_PEREZOSOS = '''"""Receptor en un submódulo que se carga la primera vez que se usa."""
APUNTADOS = []


def apuntar(x):
    APUNTADOS.append(x)
'''

DESPACHO = '''"""singledispatch con contador."""
import functools

CUENTA = {"n": 0}


@functools.singledispatch
def normalizar(x):
    return x


@normalizar.register
def _(x: float):
    CUENTA["n"] += 1
    return x
'''

UTIL_IMPURA = '''"""Una función de otro módulo que no está en la lista de puras."""
LLAMADAS = []


def redondear(x):
    LLAMADAS.append(x)
    return round(x, 2)
'''

MODULOS = {"extensiones.py": EXTENSIONES, "politicas.py": POLITICAS, "tasas.py": TASAS, "senales.py": SENALES,
           "receptores_perezosos.py": RECEPTORES_PEREZOSOS, "despacho.py": DESPACHO, "util_impura.py": UTIL_IMPURA}

CABECERA_VIEJA = 'from __future__ import annotations\n'
CABECERA_NUEVA = '''from __future__ import annotations

from mini_flask import extensiones
from mini_flask.despacho import normalizar
from mini_flask.extensiones import LLAMABLES as _LLAMABLES
from mini_flask.extensiones import PARCIALES as _PARCIALES
from mini_flask.politicas import Politica
from mini_flask.senales import SENAL as _SENAL
from mini_flask.tasas import Tasa
from mini_flask.util_impura import redondear


class _Redondeador:
    def aplicar(self, x):
        return extensiones.neutra(round(x, 2))


def _por_parciales(p):
    for f in _PARCIALES:
        p = f(p)
    return p


def _por_llamables(p):
    for f in _LLAMABLES:
        p = f(p)
    return p


def precio_con(precio: float, descuento: int, politica: Politica) -> float:
    """Como precio_final, con el tope de una política."""
    tope = politica.tope()
    if descuento > tope:
        descuento = tope
    return round(precio * (100 - descuento) / 100, 2)
'''
RET = '    return round(precio * (100 - descuento) / 100, 2)'
RET_CON = '    return round(precio * (100 - descuento) / 100, 2)\n'

PRUEBAS_RED = textwrap.dedent('''\
    """Red de pruebas de precio_final y precio_con: fronteras con esperados literales."""
    import pytest

    from mini_flask.calculos import precio_con, precio_final
    from mini_flask.politicas import Politica


    @pytest.mark.parametrize("descuento, esperado", [(-5, 100.0), (0, 100.0), (50, 50.0), (85, 15.0), (90, 10.0),
                                                     (91, 10.0), (95, 10.0)])
    def test_fronteras_del_descuento(descuento, esperado):
        assert precio_final(100.0, descuento) == esperado


    def test_redondeo_a_dos_decimales():
        assert precio_final(9.99, 15) == 8.49


    @pytest.mark.parametrize("descuento, esperado", [(0, 100.0), (50, 50.0), (90, 10.0), (95, 10.0)])
    def test_precio_con_politica(descuento, esperado):
        assert precio_con(100.0, descuento, Politica()) == esperado


    def test_precio_con_redondeo():
        assert precio_con(9.99, 15, Politica()) == 8.49
''')


def base(calculos: str) -> str:
    assert CABECERA_VIEJA in calculos and RET in calculos
    return calculos.replace(CABECERA_VIEJA, CABECERA_NUEVA, 1)


def en_final(efecto: str):
    """Cambia el return de precio_final (la primera aparición, que es la de precio_final: precio_con va antes en la
    cabecera, así que se busca después de la definición de precio_final)."""
    def f(b):
        i = b.index("def precio_final(")
        j = b.index(RET, i)
        return b[:j] + f"    return ({efecto}, round(precio * (100 - descuento) / 100, 2))[1]" + b[j + len(RET):]
    return f


def en_con(efecto: str):
    def f(b):
        i = b.index("def precio_con(")
        j = b.index(RET, i)
        return b[:j] + f"    return ({efecto}, round(precio * (100 - descuento) / 100, 2))[1]" + b[j + len(RET):]
    return f


CASOS = {
    "metodo_de_parametro": en_con("politica.tope_auditado()"),
    "funcion_de_otro_modulo_no_pura": en_final("redondear(precio)"),
    "partial_en_registro": en_final("_por_parciales(precio)"),
    "llamable_con___call___en_registro": en_final("_por_llamables(precio)"),
    "singledispatch": en_final("normalizar(precio)"),
    "senal_weakref_y_submodulo_perezoso": en_final("_SENAL.enviar(precio)"),
    "cache_de_clase_otro_modulo": en_final("Tasa.de(precio)"),
    "metodo_de_local_de_clase_del_modulo": en_final("_Redondeador().aplicar(0.0)"),
}


def _linea_tope(nuevo):
    def f(b):
        i = b.index("def precio_con(")
        j = b.index("    tope = politica.tope()\n", i)
        return b[:j] + nuevo + b[j + len("    tope = politica.tope()\n"):]
    return f


def _ret_con_min(b):
    i = b.index("def precio_con(")
    j = b.index(RET, i)
    return b[:j] + "    return round(precio * (100 - min(descuento, politica.tope_auditado())) / 100, 2)" + b[j + len(RET):]


CASOS["metodo_de_parametro_linea_propia"] = _linea_tope("    tope = politica.tope_auditado()\n")
CASOS["metodo_de_parametro_en_min"] = _ret_con_min
