"""Cada herramienta pasa su propia autoprueba (casos que deben pasar y casos que deben fallar) y responde a --help.

Las de cobertura, mutación y verificar ejecutan pytest y cosmic-ray de verdad: tardan entre 10 s y 2 min.
"""
import os
import subprocess
import sys

import pytest

from conftest import HERR

HERRAMIENTAS = ["corte_red", "equivalencia", "instantaneas_cmp", "suite", "diff_declarado", "trampas", "arboles",
                "versiones", "cobertura_diff", "mutacion_diff", "prueba_con_red", "verificar", "git_seguro",
                "estado_proceso", "reproducir"]


@pytest.mark.parametrize("nombre", HERRAMIENTAS)
def test_autoprueba(nombre):
    # el servidor de escucha de la autoprueba de corte_red, en un puerto de las pruebas (9031-9035), nunca uno real
    env = dict(os.environ, AUTOPRUEBA_PUERTO=os.environ.get("AUTOPRUEBA_PUERTO", "9031"))
    r = subprocess.run([sys.executable, str(HERR / f"{nombre}.py"), "--autoprueba"], capture_output=True, text=True,
                       encoding="utf-8", timeout=900, env=env)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    assert "FALLA" not in r.stdout


@pytest.mark.parametrize("nombre", HERRAMIENTAS)
def test_ayuda_y_uso(nombre):
    ayuda = subprocess.run([sys.executable, str(HERR / f"{nombre}.py"), "--help"], capture_output=True, timeout=60)
    assert ayuda.returncode == 0
    if nombre != "versiones":                     # sin argumentos, versiones.py imprime la huella (0)
        sin_args = subprocess.run([sys.executable, str(HERR / f"{nombre}.py")], capture_output=True, timeout=60)
        assert sin_args.returncode == 2
