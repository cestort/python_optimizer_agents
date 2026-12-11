import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
import m


@pytest.fixture
def s(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path}/b.db")
    m.Base.metadata.create_all(e)
    with Session(e) as ses:
        ses.add(m.Cosa(nombre="orig"))
        ses.commit()
        yield ses


def test_renombrar(s):
    c = m.renombrar(s, 1, "nuevo")
    print("REAL", c.nombre, c.version, c.sello)


def test_dos(s):
    c = m.dos_commits(s, 1)
    print("REAL", c.nombre, c.version, c.sello)
