from modl import bien


def test_vacia():
    bien(10)


def test_generica():
    import pytest
    with pytest.raises(Exception):
        bien(None)
