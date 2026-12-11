from app import estado

def test_a_1():
    estado.visto.add(1)

def test_b_1():
    assert 1 in estado.visto
