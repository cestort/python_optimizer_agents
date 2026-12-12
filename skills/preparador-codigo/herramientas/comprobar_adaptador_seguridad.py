"""Comprueba el adaptador de seguridad (contrato 8) antes de confirmar la ficha: ejecuta preparar(), aplicacion(),
crear_usuario() y entrar() para cada rol, y DEMUESTRA que la sesión entra de verdad (fase 2, S2).

  <python del proyecto> comprobar_adaptador_seguridad.py --seguridad <trabajo>/seguridad [--ficha …] [--adaptador …]
                                                          [--carpeta <temporal>] [--raiz <copia>] [--salida <f.json>]
  python comprobar_adaptador_seguridad.py --autoprueba

Un entrar() que no hace nada dejaría a todos los roles como anónimos y en_marcha.py daría limpios falsos. Por eso,
para cada rol con cuenta, pide rutas GET con su sesión y como anónimo y busca una que responda distinto (código,
redirección o cuerpo estable). Además:
  - crear_usuario() devuelve {"id", "usuario", "clave"}; dos llamadas tras reiniciar() con el mismo nombre no chocan;
  - reiniciar() devuelve la base a como la dejó preparar() (huella de la SQLite de la carpeta temporal, o huella_bd()
    del adaptador si la trae);
  - crear_recurso() de cada recurso de la ficha da valores para TODAS sus rutas, y el dueño entra en la de lectura;
  - el acceso de la ficha («acceso») funciona con la clave buena y no con una mala (lo usan redireccion_abierta,
    limite_cuerpo y limite_intentos).
  - NADA aparece ni cambia en el proyecto (--raiz, por defecto el directorio actual) fuera de --carpeta: se compara
    una foto del árbol antes de cargar el adaptador, tras preparar() y aplicacion() y al terminar (sin .git, los
    entornos virtuales ni las cachés del intérprete). Si la aplicación crea su base por defecto en la copia porque
    el adaptador no redirigió la variable que de verdad lee, el adaptador NO cumple (código 1).
No mira si la ficha está confirmada: esto es parte de prepararla.

Todo va dentro del corte de red de la fase 1 (lista de puertos locales vacía). Escribe el resultado en --salida (por
defecto <seguridad>/comprobacion_adaptador.json).

Códigos: 0 el adaptador cumple · 1 el adaptador no cumple (una función falla, una sesión no se distingue, reiniciar
no reinicia…) · 2 uso incorrecto · 3 algo no se pudo comprobar (sin huella de la base, sin rutas GET) · 4 la
aplicación no carga o la herramienta falló.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
VERSION = "0.2.0-s2"


def comprobar(seguridad: Path, ruta_ficha: Path, ruta_ad: Path | None, carpeta: Path, raiz: Path | None = None,
              excluir=()) -> dict:
    os.environ["CORTE_RED_PUERTOS_LOCALES"] = ""
    sys.path.insert(0, str(AQUI))
    import corte_red
    import marcha_comun as mc
    corte_red.poner()
    import logging
    logging.disable(logging.CRITICAL)
    pasos, problemas, sin_comprobar = [], [], []

    def paso(nombre, ok, detalle=""):
        pasos.append({"paso": nombre, "ok": ok, "detalle": detalle})
        print(f"  {'✓' if ok else '✗'} {nombre}" + (f": {detalle}" if detalle else ""), flush=True)
        if not ok:
            problemas.append(f"{nombre}: {detalle}")

    try:
        ficha = mc.leer_ficha(ruta_ficha)
    except mc.ErrorFicha as e:
        return {"codigo": 1, "pasos": [], "problemas": [f"ficha: {e}"], "sin_comprobar": []}
    ruta_ad = ruta_ad or (ruta_ficha.parent / ficha["adaptador"])
    raiz = Path(raiz or os.getcwd()).resolve()
    os.environ[mc.VAR_RAIZ] = str(raiz)
    # la foto del proyecto ANTES de cargar el adaptador: nada puede aparecer ni cambiar fuera de la carpeta temporal
    foto = mc.foto_arbol(raiz, [carpeta, *excluir])
    if "foto" in os.environ.get("COMPROBAR_ADAPTADOR_SIN", ""):     # solo para el caso «rompe» de la autoprueba
        foto = None

    def fuera_de_carpeta(cuando):
        cambios = mc.cambios_arbol(foto, mc.foto_arbol(raiz, [carpeta, *excluir]))
        paso(f"nada se escribe en el proyecto fuera de la carpeta temporal ({cuando})", not cambios,
             (f"{len(cambios)}: " + "; ".join(cambios[:8]) + " — la base y los ficheros de prueba van SIEMPRE en "
              "`carpeta`: redirige la base del proyecto (sea cual sea su variable) a la carpeta que recibe preparar()")
             if cambios else "")
        return cambios
    if foto is None:
        sin_comprobar.append(f"el proyecto tiene más de {mc.TOPE_FOTO} ficheros: no se puede vigilar si el adaptador "
                             "escribe fuera de la carpeta temporal")
    try:
        ad = mc.cargar_adaptador(ruta_ad)
    except mc.ErrorAdaptador as e:
        return {"codigo": 1, "pasos": [], "problemas": [str(e)], "sin_comprobar": []}
    paso("el adaptador carga y trae las seis funciones del contrato 8", True, f"FRAMEWORK = {ad.FRAMEWORK}")
    if ad.FRAMEWORK != ficha["framework"]:
        paso("el framework del adaptador es el de la ficha", False, f"{ad.FRAMEWORK} ≠ {ficha['framework']}")
    ctx = mc.Contexto(ad, carpeta)
    try:
        ctx.arrancar()
    except mc.ErrorAdaptador as e:
        paso("preparar() y aplicacion()", False, str(e))
        escrito = fuera_de_carpeta("tras un preparar() que falla")
        return {"codigo": 1 if escrito else 4, "pasos": pasos, "problemas": problemas, "sin_comprobar": sin_comprobar}
    paso("preparar() y aplicacion()", True, f"base en la carpeta temporal: {[p.name for p in ctx.ficheros_bd] or 'ninguna SQLite'}")
    fuera_de_carpeta("tras preparar() y aplicacion()")
    try:
        estado = mc.Estado(ctx)
        filas, avisos = mc.enumerar(ctx.app, ctx.framework)
        filas = [f for f in filas if f["tipo"] == "vista" and not mc.excluida(ficha, f["metodo"], f["ruta"])]
        paso("la aplicación tiene rutas", bool(filas), f"{len(filas)} rutas y métodos" + (f"; avisos {avisos}" if avisos else ""))
        # reiniciar
        h0 = ctx.huella()
        if h0 is None:
            sin_comprobar.append("no hay una SQLite en la carpeta temporal ni huella_bd() en el adaptador: no se puede "
                                 "ver si reiniciar() reinicia ni si una petición cambia la base")
        try:
            mc.llamar(ad, "reiniciar")
            h_limpia = ctx.huella()
            roles = ficha["roles"][1:]
            for rol in roles:
                u = mc.llamar(ad, "crear_usuario", rol, mc.nombre_usuario(rol, "A"))
                bien_formado = isinstance(u, dict) and all(k in u for k in ("id", "usuario", "clave"))
                paso(f"crear_usuario({rol!r}) devuelve id, usuario y clave", bien_formado, repr(u)[:120])
            if roles and h_limpia is not None:
                h1 = ctx.huella()
                paso("crear_usuario() escribe en la base de la carpeta temporal", h1 != h_limpia,
                     "la huella no cambió: ¿crea el usuario en otra base?" if h1 == h_limpia else "")
            mc.llamar(ad, "reiniciar")
            if h_limpia is not None:
                paso("reiniciar() devuelve la base a como la dejó preparar()", ctx.huella() == h_limpia,
                     "tablas distintas: " + str(mc.tablas_cambiadas(h_limpia, ctx.huella()))[:200])
            for rol in roles:
                mc.llamar(ad, "crear_usuario", rol, mc.nombre_usuario(rol, "A"))
            paso("tras reiniciar(), el mismo usuario se puede crear otra vez", True)
        except mc.ErrorAdaptador as e:
            paso("crear_usuario() y reiniciar()", False, str(e))
        # sesiones
        sondas = mc.sondas_de_sesion(ficha, filas)
        if not sondas:
            sin_comprobar.append("no hay rutas GET con las que distinguir las sesiones")
        roles_info = {}
        for rol in ficha["roles"][1:]:
            info = mc.distinguir_sesion(ctx, estado, ficha, sondas, rol)
            roles_info[rol] = info
            paso(f"la sesión de {rol} entra de verdad (se distingue de la anónima)", info["distinguible"],
                 (info["ruta"] + ": " if info["ruta"] else "") + str(info["motivo"]))
        # recursos
        for rec in ficha.get("recursos_con_dueno", []):
            rol = (rec.get("roles") or ficha["roles"][1:2] or [None])[0]
            if rol is None:
                paso(f"crear_recurso({rec['nombre']!r})", False, "no hay roles con cuenta para el dueño")
                continue
            try:
                estado.sucio()
                estado.asegurar([(rol, "A")], [(rec["nombre"], (rol, "A"))])
                valores = estado.recursos[(rec["nombre"], (rol, "A"))]
                faltan_todas = []
                for r in rec.get("rutas", []):
                    _, faltan = mc.rellenar(r.get("ruta", ""), valores)
                    if faltan:
                        faltan_todas.append(f"{r.get('ruta')}: {faltan}")
                paso(f"crear_recurso({rec['nombre']!r}) rellena todas sus rutas", not faltan_todas,
                     f"valores {valores}" if not faltan_todas else "; ".join(faltan_todas))
                estado.sucio()
                estado.asegurar([(rol, "A")], [(rec["nombre"], (rol, "A"))])
                otra_vez = estado.recursos[(rec["nombre"], (rol, "A"))]
                paso(f"crear_recurso({rec['nombre']!r}) da lo mismo tras reiniciar() (la reproducción repite la ruta)",
                     otra_vez == valores, f"primero {valores}, después {otra_vez}" if otra_vez != valores else "")
                lectura = next((r for r in rec.get("rutas", []) if (r.get("metodo") or "GET").upper() == "GET"), None)
                if lectura:
                    fila = mc.ruta_de_ficha(filas, "GET", lectura["ruta"])
                    if fila is None:
                        paso(f"la ruta {lectura['ruta']} de «{rec['nombre']}» existe en la aplicación", False,
                             "no está entre las rutas de la aplicación")
                    else:
                        ruta, _ = mc.rellenar(fila["ruta"], valores)
                        r_a = estado.sesion(rol).pedir("GET", ruta)
                        estado.sucio()
                        paso(f"el dueño ({rol}) lee su «{rec['nombre']}» en GET {ruta}",
                             bool(r_a.codigo and 200 <= r_a.codigo < 300), r_a.resumen(100))
            except mc.ErrorAdaptador as e:
                paso(f"crear_recurso({rec['nombre']!r})", False, str(e))
        for rec in ficha.get("recursos_sin_dueno", []):
            try:
                estado.sucio()
                estado.asegurar([], [(rec["nombre"], None)])
                valores = estado.recursos[(rec["nombre"], None)]
                faltan_todas = [f"{r.get('ruta')}: {mc.rellenar(r.get('ruta', ''), valores)[1]}"
                                for r in rec.get("rutas", []) if mc.rellenar(r.get("ruta", ""), valores)[1]]
                estado.sucio()
                estado.asegurar([], [(rec["nombre"], None)])
                igual = estado.recursos[(rec["nombre"], None)] == valores
                paso(f"crear_recurso({rec['nombre']!r}, None) rellena sus rutas y da lo mismo tras reiniciar()",
                     not faltan_todas and igual, "; ".join(faltan_todas) or ("" if igual else "no es determinista"))
            except mc.ErrorAdaptador as e:
                paso(f"crear_recurso({rec['nombre']!r}, None)", False, str(e))
        # acceso
        if ficha.get("acceso"):
            ok, _, motivo = mc.probar_acceso(ctx, estado, ficha)
            pasos.append({"paso": "el acceso de la ficha funciona con la clave buena y no con una mala", "ok": ok,
                          "detalle": motivo})
            print(f"  {'✓' if ok else '·'} acceso por el formulario: {motivo}")
            if not ok:
                sin_comprobar.append(f"acceso: {motivo} (redireccion_abierta en el acceso, limite_cuerpo y "
                                     "limite_intentos saldrán NO COMPROBADO)")
        else:
            sin_comprobar.append("la ficha no tiene «acceso»")
    finally:
        ctx.cerrar()
        corte_red.quitar()
    fuera_de_carpeta("al terminar: usuarios, sesiones, recursos y acceso")
    codigo = 1 if problemas else 3 if sin_comprobar else 0
    return {"codigo": codigo, "pasos": pasos, "problemas": problemas, "sin_comprobar": sin_comprobar,
            "roles": roles_info, "adaptador": str(ruta_ad), "adaptador_sha256": mc.sha256_fichero(ruta_ad),
            "ficha": str(ruta_ficha), "ficha_sha256": mc.sha256_fichero(ruta_ficha),
            "salidas_cortadas": [{"via": b.get("que"), "destino": str(b.get("destino"))} for b in corte_red.BLOQUEADOS]}


# ----------------------------------------------------------------------------------------------------------------
APP = '''
import os, sqlite3
from flask import Flask, session, redirect
app = Flask(__name__)
app.config["SECRET_KEY"] = "clave-de-prueba-local-0123456789abcdef"
def bd():
    return sqlite3.connect(os.environ["CAS_BD"])
@app.get("/")
def portada(): return "hola"
@app.get("/perfil")
def perfil():
    if "uid" not in session:
        return redirect("/login")
    return "perfil %s" % session["uid"]
@app.get("/notas/<int:nid>")
def nota(nid):
    if "uid" not in session:
        return redirect("/login")
    fila = bd().execute("SELECT dueno FROM notas WHERE id = ?", (nid,)).fetchone()
    return ("nota", 200) if fila else ("no", 404)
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
    os.environ["CAS_BD"] = str(Path(carpeta) / "a.db")
    con = sqlite3.connect(os.environ["CAS_BD"])
    con.executescript("CREATE TABLE IF NOT EXISTS u (id INTEGER PRIMARY KEY, nombre TEXT UNIQUE);"
                      "CREATE TABLE IF NOT EXISTS notas (id INTEGER PRIMARY KEY, dueno INTEGER);")
    con.commit(); con.close()
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    _copiar(os.environ["CAS_BD"], Path(carpeta) / "limpia.copia")
def aplicacion():
    import app_cas
    return app_cas.app
def crear_usuario(rol, nombre):
    con = sqlite3.connect(os.environ["CAS_BD"]); cur = con.execute("INSERT INTO u (nombre) VALUES (?)", (nombre,))
    con.commit(); i = cur.lastrowid; con.close()
    return {"id": i, "usuario": nombre, "clave": "x"}
def entrar(cliente, usuario):
    MODO = "bien"
    if MODO == "nada":
        return
    with cliente.session_transaction() as s:
        s["uid"] = usuario["id"]
def crear_recurso(recurso, dueno):
    con = sqlite3.connect(os.environ["CAS_BD"]); cur = con.execute("INSERT INTO notas (dueno) VALUES (?)", (dueno["id"],))
    con.commit(); i = cur.lastrowid; con.close()
    return {"id": i}
def reiniciar():
    REINICIAR = True
    if REINICIAR:
        _copiar(_C["c"] / "limpia.copia", os.environ["CAS_BD"])
'''

FICHA = {"version": 1, "confirmada": False, "framework": "flask", "adaptador": "adaptador_seguridad.py",
         "roles": ["anonimo", "usuario"], "rutas_publicas": [{"metodo": "GET", "ruta": "/"}],
         "acceso_esperado": [{"metodo": "*", "ruta": "/perfil", "roles": ["usuario"]}],
         "recursos_con_dueno": [{"nombre": "nota", "rutas": [{"metodo": "GET", "ruta": "/notas/{id}"}]}],
         "rutas_excluidas": [], "produccion": {}, "limites": {}, "acceso": None}


def autoprueba() -> int:
    bien, mal = [], []

    def ver(nombre, cond, detalle=""):
        (bien if cond else mal).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {str(detalle)[-800:]}"), flush=True)

    def lanzar(adaptador_txt, ficha=FICHA, env=None):
        d = Path(tempfile.mkdtemp(prefix="autoprueba_cas_"))
        try:
            (d / "seguridad").mkdir()
            (d / "app_cas.py").write_text(textwrap.dedent(APP), encoding="utf-8")
            (d / "seguridad" / "adaptador_seguridad.py").write_text(textwrap.dedent(adaptador_txt), encoding="utf-8")
            (d / "seguridad" / "proyecto.json").write_text(json.dumps(ficha), encoding="utf-8")
            r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--seguridad", str(d / "seguridad"),
                                "--carpeta", str(d / "tmp"), "--raiz", str(d)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=180,
                               env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", **(env or {})))
            try:
                doc = json.loads((d / "seguridad" / "comprobacion_adaptador.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                doc = {}
            return r.returncode, doc, r.stdout + r.stderr
        finally:
            shutil.rmtree(d, ignore_errors=True)

    c, doc, s = lanzar(ADAPTADOR)
    ver("un adaptador que cumple: código 3 (sin acceso en la ficha) y sin problemas", c == 3 and not doc.get("problemas")
        and doc.get("roles", {}).get("usuario", {}).get("distinguible"), s)
    c, doc, s = lanzar(ADAPTADOR.replace('MODO = "bien"', 'MODO = "nada"'))
    ver("entrar() que no hace nada: código 1, «no se distingue»", c == 1 and not doc.get("roles", {}).get("usuario", {})
        .get("distinguible") and any("entra de verdad" in p for p in doc.get("problemas", [])), s)
    c, doc, s = lanzar(ADAPTADOR.replace("REINICIAR = True", "REINICIAR = False"))
    ver("reiniciar() que no reinicia: código 1 y lo dice", c == 1 and any("reiniciar" in p for p in doc.get("problemas", [])), s)
    c, doc, s = lanzar(ADAPTADOR.replace('return {"id": i}', 'return {"otro": i}'))
    ver("crear_recurso() sin el valor de la ruta: código 1", c == 1 and any("rellena" in p for p in doc.get("problemas", [])), s)
    c, doc, s = lanzar(ADAPTADOR.replace("def preparar(carpeta):", "def preparar(carpeta):\n    raise RuntimeError('no')"))
    ver("preparar() que falla: código 4", c == 4, s)
    c, doc, s = lanzar(ADAPTADOR.replace("def entrar(", "def _entrar("))
    ver("adaptador sin entrar(): código 1 y lo nombra", c == 1 and "entrar" in json.dumps(doc), s)
    # la aplicación deja su base por defecto en la copia del proyecto (el adaptador no redirigió la variable que lee):
    # aquí, un fichero de datos junto a la aplicación al crearla y otro al dar de alta un usuario
    escribe = ADAPTADOR.replace("def aplicacion():\n", "def aplicacion():\n    (Path(__file__)"
                                ".resolve().parent.parent / 'datos_locales.db').write_bytes(b'x')\n")
    c, doc, s = lanzar(escribe)
    ver("la aplicación escribe su base en el proyecto: código 1 y nombra el fichero", c == 1 and any(
        "fuera de la carpeta temporal" in p and "datos_locales.db" in p for p in doc.get("problemas", [])), s)
    escribe2 = ADAPTADOR.replace("def crear_usuario(rol, nombre):\n", "def crear_usuario(rol, nombre):\n"
                                 "    (Path(__file__).resolve().parent / 'registro.txt').write_text(nombre)\n")
    c, doc, s = lanzar(escribe2)
    ver("crear_usuario() escribe junto al adaptador: código 1 (también se vigila al terminar)", c == 1 and any(
        "al terminar" in p and "registro.txt" in p for p in doc.get("problemas", [])), s)
    c, doc, s = lanzar(escribe, env={"COMPROBAR_ADAPTADOR_SIN": "foto"})
    ver("rompe: sin la foto del árbol, el adaptador que escribe en el proyecto no da código 1", c != 1, s)
    print(f"autoprueba de comprobar_adaptador_seguridad: {len(bien)} bien, {len(mal)} mal")
    print("autoprueba de comprobar_adaptador_seguridad:", "BIEN" if not mal else f"FALLA ({len(mal)})")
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
    ap.add_argument("--ficha")
    ap.add_argument("--adaptador")
    ap.add_argument("--carpeta")
    ap.add_argument("--raiz", help="la copia del proyecto (por defecto, el directorio actual): se vigila que nada "
                                   "aparezca ni cambie en ella fuera de --carpeta")
    ap.add_argument("--salida")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not a.seguridad or not Path(a.seguridad).is_dir():
        ap.print_usage()
        print("falta --seguridad <trabajo>/seguridad (una carpeta)", file=sys.stderr)
        return 2
    seguridad = Path(a.seguridad).resolve()
    ficha = Path(a.ficha).resolve() if a.ficha else seguridad / "proyecto.json"
    carpeta = Path(a.carpeta).resolve() if a.carpeta else Path(tempfile.mkdtemp(prefix="comprobar_adaptador_"))
    salida = Path(a.salida) if a.salida else seguridad / "comprobacion_adaptador.json"
    salida.unlink(missing_ok=True)
    doc = comprobar(seguridad, ficha, Path(a.adaptador).resolve() if a.adaptador else None, carpeta,
                    Path(a.raiz).resolve() if a.raiz else None, [salida.resolve()])
    doc.update(herramienta=f"comprobar_adaptador_seguridad.py {VERSION}", carpeta=str(carpeta))
    sys.path.insert(0, str(AQUI))
    import marcha_comun as mc
    mc.escribir_json(salida, doc)
    for p in doc["problemas"]:
        print(f"  PROBLEMA: {p}")
    for s in doc["sin_comprobar"]:
        print(f"  SIN COMPROBAR: {s}")
    print({0: "Código 0: el adaptador cumple.", 1: "Código 1: el adaptador no cumple (mira «problemas»).",
           3: "Código 3: algo no se pudo comprobar.", 4: "Código 4: la aplicación no carga."}[doc["codigo"]])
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
