import itertools
from sqlalchemy import String, event, DDL
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

_c = itertools.count(100)


class Base(DeclarativeBase):
    pass


class Cosa(Base):
    __tablename__ = "cosas"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(50))
    version: Mapped[int] = mapped_column(default=1, onupdate=lambda: next(_c))
    sello: Mapped[str] = mapped_column(String(20), default="inicial")


event.listen(Cosa.__table__, "after_create", DDL(
    "CREATE TRIGGER t_sello AFTER UPDATE OF nombre ON cosas BEGIN UPDATE cosas SET sello = 'TRIGGER:' || NEW.nombre WHERE id = NEW.id; END"))


def renombrar(s, cid, nombre):
    c = s.get(Cosa, cid)
    c.nombre = nombre
    s.commit()
    return c


def dos_commits(s, cid):
    c = s.get(Cosa, cid)
    c.nombre = "uno"
    s.commit()
    c.nombre = "dos"
    s.commit()
    return c
