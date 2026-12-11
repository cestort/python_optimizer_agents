import random, pytest
from m import r

@pytest.fixture
def dato():
    return random.random()

def test_a():
    assert r() < 2

def test_b(dato):
    assert r(dato) < 3
