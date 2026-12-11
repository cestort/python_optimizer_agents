"""¿El cambio puede tocar estado del propio proceso? Segunda red, estática y CERRADA POR DEFECTO.

La primera red es el oro (oro/5): mide en ejecución, en cada llamada grabada, si cambian los globales del módulo, los
argumentos por defecto y el __dict__ de la función, os.environ, el estado de random o los módulos cargados. Esta
herramienta mira el código, sin ejecutar nada, y marca lo que podría tocar estado aunque la red no lo ejercite. Ante
la duda, salta: un NO COMPROBADO de más es mejor que un CONSERVA falso.

Uso:
  estado_proceso.py --antes ARBOL_A --despues ARBOL_B [--salida res.json]
  estado_proceso.py --autoprueba

Por cada fichero .py cambiado, con el AST del antes y del después:
1. A nivel de módulo (y en el cuerpo de las clases): un nombre asignado que se añade con un valor mutable o una
   llamada, o cuyo valor cambia; una sentencia nueva que no es una definición, una asignación ni un import.
   No saltan: una constante inmutable nueva (número, texto, tupla o frozenset de constantes), un alias de un tipo
   (`Precio = float`) ni `__all__`.
2. En cada función cambiada o nueva, lo que NO estaba ya en esa función en el antes y, además, todo lo que cae en
   una línea añadida o cambiada del diff, aunque la función ya lo hiciera en otra rama (un sitio de llamada nuevo
   cuenta: pasar a llamar en el camino común lo que antes solo se llamaba en un caso raro cambia el estado):
   - `global`, `nonlocal`;
   - asignar o borrar un atributo (`self.x = …` fuera de `__init__`, `Clase.x = …`, `obj.x = …`), o un subíndice de
     algo que no es un nombre local ni un parámetro;
   - llamar a `globals`, `locals`, `vars`, `setattr`, `delattr`, `getattr`, `__import__`, `open`, `exec`, `eval`,
     `compile`, `print`, `input`, `breakpoint`;
   - tocar `__dict__`, `__defaults__`, `__kwdefaults__`, `__globals__`, `__builtins__`, `sys.modules`, `os.environ`,
     `os.putenv` u `os.getenv`;
   - llamar a un método o a una función de algo que no es local ni parámetro (un global, un módulo importado, una
     clase) salvo una lista corta de funciones puras (math, re, json, operator sin las «i…»…); llamar al resultado de
     una expresión (`getattr(x, 'm')(…)`, `fs[k](…)`);
   - llamar a algo de origen no resuelto: una variable local o un parámetro (`extension(p)` dentro de un bucle sobre
     un registro), un método de la variable de un bucle `for` (los elementos de un registro), o un método de un
     parámetro (también self) o de un valor que viene de él, salvo los métodos claramente puros de un tipo básico
     seguro (anotación, literal, constructor) y los de un atributo de self que su __init__ crea con un literal;
   - usar un nombre de módulo mutable como valor (alias `v = X`, pasarlo a una función, `operator.iadd(X, …)`);
   - llamar (en una línea cambiada, o con un destino nuevo en la función) a una función del mismo módulo (`f()`,
     `Clase()`, `Clase.m()`, `self.m()`) que toca estado ella o lo que llama: análisis transitivo hasta
     TRANSITIVO_PROFUNDIDAD saltos y TRANSITIVO_NODOS nodos (pasado el límite, salta); una función con un decorador
     que no sea staticmethod/classmethod/property cuenta como posible estado (se llama a lo que devuelve el decorador);
   - argumentos por defecto mutables o con llamadas (`_vistos=[]`, `_r=lru_cache(…)(…)`);
   - un decorador añadido o cambiado (salvo `staticmethod`, `classmethod` y `property`).
Si algo salta, verificar.py deja el veredicto en NO COMPROBADO con el motivo «estado del proceso no observado».

Códigos: 0 nada · 1 estado del proceso posible · 2 uso · 3 un fichero que no se puede analizar · 4 falló.
"""
from __future__ import annotations

import ast
import builtins
import sys
from pathlib import Path

from comun import (validar_argv, BIEN, HALLAZGOS, SIN_MEDIR, USO, autoprueba, carpeta_temporal, escribir_json,
                   preparar_consola)

IGNORAR = {".git", "__pycache__", "venv", ".venv", "node_modules"}
BUILTINS_CON_ESTADO = {"globals", "locals", "vars", "setattr", "delattr", "getattr", "__import__", "open", "exec",
                       "eval", "compile", "print", "input", "breakpoint", "exit", "quit"}
ATRIBUTOS_DE_ESTADO = {"__dict__", "__defaults__", "__kwdefaults__", "__globals__", "__builtins__", "__code__",
                       "__closure__"}
DECORADORES_SIN_ESTADO = {"staticmethod", "classmethod", "property"}
# métodos claramente puros de los tipos básicos (solo cuentan si el tipo se sabe con certeza)
METODOS_PUROS = {
    "str": {"capitalize", "casefold", "center", "count", "encode", "endswith", "expandtabs", "find", "format",
            "format_map", "index", "isalnum", "isalpha", "isascii", "isdecimal", "isdigit", "isidentifier", "islower",
            "isnumeric", "isprintable", "isspace", "istitle", "isupper", "join", "ljust", "lower", "lstrip",
            "partition", "removeprefix", "removesuffix", "replace", "rfind", "rindex", "rjust", "rpartition",
            "rsplit", "rstrip", "split", "splitlines", "startswith", "strip", "swapcase", "title", "translate",
            "upper", "zfill"},
    "bytes": {"decode", "count", "endswith", "find", "hex", "index", "isalnum", "isalpha", "isdigit", "islower",
              "isspace", "isupper", "join", "lower", "lstrip", "replace", "rstrip", "split", "startswith", "strip",
              "upper"},
    "int": {"bit_length", "bit_count", "to_bytes", "conjugate", "as_integer_ratio"},
    "bool": {"bit_length", "conjugate"},
    "float": {"is_integer", "hex", "as_integer_ratio", "conjugate"},
    "list": {"count", "index", "copy"},
    "tuple": {"count", "index"},
    "dict": {"get", "keys", "values", "items", "copy"},
    "set": {"union", "intersection", "difference", "symmetric_difference", "issubset", "issuperset", "isdisjoint",
            "copy"},
    "frozenset": {"union", "intersection", "difference", "symmetric_difference", "issubset", "issuperset",
                  "isdisjoint", "copy"},
}
MUTADORES = {
    "list": {"append", "extend", "insert", "pop", "remove", "clear", "sort", "reverse"},
    "dict": {"setdefault", "update", "pop", "popitem", "clear"},
    "set": {"add", "discard", "remove", "pop", "clear", "update", "difference_update", "intersection_update",
            "symmetric_difference_update"},
}
STR_A_STR = {"capitalize", "casefold", "center", "expandtabs", "format", "format_map", "join", "ljust", "lower",
             "lstrip", "removeprefix", "removesuffix", "replace", "rjust", "rstrip", "strip", "swapcase", "title",
             "translate", "upper", "zfill"}
TIPOS_CONSTRUCTOR = {"str", "int", "float", "bytes", "bool", "list", "tuple", "dict", "set", "frozenset"}
TRANSITIVO_PROFUNDIDAD = 8          # saltos desde el sitio de llamada (auxiliar → auxiliar → …)
TRANSITIVO_NODOS = 20000            # nodos del AST recorridos por sitio de llamada; más, salta
TIPOS_BASICOS = {"int", "float", "str", "bytes", "bool", "complex", "list", "dict", "set", "tuple", "frozenset",
                 "type", "object", "bytearray", "range"}
# funciones de módulos importados que no tocan estado (lista corta a propósito)
PUROS = {
    "math": None, "cmath": None, "statistics": None,          # None: todo el módulo
    "operator": {"add", "sub", "mul", "truediv", "floordiv", "mod", "pow", "neg", "pos", "abs", "eq", "ne", "lt",
                 "le", "gt", "ge", "not_", "truth", "contains", "getitem", "itemgetter", "attrgetter", "and_", "or_",
                 "xor", "invert", "index", "concat", "is_", "is_not", "methodcaller"},
    "re": {"compile", "match", "fullmatch", "search", "sub", "subn", "split", "findall", "finditer", "escape"},
    "json": {"dumps", "loads"}, "decimal": {"Decimal"}, "fractions": {"Fraction"},
    "datetime": {"date", "datetime", "time", "timedelta", "timezone"}, "typing": None,
    "itertools": None, "functools": {"reduce", "partial", "cmp_to_key"}, "string": {"capwords"},
    "unicodedata": None, "textwrap": {"dedent", "indent", "shorten", "fill", "wrap"},
    "collections": {"namedtuple", "Counter", "OrderedDict", "defaultdict", "deque"},
}


def _inmutable(nodo: ast.AST | None) -> bool:
    if nodo is None or isinstance(nodo, ast.Constant):
        return True
    if isinstance(nodo, ast.Tuple):
        return all(_inmutable(e) for e in nodo.elts)
    if isinstance(nodo, ast.UnaryOp):
        return _inmutable(nodo.operand)
    if isinstance(nodo, ast.BinOp):
        return _inmutable(nodo.left) and _inmutable(nodo.right)
    if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name) and nodo.func.id == "frozenset":
        return all(_inmutable(a) for a in nodo.args)
    return False


def _exento_de_modulo(nombre: str, valor: ast.AST | None) -> bool:
    """Lo que puede añadirse a nivel de módulo sin tocar estado: constantes inmutables, alias de tipos, __all__."""
    if nombre == "__all__":
        return True
    if _inmutable(valor):
        return True
    if isinstance(valor, ast.Name) and valor.id in TIPOS_BASICOS:
        return True
    return False


def _asignaciones(cuerpo: list[ast.stmt]) -> dict[str, tuple[str, ast.AST | None]]:
    r = {}
    for st in cuerpo:
        if isinstance(st, ast.Assign):
            for t in st.targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        r[n.id] = (ast.dump(st.value), st.value)
        elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
            r[st.target.id] = (ast.dump(st.value) if st.value is not None else "<anotación>", st.value)
        elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name):
            viejo = r.get(st.target.id, ("", None))[0]
            r[st.target.id] = (viejo + "+=" + ast.dump(st.value), st.value)
    return r


def _otras_sentencias(cuerpo: list[ast.stmt]) -> list[str]:
    """Sentencias de módulo o de clase que no son definiciones, asignaciones, imports, docstrings ni `pass`."""
    r = []
    for st in cuerpo:
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Assign, ast.AnnAssign,
                           ast.AugAssign, ast.Import, ast.ImportFrom, ast.Pass)):
            continue
        if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant):
            continue
        r.append(ast.dump(st))
    return r


class Modulo:
    """Lo que hace falta saber del módulo para juzgar sus funciones."""

    def __init__(self, arbol: ast.Module):
        self.arbol = arbol
        self.asignados = _asignaciones(arbol.body)
        self.mutables = {n for n, (_, v) in self.asignados.items() if not _exento_de_modulo(n, v)}
        self.importados: dict[str, str] = {}               # nombre local → «modulo» o «modulo.nombre»
        for st in ast.walk(arbol):
            if isinstance(st, ast.Import):
                for a in st.names:
                    self.importados[(a.asname or a.name).split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
            elif isinstance(st, ast.ImportFrom) and st.module and st.level == 0:
                for a in st.names:
                    self.importados[a.asname or a.name] = f"{st.module}.{a.name}"
            elif isinstance(st, ast.ImportFrom):
                for a in st.names:
                    self.importados[a.asname or a.name] = f".{a.name}"        # relativo: del proyecto
        self.clases = {st.name for st in arbol.body if isinstance(st, ast.ClassDef)}
        self.funciones: dict[str, ast.AST] = {}

        def visitar(nodo, prefijo=""):
            for hijo in ast.iter_child_nodes(nodo):
                if isinstance(hijo, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.funciones[prefijo + hijo.name] = hijo
                    visitar(hijo, prefijo + hijo.name + ".")
                elif isinstance(hijo, ast.ClassDef):
                    visitar(hijo, prefijo + hijo.name + ".")
        visitar(arbol)
        self.de_modulo = {n for n in self.funciones if "." not in n}
        # clase de cada método y, por clase, los atributos de self que su __init__ crea con un literal básico
        self.clase_de: dict[int, str] = {}
        self.atributos_self: dict[str, dict[str, str]] = {}
        for st in arbol.body:
            if not isinstance(st, ast.ClassDef):
                continue
            for m in st.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.clase_de[id(m)] = st.name
                    if m.name == "__init__":
                        for a in ast.walk(m):
                            if isinstance(a, ast.Assign) and len(a.targets) == 1 and isinstance(
                                    a.targets[0], ast.Attribute) and isinstance(a.targets[0].value, ast.Name) \
                                    and a.targets[0].value.id == "self":
                                tipo = {ast.List: "list", ast.Dict: "dict", ast.Set: "set"}.get(type(a.value))
                                if tipo is None and isinstance(a.value, ast.Call) and isinstance(
                                        a.value.func, ast.Name) and a.value.func.id in ("list", "dict", "set") \
                                        and not a.value.args and not a.value.keywords:
                                    tipo = a.value.func.id
                                if tipo:
                                    self.atributos_self.setdefault(st.name, {})[a.targets[0].attr] = tipo


def _puro(dotted: str) -> bool:
    mod, _, nombre = dotted.partition(".")
    if mod in PUROS:
        lista = PUROS[mod]
        return lista is None or not nombre or nombre.split(".")[0] in lista
    return False


def _raiz(nodo: ast.AST) -> ast.AST:
    while isinstance(nodo, (ast.Attribute, ast.Subscript, ast.Call)):
        nodo = nodo.func if isinstance(nodo, ast.Call) else nodo.value
    return nodo


def _dotted(nodo: ast.AST) -> str | None:
    partes = []
    while isinstance(nodo, ast.Attribute):
        partes.append(nodo.attr)
        nodo = nodo.value
    if isinstance(nodo, ast.Name):
        return ".".join([nodo.id] + partes[::-1])
    return None


def toques(func: ast.AST, mod: Modulo, con_lineas: bool = False):
    """Todo lo de la función que puede tocar estado del proceso (sin mirar si ya estaba en el antes)."""
    args = func.args
    parametros = {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}
    parametros |= {a.arg for a in (args.vararg, args.kwarg) if a is not None}
    locales = set(parametros)
    for n in ast.walk(func):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            locales.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n is not func:
            locales.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                locales.add((a.asname or a.name).split(".")[0])
    declarados_global = {x for n in ast.walk(func) if isinstance(n, (ast.Global, ast.Nonlocal)) for x in n.names}
    # funciones y clases definidas dentro (se resuelven) y variables de un bucle for (elementos de algo: un registro)
    definidas = {n.name for n in ast.walk(func)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n is not func}
    de_bucle = {x.id for n in ast.walk(func) if isinstance(n, (ast.For, ast.AsyncFor))
                for x in ast.walk(n.target) if isinstance(x, ast.Name)}
    locales -= declarados_global
    es_init = getattr(func, "name", "") == "__init__"
    derivados, tipos = _derivados_y_tipos(func, parametros, mod, locales)
    r: set[str] = set()
    lineas: dict[str, set[int]] = {}

    def anota(nodo, motivo):
        r.add(motivo)
        lineas.setdefault(motivo, set()).update(range(getattr(nodo, "lineno", 0),
                                                      (getattr(nodo, "end_lineno", None) or getattr(nodo, "lineno", 0)) + 1))

    def no_local(nombre: str) -> bool:
        return nombre not in locales

    for d in list(args.defaults) + [x for x in args.kw_defaults if x is not None]:
        if not _inmutable(d):
            anota(d, f"argumento por defecto mutable o con llamada: {ast.unparse(d)[:60]}")
    for n in ast.walk(func):
        if isinstance(n, ast.Global):
            r |= {f"global {x}" for x in n.names}
        elif isinstance(n, ast.Nonlocal):
            r |= {f"nonlocal {x}" for x in n.names}
        objetivos = []
        if isinstance(n, (ast.Assign, ast.Delete)):
            objetivos = n.targets
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign)):
            objetivos = [n.target]
        for t in objetivos:
            for x in ast.walk(t):
                if isinstance(x, ast.Attribute) and isinstance(x.ctx, (ast.Store, ast.Del)):
                    raiz = _raiz(x)
                    if not (es_init and isinstance(raiz, ast.Name) and raiz.id == "self"):
                        anota(x, f"asigna el atributo {ast.unparse(x)[:60]}")
                elif isinstance(x, ast.Subscript) and isinstance(x.ctx, (ast.Store, ast.Del)):
                    raiz = _raiz(x)
                    # un subíndice de un nombre local o de un parámetro (el oro graba los argumentos DESPUÉS de la
                    # llamada) no es estado del proceso; el de cualquier otra cosa, sí
                    if not (isinstance(raiz, ast.Name) and raiz.id in locales and isinstance(x.value, ast.Name)):
                        anota(x, f"asigna el subíndice {ast.unparse(x)[:60]}")
        if isinstance(n, ast.Attribute) and n.attr in ATRIBUTOS_DE_ESTADO:
            anota(n, f"usa {ast.unparse(n)[:60]}")
        if isinstance(n, ast.Attribute):
            d = _dotted(n)
            if d:
                raiz_nombre = d.split(".")[0]
                origen = mod.importados.get(raiz_nombre, raiz_nombre) if no_local(raiz_nombre) else None
                completo = (origen + d[len(raiz_nombre):]) if origen else None
                if completo and completo.startswith(("sys.modules", "os.environ", "os.putenv", "os.getenv")):
                    anota(n, f"usa {completo}")
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name):
                if not no_local(f.id) and f.id not in definidas:
                    # una variable local o un parámetro: su origen no se resuelve (un elemento de un registro, una
                    # función recibida…): puede tocar estado
                    anota(n, f"llama a {f.id}() (origen no resuelto: variable local)")
                elif f.id in BUILTINS_CON_ESTADO and no_local(f.id) and f.id not in mod.asignados \
                        and f.id not in mod.funciones:
                    anota(n, f"llama a {f.id}()")
                elif no_local(f.id) and f.id in mod.importados:
                    destino = mod.importados[f.id]
                    if not _puro(destino):
                        anota(n, f"llama a {destino}() (importada)")
                elif no_local(f.id) and f.id in mod.mutables:
                    anota(n, f"llama a {f.id}() (un valor de módulo)")
                elif no_local(f.id) and f.id not in mod.funciones and f.id not in mod.clases \
                        and not hasattr(builtins, f.id) and f.id not in mod.asignados:
                    anota(n, f"llama a {f.id}() (de origen desconocido)")
            elif isinstance(f, ast.Attribute):
                raiz = _raiz(f)
                if isinstance(raiz, ast.Name) and no_local(raiz.id):
                    d = _dotted(f) or ast.unparse(f)
                    origen = mod.importados.get(raiz.id)
                    completo = (origen + d[len(raiz.id):]) if origen else d
                    if raiz.id in mod.asignados and raiz.id not in mod.mutables:
                        pass                                    # método de una constante inmutable («x».upper())
                    elif origen and _puro(completo):
                        pass
                    elif hasattr(builtins, raiz.id) and raiz.id not in mod.asignados and not origen:
                        pass                                    # str.upper(x), int.from_bytes(…)
                    else:
                        anota(n, f"llama a {completo}(…)")
                elif isinstance(raiz, ast.Name) and (raiz.id in de_bucle or raiz.id in derivados):
                    tipo = _tipo_de(f.value, tipos, mod, locales)
                    propio = _atributo_propio(f, func, mod)
                    if tipo and f.attr in METODOS_PUROS.get(tipo, ()):
                        pass                                    # método puro de un tipo básico seguro
                    elif propio and (f.attr in METODOS_PUROS.get(propio, ()) or f.attr in MUTADORES.get(propio, ())):
                        pass                                    # self.lista.append(…): solo cambia self (el oro lo graba)
                    elif (raiz.id in ("self", "cls") and isinstance(f.value, ast.Name)
                          and any(x.endswith("." + f.attr) for x in mod.funciones)):
                        pass                                    # self.m() del módulo: se sigue de forma transitiva
                    elif raiz.id in de_bucle and raiz.id not in derivados:
                        anota(n, f"llama a {ast.unparse(f)[:60]}(…) (origen no resuelto: elemento de un bucle)")
                    else:
                        anota(n, f"llama a {ast.unparse(f)[:60]}(…) (origen no resuelto: método de un parámetro o "
                                 "de lo que viene de él)")
                elif not isinstance(raiz, (ast.Name, ast.Constant)):
                    anota(n, f"llama a {ast.unparse(f)[:60]}(…)")
            else:
                anota(n, f"llama al resultado de {ast.unparse(f)[:60]}")
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and no_local(n.id) and n.id in mod.mutables:
            anota(n, f"usa el valor de módulo mutable {n.id}")
    return lineas if con_lineas else r


def _tipo_de(e, tipos: dict, mod: "Modulo", locales: set) -> str | None:
    """El tipo básico de una expresión, solo si se sabe con certeza (si no, None: ante la duda, posible estado)."""
    if isinstance(e, ast.Constant):
        return {str: "str", bytes: "bytes", int: "int", float: "float", bool: "bool"}.get(type(e.value))
    if isinstance(e, ast.JoinedStr):
        return "str"
    if isinstance(e, (ast.List, ast.ListComp)):
        return "list"
    if isinstance(e, (ast.Dict, ast.DictComp)):
        return "dict"
    if isinstance(e, (ast.Set, ast.SetComp)):
        return "set"
    if isinstance(e, ast.Tuple):
        return "tuple"
    if isinstance(e, ast.Name):
        return tipos.get(e.id)
    if isinstance(e, ast.Call):
        f = e.func
        if isinstance(f, ast.Name) and f.id not in locales and f.id not in mod.asignados \
                and f.id not in mod.funciones and f.id not in mod.importados:
            if f.id in TIPOS_CONSTRUCTOR:
                return f.id
            return {"sorted": "list", "len": "int"}.get(f.id)
        if isinstance(f, ast.Attribute):
            receptor = _tipo_de(f.value, tipos, mod, locales)
            if receptor == "str":
                if f.attr in STR_A_STR:
                    return "str"
                if f.attr in ("split", "rsplit", "splitlines"):
                    return "list"
            if receptor in ("list", "dict", "set", "frozenset") and f.attr == "copy":
                return receptor
        return None
    if isinstance(e, ast.BinOp):
        a, b = _tipo_de(e.left, tipos, mod, locales), _tipo_de(e.right, tipos, mod, locales)
        return a if a and a == b and a in ("str", "bytes", "int", "float", "list", "tuple") else None
    if isinstance(e, ast.Subscript) and _tipo_de(e.value, tipos, mod, locales) == "str":
        return "str"
    return None


def _atributo_propio(f: ast.Attribute, func, mod: "Modulo") -> str | None:
    """Si la llamada es self.<atributo>.<método>() y el __init__ de la clase crea ese atributo con un literal básico,
    su tipo; si no, None."""
    v = f.value
    if not (isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name) and v.value.id == "self"):
        return None
    clase = mod.clase_de.get(id(func))
    return mod.atributos_self.get(clase, {}).get(v.attr) if clase else None


def _anotacion(a) -> str | None:
    if isinstance(a, ast.Name) and a.id in TIPOS_CONSTRUCTOR:
        return a.id
    if isinstance(a, ast.Subscript) and isinstance(a.value, ast.Name) and a.value.id in TIPOS_CONSTRUCTOR:
        return a.value.id
    if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value in TIPOS_CONSTRUCTOR:
        return a.value
    return None


def _derivados_y_tipos(func, parametros: set, mod: "Modulo", locales: set) -> tuple[set, dict]:
    """Los nombres que vienen de un parámetro (asignados desde algo que nombra un parámetro o un derivado, o variables
    de un bucle sobre ellos) y los tipos básicos que se saben con certeza (anotaciones, literales, constructores)."""
    tipos: dict = {}
    args = func.args
    for a in args.posonlyargs + args.args + args.kwonlyargs:
        t_ = _anotacion(a.annotation) if a.annotation is not None else None
        if t_:
            tipos[a.arg] = t_
    derivados = set(parametros)
    asignaciones = []
    for n in ast.walk(func):
        if isinstance(n, ast.Assign):
            asignaciones.append(([x for t in n.targets for x in ast.walk(t) if isinstance(x, ast.Name)], n.value, False))
        elif isinstance(n, (ast.AnnAssign, ast.AugAssign)) and n.value is not None:
            asignaciones.append(([x for x in ast.walk(n.target) if isinstance(x, ast.Name)], n.value, False))
        elif isinstance(n, ast.NamedExpr):
            asignaciones.append(([n.target], n.value, False))
        elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
            asignaciones.append(([x for x in ast.walk(n.target) if isinstance(x, ast.Name)], n.iter, True))
        elif isinstance(n, ast.withitem) and n.optional_vars is not None:
            asignaciones.append(([x for x in ast.walk(n.optional_vars) if isinstance(x, ast.Name)],
                                 n.context_expr, False))
    vistos_tipo: dict = {}
    for _ in range(10):                                  # punto fijo (las asignaciones no van en orden)
        cambio = False
        for destinos, valor, es_iter in asignaciones:
            nombres = {x.id for x in ast.walk(valor) if isinstance(x, ast.Name)}
            t_ = _tipo_de(valor, tipos, mod, locales)
            if es_iter:
                t_ = t_ if t_ in ("str", "bytes") else ("int" if isinstance(valor, ast.Call) and isinstance(
                    valor.func, ast.Name) and valor.func.id == "range" and "range" not in locales else None)
            for d in destinos:
                if nombres & derivados and d.id not in derivados:
                    derivados.add(d.id)
                    cambio = True
                previo = vistos_tipo.get(d.id, "sin")
                nuevo = t_ if previo in ("sin", t_) else None    # dos asignaciones de tipos distintos: no se sabe
                if previo != nuevo:
                    vistos_tipo[d.id] = nuevo
                    cambio = True
        for k, v in vistos_tipo.items():
            if v and k not in parametros:
                tipos[k] = v
            elif k in tipos and not v and k not in parametros:
                del tipos[k]
        if not cambio:
            break
    return derivados, tipos


def _impuras(mod: Modulo) -> set[str]:
    """Funciones de módulo que tocan estado, también a través de otras funciones del módulo."""
    directos = {n: toques(f, mod) for n, f in mod.funciones.items() if n in mod.de_modulo}
    impuras = {n for n, t in directos.items() if t}
    llama = {n: {c.func.id for c in ast.walk(f) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
             for n, f in mod.funciones.items() if n in mod.de_modulo}
    cambio = True
    while cambio:
        cambio = False
        for n, cs in llama.items():
            if n not in impuras and cs & impuras:
                impuras.add(n)
                cambio = True
    return impuras


def _destinos(llamada: ast.Call, mod: Modulo, clase: str | None) -> str | None:
    """La función del MISMO módulo a la que va una llamada, si se resuelve: f(), Clase(), Clase.m(), self.m()."""
    f = llamada.func
    if isinstance(f, ast.Name):
        if f.id in mod.de_modulo:
            return f.id
        if f.id in mod.clases:
            return f.id + ".__init__" if f.id + ".__init__" in mod.funciones else None
    elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
        if f.value.id in ("self", "cls") and clase and f"{clase}.{f.attr}" in mod.funciones:
            return f"{clase}.{f.attr}"
        if f.value.id in mod.clases and f"{f.value.id}.{f.attr}" in mod.funciones:
            return f"{f.value.id}.{f.attr}"
    return None


def _clase_de(nombre: str, mod: Modulo) -> str | None:
    partes = nombre.split(".")
    return partes[0] if len(partes) > 1 and partes[0] in mod.clases else None


def transitivo(destino: str, mod: Modulo, cache: dict) -> str | None:
    """¿La función destino (del mismo módulo) toca estado, ella o lo que llama? Recorrido en anchura con límite de
    profundidad y de nodos. Devuelve el motivo, o None si no toca nada; pasado el límite, el motivo lo dice."""
    if destino in cache:
        return cache[destino]
    vistos, cola, nodos = set(), [(destino, 0)], 0
    motivo = None
    while cola and motivo is None:
        nombre, prof = cola.pop(0)
        if nombre in vistos:
            continue
        vistos.add(nombre)
        if prof > TRANSITIVO_PROFUNDIDAD:
            motivo = f"análisis transitivo sin terminar (más de {TRANSITIVO_PROFUNDIDAD} saltos desde {destino})"
            break
        f = mod.funciones.get(nombre)
        if f is None:
            continue
        nodos += sum(1 for _ in ast.walk(f))
        if nodos > TRANSITIVO_NODOS:
            motivo = f"análisis transitivo sin terminar (más de {TRANSITIVO_NODOS} nodos desde {destino})"
            break
        decoradores = [d for d in getattr(f, "decorator_list", [])
                       if not (isinstance(d, ast.Name) and d.id in DECORADORES_SIN_ESTADO)]
        if decoradores:
            # lo que se llama es lo que devuelve el decorador (un memoizador, una caché, un registro): no se resuelve
            motivo = f"{nombre}: decorada con {ast.unparse(decoradores[0])[:40]}"
            break
        t_ = toques(f, mod)
        if t_:
            motivo = f"{nombre}: {sorted(t_)[0]}"
            break
        clase = _clase_de(nombre, mod)
        for c in ast.walk(f):
            if isinstance(c, ast.Call):
                d = _destinos(c, mod, clase)
                if d and d not in vistos:
                    cola.append((d, prof + 1))
    cache[destino] = motivo
    return motivo


def _llamadas_por_nombre(nodo) -> set[str]:
    if nodo is None:
        return set()
    return {c.func.id for c in ast.walk(nodo) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}


def lineas_cambiadas(a_txt: bytes | None, b_txt: bytes) -> set[int]:
    """Las líneas del después (1-based) añadidas o cambiadas respecto al antes (sin mirar los fines de línea)."""
    import difflib
    lb = b_txt.replace(b"\r\n", b"\n").decode("utf-8", errors="replace").split("\n")
    if a_txt is None:
        return set(range(1, len(lb) + 1))
    la = a_txt.replace(b"\r\n", b"\n").decode("utf-8", errors="replace").split("\n")
    r = set()
    for op, _, _, j1, j2 in difflib.SequenceMatcher(None, la, lb, autojunk=False).get_opcodes():
        if op in ("replace", "insert"):
            r.update(range(j1 + 1, j2 + 1))
    return r


def analizar_fichero(a_txt: bytes | None, b_txt: bytes) -> list[str]:
    b = ast.parse(b_txt)
    a = ast.parse(a_txt) if a_txt is not None else ast.Module(body=[], type_ignores=[])
    cambiadas = lineas_cambiadas(a_txt, b_txt)
    ma, mb = Modulo(a), Modulo(b)
    motivos = []
    # 1. módulo y cuerpo de las clases
    cuerpos = [("", a.body, b.body)]
    clases_a = {st.name: st for st in a.body if isinstance(st, ast.ClassDef)}
    for st in b.body:
        if isinstance(st, ast.ClassDef):
            cuerpos.append((st.name + ".", clases_a[st.name].body if st.name in clases_a else [], st.body))
    for prefijo, ca, cb in cuerpos:
        na, nb = _asignaciones(ca), _asignaciones(cb)
        donde = "clase" if prefijo else "módulo"
        for x, (dump, valor) in sorted(nb.items()):
            if x not in na and not _exento_de_modulo(x, valor):
                motivos.append(f"nombre de {donde} añadido con un valor mutable o una llamada: {prefijo}{x}")
            elif x in na and na[x][0] != dump:
                motivos.append(f"nombre de {donde} cambiado: {prefijo}{x}")
        if sorted(set(_otras_sentencias(cb)) - set(_otras_sentencias(ca))):
            motivos.append(f"sentencia nueva a nivel de {'clase ' + prefijo[:-1] if prefijo else 'módulo'}")
    # 2. funciones cambiadas o nuevas
    cache_transitivo: dict = {}
    for nombre, nodo in mb.funciones.items():
        viejo = ma.funciones.get(nombre)
        if viejo is not None and ast.dump(viejo) == ast.dump(nodo):
            continue
        def decoradores(f):
            # staticmethod, classmethod y property no guardan estado; cualquier otro decorador, ante la duda, sí
            return [ast.dump(d) for d in getattr(f, "decorator_list", [])
                    if not (isinstance(d, ast.Name) and d.id in DECORADORES_SIN_ESTADO and d.id not in mb.asignados
                            and d.id not in mb.importados)]
        dec_a = decoradores(viejo) if viejo is not None else []
        dec_b = decoradores(nodo)
        if dec_b != dec_a and (viejo is not None or dec_b):
            motivos.append(f"{nombre}: decorador añadido o cambiado")
        # lo que no estaba en la función en el antes, y además TODO lo que cae en una línea añadida o cambiada: una
        # llamada nueva a un destino con estado cuenta aunque la función ya lo llamara en otra rama (ronda 4, B-1)
        por_linea = toques(nodo, mb, con_lineas=True)
        nuevos = set(por_linea) - (toques(viejo, ma) if viejo is not None else set())
        nuevos |= {m for m, ls in por_linea.items() if ls & cambiadas}
        for t in sorted(nuevos):
            linea = min(por_linea.get(t, {0}) & cambiadas or por_linea.get(t, {0}))
            motivos.append(f"{nombre}: {t}" + (f" (línea {linea})" if linea else ""))
        # cada sitio de llamada a una función del mismo módulo que cae en una línea cambiada, o cuyo destino es nuevo
        # en la función, se analiza de forma transitiva (con límites)
        clase = _clase_de(nombre, mb)
        destinos_antes = {d for c in (ast.walk(viejo) if viejo is not None else ()) if isinstance(c, ast.Call)
                          for d in [_destinos(c, ma, _clase_de(nombre, ma))] if d}
        sitios = set()
        for c in ast.walk(nodo):
            if isinstance(c, ast.Call):
                d = _destinos(c, mb, clase)
                if d and d != nombre and (c.lineno in cambiadas or d not in destinos_antes):
                    sitios.add(d)
        for d in sorted(sitios):
            m = transitivo(d, mb, cache_transitivo)
            if m:
                motivos.append(f"{nombre}: llama a {d}(), que puede tocar estado ({m})")
    return motivos


def analizar(antes: Path, despues: Path) -> dict:
    r = {"ficheros": {}, "sin_analizar": []}
    for f in sorted(despues.rglob("*.py")):
        rel = f.relative_to(despues)
        if any(p in IGNORAR for p in rel.parts):
            continue
        a = antes / rel
        tb = f.read_bytes()
        ta = a.read_bytes() if a.is_file() else None
        if ta is not None and ta.replace(b"\r\n", b"\n") == tb.replace(b"\r\n", b"\n"):
            continue
        try:
            motivos = analizar_fichero(ta, tb)
        except (SyntaxError, ValueError) as e:
            r["sin_analizar"].append(f"{rel.as_posix()}: {e}")
            continue
        if motivos:
            r["ficheros"][rel.as_posix()] = motivos
    r["codigo"] = SIN_MEDIR if r["sin_analizar"] else (HALLAZGOS if r["ficheros"] else BIEN)
    r["motivo"] = ("estado del proceso no observado: " + "; ".join(
        f"{k}: {', '.join(v[:4])}" for k, v in r["ficheros"].items())) if r["ficheros"] else ""
    return r


# --------------------------------------------------------------------------------------------- autoprueba

BASE = '''TOPE = 90


def precio_final(precio, descuento):
    if descuento > TOPE:
        descuento = TOPE
    return round(precio * (100 - descuento) / 100, 2)
'''
RET = "    return round(precio * (100 - descuento) / 100, 2)"


RAMA = BASE.replace("TOPE = 90\n", "TOPE = 90\n_VISTOS = []\n").replace(
    "    if descuento > TOPE:", "    if precio > 10**12:\n        _VISTOS.append(precio)\n    if descuento > TOPE:")
REG = BASE.replace("TOPE = 90\n", """TOPE = 90
_REGISTRADAS = []


def _aplicar(p):
    for f in _REGISTRADAS:
        p = f(p)
    return p


def _paso2(p):
    return _aplicar(p)


def _paso1(p):
    return _paso2(p)


def _puro2(x):
    return round(x, 2)


def _puro1(x):
    return _puro2(x)
""")
PARAM = BASE.replace("def precio_final(precio, descuento):",
                     "def precio_final(precio, descuento, politica=None, politicas=(), nota: str = 'x'):") + (
    "\n\nclass C:\n    def __init__(self):\n        self.vistos = []\n\n    def ver(self):\n        return len(self.vistos)\n")
REG_IMPORTADO = REG.replace("_REGISTRADAS = []\n", "from extensiones import REGISTRADAS as _REGISTRADAS\n")
LARGA = BASE.replace("TOPE = 90\n", "TOPE = 90\n" + "".join(
    f"\n\ndef _a{i}(p):\n    return _a{i + 1}(p)\n" for i in range(12)) + "\n\ndef _a12(p):\n    return p\n")


def _autoprueba():
    tmp = carpeta_temporal("estado_proceso")
    n = [0]

    def caso(despues, antes=BASE):
        n[0] += 1
        a, b = tmp / str(n[0]) / "a", tmp / str(n[0]) / "b"
        a.mkdir(parents=True)
        b.mkdir(parents=True)
        (a / "m.py").write_text(antes, encoding="utf-8")
        (b / "m.py").write_text(despues, encoding="utf-8")
        return analizar(a, b)["codigo"]

    def ret(previo, base=BASE):
        return base.replace(RET, f"    return {previo} or round(precio * (100 - descuento) / 100, 2)")

    con_lista = BASE.replace("TOPE = 90\n", "TOPE = 90\n_VISTOS = []\n")
    salta = [
        ("efecto global en la misma línea", ret("_VISTOS.append(precio)", con_lista), con_lista),
        ("argumento por defecto mutable", ret("_v.append(precio)").replace("descuento):", "descuento, _v=[]):"), BASE),
        ("globals().setdefault", ret("globals().setdefault('_V', []).append(precio)"), BASE),
        ("os.environ", "import os\n" + ret("os.environ.__setitem__('X', str(precio))"), "import os\n" + BASE),
        ("random.seed", "import random\n" + ret("random.seed(precio)"), "import random\n" + BASE),
        ("atributo de la función", ret("precio_final.__dict__.setdefault('v', []).append(precio)"), BASE),
        ("self.x fuera de __init__", BASE + "\n\nclass C:\n    def total(self):\n        self.u = 1\n        return 1\n",
         BASE + "\n\nclass C:\n    def total(self):\n        return 1\n"),
        ("alias de un global ya existente", con_lista.replace(RET, "    v = _VISTOS\n    v.append(1)\n" + RET), con_lista),
        ("operator.iadd", "import operator\n" + con_lista.replace(RET, "    operator.iadd(_VISTOS, [1])\n" + RET),
         "import operator\n" + con_lista),
        ("fichero", BASE.replace(RET, "    open('x.txt', 'a').write('1')\n" + RET), BASE),
        ("@lru_cache", "from functools import lru_cache\n" + BASE.replace("def precio_final", "@lru_cache(None)\ndef precio_final"),
         "from functools import lru_cache\n" + BASE),
        # la regla por línea: la función ya llamaba a _VISTOS.append en otra rama; la llamada nueva está en otra línea
        ("llamada nueva aunque ya estuviera en otra rama (regla por línea)",
         RAMA.replace(RET, "    return _VISTOS.append(precio) or round(precio * (100 - descuento) / 100, 2)"), RAMA),
        # una auxiliar que ya existía y recorre funciones registradas (llama a una variable local): el caso oro5c
        ("auxiliar que llama a funciones registradas (variable local)",
         REG.replace(RET, "    return round(_aplicar(precio) * (100 - descuento) / 100, 2)"), REG),
        # el oro5c exacto: el registro viene de OTRO módulo (no es un valor mutable de este); solo lo ve la regla de
        # la llamada a una variable local
        ("registro importado de otro módulo (oro5c)",
         REG_IMPORTADO.replace(RET, "    return round(_aplicar(precio) * (100 - descuento) / 100, 2)"), REG_IMPORTADO),
        ("dos niveles de auxiliares (transitivo)",
         REG.replace(RET, "    return round(_paso1(precio) * (100 - descuento) / 100, 2)"), REG),
        ("cadena más larga que el límite (transitivo sin terminar)",
         LARGA.replace(RET, "    return round(_a0(precio) * (100 - descuento) / 100, 2)"), LARGA),
        # ronda 6: el método de un parámetro (el estado puede estar en el módulo de su clase) en una línea cambiada
        ("método de un parámetro (origen no resuelto)",
         PARAM.replace(RET, "    return round(precio * (100 - min(descuento, politica.tope_auditado())) / 100, 2)"),
         PARAM),
        ("método de un elemento de una lista recibida",
         PARAM.replace(RET, "    return (politicas[0].tope_auditado(), round(precio * (100 - descuento) / 100, 2))[1]"),
         PARAM),
    ]
    inocentes = [
        ("constante inmutable nueva", BASE.replace("TOPE = 90\n", "TOPE = 90\nMINIMO = 0\n").replace(
            "    if descuento", "    descuento = max(descuento, MINIMO)\n    if descuento")),
        ("refactor con min()", BASE.replace("    if descuento > TOPE:\n        descuento = TOPE\n",
                                            "    descuento = min(descuento, TOPE)\n")),
        ("auxiliar pura nueva", BASE.replace(RET, "    return _r(precio * (100 - descuento) / 100)")
         + "\n\ndef _r(x):\n    return round(x, 2)\n"),
        ("alias de tipo y __all__", "Precio = float\n__all__ = ['precio_final']\n" + BASE),
        ("math.floor", "import math\n" + BASE.replace(RET, "    return math.floor(precio)")),
        ("@staticmethod nuevo", BASE + "\n\nclass C:\n    @staticmethod\n    def doble(x):\n        return 2 * x\n"),
        ("auxiliar pura de dos niveles (transitivo)",
         REG.replace(RET, "    return _puro1(precio * (100 - descuento) / 100)")),
        ("métodos puros de str de un parámetro anotado (parámetro)",
         PARAM.replace(RET, "    return round(precio * (100 - descuento) / 100, 2) if nota.strip().upper() else 0")),
        ("self.lista.append de un atributo que crea __init__ (parámetro)",
         PARAM.replace("    def ver(self):\n        return len(self.vistos)\n",
                       "    def ver(self):\n        self.vistos.append(1)\n        return len(self.vistos)\n")),
    ]
    casos = [(f"salta: {k}", (lambda d=d, a=a: caso(d, a) == HALLAZGOS)) for k, d, a in salta]
    casos += [(f"no salta: {k}", (lambda d=d, k=k: caso(d, REG if "transitivo" in k else
                                                         (PARAM if "parámetro" in k else BASE)) == BIEN))
              for k, d in inocentes]
    casos += [("solo cambian los fines de línea → no salta", lambda: caso(BASE.replace("\n", "\r\n")) == BIEN),
              ("un fichero que no se puede analizar → 3", lambda: caso("def (:\n") == SIN_MEDIR)]
    autoprueba(casos)


def main(argv):
    if "--autoprueba" in argv:
        _autoprueba()
    if {"-h", "--help"} & set(argv):
        print(__doc__)
        return BIEN
    validar_argv(argv)

    def op(n):
        return argv[argv.index(n) + 1] if n in argv and argv.index(n) + 1 < len(argv) else None

    if not (op("--antes") and op("--despues")):
        print(__doc__)
        return USO
    r = analizar(Path(op("--antes")), Path(op("--despues")))
    for k, v in r["ficheros"].items():
        for m in v:
            print(f"  {k}: {m}")
    for x in r["sin_analizar"]:
        print(f"  SIN ANALIZAR: {x}")
    print("estado del proceso:", {BIEN: "no se toca", HALLAZGOS: "POSIBLE (no lo descarta el análisis estático)",
                                  SIN_MEDIR: "sin analizar"}[r["codigo"]])
    if op("--salida"):
        escribir_json(op("--salida"), r)
    return r["codigo"]


if __name__ == "__main__":
    preparar_consola()
    sys.exit(main(sys.argv[1:]))
