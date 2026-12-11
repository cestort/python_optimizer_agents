"""Todas las rutas de una aplicación Flask, sondeadas en cada modo de sesión sin ensuciar los datos, con la plantilla
que pinta cada una y de qué carpeta sale; propone rutas.json, plantillas.json y el INVENTARIO del adaptador.
Es la versión Flask de rutas_django.py + plantillas_django.py.

Uso, con el Python del entorno del proyecto y las variables de prueba cargadas (source entorno.sh):
  python rutas_flask.py --carpeta <carpeta de trabajo> [--app <módulo>:<app | fábrica() | fábrica('Config')>]
                        [--sqlite <fichero.db>] [--modos m1,m2] [--ignorar-tablas t1,t2] [--sin-autoignorar]
                        [--rutas rutas.json] [--raiz <copia servida>] [--tope-pagina 30] [--tope-global 1800]
  p. ej.  python rutas_flask.py --carpeta .                       (carga servidor:app de la carpeta de trabajo)
          python rutas_flask.py --carpeta . --app "miapp:create_app('ajustes_prueba.Prueba')"
          python rutas_flask.py --carpeta . --rutas rutas.json     (solo esas pantallas: plantillas.json)

--app sin dar: servidor:app de la carpeta (plantilla del preparador), FLASK_APP, .flaskenv, wsgi.py, app.py.
Sirve con create_app(), con app.py suelto y con blueprints. Si la carpeta tiene guardia_red.py, se importa antes.

Lee de la carpeta de trabajo:
  sesiones.json     los pasos de cada modo (los mismos del adaptador). Entiende "csrf_html" (expresión con un grupo
                    que saca el token del HTML del formulario: un «nonce» propio, el «csrf_token» de Flask-WTF),
                    "csrf_campo", "espera_redireccion" (por defecto sí en un "post": un inicio de sesión que no
                    redirige no entró), "prefijos" y "sufijos".
  parametros.json   el valor de cada parámetro de URL ({"producto_id": 1, "id@/admin/equipos/": 3})
  estados_esperados.json  (opcional, con --rutas) {"errores__404": 404}: pantallas que deben dar otro estado
Escribe:
  urls_proyecto.json             cada regla: ruta, endpoint, métodos, vista, argumentos
  sondeo.json                    cada GET en cada modo: estado, tipo, redirección, plantillas, bytes, si cambió la base
  rutas_propuestas.json          {endpoint__sufijo_del_modo: url} de lo que es pantalla (200 + HTML) en cada modo
  plantillas_propuestas.json     {nombre: plantilla principal}
  rutas_excluidas_propuestas.json  {url [modo]: motivo}
  rutas_que_cambian_datos.json   los GET que escribieron en la base (y si se deshicieron)
  parametros_get.json            {endpoint: [parámetros de request.args que lee la vista]}: variantes posibles
  raices_plantillas.json         carpetas de plantillas con su prefijo y el INVENTARIO propuesto para el adaptador
Con --rutas: plantillas.json y comprobacion_rapida.json.

Aislamiento:
- Base SQLite (--sqlite, o la de SQLALCHEMY_DATABASE_URI si es un fichero): se copia con la API de backup de sqlite3
  (sirve en modo WAL; un cp no). Tras cada GET se compara la huella de cada tabla; si cambió alguna, se cierran las
  conexiones y se restaura con la misma API. Al final queda como estaba.
- Tablas que la app escribe en CADA petición (seguimiento, último acceso): se detectan pidiendo dos veces la portada en
  cada modo y no cuentan como cambio (--sin-autoignorar lo apaga; --ignorar-tablas añade otras).
- Otra base (Postgres, MySQL): la huella se toma por SQLAlchemy y se AVISA de lo que cambia, pero no se deshace
  (las vistas hacen commit por su cuenta). Usa una base de usar y tirar y vuelve a sembrar después.
- threading.Thread.start anulado: ninguna vista lanza trabajo en segundo plano.
- Las cookies se restauran tras cada GET; las rutas de «salir» se sondean las últimas en cada modo, porque en muchas
  apps Flask la sesión vive en el servidor (caché, Redis, Flask-Session) y restaurar la cookie no la resucita.
- Topes: --tope-pagina (s por GET; la que se pasa queda «sin respuesta») y --tope-global (lo que no dio tiempo queda
  en «no sondeadas», rutas_no_sondeadas.json, y la salida es 3). Nada sin sondear cuenta como pantalla.
- Códigos de salida: 0 bien; 1 rutas que fallan (excepción o 5xx; con --rutas, pantallas que no dan su estado o
  cambian la base); 2 uso incorrecto; 3 rutas sin sondear o sin respuesta (manda sobre el 1); 4 la sesión de un
  modo no entra o la aplicación no carga.
"""
import argparse
import hashlib
import inspect
import json
import logging
import re
import sys
import threading
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flask_comun as fc  # noqa: E402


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
ap.add_argument("--app")
ap.add_argument("--carpeta", default=".")
ap.add_argument("--pythonpath", default="", help="rutas extra para importar, separadas por ';'")
ap.add_argument("--sqlite")
ap.add_argument("--modos")
ap.add_argument("--ignorar-tablas", default="", help="tablas que la app escribe en cada petición (además de las detectadas)")
ap.add_argument("--sin-autoignorar", action="store_true")
ap.add_argument("--sonda", default="/", help="ruta para detectar las tablas que se escriben en cada petición")
ap.add_argument("--al-final", default=r"logout|signout|salir|cerrar_sesion",
                help="expresión: endpoints o rutas que se sondean los últimos en cada modo (cierran la sesión)")
ap.add_argument("--rutas", help="rutas.json ya escrito: sondea SOLO esas pantallas, cada una en su modo, y escribe "
                "plantillas.json y comprobacion_rapida.json")
ap.add_argument("--prefijo-excluido", default="/themes/,/static/,/files/")
ap.add_argument("--raiz", help="la copia servida: el INVENTARIO propuesto sale relativo a ella (RAIZ / ...)")
ap.add_argument("--tope-pagina", type=float, default=30)
ap.add_argument("--tope-global", type=float, default=1800)
a = ap.parse_args()
AQUI = Path(a.carpeta).resolve()
T0 = time.time()


def aviso(*x):
    print(*x, flush=True)


if fc.importar_guardia(AQUI):
    aviso("guardia_red importada: ninguna conexión sale de 127.0.0.1")
_arrancar_hilo = threading.Thread.start
threading.Thread.start = lambda self: None

app, spec_app = fc.cargar_app(a.app, AQUI, [p for p in a.pythonpath.split(";") if p])
aviso(f"aplicación: {spec_app} ({type(app).__name__}, {len(list(app.url_map.iter_rules()))} reglas)")
app.config["TESTING"] = True
app.config["PROPAGATE_EXCEPTIONS"] = False

# el error de cada 500, para decir qué falló (sin blinker no hay got_request_exception)
_ultimo_error = []


class _Captura(logging.Handler):
    def emit(self, registro):
        if registro.exc_info and registro.exc_info[1] is not None:
            import traceback
            e = registro.exc_info[1]
            donde = traceback.extract_tb(e.__traceback__)[-1] if e.__traceback__ else None
            lugar = f" en {Path(donde.filename).name}:{donde.lineno}" if donde else ""
            _ultimo_error.append(f"{type(e).__name__}: {str(e)[:160]}{lugar}")


try:
    from flask.logging import default_handler
    app.logger.removeHandler(default_handler)       # la traza completa de cada 500 no ayuda aquí; sale resumida
except ImportError:
    pass
app.logger.addHandler(_Captura(level=logging.ERROR))

sesiones = json.loads((AQUI / "sesiones.json").read_text(encoding="utf-8-sig")) if (AQUI / "sesiones.json").exists() else {}
parametros = json.loads((AQUI / "parametros.json").read_text(encoding="utf-8-sig")) if (AQUI / "parametros.json").exists() else {}
excluir_pref = [p for p in a.prefijo_excluido.split(",") if p]


def esc(nombre, datos):
    (AQUI / nombre).write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")


# 1. las reglas
filas = []
for r in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
    vista = app.view_functions.get(r.endpoint)
    filas.append({"ruta": r.rule, "endpoint": r.endpoint,
                  "metodos": sorted(m for m in r.methods if m not in ("HEAD", "OPTIONS")),
                  "vista": f"{getattr(vista, '__module__', '?')}.{getattr(vista, '__name__', '?')}",
                  "argumentos": sorted(r.arguments - set((r.defaults or {}).keys()))})
esc("urls_proyecto.json", filas)

# parámetros de request.args que lee cada vista: candidatas a variante (filtros, búsqueda, página)
LEE_ARGS = re.compile(r"""request\.args(?:\.get(?:list)?\(\s*|\[\s*)["'](\w+)["']""")
parametros_get = {}
for endpoint, vista in app.view_functions.items():
    objetivo = getattr(vista, "view_class", None) or vista
    try:
        fuente = inspect.getsource(objetivo)
    except (OSError, TypeError):
        continue
    usados = sorted(set(LEE_ARGS.findall(fuente)))
    if usados:
        parametros_get[endpoint] = usados
esc("parametros_get.json", parametros_get)

# 2. parámetros de URL
sin_valor = Counter()


def valor(ruta, nombre):
    for clave, v in parametros.items():
        if "@" in clave:
            n, pref = clave.split("@", 1)
            if n == nombre and ruta.startswith(pref):
                return v
    if nombre in parametros:
        return parametros[nombre]
    sin_valor[nombre] += 1
    return 1


def concreta(ruta):
    return re.sub(r"<(?:[^:<>]+:)?(\w+)>", lambda m: str(valor(ruta, m.group(1))), ruta)


# 3. base de datos: huella por tabla, copia y restauración
fichero = Path(a.sqlite).resolve() if a.sqlite else fc.fichero_sqlite(app)
if fichero and not fichero.exists():
    _salir(2, f"No existe la base {fichero}: siembra antes (o da --sqlite)")
motor_otro = None if fichero else next(iter(fc.motores(app)), None)
if fichero:
    aviso(f"base SQLite: {fichero} (se copia y se restaura con la API de backup)")
elif motor_otro is not None:
    aviso(f"base {motor_otro.dialect.name}: se AVISA de los GET que escriben, pero no se deshacen (usa una de usar y tirar)")
else:
    aviso("sin base SQLAlchemy reconocida: no se vigila si un GET escribe")
IGNORAR = {t.strip() for t in a.ignorar_tablas.split(",") if t.strip()}
AUTOIGNORADAS = set()


def huella():
    """{tabla: sha1 de sus filas}; dos huellas distintas dicen qué tablas cambió el GET."""
    if fichero:
        import sqlite3
        con = sqlite3.connect(f"file:{fichero.as_posix()}?mode=ro", uri=True)
        try:
            tablas = [r[0] for r in con.execute("select name from sqlite_master where type='table'")]
            return {t: hashlib.sha1(repr(con.execute(f'select * from "{t}"').fetchall()).encode()).hexdigest()
                    for t in tablas}
        finally:
            con.close()
    if motor_otro is not None:
        import sqlalchemy as sa
        with app.app_context():
            insp = sa.inspect(motor_otro)
            salida = {}
            with motor_otro.connect() as con:
                for t in insp.get_table_names():
                    filas_t = con.execute(sa.text(f'select * from "{t}"')).fetchall()
                    salida[t] = hashlib.sha1(repr(sorted(map(repr, filas_t))).encode()).hexdigest()
            return salida
    return None


def tablas_cambiadas(ref):
    h = huella()
    if h is None:
        return []
    return sorted(t for t in set(h) | set(ref) if h.get(t) != ref.get(t) and t not in IGNORAR | AUTOIGNORADAS)


copia = fichero.with_name(fichero.name + ".sondeo") if fichero else None
original = fichero.with_name(fichero.name + ".original") if fichero else None


def restaurar(desde):
    fc.cerrar_conexiones(app)
    fc.copiar_sqlite(desde, fichero)


if fichero:
    fc.copiar_sqlite(fichero, original)          # la base tal como estaba: se deja así al final
    fc.copiar_sqlite(fichero, copia)
huella_ref = huella() or {}


def fijar_referencia():
    """Tras iniciar sesión (escribe en la base: seguimiento, último acceso), esa es la referencia del modo."""
    global huella_ref
    if fichero:
        fc.cerrar_conexiones(app)
        fc.copiar_sqlite(fichero, copia)
    huella_ref = huella() or {}


# 4. sesión
def cookies_de(c):
    if getattr(c, "cookie_jar", None) is not None:          # Werkzeug < 2.3
        return ("jar", list(c.cookie_jar))
    if hasattr(c, "_cookies"):                                # Werkzeug >= 2.3
        return ("dict", dict(c._cookies))
    return None


def poner_cookies(c, guardadas):
    if guardadas is None:
        return
    tipo, valores = guardadas
    if tipo == "jar":
        c.cookie_jar.clear()
        for k in valores:
            c.cookie_jar.set_cookie(k)
    else:
        c._cookies.clear()
        c._cookies.update(valores)


def cliente(modo, pasos):
    c = app.test_client()
    for n, p in enumerate(pasos, 1):
        if "get" in p:
            c.get(p["get"])
            continue
        destino = p.get("post") or p.get("post_json")
        token = ""
        if p.get("get_antes", "post" in p):
            html = c.get(destino).get_data(as_text=True)
            if p.get("csrf_html"):
                m = re.search(p["csrf_html"], html)
                if not m:
                    _salir(4, f"Sesión {modo}: el paso {n} no encuentra el token (csrf_html) en {destino}")
                token = m.group(1)
        if "post_json" in p:
            r = c.post(destino, json=p.get("cuerpo", {}), headers={"CSRF-Token": token, "X-CSRFToken": token})
        else:
            campos = dict(p.get("campos", {}))
            if p.get("csrf_campo"):
                campos.setdefault(p["csrf_campo"], token)
            r = c.post(destino, data=campos, headers={"X-CSRFToken": token} if token else {})
        if r.status_code >= 400:
            _salir(4, f"Sesión {modo}: el paso {n} ({destino}) da {r.status_code}")
        if p.get("espera_redireccion", "post" in p) and r.status_code not in (301, 302, 303, 307, 308):
            _salir(4, f"Sesión {modo}: el paso {n} ({destino}) devolvió {r.status_code} sin redirigir: el usuario "
                             f"o la contraseña de prueba no entran (¿se sembró la base?). Si ese paso no redirige "
                             f"nunca, ponle \"espera_redireccion\": false.")
    if pasos and pasos[-1].get("comprobar"):
        r = c.get(pasos[-1]["comprobar"])
        if r.status_code != 200:
            _salir(4, f"Sesión {modo}: la comprobación {pasos[-1]['comprobar']} da {r.status_code}")
    return c


modos = (a.modos.split(",") if a.modos else list(sesiones.get("modos", {})) or ["anonimo"])
sufijo_de = {m: s for s, m in sesiones.get("sufijos", {}).items()}
prefijo_de = {m: p for p, m in sesiones.get("prefijos", {}).items()}
principal = sesiones.get("principal")

plantillas_vistas = []
try:
    from flask import template_rendered
    template_rendered.connect(lambda sender, template, context, **k: plantillas_vistas.append(template.name), app,
                              weak=False)
    modo_plantillas = "señal template_rendered"
except (RuntimeError, ImportError):
    # Flask < 2.3 sin blinker no tiene señales: se envuelve el render de Jinja2 (la plantilla que pide la vista;
    # las {% extends %} e {% include %} no pasan por aquí)
    import jinja2

    _render_original = jinja2.Template.render

    def _render(self, *args, **kwargs):
        if self.name:
            plantillas_vistas.append(self.name)
        return _render_original(self, *args, **kwargs)

    jinja2.Template.render = _render
    modo_plantillas = "envoltorio de jinja2.Template.render (sin blinker)"
aviso(f"plantillas: por {modo_plantillas}")
todas_las_plantillas = set()


def _get_con_tope(c, url):
    caja = {}

    def trabajo():
        try:
            r = c.get(url)
            caja["r"] = r
            caja["datos"] = None if r.is_streamed else r.get_data()
        except BaseException as e:  # noqa: BLE001
            caja["e"] = e

    h = threading.Thread(target=trabajo, daemon=True)
    _arrancar_hilo(h)
    h.join(a.tope_pagina)
    if h.is_alive():
        return None, None, TimeoutError(f"sin respuesta en {a.tope_pagina:g} s")
    return caja.get("r"), caja.get("datos"), caja.get("e")


def pedir(c, url):
    guardadas = cookies_de(c)
    plantillas_vistas.clear()
    _ultimo_error.clear()
    r, datos, e = _get_con_tope(c, url)
    if e is not None:
        fila = {"estado": "sin respuesta" if isinstance(e, TimeoutError) else "excepción",
                "error": f"{type(e).__name__}: {str(e)[:200]}"}
    else:
        fila = {"estado": r.status_code, "tipo": (r.headers.get("Content-Type") or "").split(";")[0],
                "redirige": r.headers.get("Location", ""),
                "adjunto": "attachment" in (r.headers.get("Content-Disposition") or ""),
                "flujo": "event-stream" in (r.headers.get("Content-Type") or ""),
                "plantillas": list(dict.fromkeys(plantillas_vistas))[-5:],
                "bytes": -1 if datos is None else len(datos)}
        if _ultimo_error and r.status_code >= 500:
            fila["error"] = _ultimo_error[-1]
        r.close()
        todas_las_plantillas.update(plantillas_vistas)
    poner_cookies(c, guardadas)
    cambiadas = tablas_cambiadas(huella_ref) if (fichero or motor_otro is not None) else []
    if cambiadas:
        fila["cambio_la_base"] = cambiadas
        if fichero:
            restaurar(copia)
            fila["deshecho"] = True
        else:
            fila["deshecho"] = False
    return fila


def autoignorar(c, modo):
    """Pide dos veces la sonda: lo que cambie es lo que la app escribe en cada petición."""
    if a.sin_autoignorar or not (fichero or motor_otro is not None):
        return
    for _ in range(2):
        antes = huella() or {}
        _get_con_tope(c, a.sonda)
        despues = huella() or {}
        nuevas = {t for t in set(antes) | set(despues) if antes.get(t) != despues.get(t)} - AUTOIGNORADAS
        if nuevas:
            aviso(f"  [{modo}] tablas escritas en cada petición (no cuentan como cambio): {', '.join(sorted(nuevas))}")
            AUTOIGNORADAS.update(nuevas)


def modo_de(nombre):
    for suf, m in sesiones.get("sufijos", {}).items():
        if nombre.endswith(suf):
            return m
    for pref, m in sesiones.get("prefijos", {}).items():
        if nombre.startswith(pref):
            return m
    return principal


def tiempo_agotado():
    return time.time() - T0 > a.tope_global


def escribir_raices():
    raices, por_plantilla = fc.raices_plantillas(app, todas_las_plantillas)
    raiz = Path(a.raiz).resolve() if a.raiz else None

    def relativa(p):
        try:
            return "RAIZ / " + repr(Path(p).resolve().relative_to(raiz).as_posix()) if raiz else repr(p)
        except ValueError:
            return repr(p)

    del_proyecto = [r for r in raices if r["html"] and not r["dependencia"]]   # las de site-packages no se estilan
    sin_prefijo = [r for r in del_proyecto if not r["prefijo"]]
    con_prefijo = [r for r in del_proyecto if r["prefijo"]]
    propuesta = ("INVENTARIO = {\n    \"raices\": [" + ", ".join(f"str({relativa(r['ruta'])})" for r in sin_prefijo) + "],\n"
                 "    \"raices_con_prefijo\": [" + ", ".join(
                     f"{{\"prefijo\": {r['prefijo']!r}, \"ruta\": str({relativa(r['ruta'])})}}" for r in con_prefijo) + "],\n"
                 "    \"patrones\": [\"**/*.html\"],\n}")
    esc("raices_plantillas.json", {"raices": raices, "plantilla_a_fichero": por_plantilla,
                                   "inventario_propuesto": propuesta,
                                   "nota": "raices_con_prefijo: el nombre lógico de una plantilla es prefijo + ruta "
                                           "relativa a su carpeta (PrefixLoader, temas). No hagas uniones de directorio "
                                           "para el inventario."})
    aviso(f"  carpetas de plantillas: {len(raices)} ({len(con_prefijo)} con prefijo); propuesta en raices_plantillas.json")
    for r in raices:
        aviso(f"    {r['prefijo'] or '(sin prefijo)'} → {r['ruta']} [{r['cargador']}, {r['html']} .html, "
              f"{r['servidas']} pintadas]" + (" (de una dependencia: fuera del INVENTARIO)" if r["dependencia"] else ""))


def finalizar_base():
    if fichero:
        restaurar(original)
        for f in (copia, original):          # con WAL quedan también sus -wal y -shm
            for extra in ("", "-wal", "-shm", "-journal"):
                Path(str(f) + extra).unlink(missing_ok=True)


if a.rutas:
    rutas = json.loads(Path(a.rutas).read_text(encoding="utf-8-sig"))
    clientes, plantillas, filas_r, no_sondeadas = {}, {}, [], []
    try:
        for nombre, url in rutas.items():
            if tiempo_agotado():
                no_sondeadas.append(nombre)
                continue
            m = modo_de(nombre)
            if m not in clientes:
                clientes[m] = cliente(m, sesiones.get("modos", {}).get(m, []))
                autoignorar(clientes[m], m)
                fijar_referencia()
            r = pedir(clientes[m], url.split("#", 1)[0])
            filas_r.append(dict(pagina=nombre, url=url, modo=m, **r))
            if r.get("plantillas"):
                plantillas[nombre] = r["plantillas"][-1]
    finally:
        finalizar_base()
    esc("plantillas.json", plantillas)
    esc("comprobacion_rapida.json", {"filas": filas_r, "no_sondeadas": no_sondeadas,
                                     "tablas_autoignoradas": sorted(AUTOIGNORADAS)})
    escribir_raices()
    # estados_esperados.json (el mismo que lee el adaptador): {"errores__404": 404}, las que deben dar otro estado
    fe = AQUI / "estados_esperados.json"
    esperados = json.loads(fe.read_text(encoding="utf-8-sig")) if fe.exists() else {}
    malas = [f for f in filas_r if f["estado"] != esperados.get(f["pagina"], 200) or "html" not in f.get("tipo", "")
             or f.get("cambio_la_base")]
    aviso(f"{len(rutas)} pantallas de {a.rutas}: con plantilla {len(plantillas)}; no 200/HTML o cambian la base: "
          f"{len(malas)}; no sondeadas por tiempo: {len(no_sondeadas)}")
    for f in malas:
        aviso(f"  ✗ [{f['modo']}] {f['pagina']} {f['url']}: {f['estado']} {f.get('redirige', '')} "
              f"{f.get('cambio_la_base', '')} {f.get('error', '')}")
    if no_sondeadas:
        aviso(f"  ⚠ sin sondear (tope global {a.tope_global:g} s): {', '.join(no_sondeadas[:15])}")
    sys.exit(3 if no_sondeadas else (1 if malas else 0))

# 5. sondeo y clasificación
sondeo, propuestas, plantillas, excluidas, cambian, no_sondeadas = [], {}, {}, {}, [], []
try:
    for modo in modos:
        c = cliente(modo, sesiones.get("modos", {}).get(modo, []))
        autoignorar(c, modo)
        fijar_referencia()
        if modo == principal:
            sufijo, prefijo = "", ""
        elif modo in sufijo_de:
            sufijo, prefijo = sufijo_de[modo], ""
        elif modo in prefijo_de:
            sufijo, prefijo = "", prefijo_de[modo]
        else:
            sufijo, prefijo = f"__{modo}", ""
        orden = sorted(filas, key=lambda f: bool(re.search(a.al_final, f["endpoint"] + " " + f["ruta"])))
        aviso(f"[{modo}] {len(orden)} reglas…")
        for k, f in enumerate(orden, 1):
            if "GET" not in f["metodos"]:
                excluidas.setdefault(f["ruta"], f"solo {','.join(f['metodos'])}")
                continue
            if any(f["ruta"].startswith(p) for p in excluir_pref) or f["endpoint"] == "static" \
                    or f["endpoint"].endswith(".static"):
                excluidas.setdefault(f["ruta"], "estáticos o ficheros")
                continue
            url = concreta(f["ruta"])
            if tiempo_agotado():
                no_sondeadas.append(f"{url} [{modo}]")
                continue
            r = pedir(c, url)
            sondeo.append(dict(f, url=url, modo=modo, **r))
            if k % 50 == 0:
                aviso(f"  [{modo}] {k}/{len(orden)} ({round(time.time() - T0)} s)")
            if r.get("cambio_la_base"):
                cambian.append({"modo": modo, "url": url, "tablas": r["cambio_la_base"], "deshecho": r.get("deshecho")})
            tipo = r.get("tipo", "")
            clave = f"{url} [{modo}]"
            if r["estado"] == 200 and "html" in tipo and not r.get("adjunto") and not r.get("cambio_la_base"):
                nombre = f["endpoint"].replace(".", "__").replace("-", "_")
                if modo in prefijo_de and nombre.startswith(prefijo_de[modo]):
                    pass                         # «admin__…» en el modo admin: el prefijo ya dice el modo
                else:
                    nombre = prefijo + nombre + sufijo
                while nombre in propuestas:
                    nombre += "_2"
                propuestas[nombre] = url
                if r["plantillas"]:
                    plantillas[nombre] = r["plantillas"][-1]
            elif r.get("cambio_la_base"):
                excluidas[clave] = "GET que escribe en la base (acción por GET o efecto lateral; " + \
                                   ("se deshizo)" if r.get("deshecho") else "NO se deshizo: vuelve a sembrar)")
            elif r.get("flujo"):
                excluidas[clave] = "flujo de eventos (SSE): impide networkidle; apágalo en los ajustes de prueba"
            elif r["estado"] == 200 and "json" in tipo:
                excluidas[clave] = "API JSON"
            elif r["estado"] == 405:
                excluidas[clave] = "solo POST (405)"
            elif r["estado"] in (301, 302, 303, 307, 308):
                excluidas[clave] = f"redirige a {r['redirige']}"
            elif r["estado"] != 200:
                excluidas[clave] = f"falla: {r.get('estado')} {r.get('error', '')}".strip()
            elif r.get("adjunto") or r.get("bytes") == -1 or (r["estado"] == 200 and "html" not in tipo):
                excluidas[clave] = f"descarga o fichero ({tipo or 'streaming'})"
            else:
                excluidas[clave] = f"falla: {r.get('estado')} {r.get('error', '')}".strip()
finally:
    finalizar_base()

esc("sondeo.json", sondeo)
esc("rutas_propuestas.json", propuestas)
esc("plantillas_propuestas.json", plantillas)
esc("rutas_excluidas_propuestas.json", excluidas)
esc("rutas_que_cambian_datos.json", cambian)
aviso(f"{len(filas)} reglas; {len(sondeo)} GET sondeados en los modos {', '.join(modos)} en {round(time.time() - T0)} s")
aviso(f"  pantallas propuestas: {len(propuestas)}; excluidas: {len(excluidas)}; GET que cambian la base: {len(cambian)}"
      + (f" (sin deshacer: {sum(1 for x in cambian if not x['deshecho'])})" if cambian else ""))
aviso("  excluidas por motivo: " + ", ".join(f"{m} {n}" for m, n in Counter(
    re.sub(r" a .*| \(.*|: .*", "", v) for v in excluidas.values()).most_common()))
if AUTOIGNORADAS:
    aviso(f"  tablas escritas en cada petición (no contadas): {', '.join(sorted(AUTOIGNORADAS))}")
if sin_valor:
    aviso(f"  parámetros sin valor en parametros.json (probados con 1): {', '.join(sorted(sin_valor))}")
if parametros_get:
    aviso(f"  vistas que leen request.args (variantes posibles): {len(parametros_get)}; ver parametros_get.json")
escribir_raices()
for s in [s for s in sondeo if s["estado"] in ("excepción", "sin respuesta")
          or (isinstance(s["estado"], int) and s["estado"] >= 500)][:20]:
    aviso(f"  ✗ [{s['modo']}] {s['url']}: {s['estado']} {s.get('error', '')[:140]}")
if no_sondeadas:
    aviso(f"  ⚠ NO sondeadas por el tope global ({a.tope_global:g} s): {len(no_sondeadas)}; ni pantallas ni excluidas")
    esc("rutas_no_sondeadas.json", no_sondeadas)
    sys.exit(3)                          # el sondeo quedó incompleto: que no pase por bueno en un guion
if any(s["estado"] == "sin respuesta" for s in sondeo):
    sys.exit(3)                          # una ruta que no contestó a tiempo no está sondeada
sys.exit(1 if any(s["estado"] == "excepción" or (isinstance(s["estado"], int) and s["estado"] >= 500)
                  for s in sondeo) else 0)
