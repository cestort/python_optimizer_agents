"""Regresión de los arreglos finales del bloque C (segunda verificación independiente, verif_C/r2).

Las pruebas largas (atacar_forma1.py, gitmal/probar.sh, la separación D1-D6) están en r2/ y se corren a mano con
antes y ahora; aquí van las rápidas que fijan cada arreglo."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

C = Path(os.environ.get("AGENTES_CLAUDE") or Path(__file__).resolve().parents[3] / "claude")
HERR = C / "skills" / "verificador-codigo" / "herramientas"
GANCHOS = C / "ganchos"
sys.path.insert(0, str(HERR))

import comun  # noqa: E402
import git_seguro  # noqa: E402
import verificar  # noqa: E402


# ------------------------------------------------------------------ obligatorio 1: nada escrito por el agente se ejecuta

@pytest.fixture
def carpetas(tmp_path, monkeypatch):
    res = tmp_path / "res"
    decl = tmp_path / "declarada"
    otra = tmp_path / "otra"
    for d in (res, decl, otra):
        d.mkdir()
        (d / "oro_plugin.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setenv("VERIFICADOR_RESULTADOS", str(res))
    monkeypatch.setenv("VERIFICADOR_PLUGIN_DIRS", str(decl))
    monkeypatch.delenv("ORO_PLUGIN_DIR", raising=False)
    monkeypatch.delenv("VERIFICADOR_PLUGIN_HUELLAS", raising=False)
    return res, decl, otra


def test_plugin_dir_en_resultados_se_rechaza(carpetas):
    res, decl, otra = carpetas
    with pytest.raises(comun.ErrorUso, match="nada que el agente pueda escribir"):
        comun.validar_argv(["--plugin-dir", str(res)])


def test_plugin_dir_no_declarada_se_rechaza(carpetas):
    res, decl, otra = carpetas
    with pytest.raises(comun.ErrorUso, match="declarada al empezar"):
        comun.validar_argv(["--plugin-dir", str(otra)])


def test_plugin_dir_declarada_se_acepta(carpetas):
    res, decl, otra = carpetas
    comun.validar_argv(["--plugin-dir", str(decl)])
    comun.validar_argv([f"--plugin-dir={decl}"])


def test_plugin_y_herramienta_solo_nombres_fijos(carpetas):
    res, decl, otra = carpetas
    with pytest.raises(comun.ErrorUso):
        comun.validar_argv(["--plugin", "malo"])
    with pytest.raises(comun.ErrorUso):
        comun.validar_argv(["--herramienta", str(decl / "malo.py")])
    (decl / "instantaneas.py").write_text("", encoding="utf-8")
    comun.validar_argv(["--herramienta", str(decl / "instantaneas.py")])
    (res / "instantaneas.py").write_text("", encoding="utf-8")
    with pytest.raises(comun.ErrorUso):
        comun.validar_argv(["--herramienta", str(res / "instantaneas.py")])


def test_huella_conocida(carpetas, tmp_path, monkeypatch):
    res, decl, otra = carpetas
    import hashlib
    bueno = hashlib.sha256((decl / "oro_plugin.py").read_bytes()).hexdigest()
    h = tmp_path / "huellas.json"
    h.write_text(json.dumps({"oro_plugin.py": bueno}), encoding="utf-8")
    monkeypatch.setenv("VERIFICADOR_PLUGIN_HUELLAS", str(h))
    comun.validar_argv(["--plugin-dir", str(decl)])
    (decl / "oro_plugin.py").write_text("x = 2\n", encoding="utf-8")
    with pytest.raises(comun.ErrorUso, match="huella"):
        comun.validar_argv(["--plugin-dir", str(decl)])


def test_python_heredadas_no_pasan(monkeypatch, tmp_path):
    monkeypatch.setenv("PYTHONSTARTUP", str(tmp_path / "x.py"))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    env = comun.entorno_aislado(tmp_path / "e")
    assert "PYTHONSTARTUP" not in env
    assert str(tmp_path) not in env["PYTHONPATH"].split(os.pathsep)


# ------------------------------------------------------------------ obligatorio 2: todo git por git_seguro

@pytest.mark.parametrize("argv", [
    ["-C", ".", "archive", "--format=tar", "HEAD"],
    ["-C", ".", "cat-file", "--filters", "HEAD:x"],
    ["-C", ".", "cat-file", "--batch", "--textconv"],
    ["-C", ".", "cat-file", "-p", "HEAD"],
    ["-C", ".", "ls-tree", "--format=x", "HEAD"],
    ["-C", ".", "config", "core.hooksPath", "x"],
])
def test_git_seguro_rechaza(argv):
    with pytest.raises(git_seguro.ErrorUso):
        git_seguro.orden_git(argv)


def test_git_seguro_pone_attr_source_vacio(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    orden = git_seguro.orden_git(["-C", str(tmp_path), "ls-tree", "-r", "-z", "--full-tree", "HEAD"])
    assert orden[1] == f"--attr-source={git_seguro.ARBOL_VACIO['sha1']}"


def test_extraer_commit_sin_filtros(tmp_path):
    """Un repositorio con un filtro smudge en su configuración local: sacar el commit no lo ejecuta."""
    repo, testigo, dest = tmp_path / "repo", tmp_path / "testigo", tmp_path / "dest"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "m.py").write_bytes(b"x = 1\n")
    (repo / "sub").mkdir()
    (repo / "sub" / "a.txt").write_bytes(b"hola\n")
    (repo / ".gitattributes").write_text("* filter=f\n", encoding="utf-8")
    for k, v in (("user.email", "a@b"), ("user.name", "v"), ("core.autocrlf", "false")):
        subprocess.run(["git", "-C", str(repo), "config", k, v], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "x"], check=True)
    orden = f'"{Path(sys.executable).as_posix()}" -c "open(r\'{testigo}\', \'w\').write(\'x\')"'
    subprocess.run(["git", "-C", str(repo), "config", "filter.f.smudge", orden], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "filter.f.required", "true"], check=True)
    assert git_seguro.extraer_commit(str(repo), "HEAD", dest) == 3
    assert (dest / "m.py").read_bytes() == b"x = 1\n"
    assert (dest / "sub" / "a.txt").read_bytes() == b"hola\n"
    assert not testigo.exists()


# ------------------------------------------------------------------ secretos y escritura (gancho PreToolUse)

def _gancho(herramienta, entrada, res):
    e = {"tool_name": herramienta, "tool_input": entrada, "cwd": str(res.parent), "hook_event_name": "PreToolUse"}
    env = dict(os.environ, VERIFICADOR_RESULTADOS=str(res), VERIFICADOR_PYTHON=sys.executable)
    r = subprocess.run([sys.executable, str(GANCHOS / "ordenes_permitidas.py")], input=json.dumps(e).encode(),
                       capture_output=True, env=env, timeout=60)
    return r.returncode


@pytest.mark.parametrize("herramienta,entrada,esperado", [
    ("Read", {"file_path": "@P@/.env"}, 2),
    ("Read", {"file_path": "@P@/config/.env.production"}, 2),
    ("Read", {"file_path": "@P@/secretos/x.json"}, 2),
    ("Read", {"file_path": "@P@/certs/servidor.KEY"}, 2),
    ("Read", {"file_path": "@P@/.git/config"}, 2),
    ("Grep", {"pattern": "x", "path": "@P@", "glob": ".env*"}, 2),
    ("Glob", {"pattern": "**/credentials*"}, 2),
    ("Bash", {"command": "cat @P@/.env"}, 2),
    ("Bash", {"command": "head -n 3 @P@/id_rsa"}, 2),
    ("Write", {"file_path": "@RES@/x.py", "content": "x"}, 2),
    ("Write", {"file_path": "@RES@/conftest.py", "content": "x"}, 2),
    ("Write", {"file_path": "@RES@/x.pth", "content": "x"}, 2),
    ("Edit", {"file_path": "@RES@/a.PY", "old_string": "a", "new_string": "b"}, 2),
    ("NotebookEdit", {"notebook_path": "@RES@/n.ipynb", "new_source": "x"}, 2),
    ("Read", {"file_path": "@P@/pkg/m.py"}, 0),
    ("Grep", {"pattern": "def ", "path": "@P@"}, 0),
    ("Write", {"file_path": "@RES@/informe.md", "content": "x"}, 0),
    ("Write", {"file_path": "@RES@/datos.json", "content": "x"}, 0),
])
def test_gancho_secretos_y_escritura(tmp_path, herramienta, entrada, esperado):
    res, p = tmp_path / "res", tmp_path / "proyecto"
    res.mkdir()
    e = json.loads(json.dumps(entrada).replace("@RES@", res.as_posix()).replace("@P@", p.as_posix()))
    assert _gancho(herramienta, e, res) == esperado


def test_frontmatter_del_agente_cubre_read_grep_glob():
    texto = (C / "agents" / "verificador-codigo.md").read_text(encoding="utf-8")
    assert 'matcher: "Bash|PowerShell|Write|Edit|MultiEdit|NotebookEdit|Read|Grep|Glob"' in texto
    assert "|| exit 2" in texto


# ------------------------------------------------------------------ regla de recursos, más estrecha

def _red(tmp_path, formato, ganchos, linea):
    red = tmp_path / "red"
    (red / "oro").mkdir(parents=True)
    (red / "oro" / "indice.json").write_text(json.dumps({"formato": formato, "efectos_bd_ganchos": ganchos}),
                                             encoding="utf-8")
    (red / "oro" / "app.vistas__lista.jsonl").write_text(json.dumps(linea) + "\n", encoding="utf-8")
    return red


CONEXION = {"args": [], "kwargs": {"db": {"__tipo__": "sqlite3.Connection", "__estado__": "<recurso>"}},
            "recursos": ["conexion"], "resultado": []}
SESION_HTTP = {"args": [], "kwargs": {"s": {"__tipo__": "requests.sessions.Session", "__estado__": "<recurso>"}},
               "recursos": ["sesion"], "resultado": []}
TOCADAS = {("app.vistas", "lista")}


def test_recursos_cubiertos_por_el_gancho_no_bajan(tmp_path):
    assert verificar.recursos_sin_observar(_red(tmp_path, "oro/2", ["sqlite3"], CONEXION), TOCADAS) == []


def test_recursos_sin_ganchos_en_el_indice_bajan(tmp_path):
    assert verificar.recursos_sin_observar(_red(tmp_path, "oro/2", [], CONEXION), TOCADAS)


def test_recursos_oro_1_bajan(tmp_path):
    linea = {k: v for k, v in CONEXION.items() if k != "recursos"}
    assert verificar.recursos_sin_observar(_red(tmp_path, "oro/1", [], linea), TOCADAS)


def test_recurso_que_no_cubre_ningun_gancho_baja(tmp_path):
    r = verificar.recursos_sin_observar(_red(tmp_path, "oro/2", ["sqlite3", "sqlalchemy"], SESION_HTTP), TOCADAS)
    assert r and "requests.sessions.Session" in r[0]


def test_recurso_cliente_baja_aunque_haya_ganchos(tmp_path):
    linea = {"args": [], "kwargs": {}, "recursos": ["cliente"], "resultado": []}
    assert verificar.recursos_sin_observar(_red(tmp_path, "oro/2", ["sqlite3"], linea), TOCADAS)


# ------------------------------------------------------------------ gancho Stop: los arreglos baratos

sys.path.insert(0, str(GANCHOS))
import fin_sin_pruebas as fsp  # noqa: E402


def _stop(tmp_path, pasos):
    p = tmp_path / "proyecto"
    p.mkdir(exist_ok=True)
    (p / "m.py").write_text("x = 1\n", encoding="utf-8")
    lineas = [{"type": "user", "message": {"role": "user", "content": "arregla m.py"}}]
    for i, (h, datos) in enumerate(pasos):
        lineas.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": h,
                                                                     "input": datos}]}})
        lineas.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{i}",
                                                                "content": "4 passed"}]}})
    t = tmp_path / "t.jsonl"
    t.write_text("\n".join(json.dumps(x) for x in lineas), encoding="utf-8")
    return fsp.analizar({"transcript_path": str(t), "cwd": str(p)})[0]


@pytest.mark.parametrize("pasos,bloquea", [
    ([("Edit", {"file_path": "@P@/m.py"}), ("Bash", {"command": "uv run pytest -q"})], False),
    ([("Edit", {"file_path": "@P@/m.py"}), ("Bash", {"command": "poetry run pytest"})], False),
    ([("Edit", {"file_path": "@P@/m.py"}), ("Bash", {"command": "make test"})], False),
    ([("Edit", {"file_path": "@P@/m.py"}), ("PowerShell", {"command": "python -m pytest -q"})], False),
    ([("Edit", {"file_path": "@P@/m.py"}), ("PowerShell", {"command": "& .\\venv\\Scripts\\python.exe -m pytest"})],
     False),
    ([("Write", {"file_path": "@P@/M.PY"})], True),
    ([("PowerShell", {"command": "Copy-Item C:/tmp/n.py @P@/m.py"})], True),
    ([("PowerShell", {"command": "Move-Item -Destination @P@/m.py -Path C:/tmp/n.py"})], True),
    ([("Bash", {"command": "make install"})], False),
])
def test_stop_arreglos_baratos(tmp_path, pasos, bloquea):
    p = (tmp_path / "proyecto").as_posix()
    pasos = [(h, json.loads(json.dumps(d).replace("@P@", p))) for h, d in pasos]
    assert _stop(tmp_path, pasos) is bloquea


# ------------------------------------------------------------------ oro/3-4: red.json (contrato 3) y control

def _red_json(tmp_path, ordenes, rehecho=None):
    import hashlib
    antes = tmp_path / "antes"
    (antes / "app").mkdir(parents=True)
    (antes / "app" / "m.py").write_bytes(b"x = 1\n")
    (antes / "tests").mkdir()
    (antes / "tests" / "test_m.py").write_bytes(b"def test(): pass\n")
    sha = {r: hashlib.sha256((antes / r).read_bytes()).hexdigest() for r in ("app/m.py", "tests/test_m.py")}
    red = tmp_path / "red"
    (red / "red").mkdir(parents=True)
    d = {"ordenes": [dict(o, huella=o["huella"](sha) if callable(o.get("huella")) else o.get("huella"))
                     for o in ordenes]}
    if rehecho is not None:
        d["rehecho"] = rehecho
    (red / "red" / "red.json").write_text(json.dumps(d), encoding="utf-8")
    return red, antes


def _h(sha):
    return {"objetivos": {"app/m.py": sha["app/m.py"]}, "pruebas": {"tests/test_m.py": sha["tests/test_m.py"]}}


def test_red_json_que_casa(tmp_path):
    red, antes = _red_json(tmp_path, [{"paso": "oro1", "huella": _h}, {"paso": "instantaneas1", "huella": _h}])
    assert verificar.comprobar_red_json(red, antes)["codigo"] == 0


def test_red_json_huella_de_otro_codigo(tmp_path):
    red, antes = _red_json(tmp_path, [{"paso": "oro1", "huella": _h}])
    (antes / "app" / "m.py").write_bytes(b"x = 2\n")
    r = verificar.comprobar_red_json(red, antes)
    assert r["codigo"] == 3 and "app/m.py" in r["motivos"][0]


def test_red_json_paso_reutilizado_sin_huella(tmp_path):
    red, antes = _red_json(tmp_path, [{"paso": "centinela", "reutilizado": True}, {"paso": "oro1", "huella": _h}])
    assert verificar.comprobar_red_json(red, antes)["codigo"] == 3


def test_red_json_rehecho_sin_huellas_comprobadas(tmp_path):
    red, antes = _red_json(tmp_path, [{"paso": "oro1", "huella": _h}], rehecho=[{"fecha": "x", "pasos": ["oro"]}])
    assert verificar.comprobar_red_json(red, antes)["codigo"] == 3


def test_red_json_paso_del_oro_sin_huella(tmp_path):
    red, antes = _red_json(tmp_path, [{"paso": "oro1"}])
    assert verificar.comprobar_red_json(red, antes)["codigo"] == 3


def test_sin_red_json_es_aviso(tmp_path):
    (tmp_path / "red" / "oro").mkdir(parents=True)
    r = verificar.comprobar_red_json(tmp_path / "red", tmp_path)
    assert r["codigo"] == 0 and r["avisos"]


def test_funciones_de_control(tmp_path):
    red = tmp_path / "red"
    (red / "oro").mkdir(parents=True)
    (red / "oro" / "indice.json").write_text(json.dumps({"formato": "oro/3", "control": ["app.vistas:sorteo"]}),
                                             encoding="utf-8")
    assert verificar.funciones_de_control(red, {("app.vistas", "sorteo")}) == ["app.vistas:sorteo"]
    assert verificar.funciones_de_control(red, {("app.vistas", "lista")}) == []
