"""Regresión del gancho Stop: los 29 casos de la verificación independiente (verif_C/gancho/stop_sim.py, copiado tal
cual en origen_verif_C/), ejecutados contra cualquier versión del gancho.

  python test_gancho_stop.py [ruta/al/fin_sin_pruebas.py]     imprime «N de 29 como se esperaba»
«bloquea*» de verif_C (las pruebas fallaron) se cuenta como «bloquea»; el mensaje propio se comprueba aparte.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
C = Path(os.environ.get("AGENTES_CLAUDE") or AQUI.parents[2] / "claude")
GANCHO_NUEVO = C / "ganchos" / "fin_sin_pruebas.py"


def cargar(gancho: Path, carpeta: Path) -> dict:
    """Ejecuta stop_sim.py (sin su __main__) apuntando a `gancho` y a una carpeta de trabajo propia."""
    fuente = (AQUI / "origen_verif_C" / "stop_sim.py").read_text(encoding="utf-8")
    fuente = fuente.replace('GANCHO = AQUI.parent / "c_copia" / "ganchos" / "fin_sin_pruebas.py"',
                            f'GANCHO = Path({str(gancho)!r})')
    fuente = fuente.replace('T = AQUI / "stop"', f'T = Path({str(carpeta)!r})')
    assert f"Path({str(gancho)!r})" in fuente and f"Path({str(carpeta)!r})" in fuente
    espacio = {"__name__": "stop_sim_verif_c", "__file__": str(AQUI / "origen_verif_C" / "stop_sim.py")}
    exec(compile(fuente, "stop_sim.py", "exec"), espacio)
    return espacio


def correr(gancho: Path) -> list[dict]:
    with tempfile.TemporaryDirectory(prefix="verif_stop_") as d:
        ns = cargar(gancho, Path(d))
        filas = []
        for nombre, esperado, f in ns["CASOS"]:
            c = f()
            obt = "bloquea" if c == 2 else "deja" if c == 0 else f"código {c}"
            filas.append({"caso": nombre, "esperado": esperado, "obtenido": obt, "ok": obt == esperado.rstrip("*")})
        return filas


def test_29_de_29():
    filas = correr(GANCHO_NUEVO)
    assert len(filas) == 29
    assert [f["caso"] for f in filas if not f["ok"]] == []


def test_mensaje_propio_si_las_pruebas_fallan():
    with tempfile.TemporaryDirectory(prefix="verif_stop_") as d:
        ns = cargar(GANCHO_NUEVO, Path(d))
        t = ns["transcripcion"]([ns["ED"], ("Bash", {"command": "python -m pytest -q"}, "error")])
        r = subprocess.run([sys.executable, str(GANCHO_NUEVO)], capture_output=True, text=True, encoding="utf-8",
                           input=json.dumps({"transcript_path": t, "cwd": str(ns["P"]), "stop_hook_active": False}))
        assert r.returncode == 2 and "fallaron después de tu última edición" in r.stderr


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    g = Path(sys.argv[1]) if len(sys.argv) > 1 else GANCHO_NUEVO
    filas = correr(g)
    for f in filas:
        if not f["ok"]:
            print(f"MAL  {f['caso']:<72} esperado {f['esperado']:<9} obtenido {f['obtenido']}")
    print(f"{g}: {sum(f['ok'] for f in filas)} de {len(filas)} como se esperaba")
