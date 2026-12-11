import cfg, pytest
@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    cfg.settings.DATABASE_URL = "postgresql://u:p@127.0.0.1:5432/real"
