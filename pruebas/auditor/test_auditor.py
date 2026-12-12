"""Cada herramienta del auditor prueba su instrumento (--autoprueba 0, --help 0, sin argumentos 2), y la skill no
lleva dentro reglas de terceros ni copias del corte de red distintas."""
import json
import os
import re

import pytest

from conftest import HERRAMIENTAS, SKILL, correr

HERR = ["escanear.py", "ajustes.py", "por_defecto.py", "inventario_riesgo.py", "juntar.py", "en_marcha.py"]


@pytest.mark.parametrize("herramienta", ["ajustes.py", "por_defecto.py", "inventario_riesgo.py", "juntar.py",
                                         "generar_reglas.py"])
def test_autoprueba(herramienta):
    codigo, salida = correr(herramienta, "--autoprueba")
    assert codigo == 0 and "BIEN" in salida, salida[-2000:]


def test_autoprueba_escanear():
    """Necesita el osv-scanner descargado: sin PYTHON_OPTIMIZER_RECURSOS sale «saltada» (no cuenta como pasada)."""
    recursos = os.environ.get("PYTHON_OPTIMIZER_RECURSOS")
    if not recursos:
        pytest.skip("sin PYTHON_OPTIMIZER_RECURSOS (descargar_recursos.py del preparador): NO COMPROBADO")
    codigo, salida = correr("escanear.py", "--autoprueba", "--recursos", recursos)
    assert codigo == 0 and "BIEN" in salida, salida[-3000:]


@pytest.mark.parametrize("herramienta", HERR)
def test_ayuda(herramienta):
    codigo, salida = correr(herramienta, "--help")
    assert codigo == 0, salida[-500:]


@pytest.mark.parametrize("herramienta", HERR)
def test_sin_argumentos_es_uso_incorrecto(herramienta):
    codigo, _ = correr(herramienta)
    assert codigo == 2


def test_cada_regla_propia_tiene_casos_que_saltan_y_que_no():
    reglas = sorted((SKILL / "reglas").glob("*.yaml"))
    assert reglas
    for r in reglas:
        pruebas = [p for p in r.parent.glob(r.stem + ".*") if p.suffix != ".yaml"]
        assert len(pruebas) == 1, f"{r.name}: sin fichero de prueba"
        texto = pruebas[0].read_text(encoding="utf-8")
        assert re.search(r"ruleid:\s*" + re.escape(r.stem) + r"\b", texto), f"{r.name}: sin # ruleid:"
        assert re.search(r"\bok:\s*" + re.escape(r.stem) + r"\b", texto) or r.stem.endswith("-django"), \
            f"{r.name}: sin # ok:"
        assert "todoruleid" not in texto and "todook" not in texto


def test_sin_reglas_de_terceros_dentro_de_la_skill():
    """Las de terceros (Semgrep Rules License, AGPL) se descargan a otra carpeta; aquí solo las propias."""
    for f in SKILL.rglob("*"):
        if f.is_file() and f.suffix in (".yaml", ".yml", ".txt", "") and f.name != "LICENSE":
            texto = f.read_text(encoding="utf-8", errors="replace")
            assert "Semgrep Rules License" not in texto or f.name == "SKILL.md", f
            assert "GNU AFFERO" not in texto, f
    assert not (SKILL / "LICENSE").exists()


def test_configuracion_se_lee_con_bom_y_es_una_lista():
    texto = (SKILL / "configuracion.json").read_bytes().decode("utf-8-sig")
    assert isinstance(json.loads(texto)["conjuntos_terceros"], list)


def test_ningun_fichero_con_crlf_ni_pycache():
    for f in SKILL.rglob("*"):
        assert "__pycache__" not in f.parts, f
        if f.is_file():
            assert b"\r\n" not in f.read_bytes(), f


def test_las_reglas_de_la_tabla_estan_al_dia():
    codigo, salida = correr("generar_reglas.py", "--comprobar")
    assert codigo == 0, salida[-1000:]
