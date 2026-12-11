import asyncio
import pytest
from paq import m


def test_borde():
    assert m.borde(9) == "bajo"
    assert m.borde(10) == "alto"


def test_tipos():
    assert sorted(m.lista()) == [1, 2, 3]
    assert list(m.secuencia()) == [1, 2]
    assert m.verdad()
    assert m.entero() == 1
    assert m.dicc()["a"] == 1


def test_falla():
    with pytest.raises(ValueError):
        m.falla(3)


def test_externa():
    assert m.externa(2) >= 0


def test_cuenta():
    l = [1, 2]
    assert m.cuenta(l) >= 2


def test_objetos():
    assert m.punto().x >= 1
    assert list(m.iterador())
    assert m.contador()
    assert m.midict()


def test_gen():
    assert list(m.gen())


def test_clase():
    assert m.Clase.cm()
    assert m.Clase.sm(1)


def test_asin():
    assert asyncio.run(m.asin(2)) >= 0


def test_normalizacion():
    assert m.manana()
    assert m.ident()
    assert m.dado()
    assert m.hashear("clave")
