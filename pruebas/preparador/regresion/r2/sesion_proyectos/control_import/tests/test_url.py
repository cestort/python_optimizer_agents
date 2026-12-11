import cfg
from pathlib import Path
def test_ve_la_url():
    Path(__file__).resolve().parent.parent.joinpath("visto.txt").write_text(cfg.settings.DATABASE_URL)
