import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
import m


@pytest.fixture
def s(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path}/b.db")
    m.Base.metadata.create_all(e)
    with Session(e) as ses:
        yield ses


def test_savepoint(s):
    assert m.con_savepoint(s)
    print("FILAS", s.execute(text("SELECT nombre FROM usuarios")).scalars().all())


def test_pragma(s):
    assert m.con_pragma(s)


def test_select(s):
    assert m.solo_select(s) == []
