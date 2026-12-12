"""Lo común de las comprobaciones con la aplicación en marcha (fase 2, S2): la ficha del proyecto y su adaptador
(contrato 8), la lista de rutas de la aplicación ya cargada, los clientes de pruebas de cada framework, el servidor
local en un hilo, la huella de la base SQLite, los tokens CSRF de un formulario, las cookies, la sesión de Flask, la
detección de OWASP ZAP y la ejecución de los pasos de una reproducción.

No es una herramienta: no tiene --autoprueba propia. Lo usan en_marcha.py (auditor), inventario_rutas.py,
ficha_borrador.py y comprobar_adaptador_seguridad.py (preparador) y reproducir.py (verificador), y cada una prueba en
su autoprueba las partes que usa. Desde S3 también lo usan prueba_ataque.py y caracterizar.py (red de pruebas) y
las pruebas de ataque (una copia junto a ellas, en seguridad/ataques/). Va copiado, idéntico byte a byte, en
preparador-codigo, auditor-seguridad, verificador-codigo y red-de-pruebas (cada skill se instala como una carpeta
aparte); pruebas/auditor/test_en_marcha.py falla si se separan.

Se ejecuta con el intérprete del PROYECTO: solo biblioteca estándar más lo del propio framework (Flask/Werkzeug,
Django, FastAPI/Starlette y, para el servidor de FastAPI, uvicorn si está). Sintaxis de Python 3.9.
"""
from __future__ import annotations

import base64
import hashlib
import html
import http.client
import importlib.util
import inspect
import json
import os
import re
import socket
import sqlite3
import sys
import threading
import time
import urllib.parse
import zlib
from pathlib import Path

VERSION = "0.2.2-s4"
METODOS = ["GET", "POST", "PUT", "PATCH", "DELETE"]
METODOS_ESCRITURA = {"POST", "PUT", "PATCH", "DELETE"}
FRAMEWORKS = ("django", "flask", "fastapi")
FUNCIONES_ADAPTADOR = ("preparar", "aplicacion", "crear_usuario", "entrar", "crear_recurso", "reiniciar")
#: el dominio ajeno de las pruebas (RFC 6761: .test no existe en internet)
AJENO = "atacante.example.test"
ORIGEN_AJENO = "https://" + AJENO


# ----------------------------------------------------------------------------------------------------------------
# Escritura y lectura
# ----------------------------------------------------------------------------------------------------------------
def escribir_json(ruta, datos) -> None:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(datos, ensure_ascii=False, indent=1, default=str) + "\n"
    with open(ruta, "w", encoding="utf-8", newline="\n") as f:
        f.write(texto)


def leer_json(ruta):
    return json.loads(Path(ruta).read_text(encoding="utf-8-sig"))


def sha256_fichero(ruta) -> str | None:
    try:
        return hashlib.sha256(Path(ruta).read_bytes()).hexdigest()
    except OSError:
        return None


# ----------------------------------------------------------------------------------------------------------------
# La foto del árbol del proyecto: nada puede aparecer ni cambiar fuera de `carpeta` (contrato 8: la base de pruebas
# va SIEMPRE en la carpeta temporal, nunca la del proyecto)
# ----------------------------------------------------------------------------------------------------------------
NO_CUENTAN_DIRS = {".git", "__pycache__", "node_modules", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".hypothesis",
                   ".tox", ".nox"}
TOPE_FOTO = 200_000


def foto_arbol(raiz, excluir=()) -> dict | None:
    """{ruta relativa: (tamaño, mtime_ns)} de los ficheros bajo `raiz`, sin las carpetas de `excluir` (la temporal,
    la de los resultados), los entornos virtuales, .git y las cachés del intérprete (__pycache__, *.pyc: no son
    datos del proyecto). None si hay más de TOPE_FOTO ficheros (no se puede vigilar: quien llama lo dice)."""
    raiz = Path(raiz).resolve()
    fuera = [Path(e).resolve() for e in excluir if e]
    foto = {}
    for actual, dirs, ficheros in os.walk(raiz):
        a = Path(actual)
        if (a / "pyvenv.cfg").exists() or any(a == e or e in a.parents for e in fuera):
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d not in NO_CUENTAN_DIRS and (a / d).resolve() not in fuera]
        for f in ficheros:
            if f.endswith((".pyc", ".pyo")):
                continue
            p = a / f
            try:
                st = p.stat()
            except OSError:
                continue
            foto[p.relative_to(raiz).as_posix()] = (st.st_size, st.st_mtime_ns)
            if len(foto) > TOPE_FOTO:
                return None
    return foto


def cambios_arbol(antes, despues) -> list:
    """Lo que apareció, cambió o desapareció entre dos fotos: ["aparece x", "cambia y", "desaparece z"]."""
    if antes is None or despues is None:
        return []
    out = [f"aparece {k}" for k in sorted(set(despues) - set(antes))]
    out += [f"cambia {k}" for k in sorted(set(antes) & set(despues)) if antes[k] != despues[k]]
    out += [f"desaparece {k}" for k in sorted(set(antes) - set(despues))]
    return out


def publico(fila: dict) -> dict:
    """Quita las claves internas (las que empiezan por «_») antes de escribir."""
    return {k: v for k, v in fila.items() if not k.startswith("_")}


# ----------------------------------------------------------------------------------------------------------------
# Patrones de ruta de la ficha (sintaxis de Starlette; «*» al final vale por cualquier resto)
# ----------------------------------------------------------------------------------------------------------------
def _regex_patron(patron: str) -> re.Pattern:
    comodin = patron.endswith("*")
    base = patron[:-1] if comodin else patron
    partes = re.split(r"(\{[^{}]+\})", base)
    rx = "".join("[^/]+" if (p.startswith("{") and p.endswith("}")) else re.escape(p) for p in partes)
    return re.compile("^" + rx + (".*" if comodin else "") + "$")


def coincide_ruta(patron: str, ruta: str) -> bool:
    """`ruta` es el patrón de la aplicación (`/pedidos/{id}`) o una ruta rellena (`/pedidos/3`). Los nombres de los
    parámetros no tienen que coincidir: `{id}` en la ficha casa con `{pedido_id}` en la aplicación."""
    if patron == ruta:
        return True
    ruta_norm = re.sub(r"\{[^{}]+\}", "X", ruta)
    return bool(_regex_patron(patron).match(ruta) or _regex_patron(patron).match(ruta_norm))


def ruta_de_ficha(filas: list, metodo: str, patron: str):
    """La fila de la aplicación para una ruta de la ficha: con los parámetros en los mismos sitios antes que una
    literal que también case (`/users/{user_id}` es `/users/{id}`, no `/users/me`)."""
    candidatas = [f for f in filas if f["metodo"] == metodo and coincide_ruta(patron, f["ruta"])]
    forma = re.sub(r"\{[^{}]+\}", "{}", patron)
    exactas = [f for f in candidatas if re.sub(r"\{[^{}]+\}", "{}", f["ruta"]) == forma]
    return (exactas or candidatas or [None])[0]


def coincide_metodo(patron: str, metodo: str) -> bool:
    return (patron or "*").upper() in ("*", metodo.upper())


def coincide_entrada(entrada: dict, metodo: str, ruta: str) -> bool:
    return coincide_metodo(entrada.get("metodo", "*"), metodo) and coincide_ruta(entrada.get("ruta", ""), ruta)


def especificidad(entrada: dict) -> tuple:
    """Para elegir el patrón que manda: más texto literal antes del comodín, sin comodín y método concreto."""
    ruta = entrada.get("ruta", "")
    literal = len(re.sub(r"\{[^{}]+\}", "", ruta.rstrip("*")))
    return (not ruta.endswith("*"), literal, (entrada.get("metodo") or "*") != "*")


# ----------------------------------------------------------------------------------------------------------------
# La ficha (contrato 8)
# ----------------------------------------------------------------------------------------------------------------
class ErrorFicha(Exception):
    """La ficha no cumple el contrato 8: las comprobaciones salen NO COMPROBADO (código 3)."""


def leer_ficha(ruta) -> dict:
    """Lee `proyecto.json` con utf-8-sig y comprueba los campos fijos. No mira `confirmada` (lo decide quien llama).
    Lo que falta de `produccion` y `limites` queda en None (la comprobación sale NO COMPROBADO)."""
    try:
        f = leer_json(ruta)
    except FileNotFoundError:
        raise ErrorFicha(f"no está la ficha {ruta}")
    except (ValueError, OSError) as e:
        raise ErrorFicha(f"la ficha no se puede leer: {type(e).__name__}: {e}")
    if not isinstance(f, dict):
        raise ErrorFicha("la ficha no es un objeto JSON")
    if f.get("version") != 1:
        raise ErrorFicha(f"versión de ficha desconocida: {f.get('version')!r} (se espera 1)")
    if f.get("framework") not in FRAMEWORKS:
        raise ErrorFicha(f"framework {f.get('framework')!r}: tiene que ser django, flask o fastapi")
    roles = f.get("roles")
    if not isinstance(roles, list) or not roles:
        raise ErrorFicha("«roles» vacía o ausente: tiene que empezar por «anonimo»")
    if roles[0] != "anonimo" or len(set(roles)) != len(roles) or not all(isinstance(r, str) and r for r in roles):
        raise ErrorFicha(f"«roles» tiene que empezar por «anonimo» y no repetir nombres: {roles}")
    for clave in ("rutas_publicas", "acceso_esperado", "recursos_con_dueno", "rutas_excluidas", "recursos_sin_dueno"):
        v = f.get(clave, [])
        if v is None:
            v = []
        if not isinstance(v, list):
            raise ErrorFicha(f"«{clave}» tiene que ser una lista")
        for e in v:
            if not isinstance(e, dict):
                raise ErrorFicha(f"«{clave}»: cada entrada es un objeto: {e!r}")
            if clave not in ("recursos_con_dueno", "recursos_sin_dueno") and not isinstance(e.get("ruta"), str):
                raise ErrorFicha(f"«{clave}»: entrada sin «ruta»: {e!r}")
        f[clave] = v
    for e in f["acceso_esperado"]:
        if not isinstance(e.get("roles"), list):
            raise ErrorFicha(f"«acceso_esperado»: entrada sin lista «roles»: {e!r}")
        desconocidos = [r for r in e["roles"] if r not in roles]
        if desconocidos:
            raise ErrorFicha(f"«acceso_esperado»: roles que no están en «roles»: {desconocidos}")
    for clave in ("recursos_con_dueno", "recursos_sin_dueno"):
        for rec in f[clave]:
            if not isinstance(rec.get("nombre"), str) or not isinstance(rec.get("rutas"), list):
                raise ErrorFicha(f"«{clave}»: cada recurso lleva «nombre» y «rutas»: {rec!r}")
    prod = f.get("produccion") if isinstance(f.get("produccion"), dict) else {}
    f["produccion"] = {k: prod.get(k) for k in ("esquema", "detras_de_proxy", "hosts", "origenes_cors")}
    lim = f.get("limites") if isinstance(f.get("limites"), dict) else {}
    f["limites"] = {k: lim.get(k) for k in ("cuerpo_max_bytes", "intentos_acceso")}
    acc = f.get("acceso")
    f["acceso"] = acc if isinstance(acc, dict) and acc.get("ruta") else None
    f.setdefault("adaptador", "adaptador_seguridad.py")
    if f.get("preguntas") is not None and not (isinstance(f["preguntas"], list) and
                                               all(isinstance(p, dict) for p in f["preguntas"])):
        raise ErrorFicha("«preguntas» (opcional) tiene que ser una lista de objetos")
    return f


#: la variable con la raíz del proyecto que ponen las herramientas antes de cargar el adaptador (el adaptador de
#: partida la lee para no suponer una estructura de carpetas fija)
VAR_RAIZ = "SEGURIDAD_RAIZ"


def respuesta_invalida(p: dict, roles: list) -> str | None:
    """Por qué la respuesta de una pregunta del borrador no vale (None si vale). Se comprueba aquí, sin fiarse de
    `ficha_borrador.py --aplicar`: sin respuesta, sin aplicar, «si» sin propuesta, roles que no existen, un objeto con
    campos que no son de producción o de límites."""
    r = p.get("respuesta")
    if r in (None, "", [], {}):
        return "sin respuesta"
    tema = p.get("tema")
    prop = p.get("propuesta") or {}
    if tema in ("acceso_rol", "acceso_anonimo"):
        if r == "si" and not (prop.get("roles") or prop.get("publica")):
            return "«si» sin propuesta: di los roles o «publica»"
        if isinstance(r, list) and (not r or any(x not in roles for x in r)):
            return f"roles que no están en «roles»: {[x for x in r if x not in roles] or r}"
        if not isinstance(r, (str, list)):
            return "tiene que ser «si», «publica», «no_se» o una lista de roles"
    elif tema in ("produccion", "limites"):
        campos = {"produccion": {"esquema", "detras_de_proxy", "hosts", "origenes_cors"},
                  "limites": {"cuerpo_max_bytes", "intentos_acceso"}}[tema]
        if isinstance(r, dict) and set(r) - campos:
            return f"campos que no son de {tema}: {sorted(set(r) - campos)}"
        if not isinstance(r, dict) and r != "no_se":
            return "tiene que ser un objeto con los valores o «no_se»"
    elif tema == "recurso":
        if isinstance(r, dict) and not (r.get("nombre") and isinstance(r.get("rutas"), list)):
            return "un recurso lleva «nombre» y «rutas»"
        if not isinstance(r, (str, dict)):
            return "tiene que ser el nombre de un modelo, un recurso o «no»"
    if p.get("aplicada") is not True:
        return "contestada pero sin aplicar (ficha_borrador.py --aplicar)"
    return None


def preguntas_pendientes(ficha: dict) -> list:
    """Las preguntas del borrador (campo opcional «preguntas») sin una respuesta válida y aplicada. Una ficha
    confirmada con preguntas así es una ficha confirmada a ciegas: en_marcha no corre (código 3)."""
    roles = ficha.get("roles") or []
    return [p for p in ficha.get("preguntas") or [] if respuesta_invalida(p, roles)]


def esperado(ficha: dict, metodo: str, ruta: str):
    """("publica", None) si la ruta es pública a propósito; ("roles", [..], entrada) con el patrón más específico de
    acceso_esperado; (None, None) si ninguno la cubre (se graba en la matriz pero no se juzga: sin_expectativa)."""
    for e in ficha.get("rutas_publicas", []):
        if coincide_entrada(e, metodo, ruta):
            return "publica", None
    candidatas = [e for e in ficha.get("acceso_esperado", []) if coincide_entrada(e, metodo, ruta)]
    if not candidatas:
        return None, None
    mejor = max(candidatas, key=especificidad)
    return "roles", list(mejor.get("roles", []))


def excluida(ficha: dict, metodo: str, ruta: str) -> str | None:
    for e in ficha.get("rutas_excluidas", []):
        if coincide_entrada(e, metodo, ruta):
            return e.get("motivo") or "excluida en la ficha"
    return None


# ----------------------------------------------------------------------------------------------------------------
# El adaptador (contrato 8)
# ----------------------------------------------------------------------------------------------------------------
class ErrorAdaptador(Exception):
    """El adaptador falta, no carga o una de sus funciones falla: NO COMPROBADO con el motivo (código 3)."""


def cargar_adaptador(ruta):
    ruta = Path(ruta).resolve()
    if not ruta.exists():
        raise ErrorAdaptador(f"no está el adaptador {ruta}")
    nombre = "adaptador_seguridad_" + hashlib.sha1(str(ruta).encode()).hexdigest()[:8]
    if str(ruta.parent) not in sys.path:
        sys.path.insert(0, str(ruta.parent))
    try:
        spec = importlib.util.spec_from_file_location(nombre, str(ruta))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[nombre] = mod
        spec.loader.exec_module(mod)
    except BaseException as e:  # noqa: BLE001
        raise ErrorAdaptador(f"el adaptador no carga: {type(e).__name__}: {str(e)[:300]}")
    faltan = [n for n in FUNCIONES_ADAPTADOR if not callable(getattr(mod, n, None))]
    if faltan:
        raise ErrorAdaptador(f"al adaptador le faltan funciones del contrato 8: {', '.join(faltan)}")
    if getattr(mod, "FRAMEWORK", None) not in FRAMEWORKS:
        raise ErrorAdaptador(f"FRAMEWORK del adaptador: {getattr(mod, 'FRAMEWORK', None)!r} (django, flask o fastapi)")
    return mod


def llamar(adaptador, funcion: str, *args):
    """Llama a una función del adaptador; cualquier excepción pasa a ErrorAdaptador con el motivo."""
    try:
        return getattr(adaptador, funcion)(*args)
    except ErrorAdaptador:
        raise
    except BaseException as e:  # noqa: BLE001
        if isinstance(e, KeyboardInterrupt):
            raise
        raise ErrorAdaptador(f"{funcion}() falla: {type(e).__name__}: {str(e)[:300]}")


#: el principio de los nombres de los usuarios que se crean (S4): el verificador repite los pasos de un hallazgo con
#: otro prefijo para ver si un «arreglo» solo reconoce los usuarios de la prueba (reproducir.py --prefijo-usuarios)
PREFIJO_USUARIOS = "prueba_"


def nombre_usuario(rol: str, letra: str) -> str:
    return PREFIJO_USUARIOS + re.sub(r"[^a-z0-9]+", "_", rol.lower()).strip("_") + "_" + letra.lower()


# ----------------------------------------------------------------------------------------------------------------
# Las rutas de la aplicación cargada
# ----------------------------------------------------------------------------------------------------------------
def _flask_a_starlette(regla: str) -> str:
    return re.sub(r"<(?:[^<>:]+(?:\([^)]*\))?:)?([^<>]+)>", r"{\1}", regla)


def _django_a_starlette(texto: str, es_regex: bool = False) -> str:
    """Un trozo de patrón de Django (route `<int:pk>/` o regex `^(?P<pk>\\d+)/$`) a sintaxis de Starlette."""
    if not es_regex:
        return re.sub(r"<(?:[^<>:]+:)?([^<>]+)>", r"{\1}", texto)
    t = texto
    salida, i, n_anon = [], 0, 0
    while i < len(t):
        if t.startswith("(?P<", i):
            fin_nombre = t.index(">", i)
            nombre = t[i + 4:fin_nombre]
            j, nivel = fin_nombre + 1, 1
            while j < len(t) and nivel:
                if t[j] == "\\":
                    j += 2
                    continue
                nivel += {"(": 1, ")": -1}.get(t[j], 0)
                j += 1
            salida.append("{" + nombre + "}")
            i = j
        elif t[i] == "(" and not t.startswith("(?:", i):
            j, nivel = i + 1, 1
            while j < len(t) and nivel:
                if t[j] == "\\":
                    j += 2
                    continue
                nivel += {"(": 1, ")": -1}.get(t[j], 0)
                j += 1
            salida.append("{arg%d}" % n_anon)
            n_anon += 1
            i = j
        else:
            salida.append(t[i])
            i += 1
    t = "".join(salida)
    t = t.lstrip("^").replace("\\Z", "").rstrip("$")
    t = re.sub(r"\\(.)", r"\1", t)
    return t


def _vista_info(obj):
    """(vista "modulo:nombre", fichero absoluto, línea) de una función o clase, sin seguir decoradores ajenos."""
    if obj is None:
        return None, None, None
    real = obj
    try:
        real = inspect.unwrap(obj)
    except (ValueError, TypeError):
        pass
    nombre = getattr(real, "__qualname__", None) or getattr(type(real), "__qualname__", "?")
    modulo = getattr(real, "__module__", None) or getattr(type(real), "__module__", "?")
    fichero = linea = None
    try:
        fichero = inspect.getsourcefile(real)
        linea = inspect.getsourcelines(real)[1]
    except (TypeError, OSError):
        code = getattr(real, "__code__", None)
        if code is not None:
            fichero, linea = code.co_filename, code.co_firstlineno
    return f"{modulo}:{nombre}", fichero, linea


def _metodos_por_fuente(func) -> list[str]:
    """Métodos de una vista de función de Django que no los restringe: GET y los que nombra su código."""
    metodos = ["GET"]
    try:
        fuente = inspect.getsource(inspect.unwrap(func))
    except (OSError, TypeError, ValueError):
        return metodos
    for m in ("POST", "PUT", "PATCH", "DELETE"):
        if re.search(r"""['"]%s['"]|request\.%s\b""" % (m, m), fuente):
            metodos.append(m)
    return metodos


def _metodos_cierre(func) -> list[str] | None:
    """require_http_methods([...]), require_POST… guardan la lista en un cierre del envoltorio."""
    f, vistos = func, 0
    while f is not None and vistos < 12:
        vistos += 1
        for celda in getattr(f, "__closure__", None) or ():
            try:
                v = celda.cell_contents
            except ValueError:
                continue
            if isinstance(v, (list, tuple, set, frozenset)) and v and all(
                    isinstance(x, str) and x.upper() in METODOS + ["HEAD", "OPTIONS"] for x in v):
                return sorted({x.upper() for x in v} - {"HEAD", "OPTIONS"})
        f = getattr(f, "__wrapped__", None)
    return None


def enumerar(app, framework: str):
    """Las rutas de la aplicación ya cargada: (filas, avisos). Cada fila: metodo, ruta (Starlette), vista, fichero,
    linea, parametros, tipo ("vista" | "estatico" | "websocket" | "montada") y claves internas (_obj, _extra)."""
    if framework == "flask":
        return _enumerar_flask(app)
    if framework == "django":
        return _enumerar_django(app)
    return _enumerar_fastapi(app)


def _fila(metodo, ruta, obj, tipo="vista", extra=None, metodos_supuestos=False, nombre=None):
    vista, fichero, linea = _vista_info(obj)
    return {"metodo": metodo, "ruta": ruta, "vista": vista, "fichero": fichero, "linea": linea, "nombre": nombre,
            "parametros": re.findall(r"\{([^{}]+)\}", ruta), "tipo": tipo,
            **({"metodos_supuestos": True} if metodos_supuestos else {}), "_obj": obj, "_extra": extra}


def _enumerar_flask(app):
    filas, avisos = [], []
    for regla in app.url_map.iter_rules():
        ruta = _flask_a_starlette(regla.rule)
        obj = app.view_functions.get(regla.endpoint)
        tipo = "estatico" if regla.endpoint == "static" or regla.endpoint.endswith(".static") else "vista"
        for m in sorted((regla.methods or {"GET"}) - {"HEAD", "OPTIONS"}):
            filas.append(_fila(m, ruta, obj, tipo, {"endpoint": regla.endpoint, "regla": regla}, nombre=regla.endpoint))
    return filas, avisos


def _enumerar_django(app):
    from django.urls import URLPattern, URLResolver, get_resolver
    filas, avisos = [], []

    def recorrer(patrones, prefijo):
        for p in patrones:
            es_regex = False
            try:
                trozo = str(p.pattern)
                if hasattr(p.pattern, "_regex") and not hasattr(p.pattern, "_route"):
                    trozo, es_regex = p.pattern._regex, True
            except Exception:  # noqa: BLE001
                trozo = ""
            texto = prefijo + _django_a_starlette(trozo, es_regex)
            if isinstance(p, URLResolver):
                try:
                    recorrer(p.url_patterns, texto)
                except Exception as e:  # noqa: BLE001
                    avisos.append(f"no se pudo recorrer {texto}: {type(e).__name__}: {e}")
                continue
            if not isinstance(p, URLPattern):
                avisos.append(f"entrada desconocida en las URL: {type(p).__name__} en {texto}")
                continue
            cb = p.callback
            ruta = "/" + texto.lstrip("/")
            clase = getattr(cb, "view_class", None) or getattr(cb, "cls", None)
            supuestos = False
            if getattr(cb, "actions", None):
                metodos = sorted({m.upper() for m in cb.actions} - {"HEAD", "OPTIONS"})
            elif clase is not None:
                nombres = getattr(clase, "http_method_names", ["get", "post", "put", "patch", "delete"])
                metodos = sorted({m.upper() for m in nombres if m not in ("head", "options", "trace")
                                  and callable(getattr(clase, m, None))})
                cierre = getattr(clase, "_metodos_wrapped", None)
                if cierre:
                    metodos = cierre
            else:
                metodos = _metodos_cierre(cb)
                if metodos is None:
                    metodos = _metodos_por_fuente(cb)
                    supuestos = True
            obj = clase if clase is not None and not getattr(cb, "actions", None) else cb
            if getattr(cb, "actions", None):
                obj = cb
            for m in metodos or ["GET"]:
                filas.append(_fila(m, ruta, obj, "vista", {"callback": cb, "patron": p}, supuestos,
                                   nombre=getattr(p, "name", None)))

    try:
        resolver = get_resolver()
        recorrer(resolver.url_patterns, "")
    except Exception as e:  # noqa: BLE001
        avisos.append(f"no se pudo recorrer el resolvedor de Django: {type(e).__name__}: {e}")
    return filas, avisos


def _enumerar_fastapi(app):
    filas, avisos = [], []

    def hoja(ruta_txt, metodos, endpoint, dependant, nombre, extra):
        for m in sorted((set(metodos or ["GET"])) - {"HEAD", "OPTIONS"}):
            filas.append(_fila(m, ruta_txt, endpoint, "vista", dict(extra, dependant=dependant), nombre=nombre))

    def recorrer(rutas, prefijo, deps_heredadas):
        for r in rutas:
            tipo = type(r).__name__
            if hasattr(r, "effective_candidates"):            # FastAPI >= 0.16x: _IncludedRouter
                try:
                    recorrer_incluido(r)
                except Exception as e:  # noqa: BLE001
                    avisos.append(f"router incluido que no sé recorrer: {type(e).__name__}: {e}")
                continue
            if hasattr(r, "original_router") and hasattr(r, "include_context"):
                ctx = r.include_context
                recorrer(r.original_router.routes, prefijo + (getattr(ctx, "prefix", "") or ""),
                         list(deps_heredadas) + list(getattr(ctx, "dependencies", None) or []))
                continue
            if not hasattr(r, "path"):
                avisos.append(f"entrada de app.routes que no sé recorrer: {type(r).__module__}.{tipo}")
                continue
            ruta = prefijo + r.path
            if tipo == "Mount":
                sub = getattr(r, "app", None)
                if getattr(sub, "routes", None):
                    recorrer(sub.routes, ruta, deps_heredadas)
                else:
                    filas.append(_fila("GET", ruta.rstrip("/") + "/{path}", sub, "estatico" if "Static" in
                                       type(sub).__name__ else "montada", {}, nombre=getattr(r, "name", None)))
                continue
            if "WebSocket" in tipo:
                filas.append(_fila("WEBSOCKET", ruta, getattr(r, "endpoint", None), "websocket", {}))
                continue
            hoja(ruta, getattr(r, "methods", None), getattr(r, "endpoint", None), getattr(r, "dependant", None),
                 getattr(r, "name", None), {"ruta_obj": r, "deps_heredadas": list(deps_heredadas)})

    def recorrer_incluido(incluido):
        for c in incluido.effective_candidates():
            if hasattr(c, "effective_candidates"):
                recorrer_incluido(c)
                continue
            original = getattr(c, "original_route", None)
            tipo = type(original).__name__ if original is not None else ""
            if "WebSocket" in tipo:
                filas.append(_fila("WEBSOCKET", c.path or "", getattr(c, "endpoint", None), "websocket", {}))
                continue
            ruta = getattr(c, "path", "") or getattr(getattr(c, "starlette_route", None), "path", "")
            metodos = getattr(c, "methods", None) or getattr(getattr(c, "starlette_route", None), "methods", None)
            endpoint = getattr(c, "endpoint", None) or getattr(original, "endpoint", None)
            hoja(ruta, metodos, endpoint, getattr(c, "dependant", None), getattr(c, "name", None),
                 {"ruta_obj": c, "deps_heredadas": []})

    recorrer(getattr(app, "routes", []), "", [])
    # FastAPI >= 0.16x: app.frontend() y otras rutas de baja prioridad no están en app.routes
    for r in getattr(getattr(app, "router", None), "_low_priority_routes", None) or []:
        ruta = getattr(r, "path", None) or getattr(r, "path_format", None) or "/"
        filas.append(_fila("GET", ruta.rstrip("/") + "/{path}", getattr(r, "app", r), "estatico", {},
                           nombre=type(r).__name__))
    return filas, avisos


#: parámetros que son un sufijo de formato conocido (DRF `format_suffix_patterns`: `/x.{format}`) y su valor por
#: defecto (S3): se rellenan con «json» si nadie da otro valor
SUFIJOS_FORMATO = {"format": "json"}
RE_SUFIJO_FORMATO = re.compile(r"\.?\{(?:format)(?::[^{}]*)?\}/?$")


def sin_sufijo_formato(ruta: str) -> str:
    """La ruta sin su sufijo de formato («/notas/{pk}.{format}» → «/notas/{pk}»), para casarla con la ficha."""
    return RE_SUFIJO_FORMATO.sub("", ruta) or "/"


def parametros_de_recurso(params: list) -> list:
    return [p for p in params if p.split(":")[0] not in SUFIJOS_FORMATO]


def rellenar(ruta: str, valores: dict) -> tuple[str | None, list[str]]:
    """La ruta con sus parámetros rellenos con `valores`; si la ruta tiene un único parámetro (sin contar un sufijo de
    formato) y `valores` trae «id», vale para él; un sufijo de formato sin valor se rellena con «json». Devuelve
    (ruta rellena o None, parámetros sin valor)."""
    params = re.findall(r"\{([^{}]+)\}", ruta)
    propios = parametros_de_recurso(params)
    faltan, out = [], ruta
    for p in params:
        nombre = p.split(":")[0]
        v = valores.get(nombre)
        if v is None and nombre in SUFIJOS_FORMATO:
            v = SUFIJOS_FORMATO[nombre]
        if v is None and len(propios) == 1:
            v = valores.get("id")
        if v is None:
            faltan.append(nombre)
            continue
        out = out.replace("{" + p + "}", urllib.parse.quote(str(v), safe=""))
    return (None if faltan else out), faltan


# ----------------------------------------------------------------------------------------------------------------
# Respuestas y cookies
# ----------------------------------------------------------------------------------------------------------------
def parse_set_cookie(texto: str) -> dict:
    partes = [p.strip() for p in texto.split(";")]
    nombre, _, valor = partes[0].partition("=")
    attrs = {}
    for p in partes[1:]:
        if not p:
            continue
        k, igual, v = p.partition("=")
        attrs[k.strip().lower()] = v.strip() if igual else True
    return {"nombre": nombre.strip(), "valor": valor.strip().strip('"'), "atributos": attrs, "texto": texto}


class Respuesta:
    def __init__(self, codigo=None, cabeceras=None, cuerpo=b"", error=None, via="cliente"):
        self.codigo = codigo
        self.cabeceras = list(cabeceras or [])
        self.cuerpo = cuerpo or b""
        self.error = error
        self.via = via
        self.cambio_bd = None
        self.tablas_cambiadas = []

    def cabecera(self, nombre: str):
        n = nombre.lower()
        for k, v in self.cabeceras:
            if k.lower() == n:
                return v
        return None

    def todas(self, nombre: str) -> list:
        n = nombre.lower()
        return [v for k, v in self.cabeceras if k.lower() == n]

    @property
    def texto(self) -> str:
        return self.cuerpo.decode("utf-8", "replace")

    @property
    def tipo(self) -> str:
        return (self.cabecera("content-type") or "").split(";")[0].strip().lower()

    @property
    def ubicacion(self):
        return self.cabecera("location")

    @property
    def set_cookies(self) -> list:
        return [parse_set_cookie(v) for v in self.todas("set-cookie")]

    def json(self):
        try:
            return json.loads(self.cuerpo.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    def resumen(self, n=300) -> str:
        if self.error:
            return f"error de la aplicación: {self.error}"
        loc = f", Location: {self.ubicacion}" if self.ubicacion else ""
        return (f"{self.codigo} ({self.tipo or 'sin tipo'}, {len(self.cuerpo)} bytes{loc}): "
                + self.texto[:n].replace("\r", " ").replace("\n", " "))


RE_ACCION_ACCESO = re.compile(r"(login|signin|sign_in|sign-in|acceso|entrar|iniciar|auth|session)", re.I)


def pide_credenciales(resp: Respuesta, ruta_acceso: str | None = None, ruta_pedida: str | None = None) -> bool:
    """La página de acceso en vez del contenido: un formulario con contraseña que envía al acceso (su «action» es la
    ruta de acceso o tiene nombre de acceso; sin «action», solo si la ruta pedida es la de acceso). Un formulario con
    contraseña de otra cosa (crear un usuario, la configuración del correo) es contenido."""
    if not (resp.codigo and 200 <= resp.codigo < 300):
        return False
    texto = resp.texto
    if not re.search(r"""<input[^>]+type\s*=\s*["']?password""", texto, re.I):
        return False
    pedida = (ruta_pedida or "").split("?")[0].rstrip("/")
    acceso = (ruta_acceso or "").rstrip("/")
    if acceso and pedida == acceso:
        return False                                   # la propia página de acceso es su contenido
    for accion in re.findall(r"""<form\b[^>]*\baction\s*=\s*["']([^"']*)["']""", texto, re.I):
        destino = urllib.parse.urlsplit(html.unescape(accion)).path.rstrip("/")
        if (acceso and destino == acceso) or RE_ACCION_ACCESO.search(destino):
            return True
    return False


def redirige_al_acceso(resp: Respuesta, ruta_acceso: str | None) -> bool:
    if not resp.codigo or resp.codigo not in (301, 302, 303, 307, 308) or not resp.ubicacion:
        return False
    destino = urllib.parse.urlsplit(resp.ubicacion).path.lower()
    if ruta_acceso and destino.rstrip("/") == ruta_acceso.lower().rstrip("/"):
        return True
    return bool(re.search(r"(login|signin|sign_in|sign-in|acceso|entrar|iniciar|auth|session/new)", destino))


# ----------------------------------------------------------------------------------------------------------------
# Tokens CSRF de un formulario
# ----------------------------------------------------------------------------------------------------------------
_RE_INPUT = re.compile(r"<input\b[^>]*>", re.I)
_RE_ATTR = re.compile(r"""([\w:-]+)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""")


def campos_ocultos(texto: str) -> dict:
    """Los <input type="hidden"> de una página: {nombre: valor}."""
    out = {}
    for m in _RE_INPUT.finditer(texto or ""):
        attrs = {k.lower(): html.unescape(v.strip("\"'")) for k, v in _RE_ATTR.findall(m.group(0))}
        if attrs.get("type", "").lower() == "hidden" and attrs.get("name"):
            out.setdefault(attrs["name"], attrs.get("value", ""))
    return out


RE_NOMBRE_CSRF = re.compile(r"(csrf|xsrf|nonce|authenticity|_token$|^token$)", re.I)
CABECERAS_CSRF = ["X-CSRFToken", "X-CSRF-Token", "CSRF-Token", "X-XSRF-TOKEN"]


def token_csrf(texto: str, cookies: dict) -> tuple[dict, dict]:
    """(campos del formulario, cabeceras) con el token CSRF que se ve en una página o en las cookies. Vacíos si no
    hay ninguno."""
    campos = {k: v for k, v in campos_ocultos(texto).items() if RE_NOMBRE_CSRF.search(k)}
    valor = next(iter(campos.values()), None)
    if not valor:
        m = re.search(r"""<meta[^>]+name\s*=\s*["'][^"']*csrf[^"']*["'][^>]*content\s*=\s*["']([^"']+)""", texto or "",
                      re.I) or re.search(r"""(?:csrfNonce|csrf_token|csrfToken)['"]?\s*[:=]\s*["']([^"']{8,})["']""",
                                         texto or "")
        if m:
            valor = m.group(1)
    if not valor:
        for nombre, v in (cookies or {}).items():
            if re.search(r"(csrf|xsrf)", nombre, re.I) and v:
                valor = v
                break
    cabeceras = {c: valor for c in CABECERAS_CSRF} if valor else {}
    return campos, cabeceras


# ----------------------------------------------------------------------------------------------------------------
# Clientes de pruebas
# ----------------------------------------------------------------------------------------------------------------
def _codificar_cuerpo(cuerpo=None, cuerpo_json=None, relleno=None) -> tuple[bytes | None, str | None]:
    if cuerpo_json is not None:
        return json.dumps(cuerpo_json).encode(), "application/json"
    datos = dict(cuerpo or {})
    if relleno:
        datos[relleno.get("campo", "relleno")] = "a" * int(relleno.get("bytes", 0))
    if cuerpo is None and not relleno:
        return None, None
    return urllib.parse.urlencode(datos, doseq=True).encode(), "application/x-www-form-urlencoded"


class Cliente:
    """Un cliente de pruebas nuevo (sin sesión) del framework. `crudo` es el objeto que recibe `entrar()`."""

    def __init__(self, ctx, csrf_estricto=False):
        self.ctx = ctx
        self.fw = ctx.framework
        if self.fw == "flask":
            self.crudo = ctx.app.test_client()
        elif self.fw == "django":
            from django.test import Client as _Cliente
            self.crudo = _Cliente(enforce_csrf_checks=csrf_estricto, raise_request_exception=False)
        else:
            self.crudo = ctx.cliente_fastapi()

    # lo que deja `entrar` en el cliente
    def cookies(self) -> dict:
        c = self.crudo
        if self.fw == "flask":
            jar = getattr(c, "_cookies", None)
            if isinstance(jar, dict):
                return {getattr(v, "key", k[-1]): getattr(v, "value", "") for k, v in jar.items()}
            cj = getattr(c, "cookie_jar", None)
            return {ck.name: ck.value for ck in cj} if cj is not None else {}
        if self.fw == "django":
            return {k: m.value for k, m in c.cookies.items()}
        return {ck.name: ck.value for ck in c.cookies.jar}

    def cabeceras_fijas(self) -> dict:
        c = self.crudo
        if self.fw == "flask":
            base = getattr(c, "environ_base", {}) or {}
            return {k[5:].replace("_", "-").title(): v for k, v in base.items() if k.startswith("HTTP_")}
        if self.fw == "django":
            return {k[5:].replace("_", "-").title(): v for k, v in (c.defaults or {}).items() if k.startswith("HTTP_")}
        return {k: v for k, v in c.headers.items() if k.lower() not in self.ctx.cabeceras_fastapi_base}

    def tipo_sesion(self) -> str:
        """"cabecera" (Authorization u otra cabecera fija), "cookie" o "ninguna"."""
        if any(k.lower() in ("authorization", "x-api-key", "x-auth-token", "api-key") or "token" in k.lower()
               for k in self.cabeceras_fijas()):
            return "cabecera"
        return "cookie" if self.cookies() else "ninguna"

    def pedir(self, metodo, ruta, cabeceras=None, cuerpo=None, cuerpo_json=None, relleno=None, https=False,
              crudo_bytes=None, tipo_contenido=None) -> Respuesta:
        cabeceras = dict(cabeceras or {})
        datos, tipo = _codificar_cuerpo(cuerpo, cuerpo_json, relleno)
        if crudo_bytes is not None:
            datos, tipo = crudo_bytes, tipo_contenido or "application/octet-stream"
        if tipo and not any(k.lower() == "content-type" for k in cabeceras):
            cabeceras["Content-Type"] = tipo
        funcion = {"flask": self._pedir_flask, "django": self._pedir_django}.get(self.fw, self._pedir_fastapi)

        def hacer():
            try:
                return funcion(metodo, ruta, cabeceras, datos, https)
            except Exception as e:  # noqa: BLE001
                return Respuesta(error=f"{type(e).__name__}: {str(e)[:300]}")
        return self.ctx.con_tope(hacer)

    def _pedir_flask(self, metodo, ruta, cabeceras, datos, https):
        r = self.crudo.open(ruta, method=metodo, headers=list(cabeceras.items()), data=datos,
                            base_url="https://localhost" if https else "http://localhost", follow_redirects=False)
        try:
            cuerpo = r.get_data()
        finally:
            r.close()
        return Respuesta(r.status_code, list(r.headers.items()), cuerpo)

    def _pedir_django(self, metodo, ruta, cabeceras, datos, https):
        extra = {}
        tipo = None
        for k, v in cabeceras.items():
            if k.lower() == "content-type":
                tipo = v
                continue
            clave = "HTTP_" + k.upper().replace("-", "_")
            extra[clave] = v
        ruta_p, _, consulta = ruta.partition("?")
        if consulta:
            extra["QUERY_STRING"] = consulta
        r = self.crudo.generic(metodo, ruta_p, data=datos or b"", content_type=tipo or "application/octet-stream",
                               secure=https, **extra)
        cuerpo = b"".join(r.streaming_content) if getattr(r, "streaming", False) else r.content
        cabs = list(r.items())
        for m in r.cookies.values():
            cabs.append(("Set-Cookie", m.OutputString()))
        # el cliente de pruebas de Django desconecta close_old_connections de request_finished: la conexión de este
        # hilo de trabajo quedaría abierta y, si reiniciar() sustituye el fichero de la base, leería datos viejos
        # (sesiones que «no existen»). Se cierra aquí, como al acabar una petición de verdad.
        if not getattr(self, "_conservar_conexion", False):
            try:
                from django.db import connections
                connections.close_all()
            except Exception:  # noqa: BLE001
                pass
        return Respuesta(r.status_code, cabs, cuerpo)

    def _pedir_fastapi(self, metodo, ruta, cabeceras, datos, https):
        base = "https://testserver" if https else "http://testserver"
        r = self.crudo.request(metodo, base + ruta, headers=cabeceras, content=datos, follow_redirects=False)
        return Respuesta(r.status_code, list(r.headers.multi_items()), r.content)


class Contexto:
    """La aplicación servida por el adaptador: preparar(carpeta) + aplicacion(), los clientes y la base."""

    def __init__(self, adaptador, carpeta, framework=None):
        self.adaptador = adaptador
        self.carpeta = Path(carpeta)
        self.framework = framework or adaptador.FRAMEWORK
        self.app = None
        self._fastapi = None
        self._fastapi_ctx = None
        self.cabeceras_fastapi_base = set()
        self.ficheros_bd = []
        self.tope_peticion = float(os.environ.get("EN_MARCHA_TOPE_PETICION", "60"))
        self._ejecutor = None
        self.peticiones_cortadas = []

    def con_tope(self, funcion):
        """Cada petición corre en un hilo de trabajo con un tope: una ruta que no termina (un flujo de eventos, un
        bucle) da una respuesta con «error» en vez de colgar la pasada. El hilo colgado se abandona y la siguiente
        petición va a un hilo nuevo."""
        import concurrent.futures as cf
        if self._ejecutor is None:
            self._ejecutor = cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="en_marcha")
        futuro = self._ejecutor.submit(funcion)
        try:
            return futuro.result(timeout=self.tope_peticion)
        except cf.TimeoutError:
            self._ejecutor.shutdown(wait=False)
            self._ejecutor = None
            self.peticiones_cortadas.append(self.tope_peticion)
            return Respuesta(error=f"pasó el tope de {self.tope_peticion:g} s por petición (¿una respuesta que no "
                                   "termina, como un flujo de eventos?)")

    def arrancar(self):
        self.carpeta.mkdir(parents=True, exist_ok=True)
        llamar(self.adaptador, "preparar", str(self.carpeta))
        self.app = llamar(self.adaptador, "aplicacion")
        if self.app is None:
            raise ErrorAdaptador("aplicacion() devolvió None")
        if self.framework == "django":
            try:
                from django.conf import settings
                from django.test.utils import setup_test_environment
                setup_test_environment(debug=settings.DEBUG)
            except RuntimeError:
                pass                                   # ya estaba puesto
        self.ficheros_bd = ficheros_sqlite(self.carpeta)
        return self.app

    def cliente_fastapi(self):
        if self._fastapi is None:
            from fastapi.testclient import TestClient
            self._fastapi = TestClient(self.app, raise_server_exceptions=False)
            self._fastapi_ctx = self._fastapi.__enter__()        # con «with»: el lifespan corre una vez
            self.cabeceras_fastapi_base = {k.lower() for k in self._fastapi.headers}
        c = self._fastapi
        c.cookies.clear()
        for k in list(c.headers):
            if k.lower() not in self.cabeceras_fastapi_base:
                del c.headers[k]
        return c

    def cliente(self, csrf_estricto=False) -> Cliente:
        return Cliente(self, csrf_estricto)

    def cerrar(self):
        if self._ejecutor is not None:
            self._ejecutor.shutdown(wait=False)
            self._ejecutor = None
        if self._fastapi is not None:
            try:
                self._fastapi.__exit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
            self._fastapi = None

    # la base
    def huella(self):
        f = getattr(self.adaptador, "huella_bd", None)
        if callable(f):
            try:
                return {"adaptador": f()}
            except Exception:  # noqa: BLE001
                return None
        if not self.ficheros_bd:
            self.ficheros_bd = ficheros_sqlite(self.carpeta)
        if not self.ficheros_bd:
            return None
        return huella_bd(self.ficheros_bd)


# ----------------------------------------------------------------------------------------------------------------
# La base SQLite de la carpeta temporal
# ----------------------------------------------------------------------------------------------------------------
def ficheros_sqlite(carpeta) -> list:
    out = []
    carpeta = Path(carpeta)
    if not carpeta.exists():
        return out
    for f in sorted(carpeta.rglob("*")):
        if not f.is_file() or f.name.endswith(("-wal", "-shm", "-journal")) or len(f.relative_to(carpeta).parts) > 4:
            continue
        try:
            with open(f, "rb") as fh:
                if fh.read(16) == b"SQLite format 3\x00":
                    out.append(f)
        except OSError:
            continue
    return out


def huella_bd(ficheros) -> dict | None:
    """{fichero:tabla: sha1 de sus filas}. None si alguna no se puede leer (la comprobación sale NO COMPROBADO)."""
    out = {}
    for f in ficheros:
        try:
            con = sqlite3.connect(Path(f).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        except sqlite3.Error:
            return None
        try:
            tablas = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            for t in tablas:
                h = hashlib.sha1()
                filas = con.execute('SELECT * FROM "%s"' % t.replace('"', '""')).fetchall()
                for fila in sorted(repr(x) for x in filas):
                    h.update(fila.encode("utf-8", "replace"))
                out[f"{Path(f).name}:{t}"] = f"{len(filas)}:{h.hexdigest()[:16]}"
        except sqlite3.Error:
            return None
        finally:
            con.close()
    return out


def tablas_cambiadas(antes, despues, ignorar=()) -> list | None:
    if antes is None or despues is None:
        return None
    claves = set(antes) | set(despues)
    return sorted(k for k in claves if antes.get(k) != despues.get(k) and k not in ignorar)


# ----------------------------------------------------------------------------------------------------------------
# Sesiones de usuario (crear el usuario y entrar)
# ----------------------------------------------------------------------------------------------------------------
class Estado:
    """El estado de la base para una celda: reiniciar() y crear, en orden fijo, los usuarios y recursos que pide. Si
    la base no cambió desde la última vez (huella igual) y pide lo mismo, no se reinicia (mismo contenido)."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.actual = None
        self.huella_limpia = None
        self.usuarios = {}
        self.recursos = {}
        self.reinicios = 0

    def asegurar(self, usuarios=(), recursos=()):
        """usuarios: [(rol, letra)]; recursos: [(recurso, (rol, letra) o None)]. Devuelve la huella limpia."""
        clave = (tuple(usuarios), tuple(recursos))
        if self.actual == clave and self.huella_limpia is not None and self.ctx.huella() == self.huella_limpia:
            return self.huella_limpia
        llamar(self.ctx.adaptador, "reiniciar")
        self.reinicios += 1
        self.usuarios, self.recursos = {}, {}
        for rol, letra in usuarios:
            u = llamar(self.ctx.adaptador, "crear_usuario", rol, nombre_usuario(rol, letra))
            if not isinstance(u, dict):
                raise ErrorAdaptador(f"crear_usuario({rol!r}) no devolvió un dict: {u!r}")
            self.usuarios[(rol, letra)] = u
        for recurso, dueno in recursos:
            if dueno is not None and dueno not in self.usuarios:
                rol, letra = dueno
                self.usuarios[dueno] = llamar(self.ctx.adaptador, "crear_usuario", rol, nombre_usuario(rol, letra))
            d = llamar(self.ctx.adaptador, "crear_recurso", recurso, self.usuarios.get(dueno) if dueno else None)
            if not isinstance(d, dict):
                raise ErrorAdaptador(f"crear_recurso({recurso!r}) no devolvió un dict: {d!r}")
            self.recursos[(recurso, dueno)] = d
        self.actual = clave
        self.huella_limpia = self.ctx.huella()
        return self.huella_limpia

    def sucio(self):
        self.actual = None

    def sesion(self, rol, letra="A", csrf_estricto=False) -> Cliente:
        c = self.ctx.cliente(csrf_estricto)
        if rol != "anonimo":
            u = self.usuarios.get((rol, letra))
            if u is None:
                raise ErrorAdaptador(f"falta el usuario {rol}/{letra} en el estado")
            llamar(self.ctx.adaptador, "entrar", c.crudo, u)
        return c


# ----------------------------------------------------------------------------------------------------------------
# Servidor local en un hilo (dentro del corte de red del proceso)
# ----------------------------------------------------------------------------------------------------------------
def puerto_libre(puertos) -> int | None:
    for p in puertos:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", int(p)))
            return int(p)
        except OSError:
            continue
        finally:
            s.close()
    return None


class Servidor:
    """El servidor de verdad de cada framework, solo en 127.0.0.1 y en un hilo del mismo proceso (así queda bajo el
    corte de red): Werkzeug para Flask (con el depurador si `depurador`), el WSGIServer de Django y uvicorn para
    FastAPI. Si no arranca, `error` dice por qué."""

    def __init__(self, app, framework, puertos, depurador=False):
        self.app, self.framework, self.depurador = app, framework, depurador
        self.puerto = None
        self.error = None
        self._srv = None
        self._hilo = None
        self.puertos = puertos

    def arrancar(self, tope=20):
        self.puerto = puerto_libre(self.puertos)
        if self.puerto is None:
            self.error = f"ningún puerto libre en {list(self.puertos)}"
            return False
        try:
            if self.framework == "flask":
                from werkzeug.serving import make_server
                app = self.app
                if self.depurador:
                    from werkzeug.debug import DebuggedApplication
                    app = DebuggedApplication(self.app, evalex=True)
                self._srv = make_server("127.0.0.1", self.puerto, app, threaded=True)
                self._hilo = threading.Thread(target=self._srv.serve_forever, daemon=True)
            elif self.framework == "django":
                from django.core.servers.basehttp import WSGIRequestHandler, WSGIServer

                class _Callado(WSGIRequestHandler):
                    def log_message(self, *a, **k):
                        pass

                self._srv = WSGIServer(("127.0.0.1", self.puerto), _Callado, ipv6=False)
                self._srv.set_app(self.app)
                self._hilo = threading.Thread(target=self._srv.serve_forever, daemon=True)
            else:
                import uvicorn
                cfg = uvicorn.Config(self.app, host="127.0.0.1", port=self.puerto, log_level="critical",
                                     lifespan="auto", access_log=False)
                self._srv = uvicorn.Server(cfg)
                self._hilo = threading.Thread(target=self._srv.run, daemon=True)
            self._hilo.start()
        except Exception as e:  # noqa: BLE001
            self.error = f"{type(e).__name__}: {str(e)[:300]}"
            return False
        t0 = time.time()
        while time.time() - t0 < tope:
            if self.framework == "fastapi" and not getattr(self._srv, "started", False):
                if not self._hilo.is_alive():
                    self.error = "uvicorn terminó al arrancar"
                    return False
                time.sleep(0.05)
                continue
            try:
                with socket.create_connection(("127.0.0.1", self.puerto), timeout=1):
                    return True
            except OSError:
                time.sleep(0.05)
        self.error = f"no responde en {tope} s"
        return False

    def pedir(self, metodo, ruta, cabeceras=None, cuerpo=None, cuerpo_json=None, relleno=None, tope=30) -> Respuesta:
        datos, tipo = _codificar_cuerpo(cuerpo, cuerpo_json, relleno)
        cab = dict(cabeceras or {})
        if tipo and not any(k.lower() == "content-type" for k in cab):
            cab["Content-Type"] = tipo
        if not any(k.lower() == "host" for k in cab):
            # el mismo Host que el cliente de pruebas, para que la respuesta sea comparable con la de la matriz
            cab["Host"] = "localhost" if self.framework == "flask" else "testserver"
        try:
            con = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=tope)
            try:
                con.putrequest(metodo, ruta, skip_host=any(k.lower() == "host" for k in cab),
                               skip_accept_encoding=True)
                for k, v in cab.items():
                    con.putheader(k, v)
                if datos is not None:
                    con.putheader("Content-Length", str(len(datos)))
                con.endheaders(datos)
                r = con.getresponse()
                cuerpo_r = r.read()
                return Respuesta(r.status, r.getheaders(), cuerpo_r, via="servidor")
            finally:
                con.close()
        except Exception as e:  # noqa: BLE001
            return Respuesta(error=f"{type(e).__name__}: {str(e)[:300]}", via="servidor")

    def parar(self):
        try:
            if self.framework == "fastapi" and self._srv is not None:
                self._srv.should_exit = True
            elif self._srv is not None:
                self._srv.shutdown()
                self._srv.server_close()
            if self._hilo is not None:
                self._hilo.join(10)
        except Exception:  # noqa: BLE001
            pass


def cabeceras_de_sesion(cliente: Cliente) -> dict:
    """Las cabeceras para pedir al servidor de verdad con la sesión que dejó `entrar` en el cliente de pruebas."""
    cab = dict(cliente.cabeceras_fijas())
    cookies = cliente.cookies()
    if cookies:
        cab["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    return cab


# ----------------------------------------------------------------------------------------------------------------
# La sesión de Flask (firmada, no cifrada)
# ----------------------------------------------------------------------------------------------------------------
def decodificar_sesion_flask(valor: str):
    """El contenido de una cookie de sesión de Flask/itsdangerous, sin comprobar la firma. None si no lo es."""
    if not valor:
        return None
    v = valor.strip('"')
    comprimida = v.startswith(".")
    if comprimida:
        v = v[1:]
    carga = v.split(".")[0]
    try:
        datos = base64.urlsafe_b64decode(carga + "=" * (-len(carga) % 4))
        if comprimida:
            datos = zlib.decompress(datos)
        return json.loads(datos.decode("utf-8"))
    except (ValueError, zlib.error, UnicodeDecodeError, TypeError):
        return None


# ----------------------------------------------------------------------------------------------------------------
# Datos sensibles en una respuesta
# ----------------------------------------------------------------------------------------------------------------
RE_HASH = re.compile(r"(\$2[aby]\$\d\d\$[./A-Za-z0-9]{20,}|\$argon2(?:id|i|d)\$[^\s\"'<]{10,}|pbkdf2[_:]sha\d+[:$]\d+"
                     r"[:$][^\s\"'<]{6,}|scrypt:\d+:\d+:\d+\$[^\s\"'<]{6,}|\$pbkdf2-sha\d+\$[^\s\"'<]{10,}|"
                     r"bcrypt_sha256\$[^\s\"'<]{10,}|\$5\$[^\s\"'<]{10,}|\$6\$[^\s\"'<]{10,}|"
                     r"(?:md5|sha1|unsalted_md5|unsalted_sha1)\$[^\s\"'<$]*\$[0-9a-f]{32,40})")
#: campos que no deberían salir nunca con valor (la contraseña o su hash, el estado interno del ORM)
RE_CLAVE_SENSIBLE = re.compile(r"^(password|passwd|pwd|pass|hashed_password|password_hash|passwordhash|pass_hash|"
                               r"hash_password|contrase(n|ñ)a|contrasena_hash|clave_hash|otp_secret|totp_secret|"
                               r"mfa_secret|private_key|clave_privada|_sa_instance_state)$", re.I)
#: campos con nombre de secreto que solo cuentan si el valor tiene forma de secreto (sin espacios, 8 o más
#: caracteres y algo de entropía): «secreto»: "contenido para usuarios" no es un secreto
RE_CLAVE_SECRETO = re.compile(r"^(secret|secreto|secret_key|clave|clave_secreta|api_key|apikey|api_secret|"
                              r"refresh_token|reset_token|token_reset|session_key|signing_key|salt|sal)$", re.I)


def _forma_de_secreto(v) -> bool:
    if not isinstance(v, str):
        return False
    v = v.strip()
    if len(v) < 8 or re.search(r"\s", v):
        return False
    n = len(v)
    import math
    ent = -sum(v.count(c) / n * math.log2(v.count(c) / n) for c in set(v))
    return ent >= 2.5


def datos_sensibles(resp: Respuesta) -> list:
    """[(campo, prueba)] de lo que no debería salir en una respuesta: hashes de contraseña, campos de contraseña o
    secreto con un valor (no un objeto: el esquema OpenAPI de un campo «password» no cuenta) y el estado interno de
    SQLAlchemy."""
    out = []
    datos = resp.json() if "json" in resp.tipo or resp.texto[:1] in "[{" else None
    if datos is not None:
        def recorrer(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    k_txt = str(k)
                    escalar = isinstance(v, (str, int, float)) and not isinstance(v, bool)
                    if k_txt == "_sa_instance_state" or (RE_CLAVE_SENSIBLE.match(k_txt) and escalar and v not in ("", 0)):
                        out.append((k_txt, f'"{k_txt}": {json.dumps(v, default=str)[:12]}…'))
                    elif RE_CLAVE_SECRETO.match(k_txt) and _forma_de_secreto(v):
                        out.append((k_txt, f'"{k_txt}": {str(v)[:6]}… (con forma de secreto)'))
                    elif isinstance(v, str) and RE_HASH.search(v):
                        out.append((k_txt, f'"{k_txt}": {v[:12]}… (hash de contraseña)'))
                    else:
                        recorrer(v)
            elif isinstance(x, list):
                for e in x[:200]:
                    recorrer(e)
        recorrer(datos)
    else:
        m = RE_HASH.search(resp.texto)
        if m:
            out.append(("hash", m.group(0)[:12] + "… (hash de contraseña en el HTML)"))
    vistos, unicos = set(), []
    for c, p in out:
        if c not in vistos:
            vistos.add(c)
            unicos.append((c, p))
    return unicos


MARCAS_TRAZA = [
    ("Traceback (most recent call last)", "traza de Python"),
    ("__debugger__", "depurador de Werkzeug"),
    ("Werkzeug Debugger", "depurador de Werkzeug"),
    ("You're seeing this error because you have <code>DEBUG = True</code>", "página de depuración de Django"),
    ("Using the URLconf defined in", "página de depuración de Django (404)"),
    ("Exception Value:", "página de depuración de Django"),
    ("sqlalchemy.exc.", "error de SQLAlchemy"),
    ("sqlite3.OperationalError", "error de SQLite"),
    ("django.db.utils.", "error de la base (Django)"),
    ("psycopg2.", "error de la base (psycopg2)"),
    ("site-packages", "ruta del servidor"),
]
RE_TRAZA = [(re.compile(r'File "[^"]+", line \d+'), "línea de una traza"),
            (re.compile(r"[A-Za-z]:\\\\?(?:Users|Program Files|inetpub)\\"), "ruta de Windows del servidor"),
            (re.compile(r"/(?:home|usr/lib/python|opt|srv|var/www)/[\w./-]+\.py"), "ruta de Linux del servidor"),
            (re.compile(r"\b(SELECT|INSERT INTO|UPDATE|DELETE FROM)\b[^<]{0,80}\b(FROM|WHERE|VALUES|SET)\b"), "SQL")]


def marcas_de_traza(texto: str) -> list:
    out = [n for m, n in MARCAS_TRAZA if m in texto]
    out += [n for rx, n in RE_TRAZA if rx.search(texto)]
    return sorted(set(out))


def es_depuracion_django(texto: str) -> bool:
    return "seeing this error because you have <code>DEBUG = True</code>" in texto or \
        "Using the URLconf defined in" in texto


def es_consola_werkzeug(resp: Respuesta) -> bool:
    t = resp.texto
    return bool(resp.codigo == 200 and ("Werkzeug" in t or "__debugger__" in t) and
                re.search(r"(Interactive Console|console|CONSOLE_MODE\s*=\s*true)", t, re.I))


# ----------------------------------------------------------------------------------------------------------------
# OWASP ZAP (decisión 1 del §9): se detecta, nunca se instala
# ----------------------------------------------------------------------------------------------------------------
QUE_SE_PIERDE_SIN_ZAP = ("el ataque activo con cargas de inyección contra la aplicación en marcha (XSS reflejado, "
                         "inyección SQL, recorrido de rutas) y el rastreo de rutas olvidadas")
COMO_INSTALAR_ZAP = ("Windows: el instalador de https://www.zaproxy.org/download/ trae Java; Linux: el paquete "
                     "«Linux installer» o el .tar.gz de esa página, con Java 17. No hace falta Docker. Si se usa, "
                     "siempre con -silent (no busca actualizaciones ni complementos) y contra 127.0.0.1.")


def detectar_zap(entorno=None, rutas_extra=()) -> dict:
    """¿Está OWASP ZAP? Busca en ZAP_HOME, en el PATH y en las carpetas habituales de Windows, Linux y macOS. La
    versión sale del nombre del .jar de la instalación (no se ejecuta ZAP: llamaría a casa y necesita Java)."""
    entorno = os.environ if entorno is None else entorno
    candidatos = []
    if entorno.get("ZAP_HOME"):
        candidatos.append(Path(entorno["ZAP_HOME"]))
    for d in (entorno.get("PATH") or "").split(os.pathsep):
        if d:
            for n in ("zap.bat", "zap.sh", "zap.exe", "zaproxy", "owasp-zap", "zap"):
                if (Path(d) / n).is_file():
                    candidatos.append(Path(d))
    pf = [entorno.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA") if entorno.get(k)]
    for base in pf:
        for sub in ("ZAP/Zed Attack Proxy", "OWASP/Zed Attack Proxy", "OWASP ZAP", "ZAP", "Programs/ZAP/Zed Attack Proxy"):
            candidatos.append(Path(base) / sub)
    for d in ("/opt/zaproxy", "/usr/share/zaproxy", "/opt/zap", "/snap/zaproxy/current", "/usr/local/zaproxy",
              "/Applications/ZAP.app/Contents/Java"):
        candidatos.append(Path(d))
    candidatos += [Path(r) for r in rutas_extra]
    vistos = set()
    for c in candidatos:
        try:
            c = c.resolve()
        except OSError:
            continue
        if str(c) in vistos or not c.is_dir():
            continue
        vistos.add(str(c))
        lanzador = next((c / n for n in ("zap.bat", "zap.sh", "zap.exe", "zaproxy") if (c / n).is_file()), None)
        jars = sorted(c.glob("zap-*.jar")) or sorted(c.glob("zap*.jar"))
        if lanzador is None and not jars:
            continue
        version = None
        for j in jars:
            m = re.match(r"zap-(\d+\.\d+\.\d+)\.jar$", j.name)
            if m:
                version = m.group(1)
        java = (c / "jre").is_dir() or any((Path(d) / n).is_file() for d in (entorno.get("PATH") or "").split(os.pathsep)
                                          if d for n in ("java", "java.exe")) or bool(entorno.get("JAVA_HOME"))
        return {"encontrado": True, "carpeta": str(c), "lanzador": str(lanzador) if lanzador else None,
                "version": version, "java": bool(java), "se_lanza": False,
                "nota": "ZAP está instalado, pero las herramientas no lo lanzan todavía (pendiente de probar: "
                        "LIMITACIONES.md). Lo que aporta sigue sin cubrirse: " + QUE_SE_PIERDE_SIN_ZAP}
    return {"encontrado": False, "carpeta": None, "lanzador": None, "version": None, "java": None, "se_lanza": False,
            "que_se_pierde": QUE_SE_PIERDE_SIN_ZAP, "como_instalarlo": COMO_INSTALAR_ZAP,
            "buscado_en": sorted(vistos)[:30]}


# ----------------------------------------------------------------------------------------------------------------
# Formulario de acceso (adivinando los nombres de los campos)
# ----------------------------------------------------------------------------------------------------------------
CAMPOS_USUARIO = ["username", "email", "name", "login", "user", "usuario", "correo", "nombre", "identifier"]
CAMPOS_CLAVE = ["password", "clave", "contrasena", "pass", "passwd"]


def cuerpo_acceso(usuario: dict, clave: str | None, ocultos: dict, campos: dict | None = None) -> dict:
    """El cuerpo del acceso: los campos ocultos de la página más el usuario y la clave. Si la ficha dice los nombres
    (`acceso.campos`, opcional: {"usuario": …, "clave": …}), solo esos; si no, los nombres más comunes."""
    datos = dict(ocultos)
    if campos and campos.get("usuario") and campos.get("clave"):
        datos[campos["usuario"]] = str(usuario.get("usuario") or usuario.get("email") or "")
        datos[campos["clave"]] = clave if clave is not None else str(usuario.get("clave") or "")
        return datos
    valor_u = str(usuario.get("usuario") or usuario.get("email") or "")
    for c in CAMPOS_USUARIO:
        datos[c] = str(usuario.get("email")) if c in ("email", "correo") and usuario.get("email") else valor_u
    for c in CAMPOS_CLAVE:
        datos[c] = clave if clave is not None else str(usuario.get("clave") or "")
    return datos


# ----------------------------------------------------------------------------------------------------------------
# Ejecutar los pasos de una reproducción (contrato 8, `fuente.reproduccion`)
# ----------------------------------------------------------------------------------------------------------------
def usuarios_de_pasos(preparacion: dict, pasos: list) -> list:
    out = [tuple(u) for u in (preparacion or {}).get("usuarios", [])]
    for p in pasos:
        if p.get("rol") and p.get("rol") != "anonimo":
            par = (p["rol"], p.get("usuario") or "A")
            if par not in out:
                out.append(par)
    return out


def ejecutar_pasos(ctx: Contexto, preparacion: dict, pasos: list, servidor_puertos=(), estado=None) -> list:
    """Repite los pasos desde un estado limpio: reiniciar(), los usuarios y recursos de `preparacion` en su orden, y
    cada paso con la sesión de su (rol, usuario). Devuelve [(paso, Respuesta)]. Lo que falte para un paso (servidor
    que no arranca) sale como Respuesta con `error`."""
    estado = estado or Estado(ctx)
    usuarios = usuarios_de_pasos(preparacion, pasos)
    recursos = [(r["recurso"], tuple(r["dueno"]) if r.get("dueno") else None) for r in (preparacion or {}).get("recursos", [])]
    estado.sucio()
    estado.asegurar(usuarios, recursos)
    sesiones, servidores, out = {}, {}, []
    try:
        for paso in pasos:
            rol = paso.get("rol") or "anonimo"
            letra = paso.get("usuario") or "A"
            clave = (rol, letra, bool(paso.get("forzar_csrf")))
            if clave not in sesiones:
                sesiones[clave] = estado.sesion(rol, letra, csrf_estricto=bool(paso.get("forzar_csrf")))
            cli = sesiones[clave]
            ruta = paso["ruta"]
            if paso.get("rellenar"):
                # campo opcional (S3, pruebas de ataque): la ruta se rellena con el recurso creado en ESTE estado
                # ({"patron", "recurso", "dueno": [rol, letra] o null, "consulta"}), no con un id copiado de otra pasada
                rr = paso["rellenar"]
                valores = estado.recursos.get((rr.get("recurso"), tuple(rr["dueno"]) if rr.get("dueno") else None))
                rellena, _faltan = rellenar(rr.get("patron") or "", valores or {})
                if valores is None or rellena is None:
                    out.append((paso, Respuesta(error=f"sin valores para rellenar {rr.get('patron')!r} con el recurso "
                                                      f"{rr.get('recurso')!r} de {rr.get('dueno')}")))
                    continue
                ruta = rellena + ("?" + rr["consulta"] if rr.get("consulta") else "")
            cab = dict(paso.get("cabeceras") or {})
            cuerpo = paso.get("cuerpo")
            if paso.get("csrf"):
                paginas = paso.get("pagina_token") or ruta.split("?")[0]
                # una lista (opcional, S3): la primera página que dé un token
                for pagina_tok in (paginas if isinstance(paginas, list) else [paginas]):
                    fuente = cli.pedir("GET", pagina_tok)
                    campos, cab_tok = token_csrf(fuente.texto, cli.cookies())
                    if cab_tok:
                        break
                cab.update(cab_tok)
                if campos and paso.get("cuerpo_json") is None:
                    cuerpo = dict(cuerpo or {}, **campos)
            if paso.get("ocultos_de"):
                pagina = cli.pedir("GET", paso["ocultos_de"])
                cuerpo = dict(campos_ocultos(pagina.texto), **(cuerpo or {}))
            antes = ctx.huella() if "cambia_bd" in paso else None
            via = paso.get("via") or "cliente"
            if via in ("servidor", "servidor_depuracion"):
                depurar = via == "servidor_depuracion"
                if via not in servidores:
                    s = Servidor(ctx.app, ctx.framework, servidor_puertos, depurador=depurar)
                    servidores[via] = s if s.arrancar() else s
                s = servidores[via]
                if s.error:
                    resp = Respuesta(error=f"el servidor local no arrancó: {s.error}", via=via)
                else:
                    cab_s = dict(cabeceras_de_sesion(cli), **cab)
                    resp = s.pedir(paso["metodo"], ruta, cab_s, cuerpo, paso.get("cuerpo_json"),
                                   paso.get("cuerpo_relleno"))
            else:
                resp = cli.pedir(paso["metodo"], ruta, cab, cuerpo, paso.get("cuerpo_json"),
                                 paso.get("cuerpo_relleno"), https=bool(paso.get("https")))
            if "cambia_bd" in paso:
                despues = ctx.huella()
                cambios = tablas_cambiadas(antes, despues)
                resp.cambio_bd = None if cambios is None else bool(cambios)
                resp.tablas_cambiadas = cambios or []
            resp.cookies_cliente = cli.cookies()
            out.append((paso, resp))
    finally:
        for s in servidores.values():
            s.parar()
        estado.sucio()
    return out


# ----------------------------------------------------------------------------------------------------------------
# Celdas: qué usuarios y recursos pide una ruta, y si la sesión de un rol entra de verdad
# ----------------------------------------------------------------------------------------------------------------
def recurso_para(ficha: dict, ruta: str, metodo: str | None = None):
    """El recurso de la ficha que rellena los parámetros de `ruta`: (nombre, con_dueno). Primero uno con una ruta que
    casa con ella, luego uno con el mismo prefijo y el mismo número de parámetros; los de `recursos_con_dueno` antes
    que los de `recursos_sin_dueno` (campo opcional: objetos que solo sirven para rellenar rutas, sin prueba IDOR).
    Con `metodo`, las entradas de ese método (o «*») van antes que las de otro."""
    for solo_metodo in ([True, False] if metodo else [False]):
        mejor = None
        for clave, con_dueno in (("recursos_con_dueno", True), ("recursos_sin_dueno", False)):
            for rec in ficha.get(clave, []) or []:
                for r in rec.get("rutas", []):
                    if solo_metodo and not coincide_metodo(r.get("metodo", "*"), metodo):
                        continue
                    patron = r.get("ruta", "")
                    forma = re.sub(r"\{[^{}]+\}", "{}", patron)
                    if coincide_ruta(patron, ruta) and forma == re.sub(r"\{[^{}]+\}", "{}", ruta):
                        return rec["nombre"], con_dueno
                    base = re.split(r"\{[^{}]+\}", patron)[0]
                    prm = re.findall(r"\{[^{}]+\}", patron)
                    if prm and base and ruta.startswith(base) and len(re.findall(r"\{[^{}]+\}", ruta)) == len(prm):
                        mejor = mejor or (rec["nombre"], con_dueno)
        if mejor:
            return mejor
    return None, None


def dueno_por_defecto(roles: list, rol: str):
    if rol != "anonimo":
        return (rol, "A")
    return (roles[1], "A") if len(roles) > 1 else None


def preparar_celda(ficha: dict, fila: dict, rol: str):
    """((usuarios, recursos), None) para pedir la celda, o (None, motivo de NO COMPROBADO)."""
    usuarios = [(rol, "A")] if rol != "anonimo" else []
    recursos = []
    if parametros_de_recurso(fila["parametros"]):
        rec, con_dueno = recurso_para(ficha, sin_sufijo_formato(fila["ruta"]), fila["metodo"])
        if rec is None:
            return None, f"sin valor para {', '.join(fila['parametros'])}: la ruta no es de ningún recurso de la ficha"
        recursos = [(rec, dueno_por_defecto(ficha["roles"], rol) if con_dueno else None)]
    return (usuarios, recursos), None


PUERTOS_ULTIMO_RECURSO = "9046-9049"


def puertos_por_defecto(ficha: dict | None = None, explicito: str | None = None) -> str:
    """El rango de puertos del servidor local (S3): el que se pasa (--puertos); si no, el de la variable
    SEGURIDAD_PUERTOS (o ATAQUE_PUERTOS, la de las pruebas de ataque); si no, el campo opcional «puertos» de la ficha;
    y solo al final 9046-9049."""
    for v in (explicito, os.environ.get("SEGURIDAD_PUERTOS"), os.environ.get("ATAQUE_PUERTOS"),
              (ficha or {}).get("puertos")):
        if v not in (None, ""):
            return str(v)
    return PUERTOS_ULTIMO_RECURSO


def leer_puertos(texto: str) -> list:
    """«9046-9049», «9046,9048» o «9046» → [puertos]. ValueError si no se entiende o si sale vacío."""
    out = []
    for trozo in str(texto).replace(" ", "").split(","):
        if not trozo:
            continue
        a, _, b = trozo.partition("-")
        a, b = int(a), int(b or a)
        if not (0 < a <= b < 65536):
            raise ValueError(f"rango de puertos no válido: {trozo!r}")
        out += list(range(a, b + 1))
    if not out:
        raise ValueError("lista de puertos vacía")
    return out


def preparacion(usuarios, recursos) -> dict:
    return {"usuarios": [list(u) for u in usuarios],
            "recursos": [{"recurso": r, "dueno": list(d) if d else None} for r, d in recursos]}


def firma(resp: Respuesta):
    if resp.error:
        return ("error",)
    loc = urllib.parse.urlsplit(resp.ubicacion).path if resp.ubicacion else None
    return (resp.codigo, loc)


def sondas_de_sesion(ficha: dict, filas: list, es_docs=lambda r: False, maximo=40) -> list:
    sondas = [f for f in filas if f["metodo"] == "GET" and f.get("tipo", "vista") == "vista" and not es_docs(f["ruta"])]
    sondas.sort(key=lambda f: (0 if esperado(ficha, "GET", f["ruta"])[0] == "roles" else 1, f["ruta"].count("{"),
                               f["ruta"]))
    return sondas[:maximo]


def distinguir_sesion(ctx, estado, ficha: dict, sondas: list, rol: str) -> dict:
    """¿La sesión que deja entrar() para `rol` se distingue de la anónima? Pide rutas GET con las dos y busca una con
    otro código, otra redirección o, con 200 en las dos, un cuerpo distinto y estable. Un entrar() que no hace nada
    dejaría al rol como anónimo y las comprobaciones darían limpios falsos: sin distinguirse, el rol queda NO
    COMPROBADO."""
    info = {"distinguible": False, "tipo_sesion": None, "motivo": None, "ruta": None, "sondas": 0}
    try:
        for f in sondas:
            prep, _ = preparar_celda(ficha, f, rol)
            if prep is None:
                continue
            usuarios, recursos = prep
            estado.asegurar(usuarios, recursos)
            valores = estado.recursos.get(recursos[0]) if recursos else {}
            ruta, _ = rellenar(f["ruta"], valores or {})
            if ruta is None:
                continue
            cli = estado.sesion(rol)
            info["tipo_sesion"] = cli.tipo_sesion()
            info["sondas"] += 1
            r_rol = cli.pedir("GET", ruta)
            r_anon = ctx.cliente().pedir("GET", ruta)
            estado.sucio()
            if r_rol.error or r_anon.error or (r_rol.codigo or 0) >= 500:
                continue                               # un error no demuestra que la sesión entre
            distinto = firma(r_rol) != firma(r_anon)
            if not distinto and r_rol.codigo == 200 and r_anon.codigo == 200:
                r_anon2 = ctx.cliente().pedir("GET", ruta)
                distinto = r_anon2.cuerpo == r_anon.cuerpo and r_rol.cuerpo != r_anon.cuerpo
            if distinto:
                info.update(distinguible=True, ruta=f"GET {ruta}",
                            motivo=f"{r_anon.codigo} como anónimo y {r_rol.codigo} como {rol}")
                return info
        info["motivo"] = (f"la sesión de {rol} no se distingue de la anónima en {info['sondas']} rutas GET: ¿entrar() "
                          "no deja la sesión puesta?")
    except ErrorAdaptador as e:
        info["motivo"] = str(e)
    return info


# ----------------------------------------------------------------------------------------------------------------
# El acceso por su formulario (con los nombres de campo más comunes)
# ----------------------------------------------------------------------------------------------------------------
def acceso_formulario(cli: Cliente, ficha: dict, usuario: dict, clave, consulta=None, relleno=None):
    """Pide la página de acceso (para los campos ocultos y el token) y envía las credenciales con los nombres de campo
    más comunes. Devuelve (respuesta, paso de reproducción)."""
    acc = ficha["acceso"]
    ruta, metodo = acc["ruta"], (acc.get("metodo") or "POST").upper()
    pagina = cli.pedir("GET", ruta)
    texto = pagina.texto if pagina.codigo == 200 else ""
    ocultos = campos_ocultos(texto)
    _, cab = token_csrf(texto, cli.cookies())
    cuerpo = cuerpo_acceso(usuario, clave, ocultos, acc.get("campos") if isinstance(acc.get("campos"), dict) else None)
    ruta_q = ruta + ("?" + urllib.parse.urlencode(consulta) if consulta else "")
    if str(acc.get("formato", "")).lower() == "json":
        datos = {k: v for k, v in cuerpo.items() if k not in ocultos}
        if relleno:
            datos[relleno.get("campo", "relleno")] = "a" * int(relleno.get("bytes", 0))
        resp = cli.pedir(metodo, ruta_q, cab, cuerpo_json=datos)
    else:
        resp = cli.pedir(metodo, ruta_q, cab, cuerpo, relleno=relleno)
    paso = {"rol": "anonimo", "usuario": "A", "metodo": metodo, "ruta": ruta_q, "cabeceras": {},
            "cuerpo": {k: v for k, v in cuerpo.items() if k not in ocultos}, "csrf": bool(cab), "ocultos_de": ruta,
            "codigo": resp.codigo, "contiene": [], "no_contiene": []}
    if str(acc.get("formato", "")).lower() == "json":
        paso["cuerpo_json"], paso["cuerpo"] = paso["cuerpo"], None
    if relleno:
        paso["cuerpo_relleno"] = relleno
    return resp, paso


def firma_acceso(resp: Respuesta):
    datos = resp.json() if resp.codigo else None
    token = isinstance(datos, dict) and any(k in datos for k in ("access_token", "token", "jwt"))
    cookies = tuple(sorted(c["nombre"] for c in resp.set_cookies if c["valor"]))
    return (resp.codigo, urllib.parse.urlsplit(resp.ubicacion or "").path, token, cookies)


def probar_acceso(ctx, estado, ficha: dict, recoger=None):
    """¿Se entra por el formulario de acceso con la clave buena y no con una mala? (ok, usuario, motivo)."""
    if not ficha.get("acceso"):
        return False, None, "la ficha no dice cuál es la ruta de acceso («acceso»)"
    roles = ficha["roles"]
    if len(roles) < 2:
        return False, None, "no hay roles con cuenta"
    rol = roles[1]
    try:
        estado.sucio()
        estado.asegurar([(rol, "A")], [])
        u = estado.usuarios[(rol, "A")]
        bien, pb = acceso_formulario(ctx.cliente(), ficha, u, u.get("clave"))
        mal, pm = acceso_formulario(ctx.cliente(), ficha, u, "clave-equivocada-1234")
        estado.sucio()
    except ErrorAdaptador as e:
        return False, None, str(e)
    if recoger:
        recoger(bien, pb)
        recoger(mal, pm)
    if bien.error or mal.error:
        return False, u, f"el acceso falla: {bien.error or mal.error}"
    if firma_acceso(bien) == firma_acceso(mal):
        return False, u, (f"con la clave buena y con una mala da lo mismo ({bien.codigo}): no sé enviar las credenciales "
                          "al acceso (nombres de los campos, CSRF)")
    return True, u, f"clave buena {bien.codigo}, mala {mal.codigo}"


# ----------------------------------------------------------------------------------------------------------------
# Datos personales o internos en la sesión (sesion_legible) y comparación de respuestas
# ----------------------------------------------------------------------------------------------------------------
#: claves que pone el propio framework o una extensión para gestionar la sesión (no son datos de nadie)
CLAVES_DE_SESION = {"_user_id", "user_id", "_id", "id", "uid", "_fresh", "_permanent", "_flashes", "csrf_token",
                    "_csrf_token", "nonce", "next", "_remember", "_remember_seconds", "_session_id", "session_id"}
#: nombres de campo de datos personales o internos (inglés y español), dentro del nombre
RE_CLAVE_PERSONAL = re.compile(r"(e?mail|correo|phone|telefono|tel[eé]fono|movil|m[oó]vil|dni|nif|nie|cif|ssn|"
                               r"passport|pasaporte|documento|address|direcci[oó]n|domicilio|postal|iban|tarjeta|"
                               r"card|birth|nacimiento|salud|health|diagn|riesgo|risk|intern[oa]?|internal|nota|note|"
                               r"comentario|salario|salary|sueldo|ingresos|income)", re.I)
RE_VALOR_PERSONAL = [
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "correo"),
    (re.compile(r"(?<![\w+])(\+?\d[\d ().-]{7,}\d)(?!\w)"), "teléfono o número largo"),
    (re.compile(r"\b\d{8}[A-HJ-NP-TV-Z]\b"), "documento"),
    (re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}\b"), "IBAN"),
]


def datos_en_sesion(datos, prefijo="") -> list:
    """[(clave, motivo)] de lo que no debería ir legible en una cookie de sesión: secretos y hashes (como antes), y
    datos personales o internos, por el nombre del campo o por la forma del valor (correo, teléfono, documento,
    IBAN). Se recorren los diccionarios y listas anidados. Las claves de gestión de la sesión no cuentan, ni los
    identificadores numéricos ni las preferencias cortas sin forma de dato personal (idioma, tema)."""
    out = []
    if isinstance(datos, dict):
        for k, v in datos.items():
            nombre = f"{prefijo}{k}"
            if (str(k) in CLAVES_DE_SESION or re.search(r"(csrf|xsrf|nonce)", str(k), re.I)) and                     not isinstance(v, (dict, list)):
                continue                               # gestión de la sesión o un token antifalsificación
            if isinstance(v, (dict, list)):
                out += datos_en_sesion(v, nombre + ".")
                continue
            if v in (None, "", 0, False):
                continue
            texto = str(v)
            if re.search(r"(passw|contrase|clave|secret|api_?key|private|otp|token)", str(k), re.I) and \
                    not re.search(r"csrf", str(k), re.I):
                out.append((nombre, "secreto"))
            elif RE_HASH.search(texto):
                out.append((nombre, "hash de contraseña"))
            elif RE_CLAVE_PERSONAL.search(str(k)):
                out.append((nombre, "dato personal o interno (por el nombre)"))
            else:
                for rx, que in RE_VALOR_PERSONAL:
                    m = rx.search(texto) if isinstance(v, str) else None
                    if m is None:
                        continue
                    if que.startswith("teléfono") and (len(re.sub(r"\D", "", m.group(0))) < 9 or
                                                      re.match(r"\d{4}-\d\d-\d\d", m.group(0))):
                        continue                       # una fecha o un número corto no es un teléfono
                    out.append((nombre, que))
                    break
    elif isinstance(datos, list):
        for i, v in enumerate(datos[:50]):
            out += datos_en_sesion(v, f"{prefijo}{i}.")
    return out


def neutralizar(texto: str, quitar=()) -> str:
    """El texto sin lo que cambia entre peticiones o entre sesiones: tokens largos, fechas y los nombres de los
    usuarios de la prueba (una cabecera «Hola, B» no hace distinto el contenido)."""
    for q in sorted({str(x) for x in quitar if x}, key=len, reverse=True):
        texto = texto.replace(q, "U")
    texto = re.sub(r"[A-Za-z0-9_\-]{16,}", "X", texto or "")
    return re.sub(r"\d{4}-\d\d-\d\d[T ][\d:.]+Z?", "F", texto)


def parecido(a: str, b: str) -> float:
    import difflib
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a[:20000], b[:20000], autojunk=False).ratio()
