"""Autoprueba de escanear.py (python escanear.py --autoprueba [--recursos <carpeta>]).

Casos que deben pasar y casos que deben fallar, con proyectos de prueba propios en una carpeta temporal. Cada parte
nueva lleva un caso que la rompe. Necesita los escáneres del venv (requisitos-seguridad.txt) y, para la parte de
osv-scanner, el binario descargado por descargar_recursos.py (--recursos o PYTHON_OPTIMIZER_RECURSOS): la base de
avisos es una falsa, hecha aquí, con un solo aviso inventado. Los secretos de prueba son inventados y sin formato de
ningún proveedor. No usa la red: el único puerto que abre es el del sumidero (127.0.0.1:9041-9049).

Códigos: 0 bien · 4 algún caso falla (las cifras de escanear.py no valen).
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import comun_seguridad as cs
import escanear as es

SECRETO = "valor-falso-de-prueba-77"           # inventado; no tiene formato de ningún proveedor
APP = f'''import os
import subprocess

SECRET_KEY = os.getenv("SECRET_KEY", "reserva-de-prueba")
password = "{SECRETO}"


def ejecutar(orden):
    return subprocess.call(orden, shell=True)
'''
PRUEBA = '''import os
import subprocess

CLAVE_PRUEBAS = os.getenv("API_TOKEN", "reserva-de-las-pruebas")


def test_algo():
    subprocess.call("echo hola", shell=True)
    assert True
'''
LIMPIO = "def suma(a, b):\n    return a + b\n"
AVISO = {"id": "PRUEBA-0001", "modified": "2026-01-01T00:00:00Z", "summary": "aviso inventado para la autoprueba",
         "affected": [{"package": {"ecosystem": "PyPI", "name": "paquete-de-prueba"},
                       "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "1.1"}]}],
                       "versions": ["1.0"]}]}


def recursos_falsos(tmp: Path, reales: Path | None) -> Path | None:
    """Una carpeta de recursos con el binario de osv-scanner real, una base de un solo aviso inventado y un conjunto
    de reglas «de terceros» falso con una regla que compila y otra que no."""
    rec = tmp / "recursos"
    (rec / "osv" / "osv-scalibr" / "PyPI").mkdir(parents=True)
    with zipfile.ZipFile(rec / "osv" / "osv-scalibr" / "PyPI" / "all.zip", "w") as z:
        z.writestr("PRUEBA-0001.json", json.dumps(AVISO))
    r = {"version": 1, "recursos": {
        "osv-base-pypi": {"ruta": "osv/osv-scalibr/PyPI/all.zip", "fecha_base": "2026-01-01T00:00:00Z"},
        "falsa": {"ruta": "semgrep/falsa", "commit": "0" * 40, "licencia": "de prueba"}},
        "conjuntos": {"falsa/x": {"fuente": "falsa", "rutas": ["python/x"], "comprobado": True, "excluidas": []}}}
    x = rec / "semgrep" / "falsa" / "python" / "x"
    x.mkdir(parents=True)
    (x / "buena.yaml").write_text("rules:\n- id: llamada-con-shell\n  languages: [python]\n  severity: WARNING\n"
                                  "  message: m\n  pattern: subprocess.call(..., shell=True)\n", encoding="utf-8")
    (x / "rota.yaml").write_text("rules:\n- id: rota\n  languages: [python]\n  severity: WARNING\n  message: m\n"
                                 "  pattern: f(\n", encoding="utf-8")
    if reales is not None and (reales / "recursos.json").exists():
        b = (cs.leer_config(reales / "recursos.json").get("recursos") or {}).get("osv-scanner")
        if b and (reales / b["ruta"]).exists():
            destino = rec / b["ruta"]
            destino.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(reales / b["ruta"], destino)
            except OSError:
                shutil.copy2(reales / b["ruta"], destino)
            r["recursos"]["osv-scanner"] = {"ruta": b["ruta"]}
    (rec / "recursos.json").write_text(json.dumps(r), encoding="utf-8")
    return rec if "osv-scanner" in r["recursos"] else None


def proyecto(tmp: Path, nombre: str, limpio: bool = False) -> Path:
    p = tmp / nombre
    (p / "tests").mkdir(parents=True)
    (p / "venv" / "lib").mkdir(parents=True)
    (p / "venv" / "pyvenv.cfg").write_text("home = x\n", encoding="utf-8")
    (p / "venv" / "lib" / "ajeno.py").write_text("import subprocess\nsubprocess.call('x', shell=True)\n",
                                                  encoding="utf-8")
    if limpio:
        (p / "calculos.py").write_text(LIMPIO, encoding="utf-8")
        (p / "requirements.txt").write_text("paquete-sano==2.0\n", encoding="utf-8")
        return p
    (p / "app.py").write_text(APP, encoding="utf-8")
    (p / "tests" / "test_app.py").write_text(PRUEBA, encoding="utf-8")
    (p / "roto.py").write_text("def f(:\n", encoding="utf-8")
    (p / "templates").mkdir()
    (p / "templates" / "inicio.html").write_text("<script>var n = {{ nombre|escapejs }};</script>\n", encoding="utf-8")
    (p / "notas.txt").write_bytes("caf\xe9 sin utf-8\n".encode("latin-1"))
    (p / "requirements.txt").write_text("# dependencias\npaquete-de-prueba==1.0\notro-paquete>=3\n", encoding="utf-8")
    return p


def correr() -> int:
    fallos: list[str] = []
    bien: list[str] = []

    def comprobar(nombre: str, condicion: bool, detalle: str = ""):
        (bien if condicion else fallos).append(nombre + ("" if condicion else f": {detalle}"))
        print(f"  {'✓' if condicion else '✗'} {nombre}" + ("" if condicion else f": {detalle}"), flush=True)

    reales = os.environ.get("PYTHON_OPTIMIZER_RECURSOS")
    for i, a in enumerate(sys.argv):
        if a == "--recursos" and i + 1 < len(sys.argv):
            reales = sys.argv[i + 1]
    tmp = Path(tempfile.mkdtemp(prefix="autoprueba_escanear_"))
    try:
        _casos(tmp, Path(reales).resolve() if reales else None, comprobar)
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        fallos.append(f"la autoprueba reventó: {type(e).__name__}: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"autoprueba de escanear.py: {len(bien)} bien, {len(fallos)} mal →", "BIEN" if not fallos else "MAL")
    return 0 if not fallos else 4


def _casos(tmp: Path, reales: Path | None, comprobar) -> None:
    rec = recursos_falsos(tmp, reales)
    if rec is None:
        comprobar("hay un osv-scanner descargado para probar su parte (--recursos o PYTHON_OPTIMIZER_RECURSOS)", False,
                  "sin él no se puede comprobar osv-scanner; corre antes descargar_recursos.py")
        return

    # --- 1. Unidades sin escáneres
    reglas = {"r1": {"id": "r1", "defaultConfiguration": {"level": "error"}}, "r2": {"id": "r2"}}
    comprobar("SARIF: el nivel del resultado manda", es.nivel_sarif({"ruleId": "r1", "level": "note"}, reglas)
              == ("note", "resultado"))
    comprobar("SARIF: sin nivel en el resultado, el de la regla (no «warning» a secas)",
              es.nivel_sarif({"ruleId": "r1"}, reglas) == ("error", "regla"))
    comprobar("SARIF: la regla por su índice", es.nivel_sarif({"ruleIndex": 0}, {}, {0: reglas["r1"]})
              == ("error", "regla"))
    comprobar("SARIF: sin nada, el valor por defecto «warning»", es.nivel_sarif({"ruleId": "r2"}, reglas)
              == ("warning", "valor por defecto de SARIF"))
    sf = es.requisitos_sin_fijar("a==1.0\nb>=2\nc\n# x\nd[extra]==3 ; python_version>'3'\ne==1.*\n-r otro.txt\n")
    comprobar("requisitos: sin versión fija = b, c y e (== con comodín)", sorted(sf) == ["b", "c", "e"], str(sf))
    comprobar("categorías por palabras de las reglas de terceros",
              (es.categoria_por_palabras("python.django.security.injection.sql.sql-injection-using-raw"),
               es.categoria_por_palabras("python.flask.security.audit.debug-enabled"),
               es.categoria_por_palabras("python.lang.security.audit.subprocess-shell-true"),
               es.categoria_por_palabras("python.fastapi.security.wildcard-cors")) == ("D4", "F1", "C2", "A2"))
    comprobar("tapar literales del texto de un aviso", es.tapar_literales("password: 'x1'") == "password: '<omitido>'")
    # conjuntos de framework solo con su framework (y todos si no se reconoce ninguno)
    for nombre, codigo, esperado in (("fw_flask", "from flask import Flask\n", {"flask"}),
                                     ("fw_dj", "import django.conf\nfrom django.urls import path\n", {"django"}),
                                     ("fw_api", "from starlette.applications import Starlette\n", {"fastapi"}),
                                     ("fw_nada", "import os\n# from flask import Flask (comentado no cuenta)\n", set())):
        d = tmp / nombre
        d.mkdir()
        (d / "app.py").write_text(codigo, encoding="utf-8")
        comprobar(f"frameworks del proyecto: {nombre} → {sorted(esperado)}", es.frameworks_del_proyecto(d) == esperado,
                  str(es.frameworks_del_proyecto(d)))
    mapa = {"semgrep-rules/django": "django", "semgrep-rules/flask": "flask", "semgrep-rules/fastapi": "fastapi"}
    todos = ["semgrep-rules/python-lang", "semgrep-rules/django", "semgrep-rules/flask", "semgrep-rules/fastapi"]
    corren, fuera = es.filtrar_por_framework(todos, mapa, {"flask"})
    comprobar("un proyecto Flask: corren python-lang y flask; django y fastapi «no aplican» con su motivo",
              corren == ["semgrep-rules/python-lang", "semgrep-rules/flask"] and
              [f["conjunto"] for f in fuera] == ["semgrep-rules/django", "semgrep-rules/fastapi"], str((corren, fuera)))
    corren, fuera = es.filtrar_por_framework(todos, mapa, set())
    comprobar("sin framework reconocido corren todos (no se quita lo que no se sabe)", corren == todos and not fuera)
    corren, _ = es.filtrar_por_framework(todos, {}, {"flask"})
    comprobar("rompe: sin el mapa no se filtra (el caso Flask de arriba lo nota)", corren == todos)
    # las reglas que dependen de la tabla única salen de generar_reglas.py: si el fichero no es el generado, una de
    # las dos lecturas (semgrep o por_defecto.py) deja de ver lo que ve la otra
    import generar_reglas
    desfasadas = generar_reglas.comprobar()
    comprobar("las reglas de la tabla (taint, secretos, controles) son las que genera generar_reglas.py",
              not desfasadas, str(desfasadas))
    comprobar("nombres en español: CLAVE_API y CONTRASENA son secretos; CLAVE_API_URL y TOKEN_TIPO no",
              cs.es_nombre_secreto("CLAVE_API") and cs.es_nombre_secreto("contraseña_bd") and
              not cs.es_nombre_secreto("CLAVE_API_URL") and not cs.es_nombre_secreto("TOKEN_TIPO"))

    # tablas de códigos contra lo instalado: la buena casa; una fila cambiada se detecta
    ex = es.ejecutables()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    comprobar("tabla de ruff = ruff instalado", es.comprobar_tabla_ruff(ex["ruff"], env) == [],
              str(es.comprobar_tabla_ruff(ex["ruff"], env)[:3]))
    comprobar("tabla de bandit = bandit instalado", es.comprobar_tabla_bandit(ex["python"]) == [],
              str(es.comprobar_tabla_bandit(ex["python"])[:3]))
    guardada = es.TABLA["506"]
    es.TABLA["506"] = ("yaml_load", "ssl-insecure-version", "C3", True)
    try:
        comprobar("tabla de ruff con S506 mal etiquetado → se detecta (rompe)",
                  any("S506" in m for m in es.comprobar_tabla_ruff(ex["ruff"], env)))
    finally:
        es.TABLA["506"] = guardada
    es.TABLA["303"] = ("hashlib_insecure_functions",) + es.TABLA["303"][1:]
    try:
        comprobar("tabla de bandit con B303 mal etiquetado → se detecta (rompe)",
                  any("B303" in m for m in es.comprobar_tabla_bandit(ex["python"])))
    finally:
        es.TABLA["303"] = ("md5",) + es.TABLA["303"][1:]

    # sumidero: lo que sale por el proxy se apunta
    with cs.Sumidero() as sm:
        codigo = ("import urllib.request\ntry:\n    urllib.request.urlopen('http://ejemplo.invalid/x', timeout=3)\n"
                  "except Exception:\n    pass\n")
        subprocess.run([sys.executable, "-c", codigo], env=dict(os.environ, **sm.entorno()), timeout=30)
        import time
        time.sleep(0.3)
        comprobar("sumidero: un intento de salir por el proxy queda apuntado",
                  any("ejemplo.invalid" in i["peticion"] for i in sm.intentos), str(sm.intentos))

    # semgrep --test de las reglas propias, y una regla rota que el --test tiene que suspender
    est_dir = tmp / "estado_test"
    env_sg = es.entorno_semgrep(env, est_dir)
    p = subprocess.run([ex["semgrep"], "--metrics=off", "--disable-version-check", "--test", "--config", "reglas",
                        "reglas"], cwd=str(es.SKILL), env=env_sg, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=900)
    comprobar("semgrep --test de reglas/: todas pasan", p.returncode == 0 and "All tests passed" in p.stdout,
              (p.stdout + p.stderr)[-400:])
    rota = tmp / "regla_rota"
    rota.mkdir()
    shutil.copy2(es.SKILL / "reglas" / "secreto-con-valor-de-reserva.py", rota)
    texto = (es.SKILL / "reglas" / "secreto-con-valor-de-reserva.yaml").read_text(encoding="utf-8")
    (rota / "secreto-con-valor-de-reserva.yaml").write_text(
        texto.replace("          - pattern: os.getenv(\"$K\") or \"$V\"\n", ""), encoding="utf-8")
    p = subprocess.run([ex["semgrep"], "--metrics=off", "--disable-version-check", "--test", "--config", str(rota),
                        str(rota)], env=env_sg, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=600)
    comprobar("semgrep --test con una regla debilitada → suspende (rompe)", p.returncode != 0,
              (p.stdout + p.stderr)[-300:])

    # --- 1b. S4: --sin-supresiones (el verificador vuelve a escanear sin hacer caso de # nosec / # noqa / # nosemgrep)
    sup = tmp / "suprimido"
    sup.mkdir()
    (sup / "vista.py").write_text(chr(10).join([
        "import subprocess", "", "import jwt", "", "", "def correr(orden):",
        "    return subprocess.call(orden, shell=True)  # nosec  # noqa: S602", "", "",
        "def leer(token):", "    return jwt.decode(token, 'clave-de-prueba')  # nosemgrep", ""]),
                                  encoding="utf-8")
    vistos = {}
    for valor in (False, True):
        es.SIN_SUPRESIONES = valor
        try:
            s_dir = tmp / f"salida_sup_{valor}"
            s_dir.mkdir()
            es.escanear(sup, s_dir, rec, [], ["bandit", "ruff", "semgrep"], True, 600)
            hh = json.loads((s_dir / "hallazgos.json").read_text(encoding="utf-8"))["hallazgos"]
            vistos[valor] = {(x["herramienta"], x["regla"]) for x in hh if x["fichero"] == "vista.py"}
        finally:
            es.SIN_SUPRESIONES = False
    comprobar("con las supresiones en la línea y sin --sin-supresiones: bandit, ruff y semgrep no ven nada de eso",
              not ({("bandit", "B602"), ("ruff", "S602"), ("semgrep", "jwt-decode-sin-algorithms")} & vistos[False]),
              str(vistos[False]))
    comprobar("con --sin-supresiones: bandit (B602), ruff (S602) y semgrep (jwt sin algorithms) lo ven",
              {("bandit", "B602"), ("ruff", "S602"), ("semgrep", "jwt-decode-sin-algorithms")} <= vistos[True],
              str(vistos[True]))

    # --- 2. Pasada completa sobre un proyecto con fallos sembrados (todos los escáneres, sin terceros)
    proy = proyecto(tmp, "proy")
    salida = tmp / "salida"
    salida.mkdir()
    (salida / "escaneo.json").write_text('{"codigo": 0, "viejo": true}', encoding="utf-8")
    e = es.escanear(proy, salida, rec, [], es.ESCANERES, False, 900)
    h = json.loads((salida / "hallazgos.json").read_text(encoding="utf-8"))
    d = json.loads((salida / "descartados.json").read_text(encoding="utf-8"))
    hs = h["hallazgos"]

    def hay(herr, regla, fichero, conjunto=None, lista=hs):
        return any(x["herramienta"] == herr and x["regla"] == regla and x["fichero"] == fichero
                   and (conjunto is None or x["conjunto_reglas"] == conjunto) for x in lista)

    comprobar("la salida vieja no sobrevive", not json.loads((salida / "escaneo.json").read_text(encoding="utf-8")).get("viejo"))
    comprobar("formato fijo: version, raiz, app, hallazgos", h.get("version") == 1 and h.get("app") == "proy"
              and isinstance(hs, list) and h.get("raiz") == proy.resolve().as_posix())
    campos = {"id", "regla", "herramienta", "conjunto_reglas", "fichero", "linea", "categoria", "prioridad", "triaje",
              "fuente", "ficha"}
    comprobar("formato fijo: cada hallazgo con sus campos, id = regla:fichero:línea, ruta relativa posix",
              hs and all(campos <= set(x) and x["id"] == f"{x['regla']}:{x['fichero']}:{x['linea']}"
                         and "\\" not in x["fichero"] and not Path(x["fichero"]).is_absolute()
                         and x["triaje"] == "sin_triar" and x["categoria"] in cs.CATEGORIAS
                         and {"orden", "version", "salida"} <= set(x["fuente"]) for x in hs))
    comprobar("bandit: B602 en app.py y en tests/", hay("bandit", "B602", "app.py") and hay("bandit", "B602", "tests/test_app.py"))
    comprobar("ruff S: S602 en app.py", hay("ruff", "S602", "app.py"))
    comprobar("semgrep propias: secreto de reserva en app.py, conjunto «propias»",
              hay("semgrep", "secreto-con-valor-de-reserva", "app.py", "propias"))
    comprobar("semgrep propias: también en tests/ (sin --x-ignore-semgrepignore-files se saltaba en silencio)",
              hay("semgrep", "secreto-con-valor-de-reserva", "tests/test_app.py", "propias"))
    comprobar("semgrep propias: escapejs en la plantilla", hay("semgrep", "escapejs-en-script", "templates/inicio.html"))
    comprobar("semgrep: severidad leída del SARIF (de la regla)",
              any(x["herramienta"] == "semgrep" and x.get("severidad_sarif") == "error"
                  and x.get("severidad_sarif_de") == "regla" for x in hs))
    comprobar("detect-secrets: el secreto de app.py", any(x["herramienta"] == "detect-secrets" and x["fichero"] == "app.py" for x in hs))
    escritos = "".join(f.read_text(encoding="utf-8", errors="replace") for f in salida.rglob("*") if f.is_file())
    comprobar("el valor del secreto no aparece en ninguna salida (ni crudo)", SECRETO not in escritos)
    comprobar("osv-scanner: paquete-de-prueba 1.0 en requirements.txt:2 (C11)",
              any(x["herramienta"] == "osv-scanner" and x["fichero"] == "requirements.txt" and x["linea"] == 2
                  and x["categoria"] == "C11" for x in hs))
    comprobar("osv-scanner: «otro-paquete>=3» sin versión fija → saltados",
              any(s["escaner"] == "osv-scanner" and "otro-paquete" in s["que"] for s in e["saltados"]))
    con_error = {(x["escaner"], x["que"]) for x in e["ficheros_con_error"]}
    comprobar("roto.py: fichero con error en bandit, ruff y semgrep",
              {("bandit", "roto.py"), ("ruff", "roto.py"), ("semgrep", "roto.py")} <= con_error, str(con_error))
    comprobar("notas.txt (no UTF-8): fichero con error en detect-secrets", ("detect-secrets", "notas.txt") in con_error)
    comprobar("el venv del proyecto (pyvenv.cfg) no se escanea y se anota",
              "venv" in e["excluidos"] and not any(x["fichero"].startswith("venv/") for x in hs + d["hallazgos"]))
    comprobar("filtro: el assert de las pruebas va a descartados, no a hallazgos",
              hay("bandit", "B101", "tests/test_app.py", lista=d["hallazgos"]) and not hay("bandit", "B101", "tests/test_app.py"))
    comprobar("contrato 4: las seis listas, y por escáner orden, versión y código",
              all(k in e for k in es.LISTAS) and all({"orden", "version", "codigo_salida"} <= set(e["escaneres"][n])
                                                    for n in ("bandit", "ruff", "detect-secrets", "osv-scanner"))
              and e["escaneres"]["osv-scanner"].get("fecha_base") == "2026-01-01T00:00:00Z")
    visibles = json.dumps(e["escaneres"], ensure_ascii=False) + json.dumps(hs, ensure_ascii=False)
    comprobar("las órdenes no llevan rutas de la máquina (marcadores <raiz>, <salida>…)",
              all(x not in visibles.replace(h["raiz"], "") for x in (str(proy), str(proy.resolve()), str(tmp),
                                                                      proy.resolve().as_posix())))
    comprobar("sin intentos de red", not e["sumidero_de_red"]["intentos"])
    comprobar("tiempo de cada escáner y de cada conjunto en escaneo.json",
              isinstance(e.get("tiempos", {}).get("semgrep:propias"), (int, float)) and
              isinstance(e["tiempos"].get("bandit"), (int, float)), str(e.get("tiempos")))
    comprobar("código 3: hay ficheros con error y paquetes sin fijar (manda sobre el 1)", e["codigo"] == 3)

    # --- 3. Proyecto limpio: todo medido y sin hallazgos → 0 (el caso que pasa)
    limpio = proyecto(tmp, "limpio", limpio=True)
    e0 = es.escanear(limpio, tmp / "salida_limpio", rec, [], es.ESCANERES, False, 900)
    comprobar("proyecto limpio: código 0, sin hallazgos ni listas", e0["codigo"] == 0,
              json.dumps({k: e0[k] for k in es.LISTAS}, ensure_ascii=False)[:400])

    # --- 4. Casos que rompen cada parte
    e1 = es.escanear(limpio, tmp / "s_ruff", rec, [], ["ruff"], False, 300, ex=dict(ex, ruff=str(tmp / "no_hay_ruff.exe")))
    comprobar("un escáner que no está → fallidos, 3 (nunca limpio)",
              e1["codigo"] == 3 and any(f["escaner"] == "ruff" for f in e1["fallidos"]))
    comprobar("--solo: los no pedidos salen en «saltados»", any(s["escaner"] == "bandit" for s in e1["saltados"]))
    e2 = es.escanear(proy, tmp / "s_terceros", rec, ["falsa/x", "no-descargado/y"], ["semgrep"], False, 600)
    comprobar("terceros: la regla que no compila → parciales, 3",
              any("rota" in str(p_.get("que")) for p_ in e2["parciales"]) and e2["codigo"] == 3, str(e2["parciales"])[:300])
    comprobar("terceros: un conjunto pedido que no está descargado → fallidos",
              any("no-descargado/y" in f["que"] for f in e2["fallidos"]))
    h2 = json.loads((tmp / "s_terceros" / "hallazgos.json").read_text(encoding="utf-8"))["hallazgos"]
    comprobar("terceros: cada hallazgo dice de qué conjunto viene",
              any(x["conjunto_reglas"] == "falsa/x" and x["regla"] == "python.x.llamada-con-shell" for x in h2))
    sin_base = tmp / "recursos_sin_base"
    shutil.copytree(rec, sin_base)
    (sin_base / "osv" / "osv-scalibr" / "PyPI" / "all.zip").unlink()
    e3 = es.escanear(limpio, tmp / "s_osv", sin_base, [], ["osv-scanner"], False, 300)
    comprobar("osv-scanner sin base local → fallidos, 3 (no consulta en línea)",
              e3["codigo"] == 3 and any(f["escaner"] == "osv-scanner" for f in e3["fallidos"]))
    (sin_base / "osv" / "osv-scalibr" / "PyPI").mkdir(parents=True, exist_ok=True)
    rec_json = json.loads((sin_base / "recursos.json").read_text(encoding="utf-8"))
    rec_json["recursos"]["osv-base-pypi"]["ruta"] = "osv/otra/all.zip"
    (sin_base / "osv" / "otra").mkdir()
    shutil.copy2(rec / "osv" / "osv-scalibr" / "PyPI" / "all.zip", sin_base / "osv" / "otra" / "all.zip")
    (sin_base / "recursos.json").write_text(json.dumps(rec_json), encoding="utf-8")
    e3b = es.escanear(limpio, tmp / "s_osv2", sin_base, [], ["osv-scanner"], False, 300)
    comprobar("osv-scanner: base donde él no la busca → sale 127 con un JSON de 0 avisos; aquí, fallidos",
              e3b["codigo"] == 3 and any("127" in f["que"] for f in e3b["fallidos"]), str(e3b["fallidos"])[:300])
    grande = tmp / "grande"
    grande.mkdir()
    (grande / "a.py").write_text(LIMPIO, encoding="utf-8")
    (grande / "b.py").write_text(LIMPIO + "x = 1\n" * 2000, encoding="utf-8")
    guardado = cs.MAX_BYTES
    cs.MAX_BYTES = 5000
    try:
        e4 = es.escanear(grande, tmp / "s_grande", rec, [], ["semgrep"], False, 300)
    finally:
        cs.MAX_BYTES = guardado
    comprobar("fichero por encima del límite de semgrep → demasiado_grandes, 3",
              any(x["que"] == "b.py" for x in e4["demasiado_grandes"]) and e4["codigo"] == 3,
              str(e4["demasiado_grandes"]) + str(e4["saltados"]))
    vacio = tmp / "vacio"
    vacio.mkdir()
    (vacio / "LEEME.md").write_text("nada\n", encoding="utf-8")
    e5 = es.escanear(vacio, tmp / "s_vacio", rec, [], ["bandit"], False, 300)
    comprobar("sin ningún .py → sin_cobertura, 3", e5["codigo"] == 3 and e5["sin_cobertura"])
    original = es.correr_detect_secrets

    def sale_a_la_red(est, ex_, env_, *a):
        subprocess.run([sys.executable, "-c", "import urllib.request\ntry:\n urllib.request.urlopen("
                        "'http://ejemplo.invalid/', timeout=3)\nexcept Exception:\n pass\n"], env=env_, timeout=30)
    es.correr_detect_secrets = sale_a_la_red
    try:
        e6 = es.escanear(limpio, tmp / "s_red", rec, [], ["detect-secrets"], False, 300)
    finally:
        es.correr_detect_secrets = original
    comprobar("un escáner que intenta salir por el proxy → fallidos, 3",
              e6["codigo"] == 3 and any("red" in f["que"] for f in e6["fallidos"]), str(e6["fallidos"]))
    salida7 = tmp / "s_caida"
    salida7.mkdir()
    (salida7 / "escaneo.json").write_text('{"codigo": 0}', encoding="utf-8")
    enumerar = cs.enumerar
    cs.enumerar = lambda raiz: (_ for _ in ()).throw(RuntimeError("caída a propósito"))
    try:
        es.escanear(limpio, salida7, rec, [], ["bandit"], False, 60)
    except RuntimeError:
        pass
    finally:
        cs.enumerar = enumerar
    comprobar("una caída a medias no deja el escaneo.json viejo", not (salida7 / "escaneo.json").exists())

    # --- 5. Uso: salida dentro de la raíz, configuración con BOM, lista vacía y clave que falta
    comprobar("--salida dentro de la raíz → 2", es.main([str(limpio), "--salida", str(limpio / "seguridad")]) == 2)
    cfg = tmp / "cfg.json"
    cfg.write_bytes(b"\xef\xbb\xbf" + json.dumps({"otra": []}).encode())
    comprobar("configuración sin «conjuntos_terceros» → 2",
              es.main([str(limpio), "--salida", str(tmp / "s_cfg"), "--config", str(cfg)]) == 2)
    cfg.write_bytes(b"\xef\xbb\xbf" + json.dumps({"conjuntos_terceros": []}).encode())
    codigo = es.main([str(limpio), "--salida", str(tmp / "s_cfg2"), "--config", str(cfg), "--recursos", str(rec),
                      "--solo", "bandit"])
    e7 = json.loads((tmp / "s_cfg2" / "escaneo.json").read_text(encoding="utf-8"))
    comprobar("configuración con BOM y lista vacía = solo las propias", e7["conjuntos_semgrep"] == ["propias"] and codigo == 3)
