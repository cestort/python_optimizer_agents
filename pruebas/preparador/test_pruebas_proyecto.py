"""pruebas_proyecto.py: copia de un subárbol (monorepo) con su commit, y una recogida que no da pruebas no es «bien».
Con la versión de interfaz (el «antes»): la copia del subárbol salía sin commit y la recogida rota daba código 0."""
import json
import subprocess

from conftest import PY, correr

CONFTEST = "import os\nif not os.environ.get('MI_AJUSTE'):\n    raise RuntimeError('falta MI_AJUSTE')\n"


def _repo(d):
    (d / "backend" / "tests").mkdir(parents=True)
    (d / "backend" / "tests" / "conftest.py").write_text(CONFTEST, encoding="utf-8")
    (d / "backend" / "tests" / "test_x.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
    (d / "README.md").write_text("x\n", encoding="utf-8")
    for orden in (["init", "-q"], ["add", "."],
                  ["-c", "user.email=a@example.com", "-c", "user.name=a", "commit", "-qm", "x"]):
        subprocess.run(["git", "-C", str(d), *orden], check=True, capture_output=True)


def test_subarbol_con_commit_y_recogida_rota(tmp_path):
    _repo(tmp_path / "r")
    codigo, salida = correr("pruebas_proyecto.py", "--repo", tmp_path / "r" / "backend", "--python", PY,
                            "--copia", tmp_path / "copia", "--recoger", "--salida", tmp_path / "p.json")
    assert (tmp_path / "copia" / "tests" / "test_x.py").exists(), "la copia del subárbol salió vacía"
    d = json.loads((tmp_path / "p.json").read_text(encoding="utf-8"))
    assert d["copia"].get("commit"), "no apunta de qué commit es la copia"
    assert codigo == 4, f"una recogida que no da pruebas no es bien (código {codigo})\n{salida[-800:]}"


def test_con_entorno_recoge(tmp_path):
    _repo(tmp_path / "r")
    (tmp_path / "entorno.sh").write_text("export MI_AJUSTE=1\n", encoding="utf-8")
    codigo, salida = correr("pruebas_proyecto.py", "--repo", tmp_path / "r" / "backend", "--python", PY,
                            "--copia", tmp_path / "copia", "--recoger", "--entorno", tmp_path / "entorno.sh",
                            "--salida", tmp_path / "p.json")
    assert codigo == 0, salida[-800:]
    assert json.loads((tmp_path / "p.json").read_text(encoding="utf-8"))["recoger"]["pruebas"] == 1
