from app import estado

def test_a_3():
    estado.visto.add(3)

def test_b_3():
    assert 3 in estado.visto
