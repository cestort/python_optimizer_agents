from app import estado

def test_a_2():
    estado.visto.add(2)

def test_b_2():
    assert 2 in estado.visto
