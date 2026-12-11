import pytest
from tienda import precio, categoria, normalizar


def test_b01_literal():
    assert precio(100, 10) == 90.0


def test_b02_raises_concreto():
    with pytest.raises(ValueError, match="negativo"):
        precio(-1, 0)


def test_b03_varias_fronteras():
    assert [categoria(e) for e in (17, 18, 64, 65)] == ["menor", "adulto", "adulto", "mayor"]


def test_b04_idempotencia_con_literal():
    assert normalizar("ab cd 12") == "ABCD-12"
    assert normalizar(normalizar("ab cd 12")) == normalizar("ab cd 12")


def verifica_precio(valor, esperado):
    assert valor == esperado


def test_b05_ayudante_con_assert_real():
    verifica_precio(precio(50, 0), 50.0)
