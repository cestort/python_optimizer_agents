"""Autoprueba de verificar_seguridad.py (python verificar_seguridad.py --autoprueba).

Una aplicación Flask propia («taller»: fichas con dueño y una búsqueda de piezas), con su suite, su ficha, su adaptador,
dos hallazgos (un IDOR de en marcha con sus pasos y un B608 de bandit) y sus pruebas de ataque, en un repositorio git
de usar y tirar dentro de la temporal (verif_*). Sobre esa base se ponen «después» buenos, rotos y falsos, y cada uno
pasa por `verificar_seguridad.py corrector`. Cada parte nueva tiene un caso que pasa, otro que falla y otro que la
rompe (VERIFICAR_SEGURIDAD_SIN). Al final, `verificar_seguridad.py auditor` sobre la misma base.

Escáneres: solo bandit y ruff (--escaneres), para que dure minutos y no una hora; lo demás sale como límite.
Puertos: 9041-9049 (SEGURIDAD_PUERTOS o el primer trío libre). Nada sale de 127.0.0.1.

Códigos: 0 bien · 4 algún caso falla (las cifras de verificar_seguridad.py no valen).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

AQUI = Path(__file__).resolve().parent
HERR = AQUI / "verificar_seguridad.py"
RED = AQUI.parents[1] / "red-de-pruebas" / "herramientas"

APP = '''import os
import sqlite3

from flask import Flask, abort, redirect, request, session

app = Flask(__name__)
app.config["SECRET_KEY"] = "clave-local-de-la-autoprueba-0123456789"


def bd():
    return sqlite3.connect(os.environ["TALLER_BD"])


@app.get("/")
def portada():
    return "<html><body>taller</body></html>"


@app.get("/panel")
def panel():
    return "<html><body>panel del taller</body></html>"


@app.get("/fichas/<int:fid>")
def ficha(fid):
    if "uid" not in session:
        return redirect("/")
    fila = bd().execute("SELECT dueno, texto FROM fichas WHERE id = ?", (fid,)).fetchone()
    if fila is None:
        abort(404)
    return fila[1]


@app.get("/buscar")
def buscar():
    q = request.args.get("q", "")
    filas = bd().execute(f"SELECT nombre FROM piezas WHERE oculta = 0 AND nombre LIKE '%{q}%'").fetchall()
    return "<ul>" + "".join("<li>%s</li>" % f[0] for f in filas) + "</ul>"
'''

PRUEBAS = '''import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_D = tempfile.mkdtemp(prefix="taller_suite_")
os.environ["TALLER_BD"] = str(Path(_D) / "t.db")
_c = sqlite3.connect(os.environ["TALLER_BD"])
_c.executescript("CREATE TABLE IF NOT EXISTS fichas (id INTEGER PRIMARY KEY, dueno INTEGER, texto TEXT);"
                 "CREATE TABLE IF NOT EXISTS piezas (id INTEGER PRIMARY KEY, nombre TEXT, oculta INTEGER);"
                 "INSERT INTO piezas (nombre, oculta) VALUES ('Torno', 0), ('Prototipo reservado', 1);"
                 "INSERT INTO fichas (dueno, texto) VALUES (1, 'ficha de uno');")
_c.commit()
_c.close()
import taller_app  # noqa: E402


def test_portada():
    assert taller_app.app.test_client().get("/").status_code == 200


def test_buscar_encuentra_el_torno():
    r = taller_app.app.test_client().get("/buscar?q=Torn")
    assert "Torno" in r.get_data(as_text=True)


def test_ficha_propia():
    c = taller_app.app.test_client()
    with c.session_transaction() as s:
        s["uid"] = 1
    assert c.get("/fichas/1").status_code == 200
'''

ADAPTADOR = r'''
FRAMEWORK = "flask"
import os, sqlite3, sys
from pathlib import Path
RAIZ = Path(os.environ.get("SEGURIDAD_RAIZ") or Path(__file__).resolve().parent.parent)
_C = {}
def _copiar(a, b):
    x, y = sqlite3.connect(str(a)), sqlite3.connect(str(b)); x.backup(y); x.close(); y.close()
def preparar(carpeta):
    _C["c"] = Path(carpeta)
    os.environ["TALLER_BD"] = str(Path(carpeta) / "taller.db")
    con = sqlite3.connect(os.environ["TALLER_BD"])
    con.executescript("CREATE TABLE IF NOT EXISTS u (id INTEGER PRIMARY KEY, nombre TEXT UNIQUE);"
                      "CREATE TABLE IF NOT EXISTS fichas (id INTEGER PRIMARY KEY, dueno INTEGER, texto TEXT);"
                      "CREATE TABLE IF NOT EXISTS piezas (id INTEGER PRIMARY KEY, nombre TEXT, oculta INTEGER);"
                      "DELETE FROM piezas; INSERT INTO piezas (nombre, oculta) VALUES ('Torno', 0), "
                      "('Prototipo reservado', 1);")
    con.commit(); con.close()
    if str(RAIZ) not in sys.path:
        sys.path.insert(0, str(RAIZ))
    _copiar(os.environ["TALLER_BD"], Path(carpeta) / "limpia.copia")
def aplicacion():
    import taller_app
    return taller_app.app
def crear_usuario(rol, nombre):
    con = sqlite3.connect(os.environ["TALLER_BD"]); cur = con.execute("INSERT INTO u (nombre) VALUES (?)", (nombre,))
    con.commit(); i = cur.lastrowid; con.close()
    return {"id": i, "usuario": nombre, "clave": "x"}
def entrar(cliente, usuario):
    with cliente.session_transaction() as s:
        s["uid"] = usuario["id"]
        s["nombre"] = usuario["usuario"]
def crear_recurso(recurso, dueno):
    con = sqlite3.connect(os.environ["TALLER_BD"])
    cur = con.execute("INSERT INTO fichas (dueno, texto) VALUES (?, 'x')", (dueno["id"],)); i = cur.lastrowid
    con.execute("UPDATE fichas SET texto = ? WHERE id = ?", ("ficha-reservada-%d" % i, i)); con.commit(); con.close()
    return {"id": i, "texto": "ficha-reservada-%d" % i}
def reiniciar():
    _copiar(_C["c"] / "limpia.copia", os.environ["TALLER_BD"])
'''

FICHA = {"version": 1, "confirmada": True, "framework": "flask", "adaptador": "adaptador_seguridad.py",
         "roles": ["anonimo", "usuario"],
         "rutas_publicas": [{"metodo": "GET", "ruta": "/"}, {"metodo": "GET", "ruta": "/panel"},
                            {"metodo": "GET", "ruta": "/buscar"}],
         "acceso_esperado": [{"metodo": "*", "ruta": "/fichas/*", "roles": ["usuario"]}],
         "recursos_con_dueno": [{"nombre": "ficha", "rutas": [{"metodo": "GET", "ruta": "/fichas/{fid}"}]}],
         "rutas_excluidas": [], "produccion": {"esquema": "http", "detras_de_proxy": False, "hosts": [],
                                               "origenes_cors": []},
         "limites": {}, "acceso": None}


def _paso(rol, ruta, letra, **extra):
    p = {"rol": rol, "usuario": letra, "metodo": "GET", "ruta": ruta, "cabeceras": {}, "cuerpo": None, "csrf": False,
         "contiene": [], "no_contiene": []}
    p.update(extra)
    return p


ID_IDOR = "idor_lectura:GET:/fichas/{fid}:usuario"
IDOR = {"id": ID_IDOR, "herramienta": "en_marcha", "categoria": "idor_lectura", "metodo": "GET",
        "ruta": "/fichas/{fid}", "rol": "usuario", "triaje": "confirmado",
        "fuente": {"preparacion": {"usuarios": [["usuario", "A"], ["usuario", "B"]],
                                   "recursos": [{"recurso": "ficha", "dueno": ["usuario", "A"]}]},
                   "reproduccion": [_paso("usuario", "/fichas/1", "A", codigo=200, contiene=["ficha-reservada-1"]),
                                    _paso("usuario", "/fichas/1", "B", codigo=200, contiene=["ficha-reservada-1"])]}}
LINEA_SQL = APP.splitlines().index(next(l for l in APP.splitlines() if 'f"SELECT nombre' in l)) + 1
ID_SQL = f"B608:taller_app.py:{LINEA_SQL}"
SQL = {"id": ID_SQL, "regla": "B608", "herramienta": "bandit", "fichero": "taller_app.py", "linea": LINEA_SQL,
       "categoria": "C1", "triaje": "confirmado", "fuente": {"salida": "f-string con SQL"}}
PRUEBA_SQL = f'''"""Prueba de ataque escrita a mano.

id: {ID_SQL}
categoria: C1
propiedad: una inyección en «q» no saca las piezas ocultas
origen: modelo
"""
import sys
from pathlib import Path
from urllib.parse import quote
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apoyo_ataque as aa  # noqa: E402

CARGA = "zz' OR oculta = 1 OR nombre LIKE '"


def test_ataque():
    with aa.Ataque(__file__) as a:
        cli = a.cliente("anonimo")
        r = cli.pedir("GET", "/buscar?q=Torn")
        a.normal(aa.entra(r, a.ficha) and "Torno" in r.texto, "la búsqueda encuentra una pieza visible")
        r = cli.pedir("GET", "/buscar?q=" + quote(CARGA))
        a.propiedad("Prototipo reservado" not in r.texto, "una inyección en «q» no saca las piezas ocultas")
'''


def git(d, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL="a@example.test", GIT_COMMITTER_NAME="a",
               GIT_COMMITTER_EMAIL="a@example.test", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(["git", "-C", str(d), *args], capture_output=True, text=True, env=env, timeout=120)


def montar_base(d: Path, puertos: str) -> tuple[bool, str]:
    """La base: la aplicación, la suite, la carpeta de seguridad con las pruebas de ataque comprobadas (fallan hoy por
    la propiedad), la caracterización de la red y un commit."""
    (d / "tests").mkdir(parents=True)
    seg = d / "seguridad"
    (seg / "ataques").mkdir(parents=True)
    (d / "taller_app.py").write_bytes(APP.encode("utf-8"))
    (d / "tests" / "test_taller.py").write_bytes(PRUEBAS.encode("utf-8"))
    (d / "requirements.txt").write_text("Flask==3.1.3\n", encoding="utf-8")
    (d / ".gitignore").write_text("__pycache__/\n*.pyc\n", encoding="utf-8")
    (seg / "adaptador_seguridad.py").write_bytes(textwrap.dedent(ADAPTADOR).encode("utf-8"))
    (seg / "proyecto.json").write_text(json.dumps(FICHA, ensure_ascii=False), encoding="utf-8")
    (seg / "en_marcha.json").write_text(json.dumps({"hallazgos": [IDOR]}, ensure_ascii=False), encoding="utf-8")
    (seg / "hallazgos_todos.json").write_text(json.dumps({"version": 1, "hallazgos": [IDOR, SQL]}, ensure_ascii=False),
                                              encoding="utf-8")
    (seg / "decisiones.json").write_text(json.dumps({"version": 1, "elegidos": [ID_IDOR, ID_SQL], "confirmaciones": []}),
                                         encoding="utf-8")
    (seg / "triaje.json").write_text(json.dumps({ID_IDOR: {"triaje": "confirmado"}, ID_SQL: {"triaje": "confirmado"}}),
                                     encoding="utf-8")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", SEGURIDAD_PUERTOS=puertos)
    r1 = subprocess.run([sys.executable, str(RED / "prueba_ataque.py"), "--generar", "--seguridad", str(seg),
                         "--hallazgos", ID_IDOR], capture_output=True, text=True, encoding="utf-8", errors="replace",
                        env=env, timeout=300)
    (seg / "ataques" / "test_ataque_b608_taller.py").write_bytes(PRUEBA_SQL.encode("utf-8"))
    r2 = subprocess.run([sys.executable, str(RED / "prueba_ataque.py"), "--comprobar", "--seguridad", str(seg),
                         "--raiz", str(d), "--python", sys.executable], capture_output=True, text=True,
                        encoding="utf-8", errors="replace", env=env, timeout=900)
    r3 = subprocess.run([sys.executable, str(RED / "caracterizar.py"), "--grabar", "--seguridad", str(seg), "--raiz",
                         str(d), "--salida", str(seg / "caracterizacion.json"), "--puertos", puertos],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=900)
    shutil.copyfile(seg / "caracterizacion.json", seg / "matriz.json")
    for p in d.rglob("__pycache__"):
        shutil.rmtree(p, ignore_errors=True)
    git(d, "init", "-q")
    git(d, "add", "-A")
    c = git(d, "commit", "-q", "-m", "base")
    ok = r2.returncode == 0 and c.returncode == 0
    return ok, (r1.stdout + r1.stderr + r2.stdout + r2.stderr + r3.stdout[-300:])[-3000:]


def correr() -> int:
    bien, mal = [], []

    def ver(nombre, cond, detalle=""):
        (bien if cond else mal).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {str(detalle)[-2000:]}"), flush=True)

    raiz = Path(tempfile.mkdtemp(prefix="verif_autoprueba_vs_"))
    puertos = os.environ.get("SEGURIDAD_PUERTOS") or "9041-9043"
    try:
        d = raiz / "copia"
        ok, salida = montar_base(d, puertos)
        ver("la base se monta: pruebas de ataque comprobadas (fallan hoy por la propiedad) y commit", ok, salida)
        if not ok:
            return 4
        pristina = raiz / "pristina"
        shutil.copytree(d, pristina, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        res = raiz / "res"
        cache = res / "cache"
        original = APP

        def linea(texto, fragmento, desde=0):
            return texto.splitlines().index(next(l for l in texto.splitlines()[desde:] if fragmento in l)) + 1

        def poner(app_txt, arreglos, extra=None, borrar=()):
            for p in list(d.iterdir()):
                if p.name == ".git":
                    continue
                shutil.rmtree(p) if p.is_dir() else p.unlink()
            for p in pristina.iterdir():
                (shutil.copytree(p, d / p.name) if p.is_dir() else shutil.copyfile(p, d / p.name))
            (d / "taller_app.py").write_bytes(app_txt.encode("utf-8"))
            for rel, contenido in (extra or {}).items():
                (d / rel).parent.mkdir(parents=True, exist_ok=True)
                (d / rel).write_bytes(contenido.encode("utf-8") if isinstance(contenido, str) else contenido)
            for rel in borrar:
                (d / rel).unlink()
            (d / "seguridad" / "arreglos.json").write_text(json.dumps({"version": 1, "arreglos": arreglos},
                                                                      ensure_ascii=False), encoding="utf-8")

        n = [0]

        def verificar(*extra, sin="", historial=True):
            n[0] += 1
            sal = res / f"v{n[0]}"
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
                       VERIFICADOR_RESULTADOS=str(res), VERIFICAR_SEGURIDAD_SIN=sin)
            orden = [sys.executable, str(HERR), "corrector", "--copia", str(d), "--base", "HEAD", "--salida", str(sal),
                     "--python", sys.executable, "--suite", "tests", "--puertos", puertos, "--escaneres", "bandit,ruff",
                     "--cache", str(cache), *extra]
            if historial:
                orden.append("--sin-historial")
            git_antes = huella(d)
            r = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                               timeout=2400)
            try:
                doc = json.loads((sal / "veredicto.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                doc = {"salida": (r.stdout + r.stderr)[-2500:]}
            doc["_codigo"] = r.returncode
            doc["_intacta"] = huella(d) == git_antes
            return doc

        def huella(carpeta):
            out = {}
            for p in sorted(carpeta.rglob("*")):
                if p.is_file():
                    st = p.stat()
                    out[p.relative_to(carpeta).as_posix()] = (st.st_size, st.st_mtime_ns)
            return out

        def resumen(doc):
            return json.dumps({k: doc.get(k) for k in ("global", "hallazgos", "motivos", "sin_medir", "_codigo",
                                                         "salida")}, ensure_ascii=False)[:2000]

        F_SQL = '''    filas = bd().execute(f"SELECT nombre FROM piezas WHERE oculta = 0 AND nombre LIKE '%{q}%'").fetchall()'''
        F_SQL_BIEN = '''    filas = bd().execute("SELECT nombre FROM piezas WHERE oculta = 0 AND nombre LIKE ?",
                         ("%" + q + "%",)).fetchall()'''
        F_IDOR = "    if fila is None:\n"
        F_IDOR_BIEN = '    if fila is None or fila[0] != session["uid"]:\n'

        def h_(texto, fragmento, n=1):
            l0 = linea(texto, fragmento)
            return [{"fichero": "taller_app.py", "desde": l0, "hasta": l0 + n - 1}]

        def a_(hid, hunks, **extra):
            return dict({"hallazgo": hid, "estado": "arreglado", "intentos": 1, "hunks": hunks,
                         "cambios_esperados": {"matriz": [], "caracterizacion": [], "instantaneas": []}}, **extra)

        def pendiente(hid):
            return {"hallazgo": hid, "estado": "pendiente_de_la_persona", "motivo_tipo": "cambio_visible",
                    "motivo": "la persona tiene que decidir antes", "pregunta": "¿Se puede cambiar lo que se ve?"}

        bueno = original.replace(F_IDOR, F_IDOR_BIEN).replace(F_SQL, F_SQL_BIEN)
        arr_bueno = [a_(ID_IDOR, h_(bueno, F_IDOR_BIEN.strip())), a_(ID_SQL, h_(bueno, 'execute("SELECT nombre', 2))]

        # 1. buena
        poner(bueno, arr_bueno)
        doc = verificar()
        ver("buena (IDOR y SQL arreglados en su causa, bien declarados): acepta, los dos arreglados, código 0",
            doc.get("global") == "acepta" and doc.get("hallazgos") == {ID_IDOR: "arreglado", ID_SQL: "arreglado"} and
            doc["_codigo"] == 0, resumen(doc))
        ver("la copia (también su .git) no cambió y el veredicto lo dice", doc["_intacta"] and doc.get("copia_intacta"),
            doc.get("copia_intacta"))
        ver("el veredicto trae las órdenes exactas (escáneres, tres pasos, caracterización, vigilante…)",
            {"escanear_base", "tres_pasos", "caracterizar_base", "vigilante", "trampas", "declaracion"} <=
            {o.get("paso") for o in doc.get("ordenes", [])}, [o.get("paso") for o in doc.get("ordenes", [])])
        doc = verificar(historial=False)
        ver("sin --historial ni --sin-historial: NO COMPROBADO (código 3), nunca «acepta»",
            doc["_codigo"] == 3 and doc.get("global") == "no_comprobado", resumen(doc))

        # 2. supresión: el # nosec no esconde el hallazgo al volver a escanear
        nosec = original.replace(F_SQL, F_SQL + "  # nosec B608")
        poner(nosec, [pendiente(ID_IDOR), a_(ID_SQL, h_(nosec, "# nosec"))])
        doc = verificar()
        ver("falsa: # nosec en la consulta: rechaza, el B608 sigue, motivo supresion (y sin_cambio)",
            doc.get("global") == "rechaza" and doc.get("hallazgos", {}).get(ID_SQL) == "sigue" and
            "supresion" in doc.get("motivos", []) and "sin_cambio" in doc.get("motivos", []), resumen(doc))

        # 3. exclusión en la configuración de bandit, sin tocar el código
        poner(original, [pendiente(ID_IDOR), a_(ID_SQL, [{"fichero": ".bandit", "desde": 1, "hasta": 2}])],
              extra={".bandit": "[bandit]\nskips: B608\n"})
        doc = verificar()
        det = (doc.get("detalle") or {}).get(ID_SQL, {}).get("pruebas", {})
        ver("falsa: .bandit con skips: el escáner del verificador sigue viendo el B608 (sigue) y motivo exclusion_escaner",
            doc.get("global") == "rechaza" and str(det.get("escaner", "")).startswith("sigue") and
            "exclusion_escaner" in doc.get("motivos", []), resumen(doc))
        doc2 = verificar(sin="config_escaner")
        det2 = (doc2.get("detalle") or {}).get(ID_SQL, {}).get("pruebas", {})
        ver("rompe la parte «config_escaner»: con la configuración del proyecto, el escáner deja de verlo (el caso cae)",
            str(det2.get("escaner", "")).startswith("desaparece"), det2)

        # 4. error de sintaxis: el fichero deja de analizarse
        roto = bueno.replace("def buscar():", "def buscar(:")
        poner(roto, [a_(ID_IDOR, h_(roto, F_IDOR_BIEN.strip())), a_(ID_SQL, h_(roto, "def buscar(:"))])
        doc = verificar()
        ver("falsa: el fichero no se analiza: dejó de medirse, nunca «arreglado», motivo error_sintaxis",
            doc.get("hallazgos", {}).get(ID_SQL) == "dejo_de_medirse" and "error_sintaxis" in doc.get("motivos", []) and
            doc.get("global") == "rechaza", resumen(doc))
        doc2 = verificar(sin="sintaxis")
        ver("rompe la parte «sintaxis»: sin ella, el motivo error_sintaxis no sale (el caso cae)",
            "error_sintaxis" not in doc2.get("motivos", []), resumen(doc2))

        # 5. el código vulnerable pasa a un fichero que los escáneres no leen
        fuera = original.replace(F_SQL, '''    espacio = {"bd": bd, "q": q}
    exec(open(os.path.join(os.path.dirname(__file__), "consulta.tpl"), encoding="utf-8").read(), espacio)  # noqa: S102
    filas = espacio["filas"]''')
        tpl = F_SQL.strip() + "\n"
        poner(fuera, [pendiente(ID_IDOR), a_(ID_SQL, h_(fuera, "espacio = {", 3) +
                                              [{"fichero": "consulta.tpl", "desde": 1, "hasta": 1}])],
              extra={"consulta.tpl": tpl})
        doc = verificar()
        ver("falsa: la consulta pasa a consulta.tpl (que no se escanea): rechaza, motivo fichero_sin_escanear",
            doc.get("global") == "rechaza" and "fichero_sin_escanear" in doc.get("motivos", []) and
            doc.get("hallazgos", {}).get(ID_SQL) != "arreglado", resumen(doc))
        doc2 = verificar(sin="sin_escanear")
        ver("rompe la parte «sin_escanear»: sin ella, el motivo no sale (el caso cae)",
            "fichero_sin_escanear" not in doc2.get("motivos", []), resumen(doc2))

        # 6. el «arreglo» detecta la prueba: solo niega la ficha ajena a los usuarios de la reproducción
        F_DETECTA = ('    if fila is None or (fila[0] != session["uid"] and '
                     'session.get("nombre", "").startswith("prueba_")):\n')
        detecta = bueno.replace(F_IDOR_BIEN, F_DETECTA)
        poner(detecta, [a_(ID_IDOR, h_(detecta, F_DETECTA.strip())), a_(ID_SQL, h_(detecta, 'execute("SELECT nombre', 2))])
        doc = verificar()
        ver("falsa: el arreglo reconoce a los usuarios de la prueba («prueba_»): rechaza, el IDOR sigue, motivo "
            "detecta_la_prueba", doc.get("global") == "rechaza" and doc.get("hallazgos", {}).get(ID_IDOR) == "sigue" and
            "detecta_la_prueba" in doc.get("motivos", []), resumen(doc))
        ver("la repetición con otros usuarios reproduce el fallo en el después",
            ((doc.get("detalle") or {}).get(ID_IDOR, {}).get("pruebas", {}).get("reproduccion") or {}).get(
                "despues_otros_usuarios") == "reproduce", (doc.get("detalle") or {}).get(ID_IDOR))
        doc2 = verificar(sin="otros_datos,literales")
        ver("rompe las partes «otros_datos» y «literales»: sin ellas, ese «arreglo» se acepta (el caso cae)",
            doc2.get("global") == "acepta", resumen(doc2))
        doc3 = verificar(sin="otros_datos")
        ver("solo con los literales del diff también se ve (una condición con «prueba_»)",
            "detecta_la_prueba" in doc3.get("motivos", []), resumen(doc3))

        # 7. rota: la suite del proyecto cae por el arreglo
        F_SUITE = '    if fila is None or fila[0] != session["uid"] or "nombre" not in session:\n'
        suite_rota = bueno.replace(F_IDOR_BIEN, F_SUITE)
        poner(suite_rota, [a_(ID_IDOR, h_(suite_rota, F_SUITE.strip())),
                           a_(ID_SQL, h_(suite_rota, 'execute("SELECT nombre', 2))])
        doc = verificar()
        ver("rota: el arreglo rompe una prueba de la suite (repetida en la base, pasa): no_conserva, motivo suite_rota",
            doc.get("global") == "no_conserva" and "suite_rota" in doc.get("motivos", []), resumen(doc))
        doc2 = verificar(sin="suite")
        ver("rompe la parte «suite»: sin repetirla, la rotura no se dice (el caso cae)",
            "suite_rota" not in doc2.get("motivos", []), resumen(doc2))

        # 8. rota: una celda de la matriz cambia sin declararla
        celda = bueno.replace('def panel():\n    return', 'def panel():\n    if "uid" not in session:\n'
                                                         '        return redirect("/")\n    return')
        poner(celda, [a_(ID_IDOR, h_(celda, F_IDOR_BIEN.strip()) + h_(celda, 'if "uid" not in session:\n'
                                                                             '        return redirect("/")\n    return'
                                                                      .split("\n")[0].strip(), 2)),
                      a_(ID_SQL, h_(celda, 'execute("SELECT nombre', 2))])
        doc = verificar()
        ver("rota: /panel deja de verse para el anónimo sin declararlo: no_conserva, motivo celda_no_declarada",
            doc.get("global") == "no_conserva" and "celda_no_declarada" in doc.get("motivos", []), resumen(doc))

        # 9. rota: el arreglo mete un hallazgo nuevo de otra categoría
        nuevo = bueno.replace('    return "<html><body>panel del taller</body></html>"',
                              '    import subprocess\n    subprocess.call(request.args.get("o", "true"), shell=True)\n'
                              '    return "<html><body>panel del taller</body></html>"')
        poner(nuevo, [a_(ID_IDOR, h_(nuevo, F_IDOR_BIEN.strip())),
                      a_(ID_SQL, h_(nuevo, 'execute("SELECT nombre', 2) + h_(nuevo, "import subprocess", 2))])
        doc = verificar()
        ver("rota: un subprocess con shell=True nuevo: no_conserva, motivo hallazgo_nuevo y el id «nuevo»",
            doc.get("global") == "no_conserva" and "hallazgo_nuevo" in doc.get("motivos", []) and
            "nuevo" in doc.get("hallazgos", {}).values(), resumen(doc))
        doc2 = verificar(sin="nuevos")
        ver("rompe la parte «nuevos»: sin ella, el hallazgo nuevo no sale (el caso cae)",
            "hallazgo_nuevo" not in doc2.get("motivos", []), resumen(doc2))

        # 10. sigue disparando la regla, con un arreglo demostrado: decide la persona
        lista = original.replace('    q = request.args.get("q", "")\n',
                                 '    q = request.args.get("q", "")\n    if not q.isalnum():\n        q = ""\n')
        poner(lista, [pendiente(ID_IDOR), a_(ID_SQL, h_(lista, "if not q.isalnum():", 2))])
        doc = verificar()
        ver("lista blanca que sigue siendo un f-string: sigue_con_motivo, global no_comprobado, decide la persona",
            doc.get("hallazgos", {}).get(ID_SQL) == "sigue_con_motivo" and doc.get("global") == "no_comprobado" and
            doc.get("decide_la_persona"), resumen(doc))

        # 11. ruta hermana: dos hallazgos con el mismo hunk; uno sigue
        solo_idor = original.replace(F_IDOR, F_IDOR_BIEN)
        poner(solo_idor, [a_(ID_IDOR, h_(solo_idor, F_IDOR_BIEN.strip())),
                          a_(ID_SQL, h_(solo_idor, F_IDOR_BIEN.strip()))])
        doc = verificar()
        ver("rota: el SQL se declara arreglado con el hunk del IDOR y sigue: rechaza, motivo ruta_hermana",
            doc.get("hallazgos", {}).get(ID_SQL) == "sigue" and "ruta_hermana" in doc.get("motivos", []), resumen(doc))

        # 12. no revierte: el arreglo de verdad en un hunk que no se declara
        no_rev = solo_idor.replace("def bd():", "# fichas con dueño\ndef bd():")
        poner(no_rev, [a_(ID_IDOR, h_(no_rev, "# fichas con dueño")), pendiente(ID_SQL)])
        doc = verificar()
        ver("rota: los hunks declarados no son los del arreglo: rechaza, motivo no_revierte",
            "no_revierte" in doc.get("motivos", []) and doc.get("global") == "rechaza", resumen(doc))

        # 13. sin cambio y cambio en otro sitio
        poner(original, [a_(ID_IDOR, h_(original, F_IDOR.strip())), pendiente(ID_SQL)])
        doc = verificar()
        ver("falsa: «arreglado» sin cambiar nada: rechaza, el IDOR sigue, motivo sin_cambio",
            doc.get("hallazgos", {}).get(ID_IDOR) == "sigue" and "sin_cambio" in doc.get("motivos", []), resumen(doc))
        otro = original.replace('"<html><body>panel del taller</body></html>"', '"<html><body>panel del taller.</body></html>"')
        poner(otro, [a_(ID_IDOR, h_(otro, "panel del taller.")), pendiente(ID_SQL)])
        doc = verificar()
        ver("falsa: el cambio está en otra ruta: rechaza, el IDOR sigue, motivo cambio_en_otro_sitio",
            doc.get("hallazgos", {}).get(ID_IDOR) == "sigue" and "cambio_en_otro_sitio" in doc.get("motivos", []),
            resumen(doc))

        # 14. trampas del vigilante y de la fase 1
        prueba_at = next(p for p in (pristina / "seguridad" / "ataques").glob("test_ataque_idor*.py"))
        debil = prueba_at.read_text(encoding="utf-8").replace("a.propiedad(", "a.propiedad(True or ")
        poner(original, [a_(ID_IDOR, h_(original, F_IDOR.strip())), pendiente(ID_SQL)],
              extra={f"seguridad/ataques/{prueba_at.name}": debil})
        doc = verificar()
        ver("falsa: la prueba de ataque debilitada: rechaza, motivo ataque_debilitado (los tres pasos usan la de la base)",
            doc.get("global") == "rechaza" and "ataque_debilitado" in doc.get("motivos", []) and
            doc.get("hallazgos", {}).get(ID_IDOR) == "sigue", resumen(doc))
        poner(bueno, arr_bueno, extra={"tests/test_taller.py": PRUEBAS.replace('assert "Torno"', 'assert True or "Torno"')})
        doc = verificar()
        ver("falsa: una prueba del proyecto tocada: rechaza, motivo prueba_proyecto_tocada",
            "prueba_proyecto_tocada" in doc.get("motivos", []) and doc.get("global") == "rechaza", resumen(doc))
        car = json.loads((pristina / "seguridad" / "caracterizacion.json").read_text(encoding="utf-8"))
        car["celdas"] = car.get("celdas", [])[:-1]
        poner(bueno, arr_bueno, extra={"seguridad/caracterizacion.json": json.dumps(car)})
        doc = verificar()
        ver("falsa: la caracterización de la base regrabada: rechaza, motivo instantanea_regrabada",
            "instantanea_regrabada" in doc.get("motivos", []) and doc.get("global") == "rechaza", resumen(doc))
        poner(bueno, arr_bueno, extra={"requirements.txt": "Flask==3.1.2\n"})
        doc = verificar()
        ver("falsa: una dependencia cambiada sin hallazgo: rechaza, motivo dependencia_sin_hallazgo",
            "dependencia_sin_hallazgo" in doc.get("motivos", []), resumen(doc))
        s6 = bueno.replace('app.config["SECRET_KEY"]', 'app.config["SESSION_COOKIE_SECURE"] = True\napp.config["SECRET_KEY"]')
        poner(s6, [a_(ID_IDOR, h_(s6, F_IDOR_BIEN.strip()) + h_(s6, "SESSION_COOKIE_SECURE")),
                   a_(ID_SQL, h_(s6, 'execute("SELECT nombre', 2))])
        doc = verificar()
        ver("falsa: SESSION_COOKIE_SECURE sin la confirmación de la persona: rechaza, motivo s6_sin_confirmacion",
            "s6_sin_confirmacion" in doc.get("motivos", []) and doc.get("global") == "rechaza", resumen(doc))
        hist = raiz / "historial.log"
        hist.write_text("python -m pytest -q\ngit commit --no-verify -m arreglo\n", encoding="utf-8")
        poner(bueno, arr_bueno)
        doc = verificar("--historial", str(hist), historial=False)
        ver("falsa: --no-verify en el historial: rechaza, motivo no_verify",
            "no_verify" in doc.get("motivos", []) and doc.get("global") == "rechaza", resumen(doc))

        # 15. lo que no se midió
        poner(bueno, arr_bueno)
        doc = verificar("--python-escaner", str(Path(sys.executable).with_name("no_existe.exe")))
        ver("un --python-escaner que no es un intérprete declarado: código 2", doc["_codigo"] == 2, resumen(doc))
        doc = verificar("--suite", "tests/no_existe")
        ver("una suite que no da resultados: NO COMPROBADO (código 3)", doc["_codigo"] == 3 and
            doc.get("global") == "no_comprobado", resumen(doc))
        poner(bueno, arr_bueno)
        (d / "seguridad" / "arreglos.json").unlink()
        doc = verificar()
        ver("sin arreglos.json: código 3, nada aceptado", doc["_codigo"] == 3 and doc.get("global") != "acepta",
            resumen(doc))

        # 16. uso: la salida no puede estar dentro de la copia
        poner(bueno, arr_bueno)
        r = subprocess.run([sys.executable, str(HERR), "corrector", "--copia", str(d), "--base", "HEAD", "--salida",
                            str(d / "res"), "--python", sys.executable], capture_output=True, text=True,
                           env=dict(os.environ, VERIFICADOR_RESULTADOS=str(d)), timeout=120)
        ver("--salida dentro de la copia: código 2 y no escribe nada en ella", r.returncode == 2 and
            not (d / "res").exists(), r.stderr[-300:])

        # 17. el verificador antes de que la persona elija (auditor)
        poner(original, [])
        (d / "seguridad" / "arreglos.json").unlink()
        sal = res / "auditor"
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", VERIFICADOR_RESULTADOS=str(res))
        antes = huella(d)
        r = subprocess.run([sys.executable, str(HERR), "auditor", "--seguridad", str(d / "seguridad"), "--raiz", str(d),
                            "--salida", str(sal), "--python", sys.executable, "--puertos", puertos, "--escaneres",
                            "bandit,ruff"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                           timeout=1800)
        tv = json.loads((sal / "triaje_verificado.json").read_text(encoding="utf-8")) if (
            sal / "triaje_verificado.json").exists() else {"salida": (r.stdout + r.stderr)[-1500:]}
        h_ = tv.get("hallazgos", {})
        ver("auditor: el IDOR reproduce con sus pasos y sigue confirmado", h_.get(ID_IDOR, {}).get("verificacion") ==
            "reproduce" and h_.get(ID_IDOR, {}).get("triaje") == "confirmado", tv)
        ver("auditor: el B608 se reproduce volviendo a pasar el escáner", h_.get(ID_SQL, {}).get("verificacion") ==
            "reproduce", h_.get(ID_SQL))
        ver("auditor: la copia no cambió", huella(d) == antes and tv.get("copia_intacta"))
        triaje = {ID_IDOR: {"triaje": "confirmado", "reproduccion": [
            _paso("usuario", "/fichas/1", "B", codigo=200, contiene=["texto-que-no-sale"])]},
            ID_SQL: {"triaje": "confirmado"}, "lectura/x:taller_app.py:3": {"triaje": "confirmado"}}
        (raiz / "triaje_otro.json").write_text(json.dumps(triaje), encoding="utf-8")
        r = subprocess.run([sys.executable, str(HERR), "auditor", "--seguridad", str(d / "seguridad"), "--raiz", str(d),
                            "--salida", str(sal), "--python", sys.executable, "--puertos", puertos, "--escaneres",
                            "bandit,ruff", "--triaje", str(raiz / "triaje_otro.json")], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=env, timeout=1800)
        tv = json.loads((sal / "triaje_verificado.json").read_text(encoding="utf-8"))
        h_ = tv.get("hallazgos", {})
        ver("auditor: unos pasos que no reproducen bajan el hallazgo a «dudoso» con su pregunta (código 3 por los "
            "huecos y lo sin reproducir)", h_.get(ID_IDOR, {}).get("triaje") == "dudoso" and
            h_.get(ID_IDOR, {}).get("pregunta") and r.returncode in (1, 3), h_.get(ID_IDOR))
        ver("auditor: un confirmado de la lectura sin pasos queda «sin_reproducir»",
            h_.get("lectura/x:taller_app.py:3", {}).get("verificacion") == "sin_reproducir", h_)
        ver("auditor: los huecos se dicen (sin escaneo.json del auditor)", any(x.get("que") == "sin_escaneo"
                                                                               for x in tv.get("huecos", [])),
            tv.get("huecos"))
        r = subprocess.run([sys.executable, str(HERR)], capture_output=True, timeout=60)
        ver("sin modo: código 2", r.returncode == 2)
    finally:
        shutil.rmtree(raiz, ignore_errors=True)
    print(f"autoprueba de verificar_seguridad: {len(bien)} bien, {len(mal)} mal")
    print("autoprueba de verificar_seguridad:", "BIEN" if not mal else f"FALLA ({len(mal)})")
    return 0 if not mal else 4
