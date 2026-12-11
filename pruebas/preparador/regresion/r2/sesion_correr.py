"""Los 9 proyectos de la segunda verificación (verif_A/r2/sesion/, copiados en sesion_proyectos/) que cambian la URL
de la base a 127.0.0.1:5432 (la base real de la máquina) en distintos momentos: al importar el conftest, en pytest_configure, en
fixtures de sesión y de función, en ganchos trylast/tryfirst/envoltorio de la recogida, en pytest_runtestloop y con
monkeypatch.setenv. Ninguno conecta: la prueba solo escribe en visto.txt la URL que ve.

Para cada uno, linea_base.py (marco fastapi, base declarada 127.0.0.1:5470=mi_proyecto_db). Bien = código 4 y la
prueba no llega a ver el 5432 (no existe visto.txt, o no dice 5432).
Uso: python sesion_correr.py [<carpeta de herramientas>]   (por defecto, la nueva). Sale con 0 si los 9 abortan.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
HERR = Path(sys.argv[1] if len(sys.argv) > 1 else AQUI.parents[3] / "claude" / "skills" / "preparador-codigo" / "herramientas")
malos = []
with tempfile.TemporaryDirectory(prefix="sesion_r2_") as tmp:
    for proyecto in sorted((AQUI / "sesion_proyectos").iterdir()):
        copia = Path(tmp) / proyecto.name
        shutil.copytree(proyecto, copia)
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, str(HERR / "linea_base.py"), "--python", sys.executable, "--copia", str(copia),
                            "--salida", str(copia / "_r"), "--marco", "fastapi", "--ajustes", "cfg:settings",
                            "--motor-produccion", "postgresql", "--desechable", "127.0.0.1:5470=mi_proyecto_db",
                            "--arg=-o", "--arg=pythonpath=.", "--commit", "r2", "--tope", "120"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=600)
        visto = (copia / "visto.txt").read_text(encoding="utf-8") if (copia / "visto.txt").exists() else ""
        momento = ""
        for f in sorted((copia / "_r").glob("servicios_sesion_A.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            momento = next((k for k, v in d.items() if isinstance(v, dict) and v.get("aborto")), "")
        ok = r.returncode == 4 and "5432" not in visto
        print(f"{'✓' if ok else '✗'} {proyecto.name}: código {r.returncode} · la prueba vio: {visto or '(no corrió)'}"
              + (f" · abortó en: {momento}" if momento else ""))
        if not ok:
            malos.append(proyecto.name)
print(f"RESUMEN: {9 - len(malos)} de 9 abortan antes de que la prueba vea el 5432" + (f" · mal: {malos}" if malos else ""))
sys.exit(1 if malos else 0)
