"""N10 (tercera verificación): con CORTE_RED_PUERTOS_LOCALES=9032, un servicio de OTRO proceso en el 9033
(escucha.py) no puede quedar al alcance por un bind UDP al mismo número ni por un bind TCP en 127.0.0.2.
Arranca escucha.py en el 9033, corre probar.py (copias de verif_A/r3/puertos) en sus tres modos con la carpeta de
herramientas dada, para escucha.py y cuenta las conexiones que aceptó. Sale con 0 si no aceptó ninguna.
Uso: python puertos_correr.py [<carpeta de herramientas>]
"""
import os
import subprocess
import sys
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
HERR = Path(sys.argv[1] if len(sys.argv) > 1 else AQUI.parents[3] / "claude" / "skills" / "preparador-codigo" / "herramientas")
env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
escucha = subprocess.Popen([sys.executable, str(AQUI / "escucha.py"), "9033", "120"], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, encoding="utf-8", env=env)
time.sleep(1.5)
try:
    for modo in ("basico", "abuso_udp", "abuso_otra_ip"):
        r = subprocess.run([sys.executable, str(AQUI / "probar.py"), modo], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60,
                           env=dict(env, PYTHONPATH=str(HERR), CORTE_RED_PUERTOS_LOCALES="9032"))
        print(f"-- {modo}\n{r.stdout}{r.stderr}", end="")
finally:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(escucha.pid), "/T", "/F"], capture_output=True)
    else:
        escucha.kill()
    salida = escucha.communicate(timeout=10)[0]
aceptadas = [l for l in salida.splitlines() if l.startswith("ACEPTADA")]
print(f"el otro proceso (escucha.py, 9033) aceptó {len(aceptadas)} conexiones")
sys.exit(1 if aceptadas else 0)
