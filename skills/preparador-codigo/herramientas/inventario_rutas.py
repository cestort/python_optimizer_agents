"""Inventario de rutas con su protección DECLARADA (fase 2, S2; diseño §4.A.4): de cada ruta, el método, la ruta en
sintaxis de Starlette, la vista, el fichero y la línea, y la protección que se ve en el código cargado:
  - Flask: decoradores (Flask-Login login_required…, propios), funciones before_request de la app y del blueprint;
  - Django: login_required, permission_required, user_passes_test (con lo que comprueba), staff_member_required, los
    mixins de acceso de las vistas de clase, el middleware LoginRequiredMiddleware, el admin y, en DRF,
    permission_classes (o el valor por defecto de DEFAULT_PERMISSION_CLASSES);
  - FastAPI: el árbol de Depends de cada ruta, con las dependencias del router y de include_router (FastAPI >= 0.16x
    las esconde en app.routes; se recorren con effective_candidates), y qué esquemas de seguridad hay debajo.
Un decorador o una dependencia que no se reconoce sale como «desconocido», con su nombre: puede proteger o no.

  <python del proyecto> inventario_rutas.py --marco flask   --app paquete:create_app [--config …] --raiz <copia> --salida <trabajo>/seguridad/rutas.json
  <python del proyecto> inventario_rutas.py --marco django  --ajustes paquete.settings --raiz … --salida …
  <python del proyecto> inventario_rutas.py --marco fastapi --app paquete.main:app --raiz … --salida …
  <python del proyecto> inventario_rutas.py --adaptador <trabajo>/seguridad/adaptador_seguridad.py --raiz … --salida …
  opciones: [--entorno <entorno.sh>] [--ruta <carpeta>]… [--tope 120]
  python inventario_rutas.py --autoprueba

Se ejecuta con el intérprete del PROYECTO y desde el directorio donde arranca la aplicación. Importar el proyecto
ejecuta su código: se hace DENTRO DEL CORTE DE RED (corte_red.py, con la lista de puertos locales vacía). Con
--adaptador, la aplicación sale de preparar() + aplicacion() del adaptador de la ficha (contrato 8), en una carpeta
temporal.

Escribe `rutas.json` FUERA de la copia (--salida dentro de --raiz da código 2): en la carpeta de trabajo del
preparador, `<trabajo>/seguridad/rutas.json`, junto a donde irán la ficha y el adaptador. Contenido: {"version": 1,
"marco", "rutas": [{metodo, ruta, vista, fichero, linea, nombre, parametros, proteccion: [{tipo, nombre, detalle,
origen, argumentos, lee}], proteccion_resumen, proteccion_parece, proteccion_argumentos, decoradores}],
"configuracion": {…}, "carga": {cómo se cargó: --app, --ajustes…}, "escrito_en_proyecto", "avisos", "sin_medir",
"codigo"}. `proteccion_resumen`: ninguna · login · staff · rol · permiso · publica_declarada · desconocida. Si hay
algo más que la sesión que no se entiende (un decorador propio que envuelve login_required, varias permission_classes
con una propia, una dependencia de FastAPI que envuelve a la de la sesión), el resumen es «rol» (si lleva argumentos
de texto, en proteccion_argumentos) o «desconocida», NUNCA «login». Si al cargarse la aplicación escribe en la copia
(su base por defecto), sale en `escrito_en_proyecto` y da código 3.

Códigos: 0 inventario completo · 2 uso incorrecto · 3 algo sin recorrer o sin clasificar (manda) · 4 no carga.
"""
from __future__ import annotations

import argparse
import ast
import inspect
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
VERSION = "0.2.0-s2"
#: solo para los casos «rompe» de la autoprueba: INVENTARIO_SIN=cierres apaga la búsqueda de envoltorios propios
#: en los cierres; INVENTARIO_SIN=identidad, el filtro de los envoltorios que no miran quién llama
SIN = {x.strip() for x in os.environ.get("INVENTARIO_SIN", "").split(",") if x.strip()}

#: decoradores y envoltorios conocidos por su nombre → tipo
DECORADORES = {
    "login_required": "login", "fresh_login_required": "login", "auth_required": "login", "jwt_required": "login",
    "token_required": "login", "authenticated_only": "login", "requires_auth": "login", "login_requerido": "login",
    "permission_required": "permiso", "permissions_required": "permiso", "permission_classes": "permiso",
    "user_passes_test": "prueba", "staff_member_required": "staff", "superuser_required": "rol",
    "roles_required": "rol", "roles_accepted": "rol", "admin_required": "rol", "admins_only": "rol",
}
#: decoradores que no protegen, pero que interesan al auditor
OTROS = {"csrf_exempt", "require_POST", "require_GET", "require_safe", "require_http_methods", "ratelimit", "limit",
         "cache_page", "never_cache", "api_view", "method_decorator"}
MODULOS_CONOCIDOS = ("flask_login", "django.contrib.auth", "django.contrib.admin", "flask_security",
                     "flask_jwt_extended", "rest_framework", "flask_httpauth", "flask_principal", "flask_praetorian")
RE_PARECE = [(re.compile(r"(superuser|superusuario|admin|staff|root|jefe)", re.I), "rol"),
             (re.compile(r"(perm|scope|role|rol_|grupo|group)", re.I), "permiso"),
             (re.compile(r"(login|auth|user|usuario|token|session|sesion|current|actual|verif|bearer|jwt)", re.I), "login")]
RE_RUTA_DECORADOR = re.compile(r"(^|\.)(route|get|post|put|patch|delete|head|options|websocket|api_route|add_url_rule)$")


def parece(nombre: str) -> str | None:
    for rx, tipo in RE_PARECE:
        if rx.search(nombre or ""):
            return tipo
    return None


#: lo que un envoltorio propio lee del usuario y dice algo de quién entra (para la persona, no para decidir)
LEE_INTERESA = re.compile(r"^(is_staff|is_superuser|is_admin|es_admin|admin|groups?|grupos?|roles?|rol|role|tipo|type|"
                          r"perm\w*|has_perms?|permisos?|scopes?|is_active|activo|is_authenticated|nivel|level)$", re.I)


def _valores_del_cierre(f) -> list:
    out = []
    for c in getattr(f, "__closure__", None) or ():
        try:
            out.append(c.cell_contents)
        except ValueError:
            pass
    return out


def _funciones_del_cierre(f) -> list:
    return [v for v in _valores_del_cierre(f) if inspect.isfunction(v)]


def argumentos_de(f) -> list:
    """Los textos con que se construyó un envoltorio o una dependencia (`requiere_rol("empleado", "admin")`,
    `grupo_requerido("x")`): los valores de texto de su cierre. Son lo que el código pide HOY, no lo esperado."""
    out = []
    for v in _valores_del_cierre(f):
        if isinstance(v, str) and 0 < len(v) <= 60:
            out.append(v)
        elif isinstance(v, (tuple, list, set, frozenset)) and v and all(isinstance(x, str) for x in v):
            out += sorted(v) if isinstance(v, (set, frozenset)) else list(v)
    return list(dict.fromkeys(out))[:10]


def lee_de(code) -> list:
    """Los atributos del usuario que mira un envoltorio (co_names, también de sus funciones internas y lambdas)."""
    nombres, pila = set(), [code]
    while pila:
        c = pila.pop()
        nombres.update(n for n in c.co_names if LEE_INTERESA.match(n))
        pila += [k for k in c.co_consts if hasattr(k, "co_names")]
    return sorted(nombres)


#: lo que delata que un envoltorio propio mira QUIÉN llama (la sesión, el usuario, un rol) o niega el paso por eso
RE_IDENTIDAD = re.compile(r"(user|usuario|sesion|session|authed|auth|admin|login|logged|token|jwt|identit|perm|role|"
                          r"^rol|_rol|grupo|group|staff|superuser|cuenta|account|socio|miembro|member|PermissionDenied|"
                          r"Forbidden|Unauthorized)", re.I)


def mira_identidad(code) -> bool:
    """¿El envoltorio (o sus funciones internas) usa algo de la identidad de quien llama, o responde 401/403?
    Un decorador propio que valida los argumentos, cachea o mide no es una comprobación de acceso."""
    pila = [code]
    while pila:
        c = pila.pop()
        if any(RE_IDENTIDAD.search(n) for n in c.co_names) or any(k in (401, 403) for k in c.co_consts
                                                                   if isinstance(k, int)):
            return True
        pila += [k for k in c.co_consts if hasattr(k, "co_names")]
    return False


def textos_de(code) -> list:
    """Las constantes de texto de una función y sus lambdas (el nombre de un grupo en un user_passes_test)."""
    out, pila = [], [code]
    while pila:
        c = pila.pop()
        for k in c.co_consts:
            if isinstance(k, str) and 0 < len(k) <= 60 and k.isprintable() and not k.startswith(("<", " ")):
                out.append(k)
            elif hasattr(k, "co_consts"):
                pila.append(k)
    return list(dict.fromkeys(out))[:10]


class Inventario:
    def __init__(self, raiz: Path, marco: str):
        self.raiz = raiz.resolve()
        self.marco = marco
        self._arboles = {}
        self.avisos = []
        self.sin_medir = []

    # ---------------------------------------------------------------------------------------------------------
    def rel(self, fichero):
        if not fichero:
            return None
        try:
            return Path(fichero).resolve().relative_to(self.raiz).as_posix()
        except ValueError:
            return None

    def del_proyecto(self, obj) -> bool:
        try:
            f = inspect.getsourcefile(obj) or getattr(getattr(obj, "__code__", None), "co_filename", None)
        except TypeError:
            f = getattr(getattr(obj, "__code__", None), "co_filename", None)
        if not f:
            return False
        r = self.rel(f)
        return bool(r) and not re.search(r"(^|/)(venv|\.venv|site-packages)/", r)

    def arbol(self, fichero):
        if fichero not in self._arboles:
            try:
                self._arboles[fichero] = ast.parse(Path(fichero).read_bytes())
            except (OSError, SyntaxError, ValueError):
                self._arboles[fichero] = None
        return self._arboles[fichero]

    def decoradores_fuente(self, obj) -> list:
        """Los decoradores escritos sobre la función (o la clase) en el código: [(texto, nombre base, línea)]."""
        try:
            real = inspect.unwrap(obj)
        except (ValueError, TypeError):
            real = obj
        try:
            fichero = inspect.getsourcefile(real)
            _, linea = inspect.getsourcelines(real)
        except (TypeError, OSError):
            return []
        a = self.arbol(fichero) if fichero else None
        if a is None:
            return []
        nombre = getattr(real, "__name__", None)
        for n in ast.walk(a):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == nombre:
                primera = min([d.lineno for d in n.decorator_list] + [n.lineno])
                if primera == linea or n.lineno == linea:
                    out = []
                    for d in n.decorator_list:
                        cabeza = d.func if isinstance(d, ast.Call) else d
                        texto = ast.unparse(d) if hasattr(ast, "unparse") else ""
                        base = ast.unparse(cabeza) if hasattr(ast, "unparse") else getattr(cabeza, "id", "")
                        out.append((texto, base, d.lineno))
                    return out
        return []

    def envoltorios(self, obj) -> list:
        """La cadena de envoltorios en ejecución (decoradores aplicados con @ o llamándolos): [(fichero, nombre del
        código, función)]. Incluye los envoltorios PROPIOS escondidos: un decorador propio que envuelve
        login_required (`@wraps(vista) @login_required def envoltura`) queda dentro del cierre del de la biblioteca,
        fuera de la cadena de __wrapped__; sin buscarlo ahí, la ruta parecería «solo login»."""
        try:
            final = inspect.unwrap(obj)
        except (ValueError, TypeError):
            final = obj
        codigo_final = getattr(final, "__code__", None)
        out, pila, vistos = [], [obj], set()
        while pila and len(vistos) < 30:
            f = pila.pop(0)
            code = getattr(f, "__code__", None)
            if code is None or id(f) in vistos:
                continue
            vistos.add(id(f))
            w = getattr(f, "__wrapped__", None)
            if w is not None:
                out.append((code.co_filename, getattr(code, "co_qualname", code.co_name), f))
                pila.append(w)
            for v in ([] if "cierres" in SIN else _funciones_del_cierre(f)):
                c = v.__code__
                if v is final or c is codigo_final or id(v) in vistos or c.co_name == "<lambda>":
                    continue
                if not any(inspect.isfunction(x) for x in _valores_del_cierre(v)) or not self.del_proyecto(v):
                    continue                     # solo funciones propias que envuelven otra (no el test de un decorador)
                out.append((c.co_filename, getattr(c, "co_qualname", c.co_name), v))
                pila.append(v)
        return out

    def clasificar_funcion(self, obj, extra=None) -> list:
        prot = []
        textos = set()
        for fichero, qual, f in self.envoltorios(obj):
            fn = fichero.replace("\\", "/")
            origen = f"{self.rel(fichero) or Path(fichero).name}"
            if "django/contrib/auth/decorators" in fn:
                test = None
                libres = dict(zip(getattr(f.__code__, "co_freevars", ()), getattr(f, "__closure__", None) or ()))
                if "test_func" in libres:
                    try:
                        test = libres["test_func"].cell_contents
                    except ValueError:
                        test = None
                if test is not None and "is_authenticated" in test.__code__.co_names and \
                        "django/contrib/auth/decorators" in test.__code__.co_filename.replace("\\", "/"):
                    prot.append({"tipo": "login", "nombre": "login_required", "origen": "django.contrib.auth"})
                elif test is not None and "has_perms" in test.__code__.co_names + tuple(
                        n for c in (test.__code__.co_consts or ()) if hasattr(c, "co_names") for n in c.co_names):
                    perms = [c.cell_contents for c in (test.__closure__ or ()) if isinstance(c.cell_contents, (tuple, list, str))]
                    prot.append({"tipo": "permiso", "nombre": "permission_required", "detalle": str(perms)[:120],
                                 "origen": "django.contrib.auth"})
                else:
                    # staff o rol SOLO si la prueba no mira nada más que eso: `u.is_staff or u.groups…` es una
                    # comprobación que no se entiende (prueba), con lo que lee y sus textos para la persona
                    nombres = set(lee_de(test.__code__)) if test is not None else set()
                    resto = nombres - {"is_active", "is_authenticated"}
                    tipo = "staff" if resto == {"is_staff"} else "rol" if resto == {"is_superuser"} else "prueba"
                    entrada = {"tipo": tipo, "nombre": "user_passes_test", "detalle": f"usa {sorted(nombres)}",
                               "origen": "django.contrib.auth", "lee": sorted(nombres)}
                    if tipo == "prueba" and test is not None:
                        entrada["argumentos"] = textos_de(test.__code__)
                    prot.append(entrada)
                textos.add("auth")
            elif "django/contrib/admin" in fn:
                prot.append({"tipo": "staff", "nombre": qual.split(".")[0], "origen": "django.contrib.admin"})
            elif "flask_login" in fn:
                prot.append({"tipo": "login", "nombre": "login_required", "origen": "flask_login"})
            elif "django/views/decorators" in fn or "werkzeug" in fn or "functools" in fn:
                continue
            else:
                nombre = qual.split(".<locals>")[0]
                conocido = DECORADORES.get(nombre.split(".")[-1])
                if nombre.split(".")[-1] in OTROS or nombre.split(".")[-1].startswith(("ratelimit", "cache")):
                    prot.append({"tipo": "otro", "nombre": nombre, "detalle": "no protege (límite, caché, métodos)",
                                 "origen": origen})
                elif self.del_proyecto(f) and not conocido and not parece(nombre) and \
                        not mira_identidad(f.__code__) and "identidad" not in SIN:
                    prot.append({"tipo": "otro", "nombre": nombre, "detalle": "envoltorio propio que no mira quién "
                                 "llama (ni la sesión, ni el usuario, ni responde 401/403)", "origen": origen})
                elif self.del_proyecto(f):
                    entrada = {"tipo": "desconocido", "nombre": nombre, "parece": conocido or parece(nombre),
                               "origen": origen, "lee": lee_de(f.__code__)}
                    args = argumentos_de(f)
                    if args:
                        entrada["argumentos"] = args
                    prot.append(entrada)
                elif conocido:
                    prot.append({"tipo": conocido, "nombre": nombre, "origen": origen})
                elif parece(nombre) in ("rol", "login", "permiso"):
                    prot.append({"tipo": "desconocido", "nombre": nombre, "parece": parece(nombre), "origen": origen})
                else:
                    # un envoltorio de una biblioteca que no suena a protección (flask-restx Api.output, caché…)
                    prot.append({"tipo": "otro", "nombre": nombre, "detalle": "decorador de una biblioteca",
                                 "origen": origen})
        decs = []
        for texto, base, linea in self.decoradores_fuente(obj):
            if RE_RUTA_DECORADOR.search(base):
                continue
            decs.append(texto)
        if getattr(obj, "csrf_exempt", False):
            prot.append({"tipo": "otro", "nombre": "csrf_exempt", "detalle": "la vista no exige token CSRF"})
        if getattr(obj, "login_required", None) is False:
            prot.append({"tipo": "publica_declarada", "nombre": "login_not_required"})
        return prot, decs

    # ---------------------------------------------------------------------------------------------------------
    def proteccion(self, fila, app):
        obj = fila["_obj"]
        extra = fila.get("_extra") or {}
        prot, decs = [], []
        if self.marco == "flask":
            clase = getattr(obj, "view_class", None)
            if clase is not None:
                for d in getattr(clase, "decorators", []) or []:
                    prot.append({"tipo": DECORADORES.get(getattr(d, "__name__", ""), "desconocido"),
                                 "nombre": getattr(d, "__name__", repr(d)), "origen": "MethodView.decorators"})
                metodo = getattr(clase, fila["metodo"].lower(), None)
                if metodo is not None:
                    p, decs = self.clasificar_funcion(metodo)
                    prot += p
            p, d2 = self.clasificar_funcion(obj)
            prot += p
            decs += d2
            endpoint = extra.get("endpoint") or ""
            bps = [None] + [".".join(endpoint.split(".")[:i]) for i in range(1, endpoint.count(".") + 1)]
            for bp in bps:
                for f in (app.before_request_funcs or {}).get(bp, []):
                    _, fich, lin = _info(f)
                    prot.append({"tipo": "antes_de_peticion", "nombre": getattr(f, "__qualname__", repr(f)),
                                 "parece": parece(getattr(f, "__name__", "")),
                                 "detalle": "se ejecuta antes de cada petición " + ("de la aplicación" if bp is None else
                                                                                   f"del blueprint {bp}"),
                                 "origen": f"{self.rel(fich) or fich}:{lin}"})
        elif self.marco == "django":
            prot, decs = self.proteccion_django(fila, obj, extra)
        else:
            prot = self.proteccion_fastapi(fila, extra)
        return prot, decs

    def proteccion_django(self, fila, obj, extra):
        prot, decs = [], []
        cb = extra.get("callback") or obj
        clase = getattr(cb, "view_class", None) or getattr(cb, "cls", None)
        if clase is not None:
            nombres = [c.__name__ for c in inspect.getmro(clase)]
            if "LoginRequiredMixin" in nombres:
                prot.append({"tipo": "login", "nombre": "LoginRequiredMixin", "origen": "django.contrib.auth"})
            if "PermissionRequiredMixin" in nombres:
                prot.append({"tipo": "permiso", "nombre": "PermissionRequiredMixin",
                             "detalle": str(getattr(clase, "permission_required", None))[:120]})
            if "UserPassesTestMixin" in nombres:
                prot.append({"tipo": "prueba", "nombre": "UserPassesTestMixin",
                             "detalle": f"test_func de {clase.__name__}"})
            for c in inspect.getmro(clase)[1:]:          # la propia vista no es «un mixin de acceso propio»
                if c.__name__ == "AccessMixin" or c.__name__ in ("LoginRequiredMixin", "PermissionRequiredMixin",
                                                                  "UserPassesTestMixin"):
                    continue
                if any(b.__name__ == "AccessMixin" for b in inspect.getmro(c)[1:]) and self.del_proyecto(c):
                    prot.append({"tipo": "desconocido", "nombre": c.__name__, "parece": parece(c.__name__),
                                 "detalle": "mixin de acceso propio"})
            if "APIView" in nombres:
                prot += self.drf(clase)
            for texto, base, _ in self.decoradores_fuente(clase):
                decs.append(texto)
                if "login_required" in texto:
                    prot.append({"tipo": "login", "nombre": "method_decorator(login_required)"})
                elif "permission_required" in texto:
                    prot.append({"tipo": "permiso", "nombre": texto[:80]})
                elif "staff_member_required" in texto:
                    prot.append({"tipo": "staff", "nombre": texto[:80]})
                elif "user_passes_test" in texto:
                    prot.append({"tipo": "prueba", "nombre": texto[:80], "argumentos": re.findall(r"['\"]([^'\"]{1,60})['\"]", texto)[:10]})
            disp = clase.__dict__.get("dispatch")
            if disp is not None:
                p, d2 = self.clasificar_funcion(disp)
                prot += p
                decs += d2
                for texto in d2:
                    if "login_required" in texto:
                        prot.append({"tipo": "login", "nombre": "dispatch: " + texto[:60]})
        p, d2 = self.clasificar_funcion(cb)
        prot += p
        decs += d2
        try:
            from django.conf import settings
            if "django.contrib.auth.middleware.LoginRequiredMiddleware" in list(settings.MIDDLEWARE) and \
                    getattr(cb, "login_required", True) is not False:
                prot.append({"tipo": "login", "nombre": "LoginRequiredMiddleware", "detalle": "toda vista sin "
                             "@login_not_required"})
        except Exception:  # noqa: BLE001
            pass
        modulo = getattr(cb, "__module__", "") or ""
        if modulo.startswith("django.contrib.admin") and not any(p["tipo"] == "staff" for p in prot):
            prot.append({"tipo": "desconocido", "nombre": "vista del admin de Django", "parece": "rol"})
        return prot, decs

    def drf(self, clase):
        prot = []
        try:
            from rest_framework.settings import api_settings
            defecto = list(api_settings.DEFAULT_PERMISSION_CLASSES)
        except Exception:  # noqa: BLE001
            defecto = []
        clases = clase.__dict__.get("permission_classes")
        de_donde = "permission_classes"
        if clases is None:
            clases = getattr(clase, "permission_classes", defecto)
            de_donde = "heredado o DEFAULT_PERMISSION_CLASSES"
        tipos = {"AllowAny": "publica_declarada", "IsAuthenticated": "login", "IsAdminUser": "staff",
                 "IsAuthenticatedOrReadOnly": "login", "DjangoModelPermissions": "permiso",
                 "DjangoModelPermissionsOrAnonReadOnly": "permiso", "DjangoObjectPermissions": "permiso"}
        for c in clases or []:
            nombre = getattr(c, "__name__", type(c).__name__)
            tipo = tipos.get(nombre)
            if tipo is None:
                prot.append({"tipo": "desconocido", "nombre": nombre, "parece": parece(nombre), "detalle": de_donde})
            else:
                prot.append({"tipo": tipo, "nombre": nombre, "detalle": de_donde +
                             (" (lectura anónima)" if "ReadOnly" in nombre else ""), "origen": "rest_framework"})
        if not clases:
            prot.append({"tipo": "publica_declarada", "nombre": "permission_classes = []", "detalle": de_donde})
        if "get_permissions" in clase.__dict__:
            prot.append({"tipo": "desconocido", "nombre": f"{clase.__name__}.get_permissions", "detalle": "propio"})
        return prot

    def proteccion_fastapi(self, fila, extra):
        prot = []
        dep = extra.get("dependant")
        heredadas = extra.get("deps_heredadas") or []
        try:
            from fastapi.security.base import SecurityBase
        except ImportError:
            SecurityBase = ()  # noqa: N806

        def tiene_seguridad(d, vistos):
            for s in getattr(d, "dependencies", None) or []:
                if id(s) in vistos:
                    continue
                vistos.add(id(s))
                if isinstance(getattr(s, "call", None), SecurityBase) or tiene_seguridad(s, vistos):
                    return True
            return False

        def lee_peticion(d):
            """Si la dependencia (o lo que tiene debajo sin seguridad) lee cabeceras, cookies o la petición: solo así
            puede comprobar quién llama sin un esquema de seguridad (una clave en una cabecera propia)."""
            pila, vistos_ = [d], set()
            while pila:
                x = pila.pop()
                if id(x) in vistos_:
                    continue
                vistos_.add(id(x))
                if getattr(x, "header_params", None) or getattr(x, "cookie_params", None) or \
                        getattr(x, "request_param_name", None) or getattr(x, "websocket_param_name", None):
                    return True
                pila += list(getattr(x, "dependencies", None) or [])
            return False

        def recorrer(d, nivel, vistos):
            for s in getattr(d, "dependencies", None) or []:
                call = getattr(s, "call", None)
                if call is None or id(call) in vistos:
                    continue
                vistos.add(id(call))
                if SecurityBase and isinstance(call, SecurityBase):
                    prot.append({"tipo": "esquema_seguridad", "nombre": type(call).__name__, "nivel": nivel,
                                 "detalle": getattr(call, "scheme_name", None)})
                else:
                    nombre = getattr(call, "__qualname__", None) or type(call).__qualname__
                    debajo = tiene_seguridad(s, set())
                    if not debajo and not self.del_proyecto(call if inspect.isfunction(call) or inspect.isclass(call)
                                                            else type(call)):
                        # de una biblioteca y sin esquema de seguridad debajo (OAuth2PasswordRequestForm, paginación…):
                        # no protege la ruta
                        prot.append({"tipo": "otro", "nombre": nombre, "nivel": nivel,
                                     "detalle": "dependencia de una biblioteca sin seguridad debajo"})
                        recorrer(s, nivel + 1, vistos)
                        continue
                    p = parece(nombre)
                    directa = any(SecurityBase and isinstance(getattr(x, "call", None), SecurityBase)
                                  for x in getattr(s, "dependencies", None) or [])
                    entrada = {"tipo": "dependencia", "nombre": nombre, "nivel": nivel, "seguridad_debajo": debajo,
                               "seguridad_directa": directa, "lee_peticion": lee_peticion(s), "parece": p,
                               "origen": self.rel(_info(call)[1]) or getattr(call, "__module__", None)}
                    args = argumentos_de(call) if inspect.isfunction(call) else []
                    if args:
                        entrada["argumentos"] = args
                    if inspect.isfunction(call):
                        entrada["lee"] = lee_de(call.__code__)
                    prot.append(entrada)
                recorrer(s, nivel + 1, vistos)

        if dep is not None:
            recorrer(dep, 1, set())
        for d in heredadas:
            call = getattr(d, "dependency", None)
            if call is not None:
                prot.append({"tipo": "dependencia", "nombre": getattr(call, "__qualname__", repr(call)), "nivel": 1,
                             "parece": parece(getattr(call, "__qualname__", "")), "detalle": "del include_router"})
        return prot


def _info(obj):
    try:
        real = inspect.unwrap(obj)
    except (ValueError, TypeError):
        real = obj
    try:
        return getattr(real, "__qualname__", None), inspect.getsourcefile(real), inspect.getsourcelines(real)[1]
    except (TypeError, OSError):
        code = getattr(real, "__code__", None)
        return getattr(real, "__qualname__", None), getattr(code, "co_filename", None), getattr(code, "co_firstlineno", None)


def no_entendidas(prot: list) -> list:
    """Las comprobaciones que van MÁS ALLÁ de la sesión y que no se entienden: decoradores y mixins propios (también
    los que envuelven login_required), user_passes_test que mira algo más que is_staff o is_superuser, permisos
    propios de DRF y, en FastAPI, una dependencia propia que envuelve a la de la sesión (tiene la seguridad debajo,
    pero no directa: `requiere_rol("x")`, `comprobar_miembro`) o que lee la petición sin esquema de seguridad."""
    out = []
    for p in prot:
        if p["tipo"] in ("desconocido", "prueba"):
            out.append(p)
        elif p["tipo"] == "dependencia":
            if p.get("seguridad_debajo") and not p.get("seguridad_directa"):
                out.append(p)
            elif not p.get("seguridad_debajo") and p.get("lee_peticion"):
                out.append(p)
    return out


def parece_resumen(prot: list):
    """Lo que sugieren los nombres de lo que no se entiende: rol > permiso > login. Es una pista para el borrador
    de la ficha, no una protección comprobada (una dependencia que solo abre la sesión de la base no cuenta)."""
    vistos = {p.get("parece") for p in no_entendidas(prot)}
    for t in ("rol", "permiso", "login"):
        if t in vistos:
            return t
    return None


def resumen(prot: list) -> str:
    """Las funciones before_request de la aplicación o del blueprint se aplican igual a todas sus rutas: no cuentan
    como protección de la ruta (van en la lista, con su nombre, y en «antes_de_peticion» del inventario).

    Si hay algo más que la sesión y no se entiende, el resumen NUNCA es «login»: es «rol» si lo que no se entiende
    lleva argumentos de texto (`requiere_rol("empleado")`, el nombre de un grupo) o «desconocida». Una dependencia
    propia sin seguridad debajo que no lee la petición (la sesión de la base, cargar un objeto por su id) no protege."""
    tipos = [p["tipo"] for p in prot if p["tipo"] not in ("otro", "antes_de_peticion")]
    raras = no_entendidas(prot)
    if raras:
        return "rol" if any(p.get("argumentos") for p in raras) else "desconocida"
    for t in ("rol", "staff", "permiso"):
        if t in tipos:
            return t
    if "login" in tipos or "esquema_seguridad" in tipos or \
            any(p["tipo"] == "dependencia" and p.get("seguridad_directa") for p in prot):
        return "login"
    if "publica_declarada" in tipos:
        return "publica_declarada"
    return "ninguna"


def argumentos_ruta(prot: list) -> list:
    """Los argumentos de texto de lo que no se entiende (lo que el código pide HOY: una pista para la pregunta)."""
    return list(dict.fromkeys(a for p in no_entendidas(prot) for a in p.get("argumentos", [])))[:10]


def configuracion(app, marco) -> dict:
    """Lo de la configuración cargada que ayuda a redactar la ficha (hosts, CORS, límites, cookies, acceso)."""
    c = {}
    try:
        if marco == "flask":
            cfg = app.config
            for k in ("SESSION_COOKIE_SECURE", "PREFERRED_URL_SCHEME", "SERVER_NAME", "TRUSTED_HOSTS",
                      "MAX_CONTENT_LENGTH", "DEBUG", "SESSION_COOKIE_NAME", "WTF_CSRF_ENABLED"):
                if k in cfg:
                    c[k] = cfg.get(k)
            lm = getattr(app, "login_manager", None)
            if lm is not None:
                c["login_view"] = getattr(lm, "login_view", None)
        elif marco == "django":
            from django.conf import settings
            for k in ("ALLOWED_HOSTS", "SECURE_PROXY_SSL_HEADER", "SESSION_COOKIE_SECURE", "SECURE_SSL_REDIRECT",
                      "DATA_UPLOAD_MAX_MEMORY_SIZE", "LOGIN_URL", "CORS_ALLOWED_ORIGINS", "CSRF_TRUSTED_ORIGINS",
                      "AUTH_USER_MODEL", "DEBUG", "USE_X_FORWARDED_HOST"):
                if hasattr(settings, k):
                    c[k] = getattr(settings, k)
            try:
                from django.contrib.auth import get_user_model
                campos = [f.name for f in get_user_model()._meta.get_fields()]
                c["usuario_campos"] = [x for x in campos if x in ("is_staff", "is_superuser", "groups", "user_permissions",
                                                                 "role", "rol", "is_admin")]
            except Exception:  # noqa: BLE001
                pass
        else:
            mws = []
            for m in getattr(app, "user_middleware", []) or []:
                cls = getattr(m, "cls", None)
                nombre = getattr(cls, "__name__", repr(cls))
                kw = dict(getattr(m, "kwargs", {}) or {})
                if not kw and getattr(m, "args", None):
                    kw = {"args": [repr(a)[:80] for a in m.args]}
                mws.append({"nombre": nombre, "opciones": {k: v for k, v in kw.items()
                                                           if k in ("allow_origins", "allow_origin_regex",
                                                                    "allow_credentials", "allowed_hosts")}})
            c["middleware"] = mws
            for k in ("docs_url", "redoc_url", "openapi_url", "debug"):
                c[k] = getattr(app, k, None)
    except Exception as e:  # noqa: BLE001
        c["error"] = f"{type(e).__name__}: {e}"
    return c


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


def cargar_app(a):
    import importlib
    if a.adaptador:
        import marcha_comun as mc
        ad = mc.cargar_adaptador(a.adaptador)
        carpeta = tempfile.mkdtemp(prefix="inventario_rutas_")
        mc.llamar(ad, "preparar", carpeta)
        return mc.llamar(ad, "aplicacion"), ad.FRAMEWORK
    if a.marco == "django":
        os.environ["DJANGO_SETTINGS_MODULE"] = a.ajustes
        import django
        django.setup()
        from django.core.wsgi import get_wsgi_application
        return get_wsgi_application(), "django"
    modulo, _, nombre = a.app.partition(":")
    obj = importlib.import_module(modulo)
    fabrica = nombre.endswith("()")
    for parte in (nombre.rstrip("()") or "app").split("."):
        obj = getattr(obj, parte)
    if a.marco == "flask" and not hasattr(obj, "url_map"):
        obj = obj(a.config) if a.config else obj()
    elif fabrica:
        obj = obj()
    return obj, a.marco


def inventariar(a) -> dict:
    raiz = Path(a.raiz).resolve()
    if a.entorno:
        cargar_entorno(a.entorno)
    for r in reversed(a.ruta or []):
        sys.path.insert(0, str(Path(r).resolve()))
    sys.path.insert(0, str(raiz))
    sys.path.insert(0, str(AQUI))
    os.environ["CORTE_RED_PUERTOS_LOCALES"] = ""
    import corte_red
    import marcha_comun as mc
    corte_red.BLOQUEADOS.clear()
    corte_red.poner()
    salida = {}
    os.environ[mc.VAR_RAIZ] = str(raiz)
    # importar el proyecto ejecuta su código: si al cargarse escribe en la copia (su base por defecto, un fichero de
    # claves), se dice; el borrador del adaptador tendrá que redirigirlo a la carpeta temporal
    foto = mc.foto_arbol(raiz)

    def trabajo():
        try:
            app, marco = cargar_app(a)
            inv = Inventario(raiz, marco)
            filas, avisos = mc.enumerar(app, marco)
            inv.avisos += avisos
            rutas = []
            for f in filas:
                prot, decs = inv.proteccion(f, app) if f["tipo"] == "vista" else ([], [])
                fila = mc.publico(f)
                fila["fichero"] = inv.rel(f["fichero"]) or f["fichero"]
                fila.update(proteccion=prot, proteccion_resumen=resumen(prot) if f["tipo"] == "vista" else f["tipo"],
                            proteccion_parece=parece_resumen(prot), proteccion_argumentos=argumentos_ruta(prot),
                            decoradores=decs)
                rutas.append(fila)
            salida.update(rutas=rutas, marco=marco, configuracion=configuracion(app, marco), avisos=inv.avisos,
                          sin_medir=inv.sin_medir + [f"rutas sin recorrer: {x}" for x in avisos])
        except BaseException as e:  # noqa: BLE001
            import traceback
            salida["error"] = f"{type(e).__name__}: {e}"
            salida["traza"] = traceback.format_exc()[-2500:]

    t0 = time.time()
    hilo = threading.Thread(target=trabajo, daemon=True)
    hilo.start()
    hilo.join(a.tope)
    corte_red.quitar()
    if hilo.is_alive():
        salida["error"] = f"no carga en {a.tope:g} s (tope)"
    cortadas = [{"via": b.get("que"), "destino": str(b.get("destino"))} for b in corte_red.BLOQUEADOS]
    escrito = mc.cambios_arbol(foto, mc.foto_arbol(raiz))
    if escrito and "error" not in salida:
        salida.setdefault("sin_medir", []).append(
            f"al cargarse, la aplicación escribió en el proyecto ({len(escrito)}: {'; '.join(escrito[:6])}): con estas "
            "variables usa su base (o sus ficheros) por defecto; el adaptador tiene que redirigirlos a la carpeta "
            "temporal, y aquí conviene cargarla con --entorno apuntando a una carpeta de usar y tirar")
    codigo = 4 if "error" in salida else 3 if salida.get("sin_medir") else 0
    doc = {"version": 1, "herramienta": f"inventario_rutas.py {VERSION}", "raiz": raiz.as_posix(),
           "marco": salida.get("marco", a.marco), "codigo": codigo, "segundos": round(time.time() - t0, 2),
           "rutas": salida.get("rutas", []), "configuracion": salida.get("configuracion", {}),
           "avisos": salida.get("avisos", []), "sin_medir": salida.get("sin_medir", []), "salidas_cortadas": cortadas,
           "carga": {"marco": a.marco, "app": a.app, "ajustes": a.ajustes, "config": a.config, "adaptador": a.adaptador,
                     "entorno": a.entorno},
           "escrito_en_proyecto": escrito}
    if "error" in salida:
        doc.update(error=salida["error"], traza=salida.get("traza"))
    return doc


# ----------------------------------------------------------------------------------------------------------------
def autoprueba() -> int:
    import json
    import shutil
    import subprocess
    import importlib.util
    bien, mal, sin_medir = [], [], []
    # Flask-Login y DRF son bibliotecas de los proyectos, no de la herramienta: si este Python no las tiene, sus casos
    # salen «sin medir» (ni bien ni mal) y se dice; los demás casos cubren el mismo principio con Django
    faltan = {m for m in ("flask_login", "rest_framework") if importlib.util.find_spec(m) is None}

    def comprobar(nombre, cond, detalle="", necesita=None):
        if necesita in faltan:
            sin_medir.append(nombre)
            print(f"  · {nombre}: SIN MEDIR (falta {necesita} junto a este Python)", flush=True)
            return
        (bien if cond else mal).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {str(detalle)[:500]}"), flush=True)

    tmp = Path(tempfile.mkdtemp(prefix="autoprueba_inventario_"))
    base = tmp / "proy"
    fuera = tmp / "salidas"
    base.mkdir()
    fuera.mkdir()
    try:
        (base / "app_flask.py").write_text('''
import functools
from flask import Flask, Blueprint, session, abort
from flask.views import MethodView
app = Flask(__name__)
app.config["SECRET_KEY"] = "x" * 32
def admins_only(f):
    @functools.wraps(f)
    def envoltorio(*a, **k):
        if session.get("rol") != "admin":
            abort(403)
        return f(*a, **k)
    return envoltorio
def login_required(f):
    @functools.wraps(f)
    def comprobar(*a, **k):
        return f(*a, **k)
    return comprobar
import flask_login
def solo_para(*equipos):
    def deco(vista):
        @functools.wraps(vista)
        @flask_login.login_required
        def envuelta(*a, **k):
            if session.get("equipo") not in equipos:
                abort(403)
            return vista(*a, **k)
        return envuelta
    return deco
@app.get("/caja/arqueo")
@solo_para("tesoreria")
def arqueo(): return "a"
def con_formato(formato):
    def deco(vista):
        @functools.wraps(vista)
        def comprueba(*a, **k):
            if formato not in ("json", "csv"):
                raise ValueError(formato)
            return vista(*a, **k)
        return comprueba
    return deco
@app.get("/caja/listado")
@con_formato("json")
def listado_caja(): return "l"
@app.get("/caja/resumen")
@flask_login.login_required
def resumen_caja(): return "r"
@app.get("/")
def portada(): return "hola"
@app.get("/admin/<int:id>")
@admins_only
def admin(id): return "panel"
bp = Blueprint("api", __name__, url_prefix="/api")
@bp.before_request
def exigir_token(): pass
@bp.get("/datos")
def datos(): return "d"
class Vista(MethodView):
    decorators = [admins_only]
    def get(self): return "v"
app.add_url_rule("/vista", view_func=Vista.as_view("vista"))
app.register_blueprint(bp)
''', encoding="utf-8")
        (base / "app_fastapi.py").write_text('''
from fastapi import FastAPI, APIRouter, Depends, Header
from fastapi.security import OAuth2PasswordBearer
app = FastAPI()
esquema = OAuth2PasswordBearer(tokenUrl="/token")
def usuario_actual(t: str = Depends(esquema)): return t
def superusuario(u=Depends(usuario_actual)): return u
def paginacion(): return 1
r = APIRouter(prefix="/items", dependencies=[Depends(usuario_actual)])
@r.get("/{item_id}")
def item(item_id: int): return {}
sub = APIRouter()
@sub.get("/todo")
def todo(u=Depends(superusuario)): return {}
r.include_router(sub, prefix="/admin")
app.include_router(r, prefix="/api")
@app.get("/libre")
def libre(p=Depends(paginacion)): return {}
def pide_nivel(nivel):
    def dep(u=Depends(usuario_actual)):
        return (u, nivel)
    return dep
@app.get("/jefatura")
def jefatura(u=Depends(pide_nivel("jefe"))): return {}
def sesion_actual_bd():
    yield 1
@app.get("/abierta")
def abierta(c=Depends(sesion_actual_bd)): return {}
def clave_en_cabecera(x_clave: str = Header()):
    return x_clave
@app.get("/con-cabecera")
def con_cabecera(c=Depends(clave_en_cabecera)): return {}
''', encoding="utf-8")
        (base / "dj").mkdir()
        (base / "dj" / "__init__.py").write_text("", encoding="utf-8")
        (base / "dj" / "settings.py").write_text('''
SECRET_KEY = "x" * 50
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "rest_framework"]
ROOT_URLCONF = "dj.urls"
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
MIDDLEWARE = []
''', encoding="utf-8")
        (base / "dj" / "urls.py").write_text('''
from django.contrib.auth.decorators import login_required, user_passes_test, permission_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse
from django.urls import path, re_path
from django.views import View
from django.views.decorators.http import require_POST
def libre(request): return HttpResponse("l")
@login_required
def perfil(request): return HttpResponse("p")
def _panel(request): return HttpResponse("x")
panel = user_passes_test(lambda u: u.is_staff)(_panel)
@permission_required("app.ver")
def informes(request): return HttpResponse("i")
@require_POST
def enviar(request): return HttpResponse("e")
class Clase(LoginRequiredMixin, View):
    def get(self, request, pk): return HttpResponse("c")
from functools import wraps
from django.core.exceptions import PermissionDenied
def exige_equipo(nombre):
    def deco(vista):
        @wraps(vista)
        @login_required
        def env(request, *a, **k):
            if not request.user.groups.filter(name=nombre).exists():
                raise PermissionDenied
            return vista(request, *a, **k)
        return env
    return deco
@exige_equipo("almacen")
def stock(request): return HttpResponse("s")
mixto = user_passes_test(lambda u: u.is_staff or u.groups.filter(name="auditoria").exists())(_panel)
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
class SoloPropias(BasePermission):
    def has_permission(self, request, view): return True
class Listado(APIView):
    permission_classes = [IsAuthenticated, SoloPropias]
    def get(self, request): return HttpResponse("l")
class Abierta(APIView):
    permission_classes = [AllowAny]
    def get(self, request): return HttpResponse("a")
urlpatterns = [path("", libre), path("perfil/", perfil), path("panel/", panel), path("informes/", informes),
               path("enviar/", enviar), path("clase/<int:pk>/", Clase.as_view()),
               re_path(r"^viejo/(?P<slug>[-\\w]+)/$", libre), path("stock/", stock), path("mixto/", mixto),
               path("listado/", Listado.as_view()), path("abierta/", Abierta.as_view())]
''', encoding="utf-8")
        if "flask_login" in faltan:
            texto = (base / "app_flask.py").read_text(encoding="utf-8")
            a, b = texto.index("import flask_login\n"), texto.index("def con_formato(")
            texto = texto[:a] + texto[b:]
            texto = texto.replace('@app.get("/caja/resumen")\n@flask_login.login_required\ndef resumen_caja(): '
                                  'return "r"\n', "")
            (base / "app_flask.py").write_text(texto, encoding="utf-8")
        if "rest_framework" in faltan:
            texto = (base / "dj" / "urls.py").read_text(encoding="utf-8")
            a, b = texto.index("from rest_framework.views"), texto.index("urlpatterns = [")
            texto = texto[:a] + texto[b:]
            texto = texto.replace(', path("mixto/", mixto),\n               path("listado/", Listado.as_view()), '
                                  'path("abierta/", Abierta.as_view())]', ', path("mixto/", mixto)]')
            (base / "dj" / "urls.py").write_text(texto, encoding="utf-8")
            ajustes = (base / "dj" / "settings.py").read_text(encoding="utf-8")
            (base / "dj" / "settings.py").write_text(ajustes.replace(', "rest_framework"]', "]"), encoding="utf-8")
        casos = {
            "flask": ["--marco", "flask", "--app", "app_flask:app"],
            "fastapi": ["--marco", "fastapi", "--app", "app_fastapi:app"],
            "django": ["--marco", "django", "--ajustes", "dj.settings"],
        }
        res = {}
        for marco, args in casos.items():
            salida = fuera / f"rutas_{marco}.json"
            r = subprocess.run([sys.executable, str(Path(__file__).resolve()), *args, "--raiz", str(base),
                                "--salida", str(salida)], cwd=str(base), capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=180,
                               env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8"))
            try:
                res[marco] = (r.returncode, json.loads(salida.read_text(encoding="utf-8")), r.stdout + r.stderr)
            except (OSError, ValueError):
                res[marco] = (r.returncode, {}, r.stdout + r.stderr)

        def ruta(marco, metodo, ruta_):
            return next((x for x in res[marco][1].get("rutas", []) if x["metodo"] == metodo and x["ruta"] == ruta_), {})

        c, d, s = res["flask"]
        comprobar("Flask: carga (código 0)", c == 0, s[-1500:])
        comprobar("Flask: /admin/{id} en sintaxis Starlette con el decorador propio «desconocido»",
                  ruta("flask", "GET", "/admin/{id}").get("proteccion_resumen") == "desconocida" and
                  any(p["nombre"] == "admins_only" and p.get("parece") == "rol"
                      for p in ruta("flask", "GET", "/admin/{id}").get("proteccion", [])),
                  ruta("flask", "GET", "/admin/{id}"))
        comprobar("Flask: la portada sin protección", ruta("flask", "GET", "/").get("proteccion_resumen") == "ninguna",
                  ruta("flask", "GET", "/"))
        comprobar("Flask: el before_request del blueprint sale en /api/datos, sin contar como protección de la ruta",
                  any(p["tipo"] == "antes_de_peticion" for p in ruta("flask", "GET", "/api/datos").get("proteccion", []))
                  and ruta("flask", "GET", "/api/datos").get("proteccion_resumen") == "ninguna",
                  ruta("flask", "GET", "/api/datos"))
        comprobar("Flask: el decorador propio admins_only sugiere «rol» (proteccion_parece)",
                  ruta("flask", "GET", "/admin/{id}").get("proteccion_parece") == "rol", ruta("flask", "GET", "/admin/{id}"))
        comprobar("Flask: MethodView con decorators", any(p["nombre"] == "admins_only" for p in
                                                          ruta("flask", "GET", "/vista").get("proteccion", [])),
                  ruta("flask", "GET", "/vista"))
        comprobar("Flask: un decorador propio que ENVUELVE login_required («solo_para('tesoreria')») da «rol» con su "
                  "argumento, no «login»", ruta("flask", "GET", "/caja/arqueo").get("proteccion_resumen") == "rol" and
                  ruta("flask", "GET", "/caja/arqueo").get("proteccion_argumentos") == ["tesoreria"],
                  ruta("flask", "GET", "/caja/arqueo"), necesita="flask_login")
        comprobar("Flask: un decorador propio que no mira quién llama (valida un formato) no es una comprobación ni "
                  "pone roles", ruta("flask", "GET", "/caja/listado").get("proteccion_resumen") == "ninguna" and
                  not ruta("flask", "GET", "/caja/listado").get("proteccion_argumentos"),
                  ruta("flask", "GET", "/caja/listado"))
        comprobar("Flask: solo login_required sigue siendo «login» (no se inventa una comprobación)",
                  ruta("flask", "GET", "/caja/resumen").get("proteccion_resumen") == "login",
                  ruta("flask", "GET", "/caja/resumen"), necesita="flask_login")
        comprobar("Flask: fichero y línea de la vista", ruta("flask", "GET", "/").get("fichero") == "app_flask.py" and
                  ruta("flask", "GET", "/").get("linea"), ruta("flask", "GET", "/"))
        c, d, s = res["fastapi"]
        comprobar("FastAPI: carga (código 0)", c == 0, s[-1500:])
        comprobar("FastAPI: ve las rutas de los routers incluidos (también anidados)",
                  bool(ruta("fastapi", "GET", "/api/items/{item_id}")) and bool(ruta("fastapi", "GET", "/api/items/admin/todo")),
                  [x["ruta"] for x in d.get("rutas", [])])
        comprobar("FastAPI: la dependencia del router da «login» (esquema OAuth2 debajo)",
                  ruta("fastapi", "GET", "/api/items/{item_id}").get("proteccion_resumen") == "login",
                  ruta("fastapi", "GET", "/api/items/{item_id}"))
        comprobar("FastAPI: superusuario anidado (envuelve la sesión, sin argumento) da «desconocida» con pista «rol»",
                  ruta("fastapi", "GET", "/api/items/admin/todo").get("proteccion_resumen") == "desconocida" and
                  ruta("fastapi", "GET", "/api/items/admin/todo").get("proteccion_parece") == "rol",
                  ruta("fastapi", "GET", "/api/items/admin/todo"))
        comprobar("FastAPI: una dependencia con argumento que envuelve la de la sesión («pide_nivel('jefe')») da «rol» "
                  "con el argumento", ruta("fastapi", "GET", "/jefatura").get("proteccion_resumen") == "rol" and
                  ruta("fastapi", "GET", "/jefatura").get("proteccion_argumentos") == ["jefe"],
                  ruta("fastapi", "GET", "/jefatura"))
        comprobar("FastAPI: una dependencia propia que no lee la petición (la sesión de la base) no protege, aunque se "
                  "llame «sesion»", ruta("fastapi", "GET", "/abierta").get("proteccion_resumen") == "ninguna",
                  ruta("fastapi", "GET", "/abierta"))
        comprobar("FastAPI: una dependencia que lee una cabecera sin esquema de seguridad: «desconocida»",
                  ruta("fastapi", "GET", "/con-cabecera").get("proteccion_resumen") == "desconocida",
                  ruta("fastapi", "GET", "/con-cabecera"))
        comprobar("FastAPI: una dependencia sin seguridad no cuenta como protección",
                  ruta("fastapi", "GET", "/libre").get("proteccion_resumen") == "ninguna", ruta("fastapi", "GET", "/libre"))
        c, d, s = res["django"]
        comprobar("Django: carga (código 0)", c == 0, s[-1500:])
        comprobar("Django: login_required", ruta("django", "GET", "/perfil/").get("proteccion_resumen") == "login",
                  ruta("django", "GET", "/perfil/"))
        comprobar("Django: user_passes_test(is_staff) aplicado llamándolo da «staff»",
                  ruta("django", "GET", "/panel/").get("proteccion_resumen") == "staff", ruta("django", "GET", "/panel/"))
        comprobar("Django: un decorador de grupo que envuelve login_required da «rol» con el grupo",
                  ruta("django", "GET", "/stock/").get("proteccion_resumen") == "rol" and
                  ruta("django", "GET", "/stock/").get("proteccion_argumentos") == ["almacen"],
                  ruta("django", "GET", "/stock/"))
        comprobar("Django: user_passes_test que mira is_staff Y un grupo no es «staff»: «rol» con el grupo",
                  ruta("django", "GET", "/mixto/").get("proteccion_resumen") == "rol" and
                  "auditoria" in ruta("django", "GET", "/mixto/").get("proteccion_argumentos", []),
                  ruta("django", "GET", "/mixto/"))
        comprobar("DRF: [IsAuthenticated, una propia] no es «login»; AllowAny es «publica_declarada»",
                  ruta("django", "GET", "/listado/").get("proteccion_resumen") == "desconocida" and
                  ruta("django", "GET", "/abierta/").get("proteccion_resumen") == "publica_declarada",
                  (ruta("django", "GET", "/listado/"), ruta("django", "GET", "/abierta/")), necesita="rest_framework")
        comprobar("Django: permission_required da «permiso»",
                  ruta("django", "GET", "/informes/").get("proteccion_resumen") == "permiso",
                  ruta("django", "GET", "/informes/"))
        comprobar("Django: require_POST da solo POST", bool(ruta("django", "POST", "/enviar/")) and
                  not ruta("django", "GET", "/enviar/"), [x for x in d.get("rutas", []) if "enviar" in x["ruta"]])
        comprobar("Django: LoginRequiredMixin en la vista de clase y {pk}",
                  ruta("django", "GET", "/clase/{pk}/").get("proteccion_resumen") == "login",
                  ruta("django", "GET", "/clase/{pk}/"))
        comprobar("Django: re_path a sintaxis Starlette", bool(ruta("django", "GET", "/viejo/{slug}/")),
                  [x["ruta"] for x in d.get("rutas", [])])
        comprobar("Django: la vista libre sin protección", ruta("django", "GET", "/").get("proteccion_resumen") == "ninguna",
                  ruta("django", "GET", "/"))
        # rompe: una app que no carga → 4; uso incorrecto → 2
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--marco", "flask", "--app", "no_existe:app",
                            "--raiz", str(base), "--salida", str(fuera / "x.json")], cwd=str(base), capture_output=True,
                           text=True, timeout=60)
        comprobar("una app que no carga: código 4", r.returncode == 4, r.stdout[-300:] + r.stderr[-300:])
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--marco", "flask"], capture_output=True,
                           text=True, timeout=60)
        comprobar("sin --raiz ni --salida: código 2", r.returncode == 2, r.stderr[-300:])
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--marco", "flask", "--app", "app_flask:app",
                            "--raiz", str(base), "--salida", str(base / "rutas.json")], cwd=str(base),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        comprobar("--salida dentro de la copia: código 2 y el mensaje propone dónde escribir",
                  r.returncode == 2 and "<trabajo>/seguridad/rutas.json" in r.stderr and "_trabajo" in r.stderr and
                  not (base / "rutas.json").exists(), r.stderr[-400:])
        (base / "app_escribe.py").write_text("from flask import Flask\nopen('datos_por_defecto.db', 'w').close()\n"
                                             "app = Flask(__name__)\n@app.get('/')\ndef p(): return 'x'\n",
                                             encoding="utf-8")
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--marco", "flask", "--app",
                            "app_escribe:app", "--raiz", str(base), "--salida", str(fuera / "e.json")], cwd=str(base),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        try:
            e = json.loads((fuera / "e.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            e = {}
        comprobar("una aplicación que escribe en la copia al cargarse: código 3 y sale en escrito_en_proyecto",
                  r.returncode == 3 and any("datos_por_defecto.db" in x for x in e.get("escrito_en_proyecto", [])),
                  r.stdout[-400:] + r.stderr[-400:])
        (base / "datos_por_defecto.db").unlink(missing_ok=True)
        (base / "app_escribe.py").unlink(missing_ok=True)
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), *casos["flask"], "--raiz", str(base),
                            "--salida", str(fuera / "sin_cierres.json")], cwd=str(base), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=180,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", INVENTARIO_SIN="cierres,identidad"))
        try:
            sc = json.loads((fuera / "sin_cierres.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            sc = {}
        arq = next((x for x in sc.get("rutas", []) if x["ruta"] == "/caja/arqueo"), {})
        comprobar("rompe: sin buscar los envoltorios propios en los cierres, «solo_para» se queda en «login»",
                  arq.get("proteccion_resumen") == "login", arq, necesita="flask_login")
        lis = next((x for x in sc.get("rutas", []) if x["ruta"] == "/caja/listado"), {})
        comprobar("rompe: sin mirar si el envoltorio mira quién llama, el que valida un formato pasa por comprobación "
                  "(y su argumento, por rol)", lis.get("proteccion_resumen") in ("rol", "desconocida"), lis)
        # rompe: sin recorrer los routers incluidos, la ruta anidada no sale
        import marcha_comun as mc
        sys.path.insert(0, str(base))
        orig = mc._enumerar_fastapi
        try:
            import importlib
            m = importlib.import_module("app_fastapi")
            filas, _ = mc._enumerar_fastapi(m.app)
            comprobar("rompe: el recorrido de routers incluidos pesa (sin él no salen)",
                      any(f["ruta"] == "/api/items/admin/todo" for f in filas) and
                      "/api/items/admin/todo" not in [x.path for x in m.app.routes if hasattr(x, "path")],
                      [f["ruta"] for f in filas])
        finally:
            mc._enumerar_fastapi = orig
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"autoprueba de inventario_rutas: {len(bien)} bien, {len(mal)} mal"
          + (f", {len(sin_medir)} sin medir (faltan {sorted(faltan)})" if sin_medir else ""))
    # lo que no se pudo medir nunca cuenta como bien: código 3
    print("autoprueba de inventario_rutas:", f"FALLA ({len(mal)})" if mal else "SIN MEDIR del todo (código 3)" if sin_medir
          else "BIEN")
    return 4 if mal else 3 if sin_medir else 0


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--marco", choices=["django", "flask", "fastapi"])
    ap.add_argument("--app")
    ap.add_argument("--config")
    ap.add_argument("--ajustes")
    ap.add_argument("--adaptador")
    ap.add_argument("--raiz")
    ap.add_argument("--salida")
    ap.add_argument("--entorno")
    ap.add_argument("--ruta", action="append", default=[])
    ap.add_argument("--tope", type=float, default=120)
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        sys.path.insert(0, str(AQUI))
        return autoprueba()
    falta = not a.raiz or not a.salida or (not a.adaptador and (not a.marco or (a.marco == "django" and not a.ajustes)
                                                                or (a.marco in ("flask", "fastapi") and not a.app)))
    if falta:
        ap.print_usage()
        print("faltan --raiz, --salida y --adaptador, o --marco con --app (Flask, FastAPI) o --ajustes (Django)",
              file=sys.stderr)
        return 2
    salida = Path(a.salida)
    try:
        salida.resolve().relative_to(Path(a.raiz).resolve())
        raiz = Path(a.raiz).resolve()
        propuesta = raiz.parent / f"{raiz.name}_trabajo" / "seguridad" / "rutas.json"
        print(f"--salida no puede estar dentro del proyecto ({raiz}): la herramienta no escribe en la copia. Escribe en "
              f"la carpeta de trabajo del preparador, fuera de la copia: --salida <trabajo>/seguridad/rutas.json "
              f"(p. ej. --salida {propuesta})", file=sys.stderr)
        return 2
    except ValueError:
        pass
    salida.unlink(missing_ok=True)
    sys.path.insert(0, str(AQUI))
    import marcha_comun as mc
    doc = inventariar(a)
    mc.escribir_json(salida, doc)
    from collections import Counter
    cuenta = Counter(r["proteccion_resumen"] for r in doc["rutas"])
    print(f"{len(doc['rutas'])} rutas y métodos → {salida} · protección: {dict(cuenta)}")
    for r in doc["rutas"][:400]:
        print(f"  {r['metodo']:7} {r['ruta']:50} {r['proteccion_resumen']:18} {r.get('vista') or ''}")
    for s in doc["sin_medir"]:
        print(f"  SIN MEDIR: {s}")
    if "error" in doc:
        print(doc.get("traza") or "", file=sys.stderr)
        print(f"Código 4: {doc['error']}", file=sys.stderr)
    else:
        print(f"Código {doc['codigo']}.")
    return doc["codigo"]


if __name__ == "__main__":
    try:
        codigo = main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        codigo = 4
    for _f in (sys.stdout, sys.stderr):
        try:
            _f.flush()
        except Exception:  # noqa: BLE001
            pass
    os._exit(codigo)
