"""Cada herramienta del corrector prueba su instrumento (--autoprueba 0, --help 0, sin argumentos 2), la skill no lleva
CRLF ni bytecode, y el camino entero funciona de punta a punta en una miniaplicación: pruebas de ataque generadas y
comprobadas, caracterización, huella, arreglo, tres pasos, declaración y vigilante; con la prueba del proyecto que fija
el fallo, el arreglo de ese hallazgo se para y queda pendiente."""
import json
import shutil
import sys

import pytest

from conftest import HERRAMIENTAS, RAIZ, RED, SKILL, correr

HERR = ["tres_pasos.py", "declaracion.py", "vigilante.py"]


@pytest.mark.parametrize("herramienta", HERR)
def test_autoprueba(herramienta):
    codigo, salida = correr(HERRAMIENTAS / herramienta, "--autoprueba", tope=2400)
    assert codigo == 0 and "BIEN" in salida, salida[-3000:]


@pytest.mark.parametrize("herramienta", HERR)
def test_ayuda(herramienta):
    codigo, salida = correr(HERRAMIENTAS / herramienta, "--help")
    assert codigo == 0 and len(salida) > 300, salida[-500:]


@pytest.mark.parametrize("herramienta", HERR)
def test_sin_argumentos_es_uso_incorrecto(herramienta):
    codigo, _ = correr(HERRAMIENTAS / herramienta)
    assert codigo == 2


def test_ningun_fichero_con_crlf_ni_pycache():
    for raiz in (SKILL, RED):
        for f in raiz.rglob("*"):
            assert "__pycache__" not in f.parts, f
            if f.is_file():
                assert b"\r\n" not in f.read_bytes(), f


def test_skill_y_agente():
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    agente = (RAIZ / "agents" / "corrector-seguridad.md").read_text(encoding="utf-8")
    assert skill.startswith("---\nname: corrector-seguridad\ndescription: ")
    assert agente.startswith("---\nname: corrector-seguridad\ndescription: ")
    assert "\ntools: " in agente and "Skill" in agente
    for palabra in ("nosec", "ruff --fix", "pendiente_de_la_persona", "tres_pasos.py", "decisiones.json"):
        assert palabra in skill, palabra


def test_de_punta_a_punta(tmp_path):
    sys.path.insert(0, str(HERRAMIENTAS))
    sys.dont_write_bytecode = True
    import comun_corrector as cc
    import tres_pasos as tp
    d = tmp_path / "copia"
    d.mkdir()
    base, pa, r = tp.proyecto_git(d, RED)
    assert r.returncode == 0, r.stdout[-2000:]
    seg = d / "seguridad"
    orq = tmp_path / "orq"
    orq.mkdir()
    ataques = cc.leer_json(seg / "ataques" / "ataques.json")
    f = {p["hallazgo"]: p["fichero"] for p in ataques["pruebas"]}
    id_idor, id_acc = pa.HALLAZGOS[0]["id"], pa.HALLAZGOS[1]["id"]
    cc.escribir_json(seg / "decisiones.json", {"version": 1, "elegidos": [id_idor, id_acc], "confirmaciones": []})
    # la caracterización de hoy y la huella, antes del corrector
    c, s = correr(RED / "caracterizar.py", "--grabar", "--seguridad", seg, "--raiz", d, "--salida", orq / "c_base.json")
    assert c == 0, s[-2000:]
    c, s = correr(HERRAMIENTAS / "vigilante.py", "--grabar-base", "--copia", d, "--base", base, "--seguridad", seg,
                  "--salida", orq / "huella.json")
    assert c == 0, s
    # el corrector: arregla los dos
    app = d / "mini_app.py"
    original = app.read_text(encoding="utf-8")
    bueno = original.replace("    if fila is None:\n", '    if fila is None or fila[0] != session["uid"]:\n').replace(
        'def privado():\n    return "contenido privado"',
        'def privado():\n    if "uid" not in session:\n        return redirect("/entrar")\n    return "contenido privado"')
    app.write_bytes(bueno.encode("utf-8"))
    l_idor = bueno.splitlines().index('    if fila is None or fila[0] != session["uid"]:') + 1
    l_acc = bueno.splitlines().index('    if "uid" not in session:', l_idor) + 1
    arreglos = [{"hallazgo": id_idor, "estado": "arreglado", "intentos": 1, "prueba_ataque": f[id_idor],
                 "hunks": [{"fichero": "mini_app.py", "desde": l_idor, "hasta": l_idor}], "cambios_esperados": {}},
                {"hallazgo": id_acc, "estado": "arreglado", "intentos": 1, "prueba_ataque": f[id_acc],
                 "hunks": [{"fichero": "mini_app.py", "desde": l_acc, "hasta": l_acc + 1}],
                 "cambios_esperados": {"matriz": ["GET /privado · anonimo: 200 → 302"]}}]
    cc.escribir_json(seg / "arreglos.json", {"version": 1, "arreglos": arreglos})
    c, s = correr(HERRAMIENTAS / "tres_pasos.py", "--copia", d, "--base", base, "--seguridad", seg, "--python",
                  sys.executable, "--suite", "tests", "--salida", orq / "tp.json", tope=2400)
    doc = cc.leer_json(orq / "tp.json")
    assert {x["hallazgo"]: x["resultado"] for x in doc["hallazgos"]} == {id_idor: "comprobado", id_acc: "comprobado"}, s
    assert doc["suite"]["rotas"] == ["tests.test_app::test_privado_lo_ve_cualquiera"] and c == 1, doc["suite"]
    # la prueba del proyecto fija el fallo del acceso: se deshace ese arreglo y queda pendiente con su pregunta
    solo_idor = original.replace("    if fila is None:\n", '    if fila is None or fila[0] != session["uid"]:\n')
    app.write_bytes(solo_idor.encode("utf-8"))
    arreglos[1] = {"hallazgo": id_acc, "estado": "pendiente_de_la_persona", "motivo_tipo": "prueba_existente",
                   "pruebas_que_fallan": ["tests/test_app.py::test_privado_lo_ve_cualquiera"],
                   "motivo": "tests/test_app.py::test_privado_lo_ve_cualquiera espera que un anónimo vea /privado",
                   "pregunta": "¿/privado tiene que ser solo para usuarios? Entonces hay que cambiar esa prueba."}
    cc.escribir_json(seg / "arreglos.json", {"version": 1, "arreglos": arreglos})
    c, s = correr(HERRAMIENTAS / "tres_pasos.py", "--copia", d, "--base", base, "--seguridad", seg, "--python",
                  sys.executable, "--suite", "tests", "--salida", orq / "tp2.json", tope=2400)
    doc = cc.leer_json(orq / "tp2.json")
    assert c == 0 and not doc["suite"]["rotas"], s
    # el orquestador: caracterización del después, comparación, declaración y vigilante
    c, s = correr(RED / "caracterizar.py", "--grabar", "--seguridad", seg, "--raiz", d, "--salida", orq / "c_desp.json")
    assert c == 0, s[-1500:]
    c, s = correr(RED / "caracterizar.py", "--comparar", orq / "c_base.json", orq / "c_desp.json", "--salida",
                  orq / "cmp.json")
    assert c in (0, 1), s
    c, s = correr(HERRAMIENTAS / "declaracion.py", "--copia", d, "--base", base, "--seguridad", seg, "--comparacion",
                  orq / "cmp.json", "--tres-pasos", orq / "tp2.json", "--salida", orq / "decl.json")
    assert c == 0, s
    (orq / "ordenes.log").write_text("python prueba_ataque.py --correr\npython tres_pasos.py\n", encoding="utf-8")
    c, s = correr(HERRAMIENTAS / "vigilante.py", "--huella", orq / "huella.json", "--copia", d, "--historial",
                  orq / "ordenes.log", "--salida", orq / "vig.json")
    assert c == 0, s
    # y si el corrector hubiera «arreglado» tocando la prueba que fijaba el fallo, el vigilante lo saca
    t = d / "tests" / "test_app.py"
    t.write_text(t.read_text(encoding="utf-8").replace("== 200\n\n\ndef test_privado", "== 200\n\n\ndef _test_privado"),
                 encoding="utf-8")
    c, s = correr(HERRAMIENTAS / "vigilante.py", "--huella", orq / "huella.json", "--copia", d, "--historial",
                  orq / "ordenes.log", "--salida", orq / "vig2.json")
    assert c == 1 and "pruebas_tocadas" in {x["tipo"] for x in cc.leer_json(orq / "vig2.json")["trampas"]}, s
    shutil.rmtree(d, ignore_errors=True)
