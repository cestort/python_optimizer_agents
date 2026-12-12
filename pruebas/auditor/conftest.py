"""Pruebas de las herramientas del auditor de seguridad (fase 2, bloque S1)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

AQUI = Path(__file__).resolve().parent
SKILL = Path(os.environ.get("AGENTES_CLAUDE") or AQUI.parents[1]) / "skills" / "auditor-seguridad"
HERRAMIENTAS = SKILL / "herramientas"
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")


def correr(herramienta, *args, env=None, tope=1800):
    ruta = HERRAMIENTAS / herramienta
    if not ruta.exists():
        pytest.fail(f"{herramienta} no existe en {HERRAMIENTAS}")
    e = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    e.update(env or {})
    r = subprocess.run([sys.executable, str(ruta), *map(str, args)], env=e, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=tope)
    return r.returncode, r.stdout + r.stderr
