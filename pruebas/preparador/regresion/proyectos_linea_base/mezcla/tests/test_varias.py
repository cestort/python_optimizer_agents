import random, time
import pytest
from app.calc import doble

def test_estable():
    assert doble(2) == 4

def test_falla_siempre():
    assert doble(2) == 5

def test_intermitente_reloj():
    r = random.Random(time.time_ns())
    assert r.random() < 0.5

def test_intermitente_random_global():
    assert random.random() < 0.5

def test_saltada():
    pytest.skip('a propósito')

@pytest.mark.xfail(reason='a propósito')
def test_xfail():
    assert False
