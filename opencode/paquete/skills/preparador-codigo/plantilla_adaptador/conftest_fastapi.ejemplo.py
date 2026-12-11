"""Cómo se preparan las pruebas de una app FastAPI para que sean fiables (P5 del diseño). Plantilla de referencia del
preparador: NO se copia al proyecto (el repositorio no se toca); sirve a la red de pruebas cuando añade pruebas en su
copia, y al preparador para leer el conftest del proyecto y decir qué le falta.

Cuatro reglas:
1. `with TestClient(app) as cliente:`. Sin `with`, el ciclo de vida (lifespan: crear tablas, abrir clientes) no se
   ejecuta y las pruebas ven otra app que la de producción.
   Asíncrono: `async with LifespanManager(app): async with AsyncClient(transport=ASGITransport(app=app), …)`, porque
   ASGITransport tampoco ejecuta el lifespan.
2. `app.dependency_overrides[get_db] = …` para la base de PRUEBA, y `app.dependency_overrides.clear()` al terminar.
   Sin el clear(), una sustitución se queda para las pruebas siguientes y el resultado depende del orden (la línea
   base lo marcaría «inestable»).
3. Una transacción por prueba que se deshace al acabar, sobre una base de prueba DEL MISMO MOTOR que producción:
   en SQLAlchemy 2, `Session(bind=conexion, join_transaction_mode="create_savepoint")`; así un commit dentro de la
   vista no se escapa.
4. Sustituir la autenticación (dependency_overrides[get_current_user]) solo en las pruebas que no prueban la
   autenticación, y tener otras que pidan sin token (401) y con un usuario sin permiso (403) sin sustituir nada.
Y: pytest-asyncio en modo estricto, o anyio con @pytest.mark.anyio, pero no los dos.

Los nombres (app.main, app.api.deps.get_db, app.core.config.settings) son los de full-stack-fastapi-template; cámbialos.
"""
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlmodel import Session

from app.api.deps import get_db                    # la dependencia que da la sesión de base
from app.core.config import settings               # DATABASE_URL de PRUEBA (entorno_pruebas.sh): compruébala antes
from app.main import app

motor = create_engine(str(settings.DATABASE_URL))   # base de pruebas del mismo motor, con las migraciones aplicadas


@pytest.fixture()
def sesion() -> Generator[Session]:
    """Una transacción por prueba: todo lo que haga la prueba (y la vista, aunque haga commit) se deshace."""
    with motor.connect() as conexion:
        transaccion = conexion.begin()
        s = Session(bind=conexion, join_transaction_mode="create_savepoint")
        try:
            yield s
        finally:
            s.close()
            transaccion.rollback()


@pytest.fixture()
def cliente(sesion: Session) -> Generator[TestClient]:
    app.dependency_overrides[get_db] = lambda: sesion
    try:
        with TestClient(app) as c:                   # con `with`: se ejecuta el lifespan
            yield c
    finally:
        app.dependency_overrides.clear()              # que no quede para la prueba siguiente
