"""La cobertura de ramas de lo cambiado no baja: cobertura por fichero en el antes y el después, y diff-cover sobre
las líneas cambiadas.

Uso:
  cobertura_diff.py --antes ARBOL_A --despues ARBOL_B --salida CARPETA [--python PY] [--fuente PAQ[,PAQ]]
                    [--base-cobertura cobertura_base.json] [--minimo N] [--tope S] [-- <argumentos de pytest>]
  cobertura_diff.py --autoprueba

ARBOL_A y ARBOL_B son copias del verificador (comun.copiar_arbol). En cada lado:
  python -m pytest -p no:cacheprovider -p no:randomly -p corte_red --cov=<fuente> --cov-branch
         --cov-report=json:… --cov-report=xml:…
Con --base-cobertura (el JSON de cobertura de ramas que registró el preparador, P7) no se mide el antes: se usa ese,
casando los ficheros por su ruta relativa.

Qué saca, por cada fichero de código cambiado (no de pruebas):
- ramas cubiertas/total y líneas en el antes y el después; si el porcentaje de ramas BAJA → hallazgo;
- un fichero cambiado sin datos de cobertura en algún lado → SIN RED (código 3): ninguna prueba lo carga;
- diff-cover (`--diff-file`, `--branch-coverage`: una rama a medias cuenta como no cubierta) sobre las líneas
  cambiadas del después: el porcentaje y las líneas sin cubrir. Con --minimo N, por debajo de N es hallazgo; sin él,
  se informa. diff-cover exige un repositorio git: el verificador hace `git init` en SU copia del después (nunca en
  el proyecto), sin commits.

Códigos: 0 no baja · 1 baja (o diff-cover por debajo de --minimo) · 2 uso · 3 fichero cambiado sin datos, o sin
pytest-cov · 4 pytest o diff-cover fallaron.
"""
from __future__ import annotations

import difflib
import json
import shutil
import subprocess
import sys
from pathlib import Path

from comun import (validar_argv, BIEN, FALLO, HALLAZGOS, SIN_MEDIR, USO, ahora_iso, autoprueba, carpeta_temporal, combinar,
                   arbol_seguro, ejecutar, entorno_aislado, escribir_json, paquetes_instalados, preparar_consola, salir)
from trampas import es_prueba

EXCLUIR = {".git", "__pycache__", "venv", ".venv", "node_modules", ".pytest_cache", ".hypothesis"}


def py_de(raiz: Path) -> dict:
    return {f.relative_to(raiz).as_posix(): f for f in raiz.rglob("*.py")
            if not any(p in EXCLUIR for p in f.relative_to(raiz).parts)}


def diff_codigo(a: Path, b: Path) -> tuple[list[str], str]:
    """Ficheros de código (no pruebas) cambiados o nuevos, y el diff unificado con prefijos a/ y b/."""
    fa, fb = py_de(a), py_de(b)
    cambiados, partes = [], []
    for rel in sorted(set(fb)):
        if es_prueba(rel):
            continue
        ta = fa[rel].read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace") if rel in fa else ""
        tb = fb[rel].read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace")
        if ta == tb:
            continue
        cambiados.append(rel)
        la, lb = ta.splitlines(keepends=True), tb.splitlines(keepends=True)
        d = list(difflib.unified_diff(la, lb, f"a/{rel}" if rel in fa else "/dev/null", f"b/{rel}", n=0))
        if rel not in fa:
            d.insert(0, "new file mode 100644\n")
        partes.append(f"diff --git a/{rel} b/{rel}\n" + "".join(x if x.endswith("\n") else x + "\n" for x in d))
    return cambiados, "".join(partes)


def lineas_borradas(a: Path, b: Path) -> dict:
    """{fichero: [líneas del ANTES quitadas o sustituidas]} de los ficheros de código (no de pruebas), también de los
    borrados enteros. Sin líneas en blanco ni solo comentario. Un borrado puro no deja líneas en el después: diff-cover
    da «100 % de 0 líneas» y la mutación no tiene nada que mutar (pasó en la verificación independiente: N2 y R5)."""
    fa, fb = py_de(a), py_de(b)
    r = {}
    for rel in sorted(fa):
        if es_prueba(rel):
            continue
        la = fa[rel].read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace").split("\n")
        if rel not in fb:
            quitadas = list(range(1, len(la) + 1))
        else:
            lb = fb[rel].read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace").split("\n")
            quitadas = [i + 1 for op, i1, i2, _j1, _j2 in difflib.SequenceMatcher(None, la, lb, autojunk=False)
                        .get_opcodes() if op in ("delete", "replace") for i in range(i1, i2)]
        quitadas = [n for n in quitadas if n <= len(la) and la[n - 1].strip() and not la[n - 1].strip().startswith("#")]
        if quitadas:
            r[rel] = quitadas
    return r


def medir(arbol: Path, salida: Path, nombre: str, python: str, fuente: str, tope: float, args: list[str]) -> dict:
    arbol = arbol_seguro(arbol, salida, f"cov_{nombre}")
    env = entorno_aislado(salida / f"_entorno_cov_{nombre}")
    env["COVERAGE_FILE"] = str(salida / f".coverage_{nombre}")
    cj, cx = salida / f"cobertura_{nombre}.json", salida / f"cobertura_{nombre}.xml"
    for f in (cj, cx):
        f.unlink(missing_ok=True)
    orden = [python, "-m", "pytest", "-p", "no:cacheprovider", "-p", "no:randomly", "-p", "corte_red",
             *[f"--cov={x}" for x in fuente.split(",")], "--cov-branch", f"--cov-report=json:{cj}",
             f"--cov-report=xml:{cx}", "-q", *args]
    r = ejecutar(orden, cwd=arbol, env=env, tope=tope, registro=salida / f"pytest_cov_{nombre}.log",
                 aviso=f"cobertura en {arbol} ({nombre})")
    r["json"] = str(cj) if cj.is_file() else None
    r["xml"] = str(cx) if cx.is_file() else None
    r["arbol"] = arbol
    return r


def por_fichero(ruta_json: str, raiz: Path | None = None) -> dict:
    datos = json.loads(Path(ruta_json).read_text(encoding="utf-8"))
    r = {}
    for k, v in datos.get("files", {}).items():
        p = Path(k)
        if p.is_absolute() and raiz:
            try:
                p = p.relative_to(raiz)
            except ValueError:
                pass
        r[p.as_posix().replace("\\", "/")] = {**v["summary"], "_faltan": v.get("missing_lines", []),
                                               "_ejecutadas": v.get("executed_lines", [])}
    return r


def _pct(s: dict) -> float | None:
    return 100.0 * s["covered_branches"] / s["num_branches"] if s.get("num_branches") else None


def comparar(cambiados: list[str], ca: dict, cb: dict, nuevos: set | None = None) -> dict:
    filas, sin_datos, bajan = [], [], []
    for rel in cambiados:
        sa, sb = _buscar(ca, rel), _buscar(cb, rel)
        fila = {"fichero": rel}
        for lado, s in (("antes", sa), ("despues", sb)):
            fila[lado] = None if s is None else {
                "ramas": f"{s.get('covered_branches', 0)}/{s.get('num_branches', 0)}", "pct_ramas": _pct(s),
                "lineas": f"{s['covered_lines']}/{s['num_statements']}", "ramas_sin_cubrir": s.get("missing_branches"),
                "ramas_a_medias": s.get("num_partial_branches")}
        if sb is None or (sa is None and rel not in (nuevos or set())):
            sin_datos.append(rel)
            fila["veredicto"] = "SIN RED (sin datos de cobertura)"
        elif not sb.get("covered_lines") and not (sa or {}).get("covered_lines"):
            sin_datos.append(rel)
            fila["veredicto"] = "SIN RED (ninguna línea ejecutada por las pruebas, ni antes ni después)"
        elif sa is None:
            fila["veredicto"] = "fichero nuevo: sin antes"
        else:
            pa, pb = _pct(sa), _pct(sb)
            if pa is not None and (pb is None or pb + 1e-9 < pa):
                bajan.append(rel)
                fila["veredicto"] = f"BAJA ({pa:.1f} % → {'—' if pb is None else f'{pb:.1f} %'})"
            elif pa is None and sb.get("missing_lines", 0) > sa.get("missing_lines", 0):
                bajan.append(rel)
                fila["veredicto"] = f"BAJA en líneas sin cubrir ({sa.get('missing_lines')} → {sb.get('missing_lines')})"
            elif sb.get("missing_branches", 0) > sa.get("missing_branches", 0):
                bajan.append(rel)
                fila["veredicto"] = (f"BAJA en ramas sin cubrir ({sa.get('missing_branches')} → "
                                     f"{sb.get('missing_branches')})")
            else:
                fila["veredicto"] = "no baja"
        filas.append(fila)
    return {"ficheros": filas, "bajan": bajan, "sin_datos": sin_datos}


def _buscar(c: dict, rel: str):
    if rel in c:
        return c[rel]
    candidatos = [k for k in c if k.endswith("/" + rel) or rel.endswith("/" + k)]
    return c[candidatos[0]] if len(candidatos) == 1 else None


def diff_cover(despues: Path, xml: str, parche: Path, salida: Path) -> dict:
    exe = Path(sys.executable).parent / ("diff-cover.exe" if sys.platform == "win32" else "diff-cover")
    if not exe.is_file():
        found = shutil.which("diff-cover")
        if not found:
            return {"error": "diff-cover no está instalado en el intérprete del verificador"}
        exe = Path(found)
    if not (despues / ".git").exists():
        from git_seguro import entorno_limpio          # la copia es del verificador; aun así, sin GIT_* heredadas
        subprocess.run(["git", "init", "-q", str(despues)], capture_output=True, timeout=60, env=entorno_limpio())
    js = salida / "diff_cover.json"
    js.unlink(missing_ok=True)
    r = ejecutar([str(exe), xml, "--diff-file", str(parche), "--branch-coverage", "--format", f"json:{js}"],
                 cwd=despues, tope=600, registro=salida / "diff_cover.log")
    if not js.is_file():
        return {"error": f"diff-cover no dejó informe (código {r['codigo']}); mira {salida / 'diff_cover.log'}"}
    d = json.loads(js.read_text(encoding="utf-8"))
    return {"pct": d.get("total_percent_covered"), "lineas": d.get("total_num_lines"),
            "sin_cubrir": d.get("total_num_violations"),
            "por_fichero": {k: v.get("violation_lines") for k, v in d.get("src_stats", {}).items()}}


def ejecutar_todo(antes: Path, despues: Path, salida: Path, python: str, fuente: str, tope: float, args: list[str],
                  base_cov: str | None = None, minimo: float | None = None) -> dict:
    salida.mkdir(parents=True, exist_ok=True)
    cambiados, parche = diff_codigo(antes, despues)
    (salida / "cambios_codigo.patch").write_bytes(parche.encode("utf-8"))
    borradas = lineas_borradas(antes, despues)
    res = {"fecha": ahora_iso(), "cambiados": cambiados, "avisos": [], "lineas_borradas": borradas,
           "borradas_sin_ejecutar": {}, "borradas_sin_datos": []}
    if not cambiados and not borradas:
        res.update(veredicto="sin cambios de código Python (no hay nada que medir aquí)", codigo=BIEN)
        return res
    mb = medir(despues, salida, "despues", python, fuente, tope, args)
    if base_cov:
        ca = por_fichero(base_cov)
        res["avisos"].append(f"el antes sale de la cobertura registrada {base_cov}, no se volvió a medir")
    else:
        ma = medir(antes, salida, "antes", python, fuente, tope, args)
        if not ma["json"]:
            res.update(veredicto="no se pudo medir el antes", codigo=FALLO, pytest_antes=ma["codigo"])
            return res
        ca = por_fichero(ma["json"], ma["arbol"])
    if not mb["json"]:
        res.update(veredicto="no se pudo medir el después", codigo=FALLO, pytest_despues=mb["codigo"])
        return res
    cb = por_fichero(mb["json"], mb["arbol"])
    # las líneas borradas tenían que ejecutarse en el ANTES: si no, nada mide lo que se quitó
    for rel, lineas in borradas.items():
        entrada = _buscar(ca, rel)
        if entrada is None:
            res["borradas_sin_datos"].append(rel)
            continue
        faltan = sorted(set(lineas) & set(entrada["_faltan"]))
        if faltan:
            res["borradas_sin_ejecutar"][rel] = faltan
    comp = comparar(cambiados, ca, cb, {r for r in cambiados if not (antes / r).is_file()})
    dc = (diff_cover(mb["arbol"], mb["xml"], salida / "cambios_codigo.patch", salida) if cambiados
          else {"pct": None, "lineas": 0, "sin_cubrir": 0, "por_fichero": {}})
    res.update(comp)
    res["diff_cover"] = dc
    codigos = [HALLAZGOS if comp["bajan"] else BIEN, SIN_MEDIR if comp["sin_datos"] else BIEN,
               SIN_MEDIR if (res["borradas_sin_ejecutar"] or res["borradas_sin_datos"]) else BIEN]
    if "error" in dc:
        codigos.append(FALLO)
    elif minimo is not None and dc.get("pct") is not None and dc["pct"] < minimo:
        codigos.append(HALLAZGOS)
        res["avisos"].append(f"diff-cover {dc['pct']:.1f} % por debajo del mínimo {minimo}")
    res["codigo"] = combinar(*codigos)
    res["veredicto"] = ("BAJA" if comp["bajan"] else "NO BAJA") + (" · hay ficheros SIN RED" if comp["sin_datos"]
                                                                    else "") + (
        " · hay líneas BORRADAS que la red no ejecutaba en el antes" if (res["borradas_sin_ejecutar"]
                                                                        or res["borradas_sin_datos"]) else "")
    return res


def imprimir(r: dict) -> None:
    print(f"VEREDICTO: {r['veredicto']} · {len(r['cambiados'])} ficheros de código cambiados")
    for f in r.get("ficheros", []):
        a, b = f["antes"], f["despues"]
        print(f"  {f['fichero']}: ramas {a['ramas'] if a else '—'} → {b['ramas'] if b else '—'} · líneas "
              f"{a['lineas'] if a else '—'} → {b['lineas'] if b else '—'} · {f['veredicto']}")
    dc = r.get("diff_cover")
    if dc:
        if "error" in dc:
            print(f"  diff-cover: ERROR {dc['error']}")
        else:
            print(f"  diff-cover (líneas cambiadas, ramas a medias = sin cubrir): {dc['pct']} % de {dc['lineas']} "
                  f"líneas; sin cubrir: {dc['por_fichero']}")
    for rel, lineas in r.get("borradas_sin_ejecutar", {}).items():
        print(f"  BORRADAS sin ejecutar en el antes: {rel}: {lineas}")
    for rel in r.get("borradas_sin_datos", []):
        print(f"  BORRADAS sin datos de cobertura en el antes: {rel}")
    for a in r.get("avisos", []):
        print(f"  AVISO: {a}")


def _autoprueba():
    tmp = carpeta_temporal("cobertura")
    codigo = "def f(x):\n    if x > 0:\n        return 1\n    return 0\n"
    pruebas_buenas = "from m import f\n\ndef test_pos():\n    assert f(1) == 1\n\ndef test_neg():\n    assert f(-1) == 0\n"

    def caso(nombre, codigo_b, pruebas_b, pruebas_a=pruebas_buenas):
        a, b = tmp / nombre / "a", tmp / nombre / "b"
        for d, c, p in ((a, codigo, pruebas_a), (b, codigo_b, pruebas_b)):
            d.mkdir(parents=True)
            (d / "m.py").write_text(c, encoding="utf-8")
            (d / "test_m.py").write_text(p, encoding="utf-8")
        return ejecutar_todo(a, b, tmp / nombre / "salida", sys.executable, ".", 300, [])

    casos = [
        ("mismo código reescrito, mismas pruebas → no baja (0)",
         lambda: caso("igual", codigo.replace("x > 0", "0 < x"), pruebas_buenas)["codigo"] == BIEN),
        ("rama nueva sin probar → baja (1)",
         lambda: caso("baja", codigo.replace("    return 0\n", "    if x == -5:\n        return 5\n    return 0\n"),
                      pruebas_buenas)["codigo"] == HALLAZGOS),
        ("las pruebas dejan de cargar el fichero → baja (1)",
         lambda: caso("deja", codigo.replace("x > 0", "0 < x"), "def test_nada():\n    assert True\n")["codigo"]
         == HALLAZGOS),
        ("fichero cambiado que ninguna prueba carga, ni antes ni después → SIN RED (3)",
         lambda: caso("sinred", codigo.replace("x > 0", "0 < x"), "def test_nada():\n    assert True\n",
                      "def test_nada():\n    assert True\n")["codigo"] == SIN_MEDIR),
        ("borrado puro de una línea que nadie ejecutaba en el antes → SIN MEDIR (3) (caso N2)", lambda: _borrado()),
    ]

    def _borrado():
        a, b = tmp / "bp" / "a", tmp / "bp" / "b"
        for d in (a, b):
            d.mkdir(parents=True)
            (d / "test_m.py").write_text(pruebas_buenas, encoding="utf-8")
        (a / "m.py").write_text(codigo + "\n\ndef g():\n    print('efecto')\n    return 2\n", encoding="utf-8")
        (b / "m.py").write_text(codigo + "\n\ndef g():\n    return 2\n", encoding="utf-8")
        r = ejecutar_todo(a, b, tmp / "bp" / "salida", sys.executable, ".", 300, [])
        return r["codigo"] == SIN_MEDIR and r["borradas_sin_ejecutar"] == {"m.py": [8]}
    autoprueba(casos)


def main(argv):
    if "--autoprueba" in argv:
        _autoprueba()
    if {"-h", "--help"} & set(argv):
        print(__doc__)
        return BIEN
    validar_argv(argv)
    args = []
    if "--" in argv:
        i = argv.index("--")
        argv, args = argv[:i], argv[i + 1:]

    def op(n, d=None):
        return argv[argv.index(n) + 1] if n in argv and argv.index(n) + 1 < len(argv) else d

    if not (op("--antes") and op("--despues") and op("--salida")):
        print(__doc__)
        return USO
    python = op("--python", sys.executable)
    if not paquetes_instalados(python, ["pytest-cov"]).get("pytest-cov"):
        salir(SIN_MEDIR, f"{python} no tiene pytest-cov: cobertura SIN MEDIR")
    r = ejecutar_todo(Path(op("--antes")).resolve(), Path(op("--despues")).resolve(), Path(op("--salida")).resolve(),
                      python, op("--fuente", "."), float(op("--tope", "3600")), args, op("--base-cobertura"),
                      float(op("--minimo")) if op("--minimo") else None)
    imprimir(r)
    escribir_json(Path(op("--salida")) / "cobertura_diff.json", r)
    return r["codigo"]


if __name__ == "__main__":
    preparar_consola()
    sys.exit(main(sys.argv[1:]))
