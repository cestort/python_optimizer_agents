"""App FastAPI de verificación: routers anidados, prefijos, mount, websockets, autenticación variada y APIRoute propia."""
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request, Security, WebSocket
from fastapi.routing import APIRoute
from fastapi.security import APIKeyHeader, HTTPBearer, OAuth2PasswordBearer
from fastapi.staticfiles import StaticFiles
from starlette.routing import Host, Route, Router
from starlette.responses import PlainTextResponse

oauth = OAuth2PasswordBearer(tokenUrl="/token")
clave = APIKeyHeader(name="X-Clave")
portador = HTTPBearer()


def usuario(token: Annotated[str, Depends(oauth)]):
    return token


def admin(u: Annotated[str, Depends(usuario)]):
    return u


def clave_manual(x_api_key: Annotated[str | None, Header()] = None):
    """Autenticación hecha a mano, sin esquema de seguridad de FastAPI (patrón muy común)."""
    if x_api_key != "s":
        raise HTTPException(401)


def cookie_manual(request: Request):
    if "sesion" not in request.cookies:
        raise HTTPException(401)


class RutaMedida(APIRoute):
    pass


app = FastAPI(dependencies=[])

# 1. router anidado: nivel1 incluye nivel2, que incluye nivel3; deps en el include intermedio
n3 = APIRouter()


@n3.get("/hoja/{hoja_id}")
def hoja(hoja_id: int):
    return {"h": hoja_id}


n2 = APIRouter()


@n2.get("/medio")
def medio():
    return {}


n2.include_router(n3, prefix="/n3", dependencies=[Depends(admin)])
n1 = APIRouter(prefix="/n1")


@n1.get("/arriba")
def arriba():
    return {}


n1.include_router(n2, prefix="/n2")
app.include_router(n1, prefix="/api")

# 2. router con dependencia de seguridad a nivel de APIRouter(dependencies=...)
protegido = APIRouter(dependencies=[Security(clave)])


@protegido.get("/con_clave")
def con_clave():
    return {}


app.include_router(protegido, prefix="/p")

# 3. HTTPBearer directo, autenticación manual por cabecera y por cookie
@app.get("/bearer")
def bearer(c=Depends(portador)):
    return {}


@app.get("/manual_cabecera", dependencies=[Depends(clave_manual)])
def manual_cabecera():
    return {}


@app.get("/manual_cookie", dependencies=[Depends(cookie_manual)])
def manual_cookie():
    return {}


# 4. APIRoute propia
especial = APIRouter(route_class=RutaMedida)


@especial.get("/medida/{x}")
def medida(x: str, u=Depends(usuario)):
    return {}


app.include_router(especial)

# 5. websockets (en la app y en un router con prefijo)
@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()


wsr = APIRouter()


@wsr.websocket("/canal/{sala}")
async def canal(websocket: WebSocket, sala: str):
    await websocket.accept()


app.include_router(wsr, prefix="/tiempo_real")

# 6. montadas: una sub-app FastAPI, un Router de Starlette y estáticos
sub = FastAPI()


@sub.get("/sub_ruta")
def sub_ruta(u=Depends(usuario)):
    return {}


app.mount("/v2", sub)
app.mount("/plano", Router(routes=[Route("/texto", lambda r: PlainTextResponse("x"))]))
(Path(__file__).parent / "estaticos").mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "estaticos")), name="static")

# 7. Host (enrutado por nombre de host)
app.router.routes.append(Host("api.ejemplo.local", app=Router(routes=[Route("/h", lambda r: PlainTextResponse("h"))])))

# 8. ruta añadida a mano con add_api_route y otra fuera del esquema
app.add_api_route("/a_mano", lambda: {}, methods=["GET", "POST"])


@app.get("/oculta", include_in_schema=False)
def oculta():
    return {}


ESPERADAS = {
    "/api/n1/arriba": None, "/api/n1/n2/medio": None, "/api/n1/n2/n3/hoja/{hoja_id}": "oauth",
    "/p/con_clave": "apikey", "/bearer": "bearer", "/manual_cabecera": "manual", "/manual_cookie": "manual",
    "/medida/{x}": "oauth", "/ws": None, "/tiempo_real/canal/{sala}": None, "/v2/sub_ruta": "oauth",
    "/plano/texto": None, "/static/{path}": None, "/h (Host api.ejemplo.local)": None, "/a_mano": None,
    "/oculta": None, "/docs": None, "/openapi.json": None, "/redoc": None, "/docs/oauth2-redirect": None,
}
