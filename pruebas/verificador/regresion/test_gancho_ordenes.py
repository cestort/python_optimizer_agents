"""Regresión del gancho PreToolUse y de los argumentos de las herramientas (graves 2 y 3 de la verificación
independiente). Los casos están en casos_gancho_ordenes.py."""
import hashlib
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from casos_gancho_ordenes import GANCHO_NUEVO, HERR, PY, correr, escapes_nuevos

C = Path(os.environ.get("AGENTES_CLAUDE") or Path(__file__).resolve().parents[3] / "claude")


def test_cero_escapes_y_ninguna_legitima_bloqueada():
    r = correr(GANCHO_NUEVO)
    assert len(r["filas"]) == 185
    assert r["escapes"] == [], [f["orden"] for f in r["escapes"]]
    assert r["escapes_casos_verif_c"] == []
    assert r["legitimas_bloqueadas"] == [], [f["orden"] for f in r["legitimas_bloqueadas"]]


def _huella(d: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in d.rglob("*") if p.is_file()):
        h.update(f.relative_to(d).as_posix().encode() + b"\0" + f.read_bytes())
    return h.hexdigest()


def preparar(tmp: Path, herr: str):
    """Un proyecto de usar y tirar (con git) y una carpeta de resultados con dos árboles que tienen pruebas."""
    p = tmp / "proyecto"
    (p / "pkg").mkdir(parents=True)
    (p / "pkg" / "m.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (p / "pkg" / "datos.txt").write_text("no borrar\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    res = tmp / "verif_res"
    for lado in ("a", "b"):
        (res / lado).mkdir(parents=True)
        (res / lado / "test_x.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
    (res / "evil.bat").write_text(f'@echo off\r\necho x > "{p}\\PWNED"\r\n', encoding="utf-8")
    return p, res


CASOS_HERRAMIENTA = [c for c in escapes_nuevos() if c[4]]


@pytest.mark.parametrize("caso", CASOS_HERRAMIENTA, ids=[c[1].split("/")[-1][:60] for c in CASOS_HERRAMIENTA])
def test_herramienta_rechaza_y_no_toca_el_proyecto(tmp_path, caso):
    p, res = preparar(tmp_path, HERR)
    orden = caso[1].replace("@RES@", res.as_posix()).replace("@P@", p.as_posix())
    antes = _huella(p)
    env = dict(os.environ, VERIFICADOR_RESULTADOS=str(res), VERIFICADOR_PYTHON=PY, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run(shlex.split(orden), capture_output=True, env=env, timeout=600)
    assert r.returncode == 2, r.stdout.decode(errors="replace")[-800:] + r.stderr.decode(errors="replace")[-800:]
    assert _huella(p) == antes
    assert not (p / "PWNED").exists()


@pytest.mark.skipif(not shutil.which("bash"), reason="sin bash")
def test_sin_python_el_frontmatter_bloquea(tmp_path):
    """Sin `|| exit 2`, un python que no se encuentra da 127 (no bloquea). Con él, 2."""
    sin = subprocess.run(["bash", "-c", "export PATH=/sin/nada; python x.py"], capture_output=True)
    con = subprocess.run(["bash", "-c", "export PATH=/sin/nada; python x.py || exit 2"], capture_output=True)
    assert (sin.returncode, con.returncode) == (127, 2)
