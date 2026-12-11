"""Todas las rutas de un proyecto Django, sondeadas sin ensuciar los datos, y una propuesta de rutas.json.

Se ejecuta DENTRO del proyecto, con su entorno de prueba (en Git Bash, rutas C:/…, no /c/…):
  python manage.py shell -c "import sys; sys.argv=['', r'<carpeta de trabajo>']; exec(open(r'<esta ruta>', encoding='utf-8').read())"
Opcional, en sys.argv tras la carpeta: --admin (incluye /admin/), --modo <modo de sesiones.json> (por defecto el principal),
--tope-pagina S (30: el GET que pasa de ahí queda «sin respuesta») y --tope-global S (1800: lo que no da tiempo queda en
rutas_no_sondeadas.json y la salida es 3; con rutas que fallan, 1). --help imprime esta ayuda sin necesitar Django.

Lee de la carpeta de trabajo:
  sesiones.json     los pasos de sesión (los mismos que usa el adaptador)
  parametros.json   el valor de cada parámetro de URL, que escribe el sembrado:
                      {"campana_id": 12, "slug": "00-conceptos", "pk@/noticias/": 40, "pk": 3}
                    «nombre@/prefijo/» manda sobre «nombre» en las rutas que empiezan por ese prefijo
Escribe:
  urls_proyecto.json   cada patrón con su vista y nombre
  sondeo.json          cada GET: estado, tipo, redirección, plantillas, bytes
  rutas_propuestas.json        {nombre: url} de lo que es pantalla (200 + HTML)
  rutas_excluidas_propuestas.json  {url: motivo} del resto: API JSON, solo POST (405), redirección, descarga, error…
  parametros_sin_valor.json    los parámetros que no estaban en parametros.json (se probaron con 1)

Cada GET va en una transacción que se deshace (nada de lo que haga la vista queda en la base), con
threading.Thread.start anulado (ninguna vista lanza trabajo en segundo plano) y restaurando las cookies (una ruta de
«salir» no cierra la sesión del resto). Las propuestas se revisan a mano: variantes por parámetros de la URL (?estado=…,
?q=…), estados vacíos (otro modo de sesión) y pantallas que solo salen tras un POST no las ve un GET.

Códigos de salida: 0 hecho; 1 hay rutas que fallan (excepción, 5xx o sin respuesta); 2 falta un fichero o un módulo;
3 rutas sin sondear por el tope global (manda sobre el 1); 4 falló. Un error de Django antes de llegar a la
herramienta sale con el código que dé Django.
"""
import sys as _sys

for _f in (_sys.stdout, _sys.stderr):
    try:
        _f.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
if any(_a in ("-h", "--help") for _a in _sys.argv[1:]):
    print(__doc__)
    raise SystemExit(0)
import copy
import json
import re
import sys
import threading
import time
from collections import Counter
from pathlib import Path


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

from django.db import transaction
from django.test import Client
from django.test.utils import setup_test_environment
from django.urls import URLPattern, URLResolver, get_resolver

argv = sys.argv[1:]
AQUI = Path(argv[0] if argv else ".").resolve()
con_admin = "--admin" in argv
modo = argv[argv.index("--modo") + 1] if "--modo" in argv else None
TOPE_PAGINA = float(argv[argv.index("--tope-pagina") + 1]) if "--tope-pagina" in argv else 30.0
TOPE_GLOBAL = float(argv[argv.index("--tope-global") + 1]) if "--tope-global" in argv else 1800.0
T0 = time.time()
setup_test_environment()
_arrancar_hilo = threading.Thread.start         # el de verdad, para el tope por página
threading.Thread.start = lambda self: None

sesiones = json.loads((AQUI / "sesiones.json").read_text(encoding="utf-8-sig")) if (AQUI / "sesiones.json").exists() else {}
parametros = json.loads((AQUI / "parametros.json").read_text(encoding="utf-8-sig")) if (AQUI / "parametros.json").exists() else {}

# 1. los patrones
filas = []


def recorrer(patrones, prefijo="", ns=""):
    for p in patrones:
        if isinstance(p, URLResolver):
            recorrer(p.url_patterns, prefijo + str(p.pattern), ns + (p.namespace + ":" if p.namespace else ""))
        elif isinstance(p, URLPattern):
            cb = p.callback
            clase = getattr(cb, "view_class", None)
            vista = f"{clase.__module__}.{clase.__name__}" if clase else f"{cb.__module__}.{getattr(cb, '__name__', '?')}"
            filas.append({"ruta": "/" + prefijo + str(p.pattern), "nombre": ns + (p.name or ""), "vista": vista})


recorrer(get_resolver().url_patterns)
(AQUI / "urls_proyecto.json").write_text(json.dumps(filas, ensure_ascii=False, indent=1), encoding="utf-8")

# 2. parámetros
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
    if ruta.startswith("/^") or re.search(r"[\\(\[?*+]", ruta.replace("<", "").replace(">", "")):
        return None                                  # patrones con expresión regular: a mano
    return re.sub(r"<(?:(\w+):)?(\w+)>", lambda m: str(valor(ruta, m.group(2))), ruta)


# 3. sesión
def cliente(pasos):
    c = Client(HTTP_HOST="127.0.0.1")
    for p in pasos:
        if "get" in p:
            c.get(p["get"])
        elif "post_json" in p:
            c.post(p["post_json"], data=json.dumps(p.get("cuerpo", {})), content_type="application/json")
        else:
            c.post(p["post"], p.get("campos", {}))
    return c


nombre_modo = modo or sesiones.get("principal")
principal = cliente(sesiones.get("modos", {}).get(nombre_modo, []))


def pedir(c, url):
    """El GET en un hilo propio, en una transacción que se deshace; si pasa de TOPE_PAGINA, queda «sin respuesta»
    (el hilo se abandona: su transacción puede bloquear las siguientes si tenía filas bloqueadas)."""
    galletas = copy.deepcopy(c.cookies)
    caja = {}

    def trabajo():
        from django.db import connection
        try:
            with transaction.atomic():
                try:
                    r = c.get(url)
                    caja["fila"] = {"estado": r.status_code, "tipo": r.get("Content-Type", "").split(";")[0],
                                    "redirige": r.get("Location", ""),
                                    "adjunto": "attachment" in r.get("Content-Disposition", ""),
                                    "plantillas": [t.name for t in (r.templates or []) if t.name][:4],
                                    "bytes": len(r.content) if not getattr(r, "streaming", False) else -1}
                except Exception as e:  # noqa: BLE001
                    caja["fila"] = {"estado": "excepción", "error": f"{type(e).__name__}: {str(e)[:200]}"}
                transaction.set_rollback(True)
        except Exception as e:  # noqa: BLE001
            caja.setdefault("fila", {"estado": "excepción", "error": f"{type(e).__name__}: {str(e)[:200]}"})
        finally:
            connection.close()

    try:
        h = threading.Thread(target=trabajo, daemon=True)
        _arrancar_hilo(h)
        h.join(TOPE_PAGINA)
        if h.is_alive():
            return {"estado": "sin respuesta", "error": f"sin respuesta en {TOPE_PAGINA:g} s"}
        return caja["fila"]
    finally:
        c.cookies = galletas


# 4. sondeo y clasificación
sondeo, propuestas, excluidas, no_sondeadas = [], {}, {}, []
for k, f in enumerate(filas, 1):
    if k % 100 == 0:
        print(f"  {k}/{len(filas)} ({round(time.time() - T0)} s)", flush=True)
    if f["ruta"].startswith("/admin/") and not con_admin:
        continue
    url = concreta(f["ruta"])
    if not url:
        excluidas[f["ruta"]] = "patrón con expresión regular: completar a mano"
        continue
    if time.time() - T0 > TOPE_GLOBAL:
        no_sondeadas.append(url)
        continue
    r = pedir(principal, url)
    fila = dict(f, url=url, **r)
    sondeo.append(fila)
    tipo = r.get("tipo", "")
    if r["estado"] == 200 and "html" in tipo and not r.get("adjunto"):
        nombre = (f["nombre"] or f["ruta"].strip("/").replace("/", "_") or "inicio").replace(":", "__").replace("-", "_")
        while nombre in propuestas:
            nombre += "_2"
        propuestas[nombre] = url
    elif r["estado"] == 200 and "json" in tipo:
        excluidas[url] = "API JSON"
    elif r["estado"] == 405:
        excluidas[url] = "solo POST (405)"
    elif r["estado"] in (301, 302, 303, 307, 308):
        excluidas[url] = f"redirige a {r['redirige']} (¿acción por GET, vista obsoleta o falta sesión o selección?)"
    elif r.get("adjunto") or r.get("bytes") == -1 or (r["estado"] == 200 and "html" not in tipo):
        excluidas[url] = f"descarga o fichero ({tipo or 'streaming'})"
    else:
        excluidas[url] = f"falla: {r.get('estado')} {r.get('error', '')}".strip()

(AQUI / "sondeo.json").write_text(json.dumps(sondeo, ensure_ascii=False, indent=1), encoding="utf-8")
(AQUI / "rutas_propuestas.json").write_text(json.dumps(propuestas, ensure_ascii=False, indent=1), encoding="utf-8")
(AQUI / "rutas_excluidas_propuestas.json").write_text(json.dumps(excluidas, ensure_ascii=False, indent=1), encoding="utf-8")
(AQUI / "parametros_sin_valor.json").write_text(json.dumps(dict(sin_valor), ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(filas)} patrones; sondeados {len(sondeo)} con la sesión «{nombre_modo}»")
print(f"  pantallas propuestas: {len(propuestas)}; excluidas: {len(excluidas)}")
print("  excluidas por motivo: " + ", ".join(f"{m} {n}" for m, n in Counter(
    re.sub(r" a .*| \(.*|: .*", "", v) for v in excluidas.values()).most_common()))
if sin_valor:
    print(f"  parámetros sin valor en parametros.json (probados con 1): {', '.join(sorted(sin_valor))}")
fallos = [s for s in sondeo if s["estado"] in ("excepción", "sin respuesta")
          or (isinstance(s["estado"], int) and s["estado"] >= 500)]
for s in fallos[:15]:
    print(f"  ✗ {s['url']}: {s['estado']} {s.get('error', '')[:120]}")
if no_sondeadas:
    (AQUI / "rutas_no_sondeadas.json").write_text(json.dumps(no_sondeadas, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  ⚠ NO sondeadas por el tope global ({TOPE_GLOBAL:g} s): {len(no_sondeadas)}; ni pantallas ni excluidas",
          flush=True)
    raise SystemExit(3)
if fallos:
    raise SystemExit(1)                  # rutas que fallan (excepción o 5xx)
