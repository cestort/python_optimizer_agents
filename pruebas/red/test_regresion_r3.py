"""Regresión de la tercera verificación (fase1/verif_B, sección «Tercera ronda» del veredicto; casos en r3/).

Casos copiados a `pruebas/casos_verificador/r3/`. N7 (--rehacer sobre código cambiado), N8 (savepoints), N9
(columnas que calcula la base), N10 (texto de «sin fallos sembrables»).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
R3 = os.path.join(AQUI, "casos_verificador", "r3")
HERR = os.path.normpath(os.path.join(os.environ.get("AGENTES_CLAUDE") or os.path.join(AQUI, "..", "..", "claude"),
                                     "skills", "red-de-pruebas", "herramientas"))
BANCO = os.path.normpath(os.path.join(AQUI, "..", "miniapps"))


def _entorno():
    return dict(os.environ, PYTHONPATH=HERR, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")


def _pytest(cwd, *args, tope=600):
    orden = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly", *args]
    return subprocess.run(orden, cwd=str(cwd), env=_entorno(), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=tope)


def _red(proyecto, salida, *extra):
    orden = [sys.executable, os.path.join(HERR, "red.py"), "--proyecto", str(proyecto), "--salida", str(salida),
             "--objetivo", "modl:bien", "--pruebas", "tests", "--pruebas-nuevas", "tests_red", "--python",
             sys.executable, "--centinelas", "2", "--tope", "120", "--mutacion", "--tope-mutacion", "300",
             "--tope-mutante", "30", *extra]
    r = subprocess.run(orden, env=_entorno(), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=1800)
    return r.returncode, json.load(open(os.path.join(salida, "red", "red.json"), encoding="utf-8"))


def test_n7_rehacer_sobre_codigo_cambiado(tmp_path):
    """N7: pasada completa sobre `bien` sin el `if x == 77`; luego se añade el `if` (ninguna prueba lo toca) y se
    repite con --rehacer centinela. ANTES (red.py 1.2.0): salida 0, «con red», ramas 4/4, 0 vivos (reutilizaba
    cobertura, oro y mutación). AHORA: lo mismo que una pasada completa (salida 1, ramas 5/6, mutantes vivos), y
    `rehecho` dice qué pasos se rehicieron porque su huella no coincidía."""
    p = tmp_path / "p"
    shutil.copytree(os.path.join(R3, "rehacer"), p)
    con_77 = (p / "modl.py").read_text(encoding="utf-8")
    (p / "modl.py").write_text(con_77.replace('    if x == 77:\n        return "raro"\n', ""), encoding="utf-8")
    cod1, r1 = _red(p, tmp_path / "s")
    assert cod1 == 0 and r1["objetivos"][0]["estado"] == "con red"
    (p / "modl.py").write_text(con_77, encoding="utf-8")
    cod2, r2 = _red(p, tmp_path / "s", "--rehacer", "centinela")
    cod3, r3 = _red(p, tmp_path / "fresca")
    o2, o3 = r2["objetivos"][0], r3["objetivos"][0]
    assert (cod2, o2["estado"]) == (cod3, o3["estado"]) == (1, "red parcial")
    assert o2["cobertura_despues"]["ramas"] == o3["cobertura_despues"]["ramas"] == 6
    assert o2["cobertura_despues"]["ramas_cubiertas"] == 5
    assert len(o2["mutantes_supervivientes"]) == len(o3["mutantes_supervivientes"]) >= 1
    assert not [o for o in r2["ordenes"] if o.get("reutilizado")]
    motivos = r2["rehecho"][-1]["rehechos_por_huella"]
    assert "oro1" in motivos and any("modl.py" in m for m in motivos["oro1"])


def test_n7_paso_sin_huella_no_se_reutiliza(tmp_path):
    """N7: un paso de una pasada antigua (sin huella) nunca se reutiliza."""
    p = tmp_path / "p"
    shutil.copytree(os.path.join(R3, "rehacer"), p)
    _red(p, tmp_path / "s")
    ruta = tmp_path / "s" / "red" / "red.json"
    datos = json.load(open(ruta, encoding="utf-8"))
    for o in datos["ordenes"]:
        o.pop("huella", None)
    json.dump(datos, open(ruta, "w", encoding="utf-8"))
    _, r2 = _red(p, tmp_path / "s", "--rehacer", "centinela")
    assert not [o for o in r2["ordenes"] if o.get("reutilizado")]
    assert all("sin huella" in " ".join(m) or "no guardó huella" in " ".join(m)
               for m in r2["rehecho"][-1]["rehechos_por_huella"].values())


def _final_por_nombre(carpeta, fichero):
    linea = json.loads(open(os.path.join(carpeta, "oro", fichero), encoding="utf-8").readline())
    return {e["parametros"]["__estado__"][0]: e["final"] for e in linea["efectos_bd"]["usuarios"]}


def test_n8_savepoint_sqlalchemy(tmp_path):
    """N8: begin_nested() y rollback del savepoint dentro de una transacción confirmada. ANTES: las dos filas con
    final «commit» e igual que con el savepoint confirmado. AHORA: «dentro» → rollback; y difiere del confirmado."""
    salidas = {}
    for caso in ("savepoint", "savepoint_commit"):
        p = tmp_path / caso
        shutil.copytree(os.path.join(R3, caso), p)
        r = _pytest(p, "-p", "oro_plugin", f"--oro-grabar={tmp_path / ('g_' + caso)}", "--oro-observar=m:con_savepoint")
        assert r.returncode == 0, r.stdout[-1500:]
        salidas[caso] = _final_por_nombre(tmp_path / ("g_" + caso), "m__con_savepoint.jsonl")
    assert salidas["savepoint"] == {"fuera": "commit", "dentro": "rollback"}
    assert salidas["savepoint_commit"] == {"fuera": "commit", "dentro": "commit"}


MOD_SQLITE = '''
def con_savepoint(con):
    con.execute("INSERT INTO t VALUES ('fuera')")
    con.execute("SAVEPOINT sp1")
    con.execute("INSERT INTO t VALUES ('dentro')")
    con.execute("ROLLBACK TO SAVEPOINT sp1")
    con.execute("RELEASE SAVEPOINT sp1")
    con.commit()
    return [r[0] for r in con.execute("SELECT x FROM t")]
'''
TEST_SQLITE = '''
import sqlite3
from paq import m


def test_sp(tmp_path):
    con = sqlite3.connect(str(tmp_path / "b.db"))
    con.execute("CREATE TABLE t (x TEXT)")
    con.commit()
    assert m.con_savepoint(con) == ["fuera"]
'''


def test_n8_savepoint_sqlite3(tmp_path):
    """N8: SAVEPOINT / ROLLBACK TO / RELEASE con sqlite3 de serie."""
    p = tmp_path / "p"
    (p / "paq").mkdir(parents=True)
    (p / "paq" / "__init__.py").write_text("", encoding="utf-8")
    (p / "paq" / "m.py").write_text(MOD_SQLITE, encoding="utf-8")
    (p / "test_m.py").write_text(TEST_SQLITE, encoding="utf-8")
    r = _pytest(p, "-p", "oro_plugin", f"--oro-grabar={tmp_path / 'g'}", "--oro-observar=paq.m:con_savepoint")
    assert r.returncode == 0, r.stdout[-1500:]
    linea = json.loads(open(tmp_path / "g" / "oro" / "paq.m__con_savepoint.jsonl", encoding="utf-8").readline())
    finales = [(e["sql"], e["final"]) for e in linea["efectos_bd"]["t"]]
    assert finales == [("INSERT INTO t VALUES ('fuera')", "commit"), ("INSERT INTO t VALUES ('dentro')", "rollback")]


DJ_VISTA = '''

def con_atomico():
    from django.db import transaction
    from datetime import datetime, timezone
    from .models import Pedido
    Pedido.objects.create(codigo="a", creado=datetime(2026, 1, 1, tzinfo=timezone.utc), cliente="a", total=1)
    try:
        with transaction.atomic():
            Pedido.objects.create(codigo="b", creado=datetime(2026, 1, 1, tzinfo=timezone.utc), cliente="b", total=1)
            raise ValueError("se deshace")
    except ValueError:
        pass
    return Pedido.objects.count()
'''
DJ_PRUEBA = '''import pytest
from tienda import views


@pytest.mark.django_db
def test_atomico():
    assert views.con_atomico() == 1
'''


def test_n8_savepoint_django(tmp_path):
    """N8: un atomic() anidado que se deshace (savepoint de Django): esa fila sale con final «rollback»; la de fuera,
    dentro de la transacción de la prueba, «abierta»."""
    copia = tmp_path / "md"
    shutil.copytree(os.path.join(BANCO, "mini_django"), copia, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    with open(copia / "tienda" / "views.py", "a", encoding="utf-8") as f:
        f.write(DJ_VISTA)
    (copia / "tests" / "test_atomico.py").write_text(DJ_PRUEBA, encoding="utf-8")
    r = _pytest(copia, "tests/test_atomico.py", "-p", "oro_plugin", f"--oro-grabar={tmp_path / 'g'}",
                "--oro-observar=tienda.views:con_atomico")
    assert r.returncode == 0, r.stdout[-1500:]
    linea = json.loads(open(tmp_path / "g" / "oro" / "tienda.views__con_atomico.jsonl", encoding="utf-8").readline())
    finales = [(e["parametros"]["__estado__"][0], e["final"]) for e in linea["efectos_bd"]["tienda_pedido"]]
    assert finales == [("a", "abierta"), ("b", "rollback")]


MOD_SERVIDOR = '''
from sqlalchemy import String, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Nota(Base):
    __tablename__ = "notas"
    id: Mapped[int] = mapped_column(primary_key=True)
    texto: Mapped[str] = mapped_column(String(50))
    estado: Mapped[str] = mapped_column(String(20), server_default=text("'nueva'"))


def crear(s):
    n = Nota(texto="hola")
    s.add(n)
    s.commit()
    return n
'''
TEST_SERVIDOR = '''
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from paq import m


def test_crear(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path}/b.db")
    m.Base.metadata.create_all(e)
    with Session(e) as s:
        assert m.crear(s).id == 1
'''


def test_n9_server_default_sin_estado(tmp_path):
    """N9: una columna con server_default que la base rellena al confirmar no se graba con la copia de antes del
    commit (que no la tenía): va a «sin_estado» y la línea es débil."""
    p = tmp_path / "p"
    (p / "paq").mkdir(parents=True)
    (p / "paq" / "__init__.py").write_text("", encoding="utf-8")
    (p / "paq" / "m.py").write_text(MOD_SERVIDOR, encoding="utf-8")
    (p / "test_m.py").write_text(TEST_SERVIDOR, encoding="utf-8")
    r = _pytest(p, "-p", "oro_plugin", f"--oro-grabar={tmp_path / 'g'}", "--oro-observar=paq.m:crear")
    assert r.returncode == 0, r.stdout[-1500:]
    linea = json.loads(open(tmp_path / "g" / "oro" / "paq.m__crear.jsonl", encoding="utf-8").readline())
    est = linea["resultado"]["__estado__"]
    assert est["sin_estado"] == ["estado"] and "estado" not in est["columnas"]
    assert "orm_valor_de_la_base" in linea["normalizado"]
    indice = json.load(open(tmp_path / "g" / "oro" / "indice.json", encoding="utf-8"))
    assert indice["funciones"][0]["llamadas_debiles"] == 1 and indice["formato"] == "oro/7"


def test_n10_texto_sin_fallos_sembrables(tmp_path):
    """N10: el centinela dice «sin fallos sembrables (centinela)» y qué tipos sabe sembrar."""
    p = tmp_path / "p"
    shutil.copytree(os.path.join(R3, "init"), p)
    salida = tmp_path / "c.json"
    subprocess.run([sys.executable, os.path.join(HERR, "centinela.py"), "--raiz", str(p), "--objetivo",
                    "modi:Trivial.__init__", "--pruebas", "tests", "--json", str(salida), "--trabajo",
                    str(tmp_path / "t")], env=_entorno(), capture_output=True, text=True, timeout=600)
    estado = json.load(open(salida, encoding="utf-8"))["objetivos"][0]["estado"]
    assert estado.startswith("sin fallos sembrables (centinela)")
    assert "comparación" in estado and "return" in estado
