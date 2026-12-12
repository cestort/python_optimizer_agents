"""Comprobaciones de configuración siguiendo el VALOR (ronda 3), con el resolvedor de valores.py. Las usa
por_defecto.py. Cada una pregunta qué valor llega a un parámetro o a un ajuste, venga por un argumento con nombre o
posicional, el valor por defecto de un parámetro, un **diccionario (también importado), una asignación al atributo del
objeto, un valor de reserva o la clase de configuración que se carga (con herencia):

  depuración        FastAPI/Starlette(debug=…), app.run(debug=…), DebuggedApplication(evalex=…), x.debug = …, y el
                    ajuste DEBUG (módulos de ajustes, app.config, clases de configuración usadas). (F1/A1/D1)
  secretos          SECRET_KEY y los demás nombres de secreto, y secret_key=/key de SessionMiddleware, jwt.encode y
                    jwt.decode, itsdangerous: un valor que llega por una RESERVA (getenv(…, "dev"), `or app.name`,
                    el valor por defecto de un parámetro). (C6, F2)
  TLS               verify=False (requests, httpx, sesiones), ssl=False / verify_ssl=False (aiohttp), CERT_NONE,
                    x.verify = False, ctx.check_hostname = False, ctx.verify_mode = CERT_NONE,
                    ssl._create_unverified_context(). (C8)
  CORS              CORSMiddleware y flask-cors con cualquier origen y credenciales; CORS_ALLOW_ALL_ORIGINS con
                    CORS_ALLOW_CREDENTIALS; CORS_ORIGINS "*" con CORS_SUPPORTS_CREDENTIALS. (A2/C19)
  cookies           set_cookie sin httponly (también por posición o **opciones), SameSite=None sin Secure;
                    SESSION_COOKIE_SECURE/HTTPONLY a False. (C17/F6)
  CSRF              WTF_CSRF_ENABLED / WTF_CSRF_CHECK_DEFAULT a False, csrf.exempt, una clase de autenticación de DRF
                    que anula enforce_csrf. (F3/D2)
  hashers           PBKDF2 con pocas iteraciones (también por una constante), bcrypt con coste bajo,
                    PASSWORD_HASHERS débil, make_password/generate_password_hash débiles. (C7)
  límites           MAX_CONTENT_LENGTH = None, DATA_UPLOAD_MAX_* = None. (F7/D8)
  proxy             forwarded_allow_ips / trusted_hosts / FORWARDED_ALLOW_IPS = "*" (uvicorn, gunicorn.conf.py). (A8)
  XML               XMLParser(resolve_entities/load_dtd/no_network) resuelto. (C10)
  JWT               decode con la firma sin verificar (options, verify=False), algoritmos que incluyen «none» o mezclan
                    simétricos y asimétricos, sin algoritmos; get_unverified_claims. (A4)
Solo marca un valor peligroso que SÍ puede llegar; lo desconocido no se da por seguro ni por peligroso.
"""
from __future__ import annotations

import ast
import re

import comun_seguridad as cs
import flujo
import valores as vl

DESARROLLO = re.compile(r"(?i)(^|[_./])(dev|desarroll|test|tests|prueba|pruebas|local|debug)([_./]|$)|development")
COOKIE_SENSIBLE = re.compile(r"(?i)(sesi|sess|token|auth|jwt|sid|clave|csrf|xsrf|remember|recordar|login|acceso|access|"
                             r"refresh|secret|secreto|firma|usuario|user|identidad)")
SIMETRICOS = re.compile(r"^HS\d+$", re.I)
ASIMETRICOS = re.compile(r"^(RS|ES|PS|ED)\w*$", re.I)
AJUSTES = {"DEBUG", "SESSION_COOKIE_SECURE", "SESSION_COOKIE_HTTPONLY", "SESSION_COOKIE_SAMESITE", "WTF_CSRF_ENABLED",
           "WTF_CSRF_CHECK_DEFAULT", "CORS_ALLOW_ALL_ORIGINS", "CORS_ORIGIN_ALLOW_ALL", "CORS_ALLOW_CREDENTIALS",
           "CORS_ORIGINS", "CORS_SUPPORTS_CREDENTIALS", "MAX_CONTENT_LENGTH", "DATA_UPLOAD_MAX_MEMORY_SIZE",
           "DATA_UPLOAD_MAX_NUMBER_FIELDS", "DATA_UPLOAD_MAX_NUMBER_FILES", "PASSWORD_HASHERS", "FORWARDED_ALLOW_IPS"}
HASHERS_DEBILES = re.compile(r"(MD5|SHA1|Unsalted|Crypt)PasswordHasher")


def verdadero(v) -> bool:
    return v is True or (isinstance(v, str) and v.strip().lower() in ("1", "true", "yes", "on", "si", "sí"))


def falso(v) -> bool:
    return v is False or v == 0 and not isinstance(v, str) or (
        isinstance(v, str) and v.strip().lower() in ("0", "false", "no", "off"))


def comodin(v) -> bool:
    return v == "*" or (isinstance(v, (list, tuple, set)) and "*" in v) or (isinstance(v, str) and v.strip() == "*")


BOOLEANOS = {"0", "1", "true", "false", "yes", "no", "on", "off", "si", "sí"}


def de_reserva(v: vl.Valor, nombre: str = "") -> bool:
    """Un secreto que llega por una reserva: un literal no vacío o un valor predecible. Un booleano en un nombre que
    también es de control (COMPROBAR_FIRMA = getenv(…, "0")) es un control, no un secreto."""
    if isinstance(v.valor, str) and v.valor.strip().lower() in BOOLEANOS and (
            re.search(cs.RE_CONTROL, nombre, re.I) or re.search(cs.RE_DESACTIVA, nombre, re.I)):
        return False
    return v.origen in ("reserva", "predecible", "defecto_parametro") and (
        v.valor is vl.PREDECIBLE or (isinstance(v.valor, (str, bytes)) and len(v.valor) > 0))


class Revisor:
    def __init__(self, proyecto: vl.Proyecto, poner):
        self.p, self.poner_ = proyecto, poner

    def poner(self, tipo, rel, linea, cat, salida, valores_=None, **extra):
        if valores_:
            salida += f" · llega por: {vl.via(valores_[0])}"
            if valores_[0].fichero and valores_[0].fichero != rel:
                extra["valor_en"] = valores_[0].fichero
        self.poner_(tipo, rel, linea, cat, salida, **extra)

    def marco(self, rel: str) -> str:
        texto = ast.unparse(self.p.arboles[rel])[:200000]
        if "INSTALLED_APPS" in texto or "django" in texto:
            return "django"
        if "fastapi" in texto or "starlette" in texto:
            return "fastapi"
        return "flask"

    def cat_debug(self, rel):
        return {"django": "D1", "fastapi": "A1", "flask": "F1"}[self.marco(rel)]

    # ------------------------------------------------------------------------------------------------------------
    def revisar(self):
        for rel, arbol in self.p.arboles.items():
            alias = flujo.alias_de(arbol)
            for n in ast.walk(arbol):
                if isinstance(n, ast.Call):
                    self.llamada(n, rel, alias)
                elif isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Attribute):
                            self.atributo(t, n, rel)
                elif isinstance(n, ast.ClassDef):
                    self.clase_drf(n, rel)
        self.ajustes()

    def arg(self, n, nombre, posicion, rel):
        return self.p.argumento(n, nombre, posicion, rel)

    def llamada(self, n: ast.Call, rel: str, alias):
        nombre = flujo.nombre_completo(n, alias)
        fin = nombre.split(".")[-1]
        primero = ast.unparse(n.args[0]).split(".")[-1] if n.args else ""
        # --- depuración
        if fin in ("FastAPI", "Starlette"):
            v = vl.peligroso(self.arg(n, "debug", None, rel), verdadero)
            if v:
                self.poner("depuracion-encendida", rel, n.lineno, "A1", f"{fin}(debug=…) llega a True", v)
        elif fin == "run" and not nombre.startswith("uvicorn"):
            v = vl.peligroso(self.arg(n, "debug", 2, rel), verdadero)
            if v:
                self.poner("depuracion-encendida", rel, n.lineno, "F1", f"{ast.unparse(n)[:80]}: debug llega a True", v)
        elif fin == "DebuggedApplication":
            v = vl.peligroso(self.arg(n, "evalex", 1, rel), verdadero)
            if v:
                self.poner("depuracion-encendida", rel, n.lineno, "F1", "DebuggedApplication con la consola (evalex)", v)
        # --- TLS
        if not re.search(r"(?i)(jwt|jose|jws)", nombre):
            for parametro in ("verify", "ssl", "verify_ssl"):
                if any(k.arg == parametro or k.arg is None for k in n.keywords):
                    v = vl.peligroso(self.arg(n, parametro, None, rel), falso)
                    if v:
                        self.poner("tls-sin-verificar", rel, n.lineno, "C8",
                                   f"{ast.unparse(n)[:80]}: {parametro} llega a False (no se comprueba el certificado)", v)
                        break
            cr = self.arg(n, "cert_reqs", None, rel)
            if cr and (any(v.conocido and str(v.valor).upper().endswith("CERT_NONE") for v in cr) or
                       any("CERT_NONE" in ast.unparse(k.value) for k in n.keywords if k.arg == "cert_reqs")):
                self.poner("tls-sin-verificar", rel, n.lineno, "C8", f"{ast.unparse(n)[:80]}: cert_reqs=CERT_NONE")
        if fin == "_create_unverified_context":
            self.poner("tls-sin-verificar", rel, n.lineno, "C8", "ssl._create_unverified_context()")
        # --- CORS
        es_mw = fin in ("add_middleware", "Middleware") and n.args
        if (es_mw and primero == "CORSMiddleware") or fin == "CORSMiddleware":
            origenes = self.arg(n, "allow_origins", None, rel)
            regex = self.arg(n, "allow_origin_regex", None, rel)
            cred = vl.peligroso(self.arg(n, "allow_credentials", None, rel), verdadero)
            amplio = vl.peligroso(origenes, comodin) + vl.peligroso(
                regex, lambda r: isinstance(r, str) and re.fullmatch(r, "https://malo.example") is not None)
            if cred and amplio:
                self.poner("cors-comodin-con-credenciales", rel, n.lineno, "A2",
                           "CORSMiddleware: cualquier origen y allow_credentials llegan juntos", amplio + cred)
        if nombre.endswith("CORS") and fin == "CORS":
            cred = vl.peligroso(self.arg(n, "supports_credentials", None, rel), verdadero)
            origenes = self.arg(n, "origins", None, rel)
            if cred and (origenes is None and self.arg(n, "resources", None, rel) is None or
                         vl.peligroso(origenes, comodin)):
                self.poner("cors-comodin-con-credenciales", rel, n.lineno, "C19",
                           "flask-cors: cualquier origen con supports_credentials", cred)
        # --- cookies
        if fin in ("set_cookie", "set_signed_cookie"):
            nombres = self.arg(n, "key", 0, rel) or []
            conocidos = [v for v in nombres if v.conocido and isinstance(v.valor, str)]
            if not (conocidos and not any(COOKIE_SENSIBLE.search(v.valor) for v in conocidos)):
                httponly = self.arg(n, "httponly", 7, rel)
                if httponly is None or vl.peligroso(httponly, falso):
                    self.poner("cookie-sin-httponly", rel, n.lineno, "C17",
                               f"{ast.unparse(n)[:90]}: la cookie se puede leer desde JavaScript", httponly)
            samesite = vl.peligroso(self.arg(n, "samesite", 8, rel), lambda v: str(v).lower() == "none" and v is not None)
            seguro = self.arg(n, "secure", 6, rel)
            if samesite and not vl.peligroso(seguro, verdadero):
                self.poner("cookie-samesite-none-sin-secure", rel, n.lineno, "C17",
                           f"{ast.unparse(n)[:80]}: SameSite=None sin secure", samesite)
        if (es_mw and primero == "SessionMiddleware") or fin == "SessionMiddleware":
            samesite = vl.peligroso(self.arg(n, "same_site", None, rel), lambda v: str(v).lower() == "none")
            if samesite and not vl.peligroso(self.arg(n, "https_only", None, rel), verdadero):
                self.poner("cookie-samesite-none-sin-secure", rel, n.lineno, "C17", "SessionMiddleware(same_site='none')"
                           " sin https_only", samesite)
            self.secreto_de_parametro(n, rel, "secret_key", None, "SessionMiddleware(secret_key=…)")
        # --- secretos que llegan a un parámetro por una reserva
        if nombre in ("jwt.encode", "jwt.decode", "jose.jwt.encode", "jose.jwt.decode") or fin in (
                "URLSafeTimedSerializer", "URLSafeSerializer", "TimedSerializer", "Serializer", "Signer"):
            posicion = 1 if fin in ("encode", "decode") else 0
            self.secreto_de_parametro(n, rel, "key" if fin in ("encode", "decode") else "secret_key", posicion,
                                      f"{fin}(clave)")
        # --- proxy de confianza
        if nombre in ("uvicorn.run", "uvicorn.Config") or fin == "Config" and "uvicorn" in nombre:
            v = vl.peligroso(self.arg(n, "forwarded_allow_ips", None, rel), comodin)
            if v:
                self.poner("proxy-confia-en-cualquiera", rel, n.lineno, "A8", "uvicorn: forwarded_allow_ips llega a '*'", v)
        if (es_mw and primero == "ProxyHeadersMiddleware") or fin == "ProxyHeadersMiddleware":
            v = vl.peligroso(self.arg(n, "trusted_hosts", None, rel), comodin)
            if v:
                self.poner("proxy-confia-en-cualquiera", rel, n.lineno, "A8", "ProxyHeadersMiddleware(trusted_hosts='*')", v)
        # --- hashers
        if fin == "pbkdf2_hmac":
            v = vl.peligroso(self.arg(n, "iterations", 3, rel), lambda x: isinstance(x, int) and x < 100_000)
            if v:
                self.poner("contrasena-con-hash-debil", rel, n.lineno, "C7", f"pbkdf2_hmac con {v[0].valor} iteraciones", v)
        elif fin == "gensalt":
            v = vl.peligroso(self.arg(n, "rounds", 0, rel), lambda x: isinstance(x, int) and x < 10)
            if v:
                self.poner("contrasena-con-hash-debil", rel, n.lineno, "C7", f"bcrypt.gensalt con coste {v[0].valor}", v)
        elif fin == "make_password":
            v = vl.peligroso(self.arg(n, "hasher", 2, rel), lambda x: re.search(r"(?i)(md5|sha1|unsalted|crypt)", str(x)))
            if v:
                self.poner("contrasena-con-hash-debil", rel, n.lineno, "C7", f"make_password con {v[0].valor}", v)
        elif fin == "generate_password_hash":
            def debil(m):
                m = str(m)
                it = re.match(r"pbkdf2:\w+:(\d+)", m)
                return m.split(":")[0] in ("md5", "sha1", "sha256", "sha512", "plain") or (it and int(it.group(1)) < 100_000)
            v = vl.peligroso(self.arg(n, "method", 1, rel), debil)
            if v:
                self.poner("contrasena-con-hash-debil", rel, n.lineno, "C7", f"generate_password_hash(method={v[0].valor!r})", v)
        # --- XML
        if fin == "XMLParser":
            v = vl.peligroso(self.arg(n, "resolve_entities", None, rel), verdadero) + vl.peligroso(
                self.arg(n, "load_dtd", None, rel), verdadero) + vl.peligroso(self.arg(n, "no_network", None, rel), falso)
            if v:
                self.poner("xml-entidades-externas", rel, n.lineno, "C10", f"{ast.unparse(n)[:90]}", v)
        # --- JWT
        if fin == "decode" and re.match(r"^(jwt|jose\.jwt|jose\.jws|jws)\.", nombre):
            opciones = self.arg(n, "options", None, rel)
            sin_firma = vl.peligroso(opciones, lambda d: isinstance(d, dict) and falso(d.get("verify_signature", True)))
            sin_firma += vl.peligroso(self.arg(n, "verify", None, rel), falso)
            if sin_firma:
                self.poner("jwt-sin-verificar", rel, n.lineno, "A4", "jwt.decode con la firma sin verificar", sin_firma)
            algoritmos = self.arg(n, "algorithms", 2, rel)
            if algoritmos is None:
                self.poner("jwt-sin-algoritmos", rel, n.lineno, "A4", "jwt.decode sin algoritmos fijos")
            else:
                for v in algoritmos:
                    lista = v.valor if isinstance(v.valor, (list, tuple, set)) else [v.valor] if v.conocido else []
                    textos = [str(x) for x in lista if not isinstance(x, vl._Desconocido)]
                    if v.conocido and v.valor is None:
                        self.poner("jwt-sin-algoritmos", rel, n.lineno, "A4", "jwt.decode(algorithms=None)", [v])
                    elif any(x.lower() == "none" for x in textos):
                        self.poner("jwt-algoritmo-none", rel, n.lineno, "A4", f"algoritmos {textos}: incluye «none»", [v])
                    elif any(SIMETRICOS.match(x) for x in textos) and any(ASIMETRICOS.match(x) for x in textos):
                        self.poner("jwt-algoritmos-mezclados", rel, n.lineno, "A4",
                                   f"algoritmos {textos}: simétricos y asimétricos mezclados (confusión de clave)", [v])
        if fin == "get_unverified_claims" and re.match(r"^(jwt|jose)", nombre):
            self.poner("jwt-sin-verificar", rel, n.lineno, "A4", f"{nombre}: lee el token sin comprobar la firma")
        # --- CSRF desactivado
        if fin == "exempt" and isinstance(n.func, ast.Attribute) and re.search(r"(?i)csrf", ast.unparse(n.func.value)):
            self.poner("csrf-desactivado", rel, n.lineno, "F3", f"{ast.unparse(n)[:80]}: la vista queda sin CSRF")

    def secreto_de_parametro(self, n, rel, nombre, posicion, que):
        v = [x for x in (self.arg(n, nombre, posicion, rel) or []) if de_reserva(x)]
        if v:
            self.poner("secreto-de-reserva", rel, n.lineno, "C6", f"{que}: la clave llega por una reserva escrita o "
                       "predecible", v)

    def atributo(self, t: ast.Attribute, n: ast.Assign, rel: str):
        valores_ = self.p.resolver(n.value, rel)
        if t.attr == "debug" and vl.peligroso(valores_, verdadero):
            self.poner("depuracion-encendida", rel, n.lineno, self.cat_debug(rel), f"{ast.unparse(t)} = True",
                       vl.peligroso(valores_, verdadero))
        if t.attr in ("verify", "check_hostname") and vl.peligroso(valores_, falso):
            self.poner("tls-sin-verificar", rel, n.lineno, "C8", f"{ast.unparse(t)} = False", vl.peligroso(valores_, falso))
        if t.attr == "verify_mode" and "CERT_NONE" in ast.unparse(n.value):
            self.poner("tls-sin-verificar", rel, n.lineno, "C8", f"{ast.unparse(t)} = CERT_NONE")
        if t.attr in ("secret_key", "SECRET_KEY") and [v for v in valores_ if de_reserva(v)]:
            self.poner("secreto-de-reserva", rel, n.lineno, "F2" if self.marco(rel) == "flask" else "C6",
                       f"{ast.unparse(t)}: la clave llega por una reserva", [v for v in valores_ if de_reserva(v)])

    def clase_drf(self, c: ast.ClassDef, rel: str):
        for m in c.body:
            if isinstance(m, ast.FunctionDef) and m.name == "enforce_csrf":
                cuerpo = [s for s in m.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
                if all(isinstance(s, ast.Pass) or (isinstance(s, ast.Return) and (s.value is None or (
                        isinstance(s.value, ast.Constant) and s.value.value in (None, True)))) for s in cuerpo):
                    self.poner("csrf-desactivado", rel, m.lineno, "D2",
                               f"{c.name}.enforce_csrf no hace nada: la autenticación por sesión queda sin CSRF")

    # ------------------------------------------------------------------------------------------------------------
    def asignaciones_de_ajustes(self):
        """[(contexto, NOMBRE, expr, rel, línea)] de los ajustes: módulos, app.config[…], update(), clases usadas."""
        out = []
        usadas = set()
        for rel, arbol in self.p.arboles.items():
            for n in ast.walk(arbol):
                if isinstance(n, ast.Call) and flujo.nombre_llamada(n).endswith(("from_object", "from_pyfile")) and n.args:
                    for v in self.p.resolver(n.args[0], rel):
                        if isinstance(v.valor, str):
                            usadas.add(v.valor.split(".")[-1].split(":")[-1])
                    usadas.add(ast.unparse(n.args[0]).split(".")[-1])
        for rel, arbol in self.p.arboles.items():
            modulo_dev = bool(DESARROLLO.search(rel))
            for s in arbol.body:
                objetivos = s.targets if isinstance(s, ast.Assign) else [s.target] if isinstance(s, ast.AnnAssign) else []
                for t in objetivos:
                    if isinstance(t, ast.Name) and (t.id in AJUSTES or cs.es_nombre_secreto(t.id) or
                                                    t.id == "forwarded_allow_ips") and s.value is not None:
                        out.append(((rel, None), t.id.upper(), s.value, rel, s.lineno, modulo_dev))
            for n in ast.walk(arbol):
                if isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Subscript) and ast.unparse(t.value).endswith("config") and \
                                isinstance(t.slice, ast.Constant) and isinstance(t.slice.value, str):
                            out.append(((rel, "config"), t.slice.value.upper(), n.value, rel, n.lineno, False))
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and \
                        n.func.attr in ("update", "from_mapping") and ast.unparse(n.func.value).endswith("config"):
                    for k in n.keywords:
                        if k.arg:
                            out.append(((rel, "config"), k.arg.upper(), k.value, rel, n.lineno, False))
                        else:
                            for v in self.p.resolver(k.value, rel):
                                if isinstance(v.valor, dict):
                                    for clave, valor in v.valor.items():
                                        out.append(((rel, "config"), str(clave).upper(), ast.Constant(valor)
                                                    if not isinstance(valor, vl._Desconocido) else k.value, rel,
                                                    n.lineno, False))
                    for a in n.args:
                        for v in self.p.resolver(a, rel):
                            if isinstance(v.valor, dict):
                                for clave, valor in v.valor.items():
                                    if not isinstance(valor, vl._Desconocido):
                                        out.append(((rel, "config"), str(clave).upper(), ast.Constant(valor), rel,
                                                    n.lineno, False))
                if isinstance(n, ast.ClassDef):
                    bases = " ".join(ast.unparse(b) for b in n.bases)
                    es_conf = re.search(r"(?i)(config|ajustes|settings)", n.name + " " + bases)
                    if not es_conf:
                        continue
                    de_desarrollo = bool(DESARROLLO.search(n.name)) and n.name not in usadas
                    nombres = set()
                    for c in n.body:
                        objetivo = c.targets[0] if isinstance(c, ast.Assign) and len(c.targets) == 1 else (
                            c.target if isinstance(c, ast.AnnAssign) else None)
                        if isinstance(objetivo, ast.Name):
                            nombres.add(objetivo.id)
                    for base in n.bases:                     # ajustes heredados: el valor efectivo en esta clase
                        h = self.p.buscar_clase(ast.unparse(base), rel)
                        if h:
                            for c in h[1].body:
                                if isinstance(c, (ast.Assign, ast.AnnAssign)):
                                    o = c.targets[0] if isinstance(c, ast.Assign) else c.target
                                    if isinstance(o, ast.Name):
                                        nombres.add(o.id)
                    for nombre in nombres:
                        if nombre.upper() in AJUSTES or cs.es_nombre_secreto(nombre):
                            a = self.p.atributo_de_clase(rel, n, nombre)
                            if a:
                                out.append(((rel, n.name), nombre.upper(), a[1], a[0], a[2].lineno, de_desarrollo))
        return out

    def ajustes(self):
        grupos = {}
        for contexto, nombre, expr, rel, linea, dev in self.asignaciones_de_ajustes():
            grupos.setdefault(contexto, {})[nombre] = (expr, rel, linea, dev)
        for contexto, ajustes in grupos.items():
            val = {k: self.p.resolver(v[0], v[1]) for k, v in ajustes.items()}
            for nombre, (expr, rel, linea, dev) in ajustes.items():
                vs = val[nombre]
                if nombre == "DEBUG" and not dev and vl.peligroso(vs, verdadero):
                    pel = vl.peligroso(vs, verdadero)
                    tipo = "depuracion-por-defecto" if contexto[1] not in (None, "config") or any(
                        v.origen in ("reserva", "defecto_parametro") for v in pel) else "depuracion-encendida"
                    self.poner(tipo, rel, linea, self.cat_debug(rel), f"DEBUG llega a True ({contexto[1] or 'módulo'})", pel)
                elif cs.es_nombre_secreto(nombre) and [v for v in vs if de_reserva(v, nombre)]:
                    self.poner("secreto-de-reserva", rel, linea,
                               "F2" if nombre == "SECRET_KEY" and self.marco(rel) == "flask" else "C6",
                               f"{nombre}: el secreto llega por una reserva escrita o predecible",
                               [v for v in vs if de_reserva(v, nombre)])
                elif nombre in ("SESSION_COOKIE_SECURE", "SESSION_COOKIE_HTTPONLY") and vl.peligroso(vs, falso):
                    self.poner("cookie-sin-httponly" if nombre.endswith("HTTPONLY") else "cookie-sin-secure", rel, linea,
                               "F6" if self.marco(rel) == "flask" else "C17", f"{nombre} = False", vl.peligroso(vs, falso))
                elif nombre == "SESSION_COOKIE_SAMESITE" and vl.peligroso(vs, lambda v: str(v).lower() == "none" and v is not None) \
                        and not vl.peligroso(val.get("SESSION_COOKIE_SECURE"), verdadero):
                    self.poner("cookie-samesite-none-sin-secure", rel, linea, "C17", "SESSION_COOKIE_SAMESITE = 'None' "
                               "sin SESSION_COOKIE_SECURE")
                elif nombre in ("WTF_CSRF_ENABLED", "WTF_CSRF_CHECK_DEFAULT") and vl.peligroso(vs, falso):
                    self.poner("csrf-desactivado", rel, linea, "F3", f"{nombre} = False", vl.peligroso(vs, falso))
                elif nombre in ("CORS_ALLOW_ALL_ORIGINS", "CORS_ORIGIN_ALLOW_ALL") and vl.peligroso(vs, verdadero) and \
                        vl.peligroso(val.get("CORS_ALLOW_CREDENTIALS"), verdadero):
                    self.poner("cors-comodin-con-credenciales", rel, linea, "C19",
                               f"{nombre} y CORS_ALLOW_CREDENTIALS llegan a True", vl.peligroso(vs, verdadero))
                elif nombre == "CORS_ORIGINS" and vl.peligroso(vs, comodin) and \
                        vl.peligroso(val.get("CORS_SUPPORTS_CREDENTIALS"), verdadero):
                    self.poner("cors-comodin-con-credenciales", rel, linea, "C19",
                               "CORS_ORIGINS '*' con CORS_SUPPORTS_CREDENTIALS", vl.peligroso(vs, comodin))
                elif nombre == "MAX_CONTENT_LENGTH" and vl.peligroso(vs, lambda v: v is None):
                    self.poner("sin-limite-de-cuerpo", rel, linea, "F7", "MAX_CONTENT_LENGTH = None")
                elif nombre.startswith("DATA_UPLOAD_MAX_") and vl.peligroso(vs, lambda v: v is None):
                    self.poner("sin-limite-de-cuerpo", rel, linea, "D8", f"{nombre} = None")
                elif nombre == "PASSWORD_HASHERS" and vl.peligroso(
                        vs, lambda v: isinstance(v, (list, tuple)) and v and HASHERS_DEBILES.search(str(v[0]))):
                    self.poner("contrasena-con-hash-debil", rel, linea, "C7", "PASSWORD_HASHERS empieza por un hasher débil")
                elif nombre == "FORWARDED_ALLOW_IPS" and vl.peligroso(vs, comodin):
                    self.poner("proxy-confia-en-cualquiera", rel, linea, "A8", "forwarded_allow_ips llega a '*'",
                               vl.peligroso(vs, comodin))


def revisar(proyecto: vl.Proyecto, poner) -> None:
    Revisor(proyecto, poner).revisar()
