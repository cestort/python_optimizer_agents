"""¿Está OWASP ZAP en esta máquina? (fase 2, S2; decisión 1 del §9). Lo detecta y, si no está, avisa de qué se pierde
y de cómo instalarlo. NUNCA lo instala ni lo ejecuta.

  python detectar_zap.py [--salida <trabajo>/seguridad/zap.json]
  python detectar_zap.py --autoprueba

Busca en ZAP_HOME, en el PATH (zap.bat, zap.sh, zaproxy, owasp-zap) y en las carpetas habituales de Windows
(Program Files, LOCALAPPDATA\\Programs), Linux (/opt/zaproxy, /usr/share/zaproxy, snap) y macOS. La versión sale del
nombre del .jar de la instalación (zap-2.16.1.jar), sin ejecutar ZAP (llamaría a casa y necesita Java). Dice también
si hay Java (el instalador de Windows lo trae en «jre»; en Linux pide Java 17).

Aunque ZAP esté, las herramientas de este bloque todavía no lo lanzan (pendiente de probar: LIMITACIONES.md), así que
lo que aporta (inyección en marcha, rastreo de rutas olvidadas) sale NO COMPROBADO en el informe del auditor.

Códigos: 0 ZAP encontrado · 2 uso incorrecto · 3 no está (lo que aporta queda sin cubrir) · 4 fallo.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import marcha_comun as mc  # noqa: E402


def autoprueba() -> int:
    bien, mal = [], []

    def ver(nombre, cond, detalle=""):
        (bien if cond else mal).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {detalle}"), flush=True)

    with tempfile.TemporaryDirectory(prefix="autoprueba_zap_") as tmp:
        vacio = {"PATH": tmp}
        r = mc.detectar_zap(vacio)
        ver("sin ZAP: no encontrado, dice qué se pierde y cómo instalarlo",
            not r["encontrado"] and "inyección" in r["que_se_pierde"] and "zaproxy.org" in r["como_instalarlo"], r)
        inst = Path(tmp) / "ZAP"
        inst.mkdir()
        (inst / "zap.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (inst / "zap-2.16.1.jar").write_bytes(b"PK")
        r = mc.detectar_zap({"PATH": tmp, "ZAP_HOME": str(inst)})
        ver("con ZAP_HOME: encontrado con su versión, sin Java en el PATH", r["encontrado"] and r["version"] == "2.16.1"
            and r["java"] is False, r)
        ver("encontrado no quiere decir que se lance: se_lanza false y la nota lo dice",
            r["se_lanza"] is False and "pendiente de probar" in r["nota"], r)
        r = mc.detectar_zap({"PATH": str(inst)})
        ver("en el PATH: encontrado", r["encontrado"] and r["lanzador"].endswith("zap.sh"), r)
        (inst / "jre").mkdir()
        r = mc.detectar_zap({"PATH": tmp, "ZAP_HOME": str(inst)})
        ver("con el jre del instalador: hay Java", r["java"] is True, r)
        otra = Path(tmp) / "otra"
        otra.mkdir()
        (otra / "LEEME.txt").write_text("no es ZAP", encoding="utf-8")
        r = mc.detectar_zap({"PATH": str(otra), "ZAP_HOME": str(otra)})
        ver("rompe: una carpeta sin lanzador ni .jar no cuenta como ZAP", not r["encontrado"], r)
    print(f"autoprueba de detectar_zap: {len(bien)} bien, {len(mal)} mal")
    print("autoprueba de detectar_zap:", "BIEN" if not mal else f"FALLA ({len(mal)})")
    return 0 if not mal else 4


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--salida")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    r = mc.detectar_zap()
    if a.salida:
        mc.escribir_json(a.salida, r)
    if r["encontrado"]:
        print(f"ZAP encontrado en {r['carpeta']} (versión {r['version'] or 'desconocida'}; Java: "
              f"{'sí' if r['java'] else 'no se ve'})")
        print(f"  {r['nota']}")
        return 0
    print("ZAP no está instalado.")
    print(f"  Se pierde: {r['que_se_pierde']}.")
    print(f"  Cómo instalarlo, si quieres: {r['como_instalarlo']}")
    print("  No se instala solo. El informe del auditor lo repite en lo no cubierto.")
    return 3


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(4)
