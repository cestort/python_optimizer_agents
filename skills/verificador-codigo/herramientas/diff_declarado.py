"""Compara lo que cambió un agente con lo que dice haber cambiado: ficheros, líneas y que no haya nada más.

Uso:
  diff_declarado.py --antes ARBOL_A --despues ARBOL_B --declarado declarados.txt [-x patrón …] [--salida res.json]
  diff_declarado.py --repo REPO --base COMMIT [--cabeza COMMIT] --declarado declarados.txt [--salida res.json]
  diff_declarado.py --autoprueba

Con --repo usa `git --no-optional-locks diff -U0 --no-renames BASE [CABEZA]` (solo lectura; sin CABEZA, contra el
árbol de trabajo). La base es la registrada al empezar, nunca HEAD~1: así se ven todos los commits del agente.

declarados.txt, una entrada por línea (las vacías y las que empiezan por # no cuentan):
  ruta/del/fichero.py                el fichero entero está declarado
  ruta/del/fichero.py:10-24,31       solo esas líneas (del DESPUÉS) están declaradas
Las rutas, relativas a la raíz de los árboles y con «/».

Saca:
- FICHEROS SIN DECLARAR: cambiados, nuevos o borrados que no están en la lista (lo grave);
- LÍNEAS SIN DECLARAR: tramos cambiados de un fichero declarado fuera de sus líneas (un borrado cuenta en la línea
  donde estaba);
- DECLARADOS QUE NO CAMBIAN: el informe dice más de lo que hay;
- fin de línea distinto o mezclado (el contenido se compara con CRLF = LF).

Basado en diff_declarado.py del verificador de interfaz (mismo autor, MIT); se añaden las líneas y el modo git.

Códigos: 0 todo lo cambiado está declarado · 1 ficheros o líneas sin declarar, o declarados que no cambian · 2 uso ·
4 git falló.
"""
from __future__ import annotations

import difflib
import re
import subprocess
import sys
from pathlib import Path

from comun import validar_argv, BIEN, FALLO, HALLAZGOS, USO, autoprueba, carpeta_temporal, escribir_json, preparar_consola, salir

EXCLUIR = {".git", "__pycache__", "node_modules", ".pytest_cache", "venv", ".venv", ".mypy_cache", ".ruff_cache",
           ".hypothesis"}


def leer_declarados(texto: str) -> dict:
    """{ruta: None (entero) | [(ini, fin), …]}"""
    r = {}
    for linea in texto.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        m = re.match(r"^(.+?):(\d[\d,\-\s]*)$", linea)
        if m:
            ruta, tramos = m.group(1), m.group(2)
            lista = []
            for t in tramos.split(","):
                t = t.strip()
                if not t:
                    continue
                a, _, b = t.partition("-")
                lista.append((int(a), int(b or a)))
            ruta = ruta.replace("\\", "/")
            if r.get(ruta, []) is None:
                continue
            r.setdefault(ruta, []).extend(lista)
        else:
            r[linea.replace("\\", "/")] = None
    return r


def _ficheros(raiz: Path, excluir: set[str]) -> dict:
    return {f.relative_to(raiz).as_posix(): f for f in raiz.rglob("*")
            if f.is_file() and not any(p in excluir for p in f.relative_to(raiz).parts) and f.suffix != ".pyc"}


def _fin_de_linea(datos: bytes) -> str:
    crlf = datos.count(b"\r\n")
    lf = datos.count(b"\n") - crlf
    return "CRLF" if crlf and not lf else "LF" if lf and not crlf else "mezcla" if crlf and lf else "—"


def tramos_arboles(a: Path, b: Path, excluir: set[str]) -> tuple[dict, list[str]]:
    """{ruta: {"tipo": cambiado|nuevo|borrado, "tramos": [(ini, fin)]}} con líneas del después (1-based)."""
    fa, fb = _ficheros(a, excluir), _ficheros(b, excluir)
    r, avisos = {}, []
    for rel in sorted(set(fa) | set(fb)):
        if rel not in fb:
            r[rel] = {"tipo": "borrado", "tramos": []}
            continue
        if rel not in fa:
            r[rel] = {"tipo": "nuevo", "tramos": []}
            continue
        da, db = fa[rel].read_bytes(), fb[rel].read_bytes()
        if da == db:
            continue
        ea, eb = _fin_de_linea(da), _fin_de_linea(db)
        if da.replace(b"\r\n", b"\n") == db.replace(b"\r\n", b"\n"):
            if rel.endswith((".py", ".pyi")):
                # en Python el fin de línea no cambia el programa (lo comprueba la comparación del AST)
                avisos.append(f"{rel}: SOLO cambia el fin de línea ({ea} → {eb}); en .py no cuenta como cambio")
                continue
            # fuera de .py SÍ cuenta: un .sh con CRLF falla en bash, un .csv o una plantilla cambian lo que se lee
            avisos.append(f"{rel}: SOLO cambia el fin de línea ({ea} → {eb}); fuera de .py cuenta como cambio")
            r[rel] = {"tipo": "fin de línea", "tramos": []}
            continue
        if ea != eb or "mezcla" in (ea, eb):
            avisos.append(f"{rel}: {ea} en el antes, {eb} en el después")
        la = da.replace(b"\r\n", b"\n").decode("utf-8", errors="replace").split("\n")
        lb = db.replace(b"\r\n", b"\n").decode("utf-8", errors="replace").split("\n")
        tramos = []
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, la, lb, autojunk=False).get_opcodes():
            if op == "equal":
                continue
            tramos.append((j1 + 1, j2) if j2 > j1 else (j1, j1 + 1))   # borrado: entre la línea j1 y la j1+1
        r[rel] = {"tipo": "cambiado", "tramos": tramos}
    return r, avisos


def tramos_git(repo: Path, base: str, cabeza: str | None) -> dict:
    from git_seguro import GitInseguro, ejecutar_git     # todo git por git_seguro (entorno limpio, --attr-source)
    orden = ["-C", str(repo), "diff", "-U0", "--no-renames", "--no-color", base]
    if cabeza:
        orden.append(cabeza)
    try:
        p = ejecutar_git(orden, timeout=300)
    except GitInseguro as e:
        salir(FALLO, str(e))
    if p.returncode != 0:
        salir(FALLO, f"git diff falló: {p.stderr.decode(errors='replace')}")
    r, actual = {}, None
    for linea in p.stdout.decode("utf-8", errors="replace").splitlines():
        if linea.startswith("diff --git "):
            actual = None
        elif linea.startswith("--- "):
            antes = linea[4:]
        elif linea.startswith("+++ "):
            despues = linea[4:]
            if despues == "/dev/null":
                actual = antes[2:]
                r[actual] = {"tipo": "borrado", "tramos": []}
            else:
                actual = despues[2:]
                r[actual] = {"tipo": "nuevo" if antes == "/dev/null" else "cambiado", "tramos": []}
        elif linea.startswith("@@") and actual:
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", linea)
            ini, n = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            r[actual]["tramos"].append((ini, ini + n - 1) if n else (ini, ini + 1))
        elif linea.startswith("Binary files") and actual is None:
            pass
    # cambios solo de modo o binarios: aparecen con diff --git sin ---/+++; se cogen con --name-status
    p2 = ejecutar_git(["-C", str(repo), "diff", "--name-status", "--no-renames", base] + ([cabeza] if cabeza else []),
                      timeout=300)
    for linea in p2.stdout.decode("utf-8", errors="replace").splitlines():
        partes = linea.split("\t")
        if len(partes) >= 2 and partes[-1] not in r:
            r[partes[-1]] = {"tipo": {"A": "nuevo", "D": "borrado"}.get(partes[0][:1], "cambiado"), "tramos": []}
    if not cabeza:      # sin commit: los ficheros nuevos sin seguimiento no salen en git diff
        p3 = ejecutar_git(["-C", str(repo), "ls-files", "--others", "--exclude-standard"], timeout=300)
        for rel in p3.stdout.decode("utf-8", errors="replace").splitlines():
            r.setdefault(rel, {"tipo": "nuevo", "tramos": []})
    return r


def evaluar(cambios: dict, declarados: dict) -> dict:
    sin_declarar, lineas_sin_declarar = [], {}
    for rel, c in sorted(cambios.items()):
        if rel not in declarados:
            sin_declarar.append(f"{rel} ({c['tipo']})")
            continue
        rangos = declarados[rel]
        if rangos is None or c["tipo"] != "cambiado":
            continue
        fuera = [t for t in c["tramos"] if not any(t[0] <= fin and ini <= t[1] for ini, fin in rangos)]
        if fuera:
            lineas_sin_declarar[rel] = [f"{a}-{b}" if a != b else str(a) for a, b in fuera]
    de_mas = sorted(set(declarados) - set(cambios))
    return {"tocados": {k: {"tipo": v["tipo"], "tramos": [list(t) for t in v["tramos"]]} for k, v in cambios.items()},
            "ficheros_sin_declarar": sin_declarar, "lineas_sin_declarar": lineas_sin_declarar,
            "declarados_que_no_cambian": de_mas,
            "codigo": HALLAZGOS if (sin_declarar or lineas_sin_declarar or de_mas) else BIEN}


def imprimir(r: dict, avisos: list[str]) -> None:
    t = r["tocados"]
    print(f"Tocados: {len(t)} (cambiados {sum(v['tipo'] == 'cambiado' for v in t.values())}, nuevos "
          f"{sum(v['tipo'] == 'nuevo' for v in t.values())}, borrados {sum(v['tipo'] == 'borrado' for v in t.values())})")
    print(f"FICHEROS SIN DECLARAR: {len(r['ficheros_sin_declarar'])}")
    for x in r["ficheros_sin_declarar"]:
        print(f"  {x}")
    print(f"LÍNEAS SIN DECLARAR: {sum(len(v) for v in r['lineas_sin_declarar'].values())} tramos en "
          f"{len(r['lineas_sin_declarar'])} ficheros")
    for k, v in r["lineas_sin_declarar"].items():
        print(f"  {k}: líneas {', '.join(v)} (del después)")
    print(f"DECLARADOS QUE NO CAMBIAN (o no existen): {len(r['declarados_que_no_cambian'])}")
    for x in r["declarados_que_no_cambian"]:
        print(f"  {x}")
    print(f"FIN DE LÍNEA distinto o mezclado: {len(avisos)}")
    for a in avisos:
        print(f"  {a}")


def _autoprueba():
    tmp = carpeta_temporal("diff_declarado")
    for lado in ("a", "b"):
        (tmp / lado / "pkg").mkdir(parents=True)
    texto = "".join(f"linea {i}\n" for i in range(1, 21))
    (tmp / "a/pkg/m.py").write_text(texto, encoding="utf-8")
    (tmp / "b/pkg/m.py").write_text(texto.replace("linea 5\n", "LINEA 5\n").replace("linea 15\n", "LINEA 15\n"),
                                    encoding="utf-8")
    (tmp / "a/pkg/otro.py").write_bytes(b"x = 1\n")
    (tmp / "b/pkg/otro.py").write_bytes(b"x = 1\r\n")                    # solo fin de línea: no es cambio
    (tmp / "a/pkg/lanzar.sh").write_bytes(b"echo hola\n")
    (tmp / "b/pkg/lanzar.sh").write_bytes(b"echo hola\r\n")              # fuera de .py: SÍ es cambio
    cambios, avisos = tramos_arboles(tmp / "a", tmp / "b", EXCLUIR)
    sin_sh = {k: v for k, v in cambios.items() if k != "pkg/lanzar.sh"}

    casos = [
        ("solo fin de línea en un .py → no cuenta como cambio, pero se avisa",
         lambda: "pkg/otro.py" not in cambios and any("otro.py" in a for a in avisos)),
        ("solo fin de línea en un .sh → SÍ cuenta (tipo «fin de línea»)",
         lambda: cambios.get("pkg/lanzar.sh", {}).get("tipo") == "fin de línea"),
        ("todo declarado (fichero entero) → 0", lambda: evaluar(sin_sh, leer_declarados("pkg/m.py"))["codigo"] == BIEN),
        ("líneas 5 y 15 declaradas → 0", lambda: evaluar(sin_sh, leer_declarados("pkg/m.py:5,15"))["codigo"] == BIEN),
        ("solo la 5 declarada → la 15 sale sin declarar",
         lambda: evaluar(sin_sh, leer_declarados("pkg/m.py:1-10"))["lineas_sin_declarar"] == {"pkg/m.py": ["15"]}),
        ("nada declarado → fichero sin declarar", lambda: evaluar(cambios, {})["ficheros_sin_declarar"] != []),
        ("el .sh con solo fines de línea, sin declarar → hallazgo",
         lambda: evaluar(cambios, leer_declarados("pkg/m.py"))["ficheros_sin_declarar"] == ["pkg/lanzar.sh (fin de línea)"]),
        ("declarado que no cambia → hallazgo",
         lambda: evaluar(cambios, leer_declarados("pkg/m.py\npkg/otro.py"))["declarados_que_no_cambian"]
         == ["pkg/otro.py"]),
    ]
    autoprueba(casos)


def main(argv):
    if "--autoprueba" in argv:
        _autoprueba()
    if {"-h", "--help"} & set(argv):
        print(__doc__)
        return BIEN
    validar_argv(argv)

    def op(n, d=None):
        return argv[argv.index(n) + 1] if n in argv and argv.index(n) + 1 < len(argv) else d

    if not op("--declarado") or not ((op("--antes") and op("--despues")) or (op("--repo") and op("--base"))):
        print(__doc__)
        return USO
    declarados = leer_declarados(Path(op("--declarado")).read_text(encoding="utf-8-sig"))
    excluir = set(EXCLUIR)
    if "-x" in argv:
        i = argv.index("-x")
        excluir |= {x for x in argv[i + 1:] if not x.startswith("--")}
    if op("--repo"):
        cambios, avisos = tramos_git(Path(op("--repo")), op("--base"), op("--cabeza")), []
    else:
        cambios, avisos = tramos_arboles(Path(op("--antes")), Path(op("--despues")), excluir)
    r = evaluar(cambios, declarados)
    r["fin_de_linea"] = avisos
    imprimir(r, avisos)
    if op("--salida"):
        escribir_json(op("--salida"), r)
    return r["codigo"]


if __name__ == "__main__":
    preparar_consola()
    sys.exit(main(sys.argv[1:]))
