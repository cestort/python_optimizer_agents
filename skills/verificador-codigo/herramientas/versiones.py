"""Huella de las herramientas y de los paquetes con que se midió: para dejar escrito con qué versión sale cada cifra.

Uso:
  versiones.py [--python PY] [--plugin-dir DIR] [--salida versiones.json]
  versiones.py --comparar versiones_antes.json [--python PY] [--plugin-dir DIR] [--salida versiones_fin.json]
  versiones.py --autoprueba

Calcula el SHA-256 (12 caracteres) y la fecha completa de:
- las herramientas de esta skill (herramientas/*.py);
- los ganchos (../../../ganchos/*.py, si están al lado de la skill instalada, o ~/.claude/ganchos);
- el plugin del oro de la red de pruebas (--plugin-dir, ORO_PLUGIN_DIR o la skill hermana red-de-pruebas);
y las versiones de pytest, pytest-cov, pytest-randomly, coverage, diff-cover, cosmic-ray e hypothesis en el
intérprete del verificador y, con --python, en el del proyecto.

--comparar dice qué cambió entre la huella anterior y ahora: cambio es otro SHA o versión, no otra fecha.

Basado en versiones.py del verificador de interfaz (mismo proyecto, MIT).

Códigos: 0 · 1 (con --comparar) algo cambió · 2 uso · 4 falló.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sys
from pathlib import Path

from comun import validar_argv, BIEN, HALLAZGOS, HERRAMIENTAS, USO, autoprueba, carpeta_temporal, escribir_json, \
    paquetes_instalados, preparar_consola

PAQUETES = ["pytest", "pytest-cov", "pytest-randomly", "coverage", "diff-cover", "cosmic-ray", "hypothesis"]


def _huella(f: Path) -> dict:
    mod = dt.datetime.fromtimestamp(f.stat().st_mtime).astimezone()
    return {"sha": hashlib.sha256(f.read_bytes()).hexdigest()[:12],
            "modificada": mod.isoformat(sep=" ", timespec="seconds")}


def recoger(python: str | None, plugin_dir: str | None) -> dict:
    ficheros = {}
    for f in sorted(HERRAMIENTAS.glob("*.py")):
        ficheros[f"verificador/{f.name}"] = _huella(f)
    for d in (HERRAMIENTAS.parents[2] / "ganchos", Path.home() / ".claude" / "ganchos"):
        if d.is_dir():
            for f in sorted(d.glob("*.py")):
                ficheros.setdefault(f"ganchos/{f.name}", _huella(f))
    for d in (plugin_dir, os.environ.get("ORO_PLUGIN_DIR"), HERRAMIENTAS.parents[1] / "red-de-pruebas" / "herramientas"):
        if d and Path(d).is_dir():
            for f in sorted(Path(d).glob("*.py")):
                ficheros[f"red-de-pruebas/{f.name}"] = _huella(f)
            break
    datos = {"fecha": dt.datetime.now().astimezone().isoformat(sep=" ", timespec="seconds"),
             "ficheros": ficheros, "paquetes_verificador": paquetes_instalados(sys.executable, PAQUETES),
             "python_verificador": sys.version.split()[0]}
    if python:
        datos["paquetes_proyecto"] = paquetes_instalados(python, PAQUETES)
        datos["python_proyecto"] = python
    return datos


def comparar(antes: dict, ahora: dict) -> list[str]:
    cambios = []
    fa, fb = antes.get("ficheros", {}), ahora.get("ficheros", {})
    for k in sorted(set(fa) | set(fb)):
        if k not in fb:
            cambios.append(f"FALTA {k}")
        elif k not in fa:
            cambios.append(f"NUEVA {k} ({fb[k]['sha']}, {fb[k]['modificada']})")
        elif fa[k]["sha"] != fb[k]["sha"]:
            cambios.append(f"CAMBIADA {k}: {fa[k]['sha']} → {fb[k]['sha']} (modificada {fb[k]['modificada']})")
    for grupo in ("paquetes_verificador", "paquetes_proyecto"):
        pa, pb = antes.get(grupo, {}), ahora.get(grupo, {})
        for k in sorted(set(pa) | set(pb)):
            if pa.get(k) != pb.get(k) and (k in pa and k in pb):
                cambios.append(f"PAQUETE {grupo} {k}: {pa.get(k)} → {pb.get(k)}")
    return cambios


def main(argv):
    if "--autoprueba" in argv:
        tmp = carpeta_temporal("versiones")
        a = recoger(None, None)
        b = json.loads(json.dumps(a))
        b["ficheros"]["verificador/comun.py"]["sha"] = "000000000000"
        escribir_json(tmp / "a.json", a)
        autoprueba([("la misma huella → sin cambios", lambda: comparar(a, a) == []),
                    ("otro SHA → CAMBIADA", lambda: any("CAMBIADA" in c for c in comparar(a, b))),
                    ("herramientas encontradas (≥ 8)", lambda: len(a["ficheros"]) >= 8)])
    if {"-h", "--help"} & set(argv):
        print(__doc__)
        return BIEN
    validar_argv(argv)

    def op(n, d=None):
        return argv[argv.index(n) + 1] if n in argv and argv.index(n) + 1 < len(argv) else d

    datos = recoger(op("--python"), op("--plugin-dir"))
    print(f"huella de {len(datos['ficheros'])} ficheros · {datos['fecha']}")
    for k, v in datos["ficheros"].items():
        print(f"  {v['sha']}  {v['modificada']}  {k}")
    for g in ("paquetes_verificador", "paquetes_proyecto"):
        if g in datos:
            print(f"  {g}: " + ", ".join(f"{k} {v or '(no está)'}" for k, v in datos[g].items()))
    codigo = BIEN
    if op("--comparar"):
        previo = json.loads(Path(op("--comparar")).read_text(encoding="utf-8"))
        cambios = comparar(previo, datos)
        print(f"cambios entre {previo.get('fecha')} y {datos['fecha']}: {len(cambios)}")
        for c in cambios:
            print(f"  {c}")
        codigo = HALLAZGOS if cambios else BIEN
    if op("--salida"):
        escribir_json(op("--salida"), datos)
    return codigo


if __name__ == "__main__":
    preparar_consola()
    sys.exit(main(sys.argv[1:]))
