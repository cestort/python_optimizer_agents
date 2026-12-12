from fastapi import FastAPI
from pydantic import BaseModel

api = FastAPI()


class UsuarioBase(BaseModel):
    nombre: str
    hashed_password: str  # salta: modelo-de-respuesta-con-campo-sensible


class UsuarioCompleto(UsuarioBase):
    email: str


class UsuarioPublico(BaseModel):
    nombre: str
    email: str


class Token(BaseModel):
    access_token: str
    token_type: str


class ClaveApi(BaseModel):
    nombre: str
    secreto: str  # salta: modelo-de-respuesta-con-campo-sensible


@api.get("/usuarios/{uid}", response_model=UsuarioCompleto)  # salta: respuesta-con-campo-sensible
def ver_usuario(uid: int):
    return {}


@api.get("/publico/{uid}", response_model=UsuarioPublico)
def ver_publico(uid: int):
    return {}


@api.post("/login", response_model=Token)
def entrar():
    return {}


@api.get("/claves")  # salta: respuesta-con-campo-sensible
def claves() -> list[ClaveApi]:
    return []
