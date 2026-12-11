import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
import m


@pytest.fixture
def engine(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path}/b.db")
    m.Base.metadata.create_all(e)
    return e


@pytest.fixture
def s(engine):
    with Session(engine) as ses:
        u = m.Usuario(nombre="ana")
        ses.add(u)
        ses.commit()
        yield ses


def test_text(s):
    assert m.con_text(s, 1)


def test_driver(s):
    assert m.con_driver_sql(s, 1)


def test_bulk(s):
    assert m.con_bulk(s, 1)


def test_hilo(engine, s):
    assert m.con_hilo(engine, 1)


def test_commit(s):
    assert m.con_commit(s)


def test_cte(s):
    assert m.con_cte(s, 1)


def test_comentario(s):
    assert m.con_comentario(s, 1)
