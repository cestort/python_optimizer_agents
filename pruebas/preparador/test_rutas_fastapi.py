"""rutas_fastapi.py sobre una app con routers anidados, prefijos y autenticación puesta en el include_router."""
import json

from conftest import correr

APP = '''
from typing import Annotated
from fastapi import APIRouter, Depends, FastAPI
from fastapi.security import OAuth2PasswordBearer
esquema = OAuth2PasswordBearer(tokenUrl="/t")
def usuario(t: Annotated[str, Depends(esquema)]): return t
publico = APIRouter()
@publico.get("/salud")
def salud(): return True
privado = APIRouter()
@privado.get("/cosas/{cosa_id}")
def cosa(cosa_id: int): return {"id": cosa_id}
@privado.delete("/cosas/{cosa_id}")
def borrar(cosa_id: int): return {}
api = APIRouter()
api.include_router(publico, prefix="/pub")
api.include_router(privado, prefix="/priv", dependencies=[Depends(usuario)])
app = FastAPI()
app.include_router(api, prefix="/api/v1")
'''


def test_routers_anidados_y_autenticacion_del_include(tmp_path):
    (tmp_path / "miapi.py").write_text(APP, encoding="utf-8")
    (tmp_path / "parametros.json").write_text('{"cosa_id": 5}', encoding="utf-8")
    (tmp_path / "sesiones.json").write_text('{"principal": "anonimo", "modos": {"anonimo": []}}', encoding="utf-8")
    codigo, salida = correr("rutas_fastapi.py", "--app", "miapi:app", "--carpeta", tmp_path, "--sondear", cwd=tmp_path)
    assert codigo == 0, salida
    filas = {(tuple(f["metodos"]), f["ruta"]): f
             for f in json.loads((tmp_path / "urls_proyecto.json").read_text(encoding="utf-8"))}
    assert (("GET",), "/api/v1/pub/salud") in filas, list(filas)
    assert filas[(("GET",), "/api/v1/priv/cosas/{cosa_id}")]["autenticacion"], "no ve la autenticación del include"
    assert not filas[(("GET",), "/api/v1/pub/salud")].get("autenticacion")
    assert (("DELETE",), "/api/v1/priv/cosas/{cosa_id}") in filas
    sondeo = {x["ruta"]: x["estado"] for x in json.loads((tmp_path / "sondeo.json").read_text(encoding="utf-8"))}
    assert {k: v for k, v in sondeo.items() if k.startswith("/api")} == {"/api/v1/pub/salud": 200,
                                                                          "/api/v1/priv/cosas/5": 401}, sondeo
    excl = json.loads((tmp_path / "rutas_excluidas_propuestas.json").read_text(encoding="utf-8"))
    assert "DELETE /api/v1/priv/cosas/{cosa_id}" in excl


def test_parametro_sin_valor_es_sin_medir(tmp_path):
    (tmp_path / "miapi.py").write_text(APP, encoding="utf-8")
    codigo, salida = correr("rutas_fastapi.py", "--app", "miapi:app", "--carpeta", tmp_path, "--sondear", cwd=tmp_path)
    assert codigo == 3 and "cosa_id" in salida, salida


def test_app_que_no_carga_es_4(tmp_path):
    (tmp_path / "rota.py").write_text("raise ImportError('x')\n", encoding="utf-8")
    codigo, _ = correr("rutas_fastapi.py", "--app", "rota:app", "--carpeta", tmp_path, cwd=tmp_path)
    assert codigo == 4
