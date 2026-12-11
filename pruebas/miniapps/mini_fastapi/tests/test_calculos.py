"""Pruebas existentes (incompletas a propósito): categoria_edad solo cubre «adulto»."""
import pytest

from mini_fastapi.calculos import categoria_edad, precio_final


def test_precio_con_descuento():
    assert precio_final(100.0, 10) == 90.0


def test_precio_negativo_falla():
    with pytest.raises(ValueError, match="negativo"):
        precio_final(-1.0, 0)


def test_adulto():
    assert categoria_edad(30) == "adulto"
