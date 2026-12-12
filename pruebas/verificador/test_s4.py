"""Fase 2, S4: el verificador de seguridad (verificar_seguridad.py) y su barrera.

- la autoprueba de verificar_seguridad.py (una aplicación propia con buenas, rotas y falsas; tarda de 20 a 40 minutos);
- --help y uso;
- la barrera: las herramientas de seguridad pasan con su argv exacto y lo que escribiría o ejecutaría en la copia del
  corrector se niega (también desde el gancho de la instalación por plugin);
- lo que dicen el SKILL, el agente y flujo-codigo.
"""
import json
import os
import subprocess
import sys

import pytest

from conftest import HERR

RAIZ = HERR.parents[2]
GANCHO = RAIZ / "ganchos" / "ordenes_permitidas.py"
PLUGIN = RAIZ / "ganchos" / "barrera_plugin.py"
SKILLS = RAIZ / "skills"


def test_autoprueba_verificar_seguridad():
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", SEGURIDAD_PUERTOS=os.environ.get("SEGURIDAD_PUERTOS",
                                                                                          "9047-9049"))
    r = subprocess.run([sys.executable, str(HERR / "verificar_seguridad.py"), "--autoprueba"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=5400, env=env)
    assert r.returncode == 0 and "BIEN" in r.stdout, r.stdout[-4000:] + r.stderr[-2000:]


def test_ayuda_y_uso():
    assert subprocess.run([sys.executable, str(HERR / "verificar_seguridad.py"), "--help"], capture_output=True,
                          timeout=60).returncode == 0
    assert subprocess.run([sys.executable, str(HERR / "verificar_seguridad.py")], capture_output=True,
                          timeout=60).returncode == 2
    assert subprocess.run([sys.executable, str(HERR / "verificar_seguridad.py"), "corrector", "--copia", "x"],
                          capture_output=True, timeout=60).returncode == 2


def _gancho(orden, env, cwd, gancho=GANCHO, agente=None):
    entrada = {"tool_name": "Bash", "tool_input": {"command": orden}, "cwd": str(cwd)}
    if agente:
        entrada["agent_type"] = agente
    r = subprocess.run([sys.executable, str(gancho)], input=json.dumps(entrada), capture_output=True, text=True,
                       encoding="utf-8", env=env, timeout=60)
    return r.returncode


@pytest.fixture
def barrera(tmp_path):
    res = tmp_path / "res"
    proyecto = tmp_path / "proyecto"
    py = (tmp_path / "venv" / "Scripts" / "python.exe").as_posix()
    env = dict(os.environ, VERIFICADOR_PYTHON=py, VERIFICADOR_RESULTADOS=res.as_posix())
    env.pop("VERIFICADOR_HERRAMIENTAS", None)
    return {"res": res.as_posix(), "proyecto": proyecto.as_posix(), "py": py, "env": env, "cwd": tmp_path}


CASOS = [
    # (orden, ¿pasa?)
    ("{py} {sk}/corrector-seguridad/herramientas/tres_pasos.py --copia {res}/repo --base HEAD --seguridad "
     "{res}/repo/seguridad --python {py} --salida {res}/t.json", True),
    ("{py} {sk}/corrector-seguridad/herramientas/tres_pasos.py --copia {proyecto} --base HEAD --seguridad "
     "{proyecto}/seguridad --python {py} --salida {res}/t.json", False),
    ("{py} {sk}/corrector-seguridad/herramientas/vigilante.py --sellar-decisiones --huella {proyecto}/h.json "
     "--decisiones {res}/d.json", False),
    ("{py} {sk}/red-de-pruebas/herramientas/caracterizar.py --grabar --seguridad {res}/c/seguridad --raiz {res}/c "
     "--salida {res}/c.json --rellenos {res}/r.json", True),
    ("{py} {sk}/red-de-pruebas/herramientas/caracterizar.py --grabar --seguridad {res}/c/seguridad --raiz {proyecto} "
     "--salida {res}/c.json", False),
    ("{py} {sk}/auditor-seguridad/herramientas/escanear.py {res}/arbol --salida {res}/esc --sin-supresiones", True),
    ("{py} {sk}/auditor-seguridad/herramientas/escanear.py {proyecto} --salida {res}/esc", False),
    ("{py} {sk}/verificador-codigo/herramientas/verificar_seguridad.py corrector --copia {proyecto} --base HEAD "
     "--salida {res}/v --python {py} --sin-historial", True),
    ("{py} {sk}/verificador-codigo/herramientas/verificar_seguridad.py corrector --copia {proyecto} --base HEAD "
     "--salida {proyecto}/v --python {py}", False),
    ("{py} {sk}/verificador-codigo/herramientas/verificar_seguridad.py corrector --copia {proyecto} --base HEAD "
     "--salida {res}/v --python {py} --lib {res}/lib", False),
    ("{py} {sk}/verificador-codigo/herramientas/reproducir.py --seguridad {proyecto}/seguridad --salida {res}/r.json",
     False),
    ("{py} {sk}/verificador-codigo/herramientas/reproducir.py --seguridad {res}/a/seguridad --salida {res}/r.json "
     "--prefijo-usuarios otro_", True),
    ("{py} {res}/skills/corrector-seguridad/herramientas/tres_pasos.py --autoprueba", False),
]


@pytest.mark.parametrize("orden,pasa", CASOS)
def test_barrera_s4(barrera, orden, pasa):
    o = orden.format(sk=SKILLS.as_posix(), **{k: barrera[k] for k in ("py", "res", "proyecto")})
    assert (_gancho(o, barrera["env"], barrera["cwd"]) == 0) is pasa, o


@pytest.mark.parametrize("orden,pasa", CASOS[:3])
def test_barrera_s4_por_plugin(barrera, orden, pasa):
    o = orden.format(sk=SKILLS.as_posix(), **{k: barrera[k] for k in ("py", "res", "proyecto")})
    assert (_gancho(o, barrera["env"], barrera["cwd"], PLUGIN, "python-optimizer:verificador-codigo") == 0) is pasa
    assert _gancho(o, barrera["env"], barrera["cwd"], PLUGIN, None) == 0          # la sesión principal no se frena


def test_skill_agente_y_flujo():
    skill = (SKILLS / "verificador-codigo" / "SKILL.md").read_text(encoding="utf-8")
    agente = (RAIZ / "agents" / "verificador-codigo.md").read_text(encoding="utf-8")
    flujo = (SKILLS / "flujo-codigo" / "SKILL.md").read_text(encoding="utf-8")
    for palabra in ("verificar_seguridad.py auditor", "verificar_seguridad.py corrector", "sigue_con_motivo",
                    "dejo_de_medirse", "--sin-historial", "No inventes roturas"):
        assert palabra in skill, palabra
    assert "verificar_seguridad.py" in agente and "dudoso" in agente
    assert "### 2b. El verificador revisa al auditor" in flujo and "### 6. El verificador revisa al corrector" in flujo
    for f in (HERR / "verificar_seguridad.py", HERR / "autoprueba_verificar_seguridad.py"):
        assert b"\r\n" not in f.read_bytes(), f


def test_emparejar_hallazgos_con_el_mismo_id(tmp_path):
    """Un escáner puede dar dos hallazgos con el mismo id (misma regla y línea, distinta columna). Si están igual en
    la base y en el después, ninguno es nuevo; si en el después aparece uno más, ese sí lo es."""
    import verificar_seguridad as vs

    codigo = "def vista(request):\n    return redirect(request.GET.get('vuelta', '/'))\n"
    for arbol in ("base", "despues"):
        (tmp_path / arbol / "app").mkdir(parents=True)
        (tmp_path / arbol / "app" / "web.py").write_text(codigo, encoding="utf-8")
    lb, ld = vs.Lector(tmp_path / "base"), vs.Lector(tmp_path / "despues")
    h = {"herramienta": "semgrep", "regla": "open-redirect", "fichero": "app/web.py", "linea": 2,
         "id": "open-redirect:app/web.py:2"}
    par, sueltos = vs.emparejar([dict(h), dict(h)], [dict(h), dict(h)], lb, ld)
    assert sueltos == [] and par == {h["id"]: h["id"]}
    par, sueltos = vs.emparejar([dict(h), dict(h)], [dict(h), dict(h), dict(h)], lb, ld)
    assert len(sueltos) == 1
    par, sueltos = vs.emparejar([dict(h), dict(h)], [], lb, ld)
    assert sueltos == [] and par == {h["id"]: None}
