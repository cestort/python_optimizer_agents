"""Regresión de la segunda verificación (fase1/verif_B/r2, sección «Segunda ronda» del veredicto).

Casos copiados a `pruebas/casos_verificador/r2/` (no se escribe en verif_B). Cada prueba nombra el hallazgo: N1 (el
plugin no puede cambiar lo que graba), N2 (efectos_bd: final, sentencias que se escapaban), N4 (urandom importado
antes), N5 (--control). Lo de N3, «no aplicable» y --rehacer lo cubre la autoprueba de red.py.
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
R2 = os.path.join(AQUI, "casos_verificador", "r2")
HERR = os.path.normpath(os.path.join(os.environ.get("AGENTES_CLAUDE") or os.path.join(AQUI, "..", "..", "claude"),
                                     "skills", "red-de-pruebas", "herramientas"))
BANCO = os.path.normpath(os.path.join(AQUI, "..", "miniapps"))


def _entorno():
    return dict(os.environ, PYTHONPATH=HERR, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")


def _pytest(cwd, *args, tope=600):
    orden = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly", *args]
    return subprocess.run(orden, cwd=str(cwd), env=_entorno(), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=tope)


def _lineas(carpeta, fichero):
    with open(os.path.join(carpeta, "oro", fichero), encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def test_n1_releer_sqlalchemy_no_cambia_las_pruebas(tmp_path):
    """N1: con el plugin observando `crear` (commit + devuelve el objeto) las 4 pruebas siguen pasando: sin consultas
    de más, sin transacción abierta, el objeto sigue expirado. Antes (oro_plugin 2.0.0): 3 de 4 fallaban."""
    p = tmp_path / "p"
    shutil.copytree(os.path.join(R2, "releer"), p)
    sin = _pytest(p)
    con = _pytest(p, "-p", "oro_plugin", f"--oro-grabar={tmp_path / 'g'}", "--oro-observar=m:crear")
    assert sin.returncode == 0 and "4 passed" in sin.stdout
    assert con.returncode == 0 and "4 passed" in con.stdout, con.stdout[-2000:]
    linea = _lineas(tmp_path / "g", "m__crear.jsonl")[0]
    assert linea["resultado"]["__estado__"]["columnas"] == {"id": 1, "nombre": "ana", "puntos": 0}
    assert "orm_copia_commit" in linea["normalizado"]


DJ_VISTA = '''

def d_diferido():
    from .models import Pedido
    return Pedido.objects.defer("cliente").get(codigo="dif")
'''
DJ_PRUEBA = '''import pytest
from datetime import datetime, timezone
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tienda import views
from tienda.models import Pedido


@pytest.mark.django_db
def test_diferido_una_consulta():
    Pedido.objects.create(codigo="dif", creado=datetime(2026, 1, 1, tzinfo=timezone.utc), cliente="x", total=1)
    with CaptureQueriesContext(connection) as c:
        p = views.d_diferido()
    assert len(c.captured_queries) == 1
    assert "cliente" not in p.__dict__
'''


def test_n1_django_no_lee_campos_diferidos(tmp_path):
    """N1: devolver un objeto con defer("cliente") no puede costar una consulta más con el plugin, y el campo
    diferido va a «sin_estado» (línea débil). Antes: 2 consultas en vez de 1 y la prueba caía."""
    copia = tmp_path / "md"
    shutil.copytree(os.path.join(BANCO, "mini_django"), copia, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    with open(copia / "tienda" / "views.py", "a", encoding="utf-8") as f:
        f.write(DJ_VISTA)
    (copia / "tests" / "test_diferido.py").write_text(DJ_PRUEBA, encoding="utf-8")
    sin = _pytest(copia, "tests/test_diferido.py")
    con = _pytest(copia, "tests/test_diferido.py", "-p", "oro_plugin", f"--oro-grabar={tmp_path / 'g'}",
                  "--oro-observar=tienda.views:d_diferido")
    assert sin.returncode == 0, sin.stdout[-1500:]
    assert con.returncode == 0, con.stdout[-1500:]
    est = _lineas(tmp_path / "g", "tienda.views__d_diferido.jsonl")[0]["resultado"]["__estado__"]
    assert est["sin_estado"] == ["cliente"] and "cliente" not in est["campos"]
    indice = json.load(open(tmp_path / "g" / "oro" / "indice.json", encoding="utf-8"))
    assert indice["funciones"][0]["llamadas_debiles"] == 1


BASE_EFECTOS = open(os.path.join(R2, "efectos", "base.py"), encoding="utf-8").read()
TEST_EFECTOS = open(os.path.join(R2, "efectos", "test_e.py"), encoding="utf-8").read()
OBS_EFECTOS = "m:con_text,m:con_driver_sql,m:con_bulk,m:con_hilo,m:con_commit,m:con_cte,m:con_comentario"
VARIANTES = {
    "rollback": ("con_commit", '    s.add(Usuario(nombre="persistente"))\n    s.commit()',
                 '    s.add(Usuario(nombre="persistente"))\n    s.flush()\n    s.rollback()'),
    "cte": ("con_cte", "SELECT 50 AS v", "SELECT 51 AS v"),
    "comentario": ("con_comentario", "SET puntos = 60", "SET puntos = 61"),
    "text": ("con_text", '{"p": 10', '{"p": 11'),
}


def _grabar_efectos(tmp_path, nombre, modulo):
    p = tmp_path / ("p_" + nombre)
    p.mkdir()
    (p / "m.py").write_text(modulo, encoding="utf-8")
    (p / "test_e.py").write_text(TEST_EFECTOS, encoding="utf-8")
    r = _pytest(p, "-p", "oro_plugin", f"--oro-grabar={tmp_path / ('g_' + nombre)}", f"--oro-observar={OBS_EFECTOS}",
                "--oro-fijar=reloj,uuid,random")
    assert r.returncode == 0, r.stdout[-1500:]
    return tmp_path / ("g_" + nombre)


@pytest.mark.parametrize("variante", sorted(VARIANTES))
def test_n2_efectos_que_se_escapaban(variante, tmp_path):
    """N2: commit frente a rollback, `WITH … UPDATE`, un comentario delante del UPDATE: el oro tiene que cambiar.
    Antes (oro_plugin 2.0.0): rollback, cte y comentario salían IGUAL."""
    funcion, viejo, nuevo = VARIANTES[variante]
    assert viejo in BASE_EFECTOS
    g_base = _grabar_efectos(tmp_path, "base", BASE_EFECTOS)
    g_var = _grabar_efectos(tmp_path, variante, BASE_EFECTOS.replace(viejo, nuevo, 1))
    fichero = f"m__{funcion}.jsonl"
    assert not filecmp.cmp(g_base / "oro" / fichero, g_var / "oro" / fichero, shallow=False)


def test_n2_final_y_operaciones(tmp_path):
    """N2: cada efecto lleva «final»; el UPDATE con WITH y con comentario delante se reconoce como update."""
    g = _grabar_efectos(tmp_path, "base", BASE_EFECTOS)
    commit = _lineas(g, "m__con_commit.jsonl")[0]["efectos_bd"]["usuarios"][0]
    assert commit["operacion"] == "insert" and commit["final"] == "commit"
    for f in ("m__con_cte.jsonl", "m__con_comentario.jsonl"):
        e = _lineas(g, f)[0]["efectos_bd"]["usuarios"][0]
        assert e["operacion"] == "update" and e["final"] == "commit"
    g_rb = _grabar_efectos(tmp_path, "rb", BASE_EFECTOS.replace(
        '    s.add(Usuario(nombre="persistente"))\n    s.commit()',
        '    s.add(Usuario(nombre="persistente"))\n    s.flush()\n    s.rollback()', 1))
    rb = _lineas(g_rb, "m__con_commit.jsonl")[0]["efectos_bd"]["usuarios"][0]
    assert rb["operacion"] == "insert" and rb["final"] == "rollback"


def test_n2_clasificador():
    """N2: lo que no es claramente lectura ni se reconoce como escritura sale «desconocida» (la línea es débil)."""
    sys.path.insert(0, HERR)
    try:
        import oro_plugin
    finally:
        sys.path.remove(HERR)
    c = oro_plugin.clasificar_sentencia
    assert c("/* a */ UPDATE t SET x = 1") == ("escritura", "update")
    assert c("-- nota\nDELETE FROM t") == ("escritura", "delete")
    assert c("WITH x AS (SELECT 1) UPDATE t SET y = 1") == ("escritura", "update")
    assert c("WITH x AS (SELECT 1) SELECT * FROM x")[0] == "lectura"
    assert c("TRUNCATE TABLE t") == ("escritura", "truncate")
    assert c("COPY t FROM STDIN") == ("escritura", "copy")
    assert c("SELECT * FROM t FOR UPDATE")[0] == "escritura"
    assert c("SELECT a INTO nueva FROM t")[0] == "escritura"
    assert c("CALL limpiar()")[0] == "desconocida"
    assert c("DO $$ BEGIN END $$")[0] == "desconocida"
    assert c("EXPLAIN ANALYZE UPDATE t SET x = 1")[0] == "desconocida"
    assert c("EXPLAIN SELECT 1")[0] == "lectura"
    assert c("SHOW search_path")[0] == "lectura"
    assert c("COMMIT")[0] == "control"


def test_n4_urandom_importado_antes(tmp_path):
    """N4: `from os import urandom` hecho al importar el módulo también queda fijado (dos grabaciones iguales).
    `ssl.RAND_bytes` (OpenSSL) NO se puede fijar: sigue distinto y está en LIMITACIONES.md."""
    p = tmp_path / "p"
    shutil.copytree(os.path.join(R2, "urandom"), p)
    obs = "--oro-observar=m:token_secrets,m:token_sysrandom,m:token_importado,m:token_ssl,m:dos_tokens"
    for g in ("g1", "g2"):
        r = _pytest(p, "-p", "oro_plugin", f"--oro-grabar={tmp_path / g}", obs, "--oro-fijar=reloj,uuid,random,hashes")
        assert r.returncode == 0, r.stdout[-1500:]
    iguales = {f: filecmp.cmp(tmp_path / "g1" / "oro" / f, tmp_path / "g2" / "oro" / f, shallow=False)
               for f in ("m__token_secrets.jsonl", "m__token_sysrandom.jsonl", "m__token_importado.jsonl",
                         "m__dos_tokens.jsonl", "m__token_ssl.jsonl")}
    assert iguales == {"m__token_secrets.jsonl": True, "m__token_sysrandom.jsonl": True,
                       "m__token_importado.jsonl": True, "m__dos_tokens.jsonl": True, "m__token_ssl.jsonl": False}


def test_n5_todo_control_sale_2(tmp_path):
    """N5: con todas las funciones en --control, red.py sale con 2 y un mensaje claro (antes: errores confusos)."""
    p = tmp_path / "p"
    shutil.copytree(os.path.join(R2, "control"), p)
    r = subprocess.run([sys.executable, os.path.join(HERR, "red.py"), "--proyecto", str(p), "--salida",
                        str(tmp_path / "s"), "--fichero", "modl.py", "--control", "modl:bien", "--pruebas", "tests",
                        "--pruebas-nuevas", "tests_red"], env=_entorno(), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300)
    assert r.returncode == 2
    assert "todas las funciones son de control" in r.stdout


def test_n5_control_en_el_indice(tmp_path):
    """N5: las funciones de control constan en oro/indice.json («control»)."""
    p = tmp_path / "p"
    shutil.copytree(os.path.join(R2, "control"), p)
    with open(p / "modl.py", "a", encoding="utf-8") as f:
        f.write("\n\ndef sin_pruebas(x):\n    return x\n")
    r = _pytest(p, "tests", "tests_red", "-p", "oro_plugin", f"--oro-grabar={tmp_path / 'g'}",
                "--oro-observar=modl:bien", "--oro-control=modl:sin_pruebas")
    assert r.returncode == 0, r.stdout[-1500:]
    indice = json.load(open(tmp_path / "g" / "oro" / "indice.json", encoding="utf-8"))
    assert indice["control"] == ["modl:sin_pruebas"] and indice["formato"] == "oro/7"
