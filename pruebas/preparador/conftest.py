"""Pruebas de las herramientas del preparador ampliado (bloque A, fase 1).

Qué carpeta de herramientas se prueba: PREPARADOR_HERRAMIENTAS (por defecto, la nueva). Con la del preparador de
interfaz (la del repositorio de agentes de interfaz) se ve el «antes»: las pruebas de lo que no existía saltan como «no
existe» y las de lo que se arregló fallan.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

AQUI = Path(__file__).resolve().parent
NUEVA = Path(os.environ.get("AGENTES_CLAUDE") or AQUI.parents[1] / "claude") / "skills" / "preparador-codigo" / "herramientas"
HERRAMIENTAS = Path(os.environ.get("PREPARADOR_HERRAMIENTAS") or NUEVA).resolve()
PY = sys.executable


def correr(herramienta, *args, cwd=None, env=None, tope=600):
    ruta = HERRAMIENTAS / herramienta
    if not ruta.exists():
        pytest.skip(f"{herramienta} no existe en {HERRAMIENTAS}")
    e = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", AUTOPRUEBA_PUERTO=os.environ.get("AUTOPRUEBA_PUERTO", "9031"))
    e.update(env or {})
    r = subprocess.run([PY, str(ruta), *map(str, args)], cwd=cwd, env=e, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=tope)
    return r.returncode, r.stdout + r.stderr


@pytest.fixture()
def herramientas():
    return HERRAMIENTAS
