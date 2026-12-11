"""reconocer.py: FastAPI, los avisos de cómo están hechas las pruebas (P2, P3, P5) y el motor de producción.
Con las herramientas de interfaz (el «antes»), estas pruebas fallan: no lo veía."""
import json

from conftest import correr

CONFTEST = """from fastapi.testclient import TestClient
from sqlmodel import delete
from app.main import app
from app.db import engine


def cliente():
    c = TestClient(app)
    app.dependency_overrides[1] = 2
    return c


def limpiar(s):
    s.execute(delete(1))
"""


def _proyecto(d):
    (d / "backend" / "app").mkdir(parents=True)
    (d / "backend" / "tests").mkdir()
    (d / "backend" / "app" / "main.py").write_text(
        "from fastapi import FastAPI, APIRouter\nr = APIRouter()\napp = FastAPI(lifespan=None)\napp.include_router(r)\n",
        encoding="utf-8")
    (d / "backend" / "app" / "config.py").write_text(
        "from pydantic_settings import BaseSettings, SettingsConfigDict\nclass Settings(BaseSettings):\n"
        "    model_config = SettingsConfigDict(env_file='../.env')\n"
        "    DATABASE_URL: str = 'postgresql://u@localhost/app'\n", encoding="utf-8")
    (d / "backend" / "tests" / "conftest.py").write_text(CONFTEST, encoding="utf-8")
    (d / "backend" / "pyproject.toml").write_text(
        "[dependency-groups]\ndev = ['pytest', 'coverage']\n[tool.coverage.run]\nsource = ['app']\n", encoding="utf-8")
    (d / "backend" / "alembic.ini").write_text("[alembic]\n", encoding="utf-8")
    (d / "compose.yml").write_text("services:\n  db:\n    image: postgres:18\n", encoding="utf-8")


def test_fastapi_y_avisos_de_pruebas(tmp_path):
    _proyecto(tmp_path)
    codigo, salida = correr("reconocer.py", tmp_path, "--salida", tmp_path / "r.json")
    assert codigo == 0, salida
    r = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert any(p.startswith("FastAPI") for p in r["pila"]), r["pila"]
    assert r.get("fastapi", {}).get("include_router") == 1
    avisos = " ".join(r["pruebas"].get("avisos", []))
    assert "TestClient(...) sin `with`" in avisos
    assert "dependency_overrides sin .clear()" in avisos
    assert "BORRA datos" in avisos
    assert any("postgres" in m for m in r.get("motor_produccion_probable", []))
    assert r.get("propuesta_comprobacion", {}).get("marco") == "fastapi"
    assert r.get("propuesta_comprobacion", {}).get("motor_produccion") == "postgresql"
    assert any("env_file" in t for t in r["trampas"])
    assert "app" in str(r["pruebas"].get("cobertura_fuente"))


def test_sin_lo_de_interfaz(tmp_path):
    _proyecto(tmp_path)
    correr("reconocer.py", tmp_path, "--salida", tmp_path / "r.json")
    r = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert "interfaz" not in r and "propuesta_adaptador" not in r
