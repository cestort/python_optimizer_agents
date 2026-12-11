from sqlalchemy import String, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Usuario(Base):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(50))
    activo: Mapped[bool] = mapped_column(default=True)


def crear(session, nombre):
    u = Usuario(nombre=nombre.upper())
    session.add(u)
    session.commit()
    return u


def desactivar(session, uid):
    u = session.get(Usuario, uid)
    u.activo = False
    session.commit()
    return True
