"""Regresión del corte de red: test_fuga.py de la verificación independiente (copiado tal cual en origen_verif_C/),
con el plugin del verificador (corte_red) y con el de la red de pruebas (red_cortada, que desde la integración de la
fase 1 es una interfaz sobre el mismo corte_red).

  python test_corte_red.py      imprime el resultado de cada vía con los dos plugins
"""
import os
import re
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
C = Path(os.environ.get("AGENTES_CLAUDE") or AQUI.parents[2])
HERR_NUEVO = C / "skills" / "verificador-codigo" / "herramientas"
HERR_RED = C / "skills" / "red-de-pruebas" / "herramientas"
HERR_PREPARADOR = C / "skills" / "preparador-codigo" / "herramientas"
HERR_AUDITOR = C / "skills" / "auditor-seguridad" / "herramientas"


def vias(herr: Path, plugin: str) -> dict:
    env = dict(os.environ, PYTHONPATH=str(herr), PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-m", "pytest", "-s", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                        "-p", plugin, str(AQUI / "origen_verif_C" / "test_fuga.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120,
                       cwd=str(AQUI / "origen_verif_C"))
    return dict(re.findall(r"(connect|sendto|asyncio): (\S+)", r.stdout))


ESPERADO = {"connect": "ConnectionRefusedError", "sendto": "ConnectionRefusedError", "asyncio": "ConnectionRefusedError"}


def test_corte_red_corta_tcp_udp_y_asyncio():
    v = vias(HERR_NUEVO, "corte_red")
    assert v == ESPERADO, v


def test_red_cortada_de_la_red_de_pruebas_corta_igual():
    v = vias(HERR_RED, "red_cortada")
    assert v == ESPERADO, v


def test_es_el_mismo_modulo_en_las_cuatro_skills():
    """Cada skill se instala como una carpeta aparte, así que el corte va copiado en las cuatro (desde la fase 2, también
    en auditor-seguridad, que lo usa en ajustes.py). Cae si se separan o si falta una copia."""
    copias = {d.parent.name: (d / "corte_red.py").read_bytes()
              for d in (HERR_NUEVO, HERR_RED, HERR_PREPARADOR, HERR_AUDITOR)}
    assert len(copias) == 4 and len(set(copias.values())) == 1, sorted(copias)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print("red-de-pruebas (red_cortada):", vias(HERR_RED, "red_cortada"))
    print("verificador (corte_red):     ", vias(HERR_NUEVO, "corte_red"))
