"""Ronda 3 (BLOQUEA-1): oro/5 mide el estado del proceso en cada llamada. Cada prueba falla con el plugin de antes
(oro/4: ninguna línea lleva «estado») y pasa con el de ahora.

Los cinco cambios de la reverificación que salían CONSERVA (argumento por defecto mutable, globals().setdefault,
os.environ, random.seed, el __dict__ de la función) dejan «estado» en la línea del después y no en la del antes; un
efecto igual en los dos lados se graba igual; lo que la función nombra y no se puede recorrer va en «estado_opaco».
Norma 0: la huella no llama a ningún método de un objeto ajeno (__repr__, __eq__, __hash__, __iter__, __getattr__,
propiedades, __class__).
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

BASE = '''import os
import random


def precio_final(precio, descuento):
    if descuento > 90:
        descuento = 90
    return round(precio * (100 - descuento) / 100, 2)
'''
RET = "    return round(precio * (100 - descuento) / 100, 2)"


def _ret(previo):
    return BASE.replace(RET, f"    return {previo} or round(precio * (100 - descuento) / 100, 2)")


CINCO = {
    "argumento_por_defecto_mutable": (_ret("_v.append(precio)").replace("descuento):", "descuento, _v=[]):"),
                                      "__defaults__: cambiado"),
    "globals_setdefault": (_ret("globals().setdefault('_V', []).append(precio)"), "global _V: "),
    "os_environ": (_ret("os.environ.__setitem__('ULTIMO_PRECIO_R3', str(precio))"),
                   "os.environ[ULTIMO_PRECIO_R3]: "),
    "random_seed": (_ret("random.seed(precio)"), "random: estado cambiado"),
    "dict_de_la_funcion": (_ret("precio_final.__dict__.setdefault('v', []).append(precio)"), "__dict__: cambiado"),
}
PRUEBA = ("from calculos import precio_final\n\n\ndef test_p():\n    assert precio_final(100.0, 10) == 90.0\n"
          "    assert precio_final(50.0, 95) == 5.0\n")


def _grabar(tmp_path, nombre, codigo, prueba=PRUEBA, observar="calculos:precio_final", extra=(), otros=None):
    p = tmp_path / nombre
    p.mkdir()
    for f, texto in (otros or {}).items():
        (p / f).write_text(texto, encoding="utf-8")
    (p / "calculos.py").write_text(codigo, encoding="utf-8")
    (p / "test_c.py").write_text(prueba, encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([HERR, str(p)]), PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1")
    env.pop("ULTIMO_PRECIO_R3", None)
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                        "-p", "oro_plugin", f"--oro-grabar={p / 'g'}", f"--oro-observar={observar}",
                        "--oro-fijar=reloj,uuid,random", *extra], cwd=str(p), env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=300)
    assert r.returncode == 0, (r.stdout[-2000:], r.stderr[-2000:])
    indice = json.loads((p / "g" / "oro" / "indice.json").read_text(encoding="utf-8"))
    lineas = [json.loads(x) for f in sorted((p / "g" / "oro").glob("*.jsonl"))
              for x in f.read_text(encoding="utf-8").splitlines()]
    return indice, lineas, r


@pytest.mark.parametrize("caso", sorted(CINCO))
def test_oro5_graba_el_efecto_de_estado_de_los_cinco_casos(tmp_path, caso):
    despues, esperado = CINCO[caso]
    ia, la, _ = _grabar(tmp_path, "antes", BASE)
    ib, lb, _ = _grabar(tmp_path, "despues", despues)
    assert ia["formato"] == ib["formato"] == "oro/7"
    assert not any("estado" in x for x in la), la
    assert all(any(e.startswith(esperado) for e in x.get("estado", [])) for x in lb), lb
    # lo demás de la línea es idéntico: sin el campo «estado», el oro/4 lo daba por igual (el CONSERVA falso)
    assert [{k: v for k, v in x.items() if k != "estado"} for x in lb] == la


def test_oro5_el_mismo_efecto_en_los_dos_lados_se_graba_igual(tmp_path):
    codigo = "_VISTOS = []\n" + _ret("_VISTOS.append(precio)")
    _, la, _ = _grabar(tmp_path, "a", codigo)
    _, lb, _ = _grabar(tmp_path, "b", codigo.replace("precio_final(precio, descuento)", "precio_final(precio, descuento)"
                                                     ).replace("if descuento > 90:\n        descuento = 90\n",
                                                               "descuento = min(descuento, 90)\n"))
    assert la == lb and all(x["estado"][0].startswith("global _VISTOS: cambiado") for x in la)


NORMA0 = '''LLAMADAS = []


class Trampa:
    """Cada método especial apunta que lo llamaron (la huella no debe llamar a ninguno)."""
    def __init__(self):
        object.__setattr__(self, "n", 0)

    def __repr__(self):
        LLAMADAS.append("repr"); return "Trampa"

    def __eq__(self, otro):
        LLAMADAS.append("eq"); return False

    def __hash__(self):
        LLAMADAS.append("hash"); return 1

    def __iter__(self):
        LLAMADAS.append("iter"); return iter(())

    def __len__(self):
        LLAMADAS.append("len"); return 0

    def __getattr__(self, n):
        LLAMADAS.append("getattr:" + n); raise AttributeError(n)

    def __getattribute__(self, n):
        if n not in ("n",):
            LLAMADAS.append("getattribute:" + n)
        return object.__getattribute__(self, n)

    @property
    def __class__(self):
        LLAMADAS.append("__class__"); return Trampa

    @property
    def valor(self):
        LLAMADAS.append("valor"); return 1


class Lista(list):
    def __iter__(self):
        LLAMADAS.append("lista.iter"); return list.__iter__(self)


TRAMPA = Trampa()
EN_DICT = {"t": Trampa()}
SUBCLASE = Lista([Trampa()])


def usa(x):
    return x + (1 if TRAMPA is not None else 0)
'''


def test_oro5_norma_0_la_huella_no_llama_a_codigo_ajeno(tmp_path):
    prueba = ("import calculos\n\n\ndef test_p():\n    assert calculos.usa(1) == 2\n"
              "    assert calculos.LLAMADAS == [], calculos.LLAMADAS\n")
    _, lineas, r = _grabar(tmp_path, "n0", NORMA0, prueba=prueba, observar="calculos:usa")
    # TRAMPA es de una clase del proyecto (se recorre su __dict__ con el descriptor de object); la huella no llamó a
    # ningún método suyo ni de la subclase de list; la prueba lo comprueba dentro del proceso
    assert "1 passed" in r.stdout and lineas and all("estado" not in x for x in lineas), (r.stdout, lineas)


def test_oro5_lo_que_no_se_puede_recorrer_es_estado_opaco(tmp_path):
    """Un objeto de un tipo ajeno que no se puede recorrer: si la función lo nombra, «estado_opaco»; si no, nada."""
    codigo = ("import fractions\nimport xml.dom.minidom\n\n_EV = fractions.Fraction(1, 3)\n"
              "_COSA = xml.dom.minidom.Document()\n_OTRA = xml.dom.minidom.Document()\n\n\n"
              "def precio_final(precio, descuento):\n    if _COSA is None:\n        return 0\n"
              + BASE.split("def precio_final(precio, descuento):\n")[1])
    _, lineas, _ = _grabar(tmp_path, "op", codigo)
    assert lineas and all(x.get("estado_opaco") == ["_COSA"] and "estado" not in x for x in lineas), lineas


def test_oro5_subclase_de_list_se_recorre_sin_llamar_a_su_iter(tmp_path):
    codigo = ("class Lista(list):\n    def __iter__(self):\n        raise RuntimeError('la huella llamó a __iter__')\n\n\n"
              "_L = Lista()\n\n\n" + _ret("list.append(_L, precio)").split("import random\n", 1)[1])
    _, lineas, _ = _grabar(tmp_path, "sl", codigo)
    assert lineas and all(x["estado"][0].startswith("global _L: cambiado") for x in lineas), lineas


