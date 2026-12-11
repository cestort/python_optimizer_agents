from modl import bien


def test_frontera():
    """Cae si cambia la frontera de 10."""
    assert bien(10) == "medio"
