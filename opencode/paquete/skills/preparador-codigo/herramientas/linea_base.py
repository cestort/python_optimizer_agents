"""Línea base de las pruebas de un proyecto: la suite dos veces, en orden fijo y en orden aleatorio, con la red cortada,
la cobertura de RAMAS y la comprobación de servicios antes y dentro de la sesión (P1, P2, P3 y P7 del diseño).

Uso (con el Python de ESTE paquete o cualquiera; las pruebas corren con el Python del proyecto, --python):
  linea_base.py --python <venv del proyecto>/Scripts/python.exe --copia <carpeta donde corren las pruebas>
                --salida <carpeta de resultados> --marco django|flask|fastapi [--ajustes …] [--app …] [--config …]
                --motor-produccion postgresql --desechable 127.0.0.1:5470=<contenedor> [--carpeta-desechable <dir>]
                [--entorno entorno_pruebas.sh] [--ruta <dir>] [--cwd <subcarpeta de la copia>]
                [--cov <paquete>]… [--semilla 20261201] [--repetir N] [--extra "tests/api -q"] [--arg=…] [--tope 3600]
                [--instalar]

Pasos:
 0. Herramientas en el venv del proyecto: pytest, pytest-randomly y pytest-cov (con --instalar, las instala ahí).
 1. comprobar_servicios.py con el MISMO Python, el mismo directorio y las mismas variables que las pruebas (primer
    filtro). Si no sale 0, no se corre nada (código 4).
 2. P2: si la configuración de pytest del proyecto lleva --nomigrations, se fuerza --migrations (pytest-django) y se
    anota; si lo pide --extra o --arg, es uso incorrecto. --reuse-db → se añade --create-db. Si lleva -p no:randomly,
    la pasada B añade -p randomly (que lo desbloquea) y se anota.
 3. Pasada A, orden FIJO: pytest -p no:randomly … --junitxml=A.xml --cov --cov-branch --cov-report=json.
 4. Pasada B, orden ALEATORIO: pytest --randomly-seed=<semilla> … --junitxml=B.xml.
    Las dos con -p corte_red (red cortada: ver su docstring para lo que corta y lo que no), -p servicios_pytest (la
    comprobación de servicios DE VERDAD, con el conftest ya cargado: si falla, aborta la sesión antes de la primera
    prueba y la línea base sale con 4), -p resultados_pytest (resultado por nodeid y ficheros sin recoger), sin caché
    de pytest y con el entorno limpio (solo las variables de --entorno y las del sistema).
 5. Compara prueba a prueba: lo que cambia de resultado entre A y B es «inestable», nunca «verde»; lo que falla en las
    dos es «falla en la base»; lo que sale en una sola pasada es «sin comparar»; un fichero que no se pudo recoger es
    «sin medir» (código 3), no un fallo.
    OJO: con dos pasadas solo se DETECTA lo inestable que dio la casualidad de cambiar; no se clasifica, y una prueba
    intermitente puede salir «pasa en las dos» o «falla en las dos» (medido por el verificador: 4 de 5 veces verde una
    que usa random sin semilla). Para clasificar, --repetir N.
 6. (--repetir N) Repite N veces las sospechosas (las inestables y las que fallan en las dos pasadas): sola, con su
    módulo en orden fijo y con su módulo barajado. Clasifica «intermitente», «depende del orden», «depende de su
    módulo», «depende de otras pruebas de la suite» o «falla siempre». Una repetición que agota el tope es «sin
    medir» (3); lo que quedó sin terminar no se clasifica.
    Una prueba sin fase «call» (cortada o colgada) es «sin terminar», nunca «passed».
    Dentro de las pruebas, corte_red deja en el bucle local SOLO los puertos de --desechable (y --puerto-local, y los
    que abra el propio proceso).
Escribe en --salida, sobre la marcha: A.log y B.log (línea a línea), A.xml, B.xml, resultados_A.jsonl,
resultados_B.jsonl, cobertura.json, red_A.jsonl, red_B.jsonl, servicios.json, servicios_sesion_A.json/_B.json,
linea_base.json (todo, con la orden exacta de cada cifra y las versiones) y linea_base.md (resumen).

Códigos de salida: 0 todo medido, todo pasa y nada inestable; 1 pruebas inestables o que fallan en la base; 2 uso
incorrecto; 3 algo sin medir (falta pytest-randomly o pytest-cov, tope agotado, ficheros sin recoger, pruebas sin
comparar; manda sobre el 1); 4 el entorno no está listo (servicios reales antes o dentro de la sesión, pytest que no
arranca, sin informe).
  --autoprueba   proyecto sintético con una prueba estable, pares que dependen del orden, una intermitente, una que
                 falla siempre, un fichero que no se recoge, una rama sin cubrir y una conexión hacia fuera: tiene que
                 verlo todo (0 bien, 4 la herramienta falla).
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

VERSION = "1.1"
AQUI = Path(__file__).resolve().parent
for _f in (sys.stdout, sys.stderr):
    try:
        _f.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

CLAVES_SISTEMA = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE",
                  "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "NUMBER_OF_PROCESSORS",
                  "PROCESSOR_ARCHITECTURE", "HOME", "LANG", "USER", "LOGNAME", "SHELL",
                  # la lista de contenedores protegidos de la máquina pasa a comprobar_servicios y a servicios_pytest
                  "CONTENEDORES_PROTEGIDOS", "CONTENEDORES_PROTEGIDOS_FICHERO")
ORDEN_RES = ["passed", "skipped", "failed", "error", "sin terminar"]


def leer_entorno(fichero, base):
    """export A=b (y A=b), con ${VAR:-defecto}; devuelve el diccionario resultante sobre `base`."""
    env = dict(base)
    if not fichero:
        return env
    for linea in Path(fichero).read_text(encoding="utf-8-sig").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        if linea.startswith("export "):
            linea = linea[7:]
        for k, v in re.findall(r"(\w+)=('[^']*'|\"[^\"]*\"|\S+)", linea):
            v = v.strip("'\"")
            v = re.sub(r"\$\{(\w+):-([^}]*)\}", lambda m: env.get(m.group(1)) or m.group(2), v)
            v = re.sub(r"\$\{?(\w+)\}?", lambda m: env.get(m.group(1), ""), v)
            env[k] = v
    return env


def entorno_limpio(py, fichero, rutas, extra=None):
    env = {k: os.environ[k] for k in CLAVES_SISTEMA if k in os.environ}
    env["PATH"] = str(Path(py).parent) + os.pathsep + os.environ.get("PATH", "")
    env = leer_entorno(fichero, env)
    rutas_py = [str(AQUI)] + [str(Path(r).resolve()) for r in rutas]
    env["PYTHONPATH"] = os.pathsep.join(rutas_py + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    env.update(extra or {})
    return env


def _matar(p):
    if p.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        else:
            p.kill()


def correr(orden, cwd, env, tope, registro, eco=True):
    """Ejecuta con tope (un temporizador cierra el árbol aunque la orden no escriba nada), progreso en pantalla y el
    registro escrito LÍNEA A LÍNEA (una corrida cortada deja lo que llevaba)."""
    t0 = time.time()
    with open(registro, "w", encoding="utf-8") as reg:
        p = subprocess.Popen(orden, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace")
        reloj = threading.Timer(tope, _matar, [p])
        reloj.start()
        ultimo = time.time()
        try:
            for linea in p.stdout:
                reg.write(linea)
                reg.flush()
                if eco and time.time() - ultimo > 20:          # progreso cada 20 s como mucho
                    print(f"    … {round(time.time() - t0)} s: {linea.rstrip()[:110]}", flush=True)
                    ultimo = time.time()
            p.wait()
        finally:
            reloj.cancel()
    return (None if time.time() - t0 >= tope else p.returncode), round(time.time() - t0, 1)


def version_en(py, env, paquetes):
    codigo = ("import importlib.metadata as m, json, sys\nout={'python': sys.version.split()[0]}\n"
              f"for p in {paquetes!r}:\n    try: out[p]=m.version(p)\n    except Exception: out[p]=None\n"
              "print(json.dumps(out))")
    r = subprocess.run([py, "-c", codigo], capture_output=True, text=True, env=env)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        return {"error": (r.stderr or r.stdout)[-300:]}


def config_pytest(raiz):
    """El addopts de la configuración de pytest del proyecto (pytest.ini, pyproject, setup.cfg, tox.ini)."""
    textos = []
    for nombre in ("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini"):
        f = Path(raiz) / nombre
        if f.exists():
            t = f.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(r"addopts\s*=\s*(\[[^\]]*\]|\"[^\"]*\"|'[^']*'|.*(?:\n[ \t]+.*)*)", t):
                textos.append(f"{nombre}: {m.group(1).strip()}")
    return textos


def leer_junit(fichero):
    """{id: resultado} con resultado en passed, failed, error, skipped; el id es «clase::nombre». Los <testcase> de un
    fichero que no se recogió (message="collection failure") van aparte."""
    out, totales, sin_recoger = {}, {}, []
    raiz = ET.parse(fichero).getroot()
    suites = [raiz] if raiz.tag == "testsuite" else raiz.findall("testsuite")
    for s in suites:
        for k in ("tests", "failures", "errors", "skipped"):
            totales[k] = totales.get(k, 0) + int(s.get(k, 0) or 0)
        for tc in s.iter("testcase"):
            ident = f"{tc.get('classname', '')}::{tc.get('name', '')}"
            err = tc.find("error")
            if err is not None and "collection failure" in (err.get("message") or ""):
                sin_recoger.append(tc.get("classname") or tc.get("name"))
                continue
            hijos = {h.tag for h in tc}
            res = "error" if "error" in hijos else "failed" if "failure" in hijos else \
                "skipped" if "skipped" in hijos else "passed"
            if ident in out and ORDEN_RES.index(out[ident]) >= ORDEN_RES.index(res):
                continue
            out[ident] = res
    return out, totales, sin_recoger


def leer_resultados(fichero):
    """{nodeid: resultado} (el peor de sus fases) y la lista de ficheros que no se recogieron. Una prueba que no llegó
    a su fase «call» (y no se saltó ni falló en «setup») está «sin terminar»: la cortó el tope o se colgó. NUNCA cuenta
    como «passed»."""
    out, sin_recoger, fases = {}, [], {}
    if not Path(fichero).exists():
        return None, []
    for linea in Path(fichero).read_text(encoding="utf-8").splitlines():
        if not linea.strip():
            continue
        try:
            d = json.loads(linea)
        except json.JSONDecodeError:
            continue                                     # la última línea, a medio escribir si se cortó
        if "recogida" in d:
            sin_recoger.append(d["recogida"])
            continue
        fases.setdefault(d["nodeid"], set()).add((d.get("fase"), d["resultado"]))
        res = d["resultado"]
        if res == "failed" and d.get("fase") in ("setup", "teardown"):
            res = "error"
        prev = out.get(d["nodeid"])
        if prev is None or ORDEN_RES.index(res) > ORDEN_RES.index(prev):
            out[d["nodeid"]] = res
    for nodeid, f in fases.items():
        termino = any(fase == "call" for fase, _ in f) or any(fase == "setup" and r in ("skipped", "failed")
                                                             for fase, r in f)
        if not termino:
            out[nodeid] = "sin terminar"
    return out, sorted(set(sin_recoger))


def comparar(a, b):
    inestables = {k: {"A": a[k], "B": b[k]} for k in sorted(set(a) & set(b)) if a[k] != b[k]}
    comunes = set(a) & set(b)
    return {
        "inestables": inestables,
        "fallan_en_las_dos": sorted(k for k in comunes if a[k] in ("failed", "error") and b[k] == a[k]),
        "pasan_en_las_dos": sum(1 for k in comunes if a[k] == b[k] == "passed"),
        "saltadas_en_las_dos": sum(1 for k in comunes if a[k] == b[k] == "skipped"),
        "solo_en_A": sorted(set(a) - set(b)),
        "solo_en_B": sorted(set(b) - set(a)),
    }


def cobertura(fichero):
    d = json.loads(Path(fichero).read_text(encoding="utf-8"))
    t = d.get("totals", {})
    ficheros = []
    for nombre, f in d.get("files", {}).items():
        s = f.get("summary", {})
        ficheros.append({"fichero": nombre, "ramas": s.get("num_branches", 0),
                         "ramas_cubiertas": s.get("covered_branches", 0),
                         "ramas_parciales": s.get("num_partial_branches", 0),
                         "lineas": s.get("num_statements", 0), "lineas_cubiertas": s.get("covered_lines", 0),
                         "porcentaje": round(s.get("percent_covered", 0), 1)})
    ficheros.sort(key=lambda x: (x["ramas_cubiertas"] / x["ramas"] if x["ramas"] else 1, -x["ramas"]))
    return {"version_coverage": d.get("meta", {}).get("version"), "branch_coverage": d.get("meta", {}).get("branch_coverage"),
            "ramas": t.get("num_branches"), "ramas_cubiertas": t.get("covered_branches"),
            "ramas_parciales": t.get("num_partial_branches"), "ramas_sin_cubrir": t.get("missing_branches"),
            "lineas": t.get("num_statements"), "lineas_cubiertas": t.get("covered_lines"),
            "porcentaje_combinado": round(t.get("percent_covered", 0), 1),
            "porcentaje_ramas": round(100 * t["covered_branches"] / t["num_branches"], 1) if t.get("num_branches") else None,
            "ficheros": len(ficheros), "peores_por_ramas": ficheros[:25]}


def ejecutar(a, comprobar_servicios=True):
    salida = Path(a.salida).resolve()
    salida.mkdir(parents=True, exist_ok=True)
    a.entorno = str(Path(a.entorno).resolve()) if a.entorno else None
    a.ruta = [str(Path(r).resolve()) for r in a.ruta]
    a.carpeta_desechable = [str(Path(c).resolve()) for c in a.carpeta_desechable]
    py = str(Path(a.python).resolve()) if Path(a.python).exists() else a.python
    copia = Path(a.copia).resolve()
    cwd = (copia / a.cwd).resolve() if a.cwd else copia
    inf = {"herramienta": "linea_base.py", "version": VERSION, "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
           "orden_linea_base": " ".join(shlex.quote(x) for x in [Path(sys.executable).name, *sys.argv]),
           "python_proyecto": py, "copia": str(copia), "cwd": str(cwd), "semilla": a.semilla,
           "sin_medir": [], "hallazgos": [], "notas": []}
    t_inicio = time.time()

    def guardar():
        inf["segundos_total"] = round(time.time() - t_inicio, 1)
        (salida / "linea_base.json").write_text(json.dumps(inf, ensure_ascii=False, indent=1), encoding="utf-8")

    env_base = entorno_limpio(py, a.entorno, a.ruta)
    if (copia / ".git").exists():
        inf["commit"] = subprocess.run(["git", "-C", str(copia), "--no-optional-locks", "rev-parse", "HEAD"],
                                       capture_output=True, text=True).stdout.strip()
    elif a.commit:
        inf["commit"] = a.commit
    else:
        inf["commit"] = None
        inf["notas"].append("la copia no es un repositorio git y no se dio --commit: la línea base no dice de qué commit es")

    # 0. herramientas
    paquetes = ["pytest", "pytest-randomly", "pytest-cov", "coverage", "pytest-django", "pytest-asyncio", "anyio",
                "pytest-xdist"]
    inf["versiones"] = version_en(py, env_base, paquetes)
    faltan = [p for p in ("pytest", "pytest-randomly", "pytest-cov") if not inf["versiones"].get(p)]
    if faltan and a.instalar:
        orden = [py, "-m", "pip", "install", "-q", *faltan]
        print(f"instalando en el venv del proyecto: {' '.join(orden)}", flush=True)
        r = subprocess.run(orden, capture_output=True, text=True)
        inf["instalar"] = {"orden": " ".join(orden), "codigo": r.returncode, "final": (r.stdout + r.stderr)[-600:]}
        inf["versiones"] = version_en(py, env_base, paquetes)
        faltan = [p for p in ("pytest", "pytest-randomly", "pytest-cov") if not inf["versiones"].get(p)]
    if "pytest" in faltan:
        inf["error"] = "pytest no está en el venv del proyecto (usa --instalar o pruebas_proyecto.py --instalar)"
        guardar()
        print(inf["error"], file=sys.stderr)
        return 4
    for p in faltan:
        inf["sin_medir"].append(f"{p} no está instalado: " + ("pasada aleatoria" if p == "pytest-randomly" else
                                                             "cobertura de ramas") + " sin medir (usa --instalar)")

    # 1. servicios (primer filtro) y la configuración para la comprobación dentro de la sesión
    carpetas = [str(copia)] + a.carpeta_desechable          # la copia de las pruebas es de usar y tirar
    # dentro de las pruebas, en el bucle local SOLO los puertos declarados (y los que abra el propio proceso): un
    # redis-py, httpx o requests hacia otro puerto local se corta aunque una fixture cambie la URL
    puertos = sorted({int(re.split(r"[:=]", d.split("=")[0])[-1]) for d in a.desechable
                      if re.split(r"[:=]", d.split("=")[0])[-1].isdigit()} | set(a.puerto_local))
    env_base["CORTE_RED_PUERTOS_LOCALES"] = ",".join(map(str, puertos)) or "ninguno"
    inf["puertos_locales_permitidos"] = puertos
    plugins = ["-p", "corte_red", "-p", "resultados_pytest"]
    if comprobar_servicios:
        orden = [py, str(AQUI / "comprobar_servicios.py"), "--marco", a.marco, "--salida", str(salida / "servicios.json")]
        for opcion, valor in (("--ajustes", a.ajustes), ("--app", a.app), ("--config", a.config),
                              ("--entorno", a.entorno), ("--motor-produccion", a.motor_produccion)):
            if valor:
                orden += [opcion, valor]
        for d in a.desechable:
            orden += ["--desechable", d]
        for d in a.no_desechable:
            orden += ["--no-desechable", d]
        for c in carpetas:
            orden += ["--carpeta-desechable", c]
        for r_ in a.ruta:
            orden += ["--ruta", r_]
        print("1. servicios: " + " ".join(shlex.quote(x) for x in orden), flush=True)
        r = subprocess.run(orden, cwd=str(cwd), env=env_base, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300)
        print("\n".join("   " + l for l in r.stdout.splitlines() if l.strip()), flush=True)
        inf["servicios"] = {"orden": " ".join(orden), "codigo": r.returncode, "informe": str(salida / "servicios.json")}
        if r.returncode != 0:
            inf["error"] = (f"comprobar_servicios.py salió con {r.returncode}: no se corre ninguna prueba. "
                            + {1: "Algún servicio no es local y desechable, o el motor no es el de producción.",
                               3: "Algo quedó sin leer (¿--motor-produccion?).",
                               4: "Los ajustes no cargan: " + r.stderr[-400:]}.get(r.returncode, r.stderr[-400:]))
            guardar()
            print(inf["error"], file=sys.stderr)
            return 4
        env_base["SERVICIOS_PYTEST"] = json.dumps({
            "marco": a.marco, "ajustes": a.ajustes, "app": a.app, "config": a.config, "desechable": a.desechable,
            "no_desechable": a.no_desechable, "carpeta_desechable": carpetas, "motor_produccion": a.motor_produccion})
        plugins += ["-p", "servicios_pytest"]
    else:
        inf["servicios"] = {"codigo": None, "nota": "autoprueba: proyecto sintético sin servicios"}

    # 2. P2 y la configuración de pytest del proyecto
    extra = (shlex.split(a.extra) if a.extra else []) + list(a.arg)
    if any(x in ("--nomigrations", "--no-migrations") for x in extra):
        print("--extra/--arg pide --nomigrations: la línea base va con las migraciones (P2)", file=sys.stderr)
        return 2
    addopts = config_pytest(cwd) + (config_pytest(copia) if cwd != copia else [])
    inf["addopts_del_proyecto"] = addopts
    forzar = []
    if any(re.search(r"--no-?migrations", t) for t in addopts):
        if inf["versiones"].get("pytest-django"):
            forzar.append("--migrations")
            inf["hallazgos"].append("P2: la configuración de pytest del proyecto apaga las migraciones "
                                    "(--nomigrations); la línea base las fuerza con --migrations")
        else:
            inf["sin_medir"].append("P2: --nomigrations en la configuración, sin pytest-django para forzarlas")
    if any("--reuse-db" in t for t in addopts + extra) and inf["versiones"].get("pytest-django"):
        forzar.append("--create-db")
        inf["notas"].append("--reuse-db en la configuración: la línea base añade --create-db")
    desbloquear = []
    if any(re.search(r"-p\s*no:randomly", t) for t in addopts):
        desbloquear = ["-p", "randomly"]
        inf["notas"].append("la configuración de pytest del proyecto apaga pytest-randomly (-p no:randomly en "
                            "addopts): la pasada B lo vuelve a cargar con -p randomly")

    comunes = [*plugins, "-p", "no:cacheprovider", "--continue-on-collection-errors", "-o", "junit_family=xunit1"]
    cov = []
    if inf["versiones"].get("pytest-cov") and not a.sin_cobertura:
        cov = ([f"--cov={c}" for c in a.cov] or ["--cov"]) + ["--cov-branch", f"--cov-report=json:{salida / 'cobertura.json'}",
                                                              "--cov-report="]
    elif a.sin_cobertura:
        inf["sin_medir"].append("cobertura de ramas apagada con --sin-cobertura")
    pasadas = {
        "A": [py, "-m", "pytest", "-p", "no:randomly", *comunes, f"--junitxml={salida / 'A.xml'}", *cov, *forzar, *extra],
        "B": ([py, "-m", "pytest", *desbloquear, f"--randomly-seed={a.semilla}", *comunes,
               f"--junitxml={salida / 'B.xml'}", *forzar, *extra] if inf["versiones"].get("pytest-randomly") else None),
    }
    resultados = {}
    for nombre, orden in pasadas.items():
        if orden is None:
            continue
        for viejo in (salida / f"{nombre}.xml", salida / f"red_{nombre}.jsonl", salida / f"resultados_{nombre}.jsonl",
                      salida / f"servicios_sesion_{nombre}.json"):
            viejo.unlink(missing_ok=True)
        env = dict(env_base, CORTE_RED_REGISTRO=str(salida / f"red_{nombre}.jsonl"),
                   RESULTADOS_PYTEST=str(salida / f"resultados_{nombre}.jsonl"),
                   SERVICIOS_PYTEST_SALIDA=str(salida / f"servicios_sesion_{nombre}.json"),
                   COVERAGE_FILE=str(salida / f".coverage_{nombre}"))
        if a.permitidos:
            env["CORTE_RED_PERMITIDOS"] = a.permitidos
        tipo = "orden fijo" if nombre == "A" else f"orden aleatorio, semilla {a.semilla}"
        print(f"{'3' if nombre == 'A' else '4'}. pasada {nombre} ({tipo}): {' '.join(shlex.quote(x) for x in orden)}",
              flush=True)
        codigo, s = correr(orden, cwd, env, a.tope, salida / f"{nombre}.log")
        texto = (salida / f"{nombre}.log").read_text(encoding="utf-8", errors="replace")
        resumen = ([l for l in texto.splitlines() if re.search(r"(passed|failed|error|no tests ran)", l)] or [""])[-1]
        red = []
        if (salida / f"red_{nombre}.jsonl").exists():
            red = [json.loads(l) for l in (salida / f"red_{nombre}.jsonl").read_text(encoding="utf-8").splitlines() if l]
        recogida_texto = re.findall(r"^_+ ERROR collecting (\S+) _+$", texto, re.M)
        fila = {"orden": " ".join(shlex.quote(x) for x in orden), "codigo_pytest": codigo, "segundos": s,
                "agotado_el_tope": codigo is None, "resumen": resumen.strip("= "), "registro": str(salida / f"{nombre}.log"),
                "junit": str(salida / f"{nombre}.xml"), "red_bloqueada": len(red),
                "red_bloqueada_pruebas": sorted({b["prueba"] for b in red if b.get("prueba")})[:30]}
        print(f"   → {fila['resumen'] or '(sin resumen)'} · código {codigo} · {s} s · red bloqueada {len(red)}", flush=True)
        sesion = salida / f"servicios_sesion_{nombre}.json"
        if sesion.exists():
            datos = json.loads(sesion.read_text(encoding="utf-8"))
            abortos = [v for v in datos.values() if v.get("aborto")]
            fila["servicios_en_sesion"] = {k: v.get("codigo") for k, v in datos.items()}
            if abortos:
                inf[f"pasada_{nombre}"] = fila
                inf["error"] = (f"pasada {nombre}: servicios_pytest abortó la sesión ({abortos[0].get('momento')}): con "
                                "el conftest cargado, algún servicio no es de usar y tirar: "
                                + "; ".join(abortos[0].get("hallazgos", []) + abortos[0].get("sin_leer", [])
                                            + ([abortos[0]["error"]] if abortos[0].get("error") else [])))
                guardar()
                print(inf["error"], file=sys.stderr)
                return 4
        elif comprobar_servicios and codigo is not None:
            fila["error"] = "servicios_pytest no dejó su informe: la comprobación dentro de la sesión no corrió"
        if codigo is None:
            inf["sin_medir"].append(f"pasada {nombre}: tope de {a.tope:g} s agotado")
        elif codigo in (2, 3, 4) and not fila.get("error"):
            fila["error"] = {2: "interrumpida", 3: "error interno de pytest", 4: "uso incorrecto de pytest"}[codigo]
        elif codigo == 5:
            inf["sin_medir"].append(f"pasada {nombre}: pytest no recogió ninguna prueba")
        por_nodeid, sin_recoger = leer_resultados(salida / f"resultados_{nombre}.jsonl")
        if (salida / f"{nombre}.xml").exists():
            por_junit, fila["junit_totales"], sin_recoger_junit = leer_junit(salida / f"{nombre}.xml")
            if por_nodeid is None:                       # sin el plugin: lo que digan el JUnit y la salida
                sin_recoger = sorted(set(sin_recoger_junit) | set(recogida_texto))
            resultados[nombre] = por_nodeid if por_nodeid is not None else por_junit
            fila["ids"] = "nodeid" if por_nodeid is not None else "junit (clase::nombre)"
            fila["pruebas"] = len(resultados[nombre])
        elif codigo is not None and not fila.get("error"):
            fila["error"] = "pytest no dejó el informe JUnit"
        fila["sin_recoger"] = sin_recoger
        if sin_recoger:
            inf["sin_medir"].append(f"pasada {nombre}: {len(sin_recoger)} ficheros de pruebas no se pudieron recoger "
                                    f"(sus pruebas no cuentan): {', '.join(sin_recoger[:5])}")
        inf[f"pasada_{nombre}"] = fila
        guardar()
        if fila.get("error"):
            if nombre == "B" and desbloquear and codigo == 4:
                inf["sin_medir"].append("pasada aleatoria sin medir: el proyecto apaga pytest-randomly y no se pudo "
                                        "volver a cargar")
                break
            inf["error"] = f"pasada {nombre}: {fila['error']} (código {codigo}); mira {fila['registro']}"
            guardar()
            print(inf["error"], file=sys.stderr)
            return 4

    # 5. comparación
    if "A" in resultados and "B" in resultados:
        c = comparar(resultados["A"], resultados["B"])
        inf["comparacion"] = dict(c)
        if c["inestables"]:
            inf["hallazgos"].append(f"{len(c['inestables'])} pruebas INESTABLES (cambian entre el orden fijo y el "
                                    "aleatorio): no cuentan como verdes")
        if c["solo_en_A"] or c["solo_en_B"]:
            inf["sin_medir"].append(f"{len(c['solo_en_A'])} pruebas solo en A y {len(c['solo_en_B'])} solo en B: sin comparar")
        sin_terminar = sorted({k for n in ("A", "B") for k, v in resultados[n].items() if v == "sin terminar"})
        if sin_terminar:
            inf["sin_medir"].append(f"{len(sin_terminar)} pruebas sin terminar (cortadas por el tope o colgadas): "
                                    f"{', '.join(sin_terminar[:5])}")
        if c["fallan_en_las_dos"]:
            inf["hallazgos"].append(f"{len(c['fallan_en_las_dos'])} pruebas fallan en las dos pasadas (fallos de partida)")
        inf["notas"].append("con dos pasadas lo inestable solo se DETECTA si cambió esta vez; no se clasifica "
                            "(usa --repetir N)")
        sospechosas = sorted(set(c["inestables"]) | set(c["fallan_en_las_dos"]))
        if a.repetir and sospechosas and inf["pasada_A"].get("ids") == "nodeid":
            inf["repeticion"] = repetir(a, py, cwd, env_base, comunes, forzar, desbloquear, extra, salida,
                                        sospechosas, resultados, inf["sin_medir"])
    elif "A" in resultados:
        fallan = sorted(k for k, v in resultados["A"].items() if v in ("failed", "error"))
        inf["comparacion"] = {"solo_pasada_A": True, "fallan_en_A": fallan}
        if fallan:
            inf["hallazgos"].append(f"{len(fallan)} pruebas fallan en el orden fijo")
    # cobertura
    if (salida / "cobertura.json").exists() and cov:
        inf["cobertura"] = cobertura(salida / "cobertura.json")
        inf["cobertura"]["informe"] = str(salida / "cobertura.json")
        inf["cobertura"]["orden"] = inf["pasada_A"]["orden"]
        if not inf["cobertura"]["branch_coverage"]:
            inf["sin_medir"].append("coverage no midió ramas (branch_coverage falso)")
    elif cov:
        inf["sin_medir"].append("pytest-cov no dejó cobertura.json: cobertura de ramas sin medir")
    guardar()
    escribir_md(inf, salida)
    codigo = 3 if inf["sin_medir"] else (1 if inf["hallazgos"] else 0)
    inf["codigo"] = codigo
    guardar()
    print(f"\nLínea base en {salida / 'linea_base.json'} y linea_base.md")
    for h in inf["hallazgos"]:
        print(f"  HALLAZGO: {h}")
    for s in inf["sin_medir"]:
        print(f"  SIN MEDIR: {s}")
    print(f"Código de salida {codigo}")
    return codigo


def repetir(a, py, cwd, env_base, comunes, forzar, desbloquear, extra_original, salida, sospechosas, originales,
            sin_medir):
    """N veces cada sospechosa (las inestables y las que fallan en las dos pasadas):
      - SOLA en orden fijo;
      - con SU MÓDULO en orden fijo;
      - con su módulo en orden aleatorio (otra semilla cada vez).
    Clasifica: «intermitente» (cambia con el mismo orden y el mismo conjunto), «depende del orden» (cambia al barajar
    su módulo), «depende de su módulo» (sola da otra cosa que con su módulo, y el orden no la cambia), «depende de
    otras pruebas de la suite» (sola y con su módulo da lo mismo, distinto de una pasada completa), «falla siempre».
    Una ejecución que agota el tope va a «sin medir» y lo que quedó sin terminar no se clasifica."""
    nodeids = sospechosas[:20]
    if len(sospechosas) > 20:
        sin_medir.append(f"repetición: {len(sospechosas) - 20} sospechosas no se repitieron (tope de 20)")
    fuera, previo = [], None
    for x in extra_original:
        if x.startswith("-") or previo in ("-o", "-k", "-m", "-p", "--ds", "-c", "--rootdir", "--confcutdir"):
            fuera.append(x)
        previo = x
    modulos = sorted({n.split("::")[0] for n in nodeids})
    vistos = {n: {"sola": [], "modulo": [], "modulo_aleatorio": []} for n in nodeids}
    print(f"6. repetición: {len(nodeids)} sospechosas en {len(modulos)} módulos × {a.repetir}", flush=True)

    def una(etiqueta, base, objetivos, i):
        fich = salida / f"repetir_{etiqueta}_{i}.jsonl"
        fich.unlink(missing_ok=True)
        env = dict(env_base, RESULTADOS_PYTEST=str(fich), CORTE_RED_REGISTRO=str(salida / "red_repetir.jsonl"),
                   SERVICIOS_PYTEST_SALIDA=str(salida / f"servicios_sesion_repetir_{etiqueta}_{i}.json"))
        orden = [py, "-m", "pytest", *base, *comunes, *forzar, *fuera, *objetivos]
        codigo, _ = correr(orden, cwd, env, a.tope, salida / f"repetir_{etiqueta}_{i}.log", eco=False)
        if codigo is None:
            sin_medir.append(f"repetición {etiqueta} {i}: tope de {a.tope:g} s agotado ({', '.join(objetivos)[:120]})")
        res, _ = leer_resultados(fich)
        return res or {}

    for i in range(1, a.repetir + 1):
        for n in nodeids:
            vistos[n]["sola"].append(una(f"sola_{nodeids.index(n)}", ["-p", "no:randomly"], [n], i).get(n, "no corrió"))
        for k, mod in enumerate(modulos):
            fijo = una(f"modulo_{k}", ["-p", "no:randomly"], [mod], i)
            barajado = una(f"modulo_aleatorio_{k}", [*desbloquear, f"--randomly-seed={a.semilla + i}"], [mod], i)
            for n in nodeids:
                if n.split("::")[0] == mod:
                    vistos[n]["modulo"].append(fijo.get(n, "no corrió"))
                    vistos[n]["modulo_aleatorio"].append(barajado.get(n, "no corrió"))
                    vistos[n]["tamano_modulo"] = len(fijo) or len(barajado)
    clases = {}
    for n, v in vistos.items():
        sola, mod, alea = v["sola"], v["modulo"], v["modulo_aleatorio"]
        todos = sola + mod + alea
        if any(x in ("sin terminar", "no corrió") for x in todos):
            clase = "SIN MEDIR (alguna repetición no terminó)"
        elif len(set(sola)) > 1 or len(set(mod)) > 1 or (v.get("tamano_modulo") == 1 and len(set(alea)) > 1):
            # (en un módulo de una sola prueba, barajar no cambia nada: si varía, es intermitente)
            clase = "intermitente (cambia con el mismo orden y el mismo conjunto)"
        elif len(set(alea)) > 1 or (alea and mod and set(alea) != set(mod)):
            clase = "depende del orden (cambia al barajar su módulo)"
        elif sola and mod and sola[0] != mod[0]:
            clase = "depende de su módulo (sola da otra cosa)"
        elif set(todos) <= {"failed", "error"}:
            clase = "falla siempre"
        else:
            clase = "depende de otras pruebas de la suite (sola y con su módulo da siempre lo mismo)"
        clases[n] = {"clase": clase, "A": originales["A"].get(n), "B": originales["B"].get(n), "sola": sola,
                     "modulo": mod, "modulo_aleatorio": alea}
        print(f"   {n}: {clase} · sola {sola} · módulo {mod} · módulo barajado {alea}", flush=True)
    return {"veces": a.repetir, "pruebas": clases}


def escribir_md(inf, salida):
    c = inf.get("comparacion", {})
    cob = inf.get("cobertura") or {}
    l = ["# Línea base de las pruebas", "",
         f"- Fecha: {inf['fecha']} · commit: `{inf.get('commit')}` · semilla aleatoria: {inf['semilla']}",
         f"- Versiones: {json.dumps(inf.get('versiones'), ensure_ascii=False)} · linea_base.py {VERSION}",
         f"- Orden: `{inf['orden_linea_base']}`",
         f"- Servicios: código {inf.get('servicios', {}).get('codigo')} ({inf.get('servicios', {}).get('informe', '')})", ""]
    for n in ("A", "B"):
        p = inf.get(f"pasada_{n}")
        if p:
            l += [f"## Pasada {n} ({'orden fijo' if n == 'A' else 'orden aleatorio'})", "",
                  f"- `{p['orden']}`", f"- {p['resumen']} · código {p['codigo_pytest']} · {p['segundos']} s · "
                  f"{p.get('pruebas')} pruebas · red bloqueada {p['red_bloqueada']} · sin recoger "
                  f"{len(p.get('sin_recoger', []))}", ""]
    if c:
        l += ["## Comparación", "", f"- Pasan en las dos: {c.get('pasan_en_las_dos')}",
              f"- Saltadas en las dos: {c.get('saltadas_en_las_dos')}",
              f"- **Inestables:** {len(c.get('inestables', {}))} (con dos pasadas solo se detectan; ver «Repetición»)"]
        l += [f"  - `{k}`: A {v['A']}, B {v['B']}" for k, v in list(c.get("inestables", {}).items())[:50]]
        l += [f"- Fallan en las dos: {len(c.get('fallan_en_las_dos', []))}"]
        l += [f"  - `{k}`" for k in c.get("fallan_en_las_dos", [])[:50]]
        l += [f"- Sin comparar: {len(c.get('solo_en_A', []))} solo en A, {len(c.get('solo_en_B', []))} solo en B", ""]
    if inf.get("repeticion"):
        l += [f"## Repetición ({inf['repeticion']['veces']} veces, fijo y aleatorio)", ""]
        l += [f"- `{n}`: **{v['clase']}** · sola {v['sola']} · módulo {v['modulo']} · módulo barajado "
              f"{v['modulo_aleatorio']}" for n, v in inf["repeticion"]["pruebas"].items()]
        l.append("")
    if cob:
        l += ["## Cobertura de ramas", "", f"- Orden: la de la pasada A (`--cov-branch`) · coverage {cob.get('version_coverage')}",
              f"- Ramas: {cob.get('ramas_cubiertas')} de {cob.get('ramas')} ({cob.get('porcentaje_ramas')} %), "
              f"parciales {cob.get('ramas_parciales')} · líneas {cob.get('lineas_cubiertas')} de {cob.get('lineas')} · "
              f"combinado {cob.get('porcentaje_combinado')} %", "", "| Fichero | Ramas cubiertas | Parciales |", "|---|---|---|"]
        l += [f"| `{f['fichero']}` | {f['ramas_cubiertas']} / {f['ramas']} | {f['ramas_parciales']} |"
              for f in cob.get("peores_por_ramas", [])[:15]]
        l.append("")
    l += ["## Hallazgos y lo no medido", ""] + [f"- HALLAZGO: {h}" for h in inf["hallazgos"]] + \
         [f"- SIN MEDIR: {s}" for s in inf["sin_medir"]] + [f"- Nota: {n}" for n in inf["notas"]]
    (salida / "linea_base.md").write_text("\n".join(l) + "\n", encoding="utf-8")


def autoprueba(py):
    """Proyecto sintético en una carpeta temporal: lo que debe salir, sale."""
    with tempfile.TemporaryDirectory(prefix="linea_base_autoprueba_") as d:
        d = Path(d)
        (d / "mini").mkdir()
        (d / "mini" / "__init__.py").write_text("", encoding="utf-8")
        (d / "mini" / "estado.py").write_text("visto = set()\n", encoding="utf-8")
        (d / "mini" / "calculo.py").write_text(
            "def signo(x):\n    if x > 0:\n        return 1\n    elif x < 0:\n        return -1\n    return 0\n",
            encoding="utf-8")
        (d / "tests").mkdir()
        (d / "tests" / "test_estable.py").write_text(
            "import socket\nfrom mini.calculo import signo\n\n"
            "def test_estable():\n    assert signo(5) == 1\n\n"
            "def test_falla_siempre():\n    assert signo(5) == 2\n\n"
            "def test_red_cortada():\n    s = socket.socket()\n    try:\n        s.connect(('192.0.2.1', 80))\n"
            "        raise AssertionError('la red no está cortada')\n    except ConnectionRefusedError as e:\n"
            "        assert 'corte_red' in str(e)\n    finally:\n        s.close()\n", encoding="utf-8")
        # intermitente determinista: un contador en disco; falla en las ejecuciones impares (A falla, B pasa, y sola
        # en la repetición falla una vez y pasa otra: «intermitente»)
        (d / "tests" / "test_intermitente.py").write_text(
            "from pathlib import Path\n\ndef test_intermitente():\n"
            "    f = Path(__file__).resolve().parent.parent / 'contador.txt'\n"
            "    n = int(f.read_text()) + 1 if f.exists() else 1\n    f.write_text(str(n))\n"
            "    assert n % 2 == 0\n", encoding="utf-8")
        (d / "tests" / "test_no_se_recoge.py").write_text("import modulo_que_no_existe\n\ndef test_x():\n    pass\n",
                                                          encoding="utf-8")
        # 8 pares que dependen del orden, en 8 módulos: con orden aleatorio, que no se invierta ninguno tiene una
        # probabilidad de 1/256 (con la semilla fija 12345 es determinista); con orden fijo, todos pasan
        for k in range(8):
            (d / "tests" / f"test_orden_{k}.py").write_text(
                f"from mini import estado\n\ndef test_a_{k}():\n    estado.visto.add({k})\n\n"
                f"def test_b_{k}():\n    assert {k} in estado.visto\n", encoding="utf-8")
        (d / "pytest.ini").write_text("[pytest]\ntestpaths = tests\npythonpath = .\n", encoding="utf-8")
        ns = argparse.Namespace(python=py, copia=str(d), salida=str(d / "_resultado"), cwd=None, entorno=None, ruta=[],
                                marco=None, ajustes=None, app=None, config=None, motor_produccion=None, desechable=[],
                                no_desechable=[], carpeta_desechable=[], puerto_local=[], cov=["mini"], sin_cobertura=False,
                                semilla=12345, extra="", arg=[], tope=300, instalar=False, permitidos=None,
                                commit="autoprueba", repetir=2)
        codigo = ejecutar(ns, comprobar_servicios=False)
        inf = json.loads((d / "_resultado" / "linea_base.json").read_text(encoding="utf-8"))
        log_a = (d / "_resultado" / "A.log").read_text(encoding="utf-8")
    c = inf.get("comparacion", {})
    inest = c.get("inestables", {})
    cob = inf.get("cobertura") or {}
    rep = (inf.get("repeticion") or {}).get("pruebas", {})
    pruebas = [
        ("sale con código 3 (un fichero que no se recoge manda sobre lo demás)", codigo == 3),
        ("el fichero que no se recoge sale en «sin medir», no en «fallan en las dos»",
         any("test_no_se_recoge" in s for s in inf.get("sin_medir", []))
         and not any("test_no_se_recoge" in k for k in c.get("fallan_en_las_dos", []))),
        ("ve al menos una prueba que depende del orden como inestable", any("test_b_" in k for k in inest)),
        ("la estable no sale como inestable", not any("test_estable" in k for k in inest)),
        ("la que falla siempre sale en «fallan en las dos»", any("test_falla_siempre" in k for k in c.get("fallan_en_las_dos", []))),
        ("la red está cortada en las dos pasadas y lo cuenta",
         inf.get("pasada_A", {}).get("red_bloqueada", 0) >= 1 and inf.get("pasada_B", {}).get("red_bloqueada", 0) >= 1),
        ("mide ramas y ve las que faltan", bool(cob.get("branch_coverage")) and (cob.get("ramas_parciales") or 0) >= 1),
        ("ninguna prueba sin comparar", not c.get("solo_en_A") and not c.get("solo_en_B")),
        ("--repetir clasifica los pares de orden como «depende del orden»",
         bool(rep) and all(v["clase"].startswith("depende del orden") for k, v in rep.items() if "test_b_" in k)),
        ("--repetir repite también la que falla en las dos y la da por «falla siempre»",
         any(v["clase"] == "falla siempre" for k, v in rep.items() if "test_falla_siempre" in k)),
        ("--repetir clasifica la del contador como «intermitente»",
         any(v["clase"].startswith("intermitente") for k, v in rep.items() if "test_intermitente" in k)),
        ("el registro se escribe (A.log no vacío)", len(log_a) > 100),
    ]
    for nombre, ok in pruebas:
        print(f"  {'✓' if ok else '✗'} {nombre}")
    fallos = sum(1 for _, ok in pruebas if not ok)
    print("autoprueba de linea_base:", "BIEN" if not fallos else f"FALLA ({fallos})")
    return 0 if not fallos else 4


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--python")
    ap.add_argument("--copia")
    ap.add_argument("--salida")
    ap.add_argument("--cwd", help="subcarpeta de la copia desde la que corren las pruebas (p. ej. backend)")
    ap.add_argument("--marco", choices=["django", "flask", "fastapi"])
    ap.add_argument("--ajustes")
    ap.add_argument("--app")
    ap.add_argument("--config")
    ap.add_argument("--entorno")
    ap.add_argument("--ruta", action="append", default=[])
    ap.add_argument("--desechable", action="append", default=[])
    ap.add_argument("--no-desechable", action="append", default=[])
    ap.add_argument("--carpeta-desechable", action="append", default=[])
    ap.add_argument("--motor-produccion")
    ap.add_argument("--cov", action="append", default=[])
    ap.add_argument("--sin-cobertura", action="store_true")
    ap.add_argument("--semilla", type=int, default=20261201)
    ap.add_argument("--repetir", type=int, default=0,
                    help="repite N veces las inestables y las que fallan en las dos, sola y con su módulo")
    ap.add_argument("--puerto-local", type=int, action="append", default=[],
                    help="otro puerto del bucle local que las pruebas pueden usar (p. ej. un servidor de pruebas en "
                         "otro proceso); los de --desechable ya van")
    ap.add_argument("--extra", default="", help="argumentos para pytest, partidos como en un shell POSIX")
    ap.add_argument("--arg", action="append", default=[], help="un argumento para pytest, tal cual (repetible)")
    ap.add_argument("--tope", type=float, default=3600)
    ap.add_argument("--instalar", action="store_true")
    ap.add_argument("--permitidos", help="otros destinos locales para corte_red (CORTE_RED_PERMITIDOS)")
    ap.add_argument("--commit", help="si la copia no es un repositorio git: de qué commit sale")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args()
    if a.autoprueba:
        return autoprueba(a.python or sys.executable)
    if not (a.python and a.copia and a.salida and a.marco):
        ap.print_usage()
        print("faltan --python, --copia, --salida o --marco", file=sys.stderr)
        return 2
    if not Path(a.copia).is_dir():
        print(f"--copia no existe: {a.copia}", file=sys.stderr)
        return 2
    return ejecutar(a)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(4)
