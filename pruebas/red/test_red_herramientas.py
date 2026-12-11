"""Pruebas propias del bloque B (red de pruebas).

- Cada herramienta: `--help` sale con 0 y `--autoprueba` sale con 0 (cada autoprueba lleva un caso que debe pasar y
  otro que debe fallar).
- El oro grabado DOS VECES sobre el mismo código da ficheros idénticos, en las tres miniaplicaciones (Django con
  pytest-django, Flask y FastAPI), también con las pruebas en dos órdenes aleatorios distintos.
- Cada línea del oro cumple el contrato 1 y cada instantánea el contrato 2.
- Las instantáneas grabadas dos veces son idénticas.

Se ejecuta con el venv del bloque B:
    venv/Scripts/python -m pytest pruebas -q -p no:randomly -p no:cacheprovider
Escribe solo en carpetas temporales; en el banco no deja nada (PYTHONDONTWRITEBYTECODE=1, sin caché de pytest).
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
BANCO = os.path.normpath(os.path.join(AQUI, "..", "miniapps"))
HERRAMIENTAS = ["oro_plugin.py", "red_cortada.py", "corte_red.py", "pruebas_vacias.py", "instantaneas.py", "centinela.py",
                "mutacion.py", "generar_casos.py", "lanzar_pytest.py", "red.py", "contar_consultas.py", "versiones.py"]
CLAVES_ORO = {"prueba", "orden", "args", "kwargs", "resultado", "excepcion", "normalizado"}

MINIS = {
    "mini_flask": "mini_flask.calculos:precio_final,mini_flask.azar:ticket,mini_flask.calculos:categoria_edad",
    "mini_fastapi": ("mini_fastapi.principal:crear_pedido,mini_fastapi.principal:lista_pedidos,"
                     "mini_fastapi.calculos:precio_final"),
    "mini_django": "tienda.views:pedidos,tienda.views:precio,tienda.calculos:precio_final",
}


def _entorno():
    e = dict(os.environ)
    e["PYTHONPATH"] = os.pathsep.join([HERR, e.get("PYTHONPATH", "")])
    e["PYTHONIOENCODING"] = "utf-8"
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    return e


def _correr(orden, cwd, tope=600):
    return subprocess.run(orden, cwd=cwd, env=_entorno(), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=tope)


@pytest.mark.parametrize("herramienta", HERRAMIENTAS)
def test_ayuda(herramienta):
    """Cae si una herramienta no responde a --help con 0 (regla 5 del diseño)."""
    r = _correr([sys.executable, os.path.join(HERR, herramienta), "--help"], HERR, 120)
    assert r.returncode == 0, r.stderr[-1000:]
    assert len(r.stdout) > 200


@pytest.mark.parametrize("herramienta", HERRAMIENTAS)
def test_autoprueba(herramienta):
    """Cae si el instrumento no distingue su caso bueno de su caso malo."""
    r = _correr([sys.executable, os.path.join(HERR, herramienta), "--autoprueba"], HERR, 900)
    assert r.returncode == 0, (r.stdout[-2000:], r.stderr[-2000:])
    assert "BIEN" in r.stdout


def _grabar(mini, carpeta, semilla=None):
    orden = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "oro_plugin",
             f"--oro-grabar={carpeta}", f"--oro-observar={MINIS[mini]}", "--oro-fijar=reloj,uuid,random,csrf"]
    orden += ["-p", "no:randomly"] if semilla is None else ["-p", "randomly", f"-p", "no:cacheprovider",
                                                              f"--randomly-seed={semilla}"]
    return _correr(orden, os.path.join(BANCO, mini))


@pytest.mark.parametrize("mini", sorted(MINIS))
def test_oro_dos_veces_identico(mini, tmp_path):
    """Cae si dos grabaciones del mismo código no dan ficheros idénticos (el verificador no podría comparar)."""
    a = _grabar(mini, tmp_path / "a")
    b = _grabar(mini, tmp_path / "b")
    c = _grabar(mini, tmp_path / "c", semilla=12345)   # otro orden de pruebas
    for r in (a, b):
        assert r.returncode == 0, (r.stdout[-2000:], r.stderr[-2000:])
    assert c.returncode == 0, (c.stdout[-2000:], c.stderr[-2000:])
    ficheros = sorted(p.name for p in (tmp_path / "a" / "oro").iterdir() if p.name != "indice.json")
    assert len(ficheros) == 3
    for nombre in ficheros:
        texto_a = (tmp_path / "a" / "oro" / nombre).read_text(encoding="utf-8")
        assert texto_a, f"{nombre} vacío"
        assert texto_a == (tmp_path / "b" / "oro" / nombre).read_text(encoding="utf-8"), nombre
        assert texto_a == (tmp_path / "c" / "oro" / nombre).read_text(encoding="utf-8"), f"{nombre} (orden)"


@pytest.mark.parametrize("mini", sorted(MINIS))
def test_oro_cumple_contrato_1(mini, tmp_path):
    """Cae si una línea o el índice se salen del contrato 1."""
    r = _grabar(mini, tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]
    indice = json.loads((tmp_path / "oro" / "indice.json").read_text(encoding="utf-8"))
    assert indice["formato"] == "oro/7"
    assert indice["completo"] is True
    for clave in ("fecha", "commit", "orden", "funciones"):
        assert clave in indice
    assert "--oro-observar=" in indice["orden"]
    for f in indice["funciones"]:
        assert f["llamadas"] > 0 and f["estado"] == "observada"
        lineas = (tmp_path / "oro" / f["fichero"]).read_text(encoding="utf-8").splitlines()
        assert len(lineas) == f["llamadas"]
        claves_orden = []
        for linea in lineas:
            d = json.loads(linea)
            # «efectos_bd» y «recursos» (opcionales, oro/2) y «estado», «estado_opaco» (oro/5)
            assert set(d) - {"efectos_bd", "recursos", "estado", "estado_opaco"} == CLAVES_ORO
            assert (d["resultado"] is None) or (d["excepcion"] is None)
            if d["excepcion"] is not None:
                assert set(d["excepcion"]) == {"tipo", "args"}
            assert isinstance(d["orden"], int) and d["orden"] >= 1
            assert "fecha" in d["normalizado"] and "uuid" in d["normalizado"]
            claves_orden.append((d["prueba"], d["orden"]))
        assert claves_orden == sorted(claves_orden)
        assert len(set(claves_orden)) == len(claves_orden)


def test_oro_no_cambia_resultado_en_rojo(tmp_path):
    """Cae si el plugin convierte una prueba en rojo en verde (o al revés)."""
    proyecto = tmp_path / "p"
    proyecto.mkdir()
    (proyecto / "m.py").write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
    (proyecto / "test_m.py").write_text("from m import f\n\ndef test_v():\n    assert f(1) == 2\n\n"
                                        "def test_r():\n    assert f(1) == 3\n", encoding="utf-8")
    base = _correr([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly"], proyecto)
    con = _correr([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                   "-p", "oro_plugin", f"--oro-grabar={tmp_path / 'o'}", "--oro-observar=m:f"], proyecto)
    assert base.returncode == 1 and con.returncode == 1
    assert "1 failed, 1 passed" in base.stdout and "1 failed, 1 passed" in con.stdout


def _instantaneas(mini, salida):
    args = {
        "mini_flask": ["--framework", "flask", "--app", "mini_flask:create_app", "--config-json", '{"TESTING": true}',
                       "--sembrar", "mini_flask.sembrado:sembrar"],
        "mini_fastapi": ["--framework", "fastapi", "--app", "mini_fastapi.principal:app",
                         "--sembrar", "mini_fastapi.sembrado:sembrar"],
        "mini_django": ["--framework", "django", "--settings", "config.settings", "--sembrar",
                        "tienda.sembrado:sembrar"],
    }[mini]
    return _correr([sys.executable, os.path.join(HERR, "instantaneas.py"), *args, "--rutas",
                    "rutas_instantaneas.json", "--salida", str(salida)], os.path.join(BANCO, mini))


@pytest.mark.parametrize("mini", sorted(MINIS))
def test_instantaneas_dos_veces_identicas_y_contrato_2(mini, tmp_path):
    """Cae si las instantáneas no son reproducibles o se salen del contrato 2."""
    a = _instantaneas(mini, tmp_path / "a")
    b = _instantaneas(mini, tmp_path / "b")
    assert a.returncode == 0 and b.returncode == 0, (a.stdout[-1500:], a.stderr[-1500:])
    nombres = sorted(p.name for p in (tmp_path / "a" / "instantaneas").iterdir() if p.name != "indice.json")
    assert len(nombres) == 11
    for n in nombres:
        ta = (tmp_path / "a" / "instantaneas" / n).read_text(encoding="utf-8")
        assert ta == (tmp_path / "b" / "instantaneas" / n).read_text(encoding="utf-8"), n
        d = json.loads(ta)
        assert n.split("__")[0] == d["metodo"]
        assert {"content-type", "location", "set-cookie"} <= set(d["cabeceras"])
        assert list(d["cabeceras"]) == sorted(d["cabeceras"]) and all(k == k.lower() for k in d["cabeceras"])
        for ck in d["cabeceras"]["set-cookie"]:
            assert set(ck) == {"nombre", "atributos"}
        assert "estado" in d and "cuerpo" in d
    pagina = json.loads((tmp_path / "a" / "instantaneas" / "GET__pagina__anonimo.json").read_text(encoding="utf-8"))
    # reloj y uuid fijados: no se tapan (M2); la hora es la del reloj fijado
    assert "2026-01-01T12:00:00" in pagina["cuerpo"] and "<uuid>" not in pagina["cuerpo"]


def test_copia_conserva_paquetes_con_nombre_de_datos(tmp_path):
    """Cae si la copia del centinela vuelve a saltarse un paquete de Python llamado como una carpeta de datos
    (CTFd tiene CTFd/utils/uploads/, y sin él la copia no importa)."""
    sys.path.insert(0, HERR)
    try:
        import _comun
    finally:
        sys.path.remove(HERR)
    origen = tmp_path / "p"
    (origen / "pkg" / "uploads").mkdir(parents=True)
    (origen / "pkg" / "uploads" / "__init__.py").write_text("X = 1\n", encoding="utf-8")
    (origen / "media").mkdir()
    (origen / "media" / "foto.bin").write_bytes(b"\0" * 10)
    (origen / ".git").mkdir()
    _comun.copiar_proyecto(str(origen), str(tmp_path / "copia"))
    assert (tmp_path / "copia" / "pkg" / "uploads" / "__init__.py").exists()
    assert not (tmp_path / "copia" / "media").exists()
    assert not (tmp_path / "copia" / ".git").exists()
