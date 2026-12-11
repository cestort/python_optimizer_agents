"""N4 de la segunda verificación: con --repetir, una prueba que se cuelga y se corta por el tope NO puede contar como
«passed». Proyecto cuelga_al_repetir (copiado de verif_A/r2/repetir/proyectos): test_b se cuelga al correr sola.
Bien = la línea base sale con 3 (sin medir), la repetición dice «tope agotado» y test_b no queda clasificada.
Uso: python repetir_correr.py [<carpeta de herramientas>]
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
with tempfile.TemporaryDirectory(prefix="repetir_r2_") as tmp:
    copia = Path(tmp) / "cuelga_al_repetir"
    shutil.copytree(AQUI / "repetir_proyectos" / "cuelga_al_repetir", copia)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, str(HERR / "linea_base.py"), "--python", sys.executable, "--copia", str(copia),
                        "--salida", str(copia / "_r"), "--marco", "flask", "--config", "cfg.Prueba",
                        "--motor-produccion", "sqlite", "--repetir", "2", "--semilla", "3", "--tope", "15",
                        "--arg=-o", "--arg=pythonpath=.", "--commit", "r2"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=900)
    inf = json.loads((copia / "_r" / "linea_base.json").read_text(encoding="utf-8"))
    rep = (inf.get("repeticion") or {}).get("pruebas", {})
    for n, v in rep.items():
        print(f"  {n}: {v['clase']} · {json.dumps({k: v[k] for k in v if k not in ('clase',)}, ensure_ascii=False)}")
    for s in inf.get("sin_medir", []):
        print(f"  SIN MEDIR: {s[:160]}")
    test_b = next((v for n, v in rep.items() if n.endswith("::test_b")), None)
    ok = r.returncode == 3 and (test_b is None or not test_b["clase"].startswith(("depende", "intermitente",
                                                                                  "falla siempre")))
    print(f"código {r.returncode} → {'BIEN' if ok else 'MAL'}")
sys.exit(0 if ok else 1)
