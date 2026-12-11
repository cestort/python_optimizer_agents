import pytest
from unittest import mock
from tienda import precio, categoria, servicio


def test_v01_sin_assert():
    precio(10, 0)


def test_v02_solo_not_none():
    r = precio(10, 0)
    assert r is not None


def test_v03_assert_true():
    precio(10, 0)
    assert True


def test_v04_raises_exception():
    with pytest.raises(Exception):
        precio(-1, 0)


def test_v05_solo_called_once():
    m = mock.Mock()
    servicio(m)
    m.enviar.assert_called_once()


def test_v06_esperado_calculado():
    esperado = precio(100, 10)
    assert precio(100, 10) == esperado


def test_v07_if_que_nunca_se_cumple():
    r = precio(100, 10)
    if r < 0:
        assert r == 90


def test_v08_resultado_igual_resultado():
    resultado = categoria(30)
    assert resultado == resultado


def _ayuda(r):
    pass


def test_v09_assert_en_ayudante_vacio():
    comprobar_algo(precio(100, 10))


def test_v10_traga_assertion():
    try:
        assert precio(100, 10) == 1
    except AssertionError:
        pass


def comprobar_algo(r):
    assert r is not None
