"""equivalencia.py contra ficheros de oro hechos a mano con el contrato 1 (y el índice de oro_plugin 1.0.0)."""
import json
import subprocess
import sys

import pytest

from conftest import HERR
from equivalencia import comparar_oros, leer_oro


def oro(carpeta, funciones: dict, indice_extra=None, indice=True):
    """funciones: {"mod:func": [llamadas]}"""
    d = carpeta / "oro"
    d.mkdir(parents=True)
    for objetivo, llamadas in funciones.items():
        nombre = objetivo.replace(":", "__", 1) + ".jsonl"
        (d / nombre).write_text("".join(json.dumps(x, sort_keys=True) + "\n" for x in llamadas), encoding="utf-8")
    if indice:
        ind = {"formato": "oro/1", "commit": "abc", "fijado": ["reloj"], "completo": True,
               "funciones": [{"objetivo": o, "fichero": o.replace(":", "__", 1) + ".jsonl", "estado": "observada",
                              "llamadas": len(l)} for o, l in funciones.items()]}
        ind.update(indice_extra or {})
        (d / "indice.json").write_text(json.dumps(ind), encoding="utf-8")
    return carpeta


def ll(orden, resultado=None, excepcion=None, args=None, prueba="tests/test_m.py::test_a", **extra):
    return {"prueba": prueba, "orden": orden, "args": [1] if args is None else args, "kwargs": {},
            "resultado": resultado, "excepcion": excepcion, "normalizado": [], **extra}


BASE = {"m:f": [ll(1, 2), ll(2, {"a": [1, 2]}), ll(3, None, {"tipo": "ValueError", "args": ["malo"]})]}


def comparar(tmp_path, despues, antes=None, **kw):
    a = leer_oro(oro(tmp_path / "a", antes or BASE))
    b = leer_oro(oro(tmp_path / "b", despues, **kw))
    return comparar_oros(a, b)


def con(cambio):
    d = json.loads(json.dumps(BASE))
    cambio(d["m:f"])
    return d


def test_identico(tmp_path):
    r = comparar(tmp_path, BASE)
    assert (r["veredicto"], r["codigo"], r["llamadas_comparadas"]) == ("EQUIVALENTE", 0, 3)


@pytest.mark.parametrize("nombre,cambio", [
    ("resultado distinto", lambda l: l[0].update(resultado=3)),
    ("int por float", lambda l: l[0].update(resultado=2.0)),
    ("bool por int", lambda l: l[0].update(resultado=True)),
    ("None por cadena vacía", lambda l: l[0].update(resultado="")),
    ("un campo menos", lambda l: l[1]["resultado"].pop("a")),
    ("orden de una lista", lambda l: l[1].update(resultado={"a": [2, 1]})),
    ("otro mensaje de excepción", lambda l: l[2].update(excepcion={"tipo": "ValueError", "args": ["Malo"]})),
    ("otra excepción", lambda l: l[2].update(excepcion={"tipo": "TypeError", "args": ["malo"]})),
    ("lanza en vez de devolver", lambda l: l[0].update(resultado=None, excepcion={"tipo": "KeyError", "args": []})),
    ("devuelve en vez de lanzar", lambda l: l[2].update(excepcion=None, resultado=0)),
    ("argumento mutado tras la llamada", lambda l: l[0].update(args=[[1, 2, 3]])),
    ("otra normalización", lambda l: l[0].update(normalizado=["fecha"])),
    ("una llamada menos", lambda l: l.pop()),
    ("una llamada más", lambda l: l.append(ll(4, 0))),
    ("un campo nuevo en la línea", lambda l: l[0].update(stdout="hola")),
])
def test_no_equivalente(tmp_path, nombre, cambio):
    r = comparar(tmp_path, con(cambio))
    assert r["veredicto"] == "NO EQUIVALENTE", nombre
    assert r["codigo"] == 1


def test_diferencia_con_ruta(tmp_path):
    r = comparar(tmp_path, con(lambda l: l[1].update(resultado={"a": [1, 3]})))
    assert "resultado.a[1]: 2 frente a 3" in r["funciones"][0]["diferencias"][0]


def test_vacio_en_un_lado(tmp_path):
    r = comparar(tmp_path, {"m:f": []})
    assert r["veredicto"] == "NO EQUIVALENTE"


def test_vacio_en_los_dos_es_sin_medir(tmp_path):
    r = comparar(tmp_path, {"m:f": []}, antes={"m:f": []})
    assert r["codigo"] == 3


def test_funcion_que_falta_en_el_despues(tmp_path):
    r = comparar(tmp_path, {}, indice=False)
    assert r["veredicto"] == "NO EQUIVALENTE"


def test_repr_igual_es_debil(tmp_path):
    a = {"m:f": [ll(1, {"__repr__": "<Obj at 0x7f00aa11>"})]}
    b = {"m:f": [ll(1, {"__repr__": "<Obj at 0x7f00bb22>"})]}
    r = comparar(tmp_path, b, antes=a)
    assert (r["veredicto"], r["codigo"], r["llamadas_debiles"]) == ("EQUIVALENTE DÉBIL", 0, 1)


def test_repr_distinto(tmp_path):
    r = comparar(tmp_path, {"m:f": [ll(1, {"__repr__": "<Obj b>"})]}, antes={"m:f": [ll(1, {"__repr__": "<Obj a>"})]})
    assert r["veredicto"] == "NO EQUIVALENTE"


@pytest.mark.parametrize("a,b", [
    ({"__tipo__": "builtins.tuple", "__estado__": [1]}, {"__tipo__": "builtins.list", "__estado__": [1]}),
    ({"__tipo__": "x.Y", "__estado__": {"v": 1}}, {"__tipo__": "x.Y", "__estado__": {"v": 2}}),
    ({"__tipo__": "x.Y"}, {"__tipo__": "x.Y"}),                     # sin estado: desconocido
    ({"__otra_marca__": 1}, {"__otra_marca__": 1}),                 # marca desconocida
    ({"__repr__": "1"}, 1),                                         # uno por repr y otro no
])
def test_tipos(tmp_path, a, b):
    r = comparar(tmp_path, {"m:f": [ll(1, b)]}, antes={"m:f": [ll(1, a)]})
    assert r["veredicto"] == "NO EQUIVALENTE"


def test_nan_igual_a_nan(tmp_path):
    nan = {"__tipo__": "builtins.float", "__estado__": "nan"}
    r = comparar(tmp_path, {"m:f": [ll(1, nan)]}, antes={"m:f": [ll(1, nan)]})
    assert r["veredicto"] == "EQUIVALENTE"


def test_ninguna_clave_casa_es_sin_medir(tmp_path):
    """Pasó en la prueba de fuego: con otro rootdir los nodeid cambian y todo «falta». Es el instrumento."""
    b = {"m:f": [dict(x, prueba="otra/raiz/" + x["prueba"]) for x in BASE["m:f"]]}
    r = comparar(tmp_path, b)
    assert r["codigo"] == 3 and any("NINGUNA llamada casa" in a for a in r["avisos"])


def test_indice_incompleto_es_sin_medir(tmp_path):
    r = comparar(tmp_path, BASE, indice_extra={"completo": False, "avisos": ["xdist"]})
    assert r["codigo"] == 3


def test_indice_que_no_cuadra(tmp_path):
    d = oro(tmp_path / "b", BASE)
    ind = json.loads((d / "oro" / "indice.json").read_text(encoding="utf-8"))
    ind["funciones"][0]["llamadas"] = 7
    (d / "oro" / "indice.json").write_text(json.dumps(ind), encoding="utf-8")
    r = comparar_oros(leer_oro(oro(tmp_path / "a", BASE)), leer_oro(d))
    assert r["codigo"] == 3


def test_cli_codigos(tmp_path):
    oro(tmp_path / "a", BASE)
    oro(tmp_path / "b", con(lambda l: l[0].update(resultado=5)))
    h = str(HERR / "equivalencia.py")
    igual = subprocess.run([sys.executable, h, "--antes", str(tmp_path / "a"), "--despues", str(tmp_path / "a")])
    distinto = subprocess.run([sys.executable, h, "--antes", str(tmp_path / "a"), "--despues", str(tmp_path / "b"),
                               "--salida", str(tmp_path / "r.json")], capture_output=True, text=True,
                              encoding="utf-8")
    uso = subprocess.run([sys.executable, h, "--antes", str(tmp_path / "a")], capture_output=True)
    ayuda = subprocess.run([sys.executable, h, "--help"], capture_output=True)
    assert (igual.returncode, distinto.returncode, uso.returncode, ayuda.returncode) == (0, 1, 2, 0)
    assert json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["veredicto"] == "NO EQUIVALENTE"
