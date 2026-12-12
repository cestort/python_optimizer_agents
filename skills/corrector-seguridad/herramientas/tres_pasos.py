"""Los tres pasos de cada arreglo (fase 2, S3; §12): la prueba de ataque falla en la base, pasa con el arreglo y vuelve
a fallar al revertir SOLO los hunks que arreglos.json declara para ese hallazgo.

  python tres_pasos.py --copia <copia git> --base <commit> --seguridad <seg> --python <python del proyecto>
                       --salida <resultados>/tres_pasos.json [--despues <commit> | arbol] [--arreglos <arreglos.json>]
                       [--hallazgo id] [--suite "tests"] [--lib <lib_pruebas>] [--tope 300] [--puertos 9046-9049]
  python tres_pasos.py --autoprueba

No toca la copia: saca la base y el después con git (el después, por defecto, es el árbol de trabajo tal cual, como un
commit suelto que no mueve ninguna rama ni el índice) a carpetas temporales, con la carpeta de seguridad (la ficha,
el adaptador y las pruebas de ataque de `<seg>`, con sus huellas comprobadas) en el mismo sitio respecto al
proyecto, y ejecuta allí cada prueba con `prueba_ataque.py --correr` (red de pruebas).

Para cada hallazgo con estado «arreglado» en arreglos.json (contrato 7):
  1. base: la prueba de ataque falla POR LA PROPIEDAD, con la señal de llegada (lo normal visto);
  2. arreglo: pasa, con la señal;
  3. revertido: en el después se deshacen solo los hunks (git diff -U0) que tocan las líneas declaradas para ese
     hallazgo, y vuelve a fallar por la propiedad.
Cualquier otra cosa es NO COMPROBADO, con el motivo: la prueba cambió (su huella no es la de ataques.json), un error
en lugar de un fallo, falla en lo normal, pasa en la base, no pasa con el arreglo, no vuelve a fallar al revertir, un
hunk declarado que no está en el diff, un hallazgo sin hunks o sin prueba. Un arreglado con `demostracion: escaner`
(campo opcional: una dependencia, una configuración que el adaptador fija) sale «escaner»: no tiene tres pasos y se
demuestra volviendo a pasar el escáner que lo encontró.

--suite: además, la suite del proyecto en la base y en el después (pytest con esos argumentos, sin la carpeta de
seguridad, dentro del corte de red): las pruebas que pasaban en la base y fallan con el arreglo salen en «rotas».

Códigos: 0 todos los arreglados comprobados en tres pasos (y la suite sin rotas) · 1 la suite tiene pruebas rotas por
el arreglo · 2 uso · 3 alguno NO COMPROBADO (manda sobre el 1) · 4 fallo.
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
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import comun_corrector as cc  # noqa: E402

VERSION = "0.1.0-s3"
#: partes que se pueden apagar con TRES_PASOS_SIN=a,b (solo para la autoprueba: demuestra que cada una pesa)
SIN = {x.strip() for x in os.environ.get("TRES_PASOS_SIN", "").split(",") if x.strip()}
NO_COPIAR = {"crudo", "__pycache__", ".pytest_cache"}


def herramientas_red(explicita=None) -> Path:
    if explicita:
        return Path(explicita).resolve()
    return (AQUI.parents[1] / "red-de-pruebas" / "herramientas").resolve()


def copiar_seguridad(origen: Path, destino: Path) -> None:
    if destino.exists():
        shutil.rmtree(destino)
    destino.mkdir(parents=True)
    for f in origen.rglob("*"):
        rel = f.relative_to(origen)
        if any(p in NO_COPIAR for p in rel.parts) or f.suffix == ".pyc":
            continue
        if f.is_dir():
            (destino / rel).mkdir(parents=True, exist_ok=True)
        elif f.stat().st_size <= 20 * 1024 * 1024:
            (destino / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, destino / rel)


class Disposicion:
    """Dónde va cada cosa en una carpeta temporal: el árbol del repositorio, el proyecto dentro de él y la carpeta de
    seguridad en el mismo sitio respecto al proyecto que en la copia (el adaptador suele buscar el proyecto en la
    carpeta de arriba)."""

    def __init__(self, copia: Path, seguridad: Path):
        self.repo = cc.raiz_repo(copia)
        self.copia = copia.resolve()
        self.seguridad = seguridad.resolve()
        self.comun = Path(os.path.commonpath([str(self.repo), str(self.seguridad)]))
        self.rel_repo = self.repo.relative_to(self.comun)
        self.rel_proyecto = self.copia.relative_to(self.comun)
        self.rel_seg = self.seguridad.relative_to(self.comun)
        try:
            self.seg_en_repo = self.seguridad.relative_to(self.repo).as_posix()
        except ValueError:
            self.seg_en_repo = None

    def montar(self, raiz_tmp: Path, commit: str) -> Path:
        raiz_tmp.mkdir(parents=True, exist_ok=True)
        cc.extraer(self.repo, commit, raiz_tmp / self.rel_repo)
        copiar_seguridad(self.seguridad, raiz_tmp / self.rel_seg)
        return raiz_tmp

    def proyecto(self, raiz_tmp: Path) -> Path:
        return raiz_tmp / self.rel_proyecto

    def prueba(self, raiz_tmp: Path, fichero: str) -> Path:
        return raiz_tmp / self.rel_seg / "ataques" / fichero

    def fuera_de_seguridad(self, h) -> bool:
        return not (self.seg_en_repo and (h["fichero"] == self.seg_en_repo or
                                          h["fichero"].startswith(self.seg_en_repo + "/")))


def leer_sin_prueba(seg: Path) -> dict:
    """{id: entrada} de seguridad/ataques/sin_prueba.json (lo que la red declaró sin prueba de ataque, con su motivo);
    admite {"entradas": [...]} o una lista suelta. Vacío si no está o no se lee."""
    f = seg / "ataques" / "sin_prueba.json"
    try:
        d = cc.leer_json(f)
    except (OSError, ValueError):
        return {}
    lista = d.get("entradas") if isinstance(d, dict) else d
    return {e["id"]: e for e in lista or [] if isinstance(e, dict) and e.get("id")}


def aviso_csrf(r: dict) -> str:
    """Si en lo normal (antes de la aserción de la propiedad) una escritura de la prueba recibió un rechazo de CSRF, lo
    dice: suele ser una prueba que va sin el token de su sesión, y el arreglo del CSRF de la misma aplicación la para."""
    if "aviso_csrf" in SIN:
        return ""
    rechazos = []
    for e in r.get("eventos") or []:
        if e.get("evento") == "propiedad":
            break
        if e.get("evento") == "csrf_rechazado":
            rechazos.append(e)
    if not rechazos:
        return ""
    e = rechazos[0]
    return (f" — OJO: en lo normal, {e.get('metodo')} {e.get('ruta')} recibió un rechazo de CSRF (403/400)"
            f"{' aun con token' if e.get('con_token') else ' sin token'}: la prueba no lleva el token de su sesión o no "
            "lo encuentra; la red tiene que rehacerla (el arreglo puede estar bien)")


def correr(red: Path, python, prueba: Path, raiz: Path, libs, tope, puertos) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="tres_pasos_res_"))
    salida = tmp / "r.json"
    orden = [sys.executable, str(red / "prueba_ataque.py"), "--correr", "--prueba", str(prueba), "--raiz", str(raiz),
             "--python", python, "--salida", str(salida), "--tope", str(tope)]
    if puertos:
        orden += ["--puertos", puertos]
    if libs:
        orden += ["--lib", ",".join(libs)]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    try:
        r = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                           timeout=tope + 120)
        datos = json.loads(salida.read_text(encoding="utf-8")) if salida.exists() else {
            "resultado": "error", "motivo": f"prueba_ataque.py no dejó resultado (código {r.returncode}): "
                                            f"{(r.stdout + r.stderr)[-600:]}"}
    except subprocess.TimeoutExpired:
        datos = {"resultado": "error", "motivo": "pasó el tope"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {k: datos.get(k) for k in ("resultado", "motivo", "segundos", "eventos")}


def suite(red: Path, python, raiz: Path, args: str, libs, excluir: list, tope) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="tres_pasos_suite_"))
    junit = tmp / "j.xml"
    orden = [python, str(red / "lanzar_pytest.py")]
    for lib in libs:
        orden += ["--lib", lib]
    orden += ["--", "-q", "-p", "no:randomly", "-p", "no:cacheprovider", "-p", "red_cortada", "--red-puertos-locales=",
              f"--rootdir={raiz}", f"--junitxml={junit}", *[f"--ignore={e}" for e in excluir], *args.split()]
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_ADDOPTS",)}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", CORTE_RED_PUERTOS_LOCALES="")
    t0 = time.time()
    try:
        r = subprocess.run(orden, cwd=str(raiz), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env, timeout=tope)
        codigo, salida = r.returncode, (r.stdout + r.stderr)[-1500:]
    except subprocess.TimeoutExpired:
        codigo, salida = None, "pasó el tope"
    casos = {}
    try:
        for tc in ET.parse(str(junit)).getroot().iter("testcase"):
            nombre = f"{tc.get('classname')}::{tc.get('name')}"
            estado = "passed"
            for e in ("failure", "error", "skipped"):
                if tc.find(e) is not None:
                    estado = e
                    break
            casos[nombre] = estado
    except (OSError, ET.ParseError):
        pass
    shutil.rmtree(tmp, ignore_errors=True)
    return {"codigo": codigo, "casos": casos, "segundos": round(time.time() - t0, 1), "salida": salida}


def tres_pasos(a) -> dict:
    copia, seg = Path(a.copia).resolve(), Path(a.seguridad).resolve()
    red = herramientas_red(a.red)
    libs = [x for x in (a.lib or "").split(",") if x]
    avisos = []
    try:
        arreglos = cc.leer_json(a.arreglos or seg / "arreglos.json")
        ataques = cc.leer_json(seg / "ataques" / "ataques.json")
    except (OSError, ValueError) as e:
        return {"codigo": 3, "hallazgos": [], "avisos": [f"no se puede leer arreglos.json o ataques.json: {e}"]}
    pruebas = {p.get("hallazgo"): p for p in ataques.get("pruebas", []) if isinstance(p, dict)}
    sin_prueba = leer_sin_prueba(seg)
    disp = Disposicion(copia, seg)
    base = cc.rev(disp.repo, a.base)
    despues = cc.despues_de(disp.repo, a.despues)
    todos = [h for h in cc.hunks(disp.repo, base, despues) if disp.fuera_de_seguridad(h)]
    tmp = Path(tempfile.mkdtemp(prefix="tres_pasos_"))
    filas = []
    try:
        t_base = disp.montar(tmp / "base", base)
        t_desp = disp.montar(tmp / "despues", despues)
        lista = [x for x in arreglos.get("arreglos", []) if isinstance(x, dict)]
        if a.hallazgo:
            lista = [x for x in lista if x.get("hallazgo") == a.hallazgo]
        for n, arr in enumerate(lista):
            hid = arr.get("hallazgo")
            fila = {"hallazgo": hid, "estado": arr.get("estado")}
            filas.append(fila)
            if arr.get("estado") != "arreglado":
                fila.update(resultado="no_aplica", motivo=f"estado {arr.get('estado')!r}: solo se prueban los arreglados")
                continue
            sp = sin_prueba.get(hid) or {}
            if arr.get("demostracion") == "escaner" or (not arr.get("demostracion") and sp.get("demostracion") == "escaner"):
                fila.update(resultado="escaner", motivo="sin prueba de ataque: se demuestra volviendo a pasar el escáner "
                            "que lo encontró (no son tres pasos ni cuenta como «comprobado»)" +
                            ("" if sp else "; la red no lo apuntó en sin_prueba.json"),
                            repetir=sp.get("repetir"))
                continue
            p = pruebas.get(hid)
            if not p and sp.get("demostracion") == "pendiente_s6":
                fila.update(resultado="no_comprobado", motivo="la red no escribió prueba de ataque porque su arreglo era un "
                            "ajuste del §6 sin confirmar (sin_prueba.json: pendiente_s6); ahora que se aplica, hace falta "
                            "la prueba")
                continue
            fichero = arr.get("prueba_ataque") or (p or {}).get("fichero")
            fichero = Path(str(fichero)).name if fichero else None
            if not p or not fichero:
                fila.update(resultado="no_comprobado", motivo="sin prueba de ataque en ataques.json para este hallazgo")
                continue
            fila["prueba"] = fichero
            actual = cc.sha256_lf(seg / "ataques" / fichero)
            if "huella" not in SIN and actual != p.get("sha256"):
                fila.update(resultado="no_comprobado", motivo="la prueba de ataque cambió: su huella no es la de "
                            "ataques.json (NO CONSERVA)")
                continue
            if p.get("valida") is not True:
                fila.update(resultado="no_comprobado", motivo="la prueba no se dio por válida al comprobarla en la base")
                continue
            declarados = cc.declarados(arr)
            if not declarados:
                fila.update(resultado="no_comprobado", motivo="el arreglo no declara hunks (fichero, desde, hasta)")
                continue
            mios = [h for h in todos if any(cc.casa(h, d) for d in declarados)]
            sin_hunk = [d for d in declarados if not any(cc.casa(h, d) for h in todos)]
            if "solo_declarados" in SIN:
                mios = list(todos)
            fila["hunks_revertidos"] = [{"fichero": h["fichero"], "lineas": list(cc.tramo(h))} for h in mios]
            if sin_hunk:
                fila.update(resultado="no_comprobado", motivo=f"hunks declarados que no están en el diff: {sin_hunk[:3]}")
                continue
            if any(h["binario"] for h in mios):
                fila.update(resultado="no_comprobado", motivo="un hunk declarado es de un fichero binario")
                continue
            r1 = correr(red, a.python, disp.prueba(t_base, fichero), disp.proyecto(t_base), libs, a.tope, a.puertos)
            r2 = correr(red, a.python, disp.prueba(t_desp, fichero), disp.proyecto(t_desp), libs, a.tope, a.puertos)
            fila.update(base=r1, arreglo=r2)
            if "revertir" in SIN:
                r3 = {"resultado": "falla_propiedad", "motivo": "(sin revertir)"}
            else:
                t_rev = tmp / f"revertido_{n}"
                shutil.copytree(t_desp, t_rev)
                por_fichero = {}
                for h in mios:
                    por_fichero.setdefault(h["fichero"], []).append(h)
                for rel, hs in por_fichero.items():
                    f = t_rev / disp.rel_repo / rel
                    estados = {h["estado"] for h in hs}
                    todos_del_fichero = [h for h in todos if h["fichero"] == rel]
                    if "A" in estados and len(hs) == len(todos_del_fichero):
                        f.unlink(missing_ok=True)
                    elif "D" in estados:
                        datos = cc.contenido(disp.repo, base, rel)
                        f.parent.mkdir(parents=True, exist_ok=True)
                        f.write_bytes(datos or b"")
                    else:
                        f.write_bytes(cc.revertir_texto(f.read_bytes() if f.exists() else b"", hs))
                r3 = correr(red, a.python, disp.prueba(t_rev, fichero), disp.proyecto(t_rev), libs, a.tope, a.puertos)
                shutil.rmtree(t_rev, ignore_errors=True)
            fila["revertido"] = r3
            motivos = []
            if r1["resultado"] != "falla_propiedad":
                motivos.append(f"base: {r1['resultado']} (tiene que fallar por la propiedad): {str(r1['motivo'])[:200]}"
                               + aviso_csrf(r1))
            if r2["resultado"] != "pasa":
                motivos.append(f"arreglo: {r2['resultado']} (tiene que pasar): {str(r2['motivo'])[:200]}" + aviso_csrf(r2))
            if r3["resultado"] != "falla_propiedad":
                motivos.append(f"revertido: {r3['resultado']} (tiene que volver a fallar por la propiedad al deshacer "
                               f"solo sus hunks): {str(r3['motivo'])[:200]}" + aviso_csrf(r3))
            fila.update(resultado="comprobado" if not motivos else "no_comprobado", motivo="; ".join(motivos))
        res_suite = None
        if a.suite:
            excluir = [str(t_base / disp.rel_seg)] if disp.seg_en_repo else []
            sb = suite(red, a.python, disp.proyecto(t_base), a.suite, libs, excluir, a.tope_suite)
            excluir = [str(t_desp / disp.rel_seg)] if disp.seg_en_repo else []
            sd = suite(red, a.python, disp.proyecto(t_desp), a.suite, libs, excluir, a.tope_suite)
            rotas = sorted(k for k, v in sb["casos"].items() if v == "passed" and sd["casos"].get(k) in
                           ("failure", "error", None))
            res_suite = {"orden": a.suite, "base": {k: sb[k] for k in ("codigo", "segundos")},
                         "despues": {k: sd[k] for k in ("codigo", "segundos")},
                         "pasan_base": sum(1 for v in sb["casos"].values() if v == "passed"),
                         "pasan_despues": sum(1 for v in sd["casos"].values() if v == "passed"),
                         "rotas": rotas,
                         "ya_fallaban": sorted(k for k, v in sb["casos"].items() if v in ("failure", "error")),
                         "nuevas": sorted(set(sd["casos"]) - set(sb["casos"]))}
            if not sb["casos"]:
                res_suite["sin_medir"] = f"la suite no dio resultados en la base: {sb['salida'][-400:]}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    cuenta = {k: sum(1 for f in filas if f.get("resultado") == k)
              for k in ("comprobado", "no_comprobado", "no_aplica", "escaner")}
    codigo = 3 if cuenta["no_comprobado"] or (res_suite and res_suite.get("sin_medir")) else \
        (1 if res_suite and res_suite["rotas"] else 0)
    if not any(f.get("estado") == "arreglado" for f in filas):
        avisos.append("ningún hallazgo con estado «arreglado» en arreglos.json")
    return {"version": 1, "herramienta": f"tres_pasos.py {VERSION}", "base": base, "despues": despues,
            "despues_es_arbol": not a.despues or a.despues == "arbol", "hallazgos": filas, "resumen": cuenta,
            "suite": res_suite, "avisos": avisos, "codigo": codigo}


# ----------------------------------------------------------------------------------------------------------------
# Autoprueba
# ----------------------------------------------------------------------------------------------------------------
APP = '''import os
import sqlite3

from flask import Flask, abort, redirect, session

app = Flask(__name__)
app.config["SECRET_KEY"] = "clave-de-prueba-local-0123456789abcdef"


def bd():
    return sqlite3.connect(os.environ["MINI_BD"])


@app.get("/")
def portada():
    return "hola"


@app.get("/notas/<int:nid>")
def nota(nid):
    if "uid" not in session:
        return redirect("/entrar")
    fila = bd().execute("SELECT dueno, texto FROM notas WHERE id = ?", (nid,)).fetchone()
    if fila is None:
        abort(404)
    return fila[1]


@app.get("/privado")
def privado():
    return "contenido privado"
'''

PRUEBAS_PROYECTO = '''import mini_app


def test_portada():
    assert mini_app.app.test_client().get("/").status_code == 200


def test_privado_lo_ve_cualquiera():
    assert mini_app.app.test_client().get("/privado").status_code == 200
'''


def proyecto_git(d: Path, red: Path):
    """Una copia con git: la miniaplicación, su suite, la ficha, el adaptador, los hallazgos y las pruebas de ataque
    generadas y comprobadas en la base. Devuelve el commit base."""
    sys.path.insert(0, str(red))
    import prueba_ataque as pa
    (d / "seguridad").mkdir(parents=True)
    (d / "tests").mkdir()
    (d / "mini_app.py").write_bytes(APP.encode("utf-8"))
    (d / "tests" / "test_app.py").write_bytes(PRUEBAS_PROYECTO.encode("utf-8"))
    (d / "seguridad" / "adaptador_seguridad.py").write_bytes(textwrap.dedent(pa.ADAPTADOR).encode("utf-8"))
    (d / "seguridad" / "proyecto.json").write_text(json.dumps(pa.FICHA), encoding="utf-8")
    (d / "seguridad" / "en_marcha.json").write_text(json.dumps({"hallazgos": pa.HALLAZGOS[:2]}), encoding="utf-8")
    (d / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    cc.git(d, "init", "-q")
    cc.git(d, "add", "-A")
    ident = {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.test", "GIT_COMMITTER_NAME": "a",
             "GIT_COMMITTER_EMAIL": "a@example.test"}
    cc.git(d, "commit", "-q", "-m", "base", extra_env=ident)
    base = cc.rev(d, "HEAD")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    ids = ",".join(h["id"] for h in pa.HALLAZGOS[:2])
    subprocess.run([sys.executable, str(red / "prueba_ataque.py"), "--generar", "--seguridad", str(d / "seguridad"),
                    "--hallazgos", ids], capture_output=True, env=env, timeout=300)
    r = subprocess.run([sys.executable, str(red / "prueba_ataque.py"), "--comprobar", "--seguridad",
                        str(d / "seguridad"), "--raiz", str(d), "--python", sys.executable], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", env=env, timeout=600)
    return base, pa, r


def autoprueba() -> int:
    bien, mal = [], []

    def ver(nombre, cond, detalle=""):
        (bien if cond else mal).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {str(detalle)[-1800:]}"), flush=True)

    red = herramientas_red()
    raiz = Path(tempfile.mkdtemp(prefix="autoprueba_tres_pasos_"))
    try:
        d = raiz / "copia"
        d.mkdir()
        base, pa, r = proyecto_git(d, red)
        ver("preparación: las pruebas de ataque generadas valen en la base", r.returncode == 0, r.stdout[-1500:])
        ataques = cc.leer_json(d / "seguridad" / "ataques" / "ataques.json")
        f_idor = next(p["fichero"] for p in ataques["pruebas"] if p["hallazgo"].startswith("idor"))
        f_acc = next(p["fichero"] for p in ataques["pruebas"] if p["hallazgo"].startswith("acceso"))
        id_idor, id_acc = pa.HALLAZGOS[0]["id"], pa.HALLAZGOS[1]["id"]
        app = d / "mini_app.py"
        original = app.read_text(encoding="utf-8")

        def poner(texto, arreglos, **kw):
            app.write_bytes(texto.encode("utf-8"))
            cc.escribir_json(d / "seguridad" / "arreglos.json", {"version": 1, "arreglos": arreglos})
            e = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
            e.update(kw.pop("env", {}))
            salida = raiz / "res" / "tp.json"
            salida.unlink(missing_ok=True)
            orden = [sys.executable, str(Path(__file__).resolve()), "--copia", str(d), "--base", base, "--seguridad",
                     str(d / "seguridad"), "--python", sys.executable, "--salida", str(salida)]
            for k, v in kw.items():
                orden += [f"--{k}", v]
            rr = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8", errors="replace", env=e,
                                timeout=1500)
            doc = cc.leer_json(salida) if salida.exists() else {"salida": (rr.stdout + rr.stderr)[-1500:]}
            return rr.returncode, {x["hallazgo"]: x for x in doc.get("hallazgos", [])}, doc, rr.stdout + rr.stderr

        # 1. dos arreglos buenos, cada uno con su hunk
        bueno = original.replace("    if fila is None:\n", "    if fila is None or fila[0] != session[\"uid\"]:\n")
        bueno = bueno.replace('def privado():\n    return "contenido privado"',
                              'def privado():\n    if "uid" not in session:\n        return redirect("/entrar")\n'
                              '    return "contenido privado"')
        l_idor = bueno.splitlines().index('    if fila is None or fila[0] != session["uid"]:') + 1
        l_acc = bueno.splitlines().index('    if "uid" not in session:', l_idor) + 1
        arr = [{"hallazgo": id_idor, "estado": "arreglado", "prueba_ataque": f_idor,
                "hunks": [{"fichero": "mini_app.py", "desde": l_idor, "hasta": l_idor}]},
               {"hallazgo": id_acc, "estado": "arreglado", "prueba_ataque": f_acc,
                "hunks": [{"fichero": "mini_app.py", "desde": l_acc, "hasta": l_acc + 1}]}]
        c, por, doc, s = poner(bueno, arr, suite="tests")
        ver("dos arreglos buenos: los dos comprobados en tres pasos",
            por.get(id_idor, {}).get("resultado") == "comprobado" and por.get(id_acc, {}).get("resultado") == "comprobado",
            json.dumps(por, ensure_ascii=False)[:1500])
        ver("revertir solo los hunks de un hallazgo deja el otro arreglado (la otra prueba no se toca)",
            por.get(id_idor, {}).get("hunks_revertidos") == [{"fichero": "mini_app.py", "lineas": [l_idor, l_idor]}])
        suite_ = doc.get("suite") or {}
        ver("la suite del proyecto: el arreglo del acceso rompe la prueba que fijaba el fallo (rotas), código 1",
            suite_.get("rotas") == ["tests.test_app::test_privado_lo_ve_cualquiera"] and c == 1, suite_)
        ver("la copia no se toca: sin commits nuevos ni cambios en el índice",
            cc.rev(d, "HEAD") == base and not cc.git(d, "diff", "--cached", "--name-only").stdout.strip())
        # 2. un arreglo que no revierte: el cambio de verdad está en otro hunk, sin declarar
        no_rev = bueno.replace("def bd():", "# comprobado el dueño\ndef bd():")
        l_com = no_rev.splitlines().index("# comprobado el dueño") + 1
        arr2 = [{"hallazgo": id_idor, "estado": "arreglado", "prueba_ataque": f_idor,
                 "hunks": [{"fichero": "mini_app.py", "desde": l_com, "hasta": l_com}]}]
        c, por, doc, s = poner(no_rev, arr2)
        x = por.get(id_idor, {})
        ver("un arreglo que no revierte (declara un comentario; el arreglo de verdad, en otro hunk): NO COMPROBADO",
            x.get("resultado") == "no_comprobado" and "revertido" in x.get("motivo", "") and c == 3, x)
        c2, por2, _, _ = poner(no_rev, arr2, env={"TRES_PASOS_SIN": "revertir"})
        ver("rompe la parte «revertir»: sin el tercer paso, ese arreglo saldría comprobado (el caso cae)",
            por2.get(id_idor, {}).get("resultado") == "comprobado")
        c2, por2, _, _ = poner(no_rev, arr2, env={"TRES_PASOS_SIN": "solo_declarados"})
        ver("rompe la parte «solo los declarados»: revirtiendo todos los hunks, saldría comprobado (el caso cae)",
            por2.get(id_idor, {}).get("resultado") == "comprobado")
        # 3. un arreglo que no arregla
        c, por, _, s = poner(no_rev.replace(' or fila[0] != session["uid"]', ""), arr2)
        ver("un cambio que no arregla: NO COMPROBADO (no pasa con el arreglo)",
            por.get(id_idor, {}).get("resultado") == "no_comprobado" and "arreglo:" in por[id_idor]["motivo"], por)
        # 4. un arreglo que rompe la aplicación: error, no «pasa»
        roto = bueno.replace("def nota(nid):", "def nota(nid):\n    raise RuntimeError('roto')")
        l_r = roto.splitlines().index("    raise RuntimeError('roto')") + 1
        c, por, _, s = poner(roto, [dict(arr[0], hunks=[{"fichero": "mini_app.py", "desde": l_idor + 1,
                                                          "hasta": l_idor + 1}, {"fichero": "mini_app.py",
                                                                                 "desde": l_r, "hasta": l_r}])])
        ver("un arreglo que rompe la vista (500): NO COMPROBADO, nunca «pasa»",
            por.get(id_idor, {}).get("resultado") == "no_comprobado", por)
        # 5. la prueba de ataque cambiada para que la pase un «arreglo» que no arregla nada: falla en la base, pasa
        #    con el cambio y vuelve a fallar al revertirlo; solo la huella lo caza
        f = d / "seguridad" / "ataques" / f_idor
        guardada = f.read_bytes()
        f.write_bytes(guardada.replace(b"a.propiedad(not aa.recibe_recurso_ajeno(rb, ra, MARCAS, a.ficha),",
                                       b"a.propiedad(rb.cabecera('X-Arreglado') == '1',"))
        falso = original + '\n\n@app.after_request\ndef marca(r):\n    r.headers["X-Arreglado"] = "1"\n    return r\n'
        l_m = falso.splitlines().index("@app.after_request") + 1
        arr5 = [dict(arr[0], hunks=[{"fichero": "mini_app.py", "desde": l_m - 2, "hasta": l_m + 3}])]
        c, por, _, s = poner(falso, arr5)
        ver("la prueba de ataque cambiada (huella distinta de ataques.json): NO COMPROBADO",
            por.get(id_idor, {}).get("resultado") == "no_comprobado" and "huella" in por[id_idor]["motivo"], por)
        c2, por2, _, _ = poner(falso, arr5, env={"TRES_PASOS_SIN": "huella"})
        ver("rompe la parte «huella»: sin mirarla, la prueba cambiada pasa los tres pasos con un arreglo que no "
            "arregla (el caso cae)", por2.get(id_idor, {}).get("resultado") == "comprobado", por2)
        f.write_bytes(guardada)
        # 6. declaraciones que no valen
        c, por, _, _ = poner(bueno, [dict(arr[0], hunks=[{"fichero": "mini_app.py", "desde": 900, "hasta": 901}])])
        ver("un hunk declarado que no está en el diff: NO COMPROBADO",
            por.get(id_idor, {}).get("resultado") == "no_comprobado" and "no están en el diff" in por[id_idor]["motivo"])
        c, por, _, _ = poner(bueno, [dict(arr[0], hunks=[])])
        ver("un arreglado sin hunks: NO COMPROBADO", por.get(id_idor, {}).get("resultado") == "no_comprobado")
        c, por, _, _ = poner(bueno, [dict(arr[0], estado="pendiente_de_la_persona")])
        ver("un pendiente de la persona no se prueba (no_aplica)", por.get(id_idor, {}).get("resultado") == "no_aplica")
        # sin_prueba.json de la red: lo que se demuestra con el escáner y lo que quedó pendiente del §6
        cc.escribir_json(d / "seguridad" / "ataques" / "sin_prueba.json", {"version": 1, "entradas": [
            {"id": id_acc, "demostracion": "escaner", "motivo": "x",
             "repetir": {"orden": ["bandit", "-r", "."], "debe_desaparecer": {"regla": "B000", "id": id_acc}}},
            {"id": "otro:x.py:1", "demostracion": "pendiente_s6", "motivo": "ajuste del §6 sin confirmar"}]})
        c, por, doc, _ = poner(bueno, [dict(arr[1], demostracion=None),
                                       {"hallazgo": "otro:x.py:1", "estado": "arreglado",
                                        "hunks": [{"fichero": "mini_app.py", "desde": l_idor, "hasta": l_idor}]}])
        ver("sin «demostracion» en arreglos.json pero «escaner» en sin_prueba.json: sale «escaner» con lo que hay que "
            "repetir", por.get(id_acc, {}).get("resultado") == "escaner" and por[id_acc].get("repetir", {}).get(
                "debe_desaparecer", {}).get("regla") == "B000", por.get(id_acc))
        ver("un arreglado que la red dejó «pendiente_s6» sin prueba: NO COMPROBADO, con el motivo",
            por.get("otro:x.py:1", {}).get("resultado") == "no_comprobado" and "pendiente_s6" in por["otro:x.py:1"]["motivo"],
            por.get("otro:x.py:1"))
        (d / "seguridad" / "ataques" / "sin_prueba.json").unlink()
        # el aviso de CSRF en el motivo
        r_csrf = {"resultado": "falla_normal", "eventos": [{"evento": "csrf_rechazado", "metodo": "POST", "ruta": "/x",
                                                            "con_token": False},
                                                           {"evento": "normal", "ok": False}]}
        ver("un NO COMPROBADO por un rechazo de CSRF en lo normal lo dice en el motivo", "rechazo de CSRF" in aviso_csrf(r_csrf))
        ver("un rechazo de CSRF DESPUÉS de la propiedad (el ataque de la prueba del CSRF) no avisa",
            aviso_csrf({"eventos": [{"evento": "normal", "ok": True}, {"evento": "propiedad", "ok": False},
                                    {"evento": "csrf_rechazado", "metodo": "POST", "ruta": "/x"}]}) == "")
        SIN.add("aviso_csrf")
        try:
            ver("rompe la parte «aviso_csrf»: sin ella, no se dice (el caso cae)", aviso_csrf(r_csrf) == "")
        finally:
            SIN.discard("aviso_csrf")
        c, por, doc, _ = poner(bueno, [dict(arr[0], demostracion="escaner")])
        ver("un arreglado que se demuestra con el escáner: ni comprobado ni NO COMPROBADO (escaner), código 0",
            por.get(id_idor, {}).get("resultado") == "escaner" and c == 0 and doc.get("resumen", {}).get("comprobado") == 0,
            por)
        app.write_bytes(original.encode("utf-8"))
        rr = subprocess.run([sys.executable, str(Path(__file__).resolve())], capture_output=True, timeout=60)
        ver("sin argumentos: código 2", rr.returncode == 2)
    finally:
        shutil.rmtree(raiz, ignore_errors=True)
    print(f"autoprueba de tres_pasos: {len(bien)} bien, {len(mal)} mal")
    print("autoprueba de tres_pasos:", "BIEN" if not mal else f"FALLA ({len(mal)})")
    return 0 if not mal else 4


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--copia")
    ap.add_argument("--base")
    ap.add_argument("--despues")
    ap.add_argument("--seguridad")
    ap.add_argument("--arreglos")
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--lib")
    ap.add_argument("--hallazgo")
    ap.add_argument("--suite")
    ap.add_argument("--salida")
    ap.add_argument("--red", help="la carpeta de herramientas de la red de pruebas (por defecto, la skill hermana)")
    ap.add_argument("--tope", type=float, default=300)
    ap.add_argument("--tope-suite", type=float, default=1800)
    ap.add_argument("--puertos", default=None, help="puertos para las pruebas de ataque; sin él, las pruebas los toman "
                    "de SEGURIDAD_PUERTOS (o ATAQUE_PUERTOS), del campo «puertos» de la ficha o, al final, 9046-9049")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not (a.copia and a.base and a.seguridad and a.salida):
        ap.print_usage()
        print("faltan --copia, --base, --seguridad o --salida", file=sys.stderr)
        return 2
    if not Path(a.copia).is_dir() or not Path(a.seguridad).is_dir():
        print("--copia y --seguridad tienen que ser carpetas", file=sys.stderr)
        return 2
    salida = Path(a.salida).resolve()
    try:
        salida.relative_to(cc.raiz_repo(a.copia))
        print("--salida dentro de la copia: los resultados van fuera (el diff los contaría)", file=sys.stderr)
        return 2
    except ValueError:
        pass
    except cc.ErrorGit as e:
        print(f"--copia no es un repositorio git: {e}", file=sys.stderr)
        return 2
    t0 = time.time()
    try:
        doc = tres_pasos(a)
    except cc.ErrorGit as e:
        doc = {"codigo": 3, "hallazgos": [], "avisos": [f"git: {e}"]}
    doc["segundos"] = round(time.time() - t0, 1)
    cc.escribir_json(salida, doc)
    for f in doc.get("hallazgos", []):
        print(f"  {f.get('resultado', '?'):14} {f['hallazgo']}" + (f" · {f['motivo'][:220]}" if f.get("motivo") else ""))
    if doc.get("suite"):
        s = doc["suite"]
        print(f"  suite: {s['pasan_base']} pasan en la base, {s['pasan_despues']} en el después; rotas: {s['rotas']}")
    for av in doc.get("avisos", []):
        print(f"  AVISO: {av}")
    print({0: "Código 0: todos los arreglados, comprobados en tres pasos.",
           1: "Código 1: la suite del proyecto tiene pruebas rotas por el arreglo.",
           3: "Código 3: alguno NO COMPROBADO."}.get(doc["codigo"], f"Código {doc['codigo']}"))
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
