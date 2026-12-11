"""git de solo lectura con el entorno limpio: la única forma en que el agente verificador usa git.

Uso:
  git_seguro.py -C ÁRBOL {log|diff|show|rev-parse|ls-files|status|ls-tree|cat-file|config} [opciones de la lista
                blanca] [revisiones] [-- rutas]
  (ls-tree: -r -z --full-tree; cat-file: solo --batch, sin --filters ni --textconv; config: solo --local --get CLAVE)
  `archive` NO está: aplica el filtro smudge del repositorio aunque se le pase --attr-source (medido con el
  repositorio hostil de la segunda verificación). Para sacar un commit se usan ls-tree + cat-file --batch.
  git_seguro.py --autoprueba

Por qué existe: el gancho PreToolUse no puede garantizar el entorno de un `git` directo. La verificación independiente
ejecutó guiones con `GIT_EXTERNAL_DIFF=…`, `GIT_CONFIG_COUNT/KEY/VALUE` (core.fsmonitor), `git grep
--open-files-in-pager=rm` y escribió ficheros con `git diff --output`. Aquí:
- se quitan del entorno todas las variables GIT_*, PAGER, GIT_PAGER, LESS* y EDITOR; se pone GIT_CONFIG_NOSYSTEM=1,
  GIT_CONFIG_GLOBAL=<nulo>, GIT_TERMINAL_PROMPT=0 y GIT_OPTIONAL_LOCKS=0;
- se fuerza `--no-pager --no-optional-locks` y `-c core.fsmonitor=false -c core.hooksPath=<nulo> -c core.pager=cat
  -c diff.external= -c core.untrackedCache=false -c gc.auto=0`; en diff, log y show, además `--no-ext-diff
  --no-textconv`;
- solo se aceptan las subórdenes y las opciones de la lista blanca (abajo); todo lo demás sale con 2.
- `--attr-source=<árbol vacío>`: sin atributos no hay filtros clean/smudge/process, ni textconv, ni drivers de diff,
  sin necesidad de conocer sus nombres (la segunda verificación lo midió con un repositorio hostil: 0 testigos).
  Exige git >= 2.40; con uno más viejo sale con 4 (no se usa git sin esa garantía). También `-c log.showSignature=false
  -c gpg.program=false`.
TODAS las herramientas del verificador llaman a git a través de aquí (`ejecutar_git`): diff_declarado.py, arboles.py
(y comun.copiar_arbol), trampas.py.

Opciones permitidas: --stat --numstat --name-only --name-status --oneline --no-color --no-renames --reverse
--no-merges --cached --porcelain --short -s -p --patch --abbrev-ref --verify --show-toplevel --others
--exclude-standard -n N -U<n> --unified=<n> --format=… --pretty=… --diff-filter=… --since=… --until=…
--author=… --untracked-files=… y el separador --. Lo que no empieza por «-» son revisiones o rutas.

Códigos: los de git (0 bien; otro, error de git) · 2 uso (opción u orden no permitida).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

SUBORDENES = {"log", "diff", "show", "rev-parse", "ls-files", "status", "ls-tree", "cat-file", "config"}
SOLO_EN = {"ls-tree": {"-r", "-z", "--full-tree"}, "cat-file": {"--batch"}}
ARBOL_VACIO = {"sha1": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
               "sha256": "6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321"}
VERSION_MINIMA = (2, 40)
SUELTAS = {"--stat", "--numstat", "--name-only", "--name-status", "--oneline", "--no-color", "--no-renames",
           "--reverse", "--no-merges", "--cached", "--porcelain", "--short", "-s", "-p", "--patch", "--abbrev-ref",
           "--verify", "--show-toplevel", "--others", "--exclude-standard", "--"}
CON_VALOR_IGUAL = ("--unified=", "--format=", "--pretty=", "--diff-filter=", "--since=", "--until=", "--author=",
                   "--untracked-files=")
NULO = os.devnull


class ErrorUso(Exception):
    pass


def orden_git(argv: list[str]) -> list[str]:
    if len(argv) < 3 or argv[0] != "-C":
        raise ErrorUso("uso: git_seguro.py -C ÁRBOL SUBORDEN [opciones]")
    arbol, sub, resto = argv[1], argv[2], argv[3:]
    if sub not in SUBORDENES:
        raise ErrorUso(f"suborden {sub!r} no permitida (solo {', '.join(sorted(SUBORDENES))})")
    if sub == "config" and not (set(resto) <= {"--local", "--get"} | {x for x in resto if not x.startswith("-")}
                                and "--get" in resto):
        raise ErrorUso("config solo para leer: --local --get CLAVE")
    if sub in SOLO_EN and any(a.startswith("-") and a not in SOLO_EN[sub] for a in resto):
        raise ErrorUso(f"{sub} solo con {' '.join(sorted(SOLO_EN[sub]))}")
    if sub == "cat-file" and resto != ["--batch"]:
        raise ErrorUso("cat-file solo como «cat-file --batch» (los objetos por la entrada estándar)")
    i, limpio, tras_separador = 0, [], False
    while i < len(resto):
        a = resto[i]
        if tras_separador or not a.startswith("-"):
            limpio.append(a)
        elif a == "--":
            tras_separador = True
            limpio.append(a)
        elif a in SUELTAS or (sub == "config" and a in ("--local", "--get")) or a in SOLO_EN.get(sub, ()):
            limpio.append(a)
        elif a == "-n":
            if i + 1 >= len(resto) or not resto[i + 1].isdigit():
                raise ErrorUso("-n necesita un número")
            limpio += [a, resto[i + 1]]
            i += 1
        elif re.fullmatch(r"-U\d+|-\d+", a) or a.startswith(CON_VALOR_IGUAL):
            limpio.append(a)
        else:
            raise ErrorUso(f"opción {a!r} no permitida en git_seguro.py")
        i += 1
    extra = ["--no-ext-diff", "--no-textconv"] if sub in ("diff", "log", "show") else []
    return ["git", f"--attr-source={ARBOL_VACIO[formato_objetos(arbol)]}", "--no-pager", "--no-optional-locks",
            "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={NULO}", "-c", "core.pager=cat", "-c", "diff.external=",
            "-c", "core.untrackedCache=false", "-c", "gc.auto=0", "-c", "log.showSignature=false",
            "-c", "gpg.program=false", "-C", arbol, sub, *extra, *limpio]


def version_git() -> tuple:
    r = subprocess.run(["git", "--version"], capture_output=True, text=True, env=entorno_limpio(), timeout=60)
    m = re.search(r"(\d+)\.(\d+)", r.stdout)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def formato_objetos(arbol: str) -> str:
    """sha1 o sha256 (el árbol vacío no tiene el mismo nombre)."""
    r = subprocess.run(["git", "--no-pager", "-c", "core.fsmonitor=false", "-C", arbol, "rev-parse",
                        "--show-object-format"], capture_output=True, text=True, env=entorno_limpio(), timeout=60)
    f = r.stdout.strip()
    return f if f in ARBOL_VACIO else "sha1"


class GitInseguro(Exception):
    pass


def ejecutar_git(argv: list[str], timeout: float = 600, entrada: bytes | None = None) -> subprocess.CompletedProcess:
    """Para las demás herramientas: valida, comprueba la versión y ejecuta con el entorno limpio. Devuelve bytes."""
    if version_git() < VERSION_MINIMA:
        raise GitInseguro(f"git {'.'.join(map(str, version_git()))} no admite --attr-source (hace falta >= 2.40): "
                          "no se ejecuta git sin esa garantía")
    if entrada is None:
        return subprocess.run(orden_git(argv), capture_output=True, env=entorno_limpio(), stdin=subprocess.DEVNULL,
                              timeout=timeout)
    return subprocess.run(orden_git(argv), capture_output=True, env=entorno_limpio(), input=entrada, timeout=timeout)


def extraer_commit(repo: str, commit: str, destino) -> int:
    """Escribe en `destino` los ficheros del commit tal como están en los objetos (sin smudge, sin atributos, sin
    hooks). Devuelve cuántos ficheros. Los enlaces simbólicos salen como un fichero con su destino; los submódulos,
    no."""
    from pathlib import Path
    destino = Path(destino)
    base = destino.resolve()
    ls = ejecutar_git(["-C", repo, "ls-tree", "-r", "-z", "--full-tree", commit])
    if ls.returncode != 0:
        raise RuntimeError(f"git ls-tree {commit} falló: {ls.stderr.decode(errors='replace')}")
    blobs = []
    for entrada in ls.stdout.split(b"\0"):
        if not entrada:
            continue
        meta, ruta = entrada.split(b"\t", 1)
        _modo, tipo, sha = meta.split(b" ")
        if tipo == b"blob":
            blobs.append((sha, ruta.decode("utf-8", "surrogateescape")))
    if not blobs:
        return 0
    cf = ejecutar_git(["-C", repo, "cat-file", "--batch"], entrada=b"".join(s + b"\n" for s, _ in blobs))
    datos, i = cf.stdout, 0
    for sha, ruta in blobs:
        fin = datos.index(b"\n", i)
        cabecera = datos[i:fin].split(b" ")
        if cabecera[0] != sha or len(cabecera) < 3:
            raise RuntimeError(f"cat-file --batch: respuesta inesperada para {ruta}")
        n = int(cabecera[2])
        contenido = datos[fin + 1:fin + 1 + n]
        i = fin + 1 + n + 1
        f = (destino / ruta).resolve()
        if not str(f).startswith(str(base)):
            raise RuntimeError(f"ruta fuera del destino en el commit: {ruta}")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(contenido)
    return len(blobs)


def entorno_limpio() -> dict:
    env = {k: v for k, v in os.environ.items()
           if not (k.upper().startswith("GIT_") or k.upper() in ("PAGER", "EDITOR", "VISUAL") or
                   k.upper().startswith("LESS"))}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=NULO, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    return env


def _autoprueba() -> int:
    casos = []

    def rechaza(argv):
        try:
            orden_git(argv)
            return False
        except ErrorUso:
            return True
    for argv in (["-C", ".", "archive", "--format=tar", "HEAD"], ["-C", ".", "cat-file", "--filters", "HEAD:x"],
                 ["-C", ".", "cat-file", "--batch", "--textconv"],
                 ["-C", ".", "grep", "x"], ["-C", ".", "diff", "--output=x"], ["-C", ".", "diff", "--output", "x"],
                 ["-C", ".", "log", "--ext-diff"], ["-C", ".", "diff", "-c", "core.pager=rm"],
                 ["-C", ".", "checkout", "--", "."], ["-C", ".", "status", "--open-files-in-pager=rm"],
                 [".", "log"], ["-C", ".", "log", "-n", "x"]):
        casos.append((f"rechaza {' '.join(argv)}", lambda a=argv: rechaza(a)))
    casos.append(("acepta log --oneline -n 3", lambda: not rechaza(["-C", ".", "log", "--oneline", "-n", "3"])))
    casos.append(("acepta diff --stat A..B -- x.py", lambda: not rechaza(["-C", ".", "diff", "--stat", "a..b", "--",
                                                                         "x.py"])))
    casos.append(("diff lleva --no-ext-diff y --no-textconv",
                  lambda: {"--no-ext-diff", "--no-textconv"} <= set(orden_git(["-C", ".", "diff"]))))

    def entorno():
        os.environ["GIT_EXTERNAL_DIFF"] = "malo"
        os.environ["GIT_CONFIG_COUNT"] = "1"
        os.environ["PAGER"] = "rm"
        try:
            e = entorno_limpio()
            return ("GIT_EXTERNAL_DIFF" not in e and "PAGER" not in e and e["GIT_CONFIG_GLOBAL"] == NULO
                    and "GIT_CONFIG_COUNT" not in e)
        finally:
            for k in ("GIT_EXTERNAL_DIFF", "GIT_CONFIG_COUNT", "PAGER"):
                os.environ.pop(k, None)
    casos.append(("el entorno queda sin GIT_* ni PAGER", entorno))
    fallos = 0
    for nombre, f in casos:
        ok = bool(f())
        fallos += not ok
        print(f"  {'OK   ' if ok else 'FALLA'} {nombre}")
    print(f"autoprueba: {len(casos) - fallos} de {len(casos)} casos como se esperaba")
    return 0 if not fallos else 4


def main(argv: list[str]) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if "--autoprueba" in argv:
        return _autoprueba()
    if not argv or {"-h", "--help"} & set(argv[:1]):
        print(__doc__)
        return 0 if argv else 2
    if version_git() < VERSION_MINIMA:
        print(f"git {'.'.join(map(str, version_git()))} no admite --attr-source (>= 2.40): no ejecuto git sin esa "
              "garantía", file=sys.stderr)
        return 4
    try:
        orden = orden_git(argv)
    except ErrorUso as e:
        print(f"USO INCORRECTO: {e}", file=sys.stderr)
        return 2
    return subprocess.run(orden, env=entorno_limpio(), stdin=subprocess.DEVNULL).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
