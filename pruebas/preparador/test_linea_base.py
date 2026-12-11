"""linea_base.py: además de su autoprueba, que para antes de correr si los servicios no son desechables, que P2
rechaza --nomigrations y que «sin cobertura» es «sin medir»."""
import json

from conftest import PY, correr


def _proyecto(d):
    (d / "paq").mkdir()
    (d / "paq" / "__init__.py").write_text("", encoding="utf-8")
    (d / "paq" / "config.py").write_text(
        "class Prueba:\n    SQLALCHEMY_DATABASE_URI = 'sqlite://'\n    CACHE_TYPE = 'SimpleCache'\n", encoding="utf-8")
    (d / "paq" / "mala.py").write_text(
        "class Prueba:\n    SQLALCHEMY_DATABASE_URI = 'sqlite://'\n    CACHE_TYPE = 'RedisCache'\n"
        "    CACHE_REDIS_URL = 'redis://127.0.0.1:6379/0'\n", encoding="utf-8")
    (d / "tests").mkdir()
    (d / "tests" / "test_a.py").write_text(
        "import paq.config\nopen('ESCRITO_POR_LA_PRUEBA', 'w').close()\n\n"
        "def test_a():\n    assert paq.config.Prueba.CACHE_TYPE\n", encoding="utf-8")
    (d / "pytest.ini").write_text("[pytest]\npythonpath = .\n", encoding="utf-8")


def test_para_sin_correr_si_un_servicio_es_real(tmp_path):
    _proyecto(tmp_path)
    codigo, salida = correr("linea_base.py", "--python", PY, "--copia", tmp_path, "--salida", tmp_path / "r",
                            "--marco", "flask", "--config", "paq.mala.Prueba", "--motor-produccion", "sqlite")
    assert codigo == 4, salida
    assert not (tmp_path / "ESCRITO_POR_LA_PRUEBA").exists(), "corrió pruebas con un servicio real"
    assert not (tmp_path / "r" / "A.xml").exists()
    assert "6379" in salida


def test_bien_y_todo_medido(tmp_path):
    _proyecto(tmp_path)
    codigo, salida = correr("linea_base.py", "--python", PY, "--copia", tmp_path, "--salida", tmp_path / "r",
                            "--marco", "flask", "--config", "paq.config.Prueba", "--motor-produccion", "sqlite",
                            "--cov", "paq", "--commit", "abc")
    assert codigo == 0, salida
    d = json.loads((tmp_path / "r" / "linea_base.json").read_text(encoding="utf-8"))
    assert d["comparacion"]["pasan_en_las_dos"] == 1 and not d["comparacion"]["inestables"]
    assert d["cobertura"]["branch_coverage"] is True
    assert "--randomly-seed=" in d["pasada_B"]["orden"] and "-p no:randomly" in d["pasada_A"]["orden"]
    assert d["versiones"]["pytest-randomly"] and d["versiones"]["pytest-cov"]


def test_sin_cobertura_es_sin_medir(tmp_path):
    _proyecto(tmp_path)
    codigo, salida = correr("linea_base.py", "--python", PY, "--copia", tmp_path, "--salida", tmp_path / "r",
                            "--marco", "flask", "--config", "paq.config.Prueba", "--motor-produccion", "sqlite",
                            "--sin-cobertura")
    assert codigo == 3, salida


def test_nomigrations_en_extra_es_uso_incorrecto(tmp_path):
    _proyecto(tmp_path)
    codigo, salida = correr("linea_base.py", "--python", PY, "--copia", tmp_path, "--salida", tmp_path / "r",
                            "--marco", "flask", "--config", "paq.config.Prueba", "--motor-produccion", "sqlite",
                            "--extra", "--nomigrations")
    assert codigo == 2, salida


def test_motor_sin_declarar_no_corre(tmp_path):
    _proyecto(tmp_path)
    codigo, salida = correr("linea_base.py", "--python", PY, "--copia", tmp_path, "--salida", tmp_path / "r",
                            "--marco", "flask", "--config", "paq.config.Prueba")
    assert codigo == 4 and "sin leer" in salida.lower(), salida
