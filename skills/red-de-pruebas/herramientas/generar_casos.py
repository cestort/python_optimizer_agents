"""generar_casos: genera pruebas de caracterización con CrossHair (local, sin modelo) y las valida contra el código
ACTUAL (regla R6; método de Codeflash: el oráculo es lo que hace hoy el código, no lo que alguien cree que debería
hacer).

Para cada objetivo `paquete.modulo:funcion` (o `:Clase.metodo`):
1. `python -m crosshair cover --example_output_format=pytest --per_condition_timeout=N paquete.modulo.funcion`
   (en el proyecto, con su Python; CrossHair tiene que estar instalado en ese Python);
2. junta los casos en un fichero de pruebas, con nombres únicos;
3. valida: cada caso se ejecuta contra el código actual; el que falla se QUITA (no se arregla) y se anota;
   se repite hasta que el fichero entero pasa;
4. comprueba que el fichero analiza con `ast` y no trae pruebas vacías (pruebas_vacias.py).

Las expectativas salen de ejecutar el código actual (CrossHair las escribe así): son literales.
Solo sirve para funciones con parámetros de tipos que CrossHair sepa construir (anotados, o simples).

Uso:
    python generar_casos.py --proyecto COPIA --objetivo paquete.modulo:funcion [--objetivo ...]
        --salida tests_red/test_crosshair.py [--python PY] [--por-condicion 5] [--tope 300]
    python generar_casos.py --autoprueba | --help

Códigos: 0 fichero escrito y en verde; 1 se escribió pero se quitaron casos que fallaban (se listan); 2 uso;
3 algún objetivo sin casos (CrossHair no generó nada o no está instalado); 4 entorno/tiempo.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import _comun  # noqa: E402

VERSION = "1.0.0"


def generar(args) -> dict:
    proyecto = os.path.abspath(args.proyecto)
    entorno = _comun.entorno_pytest(dict(os.environ))
    informe = {"version": VERSION, "objetivos": [], "quitados": [], "errores": [], "ordenes": []}
    importaciones: list[str] = []
    funciones: list[str] = []
    for objetivo in args.objetivo:
        modulo, ruta = _comun.separar_objetivo(objetivo)
        orden = [args.python, "-m", "crosshair", "cover", "--example_output_format=pytest",
                 f"--per_condition_timeout={args.por_condicion}", f"{modulo}.{ruta}"]
        cod, out, seg = _comun.ejecutar(orden, proyecto, entorno, args.tope, progreso=f"crosshair {objetivo}")
        informe["ordenes"].append({"orden": " ".join(orden), "codigo": cod, "segundos": round(seg, 1)})
        if cod is None:
            informe["objetivos"].append({"objetivo": objetivo, "casos": 0, "estado": "tiempo agotado"})
            continue
        try:
            arbol = ast.parse(out)
        except SyntaxError:
            informe["objetivos"].append({"objetivo": objetivo, "casos": 0,
                                         "estado": f"salida no analizable (código {cod}): {out[-300:]}"})
            continue
        n = 0
        base = (modulo + "_" + ruta).replace(".", "_")
        for nodo in arbol.body:
            if isinstance(nodo, (ast.Import, ast.ImportFrom)):
                texto = ast.unparse(nodo)
                if texto not in importaciones:
                    importaciones.append(texto)
            elif isinstance(nodo, ast.FunctionDef) and nodo.name.startswith("test"):
                n += 1
                nodo.name = f"test_ch_{base}_{n}"
                nodo.body.insert(0, ast.Expr(ast.Constant(
                    f"CrossHair, validado contra el código actual: falla si {objetivo} cambia su salida "
                    f"(o su excepción) para esta entrada.")))
                funciones.append(ast.unparse(ast.fix_missing_locations(nodo)))
        informe["objetivos"].append({"objetivo": objetivo, "casos": n,
                                     "estado": "con casos" if n else "CrossHair no generó casos"})
    destino = os.path.join(proyecto, args.salida)
    if not funciones:
        informe["codigo"] = 3
        return informe
    os.makedirs(os.path.dirname(destino), exist_ok=True)

    def escribir(funcs):
        with open(destino, "w", encoding="utf-8", newline="\n") as f:
            f.write('"""Casos generados por generar_casos.py (CrossHair) y validados contra el código actual."""\n')
            f.write("\n".join(importaciones) + "\n\n\n" + "\n\n\n".join(funcs) + "\n")

    escribir(funciones)
    # validación contra el código actual
    for vuelta in range(3):
        junit = os.path.join(tempfile.mkdtemp(prefix="gc_"), "j.xml")
        orden = _comun.orden_pytest(args.python, ["-q", "-p", "no:randomly", "-p", "no:cacheprovider", "-p",
                                                  "red_cortada", "--junitxml=" + junit,
                                                  os.path.relpath(destino, proyecto)], args.lib)
        cod, out, seg = _comun.ejecutar(orden, proyecto, entorno, args.tope, progreso="validar contra el código actual")
        informe["ordenes"].append({"orden": " ".join(orden), "codigo": cod, "segundos": round(seg, 1)})
        if cod == 0:
            break
        malos = set()
        if os.path.exists(junit):
            for caso in ET.parse(junit).getroot().iter("testcase"):
                if any(h.tag in ("failure", "error") for h in caso):
                    malos.add(caso.get("name"))
        shutil.rmtree(os.path.dirname(junit), ignore_errors=True)
        if not malos:
            informe["errores"].append(f"la validación salió {cod} sin casos en rojo identificables")
            informe["codigo"] = 4
            return informe
        informe["quitados"].extend(sorted(malos))
        funciones = [f for f in funciones if ast.parse(f).body[0].name not in malos]
        if not funciones:
            os.remove(destino)
            informe["codigo"] = 3
            return informe
        escribir(funciones)
    else:
        informe["errores"].append("tras 3 vueltas el fichero sigue sin pasar")
        informe["codigo"] = 4
        return informe
    informe["fichero"] = os.path.relpath(destino, proyecto).replace("\\", "/")
    informe["casos_finales"] = len(funciones)
    sin = [o for o in informe["objetivos"] if not o["casos"]]
    informe["codigo"] = 3 if sin else (1 if informe["quitados"] else 0)
    return informe


def autoprueba() -> int:
    fallos = []
    try:
        import crosshair  # noqa: F401
    except ImportError:
        print("autoprueba de generar_casos: CrossHair no está instalado en este Python")
        return 4
    raiz = tempfile.mkdtemp(prefix="gc_auto_")
    try:
        with open(os.path.join(raiz, "mod_gc.py"), "w", encoding="utf-8") as f:
            f.write("def signo(x: int) -> str:\n    if x < 0:\n        return 'neg'\n    if x == 0:\n"
                    "        return 'cero'\n    return 'pos'\n\n\ndef sin_tipos(x):\n    return x\n")
        ns = argparse.Namespace(proyecto=raiz, objetivo=["mod_gc:signo"], salida="tests_red/test_gc.py",
                                python=sys.executable, lib=[], por_condicion=3, tope=300)
        r = generar(ns)
        if r.get("codigo") != 0 or r.get("casos_finales", 0) < 3:
            fallos.append(f"signo: se esperaban >=3 casos en verde: {json.dumps(r, ensure_ascii=False)[:1200]}")
        else:
            texto = open(os.path.join(raiz, "tests_red", "test_gc.py"), encoding="utf-8").read()
            for esperado in ("'neg'", "'cero'", "'pos'"):
                if esperado not in texto:
                    fallos.append(f"falta el caso {esperado}")
        # debe fallar: objetivo inexistente -> 3 (sin casos), nunca 0
        ns2 = argparse.Namespace(proyecto=raiz, objetivo=["mod_gc:no_existe"], salida="tests_red/test_gc2.py",
                                 python=sys.executable, lib=[], por_condicion=3, tope=300)
        r2 = generar(ns2)
        if r2.get("codigo") != 3:
            fallos.append(f"objetivo inexistente: se esperaba 3 y salió {r2.get('codigo')}")
    finally:
        shutil.rmtree(raiz, ignore_errors=True)
    for f in fallos:
        print("FALLO:", f)
    print("autoprueba de generar_casos: " + ("BIEN" if not fallos else f"{len(fallos)} fallo(s)"))
    return 0 if not fallos else 1


def main(argv=None) -> int:
    _comun.utf8()
    p = argparse.ArgumentParser(description="Casos de caracterización con CrossHair, validados contra el código actual.")
    p.add_argument("--proyecto")
    p.add_argument("--objetivo", action="append", default=[])
    p.add_argument("--salida", default="tests_red/test_crosshair.py")
    p.add_argument("--python", default=sys.executable)
    p.add_argument("--lib", action="append", default=[])
    p.add_argument("--por-condicion", type=int, default=5)
    p.add_argument("--tope", type=float, default=300)
    p.add_argument("--json", default=None)
    p.add_argument("--autoprueba", action="store_true")
    p.add_argument("--version", action="version", version=VERSION)
    a = p.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not a.proyecto or not a.objetivo:
        p.print_usage(sys.stderr)
        return 2
    r = generar(a)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=2)
    for o in r["objetivos"]:
        print(f"{o['objetivo']}: {o['casos']} casos ({o['estado']})")
    if r["quitados"]:
        print("quitados por fallar contra el código actual:", ", ".join(r["quitados"]))
    for e in r["errores"]:
        print("ERROR:", e)
    if r.get("fichero"):
        print(f"fichero: {r['fichero']} ({r['casos_finales']} casos en verde)")
    return r.get("codigo", 4)


if __name__ == "__main__":
    sys.exit(main())
