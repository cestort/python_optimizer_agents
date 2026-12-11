"""Todas las rutas de una aplicación FastAPI (o Starlette), de `app.routes`, y opcionalmente sondeadas con el cliente de
pruebas en cada modo de sesión; propone rutas.json. Es la versión FastAPI de rutas_django.py y rutas_flask.py.

Uso, con el Python del entorno del proyecto, las variables del SERVIDOR de prueba cargadas (entorno.sh) y el directorio
desde el que la app lee sus ficheros relativos:
  python rutas_fastapi.py --app app.main:app --carpeta <carpeta de trabajo> [--sondear] [--modos m1,m2]
                          [--override modulo:dependencia=modulo:sustituto] [--tope-pagina 30] [--tope-global 900]
  python rutas_fastapi.py --autoprueba

Saca de cada ruta: métodos, ruta, nombre, función (módulo:nombre), parámetros de la ruta, si pide autenticación (alguna
dependencia, directa o anidada, es un esquema de seguridad de FastAPI: OAuth2, HTTPBearer, APIKey…), modelo de respuesta
y código. Las montadas (Mount) se recorren; los estáticos y los websockets salen aparte.

Con --sondear: `with TestClient(app) as cliente` (con `with`: así se ejecuta el ciclo de vida, lifespan, como en el
servidor; sin `with` no arranca) y, por cada modo de sesiones.json, pide cada GET con los valores de parametros.json.
Los modos entienden {"token": ruta, "campos": {...}, "campo_token": "access_token"} (OAuth2 de contraseña: queda como
«Authorization: Bearer …») y {"post": ruta, "campos": {...}} / {"post_json": ruta, "cuerpo": {...}} (cookies).
--override aplica app.dependency_overrides durante el sondeo y lo vacía al terminar (.clear()).
La guardia de red de la carpeta de trabajo (guardia_red.py o guardia/guardia_red.py) se importa antes que la app.
OJO: un GET que escribe en la base NO se deshace (no hay transacción que envuelva la petición): se avisa si el cuerpo
o el método lo sugieren; usa la base del servidor de prueba y vuelve a sembrar después.

Escribe en la carpeta: urls_proyecto.json (todas), y con --sondear sondeo.json, rutas_propuestas.json ({nombre: ruta}
de los GET que dan 2xx, HTML o JSON, con el sufijo del modo), rutas_excluidas_propuestas.json ({ruta [modo]: motivo}),
estados_por_modo.json y parametros_sin_valor.json.
Códigos de salida: 0 bien; 1 rutas que fallan (5xx o excepción); 2 uso incorrecto; 3 rutas sin sondear por el tope o
sin valor para su parámetro (manda sobre el 1); 4 la app no carga o una sesión no entra.
"""
import argparse
import importlib
import json
import re
import sys
import time
from pathlib import Path

VERSION = "1.0"
for _f in (sys.stdout, sys.stderr):
    try:
        _f.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def _objeto(spec):
    modulo, _, nombre = spec.partition(":")
    fabrica = nombre.endswith("()")
    obj = importlib.import_module(modulo)
    for parte in (nombre.rstrip("()") or "app").split("."):
        obj = getattr(obj, parte)
    return obj() if fabrica else obj


def _llamadas(dependant, vistas=None):
    """Todas las dependencias (y sub-dependencias) de una ruta: los objetos `call`."""
    vistas = vistas if vistas is not None else set()
    out = []
    for d in getattr(dependant, "dependencies", []) or []:
        call = getattr(d, "call", None)
        if call is not None and id(call) not in vistas:
            vistas.add(id(call))
            out.append(call)
        out += _llamadas(d, vistas)
    return out


def _a_mano(dependant, vistos=None):
    """Lo que hace pensar en una autenticación hecha a mano: la ruta o una dependencia lee una cabecera, una cookie o
    la petición entera (Request). No es prueba de autenticación, pero «sin esquema de seguridad» no es «sin
    autenticación»."""
    vistos = vistos if vistos is not None else set()
    out = []
    if dependant is None or id(dependant) in vistos:
        return out
    vistos.add(id(dependant))
    quien = _nombre(dependant.call) if getattr(dependant, "call", None) is not None else "la ruta"
    for p in getattr(dependant, "header_params", None) or []:
        out.append(f"Header {getattr(p, 'alias', None) or getattr(p, 'name', '?')} en {quien}")
    for p in getattr(dependant, "cookie_params", None) or []:
        out.append(f"Cookie {getattr(p, 'alias', None) or getattr(p, 'name', '?')} en {quien}")
    for atributo in ("request_param_name", "http_connection_param_name"):
        if getattr(dependant, atributo, None):
            out.append(f"Request en {quien}")
    for d in getattr(dependant, "dependencies", None) or []:
        out += _a_mano(d, vistos)
    return out


def _es_seguridad(call):
    try:
        from fastapi.security.base import SecurityBase
        return isinstance(call, SecurityBase)
    except ImportError:
        return False


def _nombre(call):
    if hasattr(call, "__module__") and hasattr(call, "__qualname__"):
        return f"{call.__module__}:{call.__qualname__}"
    return f"{type(call).__module__}:{type(call).__qualname__}"


def _deps_de_router(dependencias):
    """Las dependencias de un include_router(dependencies=[...]): sus `call` y las anidadas."""
    out = []
    for d in dependencias or []:
        call = getattr(d, "dependency", None)
        if call is None:
            continue
        out.append(call)
        try:
            from fastapi.dependencies.utils import get_dependant
            out += _llamadas(get_dependant(path="", call=call))
        except Exception:  # noqa: BLE001
            pass
    return out


def listar(app, prefijo="", deps_heredadas=()):
    out = []
    for r in getattr(app, "routes", []):
        tipo = type(r).__name__
        # FastAPI ≥ 0.16x: include_router deja un _IncludedRouter con el router original y su prefijo, en vez de
        # copiar las rutas en app.routes. Se recorre con el prefijo y las dependencias del include.
        if hasattr(r, "original_router") and hasattr(r, "include_context"):
            ctx = r.include_context
            out += listar(r.original_router, prefijo + (getattr(ctx, "prefix", "") or ""),
                          tuple(deps_heredadas) + tuple(_deps_de_router(getattr(ctx, "dependencies", None))))
            continue
        if not hasattr(r, "path"):
            out.append({"ruta": prefijo + "(?)", "tipo": f"DESCONOCIDA: {type(r).__module__}.{tipo}", "metodos": [],
                        "parametros": [], "nombre": getattr(r, "name", None)})
            continue
        ruta = prefijo + getattr(r, "path", "")
        if tipo == "Mount":
            sub = getattr(r, "app", None)
            if getattr(sub, "routes", None):
                out += listar(sub, ruta)
            else:
                out.append({"ruta": ruta + "/{path}", "tipo": "montada (estáticos u otra app ASGI)",
                            "metodos": ["GET"], "nombre": getattr(r, "name", None),
                            "app": f"{type(sub).__module__}:{type(sub).__qualname__}"})
            continue
        fila = {"ruta": ruta, "tipo": tipo, "nombre": getattr(r, "name", None),
                "metodos": sorted(getattr(r, "methods", None) or (["WEBSOCKET"] if "WebSocket" in tipo else [])),
                "parametros": re.findall(r"{(\w+)(?::\w+)?}", ruta)}
        ep = getattr(r, "endpoint", None)
        if ep is not None:
            fila["funcion"] = _nombre(ep)
        dep = getattr(r, "dependant", None)
        if dep is not None or deps_heredadas:
            llamadas = list(deps_heredadas) + (_llamadas(dep) if dep is not None else [])
            seguridad = [_nombre(c) for c in llamadas if _es_seguridad(c)]
            fila["dependencias"] = [_nombre(c) for c in llamadas][:15]
            fila["autenticacion"] = seguridad or None
            a_mano = _a_mano(dep)
            for call in deps_heredadas:
                try:
                    from fastapi.dependencies.utils import get_dependant
                    a_mano += _a_mano(get_dependant(path="", call=call))
                except Exception:  # noqa: BLE001
                    pass
            if a_mano:
                fila["autenticacion_posible_a_mano"] = sorted(set(a_mano))[:10]
                if not seguridad:
                    fila["autenticacion"] = None
                    fila["autenticacion_nota"] = "no detectada: lee cabecera, cookie o Request (¿autenticación a mano?)"
        rm = getattr(r, "response_model", None)
        if rm is not None:
            fila["modelo_respuesta"] = getattr(rm, "__name__", str(rm))
        if getattr(r, "status_code", None):
            fila["codigo"] = r.status_code
        if getattr(r, "include_in_schema", True) is False:
            fila["fuera_del_esquema"] = True
        out.append(fila)
    return out


def valor_param(nombre, ruta, params):
    """«nombre@/prefijo/» manda sobre «nombre» en las rutas que empiezan por ese prefijo (como en Django y Flask)."""
    candidatos = [(k.split("@", 1)[1], v) for k, v in params.items() if k.startswith(nombre + "@")]
    for pref, v in sorted(candidatos, key=lambda x: -len(x[0])):
        if ruta.startswith(pref):
            return v
    return params.get(nombre)


def abrir_sesion(cliente, modo, pasos):
    cabeceras = {}
    for n, paso in enumerate(pasos, 1):
        if "token" in paso:
            r = cliente.post(paso["token"], data=paso.get("campos", {}))
            valor = r.json().get(paso.get("campo_token", "access_token")) if r.status_code == 200 else None
            if not valor:
                raise SystemExit(f"Sesión {modo}: el paso {n} ({paso['token']}) devolvió {r.status_code} sin token")
            cabeceras["Authorization"] = f"{paso.get('esquema', 'Bearer')} {valor}"
        elif "post" in paso:
            r = cliente.post(paso["post"], data=paso.get("campos", {}), headers=cabeceras, follow_redirects=False)
            if paso.get("espera_redireccion", True) and r.status_code not in (301, 302, 303, 307, 308):
                raise SystemExit(f"Sesión {modo}: el paso {n} ({paso['post']}) devolvió {r.status_code} sin redirigir")
        elif "post_json" in paso:
            r = cliente.post(paso["post_json"], json=paso.get("cuerpo", {}), headers=cabeceras)
            if r.status_code >= 400:
                raise SystemExit(f"Sesión {modo}: el paso {n} ({paso['post_json']}) devolvió {r.status_code}")
        elif "get" in paso:
            cliente.get(paso["get"], headers=cabeceras)
        if paso.get("comprobar"):
            r = cliente.get(paso["comprobar"], headers=cabeceras, follow_redirects=False)
            if r.status_code != 200:
                raise SystemExit(f"Sesión {modo}: tras el paso {n}, {paso['comprobar']} da {r.status_code}")
    return cabeceras


def sondear(app, filas, sesiones, params, modos, tope_pagina, tope_global):
    from fastapi.testclient import TestClient
    t0 = time.time()
    sondeo, sin_valor, no_sondeadas = [], set(), []
    todos = sesiones.get("modos", {}) or {"anonimo": []}
    elegidos = [m for m in (modos or list(todos)) if m in todos] or ["anonimo"]
    principal = sesiones.get("principal", elegidos[0])
    sufijo_de = {v: k for k, v in (sesiones.get("sufijos") or {}).items()}
    with TestClient(app, raise_server_exceptions=False) as cliente:   # con `with`: se ejecuta el lifespan
        for modo in elegidos:
            cliente.cookies.clear()
            cabeceras = abrir_sesion(cliente, modo, todos.get(modo, []))
            for f in filas:
                if "GET" not in f["metodos"] or f["tipo"].startswith("montada") or "WebSocket" in f["tipo"]:
                    continue
                ruta = f["ruta"]
                faltan = []
                for p in f["parametros"]:
                    v = valor_param(p, ruta, params)
                    if v is None:
                        faltan.append(p)
                        v = 1
                    ruta = re.sub(r"{" + p + r"(?::\w+)?}", str(v), ruta)
                sin_valor.update(faltan)
                if time.time() - t0 > tope_global:
                    no_sondeadas.append(f"{ruta} [{modo}]")
                    continue
                fila = {"ruta_patron": f["ruta"], "ruta": ruta, "modo": modo, "sin_valor": faltan or None}
                t = time.time()
                try:
                    r = cliente.get(ruta, headers=cabeceras, follow_redirects=False)
                    fila.update(estado=r.status_code, tipo=r.headers.get("content-type", "").split(";")[0],
                                bytes=len(r.content), redirige=r.headers.get("location"),
                                inicio=r.text[:160] if "json" in r.headers.get("content-type", "") else None)
                    if time.time() - t > tope_pagina:
                        fila["lenta"] = f"pasa de {tope_pagina:g} s"
                except Exception as e:  # noqa: BLE001
                    fila["error"] = f"{type(e).__name__}: {str(e)[:160]}"
                fila["segundos"] = round(time.time() - t, 2)
                sondeo.append(fila)
            cliente.cookies.clear()
    return sondeo, sorted(sin_valor), no_sondeadas, principal, sufijo_de


def nombre_ruta(fila, modo, principal, sufijo_de):
    base = re.sub(r"[{}]", "", fila["ruta_patron"]).strip("/").replace("/", "__").replace("-", "_") or "raiz"
    return base + ("" if modo == principal else sufijo_de.get(modo, f"__{modo}"))


def autoprueba():
    from typing import Annotated

    from fastapi import Depends, FastAPI, HTTPException, Request
    from fastapi.security import OAuth2PasswordBearer
    from contextlib import asynccontextmanager
    estado = {"vida": False}

    @asynccontextmanager
    async def vida(app):
        estado["vida"] = True
        yield
        estado["vida"] = False

    app = FastAPI(lifespan=vida)
    esquema = OAuth2PasswordBearer(tokenUrl="/token")

    def usuario(token: Annotated[str, Depends(esquema)]):
        if token != "t-prueba":
            raise HTTPException(401)
        return "ana"

    @app.post("/token")
    async def token(request: Request):       # sin Form(): la autoprueba no necesita python-multipart
        cuerpo = (await request.body()).decode()
        return {"access_token": "t-prueba" if "username=ana" in cuerpo else None, "token_type": "bearer"}

    @app.get("/vida")
    def ruta_vida():
        return {"vida": estado["vida"]}

    @app.get("/privada")
    def privada(u: Annotated[str, Depends(usuario)]):
        return {"u": u}

    @app.get("/items/{item_id}")
    def item(item_id: int):
        return {"id": item_id}

    @app.post("/crear")
    def crear():
        return {}

    filas = listar(app)
    por = {f["ruta"]: f for f in filas}
    ses = {"principal": "usuario", "sufijos": {"__anonimo": "anonimo"},
           "modos": {"usuario": [{"token": "/token", "campos": {"username": "ana", "password": "x"}}], "anonimo": []}}
    sondeo, sin_valor, _, _, _ = sondear(app, filas, ses, {"item_id": 7}, None, 10, 60)
    s = {(x["ruta"], x["modo"]): x for x in sondeo}
    casos = [
        ("lista las 5 rutas propias", all(r in por for r in ("/token", "/vida", "/privada", "/items/{item_id}", "/crear"))),
        ("ve la autenticación anidada de /privada", bool(por.get("/privada", {}).get("autenticacion"))),
        ("no la ve donde no hay", not por.get("/items/{item_id}", {}).get("autenticacion")),
        ("saca el parámetro de la ruta", por.get("/items/{item_id}", {}).get("parametros") == ["item_id"]),
        ("el sondeo ejecuta el lifespan (TestClient con with)",
         '"vida":true' in (s.get(("/vida", "usuario"), {}).get("inicio") or "").replace(" ", "")),
        ("con token entra en /privada", s.get(("/privada", "usuario"), {}).get("estado") == 200),
        ("sin token, /privada da 401", s.get(("/privada", "anonimo"), {}).get("estado") == 401),
        ("usa parametros.json", ("/items/7", "usuario") in s),
        ("no sondea el POST", not any(x["ruta"] == "/crear" for x in sondeo)),
    ]
    fallos = sum(1 for _, ok in casos if not ok)
    for n, ok in casos:
        print(f"  {'✓' if ok else '✗'} {n}")
    print("autoprueba de rutas_fastapi:", "BIEN" if not fallos else f"FALLA ({fallos})")
    return 0 if not fallos else 4


def main():
    import logging
    for _n in ("httpx", "httpx2"):
        logging.getLogger(_n).setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--app")
    ap.add_argument("--carpeta", default=".")
    ap.add_argument("--sondear", action="store_true")
    ap.add_argument("--modos")
    ap.add_argument("--override", action="append", default=[])
    ap.add_argument("--tope-pagina", type=float, default=30)
    ap.add_argument("--tope-global", type=float, default=900)
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args()
    if a.autoprueba:
        return autoprueba()
    if not a.app:
        ap.print_usage()
        print("falta --app modulo:app", file=sys.stderr)
        return 2
    sys.dont_write_bytecode = True
    carpeta = Path(a.carpeta).resolve()
    for g in (carpeta / "guardia", carpeta):
        if (g / "guardia_red.py").exists():
            sys.path.insert(0, str(g))
            import guardia_red  # noqa: F401
            break
    sys.path.insert(0, str(Path.cwd()))
    try:
        app = _objeto(a.app)
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print(f"Código 4: la app no carga ({type(e).__name__}: {e})", file=sys.stderr)
        return 4
    filas = listar(app)
    desconocidas = [f for f in filas if f["tipo"].startswith("DESCONOCIDA")]
    (carpeta / "urls_proyecto.json").write_text(json.dumps(filas, ensure_ascii=False, indent=1), encoding="utf-8")
    con_auth = sum(1 for f in filas if f.get("autenticacion"))
    a_mano = sum(1 for f in filas if not f.get("autenticacion") and f.get("autenticacion_posible_a_mano"))
    print(f"{len(filas)} rutas ({con_auth} con autenticación; {a_mano} con posible autenticación a mano) → "
          f"{carpeta / 'urls_proyecto.json'}")
    for f in filas:
        print(f"  {','.join(f['metodos']):14} {f['ruta']}" + ("  [auth]" if f.get("autenticacion") else
                                                              "  [¿auth a mano?]" if f.get("autenticacion_posible_a_mano")
                                                              else ""))
    if desconocidas:
        print(f"Código 3: {len(desconocidas)} entradas de app.routes que no sé recorrer: "
              f"{sorted({f['tipo'] for f in desconocidas})}")
    if not a.sondear:
        return 3 if desconocidas else 0
    for o in a.override:
        dep, _, sustituto = o.partition("=")
        app.dependency_overrides[_objeto(dep)] = _objeto(sustituto)
    leer = lambda n: json.loads((carpeta / n).read_text(encoding="utf-8-sig")) if (carpeta / n).exists() else {}  # noqa: E731
    try:
        sondeo, sin_valor, no_sondeadas, principal, sufijo_de = sondear(
            app, filas, leer("sesiones.json"), leer("parametros.json"), a.modos.split(",") if a.modos else None,
            a.tope_pagina, a.tope_global)
    except SystemExit as e:
        print(f"Código 4: {e}", file=sys.stderr)
        return 4
    finally:
        app.dependency_overrides.clear()
    propuestas, excluidas, por_modo = {}, {}, {}
    for x in sondeo:
        clave = f"{x['ruta']} [{x['modo']}]"
        por_modo.setdefault(x["ruta_patron"], {})[x["modo"]] = x.get("estado", x.get("error"))
        if x.get("error"):
            excluidas[clave] = f"excepción: {x['error']}"
        elif 200 <= x["estado"] < 300 and ("json" in x["tipo"] or "html" in x["tipo"]):
            propuestas[nombre_ruta(x, x["modo"], principal, sufijo_de)] = x["ruta"]
        elif x["estado"] in (301, 302, 303, 307, 308):
            excluidas[clave] = f"redirige a {x.get('redirige')}"
        else:
            excluidas[clave] = f"estado {x['estado']} ({x.get('tipo')})"
    for f in filas:
        if "GET" not in f["metodos"]:
            excluidas[f"{','.join(f['metodos'])} {f['ruta']}"] = "no admite GET: no se sondea (para la red de pruebas, con su cliente)"
    for nombre, datos in (("sondeo.json", sondeo), ("rutas_propuestas.json", propuestas),
                          ("rutas_excluidas_propuestas.json", excluidas), ("estados_por_modo.json", por_modo),
                          ("parametros_sin_valor.json", sin_valor)):
        (carpeta / nombre).write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    fallan = [x for x in sondeo if x.get("error") or (x.get("estado") or 0) >= 500]
    print(f"sondeo: {len(sondeo)} GET en {len({x['modo'] for x in sondeo})} modos · propuestas {len(propuestas)} · "
          f"excluidas {len(excluidas)} · fallan {len(fallan)} · sin valor para {sin_valor or 'ningún parámetro'}")
    for x in fallan[:20]:
        print(f"  ✗ {x['ruta']} [{x['modo']}]: {x.get('error') or x.get('estado')}")
    if no_sondeadas or sin_valor or desconocidas:
        print(f"Código 3: {len(no_sondeadas)} sin sondear por el tope; parámetros sin valor: {sin_valor}")
        return 3
    return 1 if fallan else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(4)
