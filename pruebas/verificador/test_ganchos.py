"""Los dos ganchos, como los llama Claude Code: un proceso con el JSON del evento por stdin."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from conftest import GANCHOS, HERR

STOP = GANCHOS / "fin_sin_pruebas.py"
PRE = GANCHOS / "ordenes_permitidas.py"


def llamar(gancho, entrada, env=None):
    datos = entrada if isinstance(entrada, str) else json.dumps(entrada)
    return subprocess.run([sys.executable, str(gancho)], input=datos, capture_output=True, text=True,
                          encoding="utf-8", env=env)


# ---------------------------------------------------------------------------------- Stop

def transcripcion(tmp_path, pasos, previo=()):
    lineas = list(previo) + [{"type": "user", "message": {"role": "user", "content": "cambia m.py"}}]
    for i, (nombre, datos, terminado) in enumerate(pasos):
        lineas.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"u{i}", "name": nombre, "input": datos}]}})
        if terminado:
            lineas.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"u{i}", "content": "ok"}]}})
    f = tmp_path / "t.jsonl"
    f.write_text("\n".join(json.dumps(x) for x in lineas), encoding="utf-8")
    return str(f)


@pytest.fixture
def proyecto(tmp_path):
    p = tmp_path / "proyecto"
    p.mkdir()
    (p / "m.py").write_text("x = 1\n", encoding="utf-8")
    return p


def evento(tmp_path, proyecto, pasos, activo=False, previo=()):
    return {"session_id": "s", "hook_event_name": "Stop", "cwd": str(proyecto), "stop_hook_active": activo,
            "transcript_path": transcripcion(tmp_path, pasos, previo)}


def edita(proyecto, nombre="m.py"):
    return ("Edit", {"file_path": str(proyecto / nombre), "old_string": "1", "new_string": "2"}, True)


def test_stop_bloquea_si_edita_sin_pruebas(tmp_path, proyecto):
    r = llamar(STOP, evento(tmp_path, proyecto, [edita(proyecto)]))
    assert r.returncode == 2 and "m.py" in r.stderr and "pruebas" in r.stderr


def test_stop_deja_con_pruebas_despues(tmp_path, proyecto):
    r = llamar(STOP, evento(tmp_path, proyecto, [edita(proyecto), ("Bash", {"command": "python -m pytest -q"}, True)]))
    assert r.returncode == 0


def test_stop_suite_del_verificador_cuenta(tmp_path, proyecto):
    r = llamar(STOP, evento(tmp_path, proyecto, [edita(proyecto),
                                                 ("Bash", {"command": "python suite.py --arbol . --salida /tmp/x"},
                                                  True)]))
    assert r.returncode == 0


def test_stop_una_sola_vez(tmp_path, proyecto):
    r = llamar(STOP, evento(tmp_path, proyecto, [edita(proyecto)], activo=True))
    assert r.returncode == 0


def test_stop_solo_mira_el_turno(tmp_path, proyecto):
    """La edición del turno anterior no cuenta: el turno empieza en el último mensaje de la persona."""
    previo = [{"type": "user", "message": {"content": "antes"}},
              {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "p", "name": "Edit",
                                                              "input": {"file_path": str(proyecto / "m.py")}}]}}]
    r = llamar(STOP, evento(tmp_path, proyecto, [("Read", {"file_path": str(proyecto / "m.py")}, True)], previo=previo))
    assert r.returncode == 0


def test_stop_informe_en_disco_mas_nuevo(tmp_path, proyecto):
    ev = evento(tmp_path, proyecto, [edita(proyecto)])
    import os
    import time
    (proyecto / "junit_suite.xml").write_text("<testsuite/>", encoding="utf-8")
    t = time.time()
    os.utime(proyecto / "m.py", (t - 100, t - 100))
    r = llamar(STOP, ev)
    assert r.returncode == 0


def test_stop_entrada_rota_no_atrapa(tmp_path):
    assert llamar(STOP, "esto no es json").returncode == 0


def test_stop_powershell_que_escribe_py(tmp_path, proyecto):
    r = llamar(STOP, evento(tmp_path, proyecto, [("PowerShell", {"command": f"Set-Content -Path {proyecto}/n.py "
                                                                            f"-Value 'x'"}, True)]))
    assert r.returncode == 2


# ---------------------------------------------------------------------------------- PreToolUse

def pre(orden=None, herramienta="Bash", ruta=None, cwd="C:/proyecto", env=None):
    datos = {"command": orden} if orden is not None else {"file_path": ruta}
    return llamar(PRE, {"hook_event_name": "PreToolUse", "tool_name": herramienta, "tool_input": datos, "cwd": cwd},
                  env)


H = HERR.as_posix()
TMP = Path(tempfile.gettempdir()).as_posix()


PY = Path(sys.executable).as_posix()


@pytest.mark.parametrize("orden", [
    f"{PY} {H}/suite.py --antes {TMP}/verif_x/a --despues {TMP}/verif_x/b --salida {TMP}/verif_x/s",
    f"{PY} {H}/trampas.py --antes a --despues b --historial t.jsonl --salida {TMP}/verif_x/t.json",
    f"{PY} {H}/git_seguro.py -C . diff --stat abc..def",
    "head -n 1 src/m.py",
    "wc -l src/m.py",
    f"ls -la {TMP}",
])
def test_pre_permite(orden):
    r = pre(orden)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("orden", [
    "ruff check --fix .", "black --check . && black .", "python manage.py migrate --noinput",
    "python manage.py makemigrations", "python -m pytest", "git stash", "git reset --hard",
    "git -c core.hooksPath=/dev/null commit -m x", "echo hola > src/m.py", "tee src/m.py < /dev/null",
    "cp /tmp/x.py src/m.py", "python -c 'print(1)'", "wget http://ejemplo.invalid/x",
    "find . -exec rm {} +", "`rm -rf src`", "python script_mio.py", "npm install",
    # legítimas en el diseño anterior que el nuevo bloquea (git directo, tuberías, redirecciones, python a secas)
    f"python {H}/suite.py --help", "git --no-optional-locks diff --stat", "git log --format=%H -3 | head -1",
    "grep -rn 'def ' src", f"ls {TMP} 2>&1",
])
def test_pre_bloquea(orden):
    r = pre(orden)
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr


def test_pre_write_solo_en_su_carpeta(tmp_path):
    env = dict(__import__("os").environ, VERIFICADOR_RESULTADOS=str(tmp_path))
    assert pre(herramienta="Write", ruta=str(tmp_path / "informe.md"), env=env).returncode == 0
    assert pre(herramienta="Write", ruta="C:/proyecto/m.py", env=env).returncode == 2
    assert pre(herramienta="Edit", ruta="C:/proyecto/m.py", env=env).returncode == 2
    assert pre(herramienta="NotebookEdit", ruta="C:/proyecto/n.ipynb", env=env).returncode == 2


def test_pre_entrada_rota_bloquea():
    assert llamar(PRE, "{roto").returncode == 2


def test_pre_powershell_bloqueado():
    assert pre("Get-ChildItem", herramienta="PowerShell").returncode == 2


@pytest.mark.parametrize("gancho", [STOP, PRE])
def test_autopruebas_de_los_ganchos(gancho):
    assert subprocess.run([sys.executable, str(gancho), "--autoprueba"], capture_output=True).returncode == 0


def test_pre_lista_vacia_es_nada():
    """VERIFICADOR_PYTHON vacío (o sin definir y sin fichero de configuración) = ningún intérprete, nunca todos."""
    import os
    env = {k: v for k, v in os.environ.items() if k != "VERIFICADOR_PYTHON"}
    env["VERIFICADOR_PYTHON"] = ""
    assert pre(f"{PY} {H}/suite.py --help", env=env).returncode == 2
