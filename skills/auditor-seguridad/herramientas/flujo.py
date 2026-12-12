"""Motor de flujo (fuente → sumidero) leyendo el código con ast, a partir de la tabla única de comun_seguridad.SUMIDEROS.
Lo usa por_defecto.py; las reglas taint de semgrep salen de la misma tabla (generar_reglas.py).

Fuentes: los atributos de la petición (request.args, .form, .json, .GET, .POST, .headers, .cookies, .query_params…,
también self.request.X), sus métodos (get_json(), json(), form(), body()), los parámetros de las funciones de ruta
(decoradores .get/.post/.route…; vistas de Django cuyo primer parámetro es la petición) salvo las dependencias, y las
fuentes extra de cada familia (jwt.get_unverified_header). Los objetos que envuelven la petición (un modelo del
cuerpo, MiFormulario(request.POST), Serializer(data=request.data)) propagan a sus atributos.
Propagación: por asignación (también tuplas, for, with y :=) y por llamadas, hasta un punto fijo; y ENTRE FUNCIONES DEL
MISMO FICHERO (ronda 3): si un dato de la petición entra como argumento en una función o método del módulo, se sigue
dentro de ella (y en lo que ella llame) hasta 6 saltos; si una función del módulo devuelve un dato de la petición,
su resultado es fuente donde se use. Lo que pasa del tope queda en «no_seguidos» (código 3), nunca como limpio. Entre
ficheros no se sigue.
Nombres: se resuelven los alias de importación (from lxml import etree → lxml.etree.fromstring), así que cuenta el
módulo entero, no la forma de escribirlo; un módulo distinto (defusedxml.ElementTree) no casa.
Saneadores: las llamadas de la familia limpian lo que devuelven; una comprobación (is_relative_to, startswith,
commonpath, url_has_allowed_host_and_scheme…) o una lista de permitidos (`x in PERMITIDOS`, `PERMITIDOS.get(x)`)
dan el nombre por revisado en toda la función, en las familias que lo admiten.

No es una herramienta: la autoprueba de por_defecto.py la prueba con casos de cada familia y de cada módulo.
"""
from __future__ import annotations

import ast
import re

import comun_seguridad as cs

EXACTAS = {"open", "eval", "exec", "compile", "text", "redirect", "Template", "escape", "basename", "quote", "int",
           "float", "bool"}
NO_FUENTE = {"self", "cls", "db", "session", "sesion", "response", "respuesta", "background_tasks", "tareas"}
TIPOS_NO_FUENTE = re.compile(r"(Session|Request|Response|BackgroundTasks|WebSocket|Depends)")
CLIENTES = re.compile(r"(?i)^(session|sesion|client|cliente|http|s|c|navegador|pool|conexion|conn)$")
CLIENTES_LLAMADA = re.compile(r"(Session|Client|AsyncClient|ClientSession|PoolManager|HTTPConnection|OpenerDirector)")
CLAVES_DEFECTO = ["path", "url", "filename", "file", "cmd", "args", "source"]
MAX_SALTOS = 6
LISTA_PERMITIDOS = re.compile(r"^[A-Z][A-Z0-9_]*$")       # una constante del módulo: PERMITIDOS, DESTINOS…


def nombre_llamada(n: ast.Call) -> str:
    f, partes = n.func, []
    while isinstance(f, ast.Attribute):
        partes.append(f.attr)
        f = f.value
    if isinstance(f, ast.Name):
        partes.append(f.id)
    elif isinstance(f, ast.Call):
        partes.append(nombre_llamada(f) + "()")
    return ".".join(reversed(partes))


def alias_de(arbol: ast.AST) -> dict[str, str]:
    """{alias: nombre completo} de las importaciones del módulo."""
    out = {}
    for n in ast.walk(arbol):
        if isinstance(n, ast.Import):
            for a in n.names:
                out[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            for a in n.names:
                out[a.asname or a.name] = f"{n.module}.{a.name}"
    return out


def nombre_completo(n: ast.Call, alias: dict[str, str]) -> str:
    nombre = nombre_llamada(n)
    cabeza, _, resto = nombre.partition(".")
    if cabeza in alias:
        return alias[cabeza] + ("." + resto if resto else "")
    return nombre


def coincide(nombre: str, entrada: str) -> bool:
    if nombre == entrada:
        return True
    if "." in entrada or entrada in EXACTAS:
        return False
    return nombre.endswith("." + entrada)


def coincide_llamada(n: ast.Call, entrada: str, alias: dict[str, str]) -> bool:
    """Con el nombre completo (el módulo de verdad, tras los alias): string.Template no es jinja2.Template."""
    return coincide(nombre_completo(n, alias), entrada)


def cadena_atributos(e: ast.AST) -> list[str]:
    partes = []
    while isinstance(e, ast.Attribute):
        partes.append(e.attr)
        e = e.value
    if isinstance(e, ast.Name):
        partes.append(e.id)
    return list(reversed(partes))


class Funcion:
    def __init__(self, f, fichero: str, alias: dict[str, str]):
        self.f, self.fichero, self.alias = f, fichero, alias
        self.llamada_modulo = None                     # gancho del analizador para las funciones del mismo fichero
        self.peticion = set(cs.NOMBRES_PETICION)
        args = f.args.args + f.args.kwonlyargs
        posicionales = f.args.args
        defectos = dict(zip([a.arg for a in posicionales][len(posicionales) - len(f.args.defaults):], f.args.defaults))
        defectos.update({a.arg: d for a, d in zip(f.args.kwonlyargs, f.args.kw_defaults) if d is not None})
        for a in args:
            if a.annotation is not None and re.search(r"(Request|HttpRequest)\b", ast.unparse(a.annotation)):
                self.peticion.add(a.arg)
        self.parametros_fuente = set()
        es_ruta = any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in cs.METODOS_RUTA
                      for d in f.decorator_list) or any(
            re.search(r"\b(api_view|route|require_http_methods|require_POST|require_GET|login_required)\b",
                      ast.unparse(d)) for d in f.decorator_list)
        vista_django = bool(args) and args[0].arg in cs.NOMBRES_PETICION and not fichero.endswith("tests.py") and \
            (re.search(r"(^|/)views?[^/]*\.py$|(^|/)vistas?[^/]*\.py$", fichero) is not None or es_ruta)
        if es_ruta or vista_django:
            for a in args:
                d = defectos.get(a.arg)
                if a.arg in self.peticion or a.arg in NO_FUENTE:
                    continue
                if isinstance(d, ast.Call) and re.search(r"(Depends|Security)$", ast.unparse(d.func)):
                    continue
                if a.annotation is not None and TIPOS_NO_FUENTE.search(ast.unparse(a.annotation)):
                    continue
                self.parametros_fuente.add(a.arg)

    def es_fuente(self, e: ast.AST, extra: list[str]) -> bool:
        if isinstance(e, ast.Attribute):
            c = cadena_atributos(e)
            for i in range(len(c) - 1):
                if c[i] in self.peticion and c[i + 1] in cs.ATRIBUTOS_FUENTE:
                    return True
        if isinstance(e, ast.Call):
            if any(coincide_llamada(e, x, self.alias) for x in extra):
                return True
            if isinstance(e.func, ast.Attribute) and e.func.attr in cs.METODOS_FUENTE:
                c = cadena_atributos(e.func.value)
                if c and c[-1] in self.peticion:
                    return True
        return False

    def contaminada(self, e, sucios: set[str], fam: dict, limpios=frozenset()) -> bool:
        if e is None:
            return False
        if isinstance(e, ast.Name):
            return e.id in sucios and e.id not in limpios
        if self.es_fuente(e, fam.get("fuentes_extra", [])):
            return True
        if isinstance(e, ast.Call):
            if any(coincide_llamada(e, s, self.alias) for s in fam.get("saneadores", [])):
                return False
            # PERMITIDOS.get(x): una lista de permitidos devuelve un valor suyo, no el del usuario
            if isinstance(e.func, ast.Attribute) and e.func.attr == "get" and isinstance(e.func.value, ast.Name) and \
                    LISTA_PERMITIDOS.match(e.func.value.id) and fam.get("comprobaciones"):
                return False
            if self.llamada_modulo is not None:
                r = self.llamada_modulo(e, sucios, fam, limpios)
                if r is not None:
                    return r
            partes = [e.func] + list(e.args) + [k.value for k in e.keywords]
            return any(self.contaminada(x, sucios, fam, limpios) for x in partes)
        if isinstance(e, (ast.Compare, ast.Constant, ast.Lambda)):
            return False
        return any(self.contaminada(x, sucios, fam, limpios) for x in ast.iter_child_nodes(e)
                   if isinstance(x, ast.expr))

    def sucios(self, fam: dict, iniciales=frozenset(), limpios=frozenset()) -> set[str]:
        sucios = set(self.parametros_fuente) | set(iniciales)
        cambio = True
        while cambio:
            cambio = False
            for n in ast.walk(self.f):
                pares = []
                if isinstance(n, ast.Assign):
                    pares = [(t, n.value) for t in n.targets]
                elif isinstance(n, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and n.value is not None:
                    pares = [(n.target, n.value)]
                elif isinstance(n, (ast.For, ast.AsyncFor)):
                    pares = [(n.target, n.iter)]
                elif isinstance(n, (ast.With, ast.AsyncWith)):
                    pares = [(i.optional_vars, i.context_expr) for i in n.items if i.optional_vars is not None]
                for objetivo, valor in pares:
                    if self.contaminada(valor, sucios, fam, limpios):
                        for x in ast.walk(objetivo):
                            if isinstance(x, ast.Name) and x.id not in sucios:
                                sucios.add(x.id)
                                cambio = True
        return sucios

    def comprobados(self) -> set[str]:
        out = set()
        for n in ast.walk(self.f):
            if isinstance(n, ast.Call):
                fin = nombre_llamada(n).split(".")[-1]
                if re.search(cs.RE_COMPROBACION, fin, re.I):
                    objetos = list(n.args) + [k.value for k in n.keywords]
                    if isinstance(n.func, ast.Attribute) and fin in cs.METODOS_COMPROBACION_RECEPTOR:
                        objetos.append(n.func.value)
                    out |= {x.id for o in objetos for x in ast.walk(o) if isinstance(x, ast.Name)}
            if isinstance(n, ast.Compare) and any(isinstance(o, (ast.In, ast.NotIn)) for o in n.ops):
                out |= {x.id for x in ast.walk(n.left) if isinstance(x, ast.Name)}
        return out


def literal(e: ast.AST) -> bool:
    if isinstance(e, ast.Constant):
        return True
    if isinstance(e, (ast.List, ast.Tuple)):
        return all(isinstance(x, ast.Constant) for x in e.elts)
    return False


def argumentos_del_sumidero(n: ast.Call, fam: dict, alias: dict[str, str] | None = None,
                            clientes=frozenset(), por_nombre: bool = True) -> list[ast.AST] | None:
    """Las expresiones que llegan al sumidero en esta llamada, o None si no es un sumidero de la familia."""
    alias = alias or {}
    kw = {k.arg: k.value for k in n.keywords if k.arg}
    claves = fam.get("palabras_clave", CLAVES_DEFECTO)
    if any(coincide_llamada(n, x, alias) for x in fam.get("llamadas", [])):
        if nombre_completo(n, alias).endswith(".request"):         # request(método, url, …)
            return list(n.args[:2]) + [v for k, v in kw.items() if k in claves]
        if coincide_llamada(n, "yaml.load", alias) and re.search(r"Safe", ast.unparse(kw.get("Loader", ast.Constant(""))) +
                                                                 " ".join(ast.unparse(a) for a in n.args[1:])):
            return None
        return ([n.args[0]] if n.args else []) + [v for k, v in kw.items() if k in claves]
    if any(coincide_llamada(n, x, alias) for x in fam.get("con_shell", [])):
        shell = kw.get("shell")
        if isinstance(shell, ast.Constant) and shell.value is True:
            return ([n.args[0]] if n.args else []) + [v for k, v in kw.items() if k in ("args", "cmd")]
        return None
    if isinstance(n.func, ast.Attribute):
        if n.func.attr in fam.get("metodos", []):
            return [n.func.value]
        if n.func.attr in fam.get("metodos_argumento", []):
            return [n.args[0]] if n.args else []
        receptor = n.func.value
        # por el nombre (session, client, c…) solo si el fichero importa una biblioteca HTTP de la familia: una sesión
        # del ORM (session.delete(obj)) o el cliente de pruebas (client.get(url)) no son clientes HTTP
        es_cliente = (isinstance(receptor, ast.Name) and ((por_nombre and CLIENTES.search(receptor.id)) or
                                                          receptor.id in clientes)) or \
            (por_nombre and isinstance(receptor, ast.Call) and CLIENTES_LLAMADA.search(nombre_llamada(receptor)))
        if n.func.attr in fam.get("metodos_cliente", []) and es_cliente:
            primeros = n.args[:2] if n.func.attr == "request" else n.args[:1]
            return list(primeros) + [v for k, v in kw.items() if k in claves]
    for llamada, nombres in fam.get("palabras_clave_de", {}).items():
        if coincide_llamada(n, llamada, alias):
            return [v for k, v in kw.items() if k in nombres] or None
    return None


class Analizador:
    """El flujo de un fichero, con las funciones y métodos del propio módulo seguidos hasta MAX_SALTOS."""

    def __init__(self, rel: str, arbol: ast.AST, poner):
        self.rel, self.arbol, self.poner = rel, arbol, poner
        self.alias = alias_de(arbol)
        self.funciones, self.metodos, self.clase_de = {}, {}, {}
        for s in arbol.body:
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funciones[s.name] = s
            elif isinstance(s, ast.ClassDef):
                for m in s.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        self.metodos[(s.name, m.name)] = m
                        self.clase_de[id(m)] = s.name
        # ¿importa el fichero una biblioteca HTTP? (requests, httpx, aiohttp, urllib3, http.client)
        raices = {x.name.split(".")[0] for n in ast.walk(arbol) if isinstance(n, ast.Import) for x in n.names} |             {(n.module or "").split(".")[0] for n in ast.walk(arbol) if isinstance(n, ast.ImportFrom)}
        self.importa_http = bool(raices & {"requests", "httpx", "aiohttp", "urllib3", "http"})
        # objetos cliente HTTP creados en el módulo (s = requests.Session(); with httpx.Client() as c)
        self.clientes = {t.id for n in ast.walk(arbol) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
                         and CLIENTES_LLAMADA.search(nombre_llamada(n.value)) for t in n.targets
                         if isinstance(t, ast.Name)}
        self.clientes |= {i.optional_vars.id for n in ast.walk(arbol) if isinstance(n, (ast.With, ast.AsyncWith))
                          for i in n.items if isinstance(i.optional_vars, ast.Name)
                          and isinstance(i.context_expr, ast.Call)
                          and CLIENTES_LLAMADA.search(nombre_llamada(i.context_expr))}
        if not self.importa_http:
            self.clientes = set()          # Session(engine) del ORM o TestClient(app) no son clientes HTTP
        clases = {c for c, _ in self.metodos}
        self.instancias = {t.id: n.value.func.id for n in ast.walk(arbol) if isinstance(n, ast.Assign)
                           and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
                           and n.value.func.id in clases for t in n.targets if isinstance(t, ast.Name)}
        self.memo = {}
        self.no_seguidos = []

    def destino(self, llamada: ast.Call, actual):
        """(FunctionDef, quita_self) de una llamada a una función o método del mismo módulo, o None."""
        f = llamada.func
        if isinstance(f, ast.Name) and f.id in self.funciones:
            return self.funciones[f.id], False
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            if f.value.id in ("self", "cls"):
                clase = self.clase_de.get(id(actual))
                if clase and (clase, f.attr) in self.metodos:
                    return self.metodos[(clase, f.attr)], True
            if (f.value.id, f.attr) in self.metodos:
                return self.metodos[(f.value.id, f.attr)], False
            clase = self.instancias.get(f.value.id)
            if clase and (clase, f.attr) in self.metodos:
                return self.metodos[(clase, f.attr)], True
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Call) and isinstance(f.value.func, ast.Name) and \
                (f.value.func.id, f.attr) in self.metodos:
            return self.metodos[(f.value.func.id, f.attr)], True
        return None

    def analizar(self, f, familia: str, fam: dict, params: frozenset, saltos: int, cadena: tuple) -> bool:
        """Sigue la familia en f con esos parámetros contaminados; apunta los sumideros alcanzados y dice si devuelve
        algo contaminado."""
        clave = (id(f), familia, params)
        if clave in self.memo:
            return self.memo[clave]
        if saltos > MAX_SALTOS:
            self.no_seguidos.append({"fichero": self.rel, "funcion": f.name, "familia": familia,
                                     "motivo": f"más de {MAX_SALTOS} saltos desde {cadena[0] if cadena else '?'}"})
            return False
        self.memo[clave] = False                     # en curso: corta los ciclos
        fn = Funcion(f, self.rel, self.alias)

        def llamada_modulo(e, sucios, fam_, limpios):
            d = self.destino(e, f)
            if d is None:
                return None
            g, quita_self = d
            nombres = [a.arg for a in g.args.posonlyargs + g.args.args]
            if quita_self and nombres:
                nombres = nombres[1:]
            contaminados = set()
            for i, a in enumerate(e.args):
                if i < len(nombres) and fn.contaminada(a, sucios, fam_, limpios):
                    contaminados.add(nombres[i])
            for k in e.keywords:
                if k.arg and fn.contaminada(k.value, sucios, fam_, limpios):
                    contaminados.add(k.arg)
            return self.analizar(g, familia, fam, frozenset(contaminados), saltos + 1, cadena + (f.name,))

        fn.llamada_modulo = llamada_modulo
        limpios = fn.comprobados() if fam.get("comprobaciones") else frozenset()
        sucios = fn.sucios(fam, params, limpios)
        camino = " → ".join(cadena + (f.name,))
        for n in ast.walk(f):
            if not isinstance(n, ast.Call):
                continue
            objetivos = argumentos_del_sumidero(n, fam, self.alias, self.clientes, self.importa_http)
            if not objetivos:
                continue
            del_usuario = [o for o in objetivos if fn.contaminada(o, sucios, fam, limpios)]
            if del_usuario:
                self.poner(familia, self.rel, n.lineno, fam["categoria"],
                           f"{camino}: {ast.unparse(n)[:110]} · llega desde la petición "
                           f"({ast.unparse(del_usuario[0])[:50]})", desde_la_peticion=True, saltos=len(cadena))
            elif fam.get("sin_fuente") and not params and not literal(objetivos[0]) and not (
                    isinstance(objetivos[0], ast.Call) and any(coincide_llamada(objetivos[0], s, self.alias)
                                                                for s in fam.get("saneadores", []))):
                self.poner(familia, self.rel, n.lineno, fam["categoria"],
                           f"{camino}: {ast.unparse(n)[:110]} · la orden no es un literal", desde_la_peticion=False)
        devuelve = any(isinstance(n, ast.Return) and n.value is not None
                       and fn.contaminada(n.value, sucios, fam, limpios) for n in ast.walk(f))
        self.memo[clave] = devuelve
        return devuelve

    def revisar(self) -> list[dict]:
        todas = list(self.funciones.values()) + list(self.metodos.values())
        todas += [n for n in ast.walk(self.arbol) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and n not in todas]                          # funciones anidadas
        for familia, fam in cs.SUMIDEROS.items():
            for f in todas:
                self.analizar(f, familia, fam, frozenset(), 0, ())
        return self.no_seguidos


def revisar(rel: str, arbol: ast.AST, poner) -> list[dict]:
    """Busca los sumideros de cada familia de la tabla que reciben datos del usuario; devuelve lo no seguido."""
    return Analizador(rel, arbol, poner).revisar()
