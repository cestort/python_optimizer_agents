from modc import bien, floja, bucle


def test_bien():
    assert [bien(x) for x in (9, 10, 100, 101)] == ["bajo", "medio", "medio", "alto"]


def test_floja():
    assert floja(5) is not None
    assert floja(500) in ("bajo", "medio", "alto")


def test_bucle():
    assert bucle(3) == 3
