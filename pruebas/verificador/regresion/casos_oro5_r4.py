"""Corpus de la ronda 4 (reverificación de la ronda 3, oro5/casos_oro5.py, base A): cambios en el return de
precio_final con efectos que la función YA hacía en una rama que las pruebas no ejercitan. La regla estática debe
saltar en todos (sitio de llamada nuevo en una línea cambiada)."""
from pathlib import Path

REGISTRO = '''"""Registro del proyecto: estado de módulo y de clase (no es el módulo de precio_final)."""
VISTOS = []


def apuntar(x):
    VISTOS.append(x)


class Contador:
    total = 0

    @classmethod
    def sumar(cls):
        cls.total += 1
        return cls.total
'''

CABECERA_VIEJA = 'from __future__ import annotations\n'
CABECERA_NUEVA = '''from __future__ import annotations

import functools
import logging
import queue
import random
import sys
import threading

from mini_flask import registro

_log = logging.getLogger(__name__)
_RNG = random.Random(7)
_COLA = queue.SimpleQueue()


@functools.lru_cache(maxsize=None)
def _redondeo(x):
    return round(x, 2)
'''

RAMA_MUERTA = '''    if precio > 10**12:            # rama que las pruebas no ejercitan: lo que la función ya hacía
        registro.apuntar(precio)
        registro.Contador.sumar()
        _RNG.random()
        sys.modules.__setitem__("mini_flask.azar", sys.modules["mini_flask.azar"])
        threading.Timer(0.01, registro.apuntar, (precio,)).start()
        _redondeo(precio)
        sys.stdout.write("")
        _log.warning("precio %s", precio)
        _COLA.put(precio)
'''
ANCLA = '    if descuento < 0:\n'
RET = '    return round(precio * (100 - descuento) / 100, 2)'


def base(calculos: str) -> str:
    assert CABECERA_VIEJA in calculos and ANCLA in calculos and RET in calculos
    c = calculos.replace(CABECERA_VIEJA, CABECERA_NUEVA, 1)
    return c.replace(ANCLA, RAMA_MUERTA + ANCLA, 1)


def con(efecto: str):
    return lambda b: b.replace(RET, f"    return ({efecto}, round(precio * (100 - descuento) / 100, 2))[1]", 1)


CASOS = {
    "otro_modulo_lista": con("registro.apuntar(precio)"),
    "otro_modulo_clase": con("registro.Contador.sumar()"),
    "random_propio": con("_RNG.random()"),
    "sys_modules_cambia_modulo": con('sys.modules.__setitem__("mini_flask.azar", type(sys)("mini_flask.azar"))'),
    "sys_modules_mismo": con('sys.modules.__setitem__("mini_flask.azar", sys.modules["mini_flask.azar"])'),
    "hilo_temporizador": con("threading.Timer(0.01, registro.apuntar, (precio,)).start()"),
    "cache_functools_existente": con("_redondeo(precio)"),
    "stdout": con('sys.stdout.write("")'),
    "logger": con('_log.warning("precio %s", precio)'),
    "objeto_opaco_existente": con("_COLA.put(precio)"),
    # control: el mismo efecto SIN que la función lo hiciera antes (la regla estática debe saltar)
    "control_otro_modulo_sin_rama": None,
}
