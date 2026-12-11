"""La red entera como orden de pruebas: pytest + oro + instantáneas. La usa mutacion_diff.py con --red.

Uso (desde la raíz del árbol que se prueba; cosmic-ray la llama así en su copia mutada):
  prueba_con_red.py --red CARPETA_DE_LA_RED [--plugin-dir DIR] [--python PY] [--tope S] [-- <argumentos de pytest>]
  prueba_con_red.py --autoprueba

Sale con 1 («el mutante muere») si:
- pytest falla (-x: para en el primer fallo);
- el oro grabado ahora es NO EQUIVALENTE al de la red (mismas funciones y mismo fijado que su índice);
- alguna instantánea regrabada es distinta de la de la red.
Sale con 0 («sobrevive») si nada de eso lo ve. Un oro o unas instantáneas que no se pueden medir NO matan al
mutante: cuentan como «la red no lo vio», que es lo prudente para decir si la red protege.

Así la mutación mide la misma red con la que decide el verificador, no solo pytest: una ruta sin pruebas pero con
instantánea está protegida; una función sin aserciones pero con oro, también.

Códigos: 0 sobrevive · 1 muere · 2 uso · 4 entorno (sin plugin de la red).
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

from comun import validar_ejecutable, validar_argv, borrar_arbol, BIEN, FALLO, HALLAZGOS, USO, autoprueba, carpeta_temporal, ejecutar, entorno_aislado, preparar_consola, salir


def probar(arbol: Path, red: Path, pdir: Path | None, python: str, tope: float, args: list[str]) -> tuple[int, str]:
    from equivalencia import comparar_oros, leer_oro, observadas_en_indice
    tmp = Path(tempfile.mkdtemp(prefix="verif_mutante_"))
    try:
        hay_oro = (red / "oro").is_dir() and pdir is not None
        orden = [python, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "-p", "no:randomly", "-p", "corte_red",
                 f"--rootdir={arbol}"]
        if hay_oro:
            oro_red = leer_oro(red)
            ind = oro_red["indice"] or {}
            fijar = ind.get("fijado") or ind.get("fijar") or ""
            fijar = ",".join(fijar) if isinstance(fijar, list) else str(fijar)
            orden += ["-p", "oro_plugin", f"--oro-grabar={tmp / 'oro_ahora'}",
                      f"--oro-observar={','.join(observadas_en_indice(ind))}"]
            if fijar:
                orden.append(f"--oro-fijar={fijar}")
        env = entorno_aislado(tmp / "_entorno", [str(pdir)] if pdir else [])
        r = ejecutar(orden + args, cwd=arbol, env=env, tope=tope)
        if r["agotado"]:
            return HALLAZGOS, "pytest agotó el tope"
        if r["codigo"] not in (0, 3):                 # 3 = el plugin no grabó algo; las pruebas pasaron
            return HALLAZGOS, f"pytest salió con {r['codigo']}"
        if hay_oro:
            res = comparar_oros(oro_red, leer_oro(tmp / "oro_ahora"))
            if res["veredicto"] == "NO EQUIVALENTE":
                return HALLAZGOS, "oro NO EQUIVALENTE"
        if (red / "instantaneas").is_dir() and pdir is not None and (pdir / "instantaneas.py").is_file():
            from instantaneas_cmp import comparar, regrabar
            reg = regrabar(red, arbol, tmp / "inst", python, pdir / "instantaneas.py", tope)
            if "error" not in reg and reg["codigo"] in (0, 3):
                if comparar(red, tmp / "inst")["codigo"] == HALLAZGOS:
                    return HALLAZGOS, "instantáneas distintas"
        return BIEN, "la red no lo ve"
    finally:
        borrar_arbol(tmp)


def _autoprueba():
    tmp = carpeta_temporal("prueba_con_red")
    (tmp / "a").mkdir()
    (tmp / "a" / "m.py").write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
    (tmp / "a" / "test_m.py").write_text("from m import f\n\ndef test_f():\n    assert f(1) == 2\n", encoding="utf-8")
    red = tmp / "red_vacia"
    red.mkdir()

    def con(codigo):
        (tmp / "a" / "m.py").write_text(codigo, encoding="utf-8")
        return probar(tmp / "a", red, None, sys.executable, 120, [])[0]
    autoprueba([("sin cambio: la red no ve nada (0)", lambda: con("def f(x):\n    return x + 1\n") == BIEN),
                ("x + 2: pytest lo ve (1)", lambda: con("def f(x):\n    return x + 2\n") == HALLAZGOS)])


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

    if not op("--red"):
        print(__doc__)
        return USO
    pdir = op("--plugin-dir") or os.environ.get("ORO_PLUGIN_DIR")
    pdir = Path(pdir) if pdir else None
    red = Path(op("--red"))
    if (red / "oro").is_dir() and not (pdir and (pdir / "oro_plugin.py").is_file()):
        salir(FALLO, "la red tiene oro pero no encuentro oro_plugin.py (--plugin-dir)")
    if pdir:
        validar_ejecutable(pdir, "--plugin-dir", "oro_plugin.py")
    codigo, motivo = probar(Path.cwd(), red, pdir, op("--python", sys.executable), float(op("--tope", "300")), args)
    print(f"prueba_con_red: {'MUERE' if codigo else 'sobrevive'} ({motivo})")
    if codigo and os.environ.get("PRUEBA_CON_RED_MOTIVO"):
        try:
            Path(os.environ["PRUEBA_CON_RED_MOTIVO"]).write_text(motivo, encoding="utf-8")
        except OSError:
            pass
    return codigo


if __name__ == "__main__":
    preparar_consola()
    sys.exit(main(sys.argv[1:]))
