"""Resolvedor de valores: contesta «¿qué valor llega a este parámetro o ajuste?» venga por donde venga, leyendo el
proyecto con ast (sin importarlo). Lo usan las comprobaciones de configuración de por_defecto.py (depuración, secretos
con valor de reserva, TLS, CORS, cookies, CSRF, hashers, límites y proxy de confianza).

Vías que sigue (hasta 8 niveles):
  - argumento con nombre o posicional, y el VALOR POR DEFECTO de un parámetro de función o método;
  - diccionario desempaquetado (**opciones) del módulo o importado de otro módulo del proyecto;
  - asignación a atributo después de crear el objeto (obj.verify = False, app.debug = True): cuenta como pasarlo;
  - valores de reserva: os.getenv/os.environ.get/config()/env.*, getattr(obj, "X", lit), d.get("X", lit),
    `getenv(...) or lit`, y reservas no literales predecibles (`or app.name`, `or __name__`, el nombre del módulo);
  - nombres del módulo, importados de otro módulo del proyecto (from x import Y), atributos de clase con herencia
    (Clase.X, self.X) y la clase que se carga con from_object (también por una variable de entorno con su valor por
    defecto);
  - expresiones simples con valor conocido: ==, !=, in, not, .lower()/.upper()/.strip(), bool(), int(), str().
Lo que no sabe resolver queda como DESCONOCIDO (nunca como seguro): una comprobación solo marca un valor peligroso
que SÍ puede llegar, y el resto queda para el triaje y para ajustes.py (que lee la configuración cargada).
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath


class _Desconocido:
    def __init__(self, motivo="desconocido"):
        self.motivo = motivo

    def __repr__(self):
        return f"<{self.motivo}>"


DESCONOCIDO = _Desconocido()
ENTORNO = _Desconocido("variable de entorno")
PREDECIBLE = _Desconocido("predecible")          # app.name, __name__: no es secreto aunque no sea un literal
LECTURAS_ENTORNO = {"os.getenv", "getenv", "os.environ.get", "environ.get", "config", "env", "env.str", "env.bool",
                    "env.int", "decouple.config"}
MAX_NIVEL = 8


@dataclass
class Valor:
    valor: object                     # un valor de Python, o DESCONOCIDO / ENTORNO / PREDECIBLE
    origen: str = "literal"           # literal, reserva, defecto_parametro, atributo, predecible, entorno, clase
    nodo: ast.AST | None = None
    fichero: str | None = None
    via: list = field(default_factory=list)

    @property
    def conocido(self) -> bool:
        return not isinstance(self.valor, _Desconocido)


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


def modulo_de(rel: str) -> str:
    p = PurePosixPath(rel)
    partes = list(p.with_suffix("").parts)
    if partes and partes[-1] == "__init__":
        partes = partes[:-1]
    return ".".join(partes)


class Proyecto:
    def __init__(self, arboles: dict[str, ast.AST]):
        self.arboles = arboles
        self.modulos = {}                   # nombre de módulo (y sufijos) → rel
        for rel in arboles:
            m = modulo_de(rel).split(".")
            for i in range(len(m)):
                self.modulos.setdefault(".".join(m[i:]), rel)
        self.padres = {}
        self.globales, self.clases, self.importados = {}, {}, {}
        for rel, arbol in arboles.items():
            for n in ast.walk(arbol):
                for h in ast.iter_child_nodes(n):
                    self.padres[id(h)] = n
            g, c, imp = {}, {}, {}
            for s in arbol.body:
                if isinstance(s, ast.Assign):
                    for t in s.targets:
                        if isinstance(t, ast.Name):
                            g.setdefault(t.id, []).append(s.value)
                elif isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) and s.value is not None:
                    g.setdefault(s.target.id, []).append(s.value)
                elif isinstance(s, ast.ClassDef):
                    c[s.name] = s
                elif isinstance(s, ast.ImportFrom) and s.module:
                    base = s.module
                    if s.level:
                        paquete = modulo_de(rel).split(".")[:-s.level] if s.level else []
                        base = ".".join(paquete + ([s.module] if s.module else []))
                    for a in s.names:
                        imp[a.asname or a.name] = (base, a.name)
                elif isinstance(s, ast.Import):
                    for a in s.names:
                        imp[a.asname or a.name.split(".")[0]] = (a.name, None)
            self.globales[rel], self.clases[rel], self.importados[rel] = g, c, imp

    # --------------------------------------------------------------------------------------------------------
    def ambito_de(self, nodo: ast.AST):
        p = self.padres.get(id(nodo))
        while p is not None and not isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef)):
            p = self.padres.get(id(p))
        return p

    def clase_de(self, nodo: ast.AST):
        p = self.padres.get(id(nodo))
        while p is not None and not isinstance(p, ast.ClassDef):
            p = self.padres.get(id(p))
        return p

    def rel_de_modulo(self, modulo: str | None) -> str | None:
        return self.modulos.get(modulo) if modulo else None

    def buscar_clase(self, nombre: str, rel: str):
        """(rel, ClassDef) de un nombre de clase: del propio módulo, importada o «paquete.modulo.Clase»."""
        if "." in nombre:
            mod, _, cl = nombre.rpartition(".")
            r = self.rel_de_modulo(mod)
            if r and cl in self.clases.get(r, {}):
                return r, self.clases[r][cl]
            nombre = cl
        if nombre in self.clases.get(rel, {}):
            return rel, self.clases[rel][nombre]
        origen = self.importados.get(rel, {}).get(nombre)
        if origen:
            r = self.rel_de_modulo(origen[0])
            if r and (origen[1] or nombre) in self.clases.get(r, {}):
                return r, self.clases[r][origen[1] or nombre]
        for r, cs_ in self.clases.items():                 # último recurso: una clase con ese nombre en el proyecto
            if nombre in cs_:
                return r, cs_[nombre]
        return None

    def atributo_de_clase(self, rel: str, clase: ast.ClassDef, atributo: str, nivel=0, vistos=None):
        """El valor efectivo de un atributo en una clase, con su herencia (la propia gana a la de la base)."""
        vistos = vistos or set()
        if id(clase) in vistos or nivel > MAX_NIVEL:
            return None
        vistos.add(id(clase))
        for s in clase.body:
            objetivo = s.targets[0] if isinstance(s, ast.Assign) and len(s.targets) == 1 else (
                s.target if isinstance(s, ast.AnnAssign) else None)
            if isinstance(objetivo, ast.Name) and objetivo.id == atributo and getattr(s, "value", None) is not None:
                return rel, s.value, s
        for b in clase.bases:
            hallada = self.buscar_clase(ast.unparse(b), rel)
            if hallada:
                r = self.atributo_de_clase(hallada[0], hallada[1], atributo, nivel + 1, vistos)
                if r:
                    return r
        return None

    # --------------------------------------------------------------------------------------------------------
    def resolver(self, e, rel: str, nivel: int = 0, via=None) -> list[Valor]:
        via = list(via or [])
        if e is None:
            return [Valor(None, "literal", e, rel, via)]
        if nivel > MAX_NIVEL:
            return [Valor(DESCONOCIDO, "tope", e, rel, via)]
        r = lambda x, origen=None: [Valor(v.valor, origen or v.origen, v.nodo, v.fichero, v.via) for v in
                                    self.resolver(x, rel, nivel + 1, via)]
        if isinstance(e, ast.Constant):
            return [Valor(e.value, "literal", e, rel, via)]
        if isinstance(e, (ast.List, ast.Tuple, ast.Set)):
            elementos = []
            for x in e.elts:
                if isinstance(x, ast.Starred):
                    elementos.append(DESCONOCIDO)
                    continue
                vs = self.resolver(x, rel, nivel + 1, via)
                elementos.append(vs[0].valor if len(vs) == 1 else DESCONOCIDO)
            return [Valor(elementos, "literal", e, rel, via)]
        if isinstance(e, ast.Dict):
            d = {}
            for k, v in zip(e.keys, e.values):
                if k is None:                                   # {**otro}
                    for x in self.resolver(v, rel, nivel + 1, via):
                        if isinstance(x.valor, dict):
                            d.update(x.valor)
                    continue
                ks = self.resolver(k, rel, nivel + 1, via)
                vs = self.resolver(v, rel, nivel + 1, via)
                if ks and ks[0].conocido:
                    d[ks[0].valor] = vs[0].valor if len(vs) == 1 else DESCONOCIDO
            return [Valor(d, "literal", e, rel, via)]
        if isinstance(e, ast.Name):
            return self.resolver_nombre(e, rel, nivel, via)
        if isinstance(e, ast.Attribute):
            if e.attr in ("name", "import_name") or ast.unparse(e) in ("__name__", "__file__"):
                return [Valor(PREDECIBLE, "predecible", e, rel, via)]
            base = e.value
            if isinstance(base, ast.Name):
                if base.id in ("self", "cls"):
                    clase = self.clase_de(e)
                    if clase is not None:
                        a = self.atributo_de_clase(rel, clase, e.attr)
                        if a:
                            return self.resolver(a[1], a[0], nivel + 1, via + [f"{clase.name}.{e.attr}"])
                hallada = self.buscar_clase(base.id, rel)
                if hallada:
                    a = self.atributo_de_clase(hallada[0], hallada[1], e.attr)
                    if a:
                        return self.resolver(a[1], a[0], nivel + 1, via + [f"{base.id}.{e.attr}"])
                origen = self.importados.get(rel, {}).get(base.id)
                r2 = self.rel_de_modulo(origen[0]) if origen and origen[1] is None else None
                if r2 is None and origen and origen[1]:
                    r2 = self.rel_de_modulo(f"{origen[0]}.{origen[1]}")
                if r2 and e.attr in self.globales.get(r2, {}):
                    return self.resolver(self.globales[r2][e.attr][-1], r2, nivel + 1, via + [f"{base.id}.{e.attr}"])
            return [Valor(DESCONOCIDO, "atributo", e, rel, via)]
        if isinstance(e, ast.Subscript):
            if ast.unparse(e.value) in ("os.environ", "environ"):
                return [Valor(ENTORNO, "entorno", e, rel, via)]
            bases = self.resolver(e.value, rel, nivel + 1, via)
            claves = self.resolver(e.slice, rel, nivel + 1, via)
            out = []
            for b in bases:
                if isinstance(b.valor, dict) and claves and claves[0].conocido and claves[0].valor in b.valor:
                    out.append(Valor(b.valor[claves[0].valor], b.origen, e, rel, via))
            return out or [Valor(DESCONOCIDO, "subindice", e, rel, via)]
        if isinstance(e, ast.BoolOp):
            out = []
            for i, x in enumerate(e.values):
                vs = self.resolver(x, rel, nivel + 1, via)
                if isinstance(e.op, ast.Or) and i > 0:
                    vs = [Valor(v.valor, "reserva" if v.origen in ("literal", "predecible") else v.origen, v.nodo,
                                v.fichero, v.via) for v in vs]
                out += vs
            return out
        if isinstance(e, ast.IfExp):
            return r(e.body) + r(e.orelse)
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            return [Valor(not v.valor, v.origen, e, rel, v.via) if v.conocido else v for v in r(e.operand)]
        if isinstance(e, ast.Compare) and len(e.ops) == 1:
            izq, der = r(e.left), r(e.comparators[0])
            out = []
            for a in izq:
                for b in der:
                    if not (a.conocido and b.conocido):
                        out.append(Valor(DESCONOCIDO, a.origen, e, rel, a.via))
                        continue
                    op = e.ops[0]
                    try:
                        v = {ast.Eq: lambda: a.valor == b.valor, ast.NotEq: lambda: a.valor != b.valor,
                             ast.In: lambda: a.valor in b.valor, ast.NotIn: lambda: a.valor not in b.valor,
                             ast.Is: lambda: a.valor is b.valor, ast.IsNot: lambda: a.valor is not b.valor}[type(op)]()
                    except (KeyError, TypeError):
                        v = DESCONOCIDO
                    out.append(Valor(v, a.origen, e, rel, a.via))
            return out
        if isinstance(e, ast.Call):
            return self.resolver_llamada(e, rel, nivel, via)
        if isinstance(e, ast.JoinedStr):
            return [Valor(DESCONOCIDO, "cadena", e, rel, via)]
        return [Valor(DESCONOCIDO, "expresion", e, rel, via)]

    def resolver_nombre(self, e: ast.Name, rel, nivel, via):
        if e.id in ("True", "False", "None"):
            return [Valor({"True": True, "False": False, "None": None}[e.id], "literal", e, rel, via)]
        if e.id in ("__name__", "__file__"):
            return [Valor(PREDECIBLE, "predecible", e, rel, via)]
        ambito = self.ambito_de(e)
        if ambito is not None:
            asignados = [n.value for n in ast.walk(ambito) if isinstance(n, ast.Assign) and n.value is not None
                         and any(isinstance(t, ast.Name) and t.id == e.id for t in n.targets)]
            asignados += [n.value for n in ast.walk(ambito) if isinstance(n, ast.AnnAssign) and n.value is not None
                          and isinstance(n.target, ast.Name) and n.target.id == e.id]
            if asignados:
                out = []
                for a in asignados:
                    out += self.resolver(a, rel, nivel + 1, via + [e.id])
                return out
            args = ambito.args
            posicionales = args.posonlyargs + args.args
            defectos = dict(zip([a.arg for a in posicionales][len(posicionales) - len(args.defaults):], args.defaults))
            defectos.update({a.arg: d for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is not None})
            if e.id in {a.arg for a in posicionales + args.kwonlyargs}:
                if e.id in defectos:
                    return [Valor(v.valor, "defecto_parametro", v.nodo, v.fichero, v.via + [f"{ambito.name}({e.id}=…)"])
                            for v in self.resolver(defectos[e.id], rel, nivel + 1, via)] + \
                        [Valor(DESCONOCIDO, "argumento", e, rel, via)]
                return [Valor(DESCONOCIDO, "argumento", e, rel, via)]
        if e.id in self.globales.get(rel, {}):
            out = []
            for a in self.globales[rel][e.id]:
                out += self.resolver(a, rel, nivel + 1, via + [e.id])
            return out
        origen = self.importados.get(rel, {}).get(e.id)
        if origen and origen[1]:
            r2 = self.rel_de_modulo(origen[0])
            if r2 and origen[1] in self.globales.get(r2, {}):
                return self.resolver(self.globales[r2][origen[1]][-1], r2, nivel + 1, via + [f"{origen[0]}.{origen[1]}"])
        return [Valor(DESCONOCIDO, "nombre", e, rel, via)]

    def resolver_llamada(self, e: ast.Call, rel, nivel, via):
        nombre = nombre_llamada(e)
        fin = nombre.split(".")[-1]
        r = lambda x: self.resolver(x, rel, nivel + 1, via)
        kw = {k.arg: k.value for k in e.keywords if k.arg}
        es_entorno = nombre in LECTURAS_ENTORNO or (fin == "get" and re.search(
            r"(?i)(environ|config|settings|ajustes|env|getenv)", nombre))
        if es_entorno or fin == "getattr":
            defecto = (e.args[2] if fin == "getattr" and len(e.args) > 2 else
                       e.args[1] if fin != "getattr" and len(e.args) > 1 else kw.get("default"))
            out = [Valor(ENTORNO if es_entorno else DESCONOCIDO, "entorno", e, rel, via)]
            if defecto is not None:
                for v in r(defecto):
                    out.append(Valor(v.valor, "reserva", v.nodo, v.fichero, v.via + [f"{nombre}(…, reserva)"]))
            if "cast" in kw and out:
                out = [Valor(self._cast(ast.unparse(kw["cast"]), v.valor), v.origen, v.nodo, v.fichero, v.via) for v in out]
            return out
        if fin == "get" and isinstance(e.func, ast.Attribute) and e.args:
            bases = r(e.func.value)
            claves = r(e.args[0])
            out = []
            for b in bases:
                if isinstance(b.valor, dict) and claves[0].conocido and claves[0].valor in b.valor:
                    out.append(Valor(b.valor[claves[0].valor], b.origen, e, rel, via))
            if len(e.args) > 1:
                out += [Valor(v.valor, "reserva", v.nodo, v.fichero, v.via) for v in r(e.args[1])]
            return out or [Valor(DESCONOCIDO, "llamada", e, rel, via)]
        if fin in ("bool", "int", "str", "float") and e.args and isinstance(e.func, ast.Name):
            return [Valor(self._cast(fin, v.valor), v.origen, v.nodo, v.fichero, v.via) for v in r(e.args[0])]
        if fin in ("lower", "upper", "strip", "casefold", "title") and isinstance(e.func, ast.Attribute):
            out = []
            for v in r(e.func.value):
                out.append(Valor(getattr(v.valor, fin)(), v.origen, v.nodo, v.fichero, v.via)
                           if isinstance(v.valor, str) else v)
            return out
        if fin == "dict" and isinstance(e.func, ast.Name):
            d = {}
            for k in e.keywords:
                vs = r(k.value)
                if k.arg:
                    d[k.arg] = vs[0].valor if len(vs) == 1 else DESCONOCIDO
                else:
                    for v in vs:
                        if isinstance(v.valor, dict):
                            d.update(v.valor)
            return [Valor(d, "literal", e, rel, via)]
        # una función del proyecto: lo que devuelve (opciones() → {"verify": False})
        funcion = self.funcion_del_proyecto(e, rel)
        if funcion is not None:
            r_f, f = funcion
            out = []
            for n in ast.walk(f):
                if isinstance(n, ast.Return) and n.value is not None:
                    out += [Valor(v.valor, v.origen, v.nodo, v.fichero, v.via + [f"{f.name}()"])
                            for v in self.resolver(n.value, r_f, nivel + 1, via)]
            if out:
                return out
        return [Valor(DESCONOCIDO, "llamada", e, rel, via)]

    def funcion_del_proyecto(self, e: ast.Call, rel: str):
        if not isinstance(e.func, ast.Name):
            return None
        nombre = e.func.id
        for s in self.arboles[rel].body:
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name == nombre:
                return rel, s
        origen = self.importados.get(rel, {}).get(nombre)
        if origen and origen[1]:
            r2 = self.rel_de_modulo(origen[0])
            if r2:
                for s in self.arboles[r2].body:
                    if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name == origen[1]:
                        return r2, s
        return None

    @staticmethod
    def _cast(tipo: str, valor):
        if isinstance(valor, _Desconocido):
            return valor
        try:
            if tipo in ("bool", "strtobool"):
                return valor if isinstance(valor, bool) else (str(valor).strip().lower() in ("1", "true", "yes", "on", "si", "sí"))
            return {"int": int, "str": str, "float": float}.get(tipo, lambda x: x)(valor)
        except (TypeError, ValueError):
            return DESCONOCIDO

    # --------------------------------------------------------------------------------------------------------
    def argumento(self, llamada: ast.Call, nombre: str, posicion: int | None, rel: str) -> list[Valor] | None:
        """Lo que llega al parámetro «nombre» de una llamada: con nombre, por posición, por **dict y por asignación al
        atributo del objeto creado. None si no llega nada (vale el valor por defecto de la biblioteca)."""
        out = []
        for k in llamada.keywords:
            if k.arg == nombre:
                out += self.resolver(k.value, rel)
            elif k.arg is None:                                   # **opciones
                for v in self.resolver(k.value, rel):
                    if isinstance(v.valor, dict) and nombre in v.valor:
                        out.append(Valor(v.valor[nombre], "diccionario", k.value, rel, v.via + [ast.unparse(k.value)]))
        if posicion is not None and len(llamada.args) > posicion and not any(
                isinstance(a, ast.Starred) for a in llamada.args[:posicion + 1]):
            out += self.resolver(llamada.args[posicion], rel)
        for objetivo, ambito in self.objetos_creados(llamada):
            for n in ast.walk(ambito):
                if isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Attribute) and t.attr == nombre and ast.unparse(t.value) == objetivo:
                            out += [Valor(v.valor, "atributo", n, rel, v.via + [f"{objetivo}.{nombre} = …"])
                                    for v in self.resolver(n.value, rel)]
        return out or None

    def objetos_creados(self, llamada: ast.Call):
        """[(nombre del objeto, ámbito)] si la llamada crea un objeto que se guarda: x = Clase(...), with Clase() as x."""
        p = self.padres.get(id(llamada))
        out = []
        if isinstance(p, ast.Assign):
            ambito = self.ambito_de(llamada) or self._modulo_de_nodo(llamada)
            out += [(ast.unparse(t), ambito) for t in p.targets]
        if isinstance(p, ast.withitem) and p.optional_vars is not None:
            out.append((ast.unparse(p.optional_vars), self.ambito_de(llamada) or self._modulo_de_nodo(llamada)))
        return out

    def _modulo_de_nodo(self, n):
        p = n
        while self.padres.get(id(p)) is not None:
            p = self.padres[id(p)]
        return p

    def rel_de_nodo(self, n) -> str | None:
        raiz = self._modulo_de_nodo(n)
        for rel, a in self.arboles.items():
            if a is raiz:
                return rel
        return None


def peligroso(valores: list[Valor] | None, prueba) -> list[Valor]:
    """Los valores CONOCIDOS que cumplen la prueba (lo desconocido no se da por peligroso ni por seguro)."""
    out = []
    for v in valores or []:
        if not v.conocido:
            continue
        try:
            if prueba(v.valor):
                out.append(v)
        except Exception:  # noqa: BLE001
            continue
    return out


def via(v: Valor) -> str:
    return " → ".join(v.via) if v.via else v.origen
