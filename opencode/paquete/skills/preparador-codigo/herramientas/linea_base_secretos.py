"""Línea base de secretos de la COPIA del proyecto con detect-secrets, sin imprimir nunca un secreto.

  python linea_base_secretos.py --copia <copia del proyecto> --salida <trabajo>/seguridad/secretos.baseline
                                [--detect-secrets <ejecutable>]
  python linea_base_secretos.py --autoprueba

Lanza `detect-secrets scan --all-files --no-verify --exclude-files <carpetas que no son del proyecto> .` desde la
copia, con PYTHONUTF8=1, y guarda su salida (el formato estándar de línea base de detect-secrets) FUERA de la copia.
  - --all-files: sin él, en un repositorio git solo mira lo que está en seguimiento;
  - --no-verify: sin él, detect-secrets comprueba algunos secretos contra el servicio de su proveedor (por red);
  - PYTHONUTF8=1: sin él, en Windows abre los ficheros en cp1252 y salta EN SILENCIO los que no decodifican.
Después comprueba qué ficheros de texto no pudo leer como UTF-8 (detect-secrets los salta sin avisar): van a
«no_leidos» y dan código 3.

Por pantalla solo salen fichero, línea y tipo. La línea base lleva, como la de detect-secrets, el SHA-1 de cada
secreto («hashed_secret»), no su valor; con un secreto corto ese SHA-1 permite adivinarlo, así que la línea base no se
pega en informes ni se lee entera en una conversación con un modelo.

Códigos: 0 sin secretos · 1 hay secretos en la copia (nombra los ficheros; no se leen) · 2 uso · 3 algún fichero sin
leer (manda sobre el 1) · 4 detect-secrets falló.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
VERSION = "0.2.0-s1"
EXCLUIDAS = [".git", ".hg", ".svn", "venv", ".venv", ".tox", ".nox", "node_modules", "__pycache__", ".mypy_cache",
             ".pytest_cache", ".ruff_cache", "site-packages", ".eggs"]


def detect_secrets_por_defecto() -> str:
    exe = Path(sys.executable).parent / ("detect-secrets.exe" if os.name == "nt" else "detect-secrets")
    return str(exe) if exe.exists() else (shutil.which("detect-secrets") or str(exe))


def carpetas_excluidas(copia: Path) -> list[str]:
    """Las de la lista y toda carpeta con pyvenv.cfg (un entorno virtual con cualquier nombre), relativas."""
    out = []
    for actual, carpetas, _ in os.walk(copia):
        quedan = []
        for c in carpetas:
            d = Path(actual) / c
            if c in EXCLUIDAS or (d / "pyvenv.cfg").exists():
                out.append(d.relative_to(copia).as_posix())
            else:
                quedan.append(c)
        carpetas[:] = quedan
    return sorted(out)


def no_leidos(copia: Path, excluidas: list[str]) -> list[str]:
    malos = []
    for actual, carpetas, ficheros in os.walk(copia):
        rel_actual = Path(actual).relative_to(copia).as_posix()
        carpetas[:] = [c for c in carpetas if (f"{rel_actual}/{c}" if rel_actual != "." else c) not in excluidas]
        for f in ficheros:
            datos = (Path(actual) / f).read_bytes()
            try:
                datos.decode("utf-8")
            except UnicodeDecodeError:
                if b"\0" not in datos[:8192]:
                    malos.append((Path(actual) / f).relative_to(copia).as_posix())
    return sorted(malos)


def linea_base(copia: Path, salida: Path, exe: str) -> dict:
    copia = copia.resolve()       # sin nombres cortos 8.3 de Windows (USUARI~1): descuadran sus rutas relativas
    excluidas = carpetas_excluidas(copia)
    # detect-secrets da las rutas con el separador del sistema: en Windows, «venv\ajeno.py»
    sep = r"[/\\]"
    regex = "|".join("(^|" + sep + ")" + re.escape(e).replace("/", sep) + sep
                     for e in sorted(set(EXCLUIDAS) | set(excluidas)))
    orden = [exe, "scan", "--all-files", "--no-verify", "--exclude-files", regex, "."]
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    for k in [k for k in env if k.upper().endswith("_PROXY")]:
        del env[k]
    try:
        p = subprocess.run(orden, cwd=str(copia), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env, timeout=1800)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"codigo": 4, "error": f"{type(e).__name__}: {e}", "orden": orden}
    if p.returncode != 0:
        return {"codigo": 4, "error": f"detect-secrets salió con {p.returncode}: {p.stderr.strip()[-300:]}",
                "orden": orden}
    try:
        base = json.loads(p.stdout)
    except ValueError as e:
        return {"codigo": 4, "error": f"la salida de detect-secrets no es JSON: {e}", "orden": orden}
    if any("verification" in str(f.get("path", "")) for f in base.get("filters_used", [])):
        return {"codigo": 4, "error": "la línea base trae un filtro de verificación por red: no se usa", "orden": orden}
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(json.dumps(base, indent=2) + "\n", encoding="utf-8", newline="\n")
    encontrados = [{"fichero": f.replace("\\", "/"), "linea": s.get("line_number"), "tipo": s.get("type")}
                   for f, lista in sorted(base.get("results", {}).items()) for s in lista]
    sin_leer = no_leidos(copia, excluidas)
    codigo = 3 if sin_leer else 1 if encontrados else 0
    return {"codigo": codigo, "orden": ["detect-secrets", *orden[1:]], "version": base.get("version"),
            "excluidas": excluidas, "secretos": encontrados, "no_leidos": sin_leer,
            "linea_base": salida.name}


def imprimir(r: dict) -> None:
    if r.get("error"):
        print(f"Código 4: {r['error']}", file=sys.stderr)
        return
    print(f"Línea base de secretos (detect-secrets {r.get('version')}): {len(r['secretos'])} posibles secretos")
    for s in r["secretos"]:
        print(f"  {s['fichero']}:{s['linea']} · {s['tipo']}")
    for f in r["no_leidos"]:
        print(f"  SIN LEER (no es UTF-8; detect-secrets lo salta): {f}")
    print({0: "Código 0: sin secretos.", 1: "Código 1: hay posibles secretos (solo se nombran; no se leen).",
           3: "Código 3: algún fichero quedó sin leer."}[r["codigo"]])


def autoprueba() -> int:
    falso = "valor-inventado-para-la-autoprueba-91"       # sin formato de ningún proveedor
    fallos, bien = [], []

    def comprobar(nombre, cond, detalle=""):
        (bien if cond else fallos).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {detalle}"), flush=True)

    exe = detect_secrets_por_defecto()
    with tempfile.TemporaryDirectory(prefix="autoprueba_secretos_") as tmp:
        copia = Path(tmp) / "copia"           # sin resolver a propósito: en Windows, con nombre corto 8.3
        (copia / "venv").mkdir(parents=True)
        (copia / "venv" / "pyvenv.cfg").write_text("home = x\n", encoding="utf-8")
        (copia / "venv" / "ajeno.py").write_text(f'password = "{falso}"\n', encoding="utf-8")
        (copia / "ajustes.py").write_text(f'# Configuración (Á)\npassword = "{falso}"\n', encoding="utf-8")
        (copia / "notas.txt").write_bytes("caf\xe9\n".encode("latin-1"))
        salida = Path(tmp) / "trabajo" / "secretos.baseline"
        r = linea_base(copia, salida, exe)
        comprobar("encuentra el secreto de ajustes.py (UTF-8 con «Á»: sin PYTHONUTF8 se saltaba en Windows)",
                  any(s["fichero"] == "ajustes.py" and s["linea"] == 2 for s in r.get("secretos", [])), str(r)[:300])
        comprobar("no mira el venv del proyecto", not any(s["fichero"].startswith("venv") for s in r.get("secretos", [])))
        comprobar("el fichero que no es UTF-8 sale en no_leidos y da 3", r.get("no_leidos") == ["notas.txt"]
                  and r.get("codigo") == 3, str(r.get("no_leidos")))
        texto = salida.read_text(encoding="utf-8") if salida.exists() else ""
        comprobar("la línea base no lleva el valor del secreto", bool(texto) and falso not in texto)
        comprobar("la línea base se escribe fuera de la copia", not any(copia.rglob("*.baseline")))
        comprobar("--no-verify: sin filtro de verificación por red",
                  "verification" not in json.dumps(json.loads(texto).get("filters_used", [])) if texto else False)
        p = subprocess.run([sys.executable, __file__, "--copia", str(copia), "--salida", str(Path(tmp) / "b2.baseline")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        comprobar("por pantalla no sale el valor", falso not in p.stdout + p.stderr and p.returncode == 3,
                  f"código {p.returncode}")
        (copia / "notas.txt").unlink()
        (copia / "ajustes.py").write_text("DEBUG = False\n", encoding="utf-8")
        r = linea_base(copia, Path(tmp) / "b3.baseline", exe)
        comprobar("copia sin secretos → 0", r.get("codigo") == 0, str(r)[:200])
        r = linea_base(copia, Path(tmp) / "b4.baseline", str(Path(tmp) / "no-hay-detect-secrets.exe"))
        comprobar("sin detect-secrets → 4 (nunca 0)", r.get("codigo") == 4)
    print(f"autoprueba de linea_base_secretos.py: {len(bien)} bien, {len(fallos)} mal →", "BIEN" if not fallos else "MAL")
    return 0 if not fallos else 4


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--copia")
    ap.add_argument("--salida")
    ap.add_argument("--detect-secrets", dest="exe")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not a.copia or not a.salida:
        ap.print_usage()
        return 2
    copia, salida = Path(a.copia).resolve(), Path(a.salida).resolve()
    if not copia.is_dir():
        print(f"la copia no es una carpeta: {copia}", file=sys.stderr)
        return 2
    try:
        salida.relative_to(copia)
        print("--salida no puede estar dentro de la copia", file=sys.stderr)
        return 2
    except ValueError:
        pass
    r = linea_base(copia, salida, a.exe or detect_secrets_por_defecto())
    imprimir(r)
    return r["codigo"]


if __name__ == "__main__":
    sys.exit(main())
