"""mutacion: envoltorio de cosmic-ray limitado a los ficheros (y, si se piden, a las funciones) dados.

cosmic-ray cambia los ficheros EN SU SITIO mientras prueba cada mutante, así que todo se hace en una COPIA del
proyecto (`--raiz` se copia a `--trabajo/copia`, sin .git ni venv). En Windows se usa cosmic-ray, no mutmut
(mutmut 3 necesita fork).

Pasos:
1. copia el proyecto y comprueba que las pruebas elegidas pasan en la copia sin mutantes (si no, código 4);
2. `cosmic-ray init` con los ficheros dados (`--fichero ruta/relativa.py`, repetible);
3. si se dan `--objetivo mod:func`, los mutantes fuera de las líneas de esas funciones se marcan como saltados
   (con la API de cosmic-ray, como hace su filtro de líneas);
4. `cosmic-ray exec` con un tope total (`--tope`); lo que quede pendiente al agotarse sale como «sin medir»;
5. lee la sesión y lista cada mutante que SOBREVIVE (las pruebas siguen pasando): «no protegido».

Uso:
    python mutacion.py --raiz PROYECTO --fichero paquete/modulo.py [--objetivo paquete.modulo:funcion]
        [--pruebas tests/test_x.py] [--python PY_DEL_PROYECTO] [--lib CARPETA] [--entorno entorno.sh]
        [--tope-mutante 60] [--tope 1800] [--json salida.json] [--trabajo CARPETA]
    python mutacion.py --autoprueba | --help

Códigos: 0 ningún superviviente y todo medido; 1 hay supervivientes; 2 uso incorrecto; 3 quedó algo sin medir
(pendientes por tiempo, mutantes «incompetentes») y manda sobre el 1; 4 entorno (cosmic-ray no está, las pruebas
no pasan sin mutantes, la copia falla).
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import _comun  # noqa: E402

VERSION = "1.0.0"


def _barra(p: str) -> str:
    return p.replace("\\", "/")


def lineas_de_objetivos(copia: str, objetivos: list[str]) -> dict[str, list[tuple[int, int]]]:
    rangos: dict[str, list[tuple[int, int]]] = {}
    for objetivo in objetivos:
        modulo, ruta = _comun.separar_objetivo(objetivo)
        fichero = _comun.fichero_de_modulo(copia, modulo)
        if not fichero:
            raise ValueError(f"no se encontró el módulo de {objetivo}")
        with open(fichero, encoding="utf-8") as f:
            arbol = ast.parse(f.read())
        nodo = _comun.buscar_definicion(arbol, ruta)
        if nodo is None:
            raise ValueError(f"no se encontró {ruta} en {fichero}")
        inicio = min([nodo.lineno] + [d.lineno for d in nodo.decorator_list])
        rangos.setdefault(_barra(os.path.relpath(fichero, copia)), []).append((inicio, nodo.end_lineno))
    return rangos


def tramos_de_anotaciones(copia: str, ficheros: list[str]) -> dict[str, list[tuple[tuple[int, int], tuple[int, int]]]]:
    """Tramos (inicio, fin) de las anotaciones de tipo de cada fichero. Una anotación no se evalúa al ejecutar
    (PEP 563/649) o no cambia el comportamiento: sus mutantes (`str | None` -> `str + None`) sobreviven siempre y
    solo meten ruido. Se marcan como saltados y se cuentan aparte."""
    tramos: dict = {}
    for f in ficheros:
        with open(os.path.join(copia, f), encoding="utf-8") as fh:
            arbol = ast.parse(fh.read())
        lista = []
        for n in ast.walk(arbol):
            anotaciones = []
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.returns is not None:
                anotaciones.append(n.returns)
            elif isinstance(n, ast.arg) and n.annotation is not None:
                anotaciones.append(n.annotation)
            elif isinstance(n, ast.AnnAssign):
                anotaciones.append(n.annotation)
            for a in anotaciones:
                lista.append(((a.lineno, a.col_offset), (a.end_lineno, a.end_col_offset)))
        tramos[_barra(f)] = lista
    return tramos


def barrer_procesos(marca: str) -> int:
    """Cierra los procesos que hayan quedado vivos con `marca` en su línea de órdenes (tope por mutante en Windows:
    cosmic-ray solo mata al hijo directo, y el python.exe de un venv es un lanzador)."""
    if os.name != "nt":
        return 0
    orden = ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*" + marca.replace("'", "''") +
             "*' -and $_.ProcessId -ne " + str(os.getpid()) + " } | ForEach-Object { Stop-Process -Id "
             "$_.ProcessId -Force -ErrorAction SilentlyContinue; $_.ProcessId }"]
    r = subprocess.run(orden, capture_output=True, text=True, timeout=120)
    return len([x for x in r.stdout.split() if x.strip().isdigit()])


def procesar(args) -> dict:
    inicio_total = time.monotonic()
    informe = {"version": VERSION, "version_cosmic_ray": _comun.version_de("cosmic-ray"), "ficheros": args.fichero,
               "objetivos": args.objetivo, "supervivientes": [], "errores": [], "cuentas": {}}
    try:
        from cosmic_ray.work_db import WorkDB, use_db
        from cosmic_ray.work_item import TestOutcome, WorkerOutcome, WorkResult
    except ImportError as exc:
        informe["errores"].append(f"cosmic-ray no está instalado en este Python: {exc}")
        informe["codigo"] = 4
        return informe
    raiz = os.path.abspath(args.raiz)
    trabajo = os.path.abspath(args.trabajo or tempfile.mkdtemp(prefix="mutacion_"))
    os.makedirs(trabajo, exist_ok=True)
    copia = os.path.join(trabajo, "copia")
    if os.path.exists(copia):
        _comun.borrar_copia(copia, trabajo)
    try:
        _comun.copiar_proyecto(raiz, copia, set(args.excluir or []))
    except (ValueError, OSError) as exc:
        informe["errores"].append(f"no se pudo copiar el proyecto: {exc}")
        informe["codigo"] = 4
        return informe
    informe["copia"] = copia
    base = dict(os.environ)
    if args.entorno:
        base.update(_comun.leer_entorno(args.entorno))
    entorno = _comun.entorno_pytest(base)
    for f in args.fichero:
        if not os.path.isfile(os.path.join(copia, f)):
            informe["errores"].append(f"no existe en la copia: {f}")
    if informe["errores"]:
        informe["codigo"] = 2
        return informe

    pyargs = ["-x", "-q", "-p", "no:randomly", "-p", "no:cacheprovider", "-p", "red_cortada"]
    if args.puertos_locales is not None:         # vacía = ninguno, nunca «todos»
        pyargs += ["--red-puertos-locales=" + args.puertos_locales]
    pyargs += shlex.split(args.pytest_extra or "") + list(args.pruebas)
    orden = [_barra(x) for x in _comun.orden_pytest(args.python, pyargs, args.lib)]
    orden_texto = " ".join(shlex.quote(x) for x in orden)
    informe["orden_pruebas"] = orden_texto + f"   (cwd={copia})"

    # 1) línea base
    cod, _, seg = _comun.ejecutar(orden, copia, entorno, args.tope_mutante * 5,
                                  salida=os.path.join(trabajo, "base.log"), progreso="mutación: línea base")
    informe["base"] = {"codigo_pytest": cod, "segundos": round(seg, 1)}
    if cod != 0:
        informe["errores"].append(f"sin mutantes las pruebas no pasan (pytest salió {cod}); ver base.log")
        informe["codigo"] = 4
        return informe

    # 2) configuración y sesión
    conf = os.path.join(trabajo, "cosmic_ray.toml")
    sesion = os.path.join(trabajo, "sesion.sqlite")
    if os.path.exists(sesion):
        os.remove(sesion)
    rutas = ", ".join(json.dumps(_barra(f)) for f in args.fichero)
    with open(conf, "w", encoding="utf-8") as f:
        f.write("[cosmic-ray]\n")
        f.write(f"module-path = [{rutas}]\n")
        f.write(f"timeout = {float(args.tope_mutante)}\n")
        f.write("excluded-modules = []\n")
        f.write(f"test-command = {json.dumps(orden_texto)}\n\n")
        f.write("[cosmic-ray.distributor]\nname = \"local\"\n")
    cr = [sys.executable, "-m", "cosmic_ray.cli"]
    cod, out, _ = _comun.ejecutar(cr + ["init", conf, sesion], copia, entorno, 600, progreso="cosmic-ray init")
    if cod != 0:
        informe["errores"].append(f"cosmic-ray init falló: {out[-1500:]}")
        informe["codigo"] = 4
        return informe

    # 3) limitar a las funciones
    rangos = None
    if args.objetivo:
        try:
            rangos = lineas_de_objetivos(copia, args.objetivo)
        except ValueError as exc:
            informe["errores"].append(str(exc))
            informe["codigo"] = 3
            return informe
    anotaciones = tramos_de_anotaciones(copia, args.fichero)
    with use_db(sesion, WorkDB.Mode.open) as db:
        total = 0
        saltados = []
        en_anotacion = 0
        for item in db.work_items:
            total += 1
            dentro = rangos is None
            for m in item.mutations:
                for (a, b) in (rangos or {}).get(_barra(str(m.module_path)), []):
                    if a <= m.start_pos[0] <= b:
                        dentro = True
            if not dentro:
                saltados.append(item.job_id)
                continue
            pos = tuple(item.mutations[0].start_pos)
            if any(ini <= pos < fin for ini, fin in anotaciones.get(_barra(str(item.mutations[0].module_path)), [])):
                saltados.append(item.job_id)
                en_anotacion += 1
        if saltados:
            db.set_multiple_results(saltados, WorkResult(worker_outcome=WorkerOutcome.SKIPPED))
    informe["cuentas"]["mutantes_totales_fichero"] = total
    informe["cuentas"]["fuera_de_las_funciones"] = len(saltados) - en_anotacion
    informe["cuentas"]["en_anotaciones_de_tipo"] = en_anotacion

    # 4) ejecutar con tope total
    tope_restante = max(60.0, args.tope - (time.monotonic() - inicio_total))
    cod, out, seg = _comun.ejecutar(cr + ["exec", conf, sesion], copia, entorno, tope_restante,
                                    salida=os.path.join(trabajo, "exec.log"), progreso="cosmic-ray exec")
    informe["exec"] = {"codigo": cod, "segundos": round(seg, 1), "tope": round(tope_restante)}
    vivos = barrer_procesos(copia)
    if vivos:
        informe["errores"].append(f"quedaron {vivos} procesos vivos de mutantes con tope agotado; se cerraron")

    # 5) leer resultados
    with use_db(sesion, WorkDB.Mode.open) as db:
        cuentas = {"muertos": 0, "supervivientes": 0, "incompetentes": 0, "tope_agotado": 0, "pendientes": 0,
                   "saltados": 0}
        for item, res in db.completed_work_items:
            if res.worker_outcome == WorkerOutcome.SKIPPED:
                cuentas["saltados"] += 1
                continue
            if res.worker_outcome != WorkerOutcome.NORMAL:
                cuentas["incompetentes"] += 1
                continue
            if res.test_outcome == TestOutcome.SURVIVED:
                cuentas["supervivientes"] += 1
                m = item.mutations[0]
                informe["supervivientes"].append({
                    "fichero": _barra(str(m.module_path)), "linea": m.start_pos[0], "operador": m.operator_name,
                    "ocurrencia": m.occurrence, "diff": (res.diff or "")[:2000]})
            elif res.test_outcome == TestOutcome.INCOMPETENT:
                cuentas["incompetentes"] += 1
            else:
                if (res.output or "").strip() == "timeout":
                    cuentas["tope_agotado"] += 1
                cuentas["muertos"] += 1
        cuentas["pendientes"] = 0
        por_fichero = {}
        for item in db.pending_work_items:
            cuentas["pendientes"] += 1
            f = _barra(str(item.mutations[0].module_path))
            por_fichero[f] = por_fichero.get(f, 0) + 1
        informe["pendientes_por_fichero"] = por_fichero
    informe["cuentas"].update(cuentas)
    informe["supervivientes"].sort(key=lambda s: (s["fichero"], s["linea"], s["operador"], s["ocurrencia"]))
    codigo = 0
    if cuentas["supervivientes"]:
        codigo = 1
    if cuentas["pendientes"] or cuentas["incompetentes"] or cod is None:
        codigo = 3
    if cuentas["muertos"] + cuentas["supervivientes"] == 0:
        informe["errores"].append("no se probó ningún mutante")
        codigo = 3
    informe["codigo"] = codigo
    informe["segundos"] = round(time.monotonic() - inicio_total, 1)
    if not args.conservar:
        _comun.borrar_copia(copia, trabajo)
    return informe


# ----------------------------------------------------------------------------------------------------------------

_MOD = '''
def protegida(x):
    if x < 10:
        return "bajo"
    return "alto"


def desprotegida(x: int | None) -> int | None:
    return x * 2 + 1
'''

_PRUEBAS = '''
from modulo_m import protegida, desprotegida


def test_protegida():
    assert protegida(9) == "bajo"
    assert protegida(10) == "alto"


def test_desprotegida():
    desprotegida(3)
'''


def autoprueba() -> int:
    fallos = []
    raiz = tempfile.mkdtemp(prefix="mutacion_auto_")
    trabajo = tempfile.mkdtemp(prefix="mutacion_auto_trabajo_")
    try:
        proyecto = os.path.join(raiz, "p")
        os.makedirs(proyecto)
        with open(os.path.join(proyecto, "modulo_m.py"), "w", encoding="utf-8") as f:
            f.write(_MOD)
        with open(os.path.join(proyecto, "test_m.py"), "w", encoding="utf-8") as f:
            f.write(_PRUEBAS)

        def ns(objetivos, sub):
            return argparse.Namespace(raiz=proyecto, fichero=["modulo_m.py"], objetivo=objetivos,
                                      pruebas=["test_m.py"], python=sys.executable, lib=[], entorno=None,
                                      pytest_extra="", puertos_locales=None, tope_mutante=60, tope=900,
                                      trabajo=os.path.join(trabajo, sub), excluir=[], conservar=False)

        r = procesar(ns(["modulo_m:protegida"], "a"))
        if r.get("codigo") not in (0, 1):
            fallos.append(f"protegida: código {r.get('codigo')} {r.get('errores')}")
        elif r["cuentas"].get("muertos", 0) == 0:
            fallos.append(f"protegida: ningún mutante muerto: {r['cuentas']}")
        elif any(s["linea"] > 5 for s in r["supervivientes"]):
            fallos.append("protegida: se mutó fuera de la función")
        r2 = procesar(ns(["modulo_m:desprotegida"], "b"))
        en_anotacion = [s for s in r2["supervivientes"]
                        if s["operador"].startswith("core/ReplaceBinaryOperator_BitOr_")]
        if r2["cuentas"].get("en_anotaciones_de_tipo", 0) == 0 or en_anotacion:
            fallos.append(f"las anotaciones de tipo no se saltaron: {r2['cuentas']}")
        if r2.get("codigo") != 1 or not r2["supervivientes"]:
            fallos.append(f"desprotegida: se esperaban supervivientes (código 1) y salió {r2.get('codigo')} "
                          f"{r2.get('cuentas')} {r2.get('errores')}")
    finally:
        shutil.rmtree(raiz, ignore_errors=True)
        shutil.rmtree(trabajo, ignore_errors=True)
    for f in fallos:
        print("FALLO:", f)
    print("autoprueba de mutacion: " + ("BIEN" if not fallos else f"{len(fallos)} fallo(s)"))
    return 0 if not fallos else 1


def main(argv=None) -> int:
    _comun.utf8()
    p = argparse.ArgumentParser(description="Mutación con cosmic-ray limitada a ficheros y funciones, en una copia.")
    p.add_argument("--raiz")
    p.add_argument("--fichero", action="append", default=[], help="ruta relativa a --raiz (repetible)")
    p.add_argument("--objetivo", action="append", default=[], help="paquete.modulo:funcion (limita las líneas)")
    p.add_argument("--pruebas", action="append", default=[])
    p.add_argument("--python", default=sys.executable)
    p.add_argument("--lib", action="append", default=[])
    p.add_argument("--entorno", default=None)
    p.add_argument("--pytest-extra", default="")
    p.add_argument("--puertos-locales", default=None)
    p.add_argument("--tope-mutante", type=float, default=60)
    p.add_argument("--tope", type=float, default=1800)
    p.add_argument("--trabajo", default=None)
    p.add_argument("--excluir", action="append", default=[])
    p.add_argument("--conservar", action="store_true")
    p.add_argument("--json", default=None)
    p.add_argument("--autoprueba", action="store_true")
    p.add_argument("--version", action="version", version=VERSION)
    a = p.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not a.raiz or not a.fichero:
        p.print_usage(sys.stderr)
        return 2
    r = procesar(a)
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=2)
    print(f"mutación: {json.dumps(r.get('cuentas'), ensure_ascii=False)}")
    for s in r["supervivientes"]:
        print(f"  NO PROTEGIDO {s['fichero']}:{s['linea']} {s['operador']}#{s['ocurrencia']}")
    for e in r["errores"]:
        print("ERROR:", e)
    return r.get("codigo", 4)


if __name__ == "__main__":
    sys.exit(main())
