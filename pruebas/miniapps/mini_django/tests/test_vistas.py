"""Pruebas existentes de vistas: /precio y /pedidos (con base). Sin pruebas: /edad, /sorteo, /pagina, /salud."""
import pytest


def test_precio_ruta(client):
    r = client.get("/precio", {"precio": 50, "descuento": 20})
    assert r.status_code == 200
    assert r.json() == {"precio_final": 40.0}


def test_precio_ruta_sin_parametro(client):
    assert client.get("/precio").status_code == 400


@pytest.mark.django_db
def test_crear_y_listar_pedidos(client):
    r = client.post("/pedidos", data={"cliente": "ana", "importe": 200, "descuento": 50},
                    content_type="application/json")
    assert r.status_code == 201
    assert r.json()["total"] == 100.0
    lista = client.get("/pedidos").json()["pedidos"]
    assert [p["cliente"] for p in lista] == ["ana"]
