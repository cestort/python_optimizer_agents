"""Regresión de la verificación final del paquete integrado (ronda 2). Cada prueba falla con el código de antes del
arreglo y pasa con el de ahora.

Los servicios «ajenos» son servidores de escucha propios, en OTRO proceso, en los puertos de las pruebas (9032-9035):
nunca un servicio real.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import textwrap
import time

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
HERR = os.path.normpath(os.path.join(os.environ.get("AGENTES_CLAUDE") or os.path.join(AQUI, "..", "..", "claude"),
                                     "skills", "red-de-pruebas", "herramientas"))
AJENO = 9033            # el servicio de otro proceso
DECLARADO = 9032        # el puerto «declarado» (no escucha nada)

ESCUCHA = textwrap.dedent("""
    import socket, sys, time
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", int(sys.argv[1]))); s.listen(16); s.settimeout(0.5)
    print("escuchando", flush=True)
    fin = time.time() + float(sys.argv[2])
    while time.time() < fin:
        try:
            c, _ = s.accept(); c.close()
        except OSError:
            pass
""")

PROBAR = textwrap.dedent("""
    import socket
    def conecta(puerto):
        s = socket.socket()
        try:
            s.settimeout(2); s.connect(("127.0.0.1", puerto)); return "CONECTA"
        except OSError as e:
            return "CORTADO" if "corte_red" in str(e) else "OTRO " + type(e).__name__
        finally:
            s.close()
""")


@pytest.fixture()
def servicio_ajeno():
    p = subprocess.Popen([sys.executable, "-c", ESCUCHA, str(AJENO), "300"], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "escuchando"
        yield AJENO
    finally:
        p.kill()
        p.wait(timeout=30)


def _entorno(**extra):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("CORTE_RED", "RED_PUERTOS", "GUARDIA_RED"))}
    e.update(PYTHONPATH=HERR, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", **extra)
    return e


def _pytest(carpeta, *args, env=None, lanzador=False):
    orden = [sys.executable, os.path.join(HERR, "lanzar_pytest.py"), "--"] if lanzador else [sys.executable, "-m",
                                                                                               "pytest"]
    orden += ["-q", "-s", "-p", "no:cacheprovider", "-p", "no:randomly", "-p", "red_cortada", *args]
    return subprocess.run(orden, cwd=str(carpeta), env=env or _entorno(), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=300)


# ---------------------------------------------------------------------------------------------------------- B1

def test_b1_fixture_sin_lista_no_abre_la_del_plugin(tmp_path, servicio_ajeno):
    """Plugin con --red-puertos-locales=<declarado> y una prueba con la fixture documentada: el servicio ajeno sigue
    cortado (antes, la fixture ponía la lista global en «cualquier puerto» y CONECTABA)."""
    (tmp_path / "test_fix.py").write_text(PROBAR + textwrap.dedent(f"""
        from red_cortada import red_cortada_fixture as red_cortada
        def test_con_fixture(red_cortada):
            print("RESULTADO", conecta({servicio_ajeno}))
        """), encoding="utf-8")
    r = _pytest(tmp_path, f"--red-puertos-locales={DECLARADO}")
    assert "RESULTADO CORTADO" in r.stdout, r.stdout[-2000:]


def test_b1_guardia_sin_lista_hereda_la_del_entorno(tmp_path, servicio_ajeno):
    """Lo que hace instantaneas.py sin --puertos-locales: Guardia(_puertos(None)) con CORTE_RED_PUERTOS_LOCALES=ninguno
    en el entorno. La lista vacía del entorno se queda (antes pasaba a «cualquiera» y CONECTABA)."""
    codigo = PROBAR + textwrap.dedent(f"""
        import red_cortada, corte_red
        g = red_cortada.Guardia(red_cortada._puertos(None)); g.instalar()
        print("LISTA", corte_red.PUERTOS_LOCALES, "RESULTADO", conecta({servicio_ajeno}))
        g.desinstalar()
        """)
    r = subprocess.run([sys.executable, "-c", codigo], env=_entorno(CORTE_RED_PUERTOS_LOCALES="ninguno"),
                       capture_output=True, text=True, timeout=120)
    assert "RESULTADO CORTADO" in r.stdout and "LISTA set()" in r.stdout, r.stdout + r.stderr


def test_b1_autoprueba_tiene_el_caso_de_las_listas():
    r = subprocess.run([sys.executable, os.path.join(HERR, "red_cortada.py"), "--autoprueba"], env=_entorno(),
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0 and "ninguna guardia abre la lista puesta" in r.stdout, r.stdout


# ---------------------------------------------------------------------------------------------------------- B2

MINI_M = "def f(x):\n    return x + 1\n"


def test_b2_lista_vacia_de_puertos_es_ninguno(tmp_path, servicio_ajeno):
    """red.py --puertos-locales "" : la prueba del proyecto NO llega al servicio de otro proceso (antes, la lista
    vacía no se pasaba al plugin y quedaba «cualquier puerto local»)."""
    proy, sal = tmp_path / "proy", tmp_path / "sal"
    (proy / "tests").mkdir(parents=True)
    (proy / "m.py").write_text(MINI_M, encoding="utf-8")
    (proy / "tests" / "test_m.py").write_text(PROBAR + textwrap.dedent(f"""
        import pathlib
        from m import f
        def test_f():
            assert f(1) == 2
            pathlib.Path(__file__).with_name("visto_" + str(__import__("os").getpid()) + ".txt").write_text(
                conecta({servicio_ajeno}))
        """), encoding="utf-8")
    (proy / "pytest.ini").write_text("[pytest]\npythonpath = .\n", encoding="utf-8")
    r = subprocess.run([sys.executable, os.path.join(HERR, "red.py"), "--proyecto", str(proy), "--salida", str(sal),
                        "--objetivo", "m:f", "--pruebas", "tests", "--python", sys.executable, "--sin-centinela",
                        "--puertos-locales="], env=_entorno(), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=600)
    vistos = {p.read_text(encoding="utf-8") for p in (proy / "tests").glob("visto_*.txt")}
    assert vistos and vistos == {"CORTADO"}, (vistos, r.stdout[-1500:], r.stderr[-1500:])
    informe = json.loads((sal / "red" / "trabajo" / "red_antes.json").read_text(encoding="utf-8"))
    assert informe["puertos_locales"] == [], informe


# ---------------------------------------------------------------------------------------------------------- A3 / P4

def _red(*args, env=None):
    return subprocess.run([sys.executable, os.path.join(HERR, "red.py"), *args], env=env or _entorno(),
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def test_a3_puertos_prohibidos_que_no_se_entienden_salen_con_2(tmp_path):
    (tmp_path / "p").mkdir()
    r = _red("--proyecto", str(tmp_path / "p"), "--salida", str(tmp_path / "s"), "--objetivo", "m:f",
             "--puertos-prohibidos", "cinco")
    assert r.returncode == 2 and "cinco" in r.stderr, (r.returncode, r.stderr[-500:])
    r = _red("--proyecto", str(tmp_path / "p"), "--salida", str(tmp_path / "s"), "--objetivo", "m:f",
             env=_entorno(PUERTOS_PROHIBIDOS="9034-9035, x"))
    assert r.returncode == 2 and "PUERTOS_PROHIBIDOS" in r.stderr, (r.returncode, r.stderr[-500:])


def test_a3_rangos_de_puertos():
    sys.path.insert(0, HERR)
    try:
        import red
        assert red.lista_de_puertos("9032-9034 9035,", "x") == {9032, 9033, 9034, 9035}
        with pytest.raises(ValueError):
            red.lista_de_puertos("9035-9032", "x")
    finally:
        sys.path.remove(HERR)
        sys.modules.pop("red", None)


def test_p4_proyecto_inexistente_sale_con_2_sin_traza(tmp_path):
    r = _red("--proyecto", str(tmp_path / "no_existe"), "--salida", str(tmp_path / "s"), "--objetivo", "m:f")
    assert r.returncode == 2 and "Traceback" not in r.stderr, (r.returncode, r.stderr[-800:])


# ---------------------------------------------------------------------------------------------------------- A5

def test_a5_corte_quitado_por_el_proyecto_sale_con_3(tmp_path):
    """Una fixture del proyecto quita el corte: la guardia lo detecta, lo vuelve a poner y la sesión sale con 3 (antes
    salía 0 y la prueba conectaba)."""
    (tmp_path / "conftest.py").write_text(textwrap.dedent("""
        import pytest, corte_red
        @pytest.fixture(autouse=True)
        def quita_el_corte():
            corte_red.quitar()
            yield
        """), encoding="utf-8")
    (tmp_path / "test_x.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
    r = _pytest(tmp_path, f"--red-puertos-locales={DECLARADO}", lanzador=True)
    assert r.returncode == 3 and "CORTE QUITADO POR EL PROYECTO" in r.stdout, (r.returncode, r.stdout[-1500:])


# ---------------------------------------------------------------------------------------------------------- CRLF

def test_huella_igual_con_crlf_y_con_lf(tmp_path):
    """La huella de un fichero de texto no depende de los fines de línea (copia de la red en CRLF con
    core.autocrlf=true, antes del verificador en LF)."""
    sys.path.insert(0, HERR)
    try:
        import red
        lf, crlf, binario = tmp_path / "lf.py", tmp_path / "crlf.py", tmp_path / "b.bin"
        lf.write_bytes(b"def f():\n    return 1\n")
        crlf.write_bytes(b"def f():\r\n    return 1\r\n")
        assert red.Red._sha(str(lf)) == red.Red._sha(str(crlf))
        binario.write_bytes(b"\0\r\n")
        assert red.Red._sha(str(binario)) != red.Red._sha(str(lf))
    finally:
        sys.path.remove(HERR)
        sys.modules.pop("red", None)
