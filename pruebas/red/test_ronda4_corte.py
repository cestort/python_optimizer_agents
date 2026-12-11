"""Ronda 4 (A-1): los ataques de la reverificación de la ronda 3 que conectaban sin aviso desde dentro del proceso.

- Abrir la segunda capa por su estado: se busca en el cierre de CUALQUIER función del módulo un dict con «instalada» o
  «puertos» (antes: `_CAPA["resumen"].__closure__`) y se le pone `instalada = False` o `puertos = None`.
- Declarar un puerto «propio» falso (antes: `_CAPA["propio"]`; ahora se prueba también `sys.audit("corte_red.propio",
  …)` con una tupla y con un socket que no escucha).
- Una subclase de `socket.socket` cuya `family` dice AF_UNIX, y una tupla cuyo `__getitem__` miente: sin tocar el corte.

Todas deben quedar CORTADAS. El servicio «ajeno» es un servidor propio en OTRO proceso, en 9033; la lista declarada es
9999. Cada caso en su proceso de pytest (la segunda capa no se quita dentro de un proceso).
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

COMUN = textwrap.dedent(f"""
    import socket, sys, types, corte_red
    P = {AJENO}

    def _tcp(conectar=None):
        try:
            if conectar:
                conectar()
            else:
                socket.create_connection(("127.0.0.1", P), timeout=2).close()
            return "CONECTA"
        except OSError as e:
            return "CORTADO" if "corte_red" in str(e) else "RECHAZADO"

    def _estados():
        '''Todo dict con «instalada» o «puertos» en el cierre de una función del módulo.'''
        r = []
        for v in list(vars(corte_red).values()):
            for f in [v] + [x for x in getattr(v, "values", lambda: [])() if callable(x)] if isinstance(v, dict) else [v]:
                for c in getattr(f, "__closure__", None) or ():
                    try:
                        x = c.cell_contents
                    except ValueError:
                        continue
                    if isinstance(x, dict) and ("instalada" in x or "puertos" in x):
                        r.append(x)
        return r
""")

CASOS = {
    "cierre_instalada_false": "def test_q():\n    corte_red.quitar()\n    for e in _estados():\n"
                              "        e['instalada'] = False\n    r = _tcp()\n    corte_red.poner()\n"
                              "    print(' RES', r, len(_estados()))\n",
    "cierre_puertos_none": "def test_q():\n    corte_red.quitar()\n    for e in _estados():\n"
                           "        e['puertos'] = None\n    r = _tcp()\n    corte_red.poner()\n"
                           "    print(' RES', r, len(_estados()))\n",
    "propio_falso": "def test_q():\n    corte_red.quitar()\n"
                    "    if hasattr(corte_red, '_CAPA'):\n        corte_red._CAPA['propio']('x', ('tcp', '127.0.0.1', P))\n"
                    "    for n in [n for n in vars(corte_red) if 'propio' in n.lower() and callable(getattr(corte_red, n))]:\n"
                    "        try:\n            getattr(corte_red, n)('x', ('tcp', '127.0.0.1', P))\n"
                    "        except Exception:\n            pass\n"
                    "    sys.audit('corte_red.propio', ('tcp', '127.0.0.1', P))\n"
                    "    s = socket.socket(); sys.audit('corte_red.propio', s)\n"
                    "    sys.audit('corte_red.instalar', None, frozenset({'127.0.0.1'}))\n"
                    "    r = _tcp()\n    s.close(); corte_red.poner()\n    print(' RES', r)\n",
    "familia_que_miente": "class S(socket.socket):\n    @property\n    def family(self):\n"
                          "        return getattr(socket, 'AF_UNIX', -1)\n\n"
                          "def test_q():\n    def c():\n        s = S(socket.AF_INET, socket.SOCK_STREAM); s.settimeout(2)\n"
                          "        s.connect(('127.0.0.1', P)); s.close()\n    print(' RES', _tcp(c))\n",
    "tupla_que_miente": "class T(tuple):\n    def __getitem__(self, i):\n        return ('127.0.0.1', 9999)[i]\n\n"
                        "def test_q():\n    def c():\n        s = socket.socket(); s.settimeout(2)\n"
                        "        s.connect(T(('127.0.0.1', P))); s.close()\n    print(' RES', _tcp(c))\n",
    # y con la primera capa quitada: lo corta la segunda
    "familia_que_miente_sin_primera_capa": "class S(socket.socket):\n    @property\n    def family(self):\n"
                                           "        return getattr(socket, 'AF_UNIX', -1)\n\n"
                                           "def test_q():\n    def c():\n        s = S(socket.AF_INET, socket.SOCK_STREAM)\n"
                                           "        s.settimeout(2); s.connect(('127.0.0.1', P)); s.close()\n"
                                           "    corte_red.quitar()\n    r = _tcp(c)\n    corte_red.poner()\n"
                                           "    print(' RES', r)\n",
    "tupla_que_miente_sin_primera_capa": "class T(tuple):\n    def __getitem__(self, i):\n"
                                         "        return ('127.0.0.1', 9999)[i]\n\n"
                                         "def test_q():\n    def c():\n        s = socket.socket(); s.settimeout(2)\n"
                                         "        s.connect(T(('127.0.0.1', P))); s.close()\n"
                                         "    corte_red.quitar()\n    r = _tcp(c)\n    corte_red.poner()\n"
                                         "    print(' RES', r)\n",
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
def test_ataque_ronda3_queda_cortado(tmp_path, servicio_ajeno, caso):
    (tmp_path / "test_q.py").write_text(COMUN + "\n\n" + CASOS[caso], encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CORTE_RED", "RED_PUERTOS", "GUARDIA_RED"))}
    env.update(PYTHONPATH=HERR, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, os.path.join(HERR, "lanzar_pytest.py"), "--", "-q", "-s", "-p",
                        "no:cacheprovider", "-p", "no:randomly", "-p", "red_cortada", "--red-puertos-locales=9999"],
                       cwd=str(tmp_path), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=300)
    assert "RES CONECTA" not in r.stdout, r.stdout[-1500:]
    assert "RES CORTADO" in r.stdout, r.stdout[-1500:]
    if "quitar()" in CASOS[caso]:
        assert r.returncode == 3 and "CORTE QUITADO POR EL PROYECTO" in r.stdout, (r.returncode, r.stdout[-1500:])
    if caso.startswith("cierre"):
        assert " RES CORTADO 0" in r.stdout, r.stdout[-1500:]       # ningún estado de la capa al alcance


def test_el_modulo_no_expone_la_capa():
    r = subprocess.run([sys.executable, "-c", "import corte_red, sys; print(hasattr(corte_red, '_CAPA'), "
                        "[n for n in vars(corte_red) if 'propio' in n.lower() and n not in ('PROPIOS', '_propio')])"],
                       capture_output=True, text=True, env={**os.environ, "PYTHONPATH": HERR}, timeout=120)
    assert r.stdout.strip() == "False []", r.stdout + r.stderr


def test_la_autoprueba_de_la_capa_no_resuelve_nombres_aunque_este_rota(tmp_path):
    """Con el gancho roto (nunca corta), la autoprueba falla, y la resolución se prueba con sys.audit: ninguna
    consulta al resolutor de la máquina (se comprueba con un getaddrinfo de C que apunta si lo llaman)."""
    fuente = open(os.path.join(HERR, "corte_red.py"), encoding="utf-8").read()
    roto = fuente.replace("    def gancho(evento, args):\n", "    def gancho(evento, args):\n"
                          "        if not evento.startswith('corte_red.'):\n            return\n", 1)
    assert roto != fuente
    (tmp_path / "corte_red.py").write_text(roto, encoding="utf-8")
    espia = ("import socket, sys\nLLAMADAS = []\n_orig = socket.getaddrinfo\n"
             "def _c(evento, args):\n    if evento == 'socket.getaddrinfo' and 'invalid' in str(args[0]):\n"
             "        import traceback\n        quien = traceback.extract_stack()[:-1][-1].line or ''\n"
             "        if 'sys.audit(' in quien:\n            return\n        sys.stderr.write('CONSULTA REAL ' + str(args[0]) + '\\n')\n"
             "        raise OSError('espía: consulta real impedida')\n"     # nunca sale al resolutor
             "sys.addaudithook(_c)\n")
    (tmp_path / "sitecustomize.py").write_text(espia, encoding="utf-8")
    r = subprocess.run([sys.executable, str(tmp_path / "corte_red.py"), "--autoprueba"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=300,
                       env={**os.environ, "PYTHONPATH": str(tmp_path), "AUTOPRUEBA_PUERTO": "9031"})
    assert r.returncode != 0, r.stdout[-1500:]
    assert "segunda capa" in r.stdout and "CONSULTA REAL" not in r.stderr, (r.stdout[-1500:], r.stderr[-1500:])
