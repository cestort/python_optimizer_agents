import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
import m


@pytest.fixture
def s():
    e = create_engine("sqlite://")
    m.Base.metadata.create_all(e)
    with Session(e) as ses:
        yield ses


def test_crear(s):
    u = m.crear(s, "ana")
    assert u.id >= 1


def test_desactivar(s):
    u = m.crear(s, "luis")
    assert m.desactivar(s, u.id)
