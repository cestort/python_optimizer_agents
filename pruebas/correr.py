"""Corre las pruebas de las herramientas: cada skill en su propio proceso de pytest (sus herramientas tienen módulos con
el mismo nombre, como versiones.py, y no pueden compartir un proceso).

Uso (con el Python del venv de las herramientas, instalado desde requisitos.txt):
  python pruebas/correr.py                         las cinco carpetas: preparador, red, verificador, auditor y
                                                   corrector
  python pruebas/correr.py red verificador         solo esas
  python pruebas/correr.py red -- -k oro -x        con argumentos para pytest

Variables:
  AGENTES_CLAUDE      la carpeta con agents/, skills/ y ganchos/ que se prueba. Por defecto, la raíz de este
                      repositorio; con AGENTES_CLAUDE=~/.claude se prueba una copia a mano, y con la carpeta del
                      plugin (~/.claude/plugins/cache/python-optimizer-agents/python-optimizer/<versión>), el plugin.
  AUTOPRUEBA_PUERTO   el puerto del servidor de escucha de las autopruebas del corte de red (por defecto 9031).
  PYTHON_OPTIMIZER_RECURSOS  la carpeta de descargar_recursos.py; sin ella, la autoprueba de escanear.py (auditor)
                      sale «saltada», que no es «pasa».

Las pruebas usan los puertos 9031-9035 y 9041-9049 de 127.0.0.1 y carpetas temporales. Ninguna se conecta a un servicio real.
Tardan alrededor de una hora en total (la mutación y las suites de las miniaplicaciones corren de verdad).

Códigos: 0 todas pasan · 1 alguna falla · 2 uso incorrecto · 4 no se pudo lanzar pytest.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CARPETAS = ["preparador", "red", "verificador", "auditor", "corrector"]


def main(argv: list[str]) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if {"-h", "--help"} & set(argv[: argv.index("--")] if "--" in argv else argv):
        print(__doc__)
        return 0
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    elegidas = (argv[: argv.index("--")] if "--" in argv else argv) or CARPETAS
    malas = [c for c in elegidas if c not in CARPETAS]
    if malas:
        print(f"carpetas desconocidas: {malas} (hay {CARPETAS})", file=sys.stderr)
        return 2
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    env.setdefault("AUTOPRUEBA_PUERTO", "9031")
    print(f"agentes, skills y ganchos que se prueban: {env.get('AGENTES_CLAUDE') or AQUI.parent}", flush=True)
    resultados = {}
    for carpeta in elegidas:
        d = AQUI / carpeta
        orden = [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider", "-rs",
                 "-c", str(d / "pytest.ini"), "--rootdir", str(d), str(d), *extra]
        print(f"\n=== {carpeta}: {' '.join(orden)}", flush=True)
        t0 = time.time()
        try:
            r = subprocess.run(orden, cwd=str(d), env=env)
        except OSError as e:
            print(f"no se pudo lanzar pytest: {e}", file=sys.stderr)
            return 4
        resultados[carpeta] = (r.returncode, round(time.time() - t0))
    print("\nResumen:")
    for carpeta, (codigo, segundos) in resultados.items():
        print(f"  {carpeta:<12} {'pasan' if codigo == 0 else f'FALLAN (pytest salió con {codigo})'} · {segundos} s")
    return 0 if all(c == 0 for c, _ in resultados.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
