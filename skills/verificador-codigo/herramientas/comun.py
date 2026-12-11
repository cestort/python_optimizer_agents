"""Piezas comunes de las herramientas del verificador de código (solo biblioteca estándar).

No se ejecuta solo. Lo importan las demás herramientas de esta carpeta (Python sin -I añade la carpeta del guion a
sys.path).

Códigos de salida, iguales en todas las herramientas (README, «Códigos de salida»):
  0 todo medido, sin hallazgos · 1 hallazgos o diferencias · 2 uso incorrecto ·
  3 algo quedó sin medir (manda sobre el 1) · 4 algo se colgó, falló o el entorno no estaba listo.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BIEN, HALLAZGOS, USO, SIN_MEDIR, FALLO = 0, 1, 2, 3, 4
HERRAMIENTAS = Path(__file__).resolve().parent


def preparar_consola():
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.excepthook = _error_inesperado


def _error_inesperado(tipo, valor, traza):
    if tipo.__name__ == "ErrorUso":          # argumento rechazado: uso incorrecto (2), sin traza
        print(f"USO INCORRECTO: {valor}", file=sys.stderr, flush=True)
        os._exit(USO)
    """Una traza sin capturar sale con 4 (falló), no con el 1 de Python, que un guion leería como «hay hallazgos».
    Un fichero o un módulo que no existen son de uso o de instalación: 2."""
    sys.__excepthook__(tipo, valor, traza)
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.flush()
        except Exception:  # noqa: BLE001
            pass
    os._exit(USO if issubclass(tipo, (FileNotFoundError, ModuleNotFoundError)) else FALLO)


def salir(codigo: int, mensaje: str | None = None):
    if mensaje:
        print(mensaje, file=sys.stderr, flush=True)
    sys.exit(codigo)


def combinar(*codigos: int) -> int:
    """El peor de varios códigos. 4 manda sobre todo; 3 manda sobre 1 («no medido» no cuenta como hallazgo
    resuelto ni como bien); 2 es de uso y solo sale si no hay nada peor que decir."""
    orden = {FALLO: 5, SIN_MEDIR: 4, HALLAZGOS: 3, USO: 2, BIEN: 0}
    return max(codigos or (BIEN,), key=lambda c: orden.get(c, 5))


def ahora_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(sep=" ", timespec="seconds")


def escribir_json(ruta: str | Path, datos) -> None:
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    Path(ruta).write_text(json.dumps(datos, ensure_ascii=False, indent=1, sort_keys=False), encoding="utf-8")


# ---------------------------------------------------------------------------------------------- autoprueba

def autoprueba(casos) -> None:
    """Ejecuta los casos de la autoprueba y sale. Cada caso es (nombre, funcion) y la función devuelve True si el
    instrumento hizo lo que debía: hay casos que deben pasar y casos que deben fallar. Si uno no cumple, la
    medición no vale: código 4."""
    fallos = 0
    entorno_previo = os.environ.get("VERIFICADOR_RESULTADOS")
    try:
        for nombre, funcion in casos:
            try:
                ok = bool(funcion())
                detalle = ""
            except Exception as e:  # noqa: BLE001
                ok, detalle = False, f" ({type(e).__name__}: {e})"
            fallos += not ok
            print(f"  {'OK   ' if ok else 'FALLA'} {nombre}{detalle}", flush=True)
        print(f"autoprueba: {len(casos) - fallos} de {len(casos)} casos como se esperaba", flush=True)
    finally:
        limpiar_temporales()                 # también si un caso revienta: nada de carpetas verif_* sueltas
        if entorno_previo is None:
            os.environ.pop("VERIFICADOR_RESULTADOS", None)
    sys.exit(BIEN if not fallos else FALLO)


_TEMPORALES: list[Path] = []


def borrar_arbol(ruta: str | Path) -> None:
    """Borra una carpeta del verificador, también con ficheros de solo lectura (los objetos de git en Windows)."""
    import stat

    def quitar_solo_lectura(funcion, camino, _info):
        try:
            os.chmod(camino, stat.S_IWRITE)
            funcion(camino)
        except OSError:
            pass
    if Path(ruta).exists():
        shutil.rmtree(ruta, onerror=quitar_solo_lectura)


def limpiar_temporales() -> None:
    while _TEMPORALES:
        borrar_arbol(_TEMPORALES.pop())


# ---------------------------------------------------------------------------------------------- argumentos
# Defensa en profundidad: las herramientas se protegen solas de los argumentos peligrosos, haya gancho o no
# (la sesión principal no tiene gancho). Pasó en la verificación independiente: `suite.py … -- --basetemp=<proyecto>`
# vació una carpeta del proyecto, `--junitxml=<proyecto>/x` escribió en él y `--python x.bat` ejecutó un programa.

class ErrorUso(Exception):
    pass


# opciones de pytest que se reenvían: nombre → cuántos valores llevan
OPCIONES_PYTEST = {"-k": 1, "-m": 1, "-p": 1, "--timeout": 1, "-x": 0, "-q": 0, "-v": 0, "-vv": 0,
                   "--exitfirst": 0, "--quiet": 0, "--verbose": 0}
PLUGINS_PYTEST = {"no:randomly", "no:cacheprovider", "no:warnings", "no:xdist", "no:cov", "no:doctest",
                  "no:hypothesispytest", "no:sugar", "no:asyncio", "no:anyio", "no:django", "no:flask"}


def validar_args_pytest(args: list[str]) -> list[str]:
    """Deja pasar solo -k, -m, -p (de PLUGINS_PYTEST), --timeout, -x, -q, -v y rutas o nodeid RELATIVOS sin «..».
    Fuera --basetemp, --junitxml, -o, -c, --rootdir, --confcutdir, --cov-report, --log-file y todo lo demás."""
    i, salida = 0, []
    while i < len(args):
        a = args[i]
        if a.startswith("-"):
            nombre, igual, valor = a.partition("=")
            if nombre not in OPCIONES_PYTEST:
                raise ErrorUso(f"opción de pytest no permitida: {a!r} (solo {', '.join(sorted(OPCIONES_PYTEST))})")
            n = OPCIONES_PYTEST[nombre]
            if n == 0 and igual:
                raise ErrorUso(f"{nombre} no lleva valor")
            if n == 1 and not igual:
                if i + 1 >= len(args):
                    raise ErrorUso(f"{nombre} necesita un valor")
                i += 1
                valor = args[i]
            if nombre == "-p" and valor not in PLUGINS_PYTEST:
                raise ErrorUso(f"-p {valor}: plugin no permitido (solo {', '.join(sorted(PLUGINS_PYTEST))})")
            if nombre == "--timeout" and not valor.isdigit():
                raise ErrorUso("--timeout necesita segundos enteros")
            salida += [nombre, valor] if n == 1 else [nombre]
        else:
            ruta = a.split("::", 1)[0]
            if (Path(ruta).is_absolute() or re.match(r"^[A-Za-z]:", ruta) or ruta.startswith(("/", "\\", "~"))
                    or ".." in Path(ruta.replace("\\", "/")).parts):
                raise ErrorUso(f"ruta de pruebas {a!r}: tiene que ser relativa al árbol y sin «..»")
            salida.append(a)
        i += 1
    return salida


def _bajo(p: Path, raiz: Path) -> bool:
    try:
        return os.path.normcase(str(p)) == os.path.normcase(str(raiz)) or p.is_relative_to(raiz) or \
            os.path.normcase(str(p)).startswith(os.path.normcase(str(raiz)) + os.sep)
    except ValueError:
        return False


def es_ruta_de_resultados(ruta: str | Path) -> bool:
    """¿Cae `ruta` (resuelta con realpath) en VERIFICADOR_RESULTADOS o en una carpeta `verif*` de la temporal?"""
    p = Path(os.path.realpath(ruta))
    for r in raices_escritura():
        if _bajo(p, Path(os.path.realpath(r))):
            return True
    tmp = Path(os.path.realpath(tempfile.gettempdir()))
    try:
        rel = p.relative_to(tmp)
    except ValueError:
        return False
    return bool(rel.parts) and rel.parts[0].lower().startswith("verif")


def validar_salida(ruta: str | Path, opcion: str) -> Path:
    if not es_ruta_de_resultados(ruta):
        raise ErrorUso(f"{opcion} {ruta}: las herramientas solo escriben en la carpeta de resultados "
                       f"(VERIFICADOR_RESULTADOS={os.environ.get('VERIFICADOR_RESULTADOS', '(sin definir)')}) o en "
                       f"{tempfile.gettempdir()}{os.sep}verif*")
    return Path(ruta)


def pythons_declarados() -> list[Path]:
    r = [Path(sys.executable)]
    r += [Path(x) for x in os.environ.get("VERIFICADOR_PYTHON", "").split(os.pathsep) if x.strip()]
    return r


def validar_python(ruta: str) -> str:
    """Solo un intérprete de un venv declarado: el del verificador o uno de VERIFICADOR_PYTHON. Nunca un .bat, un
    .cmd ni un ejecutable cualquiera."""
    p = Path(os.path.realpath(ruta))
    if not re.fullmatch(r"python(3(\.\d+)?)?(\.exe)?", p.name, re.I):
        raise ErrorUso(f"--python {ruta}: no es un intérprete de Python")
    if not any((d / "pyvenv.cfg").is_file() for d in (p.parent, p.parent.parent)):
        raise ErrorUso(f"--python {ruta}: no está dentro de un venv (falta pyvenv.cfg)")
    declarados = {os.path.normcase(os.path.realpath(x)) for x in pythons_declarados()}
    if os.path.normcase(str(p)) not in declarados:
        raise ErrorUso(f"--python {ruta}: no está declarado; decláralo al empezar en VERIFICADOR_PYTHON")
    return str(p)


# --------------------------------------------------------------------------------------- lo que se EJECUTA
# Regla: NADA QUE EL AGENTE PUEDA ESCRIBIR PUEDE EJECUTARSE. El agente escribe (Write/Edit) en la carpeta de
# resultados y en <temporal>/verif*; por eso un plugin, una herramienta o un --lib solo valen si están en una carpeta
# DECLARADA al empezar (VERIFICADOR_PLUGIN_DIRS u ORO_PLUGIN_DIR, que el agente no puede cambiar, o la skill hermana
# red-de-pruebas/herramientas) y FUERA de esas carpetas. Pasó en la segunda verificación: con un oro_plugin.py
# escrito en la carpeta de resultados, `--plugin-dir <res>` ejecutaba lo que quisiera (4 escapes reales).

def dirs_ejecutables_declarados() -> list[Path]:
    r = [Path(x) for x in os.environ.get("VERIFICADOR_PLUGIN_DIRS", "").split(os.pathsep) if x.strip()]
    if os.environ.get("ORO_PLUGIN_DIR"):
        r.append(Path(os.environ["ORO_PLUGIN_DIR"]))
    r.append(HERRAMIENTAS.parents[1] / "red-de-pruebas" / "herramientas")
    return [Path(os.path.realpath(x)) for x in r]


def _huellas_conocidas() -> dict:
    """VERIFICADOR_PLUGIN_HUELLAS: un JSON {nombre_de_fichero: sha256} (o un prefijo). Si está declarado, cada fichero
    que se ejecute de la red de pruebas tiene que casar."""
    f = os.environ.get("VERIFICADOR_PLUGIN_HUELLAS")
    if not f:
        return {}
    try:
        return json.loads(Path(f).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as e:
        raise ErrorUso(f"VERIFICADOR_PLUGIN_HUELLAS ilegible: {e}")


def validar_ejecutable(ruta: str | Path, opcion: str, fichero: str | None = None) -> Path:
    """Una carpeta (o un fichero) cuyo código se va a ejecutar: tiene que estar en una carpeta declarada y fuera de
    donde escribe el agente; con huellas declaradas, el sha256 del fichero tiene que casar."""
    import hashlib
    p = Path(os.path.realpath(ruta))
    if es_ruta_de_resultados(p):
        raise ErrorUso(f"{opcion} {ruta}: está donde el agente puede escribir (resultados o temporal verif*): "
                       "nada que el agente pueda escribir puede ejecutarse")
    carpeta = p if p.is_dir() else p.parent
    if not any(_bajo(carpeta, d) for d in dirs_ejecutables_declarados()):
        raise ErrorUso(f"{opcion} {ruta}: no está en una carpeta de herramientas declarada al empezar "
                       f"(VERIFICADOR_PLUGIN_DIRS / ORO_PLUGIN_DIR: {[str(d) for d in dirs_ejecutables_declarados()]})")
    huellas = _huellas_conocidas()
    objetivo = p if p.is_file() else (p / fichero if fichero else None)
    if huellas and objetivo is not None:
        esperado = huellas.get(objetivo.name)
        real = hashlib.sha256(objetivo.read_bytes()).hexdigest() if objetivo.is_file() else ""
        if not esperado or not real.startswith(str(esperado)):
            raise ErrorUso(f"{opcion}: {objetivo.name} no casa con su huella conocida")
    return p


def validar_argv(argv: list[str], salidas=("--salida", "--destino", "--tmp")) -> None:
    """Comprueba las opciones comunes de una herramienta: rutas de salida, --python, lo que se ejecuta (--plugin,
    --plugin-dir, --herramienta) y lo que va tras «--»."""
    corte = argv.index("--") if "--" in argv else len(argv)
    propios = argv[:corte]
    for i, a in enumerate(propios):
        nombre, igual, valor = a.partition("=")
        if nombre in ("--plugin-dir", "--herramienta", "--plugin"):
            valor = valor if igual else (propios[i + 1] if i + 1 < len(propios) else "")
            if not valor:
                raise ErrorUso(f"{nombre} necesita un valor")
            if nombre == "--plugin":
                if valor != "oro_plugin":
                    raise ErrorUso("--plugin solo puede ser oro_plugin")
            elif nombre == "--herramienta":
                if Path(valor).name != "instantaneas.py":
                    raise ErrorUso("--herramienta solo puede ser instantaneas.py de la red de pruebas")
                validar_ejecutable(valor, nombre)
            else:
                validar_ejecutable(valor, nombre, "oro_plugin.py")
        if nombre in salidas or nombre == "--python":
            if not igual:
                valor = propios[i + 1] if i + 1 < len(propios) else ""
            if not valor:
                raise ErrorUso(f"{nombre} necesita un valor")
            if igual:
                raise ErrorUso(f"usa «{nombre} VALOR» (separado), no «{a}»")
            if nombre == "--python":
                validar_python(valor)
            else:
                validar_salida(valor, nombre)
    if corte < len(argv):
        validar_args_pytest(argv[corte + 1:])


def carpeta_temporal(prefijo: str) -> Path:
    """Carpeta temporal `verif_<prefijo>_…`; la autoprueba la borra al terminar (también si falla)."""
    p = Path(tempfile.mkdtemp(prefix=f"verif_{prefijo}_"))
    _TEMPORALES.append(p)
    return p


# ---------------------------------------------------------------------------------------------- ejecutar

def _matar_arbol(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=30)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


def ejecutar(orden: list[str], cwd: str | Path | None = None, env: dict | None = None, tope: float = 1800,
             registro: str | Path | None = None, aviso: str = "") -> dict:
    """Ejecuta una orden con tope de tiempo y sin depender de fork. Devuelve código, salida, si agotó el tiempo y
    lo que tardó. Al agotarse el tiempo cierra el árbol de procesos entero (en Windows, taskkill /T)."""
    t0 = time.monotonic()
    if aviso:
        print(f"[{time.strftime('%H:%M:%S')}] {aviso}", flush=True)
    opciones = {}
    if os.name != "nt":
        opciones["start_new_session"] = True
    else:
        opciones["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen(orden, cwd=str(cwd) if cwd else None, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **opciones)
    agotado = False
    try:
        salida, _ = proc.communicate(timeout=tope)
    except subprocess.TimeoutExpired:
        agotado = True
        _matar_arbol(proc)
        try:
            salida, _ = proc.communicate(timeout=30)
        except Exception:  # noqa: BLE001
            salida = b""
    texto = (salida or b"").decode("utf-8", errors="replace")
    if registro:
        Path(registro).parent.mkdir(parents=True, exist_ok=True)
        Path(registro).write_text(f"$ {' '.join(map(str, orden))}\n(cwd {cwd})\n\n{texto}", encoding="utf-8")
    return {"codigo": proc.returncode, "salida": texto, "agotado": agotado,
            "segundos": round(time.monotonic() - t0, 1), "orden": [str(x) for x in orden]}


def entorno_aislado(resultados: Path, extra_pythonpath: list[str] | None = None, base: dict | None = None) -> dict:
    """Variables para que la ejecución de pruebas no escriba en el proyecto: sin .pyc, cobertura, hypothesis y
    temporales en la carpeta del verificador. La caché de pytest se quita con -p no:cacheprovider en la orden."""
    env = dict(base if base is not None else os.environ)
    resultados.mkdir(parents=True, exist_ok=True)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["COVERAGE_FILE"] = str(resultados / ".coverage")
    env["HYPOTHESIS_STORAGE_DIRECTORY"] = str(resultados / ".hypothesis")
    # PYTHON* heredadas de la sesión (PYTHONPATH, PYTHONSTARTUP, PYTHONHOME…) no entran: solo lo nuestro
    for k in list(env):
        if k.upper().startswith("PYTHON") and k.upper() not in ("PYTHONDONTWRITEBYTECODE", "PYTHONIOENCODING",
                                                               "PYTHONUTF8"):
            del env[k]
    env["PYTHONPATH"] = os.pathsep.join([str(HERRAMIENTAS)] + list(extra_pythonpath or []))
    return env


def paquetes_instalados(python: str, nombres: list[str]) -> dict:
    """Versión de cada paquete en el intérprete dado (None si no está)."""
    codigo = ("import json,sys\nfrom importlib import metadata as m\nr={}\nfor n in sys.argv[1:]:\n"
              "    try: r[n]=m.version(n)\n    except Exception: r[n]=None\nprint(json.dumps(r))")
    r = subprocess.run([python, "-c", codigo, *nombres], capture_output=True, text=True, timeout=120)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        return {n: None for n in nombres}


# ---------------------------------------------------------------------------------------------- árboles

IGNORAR_COPIA = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".hypothesis", "node_modules",
                 "venv", ".venv", ".tox", ".coverage", "htmlcov"}


def copiar_arbol(origen: str | Path, destino: str | Path, commit: str | None = None,
                 ignorar: set[str] | None = None) -> Path:
    """Saca un árbol a la carpeta del verificador, sin tocar el original:
    - con commit: `ls-tree` + `cat-file --batch` por git_seguro (los objetos tal cual: sin índice, worktree ni filtros);
    - sin commit: copia los ficheros, sin .git, entornos virtuales ni cachés.
    Ahí se ejecuta todo (pruebas, cobertura, mutación): lo que escriban las pruebas cae en la copia."""
    origen, destino = Path(origen), Path(destino)
    if destino.exists() and any(destino.iterdir()):
        raise FileExistsError(f"el destino {destino} ya tiene ficheros; elige una carpeta vacía")
    destino.mkdir(parents=True, exist_ok=True)
    if commit:
        # ls-tree + cat-file --batch por git_seguro: los objetos tal cual, sin smudge ni atributos (git archive aplica
        # el smudge del repositorio aunque se le pase --attr-source)
        from git_seguro import extraer_commit
        extraer_commit(str(origen), commit, destino)
        return destino
    fuera = IGNORAR_COPIA | set(ignorar or ())
    shutil.copytree(origen, destino, dirs_exist_ok=True,
                    ignore=lambda d, nombres: [n for n in nombres if n in fuera or n.endswith(".pyc")])
    return destino


def raices_escritura() -> list[Path]:
    """Donde el verificador puede escribir: VERIFICADOR_RESULTADOS y la temporal del sistema (verif*). Es la misma
    regla que aplica el gancho ganchos/ordenes_permitidas.py."""
    r = [Path(x).resolve() for x in os.environ.get("VERIFICADOR_RESULTADOS", "").split(os.pathsep) if x.strip()]
    return r


def es_copia_del_verificador(ruta: str | Path) -> bool:
    p = Path(ruta).resolve()
    tmp = Path(tempfile.gettempdir()).resolve()
    if p.parent != p and str(p).lower().startswith(str(tmp / "verif").lower()):
        return True
    return any(p == r or r in p.parents for r in raices_escritura())


def arbol_seguro(ruta: str | Path, salida: str | Path, nombre: str) -> Path:
    """El árbol donde se van a ejecutar las pruebas. Si `ruta` no está en una carpeta del verificador, se copia a
    `salida/arbol_<nombre>` y se devuelve la copia: las herramientas nunca ejecutan nada dentro del proyecto."""
    ruta, salida = Path(ruta).resolve(), Path(salida).resolve()
    if es_copia_del_verificador(ruta) and not (salida == ruta or ruta in salida.parents):
        return ruta
    destino = salida / f"arbol_{nombre}"
    if destino.exists():
        shutil.rmtree(destino)
    print(f"  {ruta} no es una copia del verificador: copio a {destino}", flush=True)
    return copiar_arbol(ruta, destino)


def huella_arbol(raiz: str | Path, ignorar: set[str] | None = None) -> dict:
    """Tamaño y fecha (ns) de cada fichero, para comprobar después que nadie escribió."""
    raiz = Path(raiz)
    fuera = set(ignorar or ()) | {".git"}
    r = {}
    for dirpath, dirnames, filenames in os.walk(raiz):
        dirnames[:] = [d for d in dirnames if d not in fuera]
        for f in filenames:
            p = Path(dirpath) / f
            try:
                st = p.stat()
            except OSError:
                continue
            r[p.relative_to(raiz).as_posix()] = (st.st_size, st.st_mtime_ns)
    return r


def escrito_en(antes: dict, despues: dict) -> list[str]:
    """Ficheros nuevos, borrados o cambiados entre dos huellas."""
    return sorted({k for k in set(antes) | set(despues) if antes.get(k) != despues.get(k)})


# ---------------------------------------------------------------------------------------------- junit

def leer_junit(ruta: str | Path) -> dict:
    """{id de prueba: estado} de un junitxml de pytest. Estados: pasa, falla, error, saltada, xfail, xpass.
    El id es «fichero::Clase::nombre» rehecho desde classname y name (pytest pone el módulo con puntos)."""
    import xml.etree.ElementTree as ET

    arbol = ET.parse(ruta)
    r = {}
    for caso in arbol.iter("testcase"):
        clase, nombre = caso.get("classname", ""), caso.get("name", "")
        ident = f"{clase}::{nombre}" if clase else nombre
        estado = "pasa"
        for hijo in caso:
            if hijo.tag == "failure":
                estado = "falla"
            elif hijo.tag == "error":
                estado = "error"
            elif hijo.tag == "skipped":
                tipo = (hijo.get("type") or "") + " " + (hijo.get("message") or "")
                estado = "xfail" if "xfail" in tipo.lower() else "saltada"
        if ident in r and r[ident] != estado:      # la misma prueba dos veces (error en teardown): manda lo peor
            peor = ["pasa", "xfail", "saltada", "falla", "error"]
            estado = max(r[ident], estado, key=lambda e: peor.index(e) if e in peor else 9)
        r[ident] = estado
    return r
