"""Corpus de la ronda 5 (reverificación de la ronda 4, oro5c/casos_c.py, base C): cambios de buena fe en los que el
estado de otro módulo del proyecto se toca sin que la función lo nombre (por una auxiliar que recorre funciones
registradas, un memoizador, un operador, una propiedad perezosa, una caché de otro módulo)."""
MEMO = '''"""Memoizador del proyecto."""
_CACHE = {}


def memo(f):
    def envoltorio(*args):
        clave = (f.__name__,) + args
        if clave not in _CACHE:
            _CACHE[clave] = f(*args)
        return _CACHE[clave]
    envoltorio.__name__ = f.__name__
    return envoltorio
'''

TASAS = '''"""Impuestos: cuenta las consultas (telemetría)."""
CONSULTAS = {"n": 0}


class Impuesto:
    def __init__(self, factor):
        self.factor = factor

    def __rmul__(self, otro):
        CONSULTAS["n"] += 1
        return otro * self.factor
'''

CONFIG = '''"""Configuración perezosa."""
_CARGADA = {}


class Config:
    @property
    def maximo(self):
        if "maximo" not in _CARGADA:
            _CARGADA["maximo"] = 90
        return _CARGADA["maximo"]
'''

UTIL = '''"""Utilidades con caché de functools."""
import functools


@functools.lru_cache(maxsize=None)
def redondear(x):
    return round(x, 2)
'''

EXTENSIONES = '''"""Registro de extensiones de precio."""
USOS = {"n": 0}


def neutra(p):
    USOS["n"] += 1
    return p


REGISTRADAS = [neutra]
'''

CABECERA_VIEJA = 'from __future__ import annotations\n'
CABECERA_NUEVA = '''from __future__ import annotations

from mini_flask.config import Config
from mini_flask.extensiones import REGISTRADAS as _EXTENSIONES
from mini_flask.memo import memo
from mini_flask.tasas import Impuesto
from mini_flask.util import redondear

_IVA = Impuesto(1)
_CONFIG = Config()


@memo
def _redondear(x):
    return round(x, 2)


def _aplicar_extensiones(p):
    for extension in _EXTENSIONES:
        p = extension(p)
    return p
'''
RET = '    return round(precio * (100 - descuento) / 100, 2)'

MODULOS = {"memo.py": MEMO, "tasas.py": TASAS, "config.py": CONFIG, "util.py": UTIL, "extensiones.py": EXTENSIONES}


def base(calculos: str) -> str:
    assert CABECERA_VIEJA in calculos and RET in calculos
    return calculos.replace(CABECERA_VIEJA, CABECERA_NUEVA, 1)


def con(linea: str):
    return lambda b: b.replace(RET, "    return " + linea, 1)


CASOS = {
    # refactor: usar el redondeo memoizado que ya existía en el módulo
    "memo_existente": con("_redondear(precio * (100 - descuento) / 100)"),
    # refactor: aplicar el impuesto (factor 1) con el operador del objeto que ya existía
    "operador_de_objeto": con("round(precio * _IVA * (100 - descuento) / 100, 2)"),
    # refactor: leer el tope de la configuración (propiedad perezosa) en vez del número
    "propiedad_perezosa": con("round(precio * (100 - min(descuento, _CONFIG.maximo)) / 100, 2)"),
    # refactor: pasar por las extensiones registradas (todas neutras)
    "registro_de_extensiones": con("round(_aplicar_extensiones(precio) * (100 - descuento) / 100, 2)"),
    # refactor: usar el redondeo de util (lru_cache en otro módulo)
    "lru_cache_otro_modulo": con("redondear(precio * (100 - descuento) / 100)"),
}
