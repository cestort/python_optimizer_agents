from modl import bien


def test_bien():
    assert [bien(x) for x in (9, 10, 100, 101)] == ["bajo", "medio", "medio", "alto"]
