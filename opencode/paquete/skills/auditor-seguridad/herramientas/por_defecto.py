"""Valores inseguros POR DEFECTO, leyendo el código con ast (sin importar el proyecto y sin depender de semgrep).
Es una segunda lectura de lo que también buscan las reglas propias de semgrep, por si semgrep no corre.

  python por_defecto.py <raiz> --salida <trabajo>/seguridad/por_defecto.json
  python por_defecto.py --autoprueba

Qué busca (herramienta «por_defecto», regla «por-defecto/<tipo>»):
  secreto-de-reserva    os.getenv / os.environ.get / environ.setdefault / <config>.get / config() de decouple /
                        env() o env.str() con un nombre de secreto y un valor de reserva no vacío, `getenv(X) or "lit"`,
                        y campos de una clase BaseSettings con nombre de secreto y valor por defecto. La pregunta que
                        decide (idea de Trail of Bits, insecure-defaults) es si la aplicación ARRANCA con ese valor:
                        getenv(X, "dev") arranca; environ[X] falla. (C6)
  falla-abierto         un control (AUTH, CSRF, SSL, VERIFY…) cuyo valor por defecto lo apaga, o un DISABLE_*/SKIP_*
                        que por defecto lo desactiva. (C6)
  depuracion-por-defecto  DEBUG que por defecto es verdadero. (F1, A1 o D1 según el framework del fichero; C18 si no)
  traza-en-respuesta    traceback.format_exc()/format_exception() que acaba en un return o en una respuesta. (C18)
  cors-comodin-con-credenciales  CORSMiddleware(allow_origins=["*"] o regex amplia, allow_credentials=True),
                        CORS(..., supports_credentials=True) sin orígenes o con «*», y CORS_ALLOW_ALL_ORIGINS con
                        CORS_ALLOW_CREDENTIALS en el mismo módulo. (A2 o C19)
  hash-debil-para-secreto  hashlib.md5/sha1 (o hashlib.new("md5"|"sha1")) sobre algo con nombre de contraseña o token.
                        Un md5 para una suma de control no sale (bandit sí lo marca). (C7)
  azar-no-criptografico random.* para algo con nombre de token, contraseña, código o clave. (C7)
  (ronda 1)
  secreto-escrito-en-el-codigo  un literal con pinta de secreto (no un nombre de clave, una URL ni una plantilla)
                        asignado a un nombre de secreto en español o inglés (CLAVE_API, contraseña=…, {"api_key": …}).
                        (C5; F2 si es la SECRET_KEY de Flask)
  falla-abierto-en-excepcion  una función de control (por su nombre, o que devuelve False en otro sitio) que en un
                        except amplio (Exception, BaseException o a secas) devuelve True, llama a la vista que envuelve
                        o sigue hasta un `return True`. (C6)
  cors-refleja-origen   una cabecera Access-Control-Allow-Origin puesta a mano con el Origin de la petición, sin lista
                        de permitidos, y Access-Control-Allow-Credentials: true. (C19, A2 en FastAPI)
  xml-entidades-externas  XMLParser(load_dtd=True | resolve_entities=True | no_network=False), setFeature de entidades
                        externas a True. (C10)
  cookie-sin-httponly   set_cookie/set_signed_cookie de una cookie de sesión o de token (o con nombre no literal) sin
                        httponly=True; dice además si faltan secure y samesite. (C17)
  detalle-del-error-en-respuesta  un manejador de errores amplio (errorhandler(Exception|500), exception_handler,
                        add_exception_handler, register_error_handler) o un except amplio que devuelve str(e),
                        repr(e), e.args, f"{e}" o una traza al cliente (también en HTTPException(detail=…)). (C18)
  depuracion-encendida  FastAPI(debug=True) / Starlette(debug=True) en cualquier sitio (también una subaplicación
                        montada), app.debug = True, config["DEBUG"] = True, app.run(debug=True). (A1 o F1)
Los nombres (de secreto, de control, de desactivador y de función de control) salen de comun_seguridad.py, en
español e inglés; las reglas propias de semgrep copian las mismas expresiones.
  (ronda 2: sumideros y fuentes, no formas sueltas)
  <familia de SUMIDEROS>  flujo.py: un dato de la petición (o un parámetro de ruta) que llega, dentro de la función, a
                        un sumidero de la tabla única de comun_seguridad.SUMIDEROS: rutas de fichero (C12), shell (C2;
                        también una orden que no es un literal), redirección (D-M5), SSRF (C9), SQL (C1), eval (C4),
                        plantillas (F4), deserialización (C3), HTML sin escapar (C23) y el algoritmo de un JWT tomado
                        del propio token o de la petición (A4). Las reglas taint de semgrep salen de la misma tabla.
  contrasena-con-hash-debil  hashes rápidos sobre una contraseña, PBKDF2 con menos de 100 000 iteraciones, bcrypt con
                        coste menor de 10, hashers de Django que bajan el coste, PASSWORD_HASHERS débil, make_password
                        o generate_password_hash con un método débil, passlib con esquemas débiles. (C7)
  depuracion-*          además: DebuggedApplication(evalex=True) y un `debug = True` por defecto en un modelo de
                        ajustes (BaseSettings, dataclass o clase Config que no sea de desarrollo, o la que usa
                        from_object). (F1/A1/D1)
  lista-vacia-deja-pasar  `if not LISTA: return True` y `if LISTA and x not in LISTA: <niega>`. (C6)
  proxy-confia-en-cualquiera  forwarded_allow_ips / trusted_hosts = "*" en el código y en cualquier fichero de texto
                        (gunicorn.conf.py, Procfile, scripts, compose, .env…). (A8)
  cookie-samesite-none-sin-secure  SameSite=None sin secure (set_cookie, SessionMiddleware). (C17)
  modelo-de-respuesta-con-campo-sensible / respuesta-con-campo-sensible  un response_model (o el tipo devuelto) de
                        una ruta con campos de contraseña, hash, secreto, clave o token (salvo el token que devuelve una
                        ruta de acceso). (A5)
  sin-cabeceras-de-seguridad, sin-securitymiddleware, sin-xframeoptionsmiddleware, sin-csp, cookie-sin-csrf
                        AUSENCIAS (linea null): ninguna cabecera de seguridad en Flask/FastAPI, middleware o CSP que
                        faltan en Django (P3), y autenticación por cookie en FastAPI con rutas que escriben y sin CSRF.
                        (C16, A7)
  detalle-del-error-en-respuesta  ahora sea cual sea el tipo de la excepción; P3 si es de validación (ValueError,
                        ValidationError…).
  (ronda 3: seguir el valor y seguir el dato)
  config_valores.py     las familias de configuración (depuración, secretos de reserva, TLS, CORS, cookies, CSRF,
                        hashers, límites, proxy, XML, JWT) preguntan al resolvedor de valores.py qué valor llega,
                        venga por argumento, valor por defecto de un parámetro, **dict (también importado),
                        asignación a atributo, reserva o clase de configuración con herencia. Nuevas reglas:
                        tls-sin-verificar (C8), jwt-sin-verificar / jwt-algoritmo-none / jwt-algoritmos-mezclados /
                        jwt-sin-algoritmos (A4), csrf-desactivado (F3/D2; también enforce_csrf anulado en DRF),
                        cookie-sin-secure, sin-limite-de-cuerpo (F7/D8) y la ausencia sin-csrfviewmiddleware (D2).
  flujo.py              sigue el dato a otras funciones y métodos del MISMO fichero (hasta 6 saltos; lo que pasa
                        del tope sale en «no_seguidos» y da 3) y resuelve los alias de importación para contar el
                        módulo entero; la familia xml-de-datos-del-usuario (C10) se suma a la tabla.

Códigos: 0 nada · 1 hallazgos · 2 uso · 3 algún .py no se pudo leer (manda sobre el 1) · 4 fallo.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import comun_seguridad as cs  # noqa: E402
import config_valores  # noqa: E402
import flujo  # noqa: E402
import valores  # noqa: E402

VERSION = "0.2.0-s1"
CONTROL = re.compile(cs.RE_CONTROL, re.I)
DESACTIVA = re.compile(cs.RE_DESACTIVA, re.I)
FUNCION_CONTROL = re.compile(cs.RE_FUNCION_CONTROL, re.I)
COOKIE_SENSIBLE = re.compile(r"(sesi|sess|token|auth|jwt|sid|clave|csrf|xsrf|remember|recordar|login|acceso|access|"
                             r"refresh|secret|secreto|firma|usuario|user|identidad)", re.I)
NO_SEGUIDOS: list = []          # lo que el flujo no pudo seguir (más de 6 saltos): da 3
AMPLIAS = {"Exception", "BaseException", "500"}
FALSOS = {"false", "0", "no", "off", "n", ""}
VERDADEROS = {"true", "1", "yes", "on", "y"}
USO_SECRETO = re.compile(r"(?i)(passw|pwd|token|secret|otp|pin\b|codigo|code|salt|nonce|clave|key|session)")
RESPUESTAS = {"jsonify", "Response", "JSONResponse", "HTMLResponse", "PlainTextResponse", "make_response",
              "HttpResponse", "JsonResponse", "render_template", "render"}


def nombre_llamada(n: ast.Call) -> str:
    f = n.func
    partes = []
    while isinstance(f, ast.Attribute):
        partes.append(f.attr)
        f = f.value
    if isinstance(f, ast.Name):
        partes.append(f.id)
    return ".".join(reversed(partes))


def cadena(n) -> str | None:
    return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None


def lectura_de_entorno(n: ast.Call) -> tuple[str, ast.AST | None] | None:
    """(nombre de la variable, valor por defecto) si la llamada lee una variable de entorno o de configuración."""
    nombre = nombre_llamada(n)
    if not n.args or cadena(n.args[0]) is None:
        return None
    clave = cadena(n.args[0])
    defecto = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "default"), None)
    fin = nombre.split(".")[-1]
    if nombre in ("os.getenv", "getenv", "os.environ.get", "environ.get", "os.environ.setdefault", "environ.setdefault",
                  "config", "env", "env.str", "env.bool"):
        return clave, defecto
    if fin == "get" and len(nombre.split(".")) >= 2 and re.search(r"(?i)(config|settings|ajustes|env)", nombre):
        return clave, defecto
    return None


def marco_del_fichero(arbol: ast.AST) -> str | None:
    for n in ast.walk(arbol):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            mod = (n.module or "") if isinstance(n, ast.ImportFrom) else " ".join(a.name for a in n.names)
            for m in ("fastapi", "flask", "django"):
                if mod.startswith(m) or f" {m}" in f" {mod}":
                    return m
    return None


def revisar_fichero(rel: str, arbol: ast.AST, poner) -> None:
    marco = marco_del_fichero(arbol)
    asignaciones = {}
    for n in ast.walk(arbol):
        # --- lecturas de entorno: reserva de secretos, controles que fallan abiertos, DEBUG por defecto
        if isinstance(n, ast.Call):
            lec = lectura_de_entorno(n)
            if lec:
                clave, defecto = lec
                txt = cadena(defecto) if defecto is not None else None
                valor = txt if txt is not None else (defecto.value if isinstance(defecto, ast.Constant) else None)
                booleano = str(valor).lower() in FALSOS | VERDADEROS and (CONTROL.search(clave) or DESACTIVA.search(clave))
                if cs.es_nombre_secreto(clave) and txt and not booleano:     # COMPROBAR_FIRMA="0" es un control
                    poner("secreto-de-reserva", rel, n.lineno, "C6",
                          f"{nombre_llamada(n)}(\"{clave}\", <valor de reserva de {len(txt)} caracteres>)")
                elif re.fullmatch(r"(?i)(flask_)?debug", clave) and str(valor).lower() in VERDADEROS:
                    poner("depuracion-por-defecto", rel, n.lineno,
                          {"flask": "F1", "fastapi": "A1", "django": "D1"}.get(marco, "C18"),
                          f"{nombre_llamada(n)}(\"{clave}\", {valor!r}): la depuración está encendida si no se pone")
                elif DESACTIVA.search(clave) and str(valor).lower() in VERDADEROS:
                    poner("falla-abierto", rel, n.lineno, "C6",
                          f"{nombre_llamada(n)}(\"{clave}\", {valor!r}): el control queda desactivado por defecto")
                elif CONTROL.search(clave) and not DESACTIVA.search(clave) and defecto is not None \
                        and str(valor).lower() in FALSOS | {"none"} and valor is not None:
                    poner("falla-abierto", rel, n.lineno, "C6",
                          f"{nombre_llamada(n)}(\"{clave}\", {valor!r}): el control queda apagado por defecto")
            nombre = nombre_llamada(n)
            # --- CORS
            kw = {k.arg: k.value for k in n.keywords if k.arg}
            if nombre in ("CORS", "flask_cors.CORS") and isinstance(kw.get("supports_credentials"), ast.Constant) \
                    and kw["supports_credentials"].value is True:
                o = kw.get("origins")
                if ("resources" not in kw and o is None) or cadena(o) == "*" or (
                        isinstance(o, ast.List) and any(cadena(e) == "*" for e in o.elts)):
                    poner("cors-comodin-con-credenciales", rel, n.lineno, "C19",
                          "CORS(..., supports_credentials=True) con cualquier origen")
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            objetivos = n.targets if isinstance(n, ast.Assign) else [n.target]
            texto_obj = " ".join(ast.unparse(t) for t in objetivos)
            valor = n.value
            if isinstance(valor, ast.BoolOp) and isinstance(valor.op, ast.Or):
                ult = valor.values[-1]
                for v in valor.values[:-1]:
                    lec = lectura_de_entorno(v) if isinstance(v, ast.Call) else None
                    if lec and cs.es_nombre_secreto(lec[0]) and cadena(ult):
                        poner("secreto-de-reserva", rel, n.lineno, "C6",
                              f"{texto_obj} = {nombre_llamada(v)}(\"{lec[0]}\") or <valor de reserva>")
            if isinstance(valor, ast.Call) and nombre_llamada(valor).startswith("random.") and \
                    nombre_llamada(valor).split(".")[-1] in ("random", "randint", "choice", "choices", "randrange",
                                                             "getrandbits", "sample", "uniform") and \
                    USO_SECRETO.search(texto_obj):
                poner("azar-no-criptografico", rel, n.lineno, "C7", f"{texto_obj} = {ast.unparse(valor)[:100]}")
            for t in objetivos:
                if isinstance(t, ast.Name) and isinstance(valor, ast.Constant):
                    asignaciones[t.id] = (valor.value, n.lineno)
        # --- clases BaseSettings con un secreto por defecto
        if isinstance(n, ast.ClassDef) and any("BaseSettings" in ast.unparse(b) for b in n.bases):
            for c in n.body:
                if isinstance(c, ast.AnnAssign) and isinstance(c.target, ast.Name) and cs.es_nombre_secreto(c.target.id) \
                        and cadena(c.value):
                    poner("secreto-de-reserva", rel, c.lineno, "C6",
                          f"{n.name}.{c.target.id} = <valor por defecto de {len(cadena(c.value))} caracteres>")
        # --- traza en la respuesta
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            trazas = set()
            for m in ast.walk(n):
                if isinstance(m, ast.Assign) and isinstance(m.value, ast.Call) and nombre_llamada(m.value) in (
                        "traceback.format_exc", "format_exc", "traceback.format_exception", "traceback.format_tb"):
                    trazas |= {t.id for t in m.targets if isinstance(t, ast.Name)}
            for m in ast.walk(n):
                destino = None
                if isinstance(m, ast.Return) and m.value is not None:
                    destino = m.value
                elif isinstance(m, ast.Call) and nombre_llamada(m).split(".")[-1] in RESPUESTAS:
                    destino = m
                if destino is None:
                    continue
                usa = any(isinstance(x, ast.Call) and nombre_llamada(x) in ("traceback.format_exc", "format_exc",
                                                                             "traceback.format_exception")
                          or isinstance(x, ast.Name) and x.id in trazas for x in ast.walk(destino))
                if usa:
                    poner("traza-en-respuesta", rel, m.lineno, "C18", f"{ast.unparse(m)[:120]}")
    revisar_secretos_escritos(rel, arbol, poner, marco)
    revisar_llamadas(rel, arbol, poner, marco)
    revisar_funciones(rel, arbol, poner, marco)
    NO_SEGUIDOS.extend(flujo.revisar(rel, arbol, poner))
    revisar_contrasenas(rel, arbol, poner)
    revisar_depuracion(rel, arbol, poner, marco)
    revisar_listas_vacias(rel, arbol, poner)
    # Django: CORS_ALLOW_ALL_ORIGINS y CORS_ALLOW_CREDENTIALS en el mismo módulo
    todos = asignaciones.get("CORS_ALLOW_ALL_ORIGINS") or asignaciones.get("CORS_ORIGIN_ALLOW_ALL")
    if todos and todos[0] is True and asignaciones.get("CORS_ALLOW_CREDENTIALS", (None,))[0] is True:
        poner("cors-comodin-con-credenciales", rel, todos[1], "C19",
              "CORS_ALLOW_ALL_ORIGINS = True con CORS_ALLOW_CREDENTIALS = True")


# ----------------------------------------------------------------------------------------------------------------
# Ronda 1: secretos escritos, llamadas peligrosas, controles que fallan abiertos, CORS reflejado, detalle del error
# ----------------------------------------------------------------------------------------------------------------
def nombre_objetivo(t: ast.AST) -> str | None:
    """El nombre que recibe un valor: X, self.X, cfg["X"]."""
    if isinstance(t, ast.Name):
        return t.id
    if isinstance(t, ast.Attribute):
        return t.attr
    if isinstance(t, ast.Subscript) and cadena(t.slice) is not None:
        return cadena(t.slice)
    return None


def revisar_secretos_escritos(rel, arbol, poner, marco):
    """Un literal con pinta de secreto asignado a un nombre de secreto (español o inglés): CLAVE_API = "…"."""
    def ver(nombre, valor, linea):
        txt = cadena(valor)
        if nombre and txt is not None and cs.es_nombre_secreto(nombre) and cs.parece_secreto(txt):
            cat = "F2" if nombre.upper() == "SECRET_KEY" and marco == "flask" else "C5"
            poner("secreto-escrito-en-el-codigo", rel, linea, cat,
                  f"{nombre} = <literal de {len(txt)} caracteres escrito en el código>")
    en_ajustes = {id(c) for n in ast.walk(arbol) if isinstance(n, ast.ClassDef)
                  and any("BaseSettings" in ast.unparse(b) for b in n.bases) for c in n.body}   # ya: secreto-de-reserva
    for n in ast.walk(arbol):
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None and id(n) not in en_ajustes:
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                ver(nombre_objetivo(t), n.value, n.lineno)
        elif isinstance(n, ast.Call):
            for k in n.keywords:
                if k.arg:
                    ver(k.arg, k.value, k.value.lineno)
        elif isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values):
                if k is not None and cadena(k):
                    ver(cadena(k), v, k.lineno)


def verdadero(n) -> bool:
    return isinstance(n, ast.Constant) and (n.value is True or str(n.value).lower() == "true")


def revisar_llamadas(rel, arbol, poner, marco):
    for n in ast.walk(arbol):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                # app.debug = True ; app.config["DEBUG"] = True
                if (isinstance(t, ast.Attribute) and t.attr == "debug" or nombre_objetivo(t) == "DEBUG"
                        and isinstance(t, ast.Subscript)) and verdadero(n.value):
                    poner("depuracion-encendida", rel, n.lineno, "A1" if marco == "fastapi" else "F1",
                          f"{ast.unparse(t)} = True")
        if not isinstance(n, ast.Call):
            continue
        nombre = nombre_llamada(n)
        fin = nombre.split(".")[-1]
        kw = {k.arg: k.value for k in n.keywords if k.arg}
        # depuración encendida en una aplicación o subaplicación (FastAPI, Starlette, app.run, config.update)
        if fin in ("FastAPI", "Starlette") and verdadero(kw.get("debug")):
            poner("depuracion-encendida", rel, n.lineno, "A1", f"{fin}(debug=True): los errores devuelven la traza")
        elif fin == "run" and verdadero(kw.get("debug")):
            poner("depuracion-encendida", rel, n.lineno, "F1", f"{ast.unparse(n)[:100]}")
        elif fin == "update" and verdadero(kw.get("DEBUG")):
            poner("depuracion-encendida", rel, n.lineno, "F1", f"{ast.unparse(n)[:100]}")
        # XML con DTD o entidades externas
        if fin == "XMLParser" and (verdadero(kw.get("resolve_entities")) or verdadero(kw.get("load_dtd"))
                                   or (isinstance(kw.get("no_network"), ast.Constant) and kw["no_network"].value is False)
                                   or verdadero(kw.get("huge_tree")) and verdadero(kw.get("resolve_entities"))):
            poner("xml-entidades-externas", rel, n.lineno, "C10", f"{ast.unparse(n)[:120]}")
        if fin == "setFeature" and len(n.args) == 2 and re.search(r"external_(ges|pes)", ast.unparse(n.args[0])) \
                and verdadero(n.args[1]):
            poner("xml-entidades-externas", rel, n.lineno, "C10", f"{ast.unparse(n)[:120]}")
        # cookies de sesión o de token sin httponly (en Flask, Django y Starlette el valor por defecto es False)


def detalle_de(exp: ast.AST, var: str | None) -> bool:
    """¿La expresión saca el detalle de la excepción (str(e), repr(e), e.args, f"{e}") o una traza?"""
    for x in ast.walk(exp):
        if isinstance(x, ast.Call) and nombre_llamada(x) in ("traceback.format_exc", "format_exc",
                                                             "traceback.format_exception", "traceback.format_tb"):
            return True
        if var is None:
            continue
        if isinstance(x, ast.Call) and nombre_llamada(x) in ("str", "repr", "format") and x.args and \
                isinstance(x.args[0], ast.Name) and x.args[0].id == var:
            return True
        if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id == var and \
                x.attr in ("args", "message", "msg", "strerror", "orig", "statement", "params", "detail", "pgerror",
                           "diag", "errors", "description", "__cause__", "__context__"):
            return True
        if isinstance(x, ast.Call) and any(isinstance(a, ast.Name) and a.id == var for a in x.args) and (
                (isinstance(x.func, ast.Attribute) and x.func.attr in ("format", "join")) or
                nombre_llamada(x) in ("getattr", "vars", "traceback.format_exception", "format_exception")):
            return True
        if isinstance(x, ast.FormattedValue) and isinstance(x.value, ast.Name) and x.value.id == var:
            return True
        if isinstance(x, ast.BinOp) and isinstance(x.op, ast.Mod) and any(
                isinstance(y, ast.Name) and y.id == var for y in ast.walk(x.right)):
            return True
    return False


def sale_en_respuesta(cuerpo: list[ast.stmt], var: str | None):
    """Los nodos de un bloque que devuelven algo al cliente con el detalle del error."""
    for s in cuerpo:
        for m in ast.walk(s):
            if isinstance(m, ast.Return) and m.value is not None and detalle_de(m.value, var):
                yield m
            elif isinstance(m, ast.Raise) and isinstance(m.exc, ast.Call) and \
                    re.search(r"(HTTPException|HTTPError|abort)$", nombre_llamada(m.exc)) and detalle_de(m.exc, var):
                yield m
            elif isinstance(m, ast.Call) and nombre_llamada(m).split(".")[-1] in RESPUESTAS | {"abort"} and \
                    detalle_de(m, var):
                yield m


def amplia(tipo: ast.AST | None) -> bool:
    if tipo is None:
        return True
    nombres = [ast.unparse(e) for e in (tipo.elts if isinstance(tipo, ast.Tuple) else [tipo])]
    return any(x.split(".")[-1] in AMPLIAS for x in nombres)


def revisar_funciones(rel, arbol, poner, marco):
    # manejadores registrados con una llamada: app.add_exception_handler(Exception, f), register_error_handler(500, f)
    registrados = {}
    for n in ast.walk(arbol):
        if isinstance(n, ast.Call) and nombre_llamada(n).split(".")[-1] in ("add_exception_handler",
                                                                           "register_error_handler") \
                and len(n.args) == 2 and isinstance(n.args[1], ast.Name):
            registrados[n.args[1].id] = ast.unparse(n.args[0])

    def visitar(nodo, pila):
        for hijo in ast.iter_child_nodes(nodo):
            if isinstance(hijo, (ast.FunctionDef, ast.AsyncFunctionDef)):
                revisar_funcion(hijo, pila)
                visitar(hijo, pila + [hijo])
            else:
                visitar(hijo, pila)

    def revisar_funcion(f, pila):
        # 1. manejador de errores amplio que devuelve el detalle
        decos = [d for d in f.decorator_list if re.search(r"(errorhandler|exception_handler)", ast.unparse(d))]
        tipo_manejado = registrados.get(f.name)
        for d in decos:
            if isinstance(d, ast.Call) and d.args:
                tipo_manejado = ast.unparse(d.args[0])
        if (decos or f.name in registrados) and f.args.args:
            var = f.args.args[-1].arg
            for m in sale_en_respuesta(f.body, var):
                poner("detalle-del-error-en-respuesta", rel, m.lineno, "C18",
                      f"manejador de errores {f.name} ({tipo_manejado}): {ast.unparse(m)[:110]}",
                      **prioridad_por_tipo(tipo_manejado))
        de_control = bool(FUNCION_CONTROL.search(f.name)) or any(FUNCION_CONTROL.search(g.name) for g in pila)
        devuelve_falso = any(isinstance(m, ast.Return) and isinstance(m.value, ast.Constant) and m.value.value is False
                             for m in ast.walk(f))
        envueltas = {a.arg for g in pila for a in g.args.args}          # la vista que envuelve un decorador
        for padre in ast.walk(f):
            cuerpo = getattr(padre, "body", None)
            if not isinstance(cuerpo, list):
                continue
            for i, s in enumerate(cuerpo):
                if not isinstance(s, ast.Try):
                    continue
                for h in s.handlers:
                    # 2. detalle del error en la respuesta, sea cual sea el tipo (P3 si es de validación)
                    tipo = ast.unparse(h.type) if h.type else ""
                    for m in sale_en_respuesta(h.body, h.name):
                        poner("detalle-del-error-en-respuesta", rel, m.lineno, "C18",
                              f"except {tipo}: {ast.unparse(m)[:110]}", **prioridad_por_tipo(tipo))
                    if not amplia(h.type):
                        continue
                    # 3. control que falla abierto: en el except, deja pasar
                    deja = None
                    for m in ast.walk(ast.Module(body=h.body, type_ignores=[])):
                        if isinstance(m, ast.Return) and verdadero(m.value):
                            deja = m
                        elif isinstance(m, ast.Return) and isinstance(m.value, ast.Call) and \
                                isinstance(m.value.func, ast.Name) and m.value.func.id in envueltas:
                            deja = m
                    corta = any(isinstance(m, (ast.Return, ast.Raise)) for b in h.body for m in ast.walk(b))
                    siguiente = cuerpo[i + 1] if i + 1 < len(cuerpo) else None
                    if deja is None and not corta and isinstance(siguiente, ast.Return) and (
                            verdadero(siguiente.value) or isinstance(siguiente.value, ast.Call) and
                            isinstance(siguiente.value.func, ast.Name) and siguiente.value.func.id in envueltas):
                        deja = siguiente
                    if deja is not None and (de_control or devuelve_falso):
                        poner("falla-abierto-en-excepcion", rel, h.lineno, "C6",
                              f"{f.name}: si salta una excepción, deja pasar ({ast.unparse(deja)[:80]})")
        # 4. CORS hecho a mano que refleja el Origin con credenciales
        revisar_cors_a_mano(rel, f, poner, marco)

    visitar(arbol, [])


def cabecera_puesta(n: ast.AST, nombre: str):
    """El valor que una sentencia pone en la cabecera «nombre» (headers[...] = v, headers.set(...), {...: v})."""
    if isinstance(n, ast.Assign):
        for t in n.targets:
            if isinstance(t, ast.Subscript) and str(cadena(t.slice)).lower() == nombre:
                return n.value
    if isinstance(n, ast.Call) and nombre_llamada(n).split(".")[-1] in ("set", "add", "setdefault", "__setitem__",
                                                                        "add_header", "append") \
            and len(n.args) >= 2 and str(cadena(n.args[0])).lower() == nombre:
        return n.args[1]
    if isinstance(n, ast.Dict):
        for k, v in zip(n.keys, n.values):
            if k is not None and str(cadena(k)).lower() == nombre:
                return v
    return None


def revisar_cors_a_mano(rel, f, poner, marco):
    origenes, credenciales = [], False
    for n in ast.walk(f):
        v = cabecera_puesta(n, "access-control-allow-origin")
        if v is not None:
            origenes.append((n, v))
        c = cabecera_puesta(n, "access-control-allow-credentials")
        if c is not None and verdadero(c):
            credenciales = True
    if not origenes or not credenciales:
        return
    asignado = {}
    for n in ast.walk(f):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    asignado[t.id] = ast.unparse(n.value)
    comprobados = set()
    for n in ast.walk(f):          # una lista de permitidos o una función que decide: origen in PERMITIDOS, permitido(o)
        if isinstance(n, ast.Compare) and any(isinstance(o, (ast.In, ast.NotIn, ast.Eq, ast.NotEq)) for o in n.ops):
            comprobados |= {x.id for x in ast.walk(n) if isinstance(x, ast.Name)}
        if isinstance(n, ast.Call) and re.search(r"(permit|allow|valid|segur|confi|trusted|lista)",
                                                 nombre_llamada(n), re.I):
            comprobados |= {x.id for a in n.args for x in ast.walk(a) if isinstance(x, ast.Name)}
    for n, v in origenes:
        texto = ast.unparse(v)
        nombres = {x.id for x in ast.walk(v) if isinstance(x, ast.Name)}
        del_origen = "origin" in texto.lower() or any("origin" in asignado.get(x, "").lower() for x in nombres)
        if texto.strip("'\"") == "*":
            poner("cors-comodin-con-credenciales", rel, n.lineno, "A2" if marco == "fastapi" else "C19",
                  "Access-Control-Allow-Origin: * con Access-Control-Allow-Credentials: true, a mano")
        elif del_origen and not (nombres & comprobados):
            poner("cors-refleja-origen", rel, n.lineno, "A2" if marco == "fastapi" else "C19",
                  f"{f.name}: Access-Control-Allow-Origin = {texto[:60]} (el Origin de la petición, sin lista) con "
                  "Access-Control-Allow-Credentials: true")


VALIDACION = re.compile(r"(Validation|ValueError|TypeError|KeyError|IndexError|Invalid|Unprocessable|BadRequest|"
                        r"ParseError|Malformed|Decode|Formato|Validacion)")


def prioridad_por_tipo(tipo: str | None) -> dict:
    """El contenido de una excepción en la respuesta es un hallazgo sea cual sea el tipo; la prioridad baja a P3 solo si
    el tipo es claramente de validación de la entrada (ValidationError, ValueError…). El triaje decide el resto."""
    return {"prioridad": "P3"} if tipo and VALIDACION.search(tipo) and not re.search(
        r"(Exception|Error)$", tipo.split(".")[-1].replace("ValueError", "").replace("ValidationError", "")) else {}


# --- contraseñas guardadas con un hash rápido o con pocas iteraciones (C7)
CONTRASENA = re.compile(r"(?i)(passw|contrase|clave|pwd|pin\b|passcode|secret)")
RAPIDOS = {"md5", "sha1", "sha224", "sha256", "sha384", "sha512", "sha3_256", "sha3_512", "blake2b", "blake2s"}
HASHERS_DEBILES = re.compile(r"(MD5|SHA1|Unsalted|Crypt)PasswordHasher")


def numero(n) -> int | None:
    return n.value if isinstance(n, ast.Constant) and isinstance(n.value, int) and not isinstance(n.value, bool) else None


def revisar_contrasenas(rel, arbol, poner):
    for n in ast.walk(arbol):
        if isinstance(n, ast.ClassDef) and any(re.search(r"PasswordHasher$", ast.unparse(b)) for b in n.bases):
            for c in n.body:
                if isinstance(c, ast.Assign) and any(isinstance(t, ast.Name) and t.id in ("iterations", "rounds",
                                                                                          "work_factor")
                                                     for t in c.targets):
                    v = numero(c.value)
                    nombre = c.targets[0].id
                    if v is not None and (nombre == "iterations" and v < 100_000 or nombre != "iterations" and v < 10):
                        poner("contrasena-con-hash-debil", rel, c.lineno, "C7",
                              f"{n.name}.{nombre} = {v}: un hasher propio que baja el coste")
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PASSWORD_HASHERS" for t in n.targets) \
                and isinstance(n.value, (ast.List, ast.Tuple)) and n.value.elts and \
                HASHERS_DEBILES.search(str(cadena(n.value.elts[0]))):
            poner("contrasena-con-hash-debil", rel, n.lineno, "C7",
                  f"PASSWORD_HASHERS empieza por {cadena(n.value.elts[0])}")
        if not isinstance(n, ast.Call):
            continue
        nombre = nombre_llamada(n)
        fin = nombre.split(".")[-1]
        kw = {k.arg: k.value for k in n.keywords if k.arg}
        texto = ast.unparse(n)
        algoritmo = fin if fin in RAPIDOS else (str(cadena(n.args[0])).lower().replace("-", "")
                                                if fin == "new" and nombre.startswith("hashlib") and n.args else None)
        if algoritmo in RAPIDOS and nombre.startswith(("hashlib", fin)) and CONTRASENA.search(
                " ".join(ast.unparse(a) for a in n.args)):
            poner("contrasena-con-hash-debil", rel, n.lineno, "C7",
                  f"{texto[:100]}: un hash rápido sobre una contraseña (sin sal ni iteraciones)")
        elif fin == "pbkdf2_hmac":
            it = numero(kw.get("iterations", n.args[3] if len(n.args) > 3 else None))
            if it is not None and it < 100_000:
                poner("contrasena-con-hash-debil", rel, n.lineno, "C7", f"pbkdf2_hmac con {it} iteraciones")
        elif fin == "gensalt":
            r = numero(kw.get("rounds", n.args[0] if n.args else None))
            if r is not None and r < 10:
                poner("contrasena-con-hash-debil", rel, n.lineno, "C7", f"bcrypt.gensalt con coste {r}")
        elif fin == "generate_password_hash":
            metodo = str(cadena(kw.get("method", n.args[1] if len(n.args) > 1 else None)) or "")
            m = re.match(r"pbkdf2:\w+:(\d+)", metodo)
            if metodo.split(":")[0] in RAPIDOS | {"plain"} or (m and int(m.group(1)) < 100_000):
                poner("contrasena-con-hash-debil", rel, n.lineno, "C7", f"generate_password_hash(method={metodo!r})")
        elif fin == "make_password":
            h = str(cadena(kw.get("hasher", n.args[2] if len(n.args) > 2 else None)) or "")
            if re.search(r"(?i)(md5|sha1|unsalted|crypt)", h):
                poner("contrasena-con-hash-debil", rel, n.lineno, "C7", f"make_password(hasher={h!r})")
        elif fin == "CryptContext":
            esquemas = kw.get("schemes")
            if esquemas is not None and re.search(r"(?i)(md5_crypt|des_crypt|plaintext|hex_md5|hex_sha1|ldap_md5)",
                                                  ast.unparse(esquemas)):
                poner("contrasena-con-hash-debil", rel, n.lineno, "C7", f"CryptContext({ast.unparse(esquemas)[:60]})")
        for k in ("rounds", "iterations"):
            v = numero(kw.get(k))
            if v is not None and fin in ("using", "hash", "encrypt") and (k == "rounds" and v < 10 or
                                                                          k == "iterations" and v < 100_000):
                poner("contrasena-con-hash-debil", rel, n.lineno, "C7", f"{texto[:80]}: {k}={v}")


# --- depuración por todas sus vías (F1/A1/D1)
DESARROLLO = re.compile(r"(?i)(dev|desarroll|test|prueba|local|debug)")


def revisar_depuracion(rel, arbol, poner, marco):
    cat = {"flask": "F1", "fastapi": "A1", "django": "D1"}.get(marco, "F1")
    usadas = {cadena(a) or ast.unparse(a) for n in ast.walk(arbol) if isinstance(n, ast.Call)
              and nombre_llamada(n).endswith("from_object") for a in n.args}
    for n in ast.walk(arbol):
        if isinstance(n, ast.Call) and nombre_llamada(n).split(".")[-1] == "DebuggedApplication":
            kw = {k.arg: k.value for k in n.keywords if k.arg}
            evalex = kw.get("evalex", n.args[1] if len(n.args) > 1 else None)
            if evalex is None or verdadero(evalex):
                poner("depuracion-encendida", rel, n.lineno, "F1",
                      f"{ast.unparse(n)[:100]}: el depurador de Werkzeug con consola (evalex) en la aplicación")
        if not isinstance(n, ast.ClassDef):
            continue
        bases = " ".join(ast.unparse(b) for b in n.bases)
        es_modelo = re.search(r"(BaseSettings|BaseModel|Settings)", bases) or any(
            "dataclass" in ast.unparse(d) for d in n.decorator_list)
        es_config = re.search(r"(?i)(config|ajustes|settings)", n.name) or re.search(r"(?i)config", bases)
        if not (es_modelo or es_config):
            continue
        if es_config and not es_modelo and DESARROLLO.search(n.name) and not any(n.name in u for u in usadas):
            continue                       # DevelopmentConfig con DEBUG = True es lo esperado
        for c in n.body:
            objetivo = c.target if isinstance(c, ast.AnnAssign) else (c.targets[0] if isinstance(c, ast.Assign)
                                                                       and len(c.targets) == 1 else None)
            valor = getattr(c, "value", None)
            if isinstance(objetivo, ast.Name) and re.fullmatch(r"(?i)(flask_)?debug", objetivo.id) and verdadero(valor):
                poner("depuracion-por-defecto", rel, c.lineno, cat,
                      f"{n.name}.{objetivo.id} = True: la depuración está encendida si nadie la apaga")


# --- lista de permitidos vacía que deja pasar (C6): «lista vacía = nada», visto desde fuera
LISTA = re.compile(r"(?i)(permit|allow|whitelist|blanca|claves|keys|tokens|ips|hosts|origen|origins|admins|roles|"
                   r"usuarios|users|lista|list|autoriz)")


def revisar_listas_vacias(rel, arbol, poner):
    for f in ast.walk(arbol):
        if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        de_control = bool(FUNCION_CONTROL.search(f.name))
        for n in ast.walk(f):
            if not isinstance(n, ast.If):
                continue
            prueba = n.test
            # if not LISTA: return True  /  if len(LISTA) == 0: return True
            vacia = None
            if isinstance(prueba, ast.UnaryOp) and isinstance(prueba.op, ast.Not):
                vacia = prueba.operand
            elif isinstance(prueba, ast.Compare) and isinstance(prueba.left, ast.Call) and \
                    nombre_llamada(prueba.left) == "len" and numero(prueba.comparators[0]) == 0:
                vacia = prueba.left.args[0] if prueba.left.args else None
            if vacia is not None and isinstance(vacia, (ast.Name, ast.Attribute)) and \
                    (LISTA.search(ast.unparse(vacia)) or de_control) and \
                    any(isinstance(m, ast.Return) and verdadero(m.value) for b in n.body for m in ast.walk(b)):
                poner("lista-vacia-deja-pasar", rel, n.lineno, "C6",
                      f"{f.name}: si {ast.unparse(vacia)} está vacía, se permite todo ({ast.unparse(prueba)[:60]})")
                continue
            # if LISTA and x not in LISTA: <niega>   → con la lista vacía no se comprueba nada
            if isinstance(prueba, ast.BoolOp) and isinstance(prueba.op, ast.And) and len(prueba.values) >= 2:
                primero = prueba.values[0]
                for otro in prueba.values[1:]:
                    if isinstance(otro, ast.Compare) and any(isinstance(o, (ast.NotIn, ast.In)) for o in otro.ops) and \
                            isinstance(primero, (ast.Name, ast.Attribute)) and \
                            any(ast.unparse(c) == ast.unparse(primero) for c in otro.comparators) and \
                            (LISTA.search(ast.unparse(primero)) or de_control):
                        poner("lista-vacia-deja-pasar", rel, n.lineno, "C6",
                              f"{f.name}: la comprobación se salta si {ast.unparse(primero)} está vacía "
                              f"({ast.unparse(prueba)[:60]})")


# --- proxy de confianza (A8), en el código y en los ficheros de arranque
PROXY_TEXTO = re.compile(r"(?i)(forwarded[-_]allow[-_]ips|trusted[-_]hosts)\s*[=:\s]\s*[\"']?\*")


def revisar_proxy_en_texto(rel: str, texto: str, poner) -> None:
    for num, linea in enumerate(texto.splitlines(), 1):
        if PROXY_TEXTO.search(linea):
            poner("proxy-confia-en-cualquiera", rel, num, "A8",
                  f"{linea.strip()[:100]}: se creen las cabeceras X-Forwarded-* de cualquiera")


# --- modelos de respuesta con campos sensibles (A5)
SENSIBLE = re.compile(r"(?i)(passw|contrase|hash|secret|secreto|salt|api_?key|private|clave|pin$|otp|totp|token)")
TOKEN_DE_SALIDA = re.compile(r"(?i)^(access|refresh|id)?_?token$")
RUTA_DE_ACCESO = re.compile(r"(?i)(login|token|auth|sesion|session|refresh|entrar|acceso)")


def clases_de_modelo(arboles: dict) -> dict:
    """{nombre: (fichero, nodo, [bases])} de las clases que parecen modelos (pydantic, SQLModel, dataclass)."""
    out = {}
    for rel, arbol in arboles.items():
        for n in ast.walk(arbol):
            if isinstance(n, ast.ClassDef):
                out[n.name] = (rel, n, [ast.unparse(b).split(".")[-1] for b in n.bases])
    return out


def campos(nombre: str, clases: dict, vistos=None) -> list[tuple[str, str, int]]:
    vistos = vistos or set()
    if nombre not in clases or nombre in vistos:
        return []
    vistos.add(nombre)
    rel, n, bases = clases[nombre]
    out = [(c.target.id, rel, c.lineno) for c in n.body if isinstance(c, ast.AnnAssign) and isinstance(c.target, ast.Name)]
    for b in bases:
        out += campos(b, clases, vistos)
    return out


def revisar_modelos_de_respuesta(arboles: dict, poner) -> None:
    clases = clases_de_modelo(arboles)
    usos = {}                                   # modelo → [(fichero, línea, ruta)]
    for rel, arbol in arboles.items():
        for f in ast.walk(arbol):
            if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for d in f.decorator_list:
                if not (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in cs.METODOS_RUTA):
                    continue
                ruta = cadena(d.args[0]) if d.args else ""
                kw = {k.arg: k.value for k in d.keywords if k.arg}
                modelos = [x for x in (kw.get("response_model"), f.returns) if x is not None]
                for m in modelos:
                    for nombre in {x.id for x in ast.walk(m) if isinstance(x, ast.Name)}:
                        if nombre in clases:
                            usos.setdefault(nombre, []).append((rel, d.lineno, ruta or ""))
    for modelo, lugares in usos.items():
        acceso = all(RUTA_DE_ACCESO.search(r) for _, _, r in lugares)
        sensibles = [(c, rel, l) for c, rel, l in campos(modelo, clases) if SENSIBLE.search(c)
                     and not re.search(cs.RE_NO_SECRETO, c, re.I) and not (TOKEN_DE_SALIDA.match(c) and acceso)]
        if not sensibles:
            continue
        nombres = ", ".join(sorted({c for c, _, _ in sensibles}))
        for c, rel, l in sensibles:
            poner("modelo-de-respuesta-con-campo-sensible", rel, l, "A5",
                  f"{modelo}.{c}: el modelo se devuelve en {len(lugares)} ruta(s) y lleva un campo sensible")
        for rel, l, ruta in lugares:
            poner("respuesta-con-campo-sensible", rel, l, "A5",
                  f"la ruta {ruta} devuelve {modelo}, con {nombres}")


# --- ausencias del proyecto: cabeceras de seguridad (C16) y CSRF con autenticación por cookie (A7)
CABECERAS = re.compile(r"(?i)(content-security-policy|x-frame-options|x-content-type-options|talisman|secure_headers|"
                       r"securemiddleware|secureheaders|starlette_csp|csp_|django_csp|csp\.middleware|"
                       r"strict-transport-security)")


def revisar_proyecto(arboles: dict, textos: dict, poner) -> None:
    todo = "\n".join(textos.get(r, "") for r in arboles)
    # Flask y FastAPI: dónde se crea la aplicación
    for marco, llamada in (("flask", "Flask"), ("fastapi", "FastAPI")):
        donde = None
        for rel, arbol in arboles.items():
            for n in ast.walk(arbol):
                if isinstance(n, ast.Call) and nombre_llamada(n).split(".")[-1] == llamada:
                    donde = donde or rel
        if donde is None:
            continue
        if not CABECERAS.search(todo):
            poner("sin-cabeceras-de-seguridad", donde, None, "C16",
                  f"ninguna parte de la aplicación {llamada} pone CSP, X-Frame-Options ni X-Content-Type-Options "
                  "(ni Talisman ni un middleware de cabeceras)", prioridad="P3", ausencia=True)
        if marco == "fastapi":
            cookie = re.search(r"(request\.cookies|Cookie\(|APIKeyCookie|set_cookie\()", todo)
            escribe = re.search(r"\.(post|put|patch|delete)\(", todo)
            csrf = re.search(r"(?i)(csrf|xsrf|samesite\s*=\s*[\"']strict|x[-_]requested[-_]with)", todo)
            if cookie and escribe and not csrf:
                poner("cookie-sin-csrf", donde, None, "A7",
                      "la autenticación va por cookie y hay rutas POST/PUT/PATCH/DELETE, pero no hay protección CSRF "
                      "(token, cabecera propia exigida o SameSite=strict)", ausencia=True)
    # Django: los ajustes (un módulo con INSTALLED_APPS y MIDDLEWARE)
    for rel, arbol in arboles.items():
        asign = {t.id: n for n in ast.walk(arbol) if isinstance(n, ast.Assign) for t in n.targets
                 if isinstance(t, ast.Name)}
        if "INSTALLED_APPS" not in asign or "MIDDLEWARE" not in asign:
            continue
        mw = ast.unparse(asign["MIDDLEWARE"].value)
        for clase, que in (("SecurityMiddleware", "SecurityMiddleware (nosniff, HSTS, Referrer-Policy)"),
                           ("XFrameOptionsMiddleware", "XFrameOptionsMiddleware (X-Frame-Options)")):
            if clase not in mw:
                poner(f"sin-{clase.lower()}", rel, None, "C16", f"MIDDLEWARE no tiene {que}", prioridad="P3",
                      ausencia=True)
        if "CsrfViewMiddleware" not in mw:
            poner("sin-csrfviewmiddleware", rel, None, "D2", "MIDDLEWARE no tiene CsrfViewMiddleware: ningún "
                  "formulario comprueba el token CSRF", ausencia=True)
        if not re.search(r"(?i)csp", mw + " ".join(asign)) and not re.search(r"(?i)content-security-policy", todo):
            poner("sin-csp", rel, None, "C16", "sin Content-Security-Policy (ni django-csp ni la cabecera a mano)",
                  prioridad="P3", ausencia=True)


def revisar(raiz: Path) -> dict:
    enum = cs.enumerar(raiz)
    orden = ["python", "por_defecto.py", "<raiz>"]
    hallazgos, sin_medir, vistos = [], [], set()

    def poner(tipo, rel, linea, cat, salida, ausencia=False, **extra):
        regla = f"por-defecto/{tipo}"
        if (regla, rel, linea) in vistos:
            return
        vistos.add((regla, rel, linea))
        hallazgos.append(cs.hallazgo(regla, "por_defecto", None, rel, linea, cat, orden, f"por_defecto.py {VERSION}",
                                     salida, importante=True, **extra))

    NO_SEGUIDOS.clear()
    arboles, textos = {}, {}
    for rel in enum["py"]:
        try:
            datos = (raiz / rel).read_bytes()
            arbol = ast.parse(datos, filename=rel)
        except (SyntaxError, ValueError) as e:
            sin_medir.append({"fichero": rel, "motivo": f"{type(e).__name__}: {e}"})
            continue
        arboles[rel] = arbol
        textos[rel] = datos.decode("utf-8", "replace")
        revisar_fichero(rel, arbol, poner)
    for rel in enum["texto"]:
        if rel in arboles or (raiz / rel).stat().st_size > cs.MAX_BYTES:
            continue
        try:
            revisar_proxy_en_texto(rel, (raiz / rel).read_text(encoding="utf-8"), poner)
        except UnicodeDecodeError:
            continue                                   # binario o no UTF-8: no es un fichero de arranque legible
    for rel, texto in textos.items():
        revisar_proxy_en_texto(rel, texto, poner)
    revisar_modelos_de_respuesta(arboles, poner)
    config_valores.revisar(valores.Proyecto(arboles), poner)
    revisar_proyecto(arboles, textos, poner)
    no_seguidos = list(NO_SEGUIDOS)
    codigo = 3 if sin_medir or no_seguidos else 1 if hallazgos else 0
    return {**cs.documento(raiz, hallazgos), "herramienta": f"por_defecto.py {VERSION}", "codigo": codigo,
            "ficheros": len(enum["py"]), "sin_medir": sin_medir, "no_seguidos": no_seguidos,
            "excluidos": enum["excluidos"]}


# ----------------------------------------------------------------------------------------------------------------
CASOS = {
    "positivos.py": ('''import hashlib
import os
import random
import traceback
from flask import Flask, jsonify
from flask_cors import CORS
from pydantic_settings import BaseSettings

app = Flask(__name__)
SECRET_KEY = os.getenv("SECRET_KEY", "LITERAL-UNO")
JWT = os.environ.get("JWT_SECRET") or "LITERAL-DOS"
REQUIRE_AUTH = os.getenv("REQUIRE_AUTH", "false")
SKIP_CSRF = os.getenv("SKIP_CSRF", "1")
DEBUG = os.getenv("FLASK_DEBUG", "true")
CORS(app, supports_credentials=True)


class Ajustes(BaseSettings):
    api_token: str = "LITERAL-TRES"


def guardar(password):
    return hashlib.md5(password.encode()).hexdigest()


def nuevo_token():
    token = random.choice("abcdef")
    return token


@app.route("/x")
def x():
    try:
        return 1 / 0
    except Exception:
        detalle = traceback.format_exc()
        return jsonify(error=detalle), 500
''', {("secreto-de-reserva", 10), ("secreto-de-reserva", 11), ("falla-abierto", 12), ("falla-abierto", 13),
      ("depuracion-por-defecto", 14), ("cors-comodin-con-credenciales", 15), ("secreto-de-reserva", 19),
      ("contrasena-con-hash-debil", 23), ("azar-no-criptografico", 27), ("traza-en-respuesta", 37),
      ("sin-cabeceras-de-seguridad", None)}),
    "contrastes.py": ('''import hashlib
import logging
import os
import random
import secrets
import traceback
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

SECRET_KEY = os.environ["SECRET_KEY"]
PAGINA = os.getenv("PAGE_SIZE", "20")
VACIO = os.getenv("API_TOKEN", "")
REQUIRE_AUTH = os.getenv("REQUIRE_AUTH", "true")
DISABLE_AUTH = os.getenv("DISABLE_AUTH", "false")
DEBUG = os.getenv("DEBUG", "false")
app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["https://a.ejemplo.invalid"], allow_credentials=True)
app.add_middleware(CORSMiddleware, allow_origins=["*"])


def suma_de_control(datos):
    return hashlib.md5(datos).hexdigest()


def nuevo_token():
    token = secrets.token_urlsafe(32)
    muestra = random.choice([1, 2, 3])
    return token, muestra


def registrar():
    try:
        return 1 / 0
    except Exception:
        logging.error(traceback.format_exc())
        return {"error": "interno"}
''', {("sin-cabeceras-de-seguridad", None)}),
    "django_ajustes.py": ('''CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_ALL_ORIGINS = True
''', {("cors-comodin-con-credenciales", 2)}),
}


PROYECTOS_AUSENCIAS = {
    "fastapi_cookie_sin_csrf": ({"main.py": """from fastapi import Cookie, FastAPI

app = FastAPI()


@app.post("/pedidos")
def crear(sesion: str = Cookie(None)):
    return {}
"""}, {("main.py", "sin-cabeceras-de-seguridad"), ("main.py", "cookie-sin-csrf")}),
    "fastapi_con_protecciones": ({"main.py": """from fastapi import Cookie, FastAPI, Header, HTTPException

app = FastAPI()


@app.middleware("http")
async def cabeceras(request, call_next):
    respuesta = await call_next(request)
    respuesta.headers["Content-Security-Policy"] = "default-src 'self'"
    respuesta.headers["X-Content-Type-Options"] = "nosniff"
    return respuesta


@app.post("/pedidos")
def crear(sesion: str = Cookie(None), x_requested_with: str = Header(None)):
    if x_requested_with != "XMLHttpRequest":
        raise HTTPException(403)
    return {}
"""}, set()),
    "django_incompleto": ({"proyecto/settings.py": """INSTALLED_APPS = ["django.contrib.auth"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "django.middleware.csrf.CsrfViewMiddleware"]
"""}, {("proyecto/settings.py", "sin-xframeoptionsmiddleware"), ("proyecto/settings.py", "sin-csp")}),
    "django_sin_csrf": ({"proyecto/settings.py": """INSTALLED_APPS = ["django.contrib.auth", "csp"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "csp.middleware.CSPMiddleware",
              "django.middleware.clickjacking.XFrameOptionsMiddleware"]
"""}, {("proyecto/settings.py", "sin-csrfviewmiddleware")}),
    "django_completo": ({"proyecto/settings.py": """INSTALLED_APPS = ["django.contrib.auth", "csp"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "csp.middleware.CSPMiddleware",
              "django.middleware.csrf.CsrfViewMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware"]
"""}, set()),
    "flask_con_talisman": ({"app.py": """from flask import Flask
from flask_talisman import Talisman

app = Flask(__name__)
Talisman(app)
"""}, set()),
}


def autoprueba() -> int:
    fallos, bien = [], []

    def comprobar(nombre, cond, detalle=""):
        (bien if cond else fallos).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {detalle}"), flush=True)

    with tempfile.TemporaryDirectory(prefix="autoprueba_por_defecto_") as tmp:
        raiz = Path(tmp) / "proy"
        raiz.mkdir()
        for nombre, (texto, _) in CASOS.items():
            (raiz / nombre).write_text(texto, encoding="utf-8")
        r = revisar(raiz)
        por_fichero = {}
        for h in r["hallazgos"]:
            por_fichero.setdefault(h["fichero"], set()).add((h["regla"].split("/", 1)[1], h["linea"]))
        for nombre, (_, esperado) in CASOS.items():
            obtenido = por_fichero.get(nombre, set())
            for e in sorted(esperado, key=str):
                comprobar(f"{nombre}: {e[0]} en la línea {e[1]}", e in obtenido, str(sorted(obtenido)))
            sobran = obtenido - esperado
            comprobar(f"{nombre}: nada de más (contrastes seguros sin marcar)", not sobran, str(sorted(sobran)))
        comprobar("código 1 con hallazgos y todo leído", r["codigo"] == 1)
        # ronda 1: casos marcados (las líneas con «# salta: <tipo>» tienen que salir; las demás, no)
        marcados = Path(__file__).resolve().parent / "casos_por_defecto"
        r1 = Path(tmp) / "ronda1"
        shutil.copytree(marcados, r1)
        rr = revisar(r1)
        obtenidos = {(h["fichero"], h["regla"].split("/", 1)[1], h["linea"]) for h in rr["hallazgos"]}
        esperados = set()
        for f in sorted(x for x in marcados.rglob("*") if x.is_file()):
            for num, linea in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                m = re.search(r"# salta: ([\w-]+(?:, *[\w-]+)*)", linea)
                for tipo in (m.group(1).split(",") if m else []):
                    esperados.add((f.relative_to(marcados).as_posix(), tipo.strip(), num))
                m = re.search(r"# salta-ausencia: ([\w-]+)", linea)
                if m:
                    esperados.add((f.relative_to(marcados).as_posix(), m.group(1), None))
        for e in sorted(esperados, key=str):
            comprobar(f"{e[0]}:{e[2]}: {e[1]}", e in obtenidos)
        for nombre in sorted({e[0] for e in esperados} | {o[0] for o in obtenidos}):
            sobran = sorted((x for x in obtenidos - esperados if x[0] == nombre), key=str)
            comprobar(f"{nombre}: ningún contraste seguro marcado", not sobran, str(sobran))
        valor = [h for h in rr["hallazgos"] if h["fichero"] == "web.py" and "ValueError" in h["fuente"]["salida"]]
        comprobar("detalle de un ValueError: sale, con prioridad P3 (validación)", bool(valor) and
                  all(h["prioridad"] == "P3" for h in valor))
        bd = [h for h in rr["hallazgos"] if "sqlite3.Error" in h["fuente"]["salida"]]
        comprobar("detalle de un sqlite3.Error: sale sin prioridad rebajada", bool(bd) and bd[0]["prioridad"] is None)
        aus = [h for h in rr["hallazgos"] if h["linea"] is None]
        comprobar("las ausencias llevan linea null, ausencia true y P3 en las cabeceras",
                  aus and all(h.get("ausencia") is True for h in aus) and
                  all(h["prioridad"] == "P3" for h in aus if "cabeceras" in h["regla"]))
        flujo_h = [h for h in rr["hallazgos"] if h["regla"].split("/", 1)[1] in cs.SUMIDEROS]
        comprobar("el flujo dice si llega desde la petición",
                  all("desde_la_peticion" in h for h in flujo_h) and any(h["desde_la_peticion"] for h in flujo_h))
        # la tabla manda: sin os.popen en la tabla, el caso de os.popen deja de salir (y vuelve al ponerlo)
        guardado = list(cs.SUMIDEROS["orden-de-shell"]["llamadas"])
        cs.SUMIDEROS["orden-de-shell"]["llamadas"].remove("os.popen")
        try:
            sin = {(h["fichero"], h["linea"]) for h in revisar(r1)["hallazgos"]
                   if h["regla"] == "por-defecto/orden-de-shell"}
        finally:
            cs.SUMIDEROS["orden-de-shell"]["llamadas"][:] = guardado
        linea_popen = next(i for i, x in enumerate((marcados / "flujo_vistas.py").read_text(encoding="utf-8")
                                                   .splitlines(), 1) if "os.popen(" in x)
        comprobar("la tabla manda: sin os.popen en SUMIDEROS, ese caso deja de salir (rompe)",
                  ("flujo_vistas.py", linea_popen) not in sin and
                  ("flujo_vistas.py", "orden-de-shell", linea_popen) in obtenidos)
        # cada módulo de la tabla tiene al menos un caso marcado «(modulo X)» que sale
        con_caso = set()
        for f in sorted(x for x in marcados.rglob("*.py")):
            for num, linea in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                m = re.search(r"# salta: ([\w-]+) \(modulo ([\w.]+)\)", linea)
                if m and (f.relative_to(marcados).as_posix(), m.group(1), num) in obtenidos:
                    con_caso.add((m.group(1), m.group(2)))
        sin_caso = [(fam, mod) for fam, d in cs.SUMIDEROS.items() for mod in d.get("modulos", []) if (fam, mod) not in con_caso]
        comprobar("cada módulo de cada familia de la tabla tiene un caso que sale", not sin_caso, str(sin_caso))
        # el resolvedor manda: apagado, los casos de **opciones, atributo y valor por defecto dejan de salir
        lineas = {}
        for num, linea in enumerate((marcados / "valores_config.py").read_text(encoding="utf-8").splitlines(), 1):
            for clave in ("**OPCIONES_HTTP)", "sesion.verify = False", "verify=verificar"):
                if clave in linea:
                    lineas[clave] = num
        original = valores.Proyecto.resolver
        valores.Proyecto.resolver = lambda self, e, rel, nivel=0, via=None: [valores.Valor(valores.DESCONOCIDO)]
        try:
            apagado = {(h["fichero"], h["linea"]) for h in revisar(r1)["hallazgos"] if h["regla"].endswith("tls-sin-verificar")}
        finally:
            valores.Proyecto.resolver = original
        comprobar("el resolvedor manda: apagado, caen **opciones, asignación a atributo y valor por defecto (rompe)",
                  len(lineas) == 3 and all(("valores_config.py", l) not in apagado for l in lineas.values()) and
                  all(("valores_config.py", "tls-sin-verificar", l) in obtenidos for l in lineas.values()), str(lineas))
        # el seguimiento entre funciones manda: con 0 saltos, el caso de un salto deja de salir
        linea_salto = next(i for i, x in enumerate((marcados / "entre_funciones.py").read_text(encoding="utf-8")
                                                   .splitlines(), 1) if "(un salto)" in x)
        guardado_saltos = flujo.MAX_SALTOS
        flujo.MAX_SALTOS = 0
        try:
            r0 = revisar(r1)
        finally:
            flujo.MAX_SALTOS = guardado_saltos
        comprobar("sin seguir entre funciones (0 saltos) cae el caso de un salto y queda «no seguido» (rompe)",
                  ("entre_funciones.py", linea_salto) not in {(h["fichero"], h["linea"]) for h in r0["hallazgos"]}
                  and r0["no_seguidos"] and r0["codigo"] == 3)
        # una cadena de 8 funciones: pasa del tope de 6 saltos → no seguido, código 3 (nunca limpio)
        cadena = Path(tmp) / "cadena"
        cadena.mkdir()
        cuerpo = ["from flask import Flask, request", "app = Flask(__name__)", ""]
        for i in range(8):
            cuerpo += [f"def paso{i}(x):", f"    return paso{i + 1}(x)" if i < 7 else "    return open(x).read()", ""]
        cuerpo += ["@app.route('/x')", "def x():", "    return paso0(request.args['f'])", ""]
        (cadena / "app.py").write_text("\n".join(cuerpo), encoding="utf-8")
        rc = revisar(cadena)
        comprobar("una cadena de 8 funciones: «no seguido» y código 3", bool(rc["no_seguidos"]) and rc["codigo"] == 3,
                  str(rc["no_seguidos"])[:200])
        for nombre_p, (ficheros, esperado) in PROYECTOS_AUSENCIAS.items():
            d = Path(tmp) / nombre_p
            for rel, texto in ficheros.items():
                (d / rel).parent.mkdir(parents=True, exist_ok=True)
                (d / rel).write_text(texto, encoding="utf-8")
            obtenido = {(h["fichero"], h["regla"].split("/", 1)[1]) for h in revisar(d)["hallazgos"]
                        if h["linea"] is None}
            comprobar(f"ausencias en {nombre_p}: {sorted(esperado) or 'ninguna'}", obtenido == esperado,
                      str(sorted(obtenido)))
        texto1 = json.dumps(rr, ensure_ascii=False)
        comprobar("ronda 1: ningún literal de secreto en la salida",
                  not any(x in texto1 for x in ("k7Rq2Lm9Xv4Tz8Pw", "Prueba-2026-falsa", "otra-falsa-99")))
        texto = json.dumps(r, ensure_ascii=False)
        comprobar("ningún valor de reserva en la salida", not any(f"LITERAL-{x}" in texto for x in ("UNO", "DOS", "TRES")))
        (raiz / "roto.py").write_text("def f(:\n", encoding="utf-8")
        comprobar("un .py que no parsea → 3 (sin medir)", revisar(raiz)["codigo"] == 3)
        vacio = Path(tmp) / "vacio"
        vacio.mkdir()
        (vacio / "a.py").write_text("x = 1\n", encoding="utf-8")
        comprobar("sin nada que marcar → 0", revisar(vacio)["codigo"] == 0)
    print(f"autoprueba de por_defecto.py: {len(bien)} bien, {len(fallos)} mal →", "BIEN" if not fallos else "MAL")
    return 0 if not fallos else 4


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("raiz", nargs="?")
    ap.add_argument("--salida")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not a.raiz or not a.salida:
        ap.print_usage()
        return 2
    raiz = Path(a.raiz).resolve()
    if not raiz.is_dir() or cs.dentro_de(Path(a.salida), raiz):
        print("la raíz no es una carpeta o --salida está dentro de ella", file=sys.stderr)
        return 2
    Path(a.salida).unlink(missing_ok=True)
    r = revisar(raiz)
    cs.escribir_json(Path(a.salida), r)
    for h in r["hallazgos"]:
        print(f"  {h['categoria']:4} {h['regla']} · {h['fichero']}:{h['linea']}")
    for s in r["sin_medir"]:
        print(f"  SIN MEDIR: {s['fichero']}: {s['motivo']}")
    print({0: "Código 0: nada que marcar.", 1: f"Código 1: {len(r['hallazgos'])} hallazgos (sin triar).",
           3: "Código 3: algún fichero no se pudo leer."}[r["codigo"]])
    return r["codigo"]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(4)
