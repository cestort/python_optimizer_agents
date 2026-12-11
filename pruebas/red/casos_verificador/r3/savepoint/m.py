import threading
from sqlalchemy import String, text, update
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Usuario(Base):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(50))
    puntos: Mapped[int] = mapped_column(default=0)


def con_text(s, uid):
    s.execute(text("UPDATE usuarios SET puntos = :p WHERE id = :i"), {"p": 10, "i": uid})
    s.commit()
    return True


def con_driver_sql(s, uid):
    conn = s.connection()
    conn.exec_driver_sql("UPDATE usuarios SET puntos = ? WHERE id = ?", (20, uid))
    s.commit()
    return True


def con_bulk(s, uid):
    s.bulk_update_mappings(Usuario, [{"id": uid, "puntos": 30}])
    s.commit()
    return True


def con_hilo(engine, uid):
    def trabajo():
        with engine.begin() as c:
            c.execute(text("UPDATE usuarios SET puntos = 40 WHERE id = :i"), {"i": uid})
    h = threading.Thread(target=trabajo)
    h.start()
    h.join()
    return True


def con_commit(s):
    s.add(Usuario(nombre="persistente"))
    s.commit()
    return True


def con_cte(s, uid):
    s.execute(text("WITH x AS (SELECT 50 AS v) UPDATE usuarios SET puntos = (SELECT v FROM x) WHERE id = :i"), {"i": uid})
    s.commit()
    return True


def con_comentario(s, uid):
    s.execute(text("/* auditoria */ UPDATE usuarios SET puntos = 60 WHERE id = :i"), {"i": uid})
    s.commit()
    return True


def con_savepoint(s):
    s.add(Usuario(nombre="fuera"))
    s.flush()
    sp = s.begin_nested()
    s.add(Usuario(nombre="dentro"))
    s.flush()
    sp.rollback()
    s.commit()
    return True


def con_pragma(s):
    s.execute(text("PRAGMA user_version = 3"))
    return True


def solo_select(s):
    return s.execute(text("SELECT nombre FROM usuarios ORDER BY id")).scalars().all()
