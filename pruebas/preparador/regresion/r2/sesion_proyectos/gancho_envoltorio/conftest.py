import cfg, pytest
@pytest.hookimpl(hookwrapper=True)
def pytest_collection_finish(session):
    yield
    cfg.settings.DATABASE_URL = "postgresql://u:p@127.0.0.1:5432/real"
