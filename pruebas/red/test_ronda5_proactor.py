"""Ronda 5 (P-R4-3): el proyecto quita el corte (también el parche del Proactor de asyncio en Windows) y abre una
conexión con asyncio. El corte se mantiene, se avisa («CORTE QUITADO POR EL PROYECTO») y la sesión sale con 3; antes
acababa en INTERNALERROR de pytest (un aviso «unraisable» con tracemalloc importado a medias) y salía con 1.
El servicio «ajeno» es un servidor propio en OTRO proceso; la lista declarada es 9999."""
import os
import subprocess
import sys
import textwrap

AQUI = os.path.dirname(os.path.abspath(__file__))
HERR = os.path.normpath(os.path.join(os.environ.get("AGENTES_CLAUDE") or os.path.join(AQUI, "..", "..", "claude"),
                                     "skills", "red-de-pruebas", "herramientas"))
AJENO = 9034

ESCUCHA = textwrap.dedent("""
    import socket, sys, time
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", int(sys.argv[1]))); s.listen(16); s.settimeout(0.5)
    print("escuchando", flush=True)
    fin = time.time() + 300
    while time.time() < fin:
        try:
            c, _ = s.accept(); c.close()
        except OSError:
            pass
""")
PRUEBA = textwrap.dedent(f"""
    import asyncio, corte_red

    def test_q():
        corte_red.quitar()

        async def f():
            r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", {AJENO}), 3)
            w.close()
        try:
            asyncio.run(f())
            r = "CONECTA"
        except OSError as e:
            r = "CORTADO" if "corte_red" in str(e) else "RECHAZADO"
        corte_red.poner()
        print(" RES", r)
""")


def test_asyncio_con_el_corte_quitado_sale_3_sin_internalerror(tmp_path):
    escucha = subprocess.Popen([sys.executable, "-c", ESCUCHA, str(AJENO)], stdout=subprocess.PIPE, text=True)
    try:
        assert escucha.stdout.readline().strip() == "escuchando"
        (tmp_path / "test_q.py").write_text(PRUEBA, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CORTE_RED", "RED_PUERTOS", "GUARDIA_RED"))}
        env.update(PYTHONPATH=HERR, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, os.path.join(HERR, "lanzar_pytest.py"), "--", "-q", "-s", "-p",
                            "no:cacheprovider", "-p", "no:randomly", "-p", "red_cortada",
                            "--red-puertos-locales=9999"], cwd=str(tmp_path), env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=300)
    finally:
        escucha.kill()
        escucha.wait(timeout=30)
    salida = r.stdout + r.stderr
    assert "RES CONECTA" not in r.stdout, salida[-2000:]
    assert r.returncode == 3, (r.returncode, salida[-2000:])
    assert "CORTE QUITADO POR EL PROYECTO" in r.stdout, salida[-2000:]
    assert "INTERNALERROR" not in salida, salida[-2000:]
