import time
from app import estado
import conftest

def test_a():
    estado.visto.add(1)

def test_b():
    if conftest.N[0] < 3:
        time.sleep(600)
    assert 1 in estado.visto

def test_c():
    assert True

def test_d():
    assert True
