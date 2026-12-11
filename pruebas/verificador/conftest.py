import os
import sys
from pathlib import Path

import pytest

C = Path(os.environ.get("AGENTES_CLAUDE") or Path(__file__).resolve().parents[2] / "claude")  # skills/ y ganchos/
HERR = C / "skills" / "verificador-codigo" / "herramientas"
GANCHOS = C / "ganchos"
sys.path.insert(0, str(HERR))
sys.path.insert(0, str(Path(__file__).resolve().parent / "regresion"))

collect_ignore = ["fuego", "regresion/origen_verif_C", "regresion/sep", "regresion/r2"]
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")


@pytest.fixture(autouse=True)
def _carpetas_declaradas(tmp_path_factory, monkeypatch):
    """Las herramientas solo escriben en la carpeta de resultados y solo aceptan un --python declarado: en las pruebas,
    la carpeta temporal de pytest y el intérprete del venv."""
    monkeypatch.setenv("VERIFICADOR_RESULTADOS", str(tmp_path_factory.getbasetemp()))
    monkeypatch.setenv("VERIFICADOR_PYTHON", sys.executable)
