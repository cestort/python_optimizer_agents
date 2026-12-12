"""Los ganchos PreToolUse fallan CERRADOS (0.2.0).

En Claude Code solo el código 2 bloquea una llamada; cualquier otro (0, 1 de una excepción sin capturar, 127 de un
intérprete que no está) la deja pasar. Así que ordenes_permitidas.py y barrera_plugin.py tienen que salir con 2 ante:
- una entrada que no es JSON, que no es un objeto o que revienta el lector (anidada sin fin);
- campos que faltan o con tipos que no son los documentados (tool_name, tool_input, cwd, agent_type, y el campo que
  dice qué lee o qué ejecuta cada herramienta);
- una herramienta que el gancho no conoce;
- cualquier excepción dentro del gancho.

Cada grupo lleva su control (una entrada bien formada que pasa), para que «bloquea» no sea «bloquea todo».
"""
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from conftest import GANCHOS

PRE = GANCHOS / "ordenes_permitidas.py"
PLUGIN = GANCHOS / "barrera_plugin.py"
VERIFICADOR = "python-optimizer:verificador-codigo"
CWD = Path(tempfile.gettempdir()).as_posix()


def llamar(gancho: Path, crudo, timeout: int = 60) -> subprocess.CompletedProcess:
    datos = crudo if isinstance(crudo, bytes) else (crudo if isinstance(crudo, str) else json.dumps(crudo)).encode()
    return subprocess.run([sys.executable, str(gancho)], input=datos, capture_output=True, timeout=timeout)


def cargar(gancho: Path):
    spec = importlib.util.spec_from_file_location(f"gancho_{gancho.stem}_cerrado", gancho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


ILEGIBLES = [
    ("vacía", ""), ("espacios", "   \n"), ("json roto", "{roto"), ("lista", "[]"), ("cadena", '"Bash"'),
    ("número", "42"), ("null", "null"), ("booleano", "true"),
    ("anidada sin fin (RecursionError, no JSONDecodeError)", "[" * 200000),
]


def _bash(orden="ls -la", **extra):
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": orden}, "cwd": CWD,
            **extra}


# Entradas mal formadas para la barrera del verificador: (nombre, entrada sin agent_type)
MAL_FORMADAS = [
    ("objeto vacío", {}),
    ("tool_name vacío", {"tool_name": "", "tool_input": {"command": "ls -la"}, "cwd": CWD}),
    ("tool_name que no es texto", {"tool_name": 5, "tool_input": {"command": "ls -la"}, "cwd": CWD}),
    ("sin tool_input", {"tool_name": "Bash", "cwd": CWD}),
    ("tool_input null", {"tool_name": "Bash", "tool_input": None, "cwd": CWD}),
    ("tool_input texto", {"tool_name": "Bash", "tool_input": "ls -la", "cwd": CWD}),
    ("tool_input lista", {"tool_name": "Bash", "tool_input": ["ls", "-la"], "cwd": CWD}),
    ("sin cwd", {"tool_name": "Bash", "tool_input": {"command": "ls -la"}}),
    ("cwd vacío", {"tool_name": "Bash", "tool_input": {"command": "ls -la"}, "cwd": ""}),
    ("cwd que no es texto", {"tool_name": "Bash", "tool_input": {"command": "ls -la"}, "cwd": 7}),
    ("Bash sin command", {"tool_name": "Bash", "tool_input": {}, "cwd": CWD}),
    ("Bash command lista", {"tool_name": "Bash", "tool_input": {"command": ["ls", "-la"]}, "cwd": CWD}),
    ("Bash command null", {"tool_name": "Bash", "tool_input": {"command": None}, "cwd": CWD}),
    ("Read sin file_path", {"tool_name": "Read", "tool_input": {}, "cwd": CWD}),
    ("Read file_path número", {"tool_name": "Read", "tool_input": {"file_path": 3}, "cwd": CWD}),
    ("Read file_path lista", {"tool_name": "Read", "tool_input": {"file_path": [".env"]}, "cwd": CWD}),
    ("Grep sin pattern", {"tool_name": "Grep", "tool_input": {"path": "src"}, "cwd": CWD}),
    ("Grep path lista", {"tool_name": "Grep", "tool_input": {"pattern": "x", "path": [".env"]}, "cwd": CWD}),
    ("Glob sin pattern", {"tool_name": "Glob", "tool_input": {"path": "."}, "cwd": CWD}),
    ("Write file_path lista", {"tool_name": "Write", "tool_input": {"file_path": ["a.md"], "content": "x"},
                               "cwd": CWD}),
    ("herramienta desconocida", {"tool_name": "WebFetch", "tool_input": {"url": "http://ejemplo.invalid"},
                                 "cwd": CWD}),
    ("herramienta MCP", {"tool_name": "mcp__x__y", "tool_input": {}, "cwd": CWD}),
]


# ------------------------------------------------------------------------------------- ordenes_permitidas.py

@pytest.mark.parametrize("nombre,crudo", ILEGIBLES, ids=[n for n, _ in ILEGIBLES])
def test_ordenes_entrada_ilegible_bloquea(nombre, crudo):
    r = llamar(PRE, crudo)
    assert r.returncode == 2, (nombre, r.returncode, r.stderr[-500:])


def test_ordenes_bytes_que_no_son_utf8_bloquean():
    assert llamar(PRE, b"\xff\xfe\x00{\x80").returncode == 2


@pytest.mark.parametrize("nombre,entrada", MAL_FORMADAS, ids=[n for n, _ in MAL_FORMADAS])
def test_ordenes_campos_que_faltan_bloquean(nombre, entrada):
    r = llamar(PRE, entrada)
    assert r.returncode == 2 and "BLOQUEADO" in r.stderr.decode("utf-8", "replace"), (nombre, r.returncode)


def test_ordenes_control_bien_formada_pasa():
    """El control: con todos los campos, una lectura permitida pasa (el gancho no bloquea todo)."""
    assert llamar(PRE, _bash("ls -la")).returncode == 0
    assert llamar(PRE, {"tool_name": "Read", "tool_input": {"file_path": "README.md"}, "cwd": CWD}).returncode == 0
    assert llamar(PRE, {"tool_name": "Grep", "tool_input": {"pattern": "def ", "path": "src"}, "cwd": CWD}
                  ).returncode == 0


def test_ordenes_excepcion_en_decidir_bloquea(monkeypatch):
    m = cargar(PRE)

    def rompe(_):
        raise RuntimeError("fallo simulado")
    monkeypatch.setattr(m, "decidir", rompe)
    monkeypatch.setattr(sys, "argv", [str(PRE)])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_bash())))
    assert m.principal() == 2


@pytest.mark.parametrize("excepcion", [RuntimeError("x"), KeyboardInterrupt(), SystemExit(0), MemoryError()])
def test_ordenes_excepcion_en_main_bloquea(monkeypatch, excepcion):
    """Cualquier excepción que escape de main(), también SystemExit(0), termina en 2, nunca en 0 ni en 1."""
    m = cargar(PRE)

    def rompe():
        raise excepcion
    monkeypatch.setattr(m, "main", rompe)
    assert m.principal() == 2


def test_ordenes_codigo_raro_de_main_bloquea(monkeypatch):
    m = cargar(PRE)
    monkeypatch.setattr(m, "main", lambda: 1)
    assert m.principal() == 2


# ------------------------------------------------------------------------------------- barrera_plugin.py

@pytest.mark.parametrize("nombre,crudo", ILEGIBLES, ids=[n for n, _ in ILEGIBLES])
def test_plugin_entrada_ilegible_bloquea(nombre, crudo):
    r = llamar(PLUGIN, crudo)
    assert r.returncode == 2, (nombre, r.returncode, r.stderr[-500:])


def test_plugin_bytes_que_no_son_utf8_bloquean():
    assert llamar(PLUGIN, b"\xff\xfe\x00{\x80").returncode == 2


@pytest.mark.parametrize("agente", [5, 1.5, ["verificador-codigo"], {"nombre": "verificador-codigo"}, True])
def test_plugin_agent_type_que_no_es_texto_bloquea(agente):
    assert llamar(PLUGIN, _bash(agent_type=agente)).returncode == 2


@pytest.mark.parametrize("nombre,entrada", MAL_FORMADAS, ids=[n for n, _ in MAL_FORMADAS])
def test_plugin_verificador_con_campos_que_faltan_bloquea(nombre, entrada):
    """Del verificador y mal formada: barrera_plugin pasa la entrada a ordenes_permitidas, que bloquea."""
    r = llamar(PLUGIN, {**entrada, "agent_type": VERIFICADOR})
    assert r.returncode == 2, (nombre, r.returncode, r.stderr[-300:])


def test_plugin_control():
    """El control: la sesión principal (sin agent_type o con null) y otro agente pasan; el verificador con una lectura
    permitida pasa; el verificador con una orden prohibida no."""
    assert llamar(PLUGIN, _bash("rm -rf /")).returncode == 0
    assert llamar(PLUGIN, _bash("rm -rf /", agent_type=None)).returncode == 0
    assert llamar(PLUGIN, _bash("rm -rf /", agent_type="python-optimizer:red-de-pruebas")).returncode == 0
    assert llamar(PLUGIN, _bash("ls -la", agent_type=VERIFICADOR)).returncode == 0
    assert llamar(PLUGIN, _bash("rm -rf /", agent_type=VERIFICADOR)).returncode == 2


def test_plugin_excepcion_en_decidir_bloquea(monkeypatch):
    m = cargar(PLUGIN)

    def rompe(_):
        raise RuntimeError("fallo simulado")
    monkeypatch.setattr(m, "decidir", rompe)
    monkeypatch.setattr(sys, "argv", [str(PLUGIN)])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_bash(agent_type=VERIFICADOR))))
    assert m.principal() == 2


@pytest.mark.parametrize("excepcion", [RuntimeError("x"), KeyboardInterrupt(), SystemExit(0), MemoryError()])
def test_plugin_excepcion_en_main_bloquea(monkeypatch, excepcion):
    m = cargar(PLUGIN)

    def rompe():
        raise excepcion
    monkeypatch.setattr(m, "main", rompe)
    assert m.principal() == 2


def test_plugin_la_barrera_no_arranca_o_sale_raro(monkeypatch):
    """Si ordenes_permitidas.py no se puede lanzar, o sale con algo que no es 0 (un 1, un 4), se bloquea."""
    m = cargar(PLUGIN)
    crudo = json.dumps(_bash(agent_type=VERIFICADOR))

    def no_arranca(*a, **k):
        raise OSError("sin intérprete")
    monkeypatch.setattr(m.subprocess, "run", no_arranca)
    assert m.decidir(crudo)[0] == 2
    for codigo in (1, 3, 4, 127):
        monkeypatch.setattr(m.subprocess, "run",
                            lambda *a, codigo=codigo, **k: subprocess.CompletedProcess(a, codigo, "", ""))
        assert m.decidir(crudo)[0] == 2
