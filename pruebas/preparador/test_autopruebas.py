"""Cada herramienta nueva prueba su instrumento: --autoprueba sale 0 y --help sale 0."""
import pytest

from conftest import correr

NUEVAS = ["corte_red.py", "comprobar_servicios.py", "linea_base.py", "rutas_fastapi.py", "comprobar_adaptador.py"]


@pytest.mark.parametrize("herramienta", NUEVAS)
def test_autoprueba(herramienta):
    codigo, salida = correr(herramienta, "--autoprueba")
    assert codigo == 0, salida[-1500:]
    assert "BIEN" in salida


@pytest.mark.parametrize("herramienta", NUEVAS + ["pruebas_proyecto.py", "reconocer.py"])
def test_ayuda(herramienta):
    codigo, salida = correr(herramienta, "--help")
    assert codigo == 0, salida[-500:]


@pytest.mark.parametrize("herramienta", ["comprobar_servicios.py", "linea_base.py", "rutas_fastapi.py",
                                         "comprobar_adaptador.py"])
def test_sin_argumentos_es_uso_incorrecto(herramienta):
    codigo, _ = correr(herramienta)
    assert codigo == 2
