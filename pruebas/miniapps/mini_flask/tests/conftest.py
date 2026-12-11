import pytest

from mini_flask import create_app


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "BASE": str(tmp_path / "tienda.db")})


@pytest.fixture
def cliente(app):
    return app.test_client()
