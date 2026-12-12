"""Cada herramienta nueva prueba su instrumento: --autoprueba sale 0 y --help sale 0."""
import pytest

from conftest import correr

NUEVAS = ["corte_red.py", "comprobar_servicios.py", "linea_base.py", "rutas_fastapi.py", "comprobar_adaptador.py",
          "descargar_recursos.py", "linea_base_secretos.py",          # las dos últimas, de la fase 2 (S1)
          "inventario_rutas.py", "ficha_borrador.py", "comprobar_adaptador_seguridad.py", "detectar_zap.py"]  # S2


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
                                         "comprobar_adaptador.py", "descargar_recursos.py", "linea_base_secretos.py",
                                         "inventario_rutas.py", "ficha_borrador.py", "comprobar_adaptador_seguridad.py"])
def test_sin_argumentos_es_uso_incorrecto(herramienta):
    # sin PYTHON_OPTIMIZER_RECURSOS: con ella, descargar_recursos.py sin argumentos bajaría de verdad
    codigo, _ = correr(herramienta, env={"PYTHON_OPTIMIZER_RECURSOS": ""})
    assert codigo == 2
