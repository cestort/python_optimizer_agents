"""Regresión de la reverificación (ronda 3) en el preparador: un nombre de contenedor protegido que no puede ser un
nombre de Docker (un carácter invisible, un NUL de un fichero UTF-16 sin BOM) da 3 con el motivo; antes daba una lista
que no protegía nada sin avisar. Falla con el código de antes y pasa con el de ahora."""
import importlib
import sys

import pytest

from conftest import HERRAMIENTAS

PROD = "pg_produccion_ficticio"
CFG = {"DATABASE_URL": "postgresql://u:p@127.0.0.1:5432/app"}


@pytest.fixture()
def cs(monkeypatch):
    monkeypatch.syspath_prepend(str(HERRAMIENTAS))
    monkeypatch.delenv("CONTENEDORES_PROTEGIDOS", raising=False)
    sys.modules.pop("comprobar_servicios", None)
    yield importlib.import_module("comprobar_servicios")
    sys.modules.pop("comprobar_servicios", None)


@pytest.mark.parametrize("contenido", [
    "pg_produccion_*​\n".encode("utf-8"),                # espacio de ancho cero al final
    "​pg_produccion_*\n".encode("utf-8"),                # y al principio
    "pg_produccion_*\n".encode("utf-16-le"),                  # UTF-16 sin BOM: un NUL tras cada letra
    b"pg_produccion\x00_*\n",                                 # NUL suelto
    "pg_producción_*\n".encode("utf-8"),                      # una letra que Docker no admite
], ids=["ancho_cero_final", "ancho_cero_inicio", "utf16_sin_bom", "nul", "no_ascii"])
def test_nombre_protegido_no_valido_da_3(cs, monkeypatch, tmp_path, contenido):
    f = tmp_path / "protegidos.txt"
    f.write_bytes(contenido)
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS_FICHERO", str(f))
    _, error = cs.contenedores_protegidos()
    assert error and "no son nombres de Docker" in error, error
    r = cs.evaluar("generico", CFG, [f"127.0.0.1:5432={PROD}"], [], "postgresql", cont={5432: PROD}, oidos={5432})
    assert r["codigo"] == 3, r


def test_nombre_protegido_no_valido_en_la_variable_da_3(cs, monkeypatch, tmp_path):
    vacio = tmp_path / "vacio.txt"
    vacio.write_text("", encoding="utf-8")
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS_FICHERO", str(vacio))
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS", "pg_produccion_*,redis​_*")
    assert cs.contenedores_protegidos()[1]


@pytest.mark.parametrize("patron", ["pg_produccion_*", "redis-cache.1", "app_[0-9]*", "?ase", "db_[!x]*"])
def test_nombres_y_comodines_validos_se_aceptan(cs, monkeypatch, tmp_path, patron):
    f = tmp_path / "protegidos.txt"
    f.write_text(f"# comentario\n{patron}  # nota\n", encoding="utf-8")
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS_FICHERO", str(f))
    assert cs.contenedores_protegidos() == ([patron], None)
