import sqlite3

import pytest
from fastapi.testclient import TestClient

from mini_fastapi.principal import app, obtener_db, preparar_tabla


@pytest.fixture
def cliente(tmp_path):
    ruta = str(tmp_path / "tienda.db")

    def db_prueba():
        conexion = sqlite3.connect(ruta, check_same_thread=False)
        conexion.row_factory = sqlite3.Row
        preparar_tabla(conexion)
        try:
            yield conexion
            conexion.commit()
        finally:
            conexion.close()

    app.dependency_overrides[obtener_db] = db_prueba
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
