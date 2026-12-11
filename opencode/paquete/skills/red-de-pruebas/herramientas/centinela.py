"""centinela: siembra un fallo pequeño en una COPIA del proyecto y comprueba que alguna prueba cae.

Para cada objetivo (`paquete.modulo:funcion` o `paquete.modulo:Clase.metodo`):
1. copia el proyecto (`--raiz`) a una carpeta aparte, sin .git, venv ni cachés (nunca toca el original);
2. comprueba que en la copia el módulo se importa DESDE la copia y que las pruebas elegidas pasan sin fallo
   sembrado (si no pasan, el centinela no vale: código 3);
3. siembra, uno cada vez, hasta `--maximo` fallos pequeños dentro de la función (por orden de preferencia:
   comparación `<`→`<=`, `>`→`>=`, `==`→`!=`..., condición negada, `return` → `return None`, constante n → n+1,
   `+`→`-`, `and`→`or`) y vuelve a pasar las pruebas;
4. «cazado» si alguna prueba cae (pytest sale con 1); «NO cazado» si todas siguen pasando: la red no protege ese
   código. Si la copia deja de importar (error de colección), cuenta como cazado y se dice.

Uso:
    python centinela.py --raiz PROYECTO --objetivo mod:func [--objetivo ...] [--pruebas tests/x.py ...]
        [--python PY_DEL_PROYECTO] [--lib CARPETA] [--entorno entorno.sh] [--pytest-extra "-p no:django"]
        [--maximo 3] [--tope 600] [--json salida.json] [--trabajo CARPETA]
    python centinela.py --autoprueba | --help

`--raiz` es la carpeta desde la que se importan los módulos (la que tendría el cwd al pasar pytest).
Las pruebas se ejecutan con `-x -q -p no:randomly -p no:cacheprovider -p red_cortada` (red cortada).

Un fallo sembrado que hace que las pruebas se cuelguen (agotan --tope) cuenta como «cazado (tiempo agotado)»: la
línea base sí terminó a tiempo, así que el cuelgue lo ha provocado el fallo.

Códigos: 0 todos los fallos sembrados cazados; 1 alguno NO cazado; 2 uso incorrecto; 3 algo sin medir (no se
encontró la función, no admite ninguna mutación, las pruebas no pasan sin fallo o no se recogió ninguna);
4 entorno (la copia no se importa desde la copia, tiempo agotado).
"""
from __future__ import annotations

import argparse
import ast
import copy
import json
import os
import shlex
import shutil
import sys
import tempfile
import time

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import _comun  # noqa: E402

VERSION = "1.0.0"

CAMBIO_COMPARACION = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq,
                      ast.NotEq: ast.Eq, ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
CAMBIO_BINARIO = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult, ast.FloorDiv: ast.Mult,
                  ast.Mod: ast.FloorDiv}
PREFERENCIA = ["comparacion", "condicion", "retorno", "constante", "binario", "booleano"]
TIPOS_SEMBRABLES = ("comparación < <= > >= == != in is cambiada, condición de if/while negada, return x -> return "
                    "None, constante numérica +1, aritmética + - * / // % cambiada, and/or cambiado")


# ----------------------------------------------------------------------------------------------------------------
# Mutaciones
# ----------------------------------------------------------------------------------------------------------------

def candidatas(funcion: ast.AST) -> list[tuple[str, int, int]]:
    """Lista de (tipo, índice del nodo en ast.walk, línea) aplicables dentro de la función."""
    salida = []
    for i, n in enumerate(ast.walk(funcion)):
        if n is funcion:
            continue
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        linea = getattr(n, "lineno", 0)
        if isinstance(n, ast.Compare) and type(n.ops[0]) in CAMBIO_COMPARACION:
            salida.append(("comparacion", i, linea))
        elif isinstance(n, (ast.If, ast.While, ast.IfExp)):
            salida.append(("condicion", i, linea))
        elif isinstance(n, ast.Return) and n.value is not None and not (
                isinstance(n.value, ast.Constant) and n.value.value is None):
            salida.append(("retorno", i, linea))
        elif isinstance(n, ast.Constant) and type(n.value) in (int, float) and not isinstance(n.value, bool):
            salida.append(("constante", i, linea))
        elif isinstance(n, ast.BinOp) and type(n.op) in CAMBIO_BINARIO:
            salida.append(("binario", i, linea))
        elif isinstance(n, ast.BoolOp):
            salida.append(("booleano", i, linea))
    return salida


def _es_docstring(funcion, nodo) -> bool:
    cuerpo = getattr(funcion, "body", [])
    return bool(cuerpo) and isinstance(cuerpo[0], ast.Expr) and cuerpo[0].value is nodo


def elegir(cands: list, maximo: int) -> list:
    """Reparte: primero la mejor de cada tipo, por orden de preferencia; luego el resto por línea."""
    por_tipo = {t: [c for c in cands if c[0] == t] for t in PREFERENCIA}
    elegidas = []
    while len(elegidas) < maximo and any(por_tipo.values()):
        for t in PREFERENCIA:
            if por_tipo[t] and len(elegidas) < maximo:
                elegidas.append(por_tipo[t].pop(0))
    return elegidas


def aplicar(funcion: ast.AST, indice: int, tipo: str):
    """Devuelve (función mutada, antes, después) con el nodo `indice` (orden de ast.walk) cambiado."""
    nueva = copy.deepcopy(funcion)
    nodo = list(ast.walk(nueva))[indice]
    if tipo == "comparacion":
        antes = ast.unparse(nodo)
        nodo.ops[0] = CAMBIO_COMPARACION[type(nodo.ops[0])]()
        return nueva, antes, ast.unparse(nodo)
    if tipo == "condicion":
        antes = ast.unparse(nodo.test)
        nodo.test = ast.UnaryOp(op=ast.Not(), operand=nodo.test)
        return nueva, antes, ast.unparse(nodo.test)
    if tipo == "retorno":
        antes = ast.unparse(nodo)
        nodo.value = ast.Constant(value=None)
        return nueva, antes, "return None"
    if tipo == "constante":
        antes = repr(nodo.value)
        nodo.value = nodo.value + 1
        return nueva, antes, repr(nodo.value)
    if tipo == "binario":
        antes = ast.unparse(nodo)
        nodo.op = CAMBIO_BINARIO[type(nodo.op)]()
        return nueva, antes, ast.unparse(nodo)
    if tipo == "booleano":
        antes = ast.unparse(nodo)
        nodo.op = ast.Or() if isinstance(nodo.op, ast.And) else ast.And()
        return nueva, antes, ast.unparse(nodo)
    raise ValueError(tipo)


def fuente_mutada(fuente: str, funcion: ast.AST, mutada: ast.AST) -> str:
    lineas = fuente.splitlines(keepends=True)
    inicio = min([funcion.lineno] + [d.lineno for d in funcion.decorator_list]) - 1
    fin = funcion.end_lineno
    sangria = " " * funcion.col_offset
    ast.fix_missing_locations(mutada)
    texto = ast.unparse(mutada)
    nuevo = "".join(sangria + l if l.strip() else l for l in texto.splitlines(keepends=True))
    if not nuevo.endswith("\n"):
        nuevo += "\n"
    return "".join(lineas[:inicio]) + nuevo + "".join(lineas[fin:])


# ----------------------------------------------------------------------------------------------------------------
# Ejecución
# ----------------------------------------------------------------------------------------------------------------

def correr(args, copia: str, entorno: dict, etiqueta: str, tope: float, registro: str):
    pyargs = ["-x", "-q", "-p", "no:randomly", "-p", "no:cacheprovider", "-p", "red_cortada"]
    if args.puertos_locales is not None:         # vacía = ninguno, nunca «todos»
        pyargs += ["--red-puertos-locales=" + args.puertos_locales]
    pyargs += shlex.split(args.pytest_extra or "") + list(args.pruebas)
    orden = _comun.orden_pytest(args.python, pyargs, args.lib)
    codigo, salida, seg = _comun.ejecutar(orden, copia, entorno, tope, salida=registro, progreso=etiqueta)
    return codigo, salida, seg, orden


def procesar(args) -> dict:
    inicio_total = time.monotonic()
    raiz = os.path.abspath(args.raiz)
    trabajo = os.path.abspath(args.trabajo or tempfile.mkdtemp(prefix="centinela_"))
    os.makedirs(trabajo, exist_ok=True)
    copia = os.path.join(trabajo, "copia")
    informe = {"version": VERSION, "raiz": raiz, "copia": copia, "objetivos": [], "errores": [],
               "orden_base": None, "python": args.python}
    base_entorno = dict(os.environ)
    if args.entorno:
        base_entorno.update(_comun.leer_entorno(args.entorno))
    entorno = _comun.entorno_pytest(base_entorno)
    if os.path.exists(copia):
        _comun.borrar_copia(copia, trabajo)
    try:
        _comun.copiar_proyecto(raiz, copia, set(args.excluir or []))
    except (ValueError, OSError) as exc:
        informe["errores"].append(f"no se pudo copiar el proyecto: {exc}")
        informe["codigo"] = 4
        return informe

    # 1) el módulo se importa desde la copia
    for objetivo in args.objetivo:
        modulo, _ = _comun.separar_objetivo(objetivo)
        cod, out, _ = _comun.ejecutar(
            [args.python, "-c", f"import importlib.util,sys; sys.path.insert(0,'.'); "
                                f"s=importlib.util.find_spec('{modulo}'); print(s.origin if s else '')"],
            copia, entorno, 120)
        origen = (out.strip().splitlines() or [""])[-1]
        if not origen or os.path.commonpath([os.path.abspath(origen), copia]) != copia:
            informe["errores"].append(f"{modulo} no se importa desde la copia (origen: {origen or 'no encontrado'})")
    if informe["errores"]:
        informe["codigo"] = 4
        return informe

    # 2) línea base en la copia
    cod, out, seg, orden = correr(args, copia, entorno, "centinela: pruebas sin fallo sembrado", args.tope,
                                  os.path.join(trabajo, "base.log"))
    informe["orden_base"] = " ".join(shlex.quote(x) for x in orden) + f"   (cwd={copia})"
    informe["base"] = {"codigo_pytest": cod, "segundos": round(seg, 1)}
    if cod is None:
        informe["errores"].append("la línea base agotó el tiempo")
        informe["codigo"] = 4
        return informe
    if cod != 0:
        informe["errores"].append(f"sin fallo sembrado las pruebas no pasan (pytest salió {cod}); ver base.log")
        informe["codigo"] = 3
        return informe

    # 3) fallos sembrados
    codigo = 0
    for objetivo in args.objetivo:
        modulo, ruta = _comun.separar_objetivo(objetivo)
        fichero = _comun.fichero_de_modulo(copia, modulo)
        res = {"objetivo": objetivo, "fichero": None, "fallos": [], "estado": None}
        informe["objetivos"].append(res)
        if fichero is None:
            res["estado"] = "sin medir: no se encontró el fichero del módulo"
            codigo = max(codigo, 3)
            continue
        res["fichero"] = os.path.relpath(fichero, copia).replace("\\", "/")
        with open(fichero, encoding="utf-8") as f:
            fuente = f.read()
        arbol = ast.parse(fuente)
        funcion = _comun.buscar_definicion(arbol, ruta)
        if funcion is None:
            res["estado"] = "sin medir: no se encontró la función en el fichero"
            codigo = max(codigo, 3)
            continue
        cands = [c for c in candidatas(funcion)
                 if not (c[0] == "constante" and _es_docstring(funcion, list(ast.walk(funcion))[c[1]]))]
        elegidas = elegir(cands, args.maximo)
        if not elegidas:
            # propiedad del código (p. ej. un __init__ que solo hace self.x = []), no un fallo de medida
            res["estado"] = ("sin fallos sembrables (centinela): ninguno de los fallos que sabe sembrar se aplica "
                             "a esta función (" + TIPOS_SEMBRABLES + "); puede haber otros fallos posibles que el "
                             "centinela no siembra")
            continue
        for n, (tipo, indice, linea) in enumerate(elegidas, 1):
            mutada, antes, despues = aplicar(funcion, indice, tipo)
            nueva = fuente_mutada(fuente, funcion, mutada)
            try:
                compile(nueva, fichero, "exec")
            except SyntaxError as exc:
                res["fallos"].append({"tipo": tipo, "linea": linea, "antes": antes, "despues": despues,
                                      "resultado": f"sin medir: la mutación no compila ({exc})"})
                codigo = max(codigo, 3)
                continue
            try:
                with open(fichero, "w", encoding="utf-8", newline="") as f:
                    f.write(nueva)
                etiqueta = f"centinela {objetivo} #{n}: línea {linea}: {antes} -> {despues}"
                cod, out, seg, _ = correr(args, copia, entorno, etiqueta, args.tope,
                                          os.path.join(trabajo, f"{modulo}__{ruta}__{n}.log"))
            finally:
                with open(fichero, "w", encoding="utf-8", newline="") as f:
                    f.write(fuente)
            # códigos ya traducidos por lanzar_pytest.py (0/1/2/3/4)
            if cod is None:
                # la línea base pasó en tiempo: si el fallo sembrado cuelga las pruebas, se ha notado (como hace
                # cosmic-ray, que lo cuenta entre los muertos). Se informa aparte.
                resultado = "cazado (tiempo agotado)"
            elif cod == 1:
                resultado = "cazado"
            elif cod == 4:
                resultado = "cazado (la copia no se pudo recoger o importar)"
            elif cod == 3:
                resultado = "sin medir: pytest no recogió ninguna prueba"
                codigo = max(codigo, 3)
            elif cod == 2:
                resultado = "sin medir: uso incorrecto de pytest"
                codigo = max(codigo, 3)
            else:
                resultado = "NO cazado"
                codigo = max(codigo, 1) if codigo < 3 else codigo
            res["fallos"].append({"tipo": tipo, "linea": linea, "antes": antes, "despues": despues,
                                  "resultado": resultado, "segundos": round(seg, 1)})
        cazados = sum(1 for f in res["fallos"] if f["resultado"].startswith("cazado"))
        res["estado"] = f"{cazados}/{len(res['fallos'])} cazados"
    informe["codigo"] = codigo
    informe["segundos"] = round(time.monotonic() - inicio_total, 1)
    if not args.conservar:
        _comun.borrar_copia(copia, trabajo)
    return informe


# ----------------------------------------------------------------------------------------------------------------
# Autoprueba
# ----------------------------------------------------------------------------------------------------------------

_MOD = '''
def clasifica(x):
    """Docstring con un 7 que no se muta."""
    if x < 10:
        return "bajo"
    return "alto"


def sin_proteger(x):
    if x > 3:
        return x * 2
    return x
'''

_PRUEBAS = '''
from modulo_c import clasifica, sin_proteger


def test_bajo():
    assert clasifica(9) == "bajo"


def test_frontera():
    assert clasifica(10) == "alto"


def test_debil():
    sin_proteger(5)
'''


def autoprueba() -> int:
    fallos = []
    raiz = tempfile.mkdtemp(prefix="centinela_auto_")
    trabajo = tempfile.mkdtemp(prefix="centinela_auto_trabajo_")
    try:
        proyecto = os.path.join(raiz, "proyecto")
        os.makedirs(proyecto)
        with open(os.path.join(proyecto, "modulo_c.py"), "w", encoding="utf-8") as f:
            f.write(_MOD)
        with open(os.path.join(proyecto, "test_c.py"), "w", encoding="utf-8") as f:
            f.write(_PRUEBAS)
        original = open(os.path.join(proyecto, "modulo_c.py"), encoding="utf-8").read()

        def ns(objetivos, maximo=3):
            return argparse.Namespace(raiz=proyecto, objetivo=objetivos, pruebas=["test_c.py"],
                                      python=sys.executable, lib=[], entorno=None, pytest_extra="",
                                      maximo=maximo, tope=300, trabajo=os.path.join(trabajo, str(len(objetivos))),
                                      excluir=[], puertos_locales=None, conservar=False)

        # debe pasar: clasifica está bien protegida (frontera 10 probada)
        r = procesar(ns(["modulo_c:clasifica"]))
        if r.get("codigo") != 0:
            fallos.append(f"clasifica: se esperaba 0 y salió {r.get('codigo')}: {json.dumps(r, ensure_ascii=False)[:1500]}")
        # debe fallar: sin_proteger no la protege nada
        r2 = procesar(ns(["modulo_c:sin_proteger"], maximo=2))
        if r2.get("codigo") != 1:
            fallos.append(f"sin_proteger: se esperaba 1 y salió {r2.get('codigo')}")
        # función que no existe -> 3
        r3 = procesar(ns(["modulo_c:no_existe"]))
        if r3.get("codigo") != 3:
            fallos.append(f"objetivo inexistente: se esperaba 3 y salió {r3.get('codigo')}")
        if open(os.path.join(proyecto, "modulo_c.py"), encoding="utf-8").read() != original:
            fallos.append("¡el proyecto original cambió!")
        # la mutación de comparación debe ser la primera y ser < -> <=
        arbol = ast.parse(_MOD)
        fn = _comun.buscar_definicion(arbol, "clasifica")
        el = elegir(candidatas(fn), 1)
        _, antes, despues = aplicar(fn, el[0][1], el[0][0])
        if (antes, despues) != ("x < 10", "x <= 10"):
            fallos.append(f"primera mutación inesperada: {antes} -> {despues}")
    finally:
        shutil.rmtree(raiz, ignore_errors=True)
        shutil.rmtree(trabajo, ignore_errors=True)
    for f in fallos:
        print("FALLO:", f)
    print("autoprueba de centinela: " + ("BIEN" if not fallos else f"{len(fallos)} fallo(s)"))
    return 0 if not fallos else 1


def main(argv=None) -> int:
    _comun.utf8()
    p = argparse.ArgumentParser(description="Centinela: un fallo sembrado debe hacer caer alguna prueba.")
    p.add_argument("--raiz")
    p.add_argument("--objetivo", action="append", default=[])
    p.add_argument("--pruebas", action="append", default=[], help="rutas o nodeids de pytest (repetible)")
    p.add_argument("--python", default=sys.executable)
    p.add_argument("--lib", action="append", default=[])
    p.add_argument("--entorno", default=None)
    p.add_argument("--pytest-extra", default="")
    p.add_argument("--puertos-locales", default=None)
    p.add_argument("--maximo", type=int, default=3)
    p.add_argument("--tope", type=float, default=600)
    p.add_argument("--trabajo", default=None)
    p.add_argument("--excluir", action="append", default=[])
    p.add_argument("--conservar", action="store_true", help="no borrar la copia al terminar")
    p.add_argument("--json", default=None)
    p.add_argument("--autoprueba", action="store_true")
    p.add_argument("--version", action="version", version=VERSION)
    a = p.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not a.raiz or not a.objetivo:
        p.print_usage(sys.stderr)
        return 2
    try:
        for o in a.objetivo:
            _comun.separar_objetivo(o)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    r = procesar(a)
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=2)
    for o in r["objetivos"]:
        print(f"{o['objetivo']}: {o['estado']}")
        for fa in o["fallos"]:
            print(f"   línea {fa['linea']}: {fa['antes']}  ->  {fa['despues']}: {fa['resultado']}")
    for e in r["errores"]:
        print("ERROR:", e)
    return r.get("codigo", 4)


if __name__ == "__main__":
    sys.exit(main())
