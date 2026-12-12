"""Pruebas de las herramientas del corrector de seguridad (fase 2, bloque S3)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

AQUI = Path(__file__).resolve().parent
RAIZ = Path(os.environ.get("AGENTES_CLAUDE") or AQUI.parents[1])
SKILL = RAIZ / "skills" / "corrector-seguridad"
HERRAMIENTAS = SKILL / "herramientas"
RED = RAIZ / "skills" / "red-de-pruebas" / "herramientas"
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")


def correr(ruta, *args, env=None, tope=1800, cwd=None):
    ruta = Path(ruta)
    if not ruta.exists():
        pytest.fail(f"{ruta} no existe")
    e = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    e.update(env or {})
    r = subprocess.run([sys.executable, str(ruta), *map(str, args)], env=e, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=tope, cwd=cwd)
    return r.returncode, r.stdout + r.stderr
