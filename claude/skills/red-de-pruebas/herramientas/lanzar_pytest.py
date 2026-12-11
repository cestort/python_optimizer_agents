"""lanzar_pytest: ejecuta pytest como `python -m pytest`, pero con esta carpeta y las bibliotecas extra AL FINAL
de sys.path.

Sirve para usar pytest, pytest-cov, pytest-django, hypothesis o freezegun de una carpeta aparte (`--lib`, creada con
`pip install --target`) con el entorno virtual de un proyecto que no los tiene, sin instalar nada en él y sin que
nuestras versiones tapen las del proyecto: lo que el proyecto ya trae gana siempre.

Uso:
    python lanzar_pytest.py [--lib CARPETA]... -- [argumentos de pytest]
    python lanzar_pytest.py --autoprueba | --help

Códigos (los comunes): 0 todo pasa; 1 alguna prueba falla; 2 uso incorrecto (de pytest o de oro_plugin);
3 sin medir (ninguna prueba recogida, u oro incompleto según oro_plugin); 4 entorno (error al recoger o importar,
error interno, pytest no se puede importar). La tabla está en `TABLA`; `LANZAR_PYTEST_OPCIONES=--crudo` la desactiva.
"""
from __future__ import annotations

import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))


def preparar_ruta(libs: list[str]) -> None:
    # como `python -m pytest`: el directorio actual delante
    if sys.path and os.path.abspath(sys.path[0]) == AQUI:
        sys.path[0] = os.getcwd()
    else:
        sys.path.insert(0, os.getcwd())
    for extra in [AQUI, *libs]:
        extra = os.path.abspath(extra)
        if extra not in sys.path:
            sys.path.append(extra)


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv and argv[0] == "--autoprueba":
        return autoprueba()
    libs = []
    while argv and argv[0] == "--lib":
        if len(argv) < 2:
            print("falta la carpeta tras --lib", file=sys.stderr)
            return 2
        libs.append(argv[1])
        argv = argv[2:]
    if argv and argv[0] == "--":
        argv = argv[1:]
    preparar_ruta(libs)
    try:
        import pytest
    except ImportError as exc:
        print(f"lanzar_pytest: no se puede importar pytest: {exc}", file=sys.stderr)
        return 4
    try:
        crudo = int(pytest.main(argv))
    except BaseException as exc:  # noqa: BLE001 (pytest se cayó al cerrar la sesión: INTERNALERROR)
        if getattr(sys.modules.get("red_cortada"), "SALIDA_PROPIA", None) == 3:
            print("lanzar_pytest: pytest se cayó al cerrar la sesión, pero el corte de red ya lo había quitado el "
                  f"proyecto (CORTE QUITADO POR EL PROYECTO): lo medido no vale (3). Error: {type(exc).__name__}: "
                  f"{exc}")
            return 3
        print(f"lanzar_pytest: pytest se cayó: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 4
    if "--crudo" in os.environ.get("LANZAR_PYTEST_OPCIONES", ""):
        return crudo
    return traducir(crudo)


# Traducción de los códigos de pytest a los comunes (README, «Códigos de salida»):
#   pytest 0 (todo pasa)                      -> 0
#   pytest 1 (alguna prueba falla)            -> 1  (hallazgos)
#   pytest 2 (interrumpido: error al recoger o importar, Ctrl+C, pytest.exit) -> 4 (entorno)
#   pytest 3 (error interno)                  -> 4  (entorno)
#   pytest 4 (uso incorrecto de pytest)       -> 2  (uso)
#   pytest 5 (no se recogió ninguna prueba)   -> 3  (sin medir)
# Excepción: si oro_plugin fijó su propia salida (2 = uso incorrecto del plugin, 3 = oro sin completar), manda esa;
# y si red_cortada vio que el proyecto quitó el corte de red, sale 3 (sin medir) sea cual sea el resultado.
# Con LANZAR_PYTEST_OPCIONES=--crudo se devuelve el código de pytest sin traducir.
TABLA = {0: 0, 1: 1, 2: 4, 3: 4, 4: 2, 5: 3}


def traducir(crudo: int) -> int:
    propia = getattr(sys.modules.get("oro_plugin"), "SALIDA_PROPIA", None)
    if propia in (2, 3) and crudo == propia:
        return propia
    # red_cortada: el proyecto quitó el corte durante la sesión → lo medido no vale (3)
    if getattr(sys.modules.get("red_cortada"), "SALIDA_PROPIA", None) == 3:
        return 3
    return TABLA.get(crudo, 4)


def autoprueba() -> int:
    import subprocess
    import tempfile

    fallos = []
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "test_lanzador.py"), "w", encoding="utf-8") as f:
            f.write("import os, sys\n\ndef test_cwd_delante():\n    assert os.path.abspath(sys.path[0]) == "
                    "os.getcwd()\n\ndef test_herramientas_al_final():\n    import oro_plugin\n    assert "
                    "sys.path.index(os.path.dirname(oro_plugin.__file__)) > 0\n")
        with open(os.path.join(d, "test_roja.py"), "w", encoding="utf-8") as f:
            f.write("def test_roja():\n    assert 1 == 2\n")
        r = subprocess.run([sys.executable, __file__, "--", "-q", "-p", "no:cacheprovider", "test_lanzador.py"],
                           cwd=d, capture_output=True, text=True)
        if r.returncode != 0:
            fallos.append(f"caso verde salió {r.returncode}: {r.stdout[-800:]}{r.stderr[-800:]}")
        r = subprocess.run([sys.executable, __file__, "--", "-q", "-p", "no:cacheprovider", "test_roja.py"],
                           cwd=d, capture_output=True, text=True)
        if r.returncode != 1:
            fallos.append(f"caso rojo salió {r.returncode} (se esperaba 1)")
        r = subprocess.run([sys.executable, __file__, "--", "-q", "-p", "no:cacheprovider", "-k", "nada_de_nada",
                            "test_roja.py"], cwd=d, capture_output=True, text=True)
        if r.returncode != 3:
            fallos.append(f"sin pruebas recogidas salió {r.returncode} (se esperaba 3)")
        r = subprocess.run([sys.executable, __file__, "--", "--opcion-que-no-existe"], cwd=d, capture_output=True,
                           text=True)
        if r.returncode != 2:
            fallos.append(f"opción mala salió {r.returncode} (se esperaba 2)")
        # una sesión que se cae al cerrar (INTERNALERROR) después de que red_cortada decidiera 3: sale 3, no 1
        with open(os.path.join(d, "conftest.py"), "w", encoding="utf-8") as f:
            f.write("import sys\n\ndef pytest_unconfigure(config):\n    m = sys.modules.get('red_cortada')\n"
                    "    if m is not None and 'cae' in sys.argv[-1]:\n        m.SALIDA_PROPIA = 3\n"
                    "        raise RuntimeError('caída al cerrar')\n")
        with open(os.path.join(d, "test_cae.py"), "w", encoding="utf-8") as f:
            f.write("def test_cae():\n    assert True\n")
        r = subprocess.run([sys.executable, __file__, "--", "-q", "-p", "no:cacheprovider", "-p", "red_cortada",
                            "test_cae.py"], cwd=d, capture_output=True, text=True)
        if r.returncode != 3 or "CORTE QUITADO POR EL PROYECTO" not in r.stdout:
            fallos.append(f"caída al cerrar con el corte quitado salió {r.returncode} (se esperaba 3 y el aviso)")
        os.remove(os.path.join(d, "conftest.py"))
        with open(os.path.join(d, "test_rota.py"), "w", encoding="utf-8") as f:
            f.write("import modulo_que_no_existe\n")
        r = subprocess.run([sys.executable, __file__, "--", "-q", "-p", "no:cacheprovider", "test_rota.py"],
                           cwd=d, capture_output=True, text=True)
        if r.returncode != 4:
            fallos.append(f"error al importar salió {r.returncode} (se esperaba 4)")
    for f in fallos:
        print("FALLO:", f)
    print("autoprueba de lanzar_pytest: " + ("BIEN" if not fallos else f"{len(fallos)} fallo(s)"))
    return 0 if not fallos else 1


if __name__ == "__main__":
    sys.exit(main())
