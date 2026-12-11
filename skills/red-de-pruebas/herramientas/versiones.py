"""versiones: versión y sha256 de cada herramienta de la red de pruebas (para las huellas de `red.py --rehacer`).

Uso:
    python versiones.py            # imprime el JSON
    python versiones.py --autoprueba | --help

Códigos: 0 bien; 1 autoprueba mal; 2 uso.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))


def versiones() -> dict:
    """{herramienta.py: {"version": "x.y.z" | None, "sha256": "..."}} de todos los .py de esta carpeta."""
    salida = {}
    for nombre in sorted(os.listdir(AQUI)):
        if not nombre.endswith(".py"):
            continue
        with open(os.path.join(AQUI, nombre), "rb") as f:
            datos = f.read()
        m = re.search(rb'^VERSION\s*=\s*"([^"]+)"', datos, re.M)
        salida[nombre] = {"version": m.group(1).decode() if m else None,
                          "sha256": hashlib.sha256(datos).hexdigest()}
    return salida


def autoprueba() -> int:
    v = versiones()
    fallos = []
    if v.get("oro_plugin.py", {}).get("version") is None or "red.py" not in v:
        fallos.append(f"faltan herramientas o versiones: {sorted(v)}")
    if v != versiones():
        fallos.append("dos lecturas seguidas no coinciden")
    for f in fallos:
        print("FALLO:", f)
    print("autoprueba de versiones: " + ("BIEN" if not fallos else f"{len(fallos)} fallo(s)"))
    return 0 if not fallos else 1


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv and argv[0] == "--autoprueba":
        return autoprueba()
    if argv:
        print("uso: versiones.py [--autoprueba | --help]", file=sys.stderr)
        return 2
    print(json.dumps(versiones(), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
