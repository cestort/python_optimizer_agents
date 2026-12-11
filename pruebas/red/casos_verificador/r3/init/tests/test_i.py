from modi import Trivial, ConIf, ConLlamada


def test_trivial():
    assert Trivial().lineas == []


def test_conif():
    assert ConIf().tope == 10


def test_conif_tope():
    assert ConIf(5).tope == 5


def test_llamada():
    assert ConLlamada(" ana ").nombre == "ana"
