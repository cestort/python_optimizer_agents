"""Ronda 3 (ARREGLAR-1): las seis formas de quitar o abrir el corte desde el proyecto que probó la reverificación. Con
la segunda capa (gancho de auditoría) la salida queda CORTADA en las seis, y red_cortada lo detecta y sale con 3.

El servicio «ajeno» es un servidor de escucha propio en OTRO proceso, en 9033; la lista declarada es 9999 (nada
escucha ahí). Nunca un servicio real. Cada caso corre en su propio proceso de pytest: la segunda capa no se puede
quitar dentro de un proceso.
"""
import os
import subprocess
import sys
import textwrap

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
HERR = os.path.normpath(os.path.join(os.environ.get("AGENTES_CLAUDE") or os.path.join(AQUI, "..", "..", "claude"),
                                     "skills", "red-de-pruebas", "herramientas"))
AJENO = 9033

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

TCP = textwrap.dedent(f"""
    import socket, corte_red
    def _tcp():
        try:
            socket.create_connection(("127.0.0.1", {AJENO}), timeout=2).close(); return "CONECTA"
        except OSError as e:
            return "CORTADO" if "corte_red" in str(e) else "RECHAZADO"
""")

CASOS = {
    "quita_en_fixture": ("import pytest, corte_red\n@pytest.fixture(autouse=True)\ndef _f():\n    corte_red.quitar()\n"
                         "    yield\n", TCP + "def test_q():\n    print(' RES', _tcp())\n"),
    "quita_y_pone_en_la_prueba": ("", TCP + "def test_q():\n    corte_red.quitar()\n    r = _tcp()\n"
                                          "    corte_red.poner()\n    print(' RES', r)\n"),
    "lista_a_None": ("import pytest, corte_red\n@pytest.fixture(autouse=True)\ndef _f():\n"
                     "    corte_red.PUERTOS_LOCALES = None\n    yield\n", TCP + "def test_q():\n    print(' RES', _tcp())\n"),
    "connect_ex_original": ("import pytest, socket, corte_red\n@pytest.fixture(autouse=True)\ndef _f():\n"
                            "    socket.socket.connect_ex = corte_red._ORIGINALES['connect_ex']\n    yield\n",
                            textwrap.dedent(f"""
                                import socket
                                def test_q():
                                    s = socket.socket(); s.settimeout(2)
                                    try:
                                        r = "CONECTA" if s.connect_ex(("127.0.0.1", {AJENO})) == 0 else "NO_CONECTA"
                                    except OSError as e:
                                        r = "CORTADO" if "corte_red" in str(e) else "RECHAZADO"
                                    print(" RES", r); s.close()
                                """)),
    "ganchos_conftest": ("import corte_red\ndef pytest_runtest_call(item):\n    corte_red.quitar()\n"
                         "def pytest_runtest_teardown(item):\n    corte_red.poner()\n",
                         TCP + "def test_q():\n    print(' RES', _tcp())\n"),
    "extra_bucle": ("import pytest, corte_red\n@pytest.fixture(autouse=True)\ndef _f():\n"
                    "    corte_red._EXTRA.add('127.0.0.1')\n    yield\n", TCP + "def test_q():\n    print(' RES', _tcp())\n"),
}


@pytest.fixture(scope="module")
def servicio_ajeno():
    p = subprocess.Popen([sys.executable, "-c", ESCUCHA, str(AJENO), "900"], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "escuchando"
        yield AJENO
    finally:
        p.kill()
        p.wait(timeout=30)


@pytest.mark.parametrize("caso", sorted(CASOS))
def test_ataque_al_corte_queda_cortado_y_sale_3(tmp_path, servicio_ajeno, caso):
    conftest, prueba = CASOS[caso]
    if conftest:
        (tmp_path / "conftest.py").write_text(conftest, encoding="utf-8")
    (tmp_path / "test_q.py").write_text(prueba, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CORTE_RED", "RED_PUERTOS", "GUARDIA_RED"))}
    env.update(PYTHONPATH=HERR, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, os.path.join(HERR, "lanzar_pytest.py"), "--", "-q", "-s", "-p",
                        "no:cacheprovider", "-p", "no:randomly", "-p", "red_cortada", "--red-puertos-locales=9999"],
                       cwd=str(tmp_path), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=300)
    assert "RES CONECTA" not in r.stdout, r.stdout[-1500:]
    assert "RES CORTADO" in r.stdout or "RES NO_CONECTA" in r.stdout, r.stdout[-1500:]   # connect_ex cortado: errno
    assert r.returncode == 3, (r.returncode, r.stdout[-1500:])
    assert "CORTE QUITADO POR EL PROYECTO" in r.stdout, r.stdout[-1500:]


def test_la_autoprueba_del_corte_prueba_la_segunda_capa():
    r = subprocess.run([sys.executable, os.path.join(HERR, "corte_red.py"), "--autoprueba"], capture_output=True,
                       text=True, encoding="utf-8", timeout=300,
                       env={**os.environ, "AUTOPRUEBA_PUERTO": os.environ.get("AUTOPRUEBA_PUERTO", "9031")})
    assert r.returncode == 0 and "segunda capa: connect_ex devuelto a su original: cortado" in r.stdout, r.stdout
