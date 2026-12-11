import pytest
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import Session
import m


@pytest.fixture
def engine(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path}/b.db")
    m.Base.metadata.create_all(e)
    return e


def test_begin_explicito_tras_crear(engine):
    with Session(engine, autobegin=True) as s:
        m.crear(s, "ana")
        assert not s.in_transaction()


def test_cuenta_consultas(engine):
    sentencias = []
    event.listen(engine, "before_cursor_execute", lambda *a: sentencias.append(a[2]))
    with Session(engine) as s:
        m.crear(s, "ana")
        selects = [x for x in sentencias if x.lstrip().upper().startswith("SELECT")]
        assert selects == []


def test_sigue_expirado(engine):
    with Session(engine) as s:
        u = m.crear(s, "ana")
        assert "nombre" in inspect(u).expired_attributes


def test_sin_autobegin(engine):
    with Session(engine, autobegin=False) as s:
        s.begin()
        u = m.crear(s, "ana")
        s.begin()
        assert u.id == 1
