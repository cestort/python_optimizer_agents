"""Pruebas de regresión con los casos del verificador independiente (fase1/verif_B, veredicto del 01-12-2026).

Los casos se copiaron a `pruebas/casos_verificador/` (no se escribe en verif_B). Cada prueba nombra el hallazgo que
cubre: A1, A2, A3 (alta), M1, M2, M3 (media), B1, B2 (baja).

Se ejecutan con el venv del bloque B:
    venv/Scripts/python -m pytest pruebas -q -p no:randomly -p no:cacheprovider
Todo se escribe en carpetas temporales (tmp_path); el banco solo se lee.
"""
from __future__ import annotations

import filecmp
import json
import os
import shutil
import subprocess
import sys

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
CASOS = os.path.join(AQUI, "casos_verificador")
HERR = os.path.normpath(os.path.join(os.environ.get("AGENTES_CLAUDE") or os.path.join(AQUI, "..", "..", "claude"),
                                     "skills", "red-de-pruebas", "herramientas"))
BANCO = os.path.normpath(os.path.join(AQUI, "..", "miniapps"))
OBJ = ["borde", "lista", "secuencia", "verdad", "entero", "dicc", "falla", "interna", "externa", "cuenta", "punto",
       "iterador", "contador", "midict", "Clase.cm", "Clase.sm", "asin", "manana", "ident", "dado", "hashear"]
# zip/map: no se puede leer sin consumirlo; se graba como débil (declarado). Es el único «debe diferir» que no difiere.
DEBILES_DECLARADOS = {"sin_dict_iterador"}


def _entorno():
    return dict(os.environ, PYTHONPATH=HERR, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")


def _pytest(cwd, *args, tope=600):
    orden = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args]
    if not any("randomly" in a for a in args):
        orden[3:3] = ["-p", "no:randomly"]
    return subprocess.run(orden, cwd=cwd, env=_entorno(), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=tope)


def _difieren(a, b):
    na = {n for n in os.listdir(os.path.join(a, "oro")) if n != "indice.json"}
    nb = {n for n in os.listdir(os.path.join(b, "oro")) if n != "indice.json"}
    return sorted(n for n in na | nb if n not in na or n not in nb or
                  not filecmp.cmp(os.path.join(a, "oro", n), os.path.join(b, "oro", n), shallow=False))


def _proyecto(dest, modulo, pruebas):
    os.makedirs(os.path.join(dest, "paq"))
    open(os.path.join(dest, "paq", "__init__.py"), "w").close()
    with open(os.path.join(dest, "paq", "m.py"), "w", encoding="utf-8") as f:
        f.write(modulo)
    with open(os.path.join(dest, "test_m.py"), "w", encoding="utf-8") as f:
        f.write(pruebas)
    return dest


def _grabar_matriz(p, salida, extra=()):
    return _pytest(p, "-p", "oro_plugin", "--oro-grabar=" + salida,
                   "--oro-observar=" + ",".join(f"paq.m:{o}" for o in OBJ),
                   "--oro-fijar=reloj,uuid,random,hashes", *extra)


BASE_M = open(os.path.join(CASOS, "base_m.py"), encoding="utf-8").read()
BASE_T = open(os.path.join(CASOS, "base_test.py"), encoding="utf-8").read()
CASOS_ORO = json.load(open(os.path.join(CASOS, "casos.json"), encoding="utf-8"))


@pytest.fixture(scope="module")
def base_oro(tmp_path_factory):
    d = tmp_path_factory.mktemp("matriz")
    p = _proyecto(str(d / "base"), BASE_M, BASE_T)
    r = _grabar_matriz(p, str(d / "g_base"))
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return d


@pytest.mark.parametrize("caso", CASOS_ORO, ids=[c["nombre"] for c in CASOS_ORO])
def test_matriz_contrato_1(caso, base_oro, tmp_path):
    """A1, M1, M3 y el resto de la sección 3 del veredicto: cada variante que cambia el comportamiento tiene que
    cambiar el oro; las que no lo cambian (renombrar, extraer, otro orden), no."""
    mod = BASE_M
    for viejo, nuevo in caso.get("cambios", []):
        assert viejo in mod
        mod = mod.replace(viejo, nuevo, 1)
    p = _proyecto(str(tmp_path / "p"), mod, BASE_T)
    r = _grabar_matriz(p, str(tmp_path / "g"), caso.get("extra", []))
    assert r.returncode in (0, 1, 3), r.stdout[-2000:] + r.stderr[-2000:]
    dif = _difieren(str(base_oro / "g_base"), str(tmp_path / "g"))
    if caso["debe"] == "diferir" and caso["nombre"] not in DEBILES_DECLARADOS:
        assert dif, f"{caso['nombre']}: el oro no cambió"
    elif caso["debe"] == "igual":
        assert not dif, f"{caso['nombre']}: el oro cambió en {dif}"


def test_iterador_sale_debil(base_oro):
    """B6: el zip devuelto no se puede leer sin consumirlo: tiene que constar como débil, no como igual."""
    indice = json.load(open(base_oro / "g_base" / "oro" / "indice.json", encoding="utf-8"))
    f = {x["objetivo"]: x for x in indice["funciones"]}
    assert f["paq.m:iterador"]["llamadas_debiles"] >= 1
    assert f["paq.m:contador"]["llamadas_debiles"] == 0
    assert f["paq.m:midict"]["llamadas_debiles"] == 0


@pytest.mark.parametrize("variante", ["mayus", "noactiva", "sincommit"])
def test_sqlalchemy_tras_commit_y_efectos(variante, tmp_path):
    """A2: objeto devuelto tras commit() (expirado) y efecto por la sesión: el oro tiene que cambiar."""
    salidas = {}
    for v in ("base", variante):
        p = tmp_path / v
        shutil.copytree(os.path.join(CASOS, "sqla", v), p)
        r = _pytest(str(p), "-p", "oro_plugin", f"--oro-grabar={tmp_path / ('g_' + v)}",
                    "--oro-observar=m:crear,m:desactivar", "--oro-fijar=reloj,uuid,random")
        assert r.returncode == 0, r.stdout[-2000:]
        salidas[v] = str(tmp_path / ("g_" + v))
    assert _difieren(salidas["base"], salidas[variante])
    lineas = [json.loads(l) for l in open(os.path.join(salidas["base"], "oro", "m__crear.jsonl"), encoding="utf-8")]
    assert lineas[0]["resultado"]["__estado__"]["columnas"]["nombre"] == "ana"
    assert lineas[0]["efectos_bd"]["usuarios"][0]["operacion"] == "insert"
    assert lineas[0]["recursos"] == ["sesion"]


@pytest.mark.parametrize("semilla", ["1", "3", "8", "987", "4242"])
def test_semillas_pytest_randomly(semilla, tmp_path):
    """M3: con pytest-randomly y cualquier semilla, el oro de lo que usa random sale igual que en orden fijo
    (caso `semilla` del verificador: random en una fixture y en el cuerpo de la prueba)."""
    p = tmp_path / "p"
    shutil.copytree(os.path.join(CASOS, "semilla"), p)
    fijo = _pytest(str(p), "-p", "oro_plugin", f"--oro-grabar={tmp_path / 'fijo'}", "--oro-observar=m:r",
                   "--oro-fijar=random")
    otro = _pytest(str(p), "-p", "randomly", f"--randomly-seed={semilla}", "-p", "oro_plugin",
                   f"--oro-grabar={tmp_path / 'otro'}", "--oro-observar=m:r", "--oro-fijar=random")
    assert fijo.returncode == 0 and otro.returncode == 0, otro.stdout[-1500:]
    assert not _difieren(str(tmp_path / "fijo"), str(tmp_path / "otro"))


@pytest.mark.parametrize("semilla", ["3", "8", "11", "12345", "777"])
def test_semillas_mini_flask(semilla, tmp_path):
    """M3: las semillas 3 y 8 de mini_flask cambiaban el oro de `ticket` (premio = random.random() < 0.1)."""
    obs = "--oro-observar=mini_flask.calculos:precio_final,mini_flask.azar:ticket,mini_flask.calculos:categoria_edad"
    cwd = os.path.join(BANCO, "mini_flask")
    fijo = _pytest(cwd, "-p", "oro_plugin", f"--oro-grabar={tmp_path / 'fijo'}", obs,
                   "--oro-fijar=reloj,uuid,random,csrf")
    otro = _pytest(cwd, "-p", "randomly", f"--randomly-seed={semilla}", "-p", "oro_plugin",
                   f"--oro-grabar={tmp_path / 'otro'}", obs, "--oro-fijar=reloj,uuid,random,csrf")
    assert fijo.returncode == 0 and otro.returncode == 0
    assert not _difieren(str(tmp_path / "fijo"), str(tmp_path / "otro"))


def test_detector_casos_verificador():
    """B1: las 10 malas cazadas (v07 como aviso, porque solo se ve en ejecución) y ninguna buena con hallazgo."""
    d = os.path.join(CASOS, "vacias")
    sys.path.insert(0, HERR)
    try:
        import pruebas_vacias
    finally:
        sys.path.remove(HERR)
    r = pruebas_vacias.analizar([os.path.join(d, "test_malas.py"), os.path.join(d, "test_buenas.py")])
    malas = {h["prueba"] for h in r["hallazgos"] if h["fichero"].endswith("test_malas.py")}
    avisos = {n["prueba"] for n in r["notas"] if n["regla"] == "aviso.asercion_condicional"}
    buenas = [h for h in r["hallazgos"] if h["fichero"].endswith("test_buenas.py")]
    esperadas = {f"test_v{n:02d}" for n in range(1, 11)} - {"test_v07"}
    assert {m[:8] for m in malas} == esperadas
    assert any(a.startswith("test_v07") for a in avisos)
    assert buenas == []


def test_centinela_mutante_colgado(tmp_path):
    """B2: un fallo sembrado que cuelga las pruebas (i + 1 -> i - 1) cuenta como cazado por tope, no como 4."""
    p = tmp_path / "proy"
    shutil.copytree(os.path.join(CASOS, "centinela"), p)
    salida = tmp_path / "c.json"
    r = subprocess.run([sys.executable, os.path.join(HERR, "centinela.py"), "--raiz", str(p), "--objetivo",
                        "modc:bucle", "--pruebas", "test_c.py", "--maximo", "6", "--tope", "15", "--json",
                        str(salida), "--trabajo", str(tmp_path / "t")], env=_entorno(), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=600)
    datos = json.load(open(salida, encoding="utf-8"))
    resultados = [f["resultado"] for f in datos["objetivos"][0]["fallos"]]
    assert "cazado (tiempo agotado)" in resultados, resultados
    assert r.returncode in (0, 1), (r.returncode, resultados)


def test_red_con_pruebas_vacias_no_da_cero(tmp_path):
    """A3: con pruebas vacías entre las añadidas, red.py no puede dar 0 ni «con red»."""
    p = tmp_path / "p"
    shutil.copytree(os.path.join(CASOS, "vacia_red"), p)
    r = subprocess.run([sys.executable, os.path.join(HERR, "red.py"), "--proyecto", str(p), "--salida",
                        str(tmp_path / "s"), "--objetivo", "modl:bien", "--pruebas", "tests", "--pruebas-nuevas",
                        "tests_red", "--centinelas", "2", "--tope", "300"], env=_entorno(), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=900)
    red = json.load(open(tmp_path / "s" / "red" / "red.json", encoding="utf-8"))
    assert r.returncode == 1, r.stdout[-1500:]
    assert red["objetivos"][0]["estado"] == "red parcial"
    assert any("pruebas vacías" in m for m in red["objetivos"][0]["motivos"])


def _inst_mini_flask(cwd, salida):
    return subprocess.run([sys.executable, os.path.join(HERR, "instantaneas.py"), "--framework", "flask", "--app",
                           "mini_flask:create_app", "--config-json", '{"TESTING": true}', "--sembrar",
                           "mini_flask.sembrado:sembrar", "--rutas", "rutas_instantaneas.json", "--salida",
                           str(salida)], cwd=cwd, env=_entorno(), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=600)


@pytest.mark.parametrize("cambio", [
    ("mini_flask/azar.py", "return datetime.now(timezone.utc).isoformat()",
     "return (datetime.now(timezone.utc) + __import__('datetime').timedelta(days=1)).isoformat()",
     "GET__salud__anonimo.json"),
    ("mini_flask/sembrado.py", '"2026-06-01T10:00:00+00:00"', '"2025-06-01T10:00:00+00:00"',
     "GET__pedidos__anonimo.json"),
    ("mini_flask/sembrado.py", '"00000000-0000-4000-8000-000000000001"', '"00000000-0000-4000-8000-0000000000ff"',
     "GET__pedidos__anonimo.json"),
], ids=["hora_un_dia_mas", "fecha_sembrada_2025", "otro_uuid_valido"])
def test_instantaneas_no_tapan_lo_fijado(cambio, tmp_path):
    """M2: con reloj y uuid fijados, una fecha o un UUID distinto en el JSON tiene que verse."""
    fichero, viejo, nuevo, instantanea = cambio
    base = tmp_path / "base"
    shutil.copytree(os.path.join(BANCO, "mini_flask"), base, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    variante = tmp_path / "variante"
    shutil.copytree(base, variante)
    texto = (variante / fichero).read_text(encoding="utf-8")
    assert viejo in texto
    (variante / fichero).write_text(texto.replace(viejo, nuevo, 1), encoding="utf-8")
    assert _inst_mini_flask(str(base), tmp_path / "sb").returncode == 0
    assert _inst_mini_flask(str(variante), tmp_path / "sv").returncode == 0
    a = (tmp_path / "sb" / "instantaneas" / instantanea).read_text(encoding="utf-8")
    b = (tmp_path / "sv" / "instantaneas" / instantanea).read_text(encoding="utf-8")
    assert a != b


def test_instantaneas_graban_todas_las_cabeceras(tmp_path):
    """R5 del bloque C: quitar o poner una cabecera (de seguridad, cache-control, CORS...) tiene que verse."""
    base = tmp_path / "base"
    shutil.copytree(os.path.join(BANCO, "mini_flask"), base, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    variante = tmp_path / "variante"
    shutil.copytree(base, variante)
    fichero = variante / "mini_flask" / "__init__.py"
    texto = fichero.read_text(encoding="utf-8")
    viejo = "    return app\n"
    assert texto.endswith(viejo)
    fichero.write_text(texto[: -len(viejo)] + "    @app.after_request\n    def _cabecera(r):\n"
                       "        r.headers['X-Frame-Options'] = 'DENY'\n        return r\n\n" + viejo, encoding="utf-8")
    assert _inst_mini_flask(str(base), tmp_path / "sb").returncode == 0
    assert _inst_mini_flask(str(variante), tmp_path / "sv").returncode == 0
    a = json.loads((tmp_path / "sb" / "instantaneas" / "GET__salud__anonimo.json").read_text(encoding="utf-8"))
    b = json.loads((tmp_path / "sv" / "instantaneas" / "GET__salud__anonimo.json").read_text(encoding="utf-8"))
    assert "x-frame-options" not in a["cabeceras"] and b["cabeceras"]["x-frame-options"] == "DENY"
    assert "content-length" in a["cabeceras"]


MOD_R8 = '''
def leer(conn, ident):
    conn.execute("UPDATE visitas SET n = n + 1 WHERE id = ?", (ident,))
    return conn.execute("SELECT nombre FROM visitas WHERE id = ?", (ident,)).fetchone()[0]
'''
TEST_R8 = '''
import sqlite3
from paq import m


def test_leer():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE visitas (id INTEGER PRIMARY KEY, nombre TEXT, n INTEGER)")
    conn.execute("INSERT INTO visitas VALUES (1, 'ana', 0)")
    assert m.leer(conn, 1) == "ana"
'''


def test_update_dentro_de_un_get_se_ve(tmp_path):
    """R8 del bloque C: una función de lectura que además hace un UPDATE. Sin el UPDATE el resultado es el mismo y la
    conexión es un marcador: tiene que verse en «efectos_bd», y la línea tiene que llevar «recursos»."""
    salidas = []
    # ojo: «con» es un nombre reservado de Windows (CON), no sirve como carpeta
    for nombre, mod in (("con_update", MOD_R8), ("sin_update", MOD_R8.replace(
            '    conn.execute("UPDATE visitas SET n = n + 1 WHERE id = ?", (ident,))\n', ""))):
        p = _proyecto(str(tmp_path / nombre), mod, TEST_R8)
        r = _pytest(p, "-p", "oro_plugin", f"--oro-grabar={tmp_path / ('g_' + nombre)}", "--oro-observar=paq.m:leer",
                    "--oro-fijar=reloj,uuid,random")
        assert r.returncode == 0, r.stdout[-1500:]
        salidas.append(str(tmp_path / ("g_" + nombre)))
    assert _difieren(*salidas)
    linea = json.loads(open(os.path.join(salidas[0], "oro", "paq.m__leer.jsonl"), encoding="utf-8").readline())
    assert linea["recursos"] == ["conexion"]
    assert linea["efectos_bd"]["visitas"][0]["operacion"] == "update"
