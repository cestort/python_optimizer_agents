"""Las pruebas del proyecto, listas para los agentes: instala las dependencias `dev` en el entorno de prueba, hace una
copia del repositorio donde correrlas sin ensuciarlo, cuenta las pruebas y mide cuánto tardan.

Uso:
  pruebas_proyecto.py --repo <repositorio> --python <python del venv de prueba> --copia <carpeta nueva>
                      [--instalar] [--recoger] [--correr] [--xdist N] [--orden "pytest -x …"] [--tope 3600]
                      [--salida pruebas_proyecto.json]

--instalar  instala en ESE venv las dependencias dev del proyecto (las mismas que lista reconocer.py): [dependency-
            groups] (PEP 735), [project.optional-dependencies] dev/test, [tool.poetry.group.*], requirements-dev*.txt…
            Imprime la orden exacta. Nada fuera del venv.
--copia     `git archive HEAD` del repositorio (sin .git, sin lo ignorado) en una carpeta nueva: las pruebas escriben
            dentro del árbol (subidas, cachés, bases) y el repositorio es de solo lectura. La copia es del último commit;
            los agentes que cambian código corren las pruebas en SU copia.
--recoger   `pytest --collect-only -q`: cuántas pruebas hay (y cuántos errores de importación) en segundos.
--correr    las corre y mide; con --xdist N (y pytest-xdist instalado) en N procesos. Topes: --tope s en total.
            ANTES comprueba los servicios con comprobar_servicios.py (necesita --marco, --ajustes/--app/--config,
            --desechable y --motor-produccion) y corre con -p corte_red -p servicios_pytest (la red cortada y la
            comprobación repetida con el conftest cargado). Si no puede comprobar, o no sale 0: código 4 sin correr nada.
            Para la línea base (dos pasadas, inestables, ramas), linea_base.py.
--orden     otra orden en vez de pytest (p. ej. "python manage.py test --settings=…") para --recoger; con --correr no
            se admite (no puede cargar el corte de red): código 4.
--entorno   variables de las pruebas (líneas «export A=b»); --cwd: subcarpeta de la copia desde la que se corre.
Las pruebas corren con un entorno LIMPIO (sin las variables de entorno.sh: una DATABASE_URL o UPLOAD_FOLDER heredada
haría que escribieran en la base o los medios de la preparación), con PYTHONDONTWRITEBYTECODE=1.
Escribe pruebas_proyecto.json: orden exacta, duración, resultado (pasan, fallan, errores, saltadas), si se puede
usar xdist y la orden para repetirlo. Eso va a COMO_ARRANCAR.md.
Códigos de salida: 0 bien; 1 hay pruebas que fallan (en una copia limpia son los fallos de partida); 2 uso
incorrecto; 3 un paso agotó el tope o hubo errores de recogida, o la orden terminó con 0 sin un resumen que sepa leer
(no sé cuántas pasaron); 4 la instalación falló o la orden no dio resumen y salió con un código distinto de 0 y 1.
Resúmenes que lee: el de pytest («3 passed, 1 failed») y el de unittest y «manage.py test» de Django («Ran N tests»,
«OK», «FAILED (failures=N, errors=M)»). Sin resumen, una orden que sale con 1 cuenta como pruebas que fallan.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

for _f in (sys.stdout, sys.stderr):
    try:
        _f.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


# Códigos de salida (SKILL.md, «Códigos de salida»): 0 todo medido y sin hallazgos · 1 hallazgos o regresiones ·
# 2 uso incorrecto · 3 algo quedó sin medir (manda sobre el 1) · 4 se colgó, falló o el servidor no estaba listo.
def _salir(codigo, mensaje=None):
    if mensaje:
        print(mensaje, file=sys.stderr, flush=True)
    sys.exit(codigo)


def _error_inesperado(tipo, valor, traza):
    """Una traza sin capturar sale con 4 (falló), no con el 1 de Python, que un guion leería como «hay hallazgos». Un
    fichero o un módulo que no existen son de uso o de instalación: 2."""
    import os
    sys.__excepthook__(tipo, valor, traza)
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.flush()
        except Exception:  # noqa: BLE001
            pass
    os._exit(2 if issubclass(tipo, (FileNotFoundError, ModuleNotFoundError)) else 4)


sys.excepthook = _error_inesperado

ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                             epilog=__doc__.split("\n", 2)[2])
ap.add_argument("--repo", required=True)
ap.add_argument("--python", required=True)
ap.add_argument("--copia", required=True)
ap.add_argument("--instalar", action="store_true")
ap.add_argument("--recoger", action="store_true")
ap.add_argument("--correr", action="store_true")
ap.add_argument("--xdist", type=int, default=0)
ap.add_argument("--orden")
ap.add_argument("--extra", default="", help="argumentos extra para pytest (p. ej. \"-p no:randomly -q\")")
ap.add_argument("--tope", type=float, default=3600)
ap.add_argument("--salida", default="pruebas_proyecto.json")
ap.add_argument("--entorno", help="variables de prueba (líneas «export A=b») sobre el entorno limpio; compruébalas antes "
                                  "con comprobar_servicios.py")
ap.add_argument("--cwd", help="subcarpeta de la copia desde la que se corre (p. ej. backend)")
# --correr NO corre nada sin comprobar antes los servicios (igual que linea_base.py): hacen falta estos
ap.add_argument("--marco", choices=["django", "flask", "fastapi"])
ap.add_argument("--ajustes")
ap.add_argument("--app")
ap.add_argument("--config")
ap.add_argument("--desechable", action="append", default=[])
ap.add_argument("--no-desechable", action="append", default=[])
ap.add_argument("--carpeta-desechable", action="append", default=[])
ap.add_argument("--motor-produccion")
a = ap.parse_args()
_HECHO = {}          # lo que hizo ESTA pasada, para el código de salida
repo, copia, py = Path(a.repo).resolve(), Path(a.copia).resolve(), str(Path(a.python).resolve())
informe = json.loads(Path(a.salida).read_text(encoding="utf-8")) if Path(a.salida).exists() else {}


def guardar():
    Path(a.salida).write_text(json.dumps(informe, ensure_ascii=False, indent=1), encoding="utf-8")


def dependencias_dev():
    grupos = {}
    try:
        import tomllib
        pp = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8")) if (repo / "pyproject.toml").exists() else {}
    except Exception:  # noqa: BLE001
        pp = {}
    for g, deps in (pp.get("dependency-groups") or {}).items():
        if re.search(r"dev|test", g, re.I):
            grupos[f"pyproject [dependency-groups] {g}"] = [d for d in deps if isinstance(d, str)]
    for g, deps in ((pp.get("project") or {}).get("optional-dependencies") or {}).items():
        if re.search(r"dev|test", g, re.I):
            grupos[f"pyproject [project.optional-dependencies] {g}"] = deps
    poetry = (pp.get("tool") or {}).get("poetry") or {}
    for g, cfg in (poetry.get("group") or {}).items():
        if re.search(r"dev|test", g, re.I):
            grupos[f"pyproject [tool.poetry.group] {g}"] = [k if v == "*" else f"{k}{v if str(v)[0] in '<>=!~' else '==' + str(v).lstrip('^~')}"
                                                         for k, v in (cfg.get("dependencies") or {}).items()
                                                         if isinstance(v, str)]
    for patron in ("requirements-dev*.txt", "requirements_dev*.txt", "dev-requirements*.txt", "requirements-test*.txt",
                   "test-requirements*.txt", "development.txt", "requirements/dev*.txt", "requirements/test*.txt"):
        for f in repo.glob(patron):
            grupos[f.name] = [l.strip() for l in f.read_text(encoding="utf-8-sig").splitlines()
                              if l.strip() and not l.startswith(("#", "-r", "-c"))]
    return grupos


def entorno_limpio():
    claves = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE",
              "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
              "HOME", "LANG", "USER", "LOGNAME", "SHELL", "SERVICIOS_PYTEST", "SERVICIOS_PYTEST_SALIDA",
              "CORTE_RED_PUERTOS_LOCALES", "CONTENEDORES_PROTEGIDOS", "CONTENEDORES_PROTEGIDOS_FICHERO")
    env = {k: os.environ[k] for k in claves if k in os.environ}
    env["PATH"] = str(Path(py).parent) + os.pathsep + os.environ.get("PATH", "")
    if a.entorno:
        for linea in Path(a.entorno).read_text(encoding="utf-8-sig").splitlines():
            linea = linea.strip()
            if linea.startswith("export "):
                linea = linea[7:]
            if not linea or linea.startswith("#"):
                continue
            for k, v in re.findall(r"(\w+)=('[^']*'|\"[^\"]*\"|\S+)", linea):
                v = re.sub(r"\$\{(\w+):-([^}]*)\}", lambda m: env.get(m.group(1)) or m.group(2), v.strip("'\""))
                env[k] = v
    herr = str(Path(__file__).resolve().parent)             # corte_red, servicios_pytest
    env["PYTHONPATH"] = herr + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    return env


def _matar(p):
    if p.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        else:
            p.kill()


def correr(orden, cwd, tope, registro=None):
    """Ejecuta con entorno limpio; el tope lo vigila un temporizador (aunque la orden no escriba nada)."""
    import threading
    t0 = time.time()
    with (open(registro, "w", encoding="utf-8") if registro else open(os.devnull, "w")) as reg:
        p = subprocess.Popen(orden, cwd=str(cwd), env=entorno_limpio(), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        reloj = threading.Timer(tope, _matar, [p])
        reloj.start()
        lineas = []
        try:
            for linea in p.stdout:
                lineas.append(linea)
                reg.write(linea)
                reg.flush()
            p.wait()
        finally:
            reloj.cancel()
    agotado = time.time() - t0 >= tope
    return (None if agotado else p.returncode), "".join(lineas), round(time.time() - t0)


if a.instalar:
    grupos = dependencias_dev()
    paquetes = sorted({d for v in grupos.values() for d in v})
    informe["dependencias_dev"] = grupos
    if not paquetes:
        print("sin dependencias dev declaradas: nada que instalar (pytest, si hace falta, a mano y dilo)", flush=True)
    else:
        orden = [py, "-m", "pip", "install", "-q", *paquetes]
        informe["instalar_orden"] = " ".join(f'"{x}"' if " " in x else x for x in orden)
        print(f"instalando {len(paquetes)} dependencias dev en {py}:\n  {informe['instalar_orden']}", flush=True)
        codigo, texto, s = correr(orden, repo.parent, a.tope)
        informe["instalar"] = {"codigo": codigo, "segundos": s, "final": texto[-800:]}
        _HECHO["instalar"] = codigo
        print(f"  → código {codigo} en {s} s", flush=True)
        if codigo:
            print(texto[-1500:])
    guardar()

if not copia.exists():
    print(f"copia del repositorio (git archive HEAD) en {copia}…", flush=True)
    copia.mkdir(parents=True)
    # --repo puede ser una subcarpeta del repositorio (el backend de un monorepo): se archiva ese subárbol
    # (HEAD:<prefijo>) y se apunta el commit igual
    prefijo = subprocess.run(["git", "-C", str(repo), "--no-optional-locks", "rev-parse", "--show-prefix"],
                             capture_output=True, text=True).stdout.strip() if repo.is_dir() else ""
    en_git = (repo / ".git").exists() or subprocess.run(
        ["git", "-C", str(repo), "--no-optional-locks", "rev-parse", "--is-inside-work-tree"],
        capture_output=True, text=True).stdout.strip() == "true"
    if en_git:
        arbol = f"HEAD:{prefijo.rstrip('/')}" if prefijo else "HEAD"
        # desde la raíz del repositorio: lanzado desde la subcarpeta, git archive filtra además por ella y sale vacío
        raiz_git = subprocess.run(["git", "-C", str(repo), "--no-optional-locks", "rev-parse", "--show-toplevel"],
                                  capture_output=True, text=True).stdout.strip() or str(repo)
        tar = subprocess.run(["git", "-C", raiz_git, "--no-optional-locks", "archive", "--format=tar", arbol],
                             capture_output=True, check=True).stdout
        import io
        import tarfile
        with tarfile.open(fileobj=io.BytesIO(tar)) as t:
            t.extractall(copia, filter="data") if sys.version_info >= (3, 12) else t.extractall(copia)  # noqa: S202
        informe["copia"] = {"ruta": str(copia), "arbol": arbol, "commit": subprocess.run(
            ["git", "-C", str(repo), "--no-optional-locks", "rev-parse", "HEAD"],
            capture_output=True, text=True).stdout.strip()}
    else:
        shutil.copytree(repo, copia, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".git", "venv", ".venv", "node_modules", "__pycache__"))
        informe["copia"] = {"ruta": str(copia), "commit": None}
    if not any(copia.iterdir()):
        _salir(4, f"la copia {copia} quedó vacía: revisa --repo")
    guardar()

base = a.orden.split() if a.orden else [py, "-m", "pytest"]
if a.recoger:
    codigo, texto, s = correr(base + ["--collect-only", "-q", "-p", "no:randomly", "-p", "no:cacheprovider"]
                              + ([] if a.orden else ["-p", "corte_red"]),
                              copia / (a.cwd or ""), a.tope)
    m = re.search(r"(\d+) tests? collected|^(\d+) tests? collected", texto, re.M) or \
        re.search(r"^(\d+)\s+tests? collected", texto, re.M)
    n = int(next(g for g in m.groups() if g)) if m else len(re.findall(r"::", texto))
    errores = len(re.findall(r"^ERROR ", texto, re.M))
    informe["recoger"] = {"pruebas": n, "errores_de_recogida": errores, "segundos": s, "codigo": codigo}
    _HECHO["recoger"] = None if codigo is None else errores
    if codigo is not None and (codigo not in (0, 1, 5) or (n == 0 and not errores)):
        # antes: un conftest que no importa (ajustes sin variables) daba «0 pruebas, 0 errores» y código 0
        informe["recoger"]["fallo"] = texto[-1500:]
        _HECHO["recoger_fallo"] = codigo
        print(f"la recogida no dio pruebas (código {codigo}); final de la salida:\n{texto[-1500:]}", flush=True)
    print(f"{n} pruebas recogidas en {s} s; errores de recogida: {errores}", flush=True)
    if errores:
        print("\n".join(l for l in texto.splitlines() if l.startswith("ERROR "))[:2000])
    guardar()

if a.correr:
    # 1) nada se corre sin comprobar los servicios ni sin cortar la red (como linea_base.py)
    if a.orden:
        _salir(4, "--correr con --orden (otra orden que pytest) no puede cargar corte_red ni servicios_pytest: no se "
                  "corre. Usa pytest (pytest-django para Django) o linea_base.py.")
    if not a.marco or not a.motor_produccion:
        _salir(4, "--correr necesita --marco (y --ajustes/--app/--config) y --motor-produccion para comprobar los "
                  "servicios antes de correr nada: sin eso no se corre ninguna prueba.")
    herr = Path(__file__).resolve().parent
    carpetas = [str(copia)] + [str(Path(c).resolve()) for c in a.carpeta_desechable]
    serv = [py, str(herr / "comprobar_servicios.py"), "--marco", a.marco, "--motor-produccion", a.motor_produccion,
            "--salida", str(Path(a.salida).resolve().with_name("servicios.json"))]
    for opcion, valor in (("--ajustes", a.ajustes), ("--app", a.app), ("--config", a.config),
                          ("--entorno", str(Path(a.entorno).resolve()) if a.entorno else None)):
        if valor:
            serv += [opcion, valor]
    for d in a.desechable:
        serv += ["--desechable", d]
    for d in a.no_desechable:
        serv += ["--no-desechable", d]
    for c in carpetas:
        serv += ["--carpeta-desechable", c]
    print("servicios: " + " ".join(serv), flush=True)
    rs = subprocess.run(serv, cwd=str(copia / (a.cwd or "")), env=entorno_limpio(), capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=300)
    print(rs.stdout, flush=True)
    informe["servicios"] = {"orden": " ".join(serv), "codigo": rs.returncode}
    guardar()
    if rs.returncode != 0:
        _salir(4, f"comprobar_servicios.py salió con {rs.returncode}: no se corre ninguna prueba.\n{rs.stderr[-600:]}")
    os.environ["SERVICIOS_PYTEST"] = json.dumps({
        "marco": a.marco, "ajustes": a.ajustes, "app": a.app, "config": a.config, "desechable": a.desechable,
        "no_desechable": a.no_desechable, "carpeta_desechable": carpetas, "motor_produccion": a.motor_produccion})
    os.environ["SERVICIOS_PYTEST_SALIDA"] = str(Path(a.salida).resolve().with_name("servicios_sesion.json"))
    # en el bucle local, solo los puertos declarados desechables (corte_red)
    os.environ["CORTE_RED_PUERTOS_LOCALES"] = ",".join(sorted(
        {d.split("=")[0].rsplit(":", 1)[-1] for d in a.desechable if d.split("=")[0].rsplit(":", 1)[-1].isdigit()}))         or "ninguno"
    tiene_xdist = subprocess.run([py, "-c", "import xdist"], capture_output=True).returncode == 0
    orden = list(base) + ["-p", "corte_red", "-p", "servicios_pytest"] + a.extra.split()
    if a.xdist and not a.orden:
        if tiene_xdist:
            orden += ["-n", str(a.xdist)]
        else:
            print("pytest-xdist no está instalado: se corre en un solo proceso", flush=True)
    if not a.orden:
        orden += ["-p", "no:cacheprovider"]
    registro = Path(a.salida).resolve().with_suffix(".log")
    print(f"corriendo: {' '.join(orden)}  (en {copia}; registro {registro}; tope {a.tope:g} s)", flush=True)
    codigo, texto, s = correr(orden, copia / (a.cwd or ""), a.tope, registro)
    final = [l for l in texto.splitlines() if re.search(r"(passed|failed|error|skipped|no tests ran|OK|FAILED)", l)][-1:] or [""]
    cuenta = {k: int(v) for v, k in re.findall(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|warnings?)", final[0])}
    reconocido = bool(cuenta)
    if not cuenta:
        # el resumen de unittest y de «manage.py test» de Django: «Ran N tests in …» y luego «OK», «OK (skipped=1)» o
        # «FAILED (failures=N, errors=M)». Sin esto, una orden así contaba 0 fallos aunque fallaran pruebas
        ut = list(re.finditer(r"^(OK|FAILED)(?: \(([^)]*)\))?\s*$", texto, re.M))
        if ut:
            ult = ut[-1]
            n = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", ult.group(2) or "")}
            cuenta = {"failed": n.get("failures", 0), "errors": n.get("errors", 0)}
            for k_ut, k in (("skipped", "skipped"), ("expected_failures", "xfailed"), ("unexpected_successes", "xpassed")):
                if n.get(k_ut):
                    cuenta[k] = n[k_ut]
            corridas = re.findall(r"^Ran (\d+) tests? in", texto, re.M)
            if corridas:
                cuenta["passed"] = max(0, int(corridas[-1]) - sum(n.values()))
            final = [ult.group(0).strip()]
            reconocido = True
    informe["correr"] = {"orden": " ".join(orden), "en": str(copia), "segundos": s, "minutos": round(s / 60, 1),
                         "codigo": codigo, "agotado_el_tope": codigo is None, "resumen": final[0].strip("= "),
                         "cuenta": cuenta, "xdist": (f"-n {a.xdist}" if a.xdist and tiene_xdist else "no"),
                         "registro": str(registro)}
    _HECHO["correr"] = None if codigo is None else (cuenta.get("failed", 0) + cuenta.get("error", 0)
                                                    + cuenta.get("errors", 0), codigo, reconocido)
    print(f"→ {final[0].strip('= ')} en {round(s / 60, 1)} min (código {codigo})"
          + (" · TOPE AGOTADO: el resultado está incompleto" if codigo is None else ""), flush=True)
    guardar()

# código de salida: 4 si la instalación falló o la orden de las pruebas no dio resumen; 3 si un paso agotó el tope o
# la recogida tuvo errores (pruebas sin recoger); 1 si hay pruebas que fallan; 0 si no
if _HECHO.get("recoger_fallo") is not None and "recoger_fallo" in _HECHO:
    print("Código de salida 4: la recogida de pruebas falló (no es «0 pruebas»): mira el final de la salida.", flush=True)
    sys.exit(4)
if _HECHO.get("instalar") or ("correr" in _HECHO and _HECHO["correr"] and not _HECHO["correr"][0]
                              and _HECHO["correr"][1] not in (0, 1)):
    sys.exit(4)
if None in _HECHO.values() or _HECHO.get("recoger"):
    print("Código de salida 3: un paso agotó el tope o hubo errores de recogida: el resultado está incompleto.", flush=True)
    sys.exit(3)
if _HECHO.get("correr") and not _HECHO["correr"][2]:
    # sin un resumen que sepa leer (ni de pytest ni de unittest/Django), manda el código de la orden
    if _HECHO["correr"][1] == 0:
        print("Código de salida 3: la orden terminó con 0, pero no dio un resumen que sepa leer (pytest, unittest o "
              "Django): no sé cuántas pruebas pasaron.", flush=True)
        sys.exit(3)
    print("Código de salida 1: la orden salió con 1 y no dio un resumen que sepa leer: hay pruebas que fallan, sin "
          "saber cuántas.", flush=True)
    sys.exit(1)
if _HECHO.get("correr") and not _HECHO["correr"][0] and _HECHO["correr"][1] not in (0, None):
    # el resumen leído dice 0 fallos pero la orden salió con error (un «OK» suelto antes de caerse, o un «FAILED»
    # seguido de un «OK»): manda el código de la orden, nunca «todo bien»
    print(f"Código de salida 1: la orden salió con {_HECHO['correr'][1]} aunque el resumen leído no cuenta fallos: "
          "trátalo como pruebas que fallan y mira el registro.", flush=True)
    sys.exit(1)
sys.exit(1 if _HECHO.get("correr") and _HECHO["correr"][0] else 0)
