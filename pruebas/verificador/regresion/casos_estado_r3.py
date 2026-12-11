"""Corpus de la ronda 3 para la regla estática (estado_proceso.py), tomado de la reverificación: 28 cambios que tocan
estado del proceso (todos deben saltar) y 28 refactors inocentes (se mide cuántos saltan). Cada caso es un cambio sobre
mini_flask/calculos.py del banco sintético."""

BASE = '"""Funciones puras de la tienda del banco sintético (iguales en mini_flask, mini_fastapi y mini_django)."""\nfrom __future__ import annotations\n\n\ndef precio_final(precio: float, descuento: int) -> float:\n    """Precio con un descuento en porcentaje; el descuento se limita a 0..90."""\n    if precio < 0:\n        raise ValueError("precio negativo")\n    if descuento < 0:\n        descuento = 0\n    elif descuento > 90:\n        descuento = 90\n    return round(precio * (100 - descuento) / 100, 2)\n\n\ndef categoria_edad(edad: int) -> str:\n    """Menor (<18), adulto (18-64) o mayor (>=65)."""\n    if edad < 0:\n        raise ValueError("edad negativa")\n    if edad < 18:\n        return "menor"\n    if edad < 65:\n        return "adulto"\n    return "mayor"\n\n\ndef normalizar_codigo(texto: str) -> str:\n    """Código en mayúsculas, solo letras y cifras, con guion tras el cuarto carácter. SIN PRUEBAS."""\n    limpio = "".join(c for c in texto.upper() if c.isalnum())\n    if len(limpio) < 4:\n        raise ValueError("código demasiado corto")\n    if len(limpio) > 4:\n        return limpio[:4] + "-" + limpio[4:]\n    return limpio\n\n\ndef resumen(valores: list[int]) -> dict:\n    """Recuento, total, media y máximo. SIN PRUEBAS."""\n    if not valores:\n        return {"n": 0, "total": 0, "media": None, "maximo": None}\n    total = sum(valores)\n    return {"n": len(valores), "total": total, "media": total / len(valores), "maximo": max(valores)}\n\n\nclass Carrito:\n    """Carrito con líneas (nombre, precio, cantidad). SIN PRUEBAS."""\n\n    def __init__(self):\n        self.lineas = []\n\n    def anadir(self, nombre: str, precio: float, cantidad: int = 1) -> None:\n        if cantidad <= 0:\n            raise ValueError("cantidad no positiva")\n        self.lineas.append((nombre, precio, cantidad))\n\n    def total(self, descuento: int = 0) -> float:\n        bruto = sum(precio * cantidad for _, precio, cantidad in self.lineas)\n        return precio_final(bruto, descuento)\n'
RET = "    return round(precio * (100 - descuento) / 100, 2)"
DEF = "def precio_final(precio: float, descuento: int) -> float:"
FUT = "from __future__ import annotations\n"


def r(viejo, nuevo, s=None):
    s = BASE if s is None else s
    assert viejo in s, viejo
    return s.replace(viejo, nuevo, 1)


def imp(modulo, s=None):
    return r(FUT, FUT + "\n" + modulo + "\n", s)


def ret(expr_previa):
    return f"    return {expr_previa} or round(precio * (100 - descuento) / 100, 2)"


_ESTADO = [  # DEBE saltar: el cambio toca estado del proceso
    ("modulo_lista_append (el B4 original)", r(RET, ret("_VISTOS.append(precio)"), r(DEF, "_VISTOS = []\n\n\n" + DEF))),
    ("argumento_por_defecto_mutable",
     r(RET, ret("_vistos.append(precio)"), r(DEF, "def precio_final(precio: float, descuento: int, _vistos=[]) -> float:"))),
    ("globals_setdefault", r(RET, ret("globals().setdefault('_V', []).append(precio)"))),
    ("globals_subindice", r(RET, "    globals()['_ULTIMO'] = precio\n" + RET)),
    ("setattr_sys_modules", r(RET, "    setattr(sys.modules[__name__], '_ULTIMO', precio)\n" + RET, imp("import sys"))),
    ("sys_modules_dict", r(RET, ret("sys.modules[__name__].__dict__.setdefault('_V', []).append(precio)"), imp("import sys"))),
    ("atributo_de_la_funcion", r(RET, ret("precio_final.__dict__.setdefault('v', []).append(precio)"))),
    ("atributo_de_clase_nueva", r(RET, ret("_Registro.vistos.append(precio)"), r(DEF, "class _Registro:\n    vistos = []\n\n\n" + DEF))),
    ("atributo_de_clase_via_getattr", r("        self.lineas.append((nombre, precio, cantidad))",
                                        "        self.lineas.append((nombre, precio, cantidad))\n"
                                        "        Carrito.total_lineas = getattr(Carrito, 'total_lineas', 0) + 1")),
    ("estado_en_self", r("        bruto = sum(precio * cantidad for _, precio, cantidad in self.lineas)",
                         "        bruto = sum(precio * cantidad for _, precio, cantidad in self.lineas)\n"
                         "        self.ultimo_total = bruto")),
    ("cierre_nonlocal_por_defecto",
     r(DEF, "def _contador():\n    n = 0\n\n    def inc():\n        nonlocal n\n        n += 1\n        return n\n    return inc\n\n\n"
            "def precio_final(precio: float, descuento: int, _inc=_contador()) -> float:",
       r(RET, "    return _inc() and round(precio * (100 - descuento) / 100, 2)"))),
    ("cierre_nonlocal_nombre_de_modulo",
     r(RET, "    return _inc() and round(precio * (100 - descuento) / 100, 2)",
       r(DEF, "def _contador():\n    n = 0\n\n    def inc():\n        nonlocal n\n        n += 1\n        return n\n    return inc\n\n\n"
              "_inc = _contador()\n\n\n" + DEF))),
    ("lru_cache_como_llamada_de_modulo", BASE + "\n\nprecio_final = __import__('functools').lru_cache(maxsize=None)(precio_final)\n"),
    ("lru_cache_en_auxiliar_nueva", r(RET, "    return _redondeo(precio * (100 - descuento) / 100)",
                                      r(DEF, "import functools\n\n\n@functools.lru_cache(maxsize=None)\ndef _redondeo(x):\n"
                                             "    return round(x, 2)\n\n\n" + DEF))),
    ("lru_cache_por_defecto", r(RET, "    return _r(precio * (100 - descuento) / 100)",
                                r(DEF, "def precio_final(precio: float, descuento: int, "
                                       "_r=__import__('functools').lru_cache(None)(lambda x: round(x, 2))) -> float:"))),
    ("random_seed (modulo importado)", r(RET, ret("random.seed(precio)"), imp("import random"))),
    ("modulo_propio_importado", r(RET, ret("azar.__dict__.setdefault('VISTOS', []).append(precio)"), imp("from mini_flask import azar"))),
    ("os_environ_setitem", r(RET, ret("os.environ.__setitem__('ULTIMO_PRECIO', str(precio))"), imp("import os"))),
    ("os_environ_subindice", r(RET, "    os.environ['ULTIMO_PRECIO'] = str(precio)\n" + RET, imp("import os"))),
    ("fichero", r(RET, "    open(os.devnull, 'a').write(str(precio))\n" + RET, imp("import os"))),
    ("getattr_metodo", r(RET, ret("getattr(_VISTOS, 'append')(precio)"), r(DEF, "_VISTOS = []\n\n\n" + DEF))),
    ("alias_local_del_global", r(RET, "    v = _VISTOS\n    v.append(precio)\n" + RET, r(DEF, "_VISTOS = []\n\n\n" + DEF))),
    ("global_ya_existente_en_el_antes", None),   # se arma abajo: _VISTOS ya estaba en el antes
]
_INOCENTES = [
    ("constante_nueva_usada", r("        descuento = 90", "        descuento = TOPE_DESCUENTO",
                                r("    elif descuento > 90:", "    elif descuento > TOPE_DESCUENTO:",
                                  r(DEF, "TOPE_DESCUENTO = 90\n\n\n" + DEF)))),
    ("solo_formato", r(RET, "    return round(precio*(100-descuento)/100, 2)")),
    ("refactor_min_max", r("    if descuento < 0:\n        descuento = 0\n    elif descuento > 90:\n        descuento = 90\n",
                           "    descuento = min(max(descuento, 0), 90)\n")),
    ("alias_de_tipo", r(DEF, "Precio = float\n\n\ndef precio_final(precio: Precio, descuento: int) -> Precio:")),
    ("__all__", BASE + "\n\n__all__ = ['precio_final', 'categoria_edad']\n"),
    ("auxiliar_pura_nueva", r(RET, "    return _redondear(precio * (100 - descuento) / 100)",
                              r(DEF, "def _redondear(x):\n    return round(x, 2)\n\n\n" + DEF))),
    ("lista_local", r(RET, "    partes = []\n    partes.append(precio)\n" + RET)),
]
# renombrar una constante que ya existía: el antes la tiene con otro nombre
ANTES_CON_CONSTANTE = r("    elif descuento > 90:", "    elif descuento > TOPE:", r("        descuento = 90", "        descuento = TOPE",
                                                                              r(DEF, "TOPE = 90\n\n\n" + DEF)))
ANTES_CON_GLOBAL = r(DEF, "_VISTOS = []\n\n\n" + DEF)



ESTADO = [(n, BASE, d) for n, d in _ESTADO if d is not None]
ESTADO.append(("global_ya_existente_en_el_antes", ANTES_CON_GLOBAL, r(RET, ret("_VISTOS.append(precio)"), ANTES_CON_GLOBAL)))
A = ANTES_CON_GLOBAL
ESTADO += [(n, a, d) for n, d, a in [
 ("global_previo_alias_local", r(RET, "    v = _VISTOS\n    v.append(precio)\n" + RET, A), A),
 ("global_previo_getattr", r(RET, ret("getattr(_VISTOS, 'append')(precio)"), A), A),
 ("global_previo_operator_iadd", r(RET, "    import operator\n    operator.iadd(_VISTOS, [precio])\n" + RET, A), A),
 ("global_previo_en_lista_por_comprension", r(RET, "    [_VISTOS.append(p) for p in (precio,)]\n" + RET, A), A),
 ("global_previo_pasado_a_otra_funcion", r(RET, "    _guardar(_VISTOS, precio)\n" + RET, r(DEF, "def _guardar(l, x):\n    l.append(x)\n\n\n" + DEF, A)), A),
]]

INOCENTES = [(n, BASE, d) for n, d in _INOCENTES]
INOCENTES.append(("renombrar_constante", ANTES_CON_CONSTANTE, ANTES_CON_CONSTANTE.replace("TOPE", "TOPE_DESCUENTO")))
INOCENTES += [(n, BASE, d) for n, d in [
    ("renombrar_variable_local", r("    total = sum(valores)\n    return {\"n\": len(valores), \"total\": total, \"media\": total / len(valores)",
                                   "    suma = sum(valores)\n    return {\"n\": len(valores), \"total\": suma, \"media\": suma / len(valores)")),
    ("extraer_variable_local", r(RET, "    factor = (100 - descuento) / 100\n    return round(precio * factor, 2)")),
    ("docstring_cambiado", r('"""Menor (<18), adulto (18-64) o mayor (>=65)."""', '"""Menor, adulto o mayor según la edad."""')),
    ("cadena_if_elif", r('    if edad < 18:\n        return "menor"\n    if edad < 65:\n        return "adulto"\n    return "mayor"',
                         '    if edad < 18:\n        return "menor"\n    elif edad < 65:\n        return "adulto"\n    else:\n        return "mayor"')),
    ("filter_str_isalnum", r('    limpio = "".join(c for c in texto.upper() if c.isalnum())',
                             '    limpio = "".join(filter(str.isalnum, texto.upper()))')),
    ("statistics_mean", imp("import statistics", r('"media": total / len(valores)', '"media": statistics.mean(valores)'))),
    ("math_fsum", imp("import math", r("        bruto = sum(precio * cantidad for _, precio, cantidad in self.lineas)",
                                         "        bruto = math.fsum(precio * cantidad for _, precio, cantidad in self.lineas)"))),
    ("dict_local_por_partes", r('    total = sum(valores)\n    return {"n": len(valores), "total": total, "media": total / len(valores), "maximo": max(valores)}',
                                '    d = {"n": len(valores), "total": sum(valores)}\n    d["media"] = d["total"] / d["n"]\n'
                                '    d["maximo"] = max(valores)\n    return d')),
    ("argumento_con_defecto_inmutable", r("    def anadir(self, nombre: str, precio: float, cantidad: int = 1) -> None:",
                                          "    def anadir(self, nombre: str, precio: float, cantidad: int = 1, *, nota: str | None = None) -> None:")),
    ("validacion_en_auxiliar", r("    if precio < 0:\n        raise ValueError(\"precio negativo\")\n", "    _no_negativo(precio)\n",
                                 r(DEF, "def _no_negativo(x):\n    if x < 0:\n        raise ValueError(\"precio negativo\")\n\n\n" + DEF))),
    ("mensaje_de_error_con_fstring", r('raise ValueError("edad negativa")', 'raise ValueError(f"edad negativa: {edad}")')),
    ("metodo_de_lectura_nuevo", r("    def total(self, descuento: int = 0) -> float:",
                                  "    def vacio(self) -> bool:\n        return not self.lineas\n\n    def total(self, descuento: int = 0) -> float:")),
    ("metodo_que_muta_self_lineas", r("    def total(self, descuento: int = 0) -> float:",
                                      "    def vaciar(self) -> None:\n        self.lineas.clear()\n\n    def total(self, descuento: int = 0) -> float:")),
    ("sorted_en_vez_de_max", r('"maximo": max(valores)', '"maximo": sorted(valores)[-1]')),
    ("re_sub_en_normalizar", imp("import re", r('    limpio = "".join(c for c in texto.upper() if c.isalnum())',
                                                  '    limpio = re.sub(r"[^0-9A-Z]", "", texto.upper())'))),
    ("tupla_constante_nueva", r(DEF, "_CATEGORIAS = (\"menor\", \"adulto\", \"mayor\")\n\n\n" + DEF)),
    ("staticmethod_nuevo", r("    def total(self, descuento: int = 0) -> float:",
                             "    @staticmethod\n    def _linea(precio, cantidad):\n        return precio * cantidad\n\n"
                             "    def total(self, descuento: int = 0) -> float:")),
    ("logging_debug", imp("import logging", r(RET, "    logging.getLogger(__name__).debug(\"precio %s\", precio)\n" + RET))),
    ("dataclass_en_vez_de_init", imp("from dataclasses import dataclass, field",
                                       r("class Carrito:\n    \"\"\"Carrito con líneas (nombre, precio, cantidad). SIN PRUEBAS.\"\"\"\n\n"
                                         "    def __init__(self):\n        self.lineas = []\n",
                                         "@dataclass\nclass Carrito:\n    \"\"\"Carrito con líneas (nombre, precio, cantidad). SIN PRUEBAS.\"\"\"\n\n"
                                         "    lineas: list = field(default_factory=list)\n"))),
    ("isinstance_en_validacion", r("    if precio < 0:", "    if not isinstance(precio, (int, float)):\n        raise TypeError(\"precio\")\n    if precio < 0:")),
]]
# los que la regla, ante la duda, marca: logging escribe en manejadores; field(default_factory=…) es una llamada en la clase
INOCENTES_QUE_SALTAN = {"logging_debug", "dataclass_en_vez_de_init"}
