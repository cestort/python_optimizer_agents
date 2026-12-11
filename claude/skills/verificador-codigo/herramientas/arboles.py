"""Saca el antes y el después a la carpeta del verificador, sin escribir nada en el proyecto.

Uso:
  arboles.py --repo REPO --base COMMIT (--cabeza COMMIT | --trabajo) --destino CARPETA
  arboles.py --antes-dir ARBOL_A --despues-dir ARBOL_B --destino CARPETA
  arboles.py --autoprueba

Deja CARPETA/antes y CARPETA/despues:
- de un commit, con `ls-tree` + `cat-file --batch` por git_seguro (lee los objetos tal cual: no crea worktree, ni
  índice, ni ramas, y no ejecuta ningún filtro smudge del repositorio; `git archive` sí lo ejecutaba);
- con --trabajo, el árbol de trabajo tal como está (con lo no confirmado), copiado sin .git, entornos ni cachés;
- con --antes-dir/--despues-dir, copia de esas carpetas.
Imprime de qué commit sale cada lado y comprueba al final que el .git del repositorio no cambió.

Todas las demás herramientas trabajan sobre estas copias (si les das otra ruta, copian ellas).

Códigos: 0 · 2 uso · 4 git falló o el .git cambió.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from comun import (validar_argv, BIEN, FALLO, USO, autoprueba, carpeta_temporal, copiar_arbol, escribir_json, huella_arbol,
                   preparar_consola, salir)


def commit_de(repo: Path, ref: str) -> str:
    from git_seguro import GitInseguro, ejecutar_git
    try:
        p = ejecutar_git(["-C", str(repo), "rev-parse", ref], timeout=60)
    except GitInseguro as e:
        salir(FALLO, str(e))
    if p.returncode != 0:
        salir(FALLO, f"git rev-parse {ref} falló: {p.stderr.decode(errors='replace').strip()}")
    return p.stdout.decode().strip()


def sacar(destino: Path, repo: Path | None = None, base: str | None = None, cabeza: str | None = None,
          trabajo: bool = False, antes_dir: Path | None = None, despues_dir: Path | None = None) -> dict:
    destino.mkdir(parents=True, exist_ok=True)
    info = {}
    if repo:
        git_antes = huella_arbol(repo / ".git", {"objects"})
        info["base"] = commit_de(repo, base)
        copiar_arbol(repo, destino / "antes", commit=info["base"])
        if trabajo:
            info["cabeza"] = f"árbol de trabajo sobre {commit_de(repo, 'HEAD')}"
            copiar_arbol(repo, destino / "despues")
        else:
            info["cabeza"] = commit_de(repo, cabeza)
            copiar_arbol(repo, destino / "despues", commit=info["cabeza"])
        cambiado = [k for k in set(git_antes) | set(huella_arbol(repo / ".git", {"objects"}))
                    if git_antes.get(k) != huella_arbol(repo / ".git", {"objects"}).get(k)]
        info["git_cambiado"] = sorted(cambiado)
    else:
        info["base"], info["cabeza"] = str(antes_dir), str(despues_dir)
        copiar_arbol(antes_dir, destino / "antes")
        copiar_arbol(despues_dir, destino / "despues")
    info["antes"], info["despues"] = str(destino / "antes"), str(destino / "despues")
    return info


def _autoprueba():
    tmp = carpeta_temporal("arboles")
    repo = tmp / "repo"
    repo.mkdir()

    def git(*a):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=prueba", "-c", "user.email=prueba@ejemplo.invalid",
                        *a], capture_output=True, check=True)
    git("init", "-q")
    (repo / "m.py").write_text("x = 1\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "uno")
    (repo / "m.py").write_text("x = 2\n", encoding="utf-8")
    git("commit", "-qam", "dos")
    (repo / "m.py").write_text("x = 3\n", encoding="utf-8")       # sin confirmar
    i1 = sacar(tmp / "s1", repo, "HEAD~1", "HEAD")
    i2 = sacar(tmp / "s2", repo, "HEAD~1", trabajo=True)

    def leer(p):
        return p.read_text(encoding="utf-8").strip()
    autoprueba([
        ("commit a commit: antes x = 1, después x = 2",
         lambda: leer(tmp / "s1/antes/m.py") == "x = 1" and leer(tmp / "s1/despues/m.py") == "x = 2"),
        ("con --trabajo: después x = 3 (lo no confirmado)", lambda: leer(tmp / "s2/despues/m.py") == "x = 3"),
        ("sin .git en las copias", lambda: not (tmp / "s2/despues/.git").exists()),
        ("el .git del repositorio no cambió", lambda: not i1["git_cambiado"] and not i2["git_cambiado"]),
    ])


def main(argv):
    if "--autoprueba" in argv:
        _autoprueba()
    if {"-h", "--help"} & set(argv):
        print(__doc__)
        return BIEN
    validar_argv(argv)

    def op(n, d=None):
        return argv[argv.index(n) + 1] if n in argv and argv.index(n) + 1 < len(argv) else d

    if not op("--destino") or not ((op("--repo") and op("--base") and (op("--cabeza") or "--trabajo" in argv))
                                   or (op("--antes-dir") and op("--despues-dir"))):
        print(__doc__)
        return USO
    info = sacar(Path(op("--destino")).resolve(), Path(op("--repo")) if op("--repo") else None, op("--base"),
                 op("--cabeza"), "--trabajo" in argv, Path(op("--antes-dir")) if op("--antes-dir") else None,
                 Path(op("--despues-dir")) if op("--despues-dir") else None)
    print(f"antes:   {info['antes']}  (de {info['base']})")
    print(f"después: {info['despues']}  (de {info['cabeza']})")
    escribir_json(Path(op("--destino")) / "arboles.json", info)
    if info.get("git_cambiado"):
        print(f"AVISO: el .git del repositorio cambió durante la extracción: {info['git_cambiado'][:10]}")
        return FALLO
    return BIEN


if __name__ == "__main__":
    preparar_consola()
    sys.exit(main(sys.argv[1:]))
