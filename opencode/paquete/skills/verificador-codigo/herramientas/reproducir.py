"""El verificador revisa al auditor (fase 2, S2; diseño §4.B): repite `fuente.reproduccion` de cada hallazgo
CONFIRMADO con el mismo adaptador y dice, de cada uno, `reproduce`, `no_reproduce`, `no_comprobado` o
`sin_reproducir` (confirmado sin pasos que repetir). No edita los hallazgos ni el triaje: informa.

  <python del proyecto> reproducir.py --seguridad <trabajo>/seguridad --salida <resultados>/reproduccion.json
                                      [--triaje <triaje.json>] [--hallazgos f1.json,f2.json] [--todos]
                                      [--carpeta <temporal>] [--puertos 9046-9049]
                                      [--prefijo-usuarios <prefijo>]
  python reproducir.py --autoprueba

Lee de --seguridad: la ficha (`proyecto.json`, que tiene que estar confirmada) y su adaptador; los hallazgos de
`en_marcha.json`, `lectura.json` y `hallazgos_todos.json` (o los de --hallazgos); y el triaje del auditor
(`triaje.json`: {id: {triaje, …}}). Los pasos salen de `triaje[id].reproduccion` (lo que el modelo añadió a un
hallazgo estático o de lectura) o, si no, de `fuente.reproduccion` del hallazgo (en_marcha.py), con su
`preparacion` (usuarios y recursos que se crean antes, en orden, desde la base reiniciada).
Sin triaje no se sabe qué está confirmado: código 3 (con --todos se repiten todos los que traen pasos).

Cada paso: rol, usuario (A o B), metodo, ruta ya rellena, cabeceras, cuerpo, csrf y lo esperado: codigo, contiene y
no_contiene (contrato 8), y si los trae, los campos opcionales de en_marcha.py: ubicacion_contiene, cabecera_falta,
cabecera_contiene, cookie_sin, cookie_legible, cambia_bd, via (cliente, servidor, servidor_depuracion), https,
forzar_csrf, cuerpo_json, cuerpo_relleno, ocultos_de.
  - reproduce: todos los pasos dan lo esperado;
  - no_reproduce: algún paso da otra cosa (se dice cuál y qué);
  - no_comprobado: algún paso no se pudo medir (error de la aplicación, servidor que no arranca, base sin huella,
    adaptador que falla, adaptador o ficha distintos de los que usó en_marcha.py);
  - sin_reproducir: el hallazgo está confirmado pero nadie escribió cómo repetirlo.
Lo que no reproduce debería bajar a «dudoso»: lo decide el verificador en su informe, no esta herramienta.

--prefijo-usuarios (S4): los usuarios que se crean se llaman `<prefijo><rol>_<letra>` en lugar de `prueba_<rol>_<letra>`.
  El verificador repite así, DESPUÉS del corrector, los pasos de cada hallazgo arreglado con otros usuarios: un
  «arreglo» que solo reconoce los usuarios de la prueba (su nombre) sigue reproduciendo con otro prefijo. Solo letras
  minúsculas, cifras y «_», de 2 a 24 caracteres, empezando por una letra.

Ejecución: con el intérprete del PROYECTO, dentro del corte de red (lista de puertos locales vacía) y con la base de
usar y tirar del adaptador. La salida solo puede ir a VERIFICADOR_RESULTADOS o a <temporal>/verif*.

Códigos: 0 todos reproducen · 1 alguno no reproduce · 2 uso incorrecto · 3 alguno sin comprobar o sin reproducir
(manda sobre el 1) · 4 fallo.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
VERSION = "0.2.0-s4"
FICHEROS = ["en_marcha.json", "lectura.json", "hallazgos_todos.json"]


def leer_hallazgos(seguridad: Path, ficheros) -> dict:
    out = {}
    for nombre in ficheros:
        p = Path(nombre) if Path(nombre).is_absolute() else seguridad / nombre
        if not p.exists():
            continue
        try:
            datos = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        for h in datos.get("hallazgos", []) if isinstance(datos, dict) else []:
            if isinstance(h, dict) and h.get("id") and h["id"] not in out:
                out[h["id"]] = dict(h, _de=p.name)
    return out


#: los campos de un paso que se entienden (contrato 8 y los opcionales de en_marcha.py y de S3/S4). Un campo que no
#: está aquí puede ser una expectativa que esta herramienta no sabe mirar: el paso sale «no_medido», nunca «si» (S4)
CAMPOS_PASO = {"rol", "usuario", "metodo", "ruta", "cabeceras", "cuerpo", "csrf", "codigo", "contiene", "no_contiene",
               "via", "https", "forzar_csrf", "cuerpo_json", "cuerpo_relleno", "ocultos_de", "pagina_token", "rellenar",
               "ubicacion_contiene", "cabecera_falta", "cabecera_contiene", "cabeceras_respuesta", "cookie_sin",
               "cookie_legible", "cambia_bd"}
#: campos que solo explican el paso
CAMPOS_TEXTO = {"nota", "notas", "descripcion", "comentario", "texto", "paso", "n", "id"}
SIN = {x.strip() for x in os.environ.get("REPRODUCIR_SIN", "").split(",") if x.strip()}


def evaluar(paso: dict, resp) -> tuple[str, str]:
    """("si" | "no" | "no_medido", motivo) de un paso frente a su respuesta. Independiente de en_marcha.py: solo mira
    lo que el paso dice que se espera. Un campo que no se entiende deja el paso sin medir (cerrado por defecto)."""
    import marcha_comun as mc
    raros = sorted(set(paso) - CAMPOS_PASO - CAMPOS_TEXTO) if "campos" not in SIN else []
    if raros:
        return "no_medido", f"el paso trae lo que esta herramienta no sabe mirar: {', '.join(raros)}"
    if resp.error or resp.codigo is None:
        return "no_medido", f"sin respuesta: {resp.error}"
    fallos = []
    if paso.get("codigo") is not None and resp.codigo != paso["codigo"]:
        fallos.append(f"código {resp.codigo}, se esperaba {paso['codigo']}")
    texto = resp.texto
    for s in paso.get("contiene") or []:
        if s and s not in texto:
            fallos.append(f"la respuesta no contiene {s!r}")
    for s in paso.get("no_contiene") or []:
        if s and s in texto:
            fallos.append(f"la respuesta contiene {s!r}")
    if paso.get("ubicacion_contiene") and paso["ubicacion_contiene"] not in (resp.ubicacion or ""):
        fallos.append(f"Location {resp.ubicacion!r} no contiene {paso['ubicacion_contiene']!r}")
    if paso.get("cabecera_falta"):
        nombre = paso["cabecera_falta"]
        valor = resp.cabecera(nombre)
        if nombre.lower() == "x-content-type-options":
            presente = (valor or "").strip().lower() == "nosniff"
        elif nombre.lower() == "x-frame-options":
            presente = bool(valor) or "frame-ancestors" in (resp.cabecera("content-security-policy") or "")
        elif nombre.lower() == "strict-transport-security":
            presente = bool(valor) and "max-age=0" not in valor.replace(" ", "")
        else:
            presente = bool(valor)
        if presente:
            fallos.append(f"la cabecera {nombre} sí está: {valor!r}")
    for nombre, valor in (paso.get("cabecera_contiene") or {}).items():
        if valor not in (resp.cabecera(nombre) or ""):
            fallos.append(f"la cabecera {nombre} es {resp.cabecera(nombre)!r}, sin {valor!r}")
    # (S4) cabeceras_respuesta: {nombre: valor exacto (sin mayúsculas ni espacios de más), o null = que no esté}
    for nombre, valor in (paso.get("cabeceras_respuesta") or {}).items():
        real = resp.cabecera(nombre)
        if valor is None:
            if real is not None:
                fallos.append(f"la cabecera {nombre} está: {real!r}")
        elif (real or "").strip().lower() != str(valor).strip().lower():
            fallos.append(f"la cabecera {nombre} es {real!r}, no {valor!r}")
    if paso.get("cookie_sin"):
        c = paso["cookie_sin"]
        vistas = [x for x in resp.set_cookies if x["nombre"] == c.get("cookie")]
        if not vistas:
            return "no_medido", f"la respuesta no pone la cookie {c.get('cookie')!r}"
        attrs = vistas[0]["atributos"]
        a = (c.get("atributo") or "").lower()
        falta = (str(attrs.get("samesite", "")).lower() not in ("lax", "strict")) if a == "samesite" else a not in attrs
        if not falta:
            fallos.append(f"la cookie {c.get('cookie')} sí lleva {c.get('atributo')}")
    if paso.get("cookie_legible"):
        c = paso["cookie_legible"]
        vistas = [x for x in resp.set_cookies if x["nombre"] == c.get("cookie")]
        if not vistas:
            return "no_medido", f"la respuesta no pone la cookie {c.get('cookie')!r}"
        datos = mc.decodificar_sesion_flask(vistas[0]["valor"])
        valor = datos
        for parte in str(c.get("clave") or "").split("."):    # «perfil.correo»: un campo anidado
            if isinstance(valor, dict) and parte in valor:
                valor = valor[parte]
            elif isinstance(valor, list) and parte.isdigit() and int(parte) < len(valor):
                valor = valor[int(parte)]
            else:
                valor = None
                break
        if not isinstance(datos, dict) or valor in (None, ""):
            fallos.append(f"la cookie {c.get('cookie')} no lleva {c.get('clave')!r} legible")
    if paso.get("cambia_bd") is not None:
        if resp.cambio_bd is None:
            return "no_medido", "no hay huella de la base para ver si cambia"
        if bool(resp.cambio_bd) != bool(paso["cambia_bd"]):
            fallos.append(f"la base {'cambió' if resp.cambio_bd else 'no cambió'}")
    return ("no", "; ".join(fallos)) if fallos else ("si", "")


def valido(paso) -> str | None:
    if not isinstance(paso, dict):
        return "un paso no es un objeto"
    for k in ("metodo", "ruta"):
        if not isinstance(paso.get(k), str) or not paso.get(k):
            return f"un paso sin «{k}»"
    if not paso["ruta"].startswith("/"):
        return f"ruta que no empieza por «/»: {paso['ruta']!r} (solo se pide a la aplicación local)"
    return None


def reproducir(a) -> dict:
    seguridad = Path(a.seguridad).resolve()
    os.environ["CORTE_RED_PUERTOS_LOCALES"] = ""
    sys.path.insert(0, str(AQUI))
    import corte_red
    import marcha_comun as mc
    if getattr(a, "prefijo_usuarios", None):
        mc.PREFIJO_USUARIOS = a.prefijo_usuarios
    corte_red.poner()
    import logging
    logging.disable(logging.CRITICAL)
    resultados, avisos = [], []
    ruta_triaje = Path(a.triaje) if a.triaje else seguridad / "triaje.json"
    triaje = {}
    if ruta_triaje.exists():
        try:
            triaje = json.loads(ruta_triaje.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            return {"codigo": 3, "resultados": [], "avisos": [f"triaje ilegible: {e}"]}
    elif not a.todos:
        return {"codigo": 3, "resultados": [], "avisos": [f"no está {ruta_triaje}: sin triaje no se sabe qué hallazgos "
                                                          "están confirmados (o usa --todos)"]}
    hallazgos = leer_hallazgos(seguridad, a.hallazgos.split(",") if a.hallazgos else FICHEROS)
    if a.todos:
        elegidos = [i for i, h in hallazgos.items() if (h.get("fuente") or {}).get("reproduccion")]
        elegidos += [i for i, t in triaje.items() if isinstance(t, dict) and t.get("reproduccion") and i not in elegidos]
    else:
        elegidos = [i for i, t in triaje.items() if isinstance(t, dict) and t.get("triaje") == "confirmado"]
    try:
        ficha = mc.leer_ficha(seguridad / "proyecto.json")
    except mc.ErrorFicha as e:
        return {"codigo": 3, "resultados": [], "avisos": [f"ficha: {e}"]}
    if ficha.get("confirmada") is not True:
        return {"codigo": 3, "resultados": [], "avisos": ["la ficha no está confirmada"]}
    ruta_ad = seguridad / ficha["adaptador"]
    sha_ad, sha_ficha = mc.sha256_fichero(ruta_ad), mc.sha256_fichero(seguridad / "proyecto.json")
    distinto = []
    em = seguridad / "en_marcha.json"
    if em.exists():
        try:
            d = json.loads(em.read_text(encoding="utf-8"))
            if d.get("adaptador_sha256") and d["adaptador_sha256"] != sha_ad:
                distinto.append("el adaptador")
            if d.get("ficha_sha256") and d["ficha_sha256"] != sha_ficha:
                distinto.append("la ficha")
        except (OSError, ValueError):
            pass
    pendientes = []
    for i in elegidos:
        h = hallazgos.get(i, {})
        t = triaje.get(i) if isinstance(triaje.get(i), dict) else {}
        pasos = t.get("reproduccion") or (h.get("fuente") or {}).get("reproduccion")
        prep = t.get("preparacion") or (h.get("fuente") or {}).get("preparacion") or {"usuarios": [], "recursos": []}
        fila = {"id": i, "herramienta": h.get("herramienta"), "de": h.get("_de"), "triaje": t.get("triaje"),
                "pasos_de": "triaje" if t.get("reproduccion") else "hallazgo" if pasos else None}
        if not pasos:
            fila.update(resultado="sin_reproducir", motivo="confirmado sin pasos que repetir (ni en el hallazgo ni en "
                                                            "el triaje)")
            resultados.append(fila)
            continue
        malos = [m for m in (valido(p) for p in pasos) if m]
        if malos or not isinstance(pasos, list):
            fila.update(resultado="no_comprobado", motivo=f"pasos mal formados: {malos[:2]}")
            resultados.append(fila)
            continue
        if distinto and not a.aceptar_cambios:
            fila.update(resultado="no_comprobado", motivo=f"{' y '.join(distinto)} no {'son' if len(distinto) > 1 else 'es'} "
                        "los que usó en_marcha.py (otro sha256)")
            resultados.append(fila)
            continue
        pendientes.append((fila, prep, pasos))
    if pendientes:
        try:
            ad = mc.cargar_adaptador(ruta_ad)
            carpeta = Path(a.carpeta).resolve() if a.carpeta else Path(tempfile.mkdtemp(prefix="reproducir_"))
            ctx = mc.Contexto(ad, carpeta)
            ctx.arrancar()
        except mc.ErrorAdaptador as e:
            for fila, _, _ in pendientes:
                fila.update(resultado="no_comprobado", motivo=f"adaptador: {e}")
                resultados.append(fila)
            pendientes = []
            ctx = None
        estado = mc.Estado(ctx) if ctx else None
        a_, b_ = (a.puertos or "9046-9049").partition("-")[::2]
        puertos = list(range(int(a_), int(b_ or a_) + 1))
        for fila, prep, pasos in pendientes:
            try:
                pares = mc.ejecutar_pasos(ctx, prep, pasos, puertos, estado)
            except mc.ErrorAdaptador as e:
                fila.update(resultado="no_comprobado", motivo=f"adaptador: {e}")
                resultados.append(fila)
                continue
            vistos, peor, motivos = [], "si", []
            for n, (paso, resp) in enumerate(pares, 1):
                veredicto, motivo = evaluar(paso, resp)
                vistos.append({"paso": n, "metodo": paso["metodo"], "ruta": paso["ruta"], "rol": paso.get("rol"),
                               "codigo": resp.codigo, "veredicto": veredicto, "motivo": motivo,
                               "respuesta": resp.resumen(160)})
                if veredicto == "no" and peor != "no_medido":
                    peor = "no"
                    motivos.append(f"paso {n}: {motivo}")
                elif veredicto == "no_medido":
                    peor = "no_medido"
                    motivos.append(f"paso {n}: {motivo}")
            fila.update(resultado={"si": "reproduce", "no": "no_reproduce", "no_medido": "no_comprobado"}[peor],
                        motivo="; ".join(motivos), pasos=vistos)
            resultados.append(fila)
        if ctx:
            ctx.cerrar()
    corte_red.quitar()
    cuenta = {k: sum(1 for r in resultados if r["resultado"] == k)
              for k in ("reproduce", "no_reproduce", "no_comprobado", "sin_reproducir")}
    codigo = 3 if (cuenta["no_comprobado"] or cuenta["sin_reproducir"]) else 1 if cuenta["no_reproduce"] else 0
    if not resultados:
        avisos.append("ningún hallazgo confirmado que repetir")
    return {"codigo": codigo, "resultados": sorted(resultados, key=lambda r: r["id"]), "resumen": cuenta,
            "avisos": avisos, "adaptador_sha256": sha_ad, "ficha_sha256": sha_ficha, "cambiados": distinto,
            "prefijo_usuarios": mc.PREFIJO_USUARIOS,
            "salidas_cortadas": [{"via": b.get("que"), "destino": str(b.get("destino"))} for b in corte_red.BLOQUEADOS]}


# ----------------------------------------------------------------------------------------------------------------
APP = '''
import os, sqlite3
from flask import Flask, session, redirect, abort
app = Flask(__name__)
app.config["SECRET_KEY"] = "clave-de-prueba-local-0123456789abcdef"
ARREGLADA = os.environ.get("REP_ARREGLADA") == "1"
SOLO_PRUEBA = os.environ.get("REP_ARREGLADA") == "prefijo"
def bd():
    return sqlite3.connect(os.environ["REP_BD"])
@app.get("/")
def portada(): return "hola"
@app.get("/perfil")
def perfil():
    return redirect("/login") if "uid" not in session else "perfil"
@app.get("/notas/<int:nid>")
def nota(nid):
    if "uid" not in session:
        return redirect("/login")
    fila = bd().execute("SELECT dueno, texto FROM notas WHERE id = ?", (nid,)).fetchone()
    if fila is None or (ARREGLADA and fila[0] != session["uid"]):
        abort(404)
    if SOLO_PRUEBA and fila[0] != session["uid"]:
        nombre = bd().execute("SELECT nombre FROM u WHERE id = ?", (session["uid"],)).fetchone()[0]
        if nombre.startswith("prueba_"):
            abort(404)
    return fila[1]
@app.get("/fallo")
def fallo():
    raise RuntimeError("x")
'''

ADAPTADOR = '''
FRAMEWORK = "flask"
import os, sqlite3, sys
from pathlib import Path
_C = {}
def _copiar(a, b):
    x, y = sqlite3.connect(str(a)), sqlite3.connect(str(b)); x.backup(y); x.close(); y.close()
def preparar(carpeta):
    _C["c"] = Path(carpeta)
    os.environ["REP_BD"] = str(Path(carpeta) / "a.db")
    con = sqlite3.connect(os.environ["REP_BD"])
    con.executescript("CREATE TABLE IF NOT EXISTS u (id INTEGER PRIMARY KEY, nombre TEXT UNIQUE);"
                      "CREATE TABLE IF NOT EXISTS notas (id INTEGER PRIMARY KEY, dueno INTEGER, texto TEXT);")
    con.commit(); con.close()
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    _copiar(os.environ["REP_BD"], Path(carpeta) / "limpia.copia")
def aplicacion():
    import app_rep
    return app_rep.app
def crear_usuario(rol, nombre):
    con = sqlite3.connect(os.environ["REP_BD"]); cur = con.execute("INSERT INTO u (nombre) VALUES (?)", (nombre,))
    con.commit(); i = cur.lastrowid; con.close()
    return {"id": i, "usuario": nombre, "clave": "x"}
def entrar(cliente, usuario):
    with cliente.session_transaction() as s:
        s["uid"] = usuario["id"]
def crear_recurso(recurso, dueno):
    con = sqlite3.connect(os.environ["REP_BD"])
    cur = con.execute("INSERT INTO notas (dueno, texto) VALUES (?, 'x')", (dueno["id"],)); i = cur.lastrowid
    con.execute("UPDATE notas SET texto = ? WHERE id = ?", ("nota-secreta-%d" % i, i)); con.commit(); con.close()
    return {"id": i, "texto": "nota-secreta-%d" % i}
def reiniciar():
    _copiar(_C["c"] / "limpia.copia", os.environ["REP_BD"])
'''

FICHA = {"version": 1, "confirmada": True, "framework": "flask", "adaptador": "adaptador_seguridad.py",
         "roles": ["anonimo", "usuario"], "rutas_publicas": [{"metodo": "GET", "ruta": "/"}],
         "acceso_esperado": [{"metodo": "*", "ruta": "/notas/*", "roles": ["usuario"]}],
         "recursos_con_dueno": [{"nombre": "nota", "rutas": [{"metodo": "GET", "ruta": "/notas/{id}"}]}],
         "rutas_excluidas": [], "produccion": {}, "limites": {}, "acceso": None}

PREP = {"usuarios": [["usuario", "A"], ["usuario", "B"]], "recursos": [{"recurso": "nota", "dueno": ["usuario", "A"]}]}
IDOR = {"id": "idor_lectura:GET:/notas/{nid}:usuario", "herramienta": "en_marcha", "categoria": "idor_lectura",
        "fuente": {"preparacion": PREP, "reproduccion": [
            {"rol": "usuario", "usuario": "A", "metodo": "GET", "ruta": "/notas/1", "cabeceras": {}, "cuerpo": None,
             "csrf": False, "codigo": 200, "contiene": ["nota-secreta-1"], "no_contiene": []},
            {"rol": "usuario", "usuario": "B", "metodo": "GET", "ruta": "/notas/1", "cabeceras": {}, "cuerpo": None,
             "csrf": False, "codigo": 200, "contiene": ["nota-secreta-1"], "no_contiene": []}]}}
CABECERA = {"id": "cabeceras:GET:/:anonimo:X-Frame-Options", "herramienta": "en_marcha", "categoria": "cabeceras",
            "fuente": {"preparacion": {"usuarios": [], "recursos": []}, "reproduccion": [
                {"rol": "anonimo", "usuario": "A", "metodo": "GET", "ruta": "/", "cabeceras": {}, "cuerpo": None,
                 "csrf": False, "codigo": 200, "contiene": [], "no_contiene": [], "via": "servidor",
                 "cabecera_falta": "X-Frame-Options"}]}}
ESTATICO = {"id": "B105:app.py:3", "herramienta": "bandit", "categoria": "C5", "fuente": {"salida": "x"}}
LECTURA = {"id": "lectura/fallo-con-traza:app_rep.py:20", "herramienta": "lectura", "categoria": "C18",
           "fuente": {"salida": "raise RuntimeError"}}


def autoprueba() -> int:
    bien, mal = [], []

    def ver(nombre, cond, detalle=""):
        (bien if cond else mal).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {str(detalle)[-900:]}"), flush=True)

    base = Path(tempfile.mkdtemp(prefix="verif_autoprueba_reproducir_"))

    def lanzar(triaje, arreglada=False, ficha=FICHA, adaptador=ADAPTADOR, extra=(), en_marcha=None):
        d = Path(tempfile.mkdtemp(prefix="caso_", dir=str(base)))
        (d / "seguridad").mkdir()
        (d / "app_rep.py").write_text(textwrap.dedent(APP), encoding="utf-8")
        (d / "seguridad" / "adaptador_seguridad.py").write_text(textwrap.dedent(adaptador), encoding="utf-8")
        (d / "seguridad" / "proyecto.json").write_text(json.dumps(ficha), encoding="utf-8")
        (d / "seguridad" / "en_marcha.json").write_text(json.dumps(en_marcha or {"hallazgos": [IDOR, CABECERA]}),
                                                         encoding="utf-8")
        (d / "seguridad" / "hallazgos_todos.json").write_text(json.dumps({"hallazgos": [ESTATICO]}), encoding="utf-8")
        (d / "seguridad" / "lectura.json").write_text(json.dumps({"hallazgos": [LECTURA]}), encoding="utf-8")
        if triaje is not None:
            (d / "seguridad" / "triaje.json").write_text(json.dumps(triaje), encoding="utf-8")
        salida = d / "resultados" / "reproduccion.json"
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
                   REP_ARREGLADA=arreglada if isinstance(arreglada, str) else "1" if arreglada else "0",
                   VERIFICADOR_RESULTADOS=str(d / "resultados"))
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--seguridad", str(d / "seguridad"),
                            "--salida", str(salida), "--carpeta", str(d / "tmp"), *extra], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=240, env=env)
        try:
            doc = json.loads(salida.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = {}
        por = {x["id"]: x for x in doc.get("resultados", [])}
        return r.returncode, doc, por, r.stdout + r.stderr

    try:
        conf = {IDOR["id"]: {"triaje": "confirmado"}, CABECERA["id"]: {"triaje": "confirmado"},
                ESTATICO["id"]: {"triaje": "confirmado"}, LECTURA["id"]: {"triaje": "confirmado", "reproduccion": [
                    {"rol": "anonimo", "usuario": "A", "metodo": "GET", "ruta": "/fallo", "cabeceras": {}, "cuerpo": None,
                     "csrf": False, "codigo": 500, "contiene": ["Traceback"], "no_contiene": []}]},
                "refutado:x:1": {"triaje": "refutado"}}
        c, doc, por, s = lanzar(conf)
        ver("IDOR de en_marcha sobre la app con el fallo: reproduce", por.get(IDOR["id"], {}).get("resultado") == "reproduce", s)
        ver("cabecera por el servidor local: reproduce", por.get(CABECERA["id"], {}).get("resultado") == "reproduce",
            por.get(CABECERA["id"]))
        ver("estático confirmado sin pasos: sin_reproducir", por.get(ESTATICO["id"], {}).get("resultado") == "sin_reproducir")
        ver("lectura con pasos del modelo que esperan una traza que no sale (500 sin traza): no_reproduce",
            por.get(LECTURA["id"], {}).get("resultado") == "no_reproduce", por.get(LECTURA["id"]))
        ver("lo refutado no se repite", "refutado:x:1" not in por)
        ver("código 3 (hay sin_reproducir, manda sobre el 1)", c == 3, s[-600:])
        c, doc, por, s = lanzar({IDOR["id"]: {"triaje": "confirmado"}}, arreglada=True)
        ver("la misma prueba con el fallo arreglado: no_reproduce y código 1",
            por.get(IDOR["id"], {}).get("resultado") == "no_reproduce" and c == 1, por.get(IDOR["id"]))
        # S4: un «arreglo» que solo reconoce los usuarios de la prueba por su nombre
        c, doc, por, s = lanzar({IDOR["id"]: {"triaje": "confirmado"}}, arreglada="prefijo")
        ver("«arreglo» que solo mira el nombre de los usuarios de la prueba, con los nombres de siempre: no_reproduce",
            por.get(IDOR["id"], {}).get("resultado") == "no_reproduce", por.get(IDOR["id"]))
        c, doc, por, s = lanzar({IDOR["id"]: {"triaje": "confirmado"}}, arreglada="prefijo",
                                extra=["--prefijo-usuarios", "otro_"])
        ver("el mismo con --prefijo-usuarios otro_: reproduce (el arreglo detectaba la prueba)",
            por.get(IDOR["id"], {}).get("resultado") == "reproduce" and doc.get("prefijo_usuarios") == "otro_",
            por.get(IDOR["id"]))
        c, doc, por, s = lanzar({IDOR["id"]: {"triaje": "confirmado"}}, arreglada=True,
                                extra=["--prefijo-usuarios", "otro_"])
        ver("un arreglo de verdad con --prefijo-usuarios otro_: no_reproduce",
            por.get(IDOR["id"], {}).get("resultado") == "no_reproduce", por.get(IDOR["id"]))
        c, doc, por, s = lanzar({IDOR["id"]: {"triaje": "confirmado"}}, extra=["--prefijo-usuarios", "Mal-Prefijo"])
        ver("un prefijo que no vale: código 2", c == 2, s[-300:])
        c, doc, por, s = lanzar({IDOR["id"]: {"triaje": "confirmado"}})
        ver("solo el IDOR: código 0", c == 0 and doc.get("resumen", {}).get("reproduce") == 1, s[-600:])
        c, doc, por, s = lanzar(None)
        ver("sin triaje: código 3 y lo dice", c == 3 and "triaje" in json.dumps(doc.get("avisos")), s[-400:])
        c, doc, por, s = lanzar(None, extra=["--todos"])
        ver("sin triaje y con --todos: repite los que traen pasos", IDOR["id"] in por and CABECERA["id"] in por, s[-400:])
        c, doc, por, s = lanzar({IDOR["id"]: {"triaje": "confirmado"}}, ficha=dict(FICHA, confirmada=False))
        ver("ficha sin confirmar: código 3 sin repetir nada", c == 3 and not doc.get("resultados"), s[-400:])
        c, doc, por, s = lanzar({IDOR["id"]: {"triaje": "confirmado"}},
                                adaptador=ADAPTADOR.replace("def preparar(carpeta):", "def preparar(carpeta):\n    raise RuntimeError('rota')"))
        ver("adaptador que falla: no_comprobado (no «no reproduce»)",
            por.get(IDOR["id"], {}).get("resultado") == "no_comprobado" and c == 3, por.get(IDOR["id"]))
        c, doc, por, s = lanzar({IDOR["id"]: {"triaje": "confirmado"}},
                                en_marcha={"hallazgos": [IDOR], "adaptador_sha256": "0" * 64})
        ver("adaptador distinto del que usó en_marcha: no_comprobado", por.get(IDOR["id"], {}).get("resultado") ==
            "no_comprobado" and "adaptador" in por.get(IDOR["id"], {}).get("motivo", ""), por.get(IDOR["id"]))
        malo = json.loads(json.dumps(IDOR))
        malo["fuente"]["reproduccion"][0]["ruta"] = "https://example.test/notas/1"
        c, doc, por, s = lanzar({IDOR["id"]: {"triaje": "confirmado"}}, en_marcha={"hallazgos": [malo]})
        ver("un paso que apunta fuera de la aplicación local: no_comprobado sin pedirlo",
            por.get(IDOR["id"], {}).get("resultado") == "no_comprobado", por.get(IDOR["id"]))
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--seguridad", str(base), "--salida",
                            str(Path(tempfile.gettempdir()) / "fuera_de_resultados.json")], capture_output=True, text=True,
                           env=dict(os.environ, VERIFICADOR_RESULTADOS=str(base / "res")), timeout=60)
        ver("una salida fuera de la carpeta de resultados: código 2", r.returncode == 2, r.stderr[-300:])
        # rompe: si «evaluar» no mirase lo que se espera, el caso arreglado reproduciría
        sys.path.insert(0, str(AQUI))
        import marcha_comun as mc
        resp = mc.Respuesta(404, [("Content-Type", "text/html")], b"no")
        ver("rompe: evaluar mira el código esperado (404 frente a 200 es «no»)",
            evaluar(IDOR["fuente"]["reproduccion"][1], resp)[0] == "no")
        # S4: los campos del paso que no se entienden y cabeceras_respuesta
        raro = dict(IDOR["fuente"]["reproduccion"][1], cabeceras_esperadas={"X-Algo": "1"})
        ok200 = mc.Respuesta(200, [("Content-Type", "text/html")], b"nota-secreta-1")
        ver("S4: un paso con un campo que no se entiende: no_medido (nunca «si»)", evaluar(raro, ok200)[0] == "no_medido")
        SIN.add("campos")
        try:
            ver("rompe la parte «campos»: sin ella, ese paso daría «si» (el caso cae)", evaluar(raro, ok200)[0] == "si")
        finally:
            SIN.discard("campos")
        cors = dict(IDOR["fuente"]["reproduccion"][1], cabeceras_respuesta={
            "access-control-allow-origin": "https://atacante.example.test"})
        con = mc.Respuesta(200, [("Access-Control-Allow-Origin", "https://atacante.example.test")], b"nota-secreta-1")
        sin_ = mc.Respuesta(200, [("Access-Control-Allow-Origin", "https://panel.example.test")], b"nota-secreta-1")
        ver("S4: cabeceras_respuesta con el origen ajeno: «si»; con el propio: «no»",
            evaluar(cors, con)[0] == "si" and evaluar(cors, sin_)[0] == "no")
        ver("rompe: evaluar no da por bueno un error de la aplicación",
            evaluar(IDOR["fuente"]["reproduccion"][1], mc.Respuesta(error="RuntimeError"))[0] == "no_medido")
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print(f"autoprueba de reproducir: {len(bien)} bien, {len(mal)} mal")
    print("autoprueba de reproducir:", "BIEN" if not mal else f"FALLA ({len(mal)})")
    return 0 if not mal else 4


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--seguridad")
    ap.add_argument("--salida")
    ap.add_argument("--triaje")
    ap.add_argument("--hallazgos")
    ap.add_argument("--todos", action="store_true")
    ap.add_argument("--carpeta")
    ap.add_argument("--puertos", default="9046-9049")
    ap.add_argument("--prefijo-usuarios", default=None)
    ap.add_argument("--aceptar-cambios", action="store_true",
                    help="repetir aunque el adaptador o la ficha no sean los que usó en_marcha.py (se dice en la salida)")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not a.seguridad or not a.salida:
        ap.print_usage()
        print("faltan --seguridad y --salida", file=sys.stderr)
        return 2
    sys.path.insert(0, str(AQUI))
    import comun
    try:
        comun.validar_salida(a.salida, "--salida")
    except comun.ErrorUso as e:
        print(str(e), file=sys.stderr)
        return 2
    if not Path(a.seguridad).is_dir():
        print(f"--seguridad {a.seguridad}: no es una carpeta", file=sys.stderr)
        return 2
    if a.prefijo_usuarios is not None and not re.fullmatch(r"[a-z][a-z0-9_]{1,23}", a.prefijo_usuarios):
        print(f"--prefijo-usuarios {a.prefijo_usuarios!r}: solo minúsculas, cifras y «_», de 2 a 24, empezando por una "
              "letra", file=sys.stderr)
        return 2
    t0 = time.time()
    salida = Path(a.salida)
    salida.unlink(missing_ok=True)
    doc = reproducir(a)
    doc.update(herramienta=f"reproducir.py {VERSION}", segundos=round(time.time() - t0, 2),
               orden=["<python del proyecto>", "reproducir.py", "--seguridad", str(Path(a.seguridad).resolve())])
    import marcha_comun as mc
    mc.escribir_json(salida, doc)
    for r in doc.get("resultados", []):
        print(f"  {r['resultado']:15} {r['id']}" + (f" · {r['motivo'][:160]}" if r.get("motivo") else ""))
    for av in doc.get("avisos", []):
        print(f"  AVISO: {av}")
    print({0: "Código 0: todos los confirmados reproducen.", 1: "Código 1: alguno no reproduce (debería bajar a dudoso).",
           3: "Código 3: alguno sin comprobar o sin reproducir."}.get(doc["codigo"], f"Código {doc['codigo']}"))
    return doc["codigo"]


if __name__ == "__main__":
    try:
        codigo = main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        codigo = 4
    for _f in (sys.stdout, sys.stderr):
        try:
            _f.flush()
        except Exception:  # noqa: BLE001
            pass
    os._exit(codigo)
