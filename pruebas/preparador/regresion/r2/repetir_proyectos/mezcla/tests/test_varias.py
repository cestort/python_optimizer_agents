import random, time

def test_estable():
    assert True

def test_intermitente_reloj():
    assert random.Random(time.time_ns()).random() < 0.5
