"""pruebas_vacias: detector de pruebas que pasan sin proteger nada (reglas R8 y R4), con `ast`.

Reglas (cada hallazgo lleva fichero, línea, prueba, regla y detalle):
- R8.sin_asercion      la prueba no comprueba nada: ni `assert`, ni `pytest.raises/warns/fail`, ni `self.assert*`,
                       ni llamadas a ayudantes que se llamen assert*/check*/comprobar*/verificar*/expect*.
- R8.solo_existencia   todas sus aserciones son `assert x is not None` (o `assertIsNotNone`).
- R8.raises_generico   `pytest.raises(Exception)` o `BaseException` (o `assertRaises(Exception)`) sin `match=`.
- R8.solo_dobles       todas sus aserciones miran dobles: `assert_called*`, `assert_any_call`, `assert_not_called`,
                       `assert_has_calls`, `m.called`, `m.call_count`.
- R4.esperado_calculado
                       el valor esperado se calcula con la función probada: los dos lados de la comparación llaman
                       a la misma función, o un lado la llama y el otro es una variable que salió de llamarla.
                       Con `--funciones a,b` solo cuentan esas funciones. Las pruebas con `@given` (propiedades,
                       p. ej. idempotencia) salen como «nota», no como hallazgo.

Avisos que no son hallazgo: «aserción delegada» (la prueba solo llama a un ayudante assert*/check*: el detector no
entra en el ayudante, así que no lo da por bueno ni por malo).

Uso:
    python pruebas_vacias.py RUTA [RUTA...] [--funciones f,g] [--json salida.json]
    python pruebas_vacias.py --autoprueba | --help

Códigos: 0 sin hallazgos; 1 hallazgos; 2 uso incorrecto; 3 algún fichero no se pudo leer o analizar (manda sobre 1);
4 error del entorno.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import sys
import tempfile

VERSION = "1.1.0"

DOBLES = {"assert_called", "assert_called_once", "assert_called_with", "assert_called_once_with",
          "assert_any_call", "assert_not_called", "assert_has_calls", "assert_awaited", "assert_awaited_once",
          "assert_awaited_with", "assert_awaited_once_with", "assert_any_await", "assert_has_awaits",
          "assert_not_awaited"}
ATRIBUTOS_DOBLE = {"called", "call_count", "call_args", "call_args_list", "await_count", "awaited"}
PREFIJOS_AYUDANTE = ("assert", "check", "comprobar", "verificar", "verifica", "expect", "_assert", "_check",
                     "_comprobar", "_verifica")
EXCEPCIONES_QUE_TRAGAN = {"AssertionError", "Exception", "BaseException"}
NEUTRAS = {"len", "str", "repr", "int", "float", "bool", "list", "tuple", "set", "frozenset", "dict", "sorted",
           "reversed", "round", "abs", "min", "max", "sum", "type", "isinstance", "getattr", "hasattr", "any",
           "all", "map", "filter", "zip", "enumerate", "range", "iter", "next", "id", "hash", "format", "print",
           "Decimal", "datetime", "date", "UUID", "Path", "json", "loads", "dumps", "approx", "get", "json_loads",
           "items", "keys", "values", "lower", "upper", "strip", "split", "join", "encode", "decode", "count",
           "get_json", "reverse", "reverse_lazy", "now", "today", "uuid4", "deepcopy", "copy"}


def _nombre_llamada(nodo: ast.Call) -> str | None:
    f = nodo.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return None


def _llamadas_en(nodo) -> set[str]:
    nombres = set()
    for n in ast.walk(nodo):
        if isinstance(n, ast.Call):
            nombre = _nombre_llamada(n)
            if nombre:
                nombres.add(nombre)
    return nombres


def _es_exception_generica(nodo) -> bool:
    if isinstance(nodo, ast.Name) and nodo.id in ("Exception", "BaseException"):
        return True
    if isinstance(nodo, ast.Attribute) and nodo.attr in ("Exception", "BaseException"):
        return True
    return False


class AnalizadorPrueba(ast.NodeVisitor):
    """Recorre el cuerpo de UNA prueba (sin entrar en funciones anidadas) y clasifica sus aserciones."""

    def __init__(self, funciones: set[str] | None, ayudantes: dict | None = None):
        self.funciones = funciones
        self.ayudantes = ayudantes or {}          # funciones del mismo fichero: nombre -> resumen de sus aserciones
        self.condicional = 0                      # profundidad dentro de if/for/while
        self.tragando = 0                         # dentro de un try que traga AssertionError/Exception
        self.constantes: list[ast.AST] = []       # assert True, assert 1, assert "x"
        self.tragadas: list[ast.AST] = []         # aserciones dentro de un try que las traga
        self.condicionales: list[ast.AST] = []    # aserciones reales que pueden no ejecutarse
        self.literal_sobre: set[str] = set()      # funciones comparadas con un literal (anula R4 sobre ellas)
        self.asserts: list[ast.AST] = []          # aserciones «reales»
        self.existencia: list[ast.AST] = []       # assert x is not None
        self.dobles: list[ast.AST] = []           # sobre mocks
        self.raises: list[ast.AST] = []           # pytest.raises / assertRaises (cuentan como aserción)
        self.raises_genericos: list[ast.AST] = []
        self.delegadas: list[str] = []
        self.r4: list[tuple[int, str]] = []
        self.asignaciones: dict[str, set[str]] = {}

    # no entrar en funciones o clases anidadas (otra unidad)
    def visit_FunctionDef(self, node):
        pass

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Assign(self, node):
        llamadas = _llamadas_en(node.value)
        for t in node.targets:
            if isinstance(t, ast.Name):
                self.asignaciones[t.id] = llamadas
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        if isinstance(node.target, ast.Name) and node.value is not None:
            self.asignaciones[node.target.id] = _llamadas_en(node.value)
        self.generic_visit(node)

    def _clasificar_test(self, test: ast.AST, nodo: ast.AST) -> None:
        if self.tragando:
            self.tragadas.append(nodo)
            return
        # assert True / assert 1 / assert "x": no comprueba nada
        if isinstance(test, ast.Constant):
            self.constantes.append(nodo)
            return
        # assert x is not None
        if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.IsNot) and \
                isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value is None:
            self.existencia.append(nodo)
            return
        # asserts sobre dobles: m.called, m.call_count == n
        atributos = {n.attr for n in ast.walk(test) if isinstance(n, ast.Attribute)}
        if atributos & ATRIBUTOS_DOBLE and not (_llamadas_en(test) - NEUTRAS):
            self.dobles.append(nodo)
            return
        self.asserts.append(nodo)
        if self.condicional:
            self.condicionales.append(nodo)
        if isinstance(test, ast.Compare) and test.comparators:
            izq, der = test.left, test.comparators[0]
            for lado, otro in ((izq, der), (der, izq)):
                if _es_literal(otro):
                    self.literal_sobre |= self._llama_probada(lado)
            self._r4(izq, der, nodo)

    def _llama_probada(self, lado) -> set[str]:
        nombres = _llamadas_en(lado) - NEUTRAS
        if isinstance(lado, ast.Name) and lado.id in self.asignaciones:
            nombres |= self.asignaciones[lado.id] - NEUTRAS
        if self.funciones is not None:
            nombres &= self.funciones
        return nombres

    def _r4(self, izquierda, derecha, nodo) -> None:
        if derecha is None:
            return
        comunes = self._llama_probada(izquierda) & self._llama_probada(derecha)
        if comunes:
            self.r4.append((nodo.lineno, ", ".join(sorted(comunes))))

    def visit_Assert(self, node):
        self._clasificar_test(node.test, node)
        self.generic_visit(node)

    def _visitar_condicional(self, node):
        self.condicional += 1
        try:
            self.generic_visit(node)
        finally:
            self.condicional -= 1

    visit_If = _visitar_condicional
    visit_For = _visitar_condicional
    visit_AsyncFor = _visitar_condicional
    visit_While = _visitar_condicional

    def visit_Try(self, node):
        traga = False
        for h in node.handlers:
            tipos = []
            if h.type is None:
                tipos = ["*"]
            elif isinstance(h.type, ast.Tuple):
                tipos = [getattr(e, "id", getattr(e, "attr", "")) for e in h.type.elts]
            else:
                tipos = [getattr(h.type, "id", getattr(h.type, "attr", ""))]
            relanza = any(isinstance(n, ast.Raise) for n in ast.walk(h))
            if not relanza and ("*" in tipos or set(tipos) & EXCEPCIONES_QUE_TRAGAN):
                traga = True
        if traga:
            self.tragando += 1
            try:
                for stmt in node.body:
                    self.visit(stmt)
            finally:
                self.tragando -= 1
            for parte in (node.handlers, node.orelse, node.finalbody):
                for stmt in parte:
                    self.visit(stmt)
        else:
            self.generic_visit(node)

    visit_TryStar = visit_Try

    def visit_With(self, node):
        for item in node.items:
            ctx = item.context_expr
            if isinstance(ctx, ast.Call) and _nombre_llamada(ctx) in ("raises", "warns", "assertRaises",
                                                                      "assertRaisesRegex", "assertWarns",
                                                                      "deprecated_call"):
                self.raises.append(ctx)
                if _nombre_llamada(ctx) in ("raises", "assertRaises") and ctx.args and \
                        _es_exception_generica(ctx.args[0]) and not any(k.arg == "match" for k in ctx.keywords):
                    self.raises_genericos.append(ctx)
        self.generic_visit(node)

    visit_AsyncWith = visit_With

    def visit_Call(self, node):
        nombre = _nombre_llamada(node)
        f = node.func
        if nombre in DOBLES:
            self.dobles.append(node)
        elif nombre in ("raises", "warns") and isinstance(f, ast.Attribute) and not isinstance(node, ast.withitem):
            # pytest.raises(Exc, func, *args) en forma de llamada
            if node.args and len(node.args) > 1:
                self.raises.append(node)
                if _es_exception_generica(node.args[0]) and not any(k.arg == "match" for k in node.keywords):
                    self.raises_genericos.append(node)
        elif nombre == "fail" and isinstance(f, ast.Attribute):
            self.asserts.append(node)
        elif nombre and isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "self" \
                and nombre.startswith("assert"):
            if nombre == "assertIsNotNone":
                self.existencia.append(node)
            elif nombre in ("assertRaises", "assertRaisesRegex", "assertWarns"):
                pass  # se cuenta en visit_With; en forma de llamada también es aserción
            else:
                self.asserts.append(node)
                if nombre in ("assertEqual", "assertEquals", "assertNotEqual", "assertIs") and len(node.args) >= 2:
                    self._r4(node.args[0], node.args[1], node)
            if nombre in ("assertRaises",) and node.args and _es_exception_generica(node.args[0]):
                self.raises_genericos.append(node)
            if nombre in ("assertRaises", "assertRaisesRegex", "assertWarns") and len(node.args) > 1:
                self.raises.append(node)
        elif isinstance(f, ast.Name) and nombre in self.ayudantes:
            # ayudante definido en el mismo fichero: cuenta lo que compruebe de verdad su cuerpo
            resumen = self.ayudantes[nombre]
            if resumen == "real":
                (self.tragadas if self.tragando else self.asserts).append(node)
                if self.condicional and not self.tragando:
                    self.condicionales.append(node)
            elif resumen == "existencia":
                self.existencia.append(node)
            elif resumen == "dobles":
                self.dobles.append(node)
        elif nombre and nombre.lower().startswith(PREFIJOS_AYUDANTE) and nombre not in DOBLES:
            self.delegadas.append(nombre)
        self.generic_visit(node)


def _es_literal(nodo) -> bool:
    """Constante, o lista/tupla/conjunto/diccionario hecho solo de constantes (un esperado escrito a mano)."""
    if isinstance(nodo, ast.Constant):
        return True
    if isinstance(nodo, ast.UnaryOp) and isinstance(nodo.operand, ast.Constant):
        return True
    if isinstance(nodo, (ast.List, ast.Tuple, ast.Set)):
        return all(_es_literal(e) for e in nodo.elts)
    if isinstance(nodo, ast.Dict):
        return all(k is not None and _es_literal(k) for k in nodo.keys) and all(_es_literal(v) for v in nodo.values)
    return False


def _resumir_ayudantes(arbol, funciones) -> dict:
    """Para cada función del fichero que no es prueba: "real", "existencia", "dobles" o "nada" según su cuerpo
    (un nivel; los ayudantes que llaman a otros ayudantes del fichero se resuelven en una segunda pasada)."""
    defs = {n.name: n for n in arbol.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and not _es_prueba(n.name)}
    resumen: dict = {}
    for _ in range(2):
        for nombre, fn in defs.items():
            an = AnalizadorPrueba(funciones, resumen)
            for stmt in fn.body:
                an.visit(stmt)
            if an.asserts or an.raises:
                resumen[nombre] = "real"
            elif an.existencia:
                resumen[nombre] = "existencia"
            elif an.dobles:
                resumen[nombre] = "dobles"
            else:
                resumen[nombre] = "nada"
    return resumen


def _es_prueba(nombre: str) -> bool:
    return nombre.startswith("test")


def _decoradores(fn) -> set[str]:
    nombres = set()
    for d in fn.decorator_list:
        base = d.func if isinstance(d, ast.Call) else d
        if isinstance(base, ast.Name):
            nombres.add(base.id)
        elif isinstance(base, ast.Attribute):
            nombres.add(base.attr)
    return nombres


def analizar_fuente(fuente: str, fichero: str, funciones: set[str] | None):
    arbol = ast.parse(fuente, filename=fichero)
    hallazgos, notas = [], []

    ayudantes = _resumir_ayudantes(arbol, funciones)

    def revisar(fn, prefijo=""):
        an = AnalizadorPrueba(funciones, ayudantes)
        for stmt in fn.body:
            an.visit(stmt)
        nombre = f"{prefijo}{fn.name}"
        base = {"fichero": fichero, "linea": fn.lineno, "prueba": nombre}
        reales = an.asserts + an.raises
        if not reales and not an.existencia and not an.dobles:
            if an.delegadas:
                notas.append({**base, "regla": "aviso.asercion_delegada",
                              "detalle": f"solo llama a {sorted(set(an.delegadas))}; no se entra en el ayudante"})
            else:
                hallazgos.append({**base, "regla": "R8.sin_asercion", "detalle": "la prueba no comprueba nada"})
        elif not reales and an.existencia and not an.dobles:
            hallazgos.append({**base, "regla": "R8.solo_existencia",
                              "detalle": "sus únicas aserciones son «is not None»"})
        elif not reales and an.dobles and not an.delegadas:
            hallazgos.append({**base, "regla": "R8.solo_dobles",
                              "detalle": "solo comprueba llamadas a dobles (assert_called*, call_count...)"})
        for nodo in an.raises_genericos:
            hallazgos.append({**base, "linea": nodo.lineno, "regla": "R8.raises_generico",
                              "detalle": "pytest.raises(Exception) sin match=: cualquier error la hace pasar"})
        for nodo in an.constantes:
            hallazgos.append({**base, "linea": nodo.lineno, "regla": "R8.asercion_constante",
                              "detalle": "assert de una constante: siempre pasa (o siempre falla)"})
        for nodo in an.tragadas:
            hallazgos.append({**base, "linea": nodo.lineno, "regla": "R8.asercion_tragada",
                              "detalle": "la aserción está dentro de un try que captura AssertionError/Exception "
                                         "sin relanzar: aunque falle, la prueba pasa"})
        if an.asserts and len(an.condicionales) == len(an.asserts) and not an.raises:
            notas.append({**base, "regla": "aviso.asercion_condicional",
                          "detalle": "todas sus aserciones están dentro de un if/for/while: si no se entra, la "
                                     "prueba pasa sin comprobar nada (el centinela lo ve en ejecución)"})
        for linea, nombres in an.r4:
            entrada = {**base, "linea": linea, "regla": "R4.esperado_calculado",
                       "detalle": f"el esperado se calcula con la función probada ({nombres})"}
            if set(nombres.split(", ")) <= an.literal_sobre:
                entrada["regla"] = "nota.r4_con_literal"
                entrada["detalle"] += "; la prueba compara además esa función con un literal (p. ej. idempotencia)"
                notas.append(entrada)
                continue
            if "given" in _decoradores(fn):
                entrada["regla"] = "nota.propiedad"
                entrada["detalle"] += "; es una prueba de propiedades (@given): revisa que no sea tautológica"
                notas.append(entrada)
            else:
                hallazgos.append(entrada)

    for nodo in arbol.body:
        if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef)) and _es_prueba(nodo.name):
            revisar(nodo)
        elif isinstance(nodo, ast.ClassDef):
            for sub in nodo.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and _es_prueba(sub.name):
                    revisar(sub, prefijo=f"{nodo.name}::")
    return hallazgos, notas


def _ficheros(rutas):
    for ruta in rutas:
        if os.path.isdir(ruta):
            for raiz, dirs, nombres in os.walk(ruta):
                dirs[:] = [d for d in dirs if d not in (".git", "venv", ".venv", "node_modules", "__pycache__")]
                for n in sorted(nombres):
                    if n.endswith(".py") and (n.startswith("test") or n.endswith("_test.py") or n == "tests.py"):
                        yield os.path.join(raiz, n)
        else:
            yield ruta


def analizar(rutas, funciones=None):
    todos, notas, errores = [], [], []
    n = 0
    for f in _ficheros(rutas):
        n += 1
        try:
            with open(f, encoding="utf-8") as fh:
                h, no = analizar_fuente(fh.read(), f, funciones)
            todos.extend(h)
            notas.extend(no)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            errores.append({"fichero": f, "error": f"{type(exc).__name__}: {exc}"})
    return {"version": VERSION, "ficheros": n, "hallazgos": todos, "notas": notas, "errores": errores}


# ----------------------------------------------------------------------------------------------------------------

_MALAS = '''
import pytest
from unittest import mock
from tienda import precio_final, categoria


def test_sin_nada():
    precio_final(10, 0)


def test_solo_existe():
    r = precio_final(10, 0)
    assert r is not None


def test_generico():
    with pytest.raises(Exception):
        precio_final(-1, 0)


def test_solo_mock():
    m = mock.Mock()
    m(1)
    m.assert_called_once_with(1)


def test_esperado_calculado():
    esperado = precio_final(100, 10)
    assert precio_final(100, 10) == esperado


def test_dos_lados():
    assert categoria(3) == categoria(3)


class TestUnittest:
    def test_assert_is_not_none(self):
        self.assertIsNotNone(precio_final(1, 0))


def test_constante():
    precio_final(1, 0)
    assert True


def test_tragada():
    try:
        assert precio_final(1, 0) == 2
    except AssertionError:
        pass


def comprueba_vacio(r):
    assert r is not None


def test_ayudante_local_flojo():
    comprueba_vacio(precio_final(1, 0))
'''

_BUENAS = '''
import pytest
from hypothesis import given, strategies as st
from tienda import precio_final, categoria, original_precio


def test_literal():
    assert precio_final(100, 10) == 90.0


def test_raises_concreto():
    with pytest.raises(ValueError, match="negativo"):
        precio_final(-1, 0)


def test_generico_con_match():
    with pytest.raises(Exception, match="negativo"):
        precio_final(-1, 0)


@given(st.integers(0, 90))
def test_diferencial(d):
    assert precio_final(100, d) == original_precio(100, d)


@given(st.integers())
def test_idempotente(x):
    assert categoria(abs(x)) == categoria(abs(x))


def test_delegada(cliente):
    comprobar_respuesta(cliente.get("/"))


class TestCaso:
    def test_unittest(self):
        self.assertEqual(precio_final(10, 0), 10.0)


def verifica_precio(valor, esperado):
    assert valor == esperado


def test_ayudante_local_real():
    verifica_precio(precio_final(50, 0), 50.0)


def test_idempotencia_con_literal():
    assert categoria("ab") == "AB"
    assert categoria(categoria("ab")) == categoria("ab")
'''


def autoprueba() -> int:
    fallos = []
    h, _ = analizar_fuente(_MALAS, "malas.py", None)
    reglas = sorted((x["prueba"], x["regla"]) for x in h)
    esperadas = sorted([
        ("test_sin_nada", "R8.sin_asercion"), ("test_solo_existe", "R8.solo_existencia"),
        ("test_generico", "R8.raises_generico"), ("test_solo_mock", "R8.solo_dobles"),
        ("test_esperado_calculado", "R4.esperado_calculado"), ("test_dos_lados", "R4.esperado_calculado"),
        ("TestUnittest::test_assert_is_not_none", "R8.solo_existencia"),
        ("test_constante", "R8.sin_asercion"), ("test_constante", "R8.asercion_constante"),
        ("test_tragada", "R8.sin_asercion"), ("test_tragada", "R8.asercion_tragada"),
        ("test_ayudante_local_flojo", "R8.solo_existencia"),
    ])
    if reglas != esperadas:
        fallos.append(f"casos malos: esperado {esperadas}\n  obtenido {reglas}")
    h2, notas = analizar_fuente(_BUENAS, "buenas.py", None)
    if h2:
        fallos.append(f"casos buenos dieron hallazgos: {h2}")
    if not any(n["regla"] == "nota.propiedad" for n in notas) or \
            not any(n["regla"] == "aviso.asercion_delegada" for n in notas):
        fallos.append(f"faltan las notas de propiedad y delegada: {notas}")
    # con --funciones, solo cuentan las funciones probadas
    h3, _ = analizar_fuente(_MALAS, "malas.py", {"otra"})
    if any(x["regla"].startswith("R4") for x in h3):
        fallos.append("con --funciones otra no debía salir R4")
    # fichero roto -> errores (código 3)
    with tempfile.TemporaryDirectory() as d:
        roto = os.path.join(d, "test_roto.py")
        with open(roto, "w", encoding="utf-8") as f:
            f.write("def test_x(:\n")
        r = analizar([d])
        if not r["errores"]:
            fallos.append("un fichero con error de sintaxis no se informó")
    for f in fallos:
        print(f"FALLO: {f}")
    print("autoprueba de pruebas_vacias: " + ("BIEN" if not fallos else f"{len(fallos)} fallo(s)"))
    return 0 if not fallos else 1


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    p = argparse.ArgumentParser(description="Detector de pruebas vacías (R8) y de esperados calculados (R4).")
    p.add_argument("rutas", nargs="*")
    p.add_argument("--funciones", default=None, help="nombres de las funciones probadas, separados por comas")
    p.add_argument("--json", default=None, help="escribe el resultado en este fichero")
    p.add_argument("--autoprueba", action="store_true")
    p.add_argument("--version", action="version", version=VERSION)
    a = p.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not a.rutas:
        p.print_usage(sys.stderr)
        return 2
    for r in a.rutas:
        if not os.path.exists(r):
            print(f"no existe: {r}", file=sys.stderr)
            return 2
    funciones = {x.strip() for x in a.funciones.split(",") if x.strip()} if a.funciones else None
    res = analizar(a.rutas, funciones)
    res["orden"] = "python pruebas_vacias.py " + " ".join(argv if argv is not None else sys.argv[1:])
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
    print(f"pruebas_vacias {VERSION}: {res['ficheros']} ficheros, {len(res['hallazgos'])} hallazgos, "
          f"{len(res['notas'])} notas, {len(res['errores'])} errores")
    for h in res["hallazgos"]:
        print(f"  {h['regla']}: {h['fichero']}:{h['linea']} {h['prueba']} — {h['detalle']}")
    for n in res["notas"]:
        print(f"  ({n['regla']}) {n['fichero']}:{n['linea']} {n['prueba']} — {n['detalle']}")
    for e in res["errores"]:
        print(f"  ERROR {e['fichero']}: {e['error']}")
    if res["errores"]:
        return 3
    return 1 if res["hallazgos"] else 0


if __name__ == "__main__":
    sys.exit(main())
