"""El color de cada agente (0.2.0): `color:` con un nombre de la lista de Claude Code en agents/, y el mismo color en
hexadecimal en el paquete de OpenCode, puesto por portar_opencode.py (no a mano)."""
import importlib.util
import re
from pathlib import Path

import pytest

from conftest import C

REPO = Path(__file__).resolve().parents[2]
PORTAR = REPO / "opencode" / "portar_opencode.py"
PAQUETE = REPO / "opencode" / "paquete" / "agents"

COLOR = {"preparador-codigo": "blue", "red-de-pruebas": "purple", "verificador-codigo": "green",
         "auditor-seguridad": "red", "corrector-seguridad": "orange"}
HEX = {"blue": "#2563eb", "purple": "#7c3aed", "green": "#16a34a", "red": "#dc2626", "orange": "#ea580c"}
NOMBRES_CLAUDE = {"red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan"}


def cabecera(f: Path) -> dict:
    m = re.match(r"^---\n(.*?)\n---\n", f.read_text(encoding="utf-8"), re.S)
    assert m, f"{f.name}: sin cabecera"
    lineas = [x for x in m.group(1).splitlines() if x and not x.startswith((" ", "\t", "-", "#"))]
    return {k.strip(): v.strip() for k, _, v in (x.partition(":") for x in lineas)}


def portar():
    spec = importlib.util.spec_from_file_location("portar_opencode_colores", PORTAR)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.parametrize("agente", sorted(COLOR))
def test_color_en_claude_code(agente):
    f = C / "agents" / f"{agente}.md"
    c = cabecera(f).get("color")
    assert c == COLOR[agente], f"{f}: color {c!r}, esperado {COLOR[agente]!r}"
    assert c in NOMBRES_CLAUDE


@pytest.mark.parametrize("agente", sorted(COLOR))
def test_color_en_opencode(agente):
    f = PAQUETE / f"{agente}.md"
    if not f.exists():
        pytest.skip("sin opencode/paquete junto a estas pruebas")
    assert cabecera(f).get("color") == f'"{HEX[COLOR[agente]]}"', f.name


def test_cinco_colores_distintos():
    assert len(set(COLOR.values())) == len(COLOR)
    agentes = sorted(p.stem for p in (C / "agents").glob("*.md"))
    assert agentes == sorted(COLOR), "cada agente tiene que tener su color en esta prueba"


def test_portar_traduce_el_nombre_y_no_inventa(tmp_path):
    """portar_opencode.py traduce el nombre a hexadecimal, deja pasar un hexadecimal y no inventa uno para un nombre que
    no conoce: lo comenta y lo cuenta como «sin traducir»."""
    m = portar()
    assert {k: m.COLORES[k] for k in HEX} == HEX
    for color, esperado, sin in (("purple", 'color: "#7c3aed"', 0), ("#ABCDEF", 'color: "#abcdef"', 0),
                                 ("magenta", "# color de Claude Code «magenta» sin equivalente", 1)):
        src, dst = tmp_path / f"a_{sin}_{color.strip('#')}.md", tmp_path / f"b_{color.strip('#')}.md"
        src.write_text(f"---\nname: x\ndescription: d\ntools: Read\ncolor: {color}\n---\n\ncuerpo\n", encoding="utf-8")
        sin_traducir, informe = [], {"agentes": {}, "parches": {}}
        m.portar_agente(src, dst, "x", [], {}, sin_traducir, informe)
        assert esperado in dst.read_text(encoding="utf-8")
        assert len(sin_traducir) == sin
        assert "color" not in informe["agentes"]["x"]["descartado"]
