"""La lista de contenedores protegidos (los de producción de la máquina) es configurable y va vacía en el repositorio.

Se prueba con nombres ficticios y contenedores simulados (el mapa puerto → contenedor que daría `docker ps`): ninguna
prueba mira ni toca un contenedor de verdad.
"""
import importlib
import sys

import pytest

from conftest import HERRAMIENTAS

PROD = "pg_produccion_ficticio"
CFG = {"DATABASE_URL": "postgresql://u:p@127.0.0.1:5432/app"}


@pytest.fixture()
def cs(monkeypatch, tmp_path):
    """comprobar_servicios importado de la carpeta que se prueba, con la protección de la máquina aislada."""
    monkeypatch.syspath_prepend(str(HERRAMIENTAS))
    monkeypatch.delenv("CONTENEDORES_PROTEGIDOS", raising=False)
    vacio = tmp_path / "vacio.txt"
    vacio.write_text("", encoding="utf-8")
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS_FICHERO", str(vacio))
    sys.modules.pop("comprobar_servicios", None)
    modulo = importlib.import_module("comprobar_servicios")
    yield modulo
    sys.modules.pop("comprobar_servicios", None)


def codigo(cs):
    return cs.evaluar("generico", CFG, [f"127.0.0.1:5432={PROD}"], [], "postgresql", cont={5432: PROD},
                      oidos={5432})["codigo"]


def test_en_el_repositorio_la_lista_va_vacia(cs):
    assert cs.LISTA_NEGRA == []
    assert cs.contenedores_protegidos() == ([], None)
    assert codigo(cs) == 0            # sin protegerlo, un contenedor declarado con su nombre se acepta


def test_la_variable_lo_protege(cs, monkeypatch):
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS", "redis_*, pg_produccion_*")
    assert codigo(cs) == 1


def test_el_fichero_lo_protege(cs, monkeypatch, tmp_path):
    f = tmp_path / "protegidos.txt"
    f.write_text("# los de producción\n\npg_produccion_*   # la base\n", encoding="utf-8")
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS_FICHERO", str(f))
    assert cs.contenedores_protegidos() == (["pg_produccion_*"], None)
    r = cs.evaluar("generico", CFG, [f"127.0.0.1:5432={PROD}"], [], "postgresql", cont={5432: PROD}, oidos={5432})
    assert r["codigo"] == 1
    base = next(e for e in r["servicios"] if e["categoria"] == "base")
    assert base["veredicto"] == "local REAL" and "protegido" in base["motivo"]


def test_fichero_declarado_que_no_existe_es_sin_medir(cs, monkeypatch, tmp_path):
    """Una lista que no se pudo leer nunca cuenta como «vacía»."""
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS_FICHERO", str(tmp_path / "no_existe.txt"))
    assert codigo(cs) == 3


def test_otro_nombre_no_queda_protegido(cs, monkeypatch):
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS", "redis_produccion")
    assert codigo(cs) == 0


def test_la_proteccion_llega_a_las_pasadas_con_entorno_limpio(monkeypatch, tmp_path):
    """linea_base.py y pruebas_proyecto.py lanzan pytest con un entorno limpio: la lista tiene que pasar."""
    monkeypatch.syspath_prepend(str(HERRAMIENTAS))
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS", "pg_produccion_*")
    monkeypatch.setenv("CONTENEDORES_PROTEGIDOS_FICHERO", str(tmp_path / "p.txt"))
    sys.modules.pop("linea_base", None)
    lb = importlib.import_module("linea_base")
    try:
        env = lb.entorno_limpio(sys.executable, None, [])
    finally:
        sys.modules.pop("linea_base", None)
    assert env.get("CONTENEDORES_PROTEGIDOS") == "pg_produccion_*"
    assert env.get("CONTENEDORES_PROTEGIDOS_FICHERO") == str(tmp_path / "p.txt")
    texto = (HERRAMIENTAS / "pruebas_proyecto.py").read_text(encoding="utf-8")
    assert '"CONTENEDORES_PROTEGIDOS", "CONTENEDORES_PROTEGIDOS_FICHERO"' in texto


def test_ningun_nombre_de_otra_maquina_en_las_herramientas():
    """En el repositorio no queda ninguna regla con nombres de contenedores de una máquina concreta."""
    texto = (HERRAMIENTAS / "comprobar_servicios.py").read_text(encoding="utf-8")
    assert "LISTA_NEGRA = []" in texto            # la lista de la máquina vive fuera: variable o fichero
