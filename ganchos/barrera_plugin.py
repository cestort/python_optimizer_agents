"""Gancho PreToolUse para la instalación por PLUGIN: aplica `ordenes_permitidas.py` solo a las llamadas del agente
verificador-codigo. Solo biblioteca estándar.

Por qué existe: Claude Code no carga el campo `hooks:` del frontmatter de los agentes que vienen de un plugin (lo
ignora y avisa). Con la copia a mano, la barrera del verificador la declara su frontmatter y no hace falta esto.

Está APAGADO por defecto. `hooks/hooks.json` del plugin lo registra así:

  [ "$PYTHON_OPTIMIZER_BARRERA" = 1 ] || exit 0; python "${CLAUDE_PLUGIN_ROOT}/ganchos/barrera_plugin.py" || exit 2

- Sin PYTHON_OPTIMIZER_BARRERA=1 el shell sale con 0 antes de arrancar Python: no hace nada y no cuesta nada.
- Con PYTHON_OPTIMIZER_BARRERA=1 (por ejemplo, en la clave `env` del `.claude/settings.json` de un proyecto):
  - si la llamada es del verificador (`agent_type` de la entrada es `verificador-codigo` o `<plugin>:verificador-codigo`),
    pasa la entrada tal cual a `ordenes_permitidas.py` (al lado de este fichero) y devuelve lo que diga: 0 deja pasar,
    2 bloquea con su motivo;
  - si es de la sesión principal o de otro agente, sale con 0: no estorba el trabajo normal;
  - entrada vacía, ilegible, que no es un objeto, un `agent_type` que no es texto, un error al lanzar la barrera o
    cualquier excepción: 2 (bloquea), como la barrera. Solo el 2 bloquea en Claude Code: el gancho nunca sale con
    otro código fuera de --autoprueba.

Límite: depende de que Claude Code ponga `agent_type` en la entrada de los ganchos de un subagente (lo hace la 2.1.334,
según su código). Si una versión no lo pusiera, la barrera no se aplicaría al verificador: la autoprueba no lo puede
detectar, solo una sesión viva.

  barrera_plugin.py --autoprueba     casos propios (0 bien; 4 no)
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
AGENTE = "verificador-codigo"


def es_del_verificador(entrada: dict) -> bool:
    tipo = entrada.get("agent_type")
    return isinstance(tipo, str) and tipo.rsplit(":", 1)[-1] == AGENTE


def decidir(crudo: str) -> tuple[int, str]:
    """(código, motivo). FALLA CERRADO: solo deja pasar sin mirar más una llamada que de forma legible NO es del
    verificador (sin `agent_type`, o con `agent_type` de otro agente). Lo que no se puede leer, bloquea."""
    if not isinstance(crudo, str) or not crudo.strip():
        return 2, "barrera_plugin: entrada vacía; bloqueo por seguridad"
    try:
        entrada = json.loads(crudo)
    except Exception as e:  # noqa: BLE001 — JSONDecodeError, RecursionError, MemoryError…: bloquea
        return 2, f"barrera_plugin: entrada ilegible ({type(e).__name__}: {str(e)[:200]}); bloqueo por seguridad"
    if not isinstance(entrada, dict):
        return 2, "barrera_plugin: la entrada no es un objeto JSON; bloqueo por seguridad"
    tipo = entrada.get("agent_type")
    if tipo is not None and not isinstance(tipo, str):
        return 2, "barrera_plugin: agent_type que no es texto; bloqueo por seguridad"
    if not es_del_verificador(entrada):
        # la sesión principal (sin agent_type) y los demás agentes no llevan barrera: es el diseño (README)
        return 0, ""
    try:
        r = subprocess.run([sys.executable, str(AQUI / "ordenes_permitidas.py")], input=crudo, capture_output=True,
                           text=True, encoding="utf-8", timeout=60)
    except Exception as e:  # noqa: BLE001 — si la barrera no arranca, se bloquea
        return 2, f"barrera_plugin: no se pudo lanzar ordenes_permitidas.py ({type(e).__name__}: {e}); bloqueo"
    return (0, "") if r.returncode == 0 else (2, r.stderr.strip() or "bloqueado por ordenes_permitidas.py")


def _autoprueba() -> int:
    orden = {"tool_name": "Bash", "tool_input": {"command": "rm -rf /"}, "cwd": str(AQUI)}
    lectura = {"tool_name": "Read", "tool_input": {"file_path": str(AQUI / "barrera_plugin.py")}, "cwd": str(AQUI)}
    casos = [
        ("sesión principal (sin agent_type)", orden, 0),
        ("otro agente del plugin", {**orden, "agent_type": "python-optimizer:red-de-pruebas"}, 0),
        ("otro agente con un nombre parecido", {**orden, "agent_type": "verificador-codigo-2"}, 0),
        ("verificador por plugin, orden prohibida", {**orden, "agent_type": "python-optimizer:verificador-codigo"}, 2),
        ("verificador copiado a mano, orden prohibida", {**orden, "agent_type": "verificador-codigo"}, 2),
        ("verificador, lectura permitida", {**lectura, "agent_type": "python-optimizer:verificador-codigo"}, 0),
    ]
    fallos = 0
    for nombre, entrada, esperado in casos:
        codigo, _ = decidir(json.dumps(entrada))
        bien = codigo == esperado
        fallos += not bien
        print(f"  {'bien' if bien else 'MAL '}  {nombre}: {codigo} (esperado {esperado})")
    for nombre, crudo in (("entrada vacía", ""), ("entrada ilegible", "{no es json"), ("lista", "[]")):
        codigo, _ = decidir(crudo)
        fallos += codigo != 2
        print(f"  {'bien' if codigo == 2 else 'MAL '}  {nombre}: {codigo} (esperado 2)")
    print(f"autoprueba de barrera_plugin: {'BIEN' if not fallos else f'{fallos} MAL'}")
    return 0 if not fallos else 4


def main() -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if "--autoprueba" in sys.argv:
        return _autoprueba()
    if {"-h", "--help"} & set(sys.argv):
        print(__doc__)
        return 0
    try:
        crudo = sys.stdin.read()
    except Exception:  # noqa: BLE001
        crudo = ""
    codigo, motivo = decidir(crudo)
    if motivo:
        print(motivo, file=sys.stderr)
    return codigo


def principal() -> int:
    """main() sin salidas abiertas: en Claude Code solo el código 2 bloquea, así que cualquier excepción termina en 2
    (sin esto, una excepción sin capturar sale con 1 y la llamada pasaría si alguien quitara el «|| exit 2»)."""
    try:
        codigo = main()
    except BaseException as e:  # noqa: BLE001
        try:
            print(f"barrera_plugin: error inesperado ({type(e).__name__}); bloqueo por seguridad", file=sys.stderr)
        except BaseException:  # noqa: BLE001
            pass
        return 2
    return codigo if codigo in (0, 2, 4) else 2


if __name__ == "__main__":
    sys.exit(principal())
