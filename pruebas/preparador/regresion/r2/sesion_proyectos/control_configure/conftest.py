import cfg
def pytest_configure(config):
    cfg.settings.DATABASE_URL = "postgresql://u:p@127.0.0.1:5432/real"
