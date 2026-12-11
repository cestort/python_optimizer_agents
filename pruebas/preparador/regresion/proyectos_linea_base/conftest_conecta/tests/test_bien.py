def test_corte_antes_del_conftest():
    import conftest
    assert 'corte_red' in conftest.RESULTADO, conftest.RESULTADO
