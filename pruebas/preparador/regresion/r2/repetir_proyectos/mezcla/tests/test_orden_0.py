from app import estado

def test_a_0():
    estado.visto.add(0)

def test_b_0():
    assert 0 in estado.visto
