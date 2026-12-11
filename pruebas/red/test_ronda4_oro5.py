"""Ronda 4 (B-1, A-2, P-R3-2) en oro/5. Cada prueba falla con el plugin de antes y pasa con el de ahora.

- El estado de OTRO módulo del proyecto que la función nombra (sin declararlo con --oro-estado-modulos): una lista de
  módulo (`registro.apuntar`) y un atributo de clase (`registro.Contador.sumar()`), por módulo, por función importada
  y por clase importada.
- Un bytearray grande no se copia en cada llamada: pasa a «estado_opaco» si la función lo nombra.
- La autoprueba del plugin nota que la huella del estado está rota.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
HERR = os.path.normpath(os.path.join(os.environ.get("AGENTES_CLAUDE") or os.path.join(AQUI, "..", "..", "claude"),
                                     "skills", "red-de-pruebas", "herramientas"))

REGISTRO = '''VISTOS = []


def apuntar(x):
    VISTOS.append(x)


class Contador:
    total = 0

    @classmethod
    def sumar(cls):
        cls.total += 1
        return cls.total
'''
PRUEBA = ("from calculos import precio_final\n\n\ndef test_p():\n    assert precio_final(100.0, 10) == 90.0\n"
          "    assert precio_final(50.0, 95) == 5.0\n")
CUERPO = ("    if descuento > 90:\n        descuento = 90\n"
          "    return ({efecto}, round(precio * (100 - descuento) / 100, 2))[1]\n")


def _grabar(tmp_path, nombre, codigo, otros=None):
    p = tmp_path / nombre
    p.mkdir()
    (p / "calculos.py").write_text(codigo, encoding="utf-8")
    (p / "test_c.py").write_text(PRUEBA, encoding="utf-8")
    for f, texto in (otros or {}).items():
        (p / f).write_text(texto, encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([HERR, str(p)]), PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1")
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                        "-p", "oro_plugin", f"--oro-grabar={p / 'g'}", "--oro-observar=calculos:precio_final",
                        "--oro-fijar=reloj,uuid,random"], cwd=str(p), env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=600)
    assert r.returncode == 0, (r.stdout[-2000:], r.stderr[-2000:])
    lineas = [json.loads(x) for f in sorted((p / "g" / "oro").glob("*.jsonl"))
              for x in f.read_text(encoding="utf-8").splitlines()]
    return lineas, time.perf_counter() - t0


CASOS = {
    "modulo_lista": ("import registro\n\n\ndef precio_final(precio, descuento):\n"
                     + CUERPO.format(efecto="registro.apuntar(precio)"), "global registro.VISTOS: cambiado"),
    "modulo_clase": ("import registro\n\n\ndef precio_final(precio, descuento):\n"
                     + CUERPO.format(efecto="registro.Contador.sumar()"), "global registro.Contador: cambiado"),
    "funcion_importada": ("from registro import apuntar\n\n\ndef precio_final(precio, descuento):\n"
                          + CUERPO.format(efecto="apuntar(precio)"), "global registro.VISTOS: cambiado"),
    "clase_importada": ("from registro import Contador\n\n\ndef precio_final(precio, descuento):\n"
                        + CUERPO.format(efecto="Contador.sumar()"), "global Contador: cambiado"),
}


@pytest.mark.parametrize("caso", sorted(CASOS))
def test_oro5_graba_el_estado_de_otro_modulo_del_proyecto(tmp_path, caso):
    despues, esperado = CASOS[caso]
    antes = despues.split("    return (")[0] + "    return round(precio * (100 - descuento) / 100, 2)\n"
    la, _ = _grabar(tmp_path, "antes", antes, {"registro.py": REGISTRO})
    lb, _ = _grabar(tmp_path, "despues", despues, {"registro.py": REGISTRO})
    assert not any("estado" in x for x in la), la
    assert lb and all(any(e.startswith(esperado) for e in x.get("estado", [])) for x in lb), lb


def test_oro5_un_bytearray_grande_es_opaco_y_no_se_copia(tmp_path):
    codigo = ("_BUF = bytearray(30 * 1024 * 1024)\n\n\ndef precio_final(precio, descuento):\n"
              "    if _BUF is None:\n        return 0\n"
              + CUERPO.format(efecto="None"))
    lineas, segundos = _grabar(tmp_path, "buf", codigo)
    assert lineas and all(x.get("estado_opaco") == ["_BUF"] and "estado" not in x for x in lineas), lineas
    assert segundos < 60, segundos


def test_la_autoprueba_del_plugin_nota_la_huella_rota(tmp_path):
    destino = tmp_path / "herr"
    shutil.copytree(HERR, destino, ignore=shutil.ignore_patterns("__pycache__"))
    p = destino / "oro_plugin.py"
    t = p.read_text(encoding="utf-8")
    v = '    def cambios(self, obs: "Observada", a: dict, b: dict) -> tuple[list, list]:\n'
    assert v in t
    p.write_text(t.replace(v, v + "        return [], []\n"), encoding="utf-8")
    r = subprocess.run([sys.executable, str(p), "--autoprueba"], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=900, cwd=str(destino),
                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"})
    assert r.returncode != 0 and "oro/5" in r.stdout, r.stdout[-2000:]
