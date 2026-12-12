"""Contrastes (ronda 1 de S2): una sesión del ORM y el cliente de pruebas se llaman «session» y «client», como un
cliente HTTP, pero este fichero no importa ninguna biblioteca HTTP: no hay SSRF. Ninguna línea debe salir."""
from fastapi import APIRouter
from sqlmodel import Session, select

router = APIRouter()


@router.delete("/cosas/{id}")
def borrar(id: int, session: Session):
    cosa = session.get(object, id)
    session.delete(cosa)
    session.commit()
    return {"ok": True}


@router.get("/buscar")
def buscar(q: str, session: Session):
    with Session(None) as s:
        return s.exec(select(object).where(q)).all()


def prueba_de_descarga(client, url):
    return client.get(url)
