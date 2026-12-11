"""Piezas comunes de rutas_flask.py y modelos_flask.py (no se lanza sola).

- cargar_app(): la aplicación Flask a partir de «módulo:objeto», «módulo:fábrica()», «módulo:fábrica('Config')» o
  «fichero.py»; sin --app, prueba servidor:app (la plantilla del preparador), FLASK_APP, .flaskenv, wsgi.py y app.py.
- extension_db() / cerrar_conexiones(): la extensión Flask-SQLAlchemy y el cierre de sus conexiones (2.x y 3.x).
- fichero_sqlite(): el fichero de la base si es SQLite.
- copiar_sqlite(): copia con la API de backup de sqlite3 (sirve con la base en modo WAL; shutil.copy no).
- raices_plantillas(): de qué carpeta sale cada plantilla, con su prefijo (PrefixLoader, blueprints, cargadores
  propios), comprobado con get_source() y no adivinado.
"""
import importlib
import os
import re
import sqlite3
import sys
from pathlib import Path

# las herramientas importan el código del repositorio: que no deje __pycache__ dentro (el repositorio no se toca),
# aunque no se haya cargado entorno.sh con PYTHONDONTWRITEBYTECODE=1
sys.dont_write_bytecode = True


def _salir(codigo, mensaje):
    """Códigos de salida comunes (SKILL.md): el mensaje a stderr y el código (2 uso incorrecto, 4 no carga)."""
    print(mensaje, file=sys.stderr, flush=True)
    raise SystemExit(codigo)


def _reconfigurar_salida():
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


_reconfigurar_salida()


def importar_guardia(carpeta):
    """Si la carpeta de trabajo tiene guardia_red.py, se importa ANTES que la aplicación: ninguna conexión sale."""
    if (Path(carpeta) / "guardia_red.py").exists():
        sys.path.insert(0, str(Path(carpeta).resolve()))
        importlib.import_module("guardia_red")
        return True
    return False


def _candidatas(carpeta):
    carpeta = Path(carpeta)
    if (carpeta / "servidor.py").exists():
        yield "servidor:app"
    if os.environ.get("FLASK_APP"):
        yield os.environ["FLASK_APP"]
    for base in (carpeta, Path.cwd()):
        fe = base / ".flaskenv"
        if fe.exists():
            m = re.search(r"^FLASK_APP\s*=\s*(\S+)", fe.read_text(encoding="utf-8", errors="replace"), re.M)
            if m:
                yield m.group(1)
    for nombre in ("wsgi", "app", "application"):
        if (carpeta / f"{nombre}.py").exists() or (Path.cwd() / f"{nombre}.py").exists():
            yield f"{nombre}"


def _es_app(objeto):
    return hasattr(objeto, "url_map") and hasattr(objeto, "view_functions")


def cargar_app(especificacion, carpeta, rutas_python=()):
    """Devuelve (app, especificación usada). La especificación:
      paquete.modulo:app               un objeto Flask
      paquete.modulo:create_app        una fábrica: se llama sin argumentos
      paquete.modulo:create_app('X')   una llamada con argumentos (se evalúa en el espacio del módulo)
      ruta/a/fichero.py[:objeto]       un fichero suelto
    Sin «:», busca en el módulo app, application, create_app o make_app (como `flask run`)."""
    for r in [str(Path(carpeta).resolve()), *rutas_python]:
        if r and r not in sys.path:
            sys.path.insert(0, r)
    pruebas = [especificacion] if especificacion else list(_candidatas(carpeta))
    if not pruebas:
        _salir(2, "No sé qué aplicación cargar: da --app módulo:app o módulo:create_app() "
                         "(o deja un servidor.py con `app` en la carpeta de trabajo).")
    errores = []
    for spec in pruebas:
        modulo, _, expr = spec.partition(":")
        try:
            if modulo.endswith(".py"):
                ruta = Path(modulo).resolve()
                sys.path.insert(0, str(ruta.parent))
                modulo = ruta.stem
            mod = importlib.import_module(modulo)
            if expr:
                objeto = eval(expr, vars(mod))  # noqa: S307  (herramienta local; la expresión la escribe quien prepara)
            else:
                objeto = next((getattr(mod, n) for n in ("app", "application", "create_app", "make_app")
                               if hasattr(mod, n)), None)
            if objeto is not None and not _es_app(objeto) and callable(objeto):
                objeto = objeto()
            if _es_app(objeto):
                return objeto, spec
            errores.append(f"{spec}: no es una aplicación Flask ({type(objeto).__name__})")
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001
            errores.append(f"{spec}: {type(e).__name__}: {str(e)[:200]}")
            if especificacion:
                raise
    _salir(4, "No se pudo cargar la aplicación:\n  " + "\n  ".join(errores))


def extension_db(app):
    ext = app.extensions.get("sqlalchemy")
    if ext is None:
        return None
    return ext if hasattr(ext, "session") else getattr(ext, "db", ext)   # Flask-SQLAlchemy 3.x / 2.x


def motores(app):
    db = extension_db(app)
    if db is None:
        return []
    with app.app_context():
        if hasattr(db, "engines"):                       # 3.x: todos los binds
            try:
                return list(db.engines.values())
            except Exception:  # noqa: BLE001
                pass
        try:
            return [db.engine]
        except Exception:  # noqa: BLE001
            return []


def cerrar_conexiones(app):
    """Cierra la sesión y el grupo de conexiones: hace falta antes de restaurar una base SQLite desde fuera."""
    db = extension_db(app)
    if db is None:
        return
    with app.app_context():
        try:
            db.session.remove()
        except Exception:  # noqa: BLE001
            pass
        for m in motores(app):
            try:
                m.dispose()
            except Exception:  # noqa: BLE001
                pass


def uri_base(app):
    return str(app.config.get("SQLALCHEMY_DATABASE_URI") or "")


def fichero_sqlite(app):
    uri = uri_base(app)
    m = re.match(r"sqlite(?:\+\w+)?:///(.+?)(?:\?.*)?$", uri)
    if not m or m.group(1) in (":memory:", ""):
        return None
    return Path(m.group(1)).resolve()


def copiar_sqlite(origen, destino):
    """Copia una base SQLite con la API de backup, sin tocar el origen (ni su -shm), aunque vaya en modo WAL.

    - Sin -wal (o vacío): el origen se abre con immutable=1, que no escribe nada al lado.
    - Con -wal con contenido: immutable=1 NO lo lee (las filas confirmadas que aún no se volcaron al .db se pierden,
      medido) y mode=ro escribe en el -shm del origen. Se copian el .db y el -wal a una carpeta temporal junto al
      destino, se abre esa copia (SQLite recupera el WAL allí) y se hace el backup desde ella.
    Pensado para un origen sin escritor activo (la base sembrada, una instantánea). Con un escritor en marcha, la copia
    de los dos ficheros puede salir a medias: para eso, sqlite3.connect(origen).backup(), que es coherente pero toca el
    -shm del origen."""
    import shutil
    import tempfile
    origen, destino = Path(origen), Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    wal = Path(str(origen) + "-wal")
    temporal = None
    if wal.exists() and wal.stat().st_size > 0:
        temporal = Path(tempfile.mkdtemp(prefix="copia_sqlite_", dir=str(destino.parent)))
        shutil.copy2(origen, temporal / origen.name)
        shutil.copy2(wal, temporal / wal.name)
        src = sqlite3.connect(str(temporal / origen.name))
    else:
        src = sqlite3.connect(f"file:{origen.as_posix()}?immutable=1", uri=True)
    dst = sqlite3.connect(str(destino))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
        if temporal:
            shutil.rmtree(temporal, ignore_errors=True)


def _hojas(cargador, prefijo=""):
    """Recorre el árbol de cargadores de Jinja: [(prefijo, cargador hoja)] en el orden en que se consultan."""
    import jinja2
    if isinstance(cargador, jinja2.ChoiceLoader):
        for c in cargador.loaders:
            yield from _hojas(c, prefijo)
    elif isinstance(cargador, jinja2.PrefixLoader):
        for p, c in cargador.mapping.items():
            yield from _hojas(c, prefijo + p + cargador.delimiter)
    elif cargador is not None:
        yield prefijo, cargador


def hojas_de_app(app):
    hojas = list(_hojas(app.jinja_loader))
    try:
        bps = list(app.iter_blueprints())
    except AttributeError:
        bps = list(app.blueprints.values())
    for bp in bps:
        if bp.jinja_loader is not None:
            hojas.extend(_hojas(bp.jinja_loader))
    return hojas


def _rutas_busqueda(cargador):
    sp = getattr(cargador, "searchpath", None)
    if sp:
        return [str(Path(p).resolve()) for p in sp]
    raiz = getattr(cargador, "_template_root", None)               # PackageLoader (Jinja 3)
    return [str(Path(raiz).resolve())] if raiz else []


def _es_sistema_ficheros_simple(cargador):
    import jinja2
    return isinstance(cargador, jinja2.FileSystemLoader) and type(cargador).get_source is jinja2.FileSystemLoader.get_source


def raices_plantillas(app, nombres_servidos):
    """Para cada plantilla pintada, la hoja que la sirve y su fichero; de ahí, cada raíz con su prefijo.

    Devuelve (raices, por_plantilla):
      raices = [{"prefijo": "admin/", "ruta": "...", "cargador": "ThemeLoader", "servidas": n, "html": m}]
      por_plantilla = {nombre: fichero}
    Un cargador FileSystemLoader sin get_source propio da su carpeta aunque no se haya pintado nada de ella; uno
    propio (p. ej. un cargador de temas) solo da las carpetas que se demuestran con plantillas pintadas."""
    hojas = hojas_de_app(app)
    raices = {}
    por_plantilla = {}

    def anotar(prefijo, ruta, cargador, servida, orden):
        clave = (prefijo, ruta)
        if clave not in raices:
            dependencia = bool(re.search(r"[\\/](site|dist)-packages[\\/]", ruta))
            raices[clave] = {"prefijo": prefijo, "ruta": ruta, "cargador": type(cargador).__name__, "servidas": 0,
                             "orden": orden, "dependencia": dependencia}
        if servida:
            raices[clave]["servidas"] += 1

    with app.app_context():
        for orden, (prefijo, hoja) in enumerate(hojas):
            if _es_sistema_ficheros_simple(hoja):
                for r in _rutas_busqueda(hoja):
                    anotar(prefijo, r, hoja, False, orden)
        for nombre in sorted(set(nombres_servidos)):
            for orden, (prefijo, hoja) in enumerate(hojas):
                if prefijo and not nombre.startswith(prefijo):
                    continue
                resto = nombre[len(prefijo):]
                try:
                    _src, fichero, _ = hoja.get_source(app.jinja_env, resto)
                except Exception:  # noqa: BLE001  (TemplateNotFound u otro: la siguiente hoja)
                    continue
                if not fichero:
                    break
                f = Path(fichero).resolve()
                por_plantilla[nombre] = str(f)
                partes = Path(resto).parts
                if f.parts[-len(partes):] == partes:
                    anotar(prefijo, str(Path(*f.parts[:-len(partes)])), hoja, True, orden)
                break
    salida = sorted(raices.values(), key=lambda r: r["orden"])     # el orden en que el motor las consulta
    for r in salida:
        p = Path(r["ruta"])
        r["html"] = sum(1 for _ in p.rglob("*.html")) if p.is_dir() else 0
    return salida, por_plantilla
