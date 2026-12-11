import cfg, pytest
@pytest.fixture(scope="session", autouse=True)
def cambia():
    cfg.settings.DATABASE_URL = "postgresql://u:p@127.0.0.1:5432/real"
    yield
