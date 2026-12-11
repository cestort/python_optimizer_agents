import m
VISTOS = []


def test_unicidad_dentro():
    a, b = m.dos_tokens()
    assert a != b


def test_a():
    VISTOS.append(m.token_secrets())


def test_b():
    t = m.token_secrets()
    assert t not in VISTOS


def test_otros():
    m.token_sysrandom(); m.token_importado(); m.token_ssl()
