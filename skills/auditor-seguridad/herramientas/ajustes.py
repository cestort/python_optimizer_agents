"""Revisa la configuración de seguridad YA CARGADA de una aplicación Django, Flask o FastAPI, con los ajustes de
producción que se le den, y escribe los hallazgos en el formato fijo (herramienta «ajustes»).

  python ajustes.py --marco django  --ajustes <módulo de ajustes de PRODUCCIÓN> --raiz <proyecto> --salida <f.json>
  python ajustes.py --marco flask   --app paquete:create_app [--config paquete.config.ProdConfig] --raiz … --salida …
  python ajustes.py --marco fastapi --app paquete.main:app [--ajustes paquete.config:settings] --raiz … --salida …
  opciones comunes: [--ruta <carpeta>]… [--entorno <entorno.sh>] [--tope 120]
  python ajustes.py --autoprueba

Se ejecuta con el Python del PROYECTO (importa su código) y desde el directorio donde arranca la aplicación. Importar
el proyecto ejecuta su código: se hace DENTRO DEL CORTE DE RED de la fase 1 (corte_red.py, el mismo fichero que en las
otras skills): lo que intente salir de la máquina al importar falla al instante y se apunta en «salidas_cortadas».
No corta lo que corte_red no corta (extensiones en C como libpq, subprocesos; ver LIMITACIONES.md).

Django   django.core.checks.run_checks(include_deployment_checks=True), lo mismo que
         `manage.py check --deploy --fail-level WARNING --settings <ajustes>`, con los avisos de nivel WARNING o más.
         Los security.* son hallazgos (D1); los demás van a «otros_avisos». Con los ajustes de desarrollo el
         resultado no vale: pásale los de producción.
Flask    app.config tras crear la app: SECRET_KEY (vacía, corta o conocida; nunca se escribe su valor), DEBUG,
         SESSION_COOKIE_SECURE / HTTPONLY / SAMESITE, MAX_CONTENT_LENGTH, CSRF global (Flask-WTF) y CORS (flask-cors,
         leído de la función after_request que registra).
FastAPI  app.debug, /docs, /redoc y /openapi.json activos, CORSMiddleware (* o expresión amplia con credenciales),
         SessionMiddleware (clave débil, https_only) y, con --ajustes, los campos con nombre de secreto.

Fichero y línea: los de la asignación del ajuste en el proyecto (buscada con ast); si el ajuste no está escrito (vale
el valor por defecto del framework), el fichero de los ajustes o de la app y la línea 0.

Códigos: 0 sin hallazgos · 1 hallazgos · 2 uso incorrecto · 3 algo sin medir (manda sobre el 1) · 4 no carga o pasa
del tope.
"""
from __future__ import annotations

import argparse
import ast
import importlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import comun_seguridad as cs  # noqa: E402

VERSION = "0.2.0-s1"
CLAVES_CONOCIDAS = {"", "dev", "development", "secret", "secret-key", "secretkey", "secret_key", "changeme",
                    "change-me", "change_me", "changethis", "your-secret-key", "your_secret_key", "test", "testing",
                    "default", "insecure", "super-secret", "supersecret", "s3cr3t", "password", "key", "mysecret",
                    "flask", "django", "fastapi", "please-change", "replace-me", "x", "abc", "123456"}
MIN_CLAVE = 24


def clave_debil(valor) -> str | None:
    """Por qué una clave es débil, sin decir nunca su valor."""
    if valor is None:
        return "no está puesta (None)"
    if isinstance(valor, bytes):
        valor = valor.decode("utf-8", "replace")
    v = str(valor)
    if v.strip().lower() in CLAVES_CONOCIDAS or v.lower().startswith(("django-insecure", "dev-", "changeme")):
        return f"es un valor conocido de ejemplo o desarrollo ({len(v)} caracteres)"
    if len(v) < MIN_CLAVE:
        return f"es corta: {len(v)} caracteres (menos de {MIN_CLAVE})"
    return None


# ----------------------------------------------------------------------------------------------------------------
# Dónde está escrito un ajuste
# ----------------------------------------------------------------------------------------------------------------
class Localizador:
    def __init__(self, raiz: Path):
        self.raiz = raiz
        self._arboles: dict[str, ast.AST] = {}
        for f in cs.enumerar(raiz)["py"]:
            try:
                self._arboles[f] = ast.parse((raiz / f).read_bytes())
            except (SyntaxError, ValueError):
                continue

    def ajuste(self, nombre: str, preferido: str | None = None) -> tuple[str, int] | None:
        orden = sorted(self._arboles, key=lambda f: (f != preferido, f))
        for f in orden:
            for n in ast.walk(self._arboles[f]):
                objetivos = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []
                for t in objetivos:
                    if isinstance(t, ast.Name) and t.id == nombre:
                        return f, n.lineno
                    if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant) and t.slice.value == nombre:
                        return f, n.lineno
                if isinstance(n, ast.keyword) and n.arg == nombre:
                    return f, n.value.lineno
                if isinstance(n, ast.Dict):
                    for k in n.keys:
                        if isinstance(k, ast.Constant) and k.value == nombre:
                            return f, k.lineno
        return None

    def llamada(self, funcion: str, primer_arg: str | None = None) -> tuple[str, int] | None:
        for f in sorted(self._arboles):
            for n in ast.walk(self._arboles[f]):
                if not isinstance(n, ast.Call):
                    continue
                nombre = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None)
                if nombre != funcion:
                    continue
                if primer_arg is None:
                    return f, n.lineno
                if n.args and getattr(n.args[0], "id", getattr(n.args[0], "attr", None)) == primer_arg:
                    return f, n.lineno
        return None


def fichero_de_modulo(modulo, raiz: Path) -> str | None:
    f = getattr(modulo, "__file__", None)
    if f and cs.dentro_de(Path(f), raiz):
        return cs.rel_posix(f, raiz)
    return None


# ----------------------------------------------------------------------------------------------------------------
# Lectura por framework (dentro del corte de red)
# ----------------------------------------------------------------------------------------------------------------
class Resultado:
    def __init__(self, raiz: Path, orden: list[str], version: str):
        self.raiz, self.orden, self.version = raiz, orden, version
        self.hallazgos: list[dict] = []
        self.otros: list[dict] = []
        self.sin_medir: list[str] = []

    def poner(self, regla, fichero, linea, categoria, salida, ausencia=False, **extra):
        """linea None: o el ajuste no está escrito (ausencia: vale el valor por defecto del framework) o no se pudo
        localizar (ausencia False, «linea_desconocida»)."""
        if linea is not None:
            extra.pop("linea_desconocida", None)
        elif not ausencia:
            extra["linea_desconocida"] = True
        h = cs.hallazgo(regla, "ajustes", None, fichero or "", linea, categoria, self.orden, self.version, salida,
                        importante=True, **extra)
        if linea is None and not ausencia:
            h.pop("ausencia", None)
            h["id"] = h["id"].replace(":ausente", ":sin_linea")
        self.hallazgos.append(h)


def revisar_django(a, res: Resultado, loc: Localizador):
    os.environ["DJANGO_SETTINGS_MODULE"] = a.ajustes
    import django
    from django.conf import settings
    django.setup()
    from django.core import checks
    res.version = f"Django {django.get_version()}"
    modulo = importlib.import_module(a.ajustes)
    fich_ajustes = fichero_de_modulo(modulo, res.raiz)
    mensajes = checks.run_checks(include_deployment_checks=True)
    for m in mensajes:
        if m.level < checks.WARNING:
            continue
        texto = f"?: ({m.id}) {m.msg}" + (f"\n\tHINT: {m.hint}" if m.hint else "")
        if not str(m.id or "").startswith("security."):
            res.otros.append({"id": m.id, "nivel": m.level, "texto": texto[:500]})
            continue
        nombres = [n for n in re.findall(r"\b[A-Z][A-Z0-9_]{3,}\b", f"{m.msg} {m.hint or ''}") if hasattr(settings, n)]
        donde = None
        for n in nombres:
            donde = loc.ajuste(n, fich_ajustes)
            if donde:
                break
        res.poner(f"django-{m.id}", donde[0] if donde else fich_ajustes, donde[1] if donde else None, "D1", texto,
                  ausencia=donde is None, ajuste=nombres[0] if nombres else None, nivel=m.level)


def cargar_flask(a):
    modulo, _, nombre = a.app.partition(":")
    obj = importlib.import_module(modulo)
    for parte in (nombre or "app").split("."):
        obj = getattr(obj, parte)
    if not hasattr(obj, "config"):
        obj = obj(a.config) if a.config else obj()
    return obj


def opciones_cors_flask(app):
    """Las opciones de flask-cors, leídas del cierre de la función after_request que registra. None si no hay
    flask-cors; lanza ValueError si hay pero no se puede leer."""
    for funcs in (app.after_request_funcs or {}).values():
        for f in funcs:
            if getattr(f, "__name__", "") != "cors_after_request":
                continue
            for celda in (f.__closure__ or ()):
                v = celda.cell_contents
                if isinstance(v, list) and v and isinstance(v[0], tuple) and len(v[0]) == 2:
                    # flask-cors 4-5: (patrón, dict); flask-cors 6: (patrón, _ComputedCorsOptions con atributos)
                    out = []
                    for _, o in v:
                        if isinstance(o, dict):
                            out.append(dict(o))
                        elif hasattr(o, "origins") and hasattr(o, "supports_credentials"):
                            out.append({k: getattr(o, k, None) for k in ("origins", "supports_credentials",
                                                                         "allow_all_origins")})
                        else:
                            raise ValueError(f"opciones de flask-cors de un tipo desconocido: {type(o).__name__}")
                    return out
            raise ValueError("flask-cors registrado, pero sus opciones no están donde se esperaban")
    return None


def apps_flask_montadas(app, prefijo=""):
    """La app y las montadas con DispatcherMiddleware de Werkzeug: [(montaje, app)]."""
    out = [(prefijo or "/", app)]
    wsgi = getattr(app, "wsgi_app", None)
    montajes = getattr(wsgi, "mounts", None)
    if isinstance(montajes, dict):
        for ruta, sub in montajes.items():
            if hasattr(sub, "config") and hasattr(sub, "extensions"):
                out += apps_flask_montadas(sub, prefijo + ruta)
    return out


def revisar_flask(a, res: Resultado, loc: Localizador):
    import flask
    principal = cargar_flask(a)
    try:
        import importlib.metadata as md
        res.version = f"Flask {md.version('flask')}"
    except Exception:  # noqa: BLE001
        res.version = f"Flask {getattr(flask, '__version__', '?')}"
    for montaje, app in apps_flask_montadas(principal):
        revisar_app_flask(app, montaje, res, loc)


def revisar_app_flask(app, montaje: str, res: Resultado, loc: Localizador):
    cfg = app.config
    fich_app = fichero_de_modulo(sys.modules.get(app.import_name), res.raiz)
    sufijo = "" if montaje == "/" else f" (montada en {montaje})"
    extra = {} if montaje == "/" else {"montaje": montaje}

    def poner(regla, nombre_ajuste, cat, texto, **mas):
        donde = loc.ajuste(nombre_ajuste, fich_app) if nombre_ajuste else None
        res.poner(regla, donde[0] if donde else fich_app, donde[1] if donde else None, cat, texto + sufijo,
                  ausencia=donde is None, **extra, **mas)

    motivo = clave_debil(cfg.get("SECRET_KEY"))
    if motivo:
        poner("flask-secret-key-debil", "SECRET_KEY", "F2", f"app.config['SECRET_KEY'] {motivo}")
    if cfg.get("DEBUG") or app.debug:
        donde = loc.ajuste("DEBUG", fich_app) or loc.ajuste("debug", fich_app)
        res.poner("flask-debug", donde[0] if donde else fich_app, donde[1] if donde else None, "F1",
                  "app.config['DEBUG'] = True: el depurador de Werkzeug es una consola remota" + sufijo, **extra)
    for clave_, malo, texto in (("SESSION_COOKIE_SECURE", False, "la cookie de sesión viaja también por HTTP"),
                                ("SESSION_COOKIE_HTTPONLY", False, "el JavaScript de la página puede leer la cookie"),
                                ("SESSION_COOKIE_SAMESITE", None, "la cookie va en peticiones de otros sitios")):
        if cfg.get(clave_) == malo:
            poner(f"flask-{clave_.lower().replace('_', '-')}", clave_, "F6",
                  f"app.config['{clave_}'] = {malo!r}: {texto}", ajuste=clave_,
                  cambia_algo_visible=clave_ == "SESSION_COOKIE_SECURE")
    if str(cfg.get("SESSION_COOKIE_SAMESITE")).lower() == "none" and cfg.get("SESSION_COOKIE_SAMESITE") is not None             and not cfg.get("SESSION_COOKIE_SECURE"):
        poner("flask-session-cookie-samesite-none-sin-secure", "SESSION_COOKIE_SAMESITE", "C17",
              "SESSION_COOKIE_SAMESITE = 'None' sin SESSION_COOKIE_SECURE: la cookie va en peticiones de cualquier "
              "sitio y también por HTTP")
    if cfg.get("MAX_CONTENT_LENGTH") is None:
        poner("flask-max-content-length", "MAX_CONTENT_LENGTH", "F7",
              "app.config['MAX_CONTENT_LENGTH'] = None: sin límite de cuerpo")
    if cfg.get("WTF_CSRF_ENABLED") is False:
        poner("flask-csrf-apagado", "WTF_CSRF_ENABLED", "F3", "app.config['WTF_CSRF_ENABLED'] = False")
    elif "csrf" not in app.extensions:
        poner("flask-sin-csrf-global", None, "F3",
              "app.extensions no tiene «csrf»: no hay CSRFProtect(app) global (dudoso si la app no usa cookies)")
    try:
        cors = opciones_cors_flask(app)
    except ValueError as e:
        res.sin_medir.append(f"CORS de flask-cors{sufijo}: {e}")
        cors = None
    for o in cors or []:
        origenes = o.get("origins")
        lista = origenes if isinstance(origenes, (list, tuple)) else [origenes]
        textos = [getattr(x, "pattern", x) for x in lista]
        todos = bool(o.get("allow_all_origins")) or any(
            str(x) in ("*", ".*") or (hasattr(x, "fullmatch") and x.fullmatch("https://malo.example")) for x in lista)
        if todos and o.get("supports_credentials"):
            donde = loc.llamada("CORS")
            res.poner("flask-cors-comodin-con-credenciales", donde[0] if donde else fich_app,
                      donde[1] if donde else None, "C19",
                      f"flask-cors: origins={textos!r}, supports_credentials=True" + sufijo, **extra)


def apps_asgi_montadas(app, prefijo=""):
    """La app y las montadas con app.mount() o Host (FastAPI, Starlette), recorriendo app.routes: [(montaje, app)]."""
    out = [(prefijo or "/", app)]
    for r in getattr(app, "routes", None) or []:
        sub = getattr(r, "app", None)
        if sub is not None and sub is not app and hasattr(sub, "routes") and hasattr(sub, "user_middleware"):
            out += apps_asgi_montadas(sub, prefijo + (getattr(r, "path", "") or getattr(r, "host", "") or ""))
    return out


def lineas_de_llamadas_con_debug(loc: Localizador) -> list[tuple[str, int]]:
    out = []
    for f in sorted(loc._arboles):
        for n in ast.walk(loc._arboles[f]):
            if isinstance(n, ast.Call) and (getattr(n.func, "id", None) or getattr(n.func, "attr", None)) in (
                    "FastAPI", "Starlette") and any(k.arg == "debug" and isinstance(k.value, ast.Constant)
                                                    and k.value.value is True for k in n.keywords):
                out.append((f, n.lineno))
    return out


def revisar_fastapi(a, res: Resultado, loc: Localizador):
    import fastapi
    modulo, _, nombre = a.app.partition(":")
    app = importlib.import_module(modulo)
    for parte in (nombre or "app").split("."):
        app = getattr(app, parte)
    if callable(app) and not hasattr(app, "routes"):
        app = app()
    res.version = f"FastAPI {fastapi.__version__}"
    fich_app = fichero_de_modulo(sys.modules.get(modulo), res.raiz)
    con_debug = lineas_de_llamadas_con_debug(loc)
    for montaje, sub in apps_asgi_montadas(app):
        revisar_app_asgi(sub, montaje, res, loc, fich_app, con_debug)
    if a.ajustes:
        mod, _, nom = a.ajustes.partition(":")
        obj = importlib.import_module(mod)
        for parte in (nom.split(".") if nom else []):
            obj = getattr(obj, parte)
        campos = obj.model_dump() if hasattr(obj, "model_dump") else {k: getattr(obj, k) for k in dir(obj)
                                                                       if not k.startswith("_")}
        for k, v in campos.items():
            if cs.es_nombre_secreto(k) and not callable(v):
                valor = v.get_secret_value() if hasattr(v, "get_secret_value") else v
                if not isinstance(valor, (str, bytes, type(None))):
                    continue
                motivo = clave_debil(valor)
                if motivo:
                    donde = loc.ajuste(k)
                    res.poner(f"fastapi-ajuste-secreto-debil-{k.lower()}",
                              donde[0] if donde else fichero_de_modulo(sys.modules.get(mod), res.raiz),
                              donde[1] if donde else None, "C6", f"{a.ajustes}.{k} {motivo}", ausencia=donde is None)


def revisar_app_asgi(app, montaje, res: Resultado, loc: Localizador, fich_app, con_debug):
    sufijo = "" if montaje == "/" else f" (montada en {montaje})"
    extra = {} if montaje == "/" else {"montaje": montaje}
    tipo = type(app).__name__
    if getattr(app, "debug", False):
        donde = con_debug.pop(0) if con_debug else None
        res.poner("fastapi-debug", donde[0] if donde else fich_app, donde[1] if donde else None, "A1",
                  f"{tipo}(debug=True): los errores devuelven la traza" + sufijo, **extra)
    for attr in ("openapi_url", "docs_url", "redoc_url"):
        v = getattr(app, attr, None)
        if v:
            donde = loc.ajuste(attr)
            if donde is None:                       # no está escrito: vale el valor por defecto de FastAPI
                ll = loc.llamada("FastAPI")
                res.poner(f"fastapi-{attr.replace('_', '-')}-activo", ll[0] if ll else fich_app, None, "A6",
                          f"app.{attr} = {v!r}: activo por defecto (¿debe verlo un anónimo? se comprueba en marcha en "
                          "S2)" + sufijo, ausencia=True, **extra)
            else:
                res.poner(f"fastapi-{attr.replace('_', '-')}-activo", donde[0], donde[1], "A6",
                          f"app.{attr} = {v!r}: activo (¿debe verlo un anónimo? se comprueba en marcha en S2)" + sufijo,
                          **extra)
    for m in getattr(app, "user_middleware", []):
        try:
            cls, args, kwargs = m.cls, m.args, m.kwargs
        except AttributeError:
            res.sin_medir.append(f"middleware sin cls/args/kwargs legibles{sufijo}: {m!r}"[:200])
            continue
        nombre_cls = getattr(cls, "__name__", str(cls))
        if nombre_cls == "CORSMiddleware":
            origenes = kwargs.get("allow_origins", ())
            regex = kwargs.get("allow_origin_regex")
            amplio = "*" in list(origenes) or (regex is not None and re.fullmatch(regex, "https://malo.example"))
            if amplio and kwargs.get("allow_credentials"):
                donde = loc.llamada("add_middleware", "CORSMiddleware") or loc.llamada("Middleware", "CORSMiddleware")
                res.poner("fastapi-cors-comodin-con-credenciales", donde[0] if donde else fich_app,
                          donde[1] if donde else None, "A2",
                          f"CORSMiddleware(allow_origins={list(origenes)!r}, allow_origin_regex={regex!r}, "
                          f"allow_credentials=True)" + sufijo, **extra)
        elif nombre_cls == "SessionMiddleware":
            motivo = clave_debil(kwargs.get("secret_key"))
            donde = loc.llamada("add_middleware", "SessionMiddleware")
            f, l = (donde[0], donde[1]) if donde else (fich_app, None)
            if motivo:
                res.poner("fastapi-session-clave-debil", f, l, "C6", f"SessionMiddleware(secret_key=…): {motivo}" + sufijo,
                          **extra)
            if not kwargs.get("https_only", False):
                res.poner("fastapi-session-https-only", f, l, "C17", "SessionMiddleware(https_only=False): la cookie "
                          "viaja también por HTTP" + sufijo, cambia_algo_visible=True, ausencia="https_only" not in kwargs
                          and l is None, **extra)


def falta_una_entrada(e: BaseException, traza: str) -> str | None:
    """Si el proyecto no carga porque falta una variable de entorno, el mensaje para la persona (código 3)."""
    if isinstance(e, KeyError) and re.search(r"os\.py\", line \d+, in __getitem__|environ\[", traza):
        nombre = e.args[0] if e.args else "?"
        return (f"falta la variable de entorno {nombre}: pásala con --entorno (un fichero «export {nombre}=…»), con "
                "un valor de prueba")
    texto = f"{type(e).__name__}: {e}"
    if type(e).__name__ == "ValidationError" and "Field required" in texto:
        campos = re.findall(r"^(\w+)\n\s+Field required", str(e), re.M)
        return (f"faltan ajustes obligatorios ({', '.join(campos) or 'ver la traza'}): pásalos con --entorno, con "
                "valores de prueba")
    # cualquier error de CONFIGURACIÓN al cargar (ImproperlyConfigured de Django con SECRET_KEY vacía, errores de
    # ajustes de pydantic, de decouple, de django-environ…) es una entrada que falta: 3. El 4 queda para los fallos
    # de la herramienta y para un proyecto que no importa (falta un módulo: el entorno no está listo).
    if re.search(r"(ImproperlyConfigured|Config|Setting|Environ|Env|UndefinedValue|ValidationError)", type(e).__name__):
        return f"la configuración no carga: {texto[:300]}; pasa las variables con --entorno (valores de prueba)"
    return None


# ----------------------------------------------------------------------------------------------------------------
def cargar_entorno(fichero):
    for linea in Path(fichero).read_text(encoding="utf-8-sig").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        if linea.startswith("export "):
            linea = linea[7:]
        for k, v in re.findall(r"(\w+)=('[^']*'|\"[^\"]*\"|\S+)", linea):
            os.environ[k] = v.strip("'\"")


def revisar(a) -> dict:
    """Carga el proyecto dentro del corte de red, en un hilo con tope, y devuelve el informe."""
    raiz = Path(a.raiz).resolve()
    orden = ["<python del proyecto>", "ajustes.py", "--marco", a.marco]
    for k in ("ajustes", "app", "config"):
        if getattr(a, k):
            orden += [f"--{k}", getattr(a, k)]
    res = Resultado(raiz, orden, "")
    if a.entorno:
        cargar_entorno(a.entorno)
    for r in reversed(a.ruta or []):
        sys.path.insert(0, str(Path(r).resolve()))
    sys.path.insert(0, str(raiz))
    import corte_red
    corte_red.BLOQUEADOS.clear()
    corte_red.poner()
    salida = {}

    def _trabajo():
        try:
            loc = Localizador(raiz)
            {"django": revisar_django, "flask": revisar_flask, "fastapi": revisar_fastapi}[a.marco](a, res, loc)
        except BaseException as e:  # noqa: BLE001
            import traceback
            traza = traceback.format_exc()
            falta = falta_una_entrada(e, traza)
            if falta:
                res.sin_medir.append(falta)               # una entrada que falta, no un fallo de la herramienta: 3
                salida["falta"] = falta
            else:
                salida["error"] = f"{type(e).__name__}: {e}"
                salida["traza"] = traza[-2000:]

    t0 = time.time()
    hilo = threading.Thread(target=_trabajo, daemon=True)
    hilo.start()
    hilo.join(a.tope)
    corte_red.quitar()
    cortadas = [{"via": b.get("que"), "destino": str(b.get("destino"))} for b in corte_red.BLOQUEADOS]
    if hilo.is_alive():
        salida["error"] = f"no carga en {a.tope:g} s (tope)"
    codigo = 4 if "error" in salida else 3 if res.sin_medir else 1 if res.hallazgos else 0
    return {**cs.documento(raiz, res.hallazgos), "herramienta": f"ajustes.py {VERSION}", "marco": a.marco,
            "orden": orden, "version_marco": res.version, "codigo": codigo, "segundos": round(time.time() - t0, 2),
            "otros_avisos": res.otros, "sin_medir": res.sin_medir, "salidas_cortadas": cortadas,
            **({"falta_entrada": salida["falta"]} if "falta" in salida else {}),
            **({"error": salida["error"], "traza": salida.get("traza")} if "error" in salida else {})}


def argumentos():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--marco", choices=["django", "flask", "fastapi"])
    ap.add_argument("--ajustes")
    ap.add_argument("--app")
    ap.add_argument("--config")
    ap.add_argument("--raiz")
    ap.add_argument("--ruta", action="append", default=[])
    ap.add_argument("--entorno")
    ap.add_argument("--salida")
    ap.add_argument("--tope", type=float, default=120)
    ap.add_argument("--autoprueba", action="store_true")
    return ap


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argumentos()
    a = ap.parse_args(argv)
    if a.autoprueba:
        import autoprueba_ajustes
        return autoprueba_ajustes.correr()
    falta = (not a.marco or not a.raiz or not a.salida or (a.marco == "django" and not a.ajustes)
             or (a.marco in ("flask", "fastapi") and not a.app))
    if falta:
        ap.print_usage()
        print("faltan --marco, --raiz, --salida y --ajustes (Django) o --app (Flask, FastAPI)", file=sys.stderr)
        return 2
    if cs.dentro_de(Path(a.salida), Path(a.raiz)):
        print("--salida no puede estar dentro del proyecto", file=sys.stderr)
        return 2
    Path(a.salida).unlink(missing_ok=True)
    r = revisar(a)
    cs.escribir_json(Path(a.salida), r)
    for h in r["hallazgos"]:
        print(f"  {h['categoria']:4} {h['regla']} · {h['fichero']}:{h['linea']}")
    for s in r["sin_medir"]:
        print(f"  SIN MEDIR: {s}")
    if r["salidas_cortadas"]:
        print(f"  salidas a la red cortadas al importar: {len(r['salidas_cortadas'])}")
    if "error" in r:
        print(r.get("traza") or "", file=sys.stderr)
        print(f"Código 4: {r['error']}", file=sys.stderr)
    else:
        print({0: "Código 0: sin hallazgos.", 1: f"Código 1: {len(r['hallazgos'])} hallazgos (sin triar).",
               3: "Código 3: algo quedó sin medir."}[r["codigo"]])
    sys.stdout.flush()
    return r["codigo"]


if __name__ == "__main__":
    try:
        codigo = main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        codigo = 4
    for _flujo in (sys.stdout, sys.stderr):
        _flujo.flush()
    os._exit(codigo)            # un hilo del proyecto que siga vivo no retiene el proceso
