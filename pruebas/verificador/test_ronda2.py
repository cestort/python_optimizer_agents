"""Regresión de la verificación final del paquete integrado (ronda 2), en el verificador y en su gancho. Cada prueba
falla con el código de antes del arreglo y pasa con el de ahora."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import GANCHOS, HERR

PRE = GANCHOS / "ordenes_permitidas.py"
PY = Path(sys.executable).as_posix()


def _decidir(entrada: dict, env=None) -> int:
    return subprocess.run([sys.executable, str(PRE)], input=json.dumps(entrada), capture_output=True, text=True,
                          encoding="utf-8", env=env).returncode


# --------------------------------------------------------------------------------------------- A1 y A2 (gancho)

ESCAPES_LEER = [".git/./config", ".git//config", "pkg/../.git/config", "certs/servidor.key.", "server.pem.",
                "secretos./token.txt", "secretos /token.txt", "SERVER.PEM", "x.key:$DATA"]


@pytest.mark.parametrize("ruta", ESCAPES_LEER)
def test_a1_read_de_un_secreto_disfrazado_se_bloquea(tmp_path, ruta):
    assert _decidir({"tool_name": "Read", "tool_input": {"file_path": f"{tmp_path.as_posix()}/{ruta}"},
                     "cwd": tmp_path.as_posix()}) == 2


@pytest.mark.parametrize("ruta", [".git/./config", ".git//config", "certs/servidor.key.", "secretos./token.txt"])
def test_a1_cat_de_un_secreto_disfrazado_se_bloquea(tmp_path, ruta):
    assert _decidir({"tool_name": "Bash", "tool_input": {"command": f"cat {tmp_path.as_posix()}/{ruta}"},
                     "cwd": tmp_path.as_posix()}) == 2


def test_a1_write_a_un_flujo_alterno_ntfs_se_bloquea(tmp_path):
    env = dict(os.environ, VERIFICADOR_RESULTADOS=str(tmp_path))
    assert _decidir({"tool_name": "Write", "tool_input": {"file_path": f"{tmp_path.as_posix()}/x.py:flujo.md"},
                     "cwd": tmp_path.as_posix()}, env) == 2
    assert _decidir({"tool_name": "Write", "tool_input": {"file_path": f"{tmp_path.as_posix()}/informe.md"},
                     "cwd": tmp_path.as_posix()}, env) == 0


@pytest.mark.parametrize("ruta", ["pkg/m.py", "README.md", ".git/HEAD", "pkg/environment.py"])
def test_a1_lo_inocuo_pasa(tmp_path, ruta):
    assert _decidir({"tool_name": "Read", "tool_input": {"file_path": f"{tmp_path.as_posix()}/{ruta}"},
                     "cwd": tmp_path.as_posix()}) == 0


def test_a2_la_autoprueba_del_gancho_prueba_los_secretos(tmp_path):
    """Con es_secreto roto (siempre False), la autoprueba del gancho tiene que fallar (antes salía 49/49)."""
    roto = tmp_path / "ganchos" / "ordenes_permitidas.py"
    roto.parent.mkdir()
    texto = PRE.read_text(encoding="utf-8")
    texto = texto.replace("def es_secreto(texto: str", "def es_secreto(*_a, **_k):\n    return False\n\n\n"
                          "def _es_secreto_original(texto: str")
    roto.write_text(texto, encoding="utf-8")
    r = subprocess.run([sys.executable, str(roto), "--autoprueba"], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode != 0 and "secreto" in r.stdout, r.stdout[-1500:]


# --------------------------------------------------------------------------------------------- B4 (estado del proceso)

BASE = "_TOPE = 90\n\n\ndef precio(p, d):\n    if d > _TOPE:\n        d = _TOPE\n    return round(p * (100 - d) / 100, 2)\n"


def _arboles(tmp_path, despues, antes=BASE):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "m.py").write_text(antes, encoding="utf-8")
    (b / "m.py").write_text(despues, encoding="utf-8")
    return a, b


@pytest.mark.parametrize("nombre, despues, salta", [
    ("una_linea", "_VISTOS = []\n" + BASE.replace("    return round(", "    return _VISTOS.append(p) or round("), True),
    ("aparte", "_VISTOS = []\n" + BASE.replace("    return round(", "    _VISTOS.append(p)\n    return round("), True),
    ("dict", "_C = {}\n" + BASE.replace("    return round(p * (100 - d) / 100, 2)",
                                         "    r = round(p * (100 - d) / 100, 2)\n    _C[p] = r\n    return r"), True),
    ("lru_cache", "from functools import lru_cache\n" + BASE.replace("def precio", "@lru_cache(None)\ndef precio"),
     True),
    ("constante_sin_cambiar_y_refactor", BASE.replace("    if d > _TOPE:\n        d = _TOPE\n",
                                                       "    d = min(d, _TOPE)\n"), False),
])
def test_b4_estado_del_proceso(tmp_path, nombre, despues, salta):
    a, b = _arboles(tmp_path, despues)
    r = subprocess.run([sys.executable, str(HERR / "estado_proceso.py"), "--antes", str(a), "--despues", str(b)],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == (1 if salta else 0), r.stdout + r.stderr


def test_b4_verificar_deja_el_estado_global_en_no_comprobado(tmp_path):
    """La variante de una línea, de punta a punta en verificar.py: NO COMPROBADO con el motivo."""
    a, b = _arboles(tmp_path, "_VISTOS = []\n" + BASE.replace("    return round(", "    return _VISTOS.append(p) or round("))
    for d in (a, b):
        (d / "test_m.py").write_text("from m import precio\n\ndef test_p():\n    assert precio(100.0, 10) == 90.0\n",
                                     encoding="utf-8")
    r = subprocess.run([sys.executable, str(HERR / "verificar.py"), "--antes", str(a), "--despues", str(b),
                        "--salida", str(tmp_path / "v"), "--sin-autoprueba", "--sin-mutacion"],
                       capture_output=True, text=True, encoding="utf-8", timeout=900)
    v = json.loads((tmp_path / "v" / "veredicto.json").read_text(encoding="utf-8"))
    assert v["veredicto"] == "NO COMPROBADO", v["veredicto"]
    assert any("estado del proceso no observado" in m for m in v["motivos_sin_medir"]), v["motivos_sin_medir"]


# --------------------------------------------------------------------------------------------- A4 y P1

def test_a4_no_queda_un_veredicto_viejo_si_el_instrumento_falla(tmp_path):
    """Con el puerto de la autoprueba ocupado (por un servidor propio en 9034), la autoprueba de corte_red falla. Antes,
    verificar.py se caía al imprimir (KeyError) y dejaba el veredicto.json de la pasada anterior («CONSERVA»)."""
    import socket
    salida = tmp_path / "v"
    salida.mkdir()
    (salida / "veredicto.json").write_text(json.dumps({"veredicto": "CONSERVA (mismo AST)", "codigo": 0}),
                                           encoding="utf-8")
    a, b = _arboles(tmp_path, BASE.replace("# x", ""))
    ocupado = socket.socket()
    ocupado.bind(("127.0.0.1", 9034))
    ocupado.listen(1)
    try:
        r = subprocess.run([sys.executable, str(HERR / "verificar.py"), "--antes", str(a), "--despues", str(b),
                            "--salida", str(salida)], capture_output=True, text=True, encoding="utf-8", timeout=1200,
                           env=dict(os.environ, AUTOPRUEBA_PUERTO="9034"))
    finally:
        ocupado.close()
    v = json.loads((salida / "veredicto.json").read_text(encoding="utf-8"))
    assert "CONSERVA" not in v["veredicto"] and v["codigo"] != 0, (r.returncode, v)
    assert "Traceback" not in r.stderr, r.stderr[-1500:]


def test_a4_imprimir_no_se_cae_sin_motivos():
    sys.path.insert(0, str(HERR))
    try:
        import verificar
        verificar.imprimir({"veredicto": "NO COMPROBADO: el instrumento falla", "codigo": 4, "pasos": {}})
    finally:
        sys.path.remove(str(HERR))
        sys.modules.pop("verificar", None)


def test_p1_el_puerto_de_la_autoprueba_no_es_fijo():
    texto = (HERR / "verificar.py").read_text(encoding="utf-8")
    assert '"9011"' not in texto and "puerto_libre()" in texto


# --------------------------------------------------------------------------------------------- fines de línea

def test_huella_de_red_json_con_el_antes_en_crlf(tmp_path):
    """La red graba la huella sin fines de línea; el antes (copia de trabajo en CRLF) casa igual."""
    sys.path.insert(0, str(HERR))
    try:
        import verificar
        antes = tmp_path / "antes"
        antes.mkdir()
        (antes / "m.py").write_bytes(b"def f():\r\n    return 1\r\n")
        red = tmp_path / "red"
        (red / "red").mkdir(parents=True)
        sha_lf = hashlib.sha256(b"def f():\n    return 1\n").hexdigest()
        (red / "red" / "red.json").write_text(json.dumps({"ordenes": [
            {"paso": "oro1", "huella": {"objetivos": {"m.py": sha_lf}, "pruebas": {}}}]}), encoding="utf-8")
        r = verificar.comprobar_red_json(red, antes)
        assert not r["motivos"], r["motivos"]
    finally:
        sys.path.remove(str(HERR))
        sys.modules.pop("verificar", None)
