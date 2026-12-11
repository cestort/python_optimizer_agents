"""Pruebas existentes de rutas: /precio y /pedidos. Sin pruebas: /edad, /sorteo, /pagina, /salud."""


def test_precio_ruta(cliente):
    r = cliente.get("/precio", params={"precio": 50, "descuento": 20})
    assert r.status_code == 200
    assert r.json() == {"precio_final": 40.0}


def test_precio_ruta_sin_parametro(cliente):
    assert cliente.get("/precio").status_code == 422


def test_crear_y_listar_pedidos(cliente):
    r = cliente.post("/pedidos", json={"cliente": "ana", "importe": 200, "descuento": 50})
    assert r.status_code == 201
    assert r.json()["total"] == 100.0
    lista = cliente.get("/pedidos").json()["pedidos"]
    assert [p["cliente"] for p in lista] == ["ana"]
