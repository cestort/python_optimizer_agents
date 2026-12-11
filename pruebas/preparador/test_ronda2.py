"""Regresión de la verificación final del paquete integrado (ronda 2) en el preparador. B3: un fichero de contenedores
protegidos con BOM, CRLF o espacios no puede perder ningún nombre. Y los 73 casos de ataque de comprobar_servicios de
las verificaciones del preparador, portados a una máquina simulada (antes no estaban en el repositorio)."""
import importlib
import os
import subprocess
import sys

import pytest

from conftest import HERRAMIENTAS

PROD = "pg_produccion_ficticio"
CFG = {"DATABASE_URL": "postgresql://u:p@127.0.0.1:5432/app"}
ATAQUES = __import__("pathlib").Path(__file__).resolve().parent / "regresion" / "ataques"


@pytest.fixture()
def cs(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(HERRAMIENTAS))
    monkeypatch.delenv("CONTENEDORES_PROTEGIDOS", raising=False)
    sys.modules.pop("comprobar_servicios", None)
    yield importlib.import_module("comprobar_servicios")
    sys.modules.pop("comprobar_servicios", None)


@pytest.mark.parametrize("contenido", [
    b"\xef\xbb\xbfpg_produccion_*\r\n",                       # BOM de PowerShell 5.1 / Bloc de notas, y CRLF
    b"\xef\xbb\xbfpg_produccion_*\n",
    b"  \tpg_produccion_*\t \r\n",                             # espacios y tabuladores
    b"otro_*\r\npg_produccion_*\r\n",                          # CRLF en todas las líneas
], ids=["bom_crlf", "bom", "espacios", "crlf"])
def test_b3_fichero_de_protegidos_con_bom_crlf_o_espacios(cs, monkeypatch, tmp_path, contenido):
    f = tmp_path / "protegidos.txt"
    f.write_bytes(contenido)
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS_FICHERO", str(f))
    assert "pg_produccion_*" in cs.contenedores_protegidos()[0]
    r = cs.evaluar("generico", CFG, [f"127.0.0.1:5432={PROD}"], [], "postgresql", cont={5432: PROD}, oidos={5432})
    assert r["codigo"] == 1, r["hallazgos"]


def test_b3_variable_con_bom_y_espacios(cs, monkeypatch, tmp_path):
    vacio = tmp_path / "vacio.txt"
    vacio.write_text("", encoding="utf-8")
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS_FICHERO", str(vacio))
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS", "﻿ pg_produccion_* ,\r redis_*\r")
    assert cs.contenedores_protegidos()[0] == ["pg_produccion_*", "redis_*"]


def test_b3_entorno_con_bom(cs, monkeypatch, tmp_path):
    """El fichero --entorno escrito con BOM y la primera línea comentada: con el BOM delante, el código de antes no veía
    el «#» y cargaba la variable del comentario (una base de producción que alguien dejó comentada). Ronda 3: la
    versión anterior de esta prueba (una línea «export A=b» con BOM) también pasaba con el código de antes."""
    f = tmp_path / "entorno.sh"
    f.write_bytes(b"\xef\xbb\xbf# DATABASE_URL_RONDA2=postgresql://u:p@127.0.0.1:5432/produccion\r\n"
                  b"export OTRA_RONDA2=sqlite://\r\n")
    for k in ("DATABASE_URL_RONDA2", "OTRA_RONDA2"):
        monkeypatch.delenv(k, raising=False)
    puestas = cs.cargar_entorno(str(f))
    assert puestas == {"OTRA_RONDA2": "sqlite://"}, puestas
    assert "DATABASE_URL_RONDA2" not in os.environ
    for k in ("DATABASE_URL_RONDA2", "OTRA_RONDA2"):
        monkeypatch.delenv(k, raising=False)


@pytest.mark.parametrize("guion, minimo", [("casos_servicios_verif.py", 39), ("ataques_servicios.py", 33)])
def test_casos_de_ataque_en_maquina_simulada(tmp_path, guion, minimo):
    """Los casos de las verificaciones independientes del preparador (40 + 33; los 25 de la segunda ronda están dentro
    de los 33), sobre una máquina simulada: contenedores y puertos en escucha ficticios, ninguna conexión."""
    r = subprocess.run([sys.executable, str(ATAQUES / guion)], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=1800,
                       env={**os.environ, "CASOS_HERRAMIENTAS": str(HERRAMIENTAS), "CASOS_SALIDA": str(tmp_path),
                            "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    assert r.returncode == 0, r.stdout[-3000:]
    resumen = [l for l in r.stdout.splitlines() if l.startswith("RESUMEN")][-1]
    assert int(resumen.split()[1]) >= minimo, resumen
    assert "Cl4veSecreta99" not in r.stdout and "Zq9Secreto" not in r.stdout
