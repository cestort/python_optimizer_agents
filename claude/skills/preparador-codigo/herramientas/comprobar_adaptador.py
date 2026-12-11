"""Comprueba un adaptador antes de dárselo a los agentes de código: arranca el servidor, abre las sesiones y pide cada
ruta de rutas.json por HTTP (sin navegador), como la pedirán la red de pruebas y el verificador.

Uso:
  comprobar_adaptador.py --adaptador adaptador.py [--salida comprobacion.json] [--paralelo N] [--tope-ruta S]
                         [--tope-global S] [--repetir] [patrón ...]
  comprobar_adaptador.py --autoprueba

Para cada ruta de adaptador.rutas() (o paginas(), en un adaptador de interfaz), con la sesión de su modo
(adaptador.pedir(), o las cookies de adaptador.sesion()):
- estado: 200, o el de ESTADOS_ESPERADOS ({"usuarios__anonimo": 401}); un 3xx no esperado es un fallo (una sesión
  que no entra suele acabar redirigida al acceso);
- tipo: HTML o JSON (otro tipo se anota, no falla);
- ni página de depuración (traza de Django, Werkzeug, Starlette) ni cuerpo vacío;
- con --repetir, cada ruta dos veces: lo que cambia entre las dos (quitando el RUIDO del adaptador) se anota como
  «cambia sola»: la red de pruebas tendrá que normalizarlo en sus instantáneas;
- variantes: «base__variante» con la misma respuesta que «base» se avisa (el modo de sesión no cambia nada).
Y además: que el servidor arranca, que se para al terminar y el puerto queda libre.
Lo que no se pudo pedir por el tope queda «sin comprobar» y NUNCA cuenta como bien.
Códigos de salida: 0 bien; 1 alguna ruta falla o el servidor no se para; 2 uso incorrecto; 3 rutas sin comprobar
(manda sobre el 1); 4 el servidor no arranca o una sesión no entra.
"""
import argparse
import hashlib
import importlib.util
import json
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VERSION = "2.0"
for _f in (sys.stdout, sys.stderr):
    try:
        _f.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

DEPURACION = ("Traceback (most recent call last)", "Exception Value:", "Server Error (500)", "Werkzeug Debugger",
              "jinja2.exceptions", "Internal Server Error", "<title>500")


def _casa(nombre, patron):
    return nombre == patron or (patron.endswith("*") and nombre.startswith(patron[:-1]))


def esperado_de(esperados, nombre):
    casan = [p for p in esperados if _casa(nombre, p)]
    return esperados[max(casan, key=lambda p: (p == nombre, len(p)))] if casan else 200


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def pedir_con(adaptador, nombre, url, tope):
    """(estado, cabeceras, cuerpo) con la sesión del modo de esa ruta, sin seguir redirecciones."""
    if hasattr(adaptador, "pedir"):
        return adaptador.pedir(nombre, tope=tope)
    modo = adaptador.modo_de(nombre) if hasattr(adaptador, "modo_de") else None
    h = {}
    if hasattr(adaptador, "sesion") and modo:
        s = adaptador.sesion(modo)
        h.update(s.get("cabeceras", {}))
        if s.get("cookies"):
            h["Cookie"] = "; ".join(f"{k}={v}" for k, v in s["cookies"].items())
    elif hasattr(adaptador, "_cookies") and modo:           # adaptador de interfaz (cookies para Playwright)
        h["Cookie"] = "; ".join(f"{c['name']}={c['value']}" for c in adaptador._cookies.get(modo, []))
    try:
        r = urllib.request.build_opener(_SinRedireccion).open(urllib.request.Request(url, headers=h), timeout=tope)
        return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def normalizar(cuerpo, ruido):
    texto = cuerpo.decode("utf-8", "replace")
    for nombre, patron in (ruido or {}).items():
        texto = re.sub(patron, f"<{nombre}>", texto)
    return texto


def comprobar(adaptador, rutas, tope, repetir, paralelo, tope_global, inicio):
    esperados = getattr(adaptador, "ESTADOS_ESPERADOS", {}) or {}
    ruido = getattr(adaptador, "RUIDO", None) or getattr(adaptador, "RUIDO_HTML", None) or {}

    def una(par):
        nombre, url = par
        fila = {"ruta": nombre, "url": url}
        if time.time() - inicio > tope_global:
            fila["no_comprobada"] = f"tope global de {tope_global:g} s agotado"
            fila["problemas"] = [fila["no_comprobada"]]
            return fila
        t0 = time.time()
        esperado = esperado_de(esperados, nombre)
        try:
            estado, cab, cuerpo = pedir_con(adaptador, nombre, url, tope)
            fila.update(estado=estado, tipo=(cab.get("Content-Type") or cab.get("content-type") or "").split(";")[0],
                        bytes=len(cuerpo), redirige=cab.get("Location") or cab.get("location"))
            texto = normalizar(cuerpo, ruido)
            fila["huella"] = hashlib.sha256(texto.encode()).hexdigest()[:16]
            fila["depuracion"] = next((d for d in DEPURACION if d in texto), "")
            if repetir:
                _, _, cuerpo2 = pedir_con(adaptador, nombre, url, tope)
                fila["cambia_sola"] = normalizar(cuerpo2, ruido) != texto
        except Exception as e:  # noqa: BLE001
            fila["error"] = f"{type(e).__name__}: {str(e)[:160]}"
        fila["segundos"] = round(time.time() - t0, 2)
        p = []
        if fila.get("error"):
            p.append(fila["error"])
        elif fila["estado"] != esperado:
            p.append(f"estado {fila['estado']}" + (f" (se esperaba {esperado})" if esperado != 200 else "")
                     + (f" → {fila['redirige']}" if fila.get("redirige") else ""))
        if fila.get("depuracion") and esperado < 500:
            p.append(f"página de depuración ({fila['depuracion']})")
        if not fila.get("error") and fila.get("bytes") == 0 and esperado not in (204, 304):
            p.append("cuerpo vacío")
        fila["problemas"] = p
        return fila

    with ThreadPoolExecutor(max(1, paralelo)) as ex:
        filas = list(ex.map(una, rutas))
    return filas


def puerto_libre(adaptador):
    base = getattr(adaptador, "BASE", "")
    p = urllib.parse.urlparse(base).port if base else None
    if not p:
        return None
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", p)) != 0


def informe(adaptador, filas, inicio, salida, opciones):
    libre = puerto_libre(adaptador)
    por_nombre = {f["ruta"]: f for f in filas}
    iguales = []
    for f in filas:
        if "__" in f["ruta"]:
            base = f["ruta"].rsplit("__", 1)[0]
            if base in por_nombre and f.get("huella") and f.get("huella") == por_nombre[base].get("huella"):
                iguales.append(f"{f['ruta']} = {base}")
    malas = [f for f in filas if f["problemas"] and not f.get("no_comprobada")]
    sin = [f for f in filas if f.get("no_comprobada")]
    cambian = [f["ruta"] for f in filas if f.get("cambia_sola")]
    tipos = {}
    for f in filas:
        tipos[f.get("tipo") or "?"] = tipos.get(f.get("tipo") or "?", 0) + 1
    print(f"{len(filas)} rutas en {round(time.time() - inicio)} s · tipos {tipos} · con problemas {len(malas)} · "
          f"sin comprobar {len(sin)}" + (f" · cambian solas {len(cambian)}" if opciones.get("repetir") else ""))
    for f in malas[:40]:
        print(f"  ✗ {f['ruta']}: {'; '.join(f['problemas'])}")
    for x in cambian[:20]:
        print(f"  ~ cambia sola entre dos peticiones: {x} (normalízalo en RUIDO o en las instantáneas)")
    for x in iguales[:20]:
        print(f"  ≈ variante igual que su base: {x}")
    if libre is False:
        print("  ✗ el servidor sigue escuchando después de parar()")
    elif libre:
        print("  ✓ el servidor se paró y el puerto quedó libre")
    if salida:
        Path(salida).write_text(json.dumps({"version": VERSION, "filas": filas, "puerto_libre_al_final": libre,
                                            "variantes_iguales_a_la_base": iguales, "cambian_solas": cambian,
                                            "no_comprobadas": [f["ruta"] for f in sin], "opciones": opciones},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
    if sin:
        print(f"Código de salida 3: {len(sin)} rutas sin comprobar; no cuentan como bien.")
        return 3
    return 1 if malas or libre is False else 0


def autoprueba():
    """Un adaptador sintético en memoria (sin servidor): rutas que deben pasar y rutas que deben fallar."""
    import types
    respuestas = {
        "/bien": (200, {"Content-Type": "application/json"}, b'{"a": 1}'),
        "/html": (200, {"Content-Type": "text/html"}, b"<html><body>hola</body></html>"),
        "/privada": (401, {"Content-Type": "application/json"}, b'{"detail": "no"}'),
        "/redirige": (302, {"Location": "/acceso"}, b""),
        "/traza": (200, {"Content-Type": "text/html"}, b"<pre>Traceback (most recent call last):</pre>"),
        "/vacia": (200, {"Content-Type": "application/json"}, b""),
        "/reloj": None,
    }
    contador = {"n": 0}

    def pedir(nombre, tope=30):
        ruta = ad.RUTAS[nombre]
        if ruta == "/reloj":
            contador["n"] += 1
            return 200, {"Content-Type": "application/json"}, f'{{"n": {contador["n"]}}}'.encode()
        return respuestas[ruta]

    ad = types.SimpleNamespace(
        RUTAS={"bien": "/bien", "html": "/html", "privada__anonimo": "/privada", "redirige": "/redirige",
               "traza": "/traza", "vacia": "/vacia", "reloj": "/reloj", "bien__copia": "/bien"},
        ESTADOS_ESPERADOS={"privada__anonimo": 401}, RUIDO={}, BASE="", pedir=pedir)
    filas = comprobar(ad, [(n, n) for n in ad.RUTAS], 5, True, 1, 60, time.time())
    f = {x["ruta"]: x for x in filas}
    casos = [
        ("200 JSON pasa", not f["bien"]["problemas"]), ("200 HTML pasa", not f["html"]["problemas"]),
        ("401 esperado pasa", not f["privada__anonimo"]["problemas"]),
        ("una redirección no esperada falla", bool(f["redirige"]["problemas"])),
        ("una traza de depuración falla", bool(f["traza"]["problemas"])),
        ("un cuerpo vacío falla", bool(f["vacia"]["problemas"])),
        ("lo que cambia solo se anota", f["reloj"].get("cambia_sola") is True and not f["bien"].get("cambia_sola")),
    ]
    fallos = sum(1 for _, ok in casos if not ok)
    for n, ok in casos:
        print(f"  {'✓' if ok else '✗'} {n}")
    print("autoprueba de comprobar_adaptador:", "BIEN" if not fallos else f"FALLA ({fallos})")
    return 0 if not fallos else 4


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--adaptador")
    ap.add_argument("--salida")
    ap.add_argument("--paralelo", type=int, default=3)
    ap.add_argument("--tope-ruta", type=float, default=30)
    ap.add_argument("--tope-global", type=float, default=1800)
    ap.add_argument("--repetir", action="store_true")
    ap.add_argument("--autoprueba", action="store_true")
    ap.add_argument("patrones", nargs="*")
    a = ap.parse_args()
    if a.autoprueba:
        return autoprueba()
    if not a.adaptador:
        ap.print_usage()
        return 2
    spec = importlib.util.spec_from_file_location("adaptador_proyecto", Path(a.adaptador).resolve())
    adaptador = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adaptador)
    listar = getattr(adaptador, "rutas", None) or adaptador.paginas
    rutas = listar(a.patrones)
    inicio = time.time()
    print(f"{len(rutas)} rutas · {min(3, a.paralelo)} a la vez · estados esperados "
          f"{len(getattr(adaptador, 'ESTADOS_ESPERADOS', {}) or {})}", flush=True)
    if hasattr(adaptador, "arrancar"):
        try:
            adaptador.arrancar()
        except SystemExit as e:
            if e.code in (None, 0, 2, 3, 4):
                raise
            print(e.code if isinstance(e.code, str) else f"el adaptador cortó al arrancar ({e.code})", file=sys.stderr)
            return 4
    print(f"servidor arriba en {round(time.time() - inicio)} s", flush=True)
    try:
        filas = comprobar(adaptador, rutas, a.tope_ruta, a.repetir, min(3, a.paralelo), a.tope_global, inicio)
    finally:
        if hasattr(adaptador, "parar"):
            adaptador.parar()
    time.sleep(1)
    return informe(adaptador, filas, inicio, a.salida, {"tope_ruta": a.tope_ruta, "tope_global": a.tope_global,
                                                        "paralelo": min(3, a.paralelo), "repetir": a.repetir})


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(4)
