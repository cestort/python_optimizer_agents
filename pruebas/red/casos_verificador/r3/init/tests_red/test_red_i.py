from modi import ConIf


def test_conif_cero():
    """Cae si cambia el trato de tope=0."""
    assert ConIf(0).tope == 0
