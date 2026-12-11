"""Ronda 5 (B-1 de la reverificación de la ronda 4) en la red: oro/6 mide por ALCANCE. El estado de un módulo del
proyecto al que la función medida llega sin nombrarlo (por una auxiliar del mismo módulo que recorre funciones
registradas en otro) queda en «estado». Falla con el plugin de antes (oro/5, por nombre) y pasa con el de ahora.

Casos (cambios de buena fe, una línea): el oro5c exacto (lista de extensiones), un diccionario de funciones, señales
al estilo de Django o Flask (lista de receptores en otro módulo, conectados desde un tercero) y dos niveles de
auxiliares. Y dos inocentes, que no dejan «estado»: reescribir la expresión y una auxiliar pura de dos niveles.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

AQUI = os.path.dirname(os.path.abspath(__file__))
HERR = os.path.normpath(os.path.join(os.environ.get("AGENTES_CLAUDE") or os.path.join(AQUI, "..", "..", "claude"),
                                     "skills", "red-de-pruebas", "herramientas"))

EXTENSIONES = '''USOS = {"n": 0}


def neutra(p):
    USOS["n"] += 1
    return p


REGISTRADAS = [neutra]
FILTROS = {"neutro": neutra}
'''
SENALES = '''RECEPTORES = []


def conectar(f):
    RECEPTORES.append(f)
    return f


def enviar(**datos):
    for receptor in RECEPTORES:
        receptor(**datos)
'''
AUDITORIA = '''import senales

VISTOS = []


@senales.conectar
def apuntar(precio=None, **_):
    VISTOS.append(precio)
'''
BASE = '''import senales
from extensiones import REGISTRADAS as _EXTENSIONES, FILTROS as _FILTROS


def _aplicar_extensiones(p):
    for extension in _EXTENSIONES:
        p = extension(p)
    return p


def _aplicar_filtros(p):
    for f in _FILTROS.values():
        p = f(p)
    return p


def _avisar(p):
    senales.enviar(precio=p)
    return p


def _paso2(p):
    for extension in _EXTENSIONES:
        p = extension(p)
    return p


def _paso1(p):
    return _paso2(p)


def _redondeo(x):
    return _r2(x)


def _r2(x):
    return round(x, 2)


def precio_final(precio, descuento):
    if descuento > 90:
        descuento = 90
    return round(precio * (100 - descuento) / 100, 2)
'''
RET = "    return round(precio * (100 - descuento) / 100, 2)"
CASOS = {
    "oro5c_lista_de_extensiones": ("    return round(_aplicar_extensiones(precio) * (100 - descuento) / 100, 2)",
                                   "global extensiones.USOS: cambiado"),
    "diccionario_de_funciones": ("    return round(_aplicar_filtros(precio) * (100 - descuento) / 100, 2)",
                                 "global extensiones.USOS: cambiado"),
    "senales_receptores_en_otro_modulo": ("    return round(_avisar(precio) * (100 - descuento) / 100, 2)",
                                          "global auditoria.VISTOS: cambiado"),
    "dos_niveles_de_auxiliares": ("    return round(_paso1(precio) * (100 - descuento) / 100, 2)",
                                  "global extensiones.USOS: cambiado"),
}
INOCENTES = {
    "reescribir_la_expresion": "    factor = (100 - descuento) / 100\n    return round(precio * factor, 2)",
    "auxiliar_pura_de_dos_niveles": "    return _redondeo(precio * (100 - descuento) / 100)",
}
PRUEBA = ("import auditoria\nfrom calculos import precio_final\n\n\ndef test_p():\n"
          "    assert precio_final(100.0, 10) == 90.0\n    assert precio_final(50.0, 95) == 5.0\n")


def _grabar(tmp_path, nombre, codigo):
    p = tmp_path / nombre
    p.mkdir()
    for f, texto in (("calculos.py", codigo), ("extensiones.py", EXTENSIONES), ("senales.py", SENALES),
                     ("auditoria.py", AUDITORIA), ("test_c.py", PRUEBA)):
        (p / f).write_text(texto, encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([HERR, str(p)]), PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                        "-p", "oro_plugin", f"--oro-grabar={p / 'g'}", "--oro-observar=calculos:precio_final",
                        "--oro-fijar=reloj,uuid,random"], cwd=str(p), env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=600)
    assert r.returncode == 0, (r.stdout[-2000:], r.stderr[-2000:])
    return [json.loads(x) for f in sorted((p / "g" / "oro").glob("*.jsonl"))
            for x in f.read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def antes(tmp_path_factory):
    return _grabar(tmp_path_factory.mktemp("antes"), "antes", BASE)


@pytest.mark.parametrize("caso", sorted(CASOS))
def test_oro6_mide_el_estado_que_la_funcion_alcanza(tmp_path, antes, caso):
    linea, esperado = CASOS[caso]
    lb = _grabar(tmp_path, "despues", BASE.replace(RET, linea, 1))
    assert not any("estado" in x or "estado_opaco" in x for x in antes), antes
    assert lb and all(any(e.startswith(esperado) for e in x.get("estado", [])) for x in lb), lb


@pytest.mark.parametrize("caso", sorted(INOCENTES))
def test_oro6_un_cambio_inocente_no_deja_estado(tmp_path, antes, caso):
    lb = _grabar(tmp_path, "despues", BASE.replace(RET, INOCENTES[caso], 1))
    sin_campos = [{k: v for k, v in x.items() if k not in ("estado", "estado_opaco")} for x in lb]
    assert not any("estado" in x or "estado_opaco" in x for x in lb), lb
    assert sin_campos == antes                                   # el oro es igual: CONSERVA en el oro


def test_oro6_presupuesto_agotado_en_otro_modulo_es_opaco(tmp_path):
    """Un módulo alcanzado con tablas que pasan el presupuesto de la llamada: «<presupuesto agotado>» (débil), no un
    silencio que se daría por igual."""
    p = tmp_path / "pres"
    p.mkdir()
    (p / "tablas.py").write_text("".join(f"T{i} = [[j, j + 1] for j in range(1999)]\n" for i in range(14)),
                                 encoding="utf-8")
    codigo = ("import tablas\n\n\ndef precio_final(precio, descuento):\n    if tablas is None:\n        return 0\n"
              + BASE.split("def precio_final(precio, descuento):\n")[1])
    (p / "calculos.py").write_text(codigo, encoding="utf-8")
    for f, texto in (("extensiones.py", EXTENSIONES), ("senales.py", SENALES), ("auditoria.py", AUDITORIA),
                     ("test_c.py", PRUEBA)):
        (p / f).write_text(texto, encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([HERR, str(p)]), PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                        "-p", "oro_plugin", f"--oro-grabar={p / 'g'}", "--oro-observar=calculos:precio_final"],
                       cwd=str(p), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=600)
    assert r.returncode == 0, (r.stdout[-2000:], r.stderr[-2000:])
    lineas = [json.loads(x) for f in sorted((p / "g" / "oro").glob("*.jsonl"))
              for x in f.read_text(encoding="utf-8").splitlines()]
    assert lineas and all("<presupuesto agotado>" in x.get("estado_opaco", []) for x in lineas), lineas


def test_oro6_alcance_recortado_es_opaco(tmp_path):
    """Una cadena de auxiliares más larga que el límite de profundidad: «<alcance recortado>» en estado_opaco."""
    cadena = "".join(f"def _a{i}(p):\n    return _a{i + 1}(p)\n\n\n" for i in range(12)) + "def _a12(p):\n    return p\n\n\n"
    codigo = cadena + BASE.replace(RET, "    return round(_a0(precio) * (100 - descuento) / 100, 2)", 1)
    lineas = _grabar(tmp_path, "cadena", codigo)
    assert lineas and all("<alcance recortado>" in x.get("estado_opaco", []) for x in lineas), lineas
