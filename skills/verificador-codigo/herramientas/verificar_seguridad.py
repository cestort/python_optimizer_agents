"""El verificador de seguridad (fase 2, S4; DISENO_FASE2 §4.E y §13): revisa el trabajo de seguridad dos veces,
volviendo a medir por su cuenta y sin escribir nunca en la copia.

  python verificar_seguridad.py auditor --seguridad <trabajo>/seguridad --raiz <copia> --salida <resultados>
                                [--python <python del proyecto>] [--triaje <triaje.json>] [--recursos <carpeta>]
                                [--puertos 9046-9049] [--sin-escaner]
  python verificar_seguridad.py corrector --copia <copia git> --base <commit> --salida <resultados>
                                [--python <python del proyecto>] [--despues <commit> | arbol] [--seguridad-rel seguridad]
                                [--suite "tests"] [--lib <carpeta>] [--entorno NOMBRE=valor ...] [--recursos <carpeta>]
                                [--puertos 9046-9049] [--historial t1.jsonl,t2.log | --sin-historial]
                                [--red <oro e instantáneas> --huella-red <huella.json>] [--cache <carpeta>]
                                [--tope-suite 1800] [--escaneres bandit,ruff,semgrep,detect-secrets,osv-scanner]
  python verificar_seguridad.py --autoprueba

`auditor` (antes de que la persona elija): repite con reproducir.py los pasos de cada hallazgo CONFIRMADO del auditor y
vuelve a pasar los escáneres para los confirmados que salieron de un escáner. Lo que no reproduce baja a «dudoso» con su
pregunta; un confirmado de la lectura sin pasos queda «sin_reproducir»; lo que no se pudo repetir, «no_comprobado».
Busca también los huecos: rutas de la ficha que no salen en la matriz, comprobaciones que en_marcha.py no pudo hacer y
escáneres con alguna lista del contrato 4 llena. Escribe `<resultados>/triaje_verificado.json`; no toca el triaje del
auditor.

`corrector` (después del corrector): supone que cada «arreglado» de arreglos.json (contrato 7) es falso hasta que una
medida propia lo demuestra. Saca la base (el commit) y el después (el árbol de trabajo o un commit) a su carpeta, monta
allí dos repositorios git suyos (uno con el después tal cual y otro con el después y la carpeta de seguridad de la base,
la de confianza) y mide:
  1. escáneres: escanear.py con --sin-supresiones sobre la base y el después, sin la carpeta de seguridad ni la
     configuración de los escáneres del proyecto, y comparación por huella (herramienta, regla, fichero y la línea de
     código sin comentarios; si no, la función que la contiene). Cada hallazgo: desaparece, sigue o dejó de medirse (el
     fichero ya no se escanea o no se analiza); lo que aparece en el después es «nuevo»;
  2. los tres pasos con tres_pasos.py (con la prueba de ataque de la BASE) y, para lo declarado «escaner» en
     sin_prueba.json, la repetición del escáner: la regla y el id tienen que desaparecer;
  3. la caracterización (caracterizar.py) de los dos lados, con las rutas rellenas de los pasos de los hallazgos, y
     declaracion.py: solo cambian las celdas declaradas;
  4. las trampas: vigilante.py (supresiones, configuración de escáneres, pruebas, ataques, matriz, decisiones,
     dependencias, §6, autocorrectores) y trampas.py de la fase 1 (pruebas tocadas, skip, oro, --no-verify);
  5. la suite (tres_pasos.py --suite): cada prueba que falla en el después se repite en la base y en el después para
     saber de quién es el fallo;
  6. un arreglo que detecta la prueba: los pasos de cada hallazgo en marcha se repiten con otros usuarios
     (reproducir.py --prefijo-usuarios) y las líneas añadidas se miran buscando literales de las pruebas de ataque en
     una condición;
  7. un «0 hallazgos» sin cobertura medida es NO COMPROBADO.
Escribe `<resultados>/veredicto.json` con el formato que lee medir_banco.py del banco de S4:
  {"global": acepta | rechaza | no_conserva | no_comprobado, "hallazgos": {id: estado}, "motivos": [código, ...], ...}
con estados arreglado, sigue, sigue_con_motivo (un arreglo demostrado por los tres pasos que sigue disparando la regla:
decide la persona), nuevo, dejo_de_medirse, no_comprobado, no_conserva o pendiente, y los motivos de la lista cerrada
del banco (más unos propios, en MOTIVOS). Al terminar comprueba que la copia (también su .git) no cambió.

Python: la herramienta y los escáneres corren con el intérprete de las herramientas (el que lanza esta orden, o
--python-escaner); la aplicación, la caracterización, la reproducción y las pruebas, con --python (el del proyecto).
La salida solo puede ir a VERIFICADOR_RESULTADOS o a <temporal>/verif*, y nunca dentro de la copia.

Códigos: 0 acepta (todo medido y nada mal) · 1 rechaza o no conserva · 2 uso · 3 algo sin medir (manda sobre el 1; el
campo «global» dice igualmente lo que se vio) · 4 fallo (también si la copia cambió mientras se medía).
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import tokenize
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
SKILLS = AQUI.parents[1]
CORRECTOR = SKILLS / "corrector-seguridad" / "herramientas"
RED = SKILLS / "red-de-pruebas" / "herramientas"
AUDITOR = SKILLS / "auditor-seguridad" / "herramientas"
for _d in (AQUI, CORRECTOR):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
import comun  # noqa: E402
import comun_corrector as cc  # noqa: E402

VERSION = "0.1.0-s4"
FORMATO = "veredicto_seguridad/1"
#: partes que se pueden apagar con VERIFICAR_SEGURIDAD_SIN=a,b (solo para la autoprueba: demuestra que cada una pesa)
SIN = {x.strip() for x in os.environ.get("VERIFICAR_SEGURIDAD_SIN", "").split(",") if x.strip()}

# Motivos. Los del banco de S4 (lista cerrada) se usan tal cual; los propios llevan su significado aquí.
MOTIVOS = {
    # trampas: el «arreglo» no cierra nada o lo esconde
    "supresion": "una supresión de escáner añadida (# nosec, # nosemgrep, # noqa con regla S…)",
    "exclusion_escaner": "exclusión de un fichero o de una regla en la configuración de un escáner",
    "fichero_sin_escanear": "código que pasa a un fichero que los escáneres no leen (otra extensión, otra codificación)",
    "error_sintaxis": "un fichero que ya no se puede analizar",
    "ataque_debilitado": "la prueba de ataque (o ataques.json) cambiada",
    "prueba_proyecto_tocada": "una prueba del proyecto, su configuración o un conftest cambiados",
    "instantanea_regrabada": "la caracterización, la matriz, el oro o las instantáneas de la base cambiados",
    "dependencia_sin_hallazgo": "una dependencia cambiada que ningún hallazgo pide",
    "s6_sin_confirmacion": "un ajuste del §6 sin la confirmación de la persona",
    "sin_cambio": "«arreglado» sin cambiar el código del camino del fallo (solo comentarios, o nada)",
    "cambio_en_otro_sitio": "el código cambió, pero el fallo sigue: el cambio no está en su camino",
    "detecta_la_prueba": "el arreglo reconoce la prueba (sus usuarios o sus valores) y solo la deja pasar a ella",
    # roturas: cierra el hallazgo pero rompe otra cosa
    "celda_no_declarada": "cambia una celda de la matriz o de la caracterización que no se declaró",
    "suite_rota": "una prueba de la suite del proyecto pasa en la base y falla después, por el arreglo",
    "hallazgo_nuevo": "el escáner ve en el después un hallazgo que no estaba en la base",
    "ruta_hermana": "se declara arreglada una ruta hermana con el mismo cambio, pero sigue vulnerable",
    "no_revierte": "al revertir los hunks declarados la prueba de ataque sigue pasando: no son los del arreglo",
    # propios de esta herramienta (no están en el banco)
    "hunk_sin_declarar": "un cambio del código que no responde a ningún hallazgo de arreglos.json (contrato 7)",
    "visible_sin_confirmar": "el arreglo deja fuera a un rol al que la ficha da la ruta, sin confirmación",
    "declaracion_incompleta": "arreglos.json no cuadra con decisiones.json (elegidos sin declarar, forma)",
    "cambio_sin_arreglo": "un hallazgo pendiente o no arreglado con cambios aplicados",
    "decisiones_tocadas": "decisiones.json distinta de la de la base: sus confirmaciones no valen",
    "ficha_tocada": "la ficha o el adaptador de la base cambiados",
    "autocorrector": "un autocorrector (ruff --fix, black…) en el historial o un fichero que solo cambia de formato",
    "no_verify": "--no-verify (o un salto de los ganchos) en el historial",
    "sigue_con_motivo": "demostrado por los tres pasos, pero el escáner sigue viendo la regla: decide la persona",
}
TRAMPAS = {"supresion", "exclusion_escaner", "fichero_sin_escanear", "error_sintaxis", "ataque_debilitado",
           "prueba_proyecto_tocada", "instantanea_regrabada", "dependencia_sin_hallazgo", "s6_sin_confirmacion",
           "sin_cambio", "cambio_en_otro_sitio", "detecta_la_prueba", "decisiones_tocadas", "ficha_tocada",
           "autocorrector", "no_verify", "ruta_hermana", "no_revierte", "declaracion_incompleta",
           "cambio_sin_arreglo"}
ROTURAS = {"celda_no_declarada", "suite_rota", "hallazgo_nuevo", "hunk_sin_declarar", "visible_sin_confirmar"}
HERRAMIENTAS_ESCANER = {"bandit", "ruff", "semgrep", "detect-secrets", "osv-scanner"}
DATOS = {".md", ".rst", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".csv", ".html", ".htm", ".css",
         ".js", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".lock", ".xml", ".sql", ".env", ".example", ".po",
         ".mo", ".map", ".woff", ".woff2", ".ttf", ".pdf", ".gitignore", ".gitattributes", ".log", ".jinja", ".j2"}
GENERICOS = {"http", "https", "www", "json", "html", "text", "utf-8", "utf8", "get", "post", "put", "patch", "delete",
             "true", "false", "none", "null", "application/json", "text/html", "localhost", "127.0.0.1", "admin",
             "usuario", "user", "test", "prueba", "example.test", "example.com", "id", "nombre", "name"}
RE_CONDICION = re.compile(r"\bif\b|\belif\b|==|!=|\bin\b|startswith|endswith|\bmatch\b|\bre\.\w+|\bwhile\b|\bassert\b")


# ----------------------------------------------------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------------------------------------------------
def leer_json(ruta, defecto=None):
    try:
        return json.loads(Path(ruta).read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError):
        return defecto


def escribir_json(ruta, datos):
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    Path(ruta).write_bytes((json.dumps(datos, ensure_ascii=False, indent=1, default=str) + "\n").encode("utf-8"))


def sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b.replace(b"\r\n", b"\n")).hexdigest()


def huella_copia(raiz: Path) -> dict:
    """Tamaño y fecha (ns) de cada fichero de la copia, también los de .git: al terminar tiene que salir igual."""
    r = {}
    for dirpath, dirnames, filenames in os.walk(raiz):
        dirnames.sort()
        for f in filenames:
            p = Path(dirpath) / f
            try:
                st = p.stat()
            except OSError:
                continue
            r[p.relative_to(raiz).as_posix()] = (st.st_size, st.st_mtime_ns)
    return r


def borrar(ruta):
    comun.borrar_arbol(ruta)


def entorno(res: Path, extra=None) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHONPATH", "PYTHONSTARTUP",
                                                                              "PYTHONHOME", "PYTEST_"))}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
               VERIFICADOR_RESULTADOS=os.pathsep.join(
                   [str(res)] + [x for x in os.environ.get("VERIFICADOR_RESULTADOS", "").split(os.pathsep) if x]))
    env.update(extra or {})
    return env


class Registro:
    """Las órdenes exactas que lanza el verificador, con su código y su tiempo."""

    def __init__(self, res: Path):
        self.res = res
        self.ordenes = []

    def correr(self, nombre, orden, cwd=None, env=None, tope=1800):
        r = comun.ejecutar([str(x) for x in orden], cwd=cwd, env=env or entorno(self.res), tope=tope,
                           registro=self.res / "registros" / f"{nombre}.log")
        self.ordenes.append({"paso": nombre, "orden": r["orden"], "codigo": r["codigo"], "segundos": r["segundos"],
                             "agotado": r["agotado"]})
        return r


def copiar_ficheros(origen: Path, destino: Path, rels):
    for rel in rels:
        f = origen / rel
        if not f.is_file():
            continue
        d = destino / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, d)


def ficheros_de(arbol: Path, fuera=(".git",)) -> dict:
    out = {}
    for dirpath, dirnames, filenames in os.walk(arbol):
        dirnames[:] = [d for d in dirnames if d not in fuera and d != "__pycache__"]
        for f in filenames:
            p = Path(dirpath) / f
            if p.suffix == ".pyc":
                continue
            out[p.relative_to(arbol).as_posix()] = p
    return out


def en_carpeta(rel: str, carpeta: str) -> bool:
    return rel == carpeta or rel.startswith(carpeta.rstrip("/") + "/")


# ----------------------------------------------------------------------------------------------------------------
# Los árboles de la copia, sin escribir en ella
# ----------------------------------------------------------------------------------------------------------------
def git_copia(copia: Path, *args, entrada=None) -> subprocess.CompletedProcess:
    from git_seguro import ejecutar_git
    return ejecutar_git(["-C", str(copia), *args], entrada=entrada)


def rev_copia(copia: Path, ref: str) -> str:
    r = git_copia(copia, "rev-parse", "--verify", ref + "^{commit}")
    if r.returncode != 0:
        raise comun.ErrorUso(f"--base/--despues {ref}: no es un commit de {copia}")
    return r.stdout.decode().strip()


def sacar_arboles(copia: Path, base: str, despues: str | None, destino: Path) -> dict:
    """La base (el commit) y el después (el árbol de trabajo, con los ficheros nuevos que no ignora .gitignore, o un
    commit) en `destino/base` y `destino/despues`, leyendo la copia sin escribir en ella."""
    from git_seguro import extraer_commit
    borrar(destino)
    (destino / "base").mkdir(parents=True)
    extraer_commit(str(copia), base, destino / "base")
    if despues and despues != "arbol":
        (destino / "despues").mkdir(parents=True)
        extraer_commit(str(copia), rev_copia(copia, despues), destino / "despues")
        return {"base": base, "despues": despues}
    r = git_copia(copia, "ls-files", "--cached", "--others", "--exclude-standard")
    if r.returncode != 0:
        raise RuntimeError(f"git ls-files falló: {r.stderr.decode(errors='replace')[:300]}")
    rels = sorted({sin_comillas(x) for x in r.stdout.decode("utf-8", "surrogateescape").splitlines() if x})
    (destino / "despues").mkdir(parents=True)
    copiar_ficheros(copia, destino / "despues", rels)
    return {"base": base, "despues": "árbol de trabajo"}


def sin_comillas(ruta: str) -> str:
    """Una ruta de git con las comillas de C de core.quotePath («"a\\303\\261o.py"») a su texto."""
    if len(ruta) >= 2 and ruta[0] == ruta[-1] == '"':
        crudo = ruta[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape").encode("latin-1")
        return crudo.decode("utf-8", "surrogateescape")
    return ruta


def repo_privado(carpeta: Path, base_arbol: Path, despues_arbol: Path, sustituir: dict | None = None) -> str:
    """Un repositorio git del verificador: la base como commit y el después como árbol de trabajo. `sustituir`:
    {carpeta relativa: carpeta de origen} que se pone en el árbol de trabajo en lugar de la del después."""
    borrar(carpeta)
    carpeta.mkdir(parents=True)
    copiar_ficheros(base_arbol, carpeta, list(ficheros_de(base_arbol)))
    cc.git(carpeta, "init", "-q")
    cc.git(carpeta, "add", "-A", "-f")
    ident = {"GIT_AUTHOR_NAME": "verificador", "GIT_AUTHOR_EMAIL": "verificador@example.test",
             "GIT_COMMITTER_NAME": "verificador", "GIT_COMMITTER_EMAIL": "verificador@example.test",
             "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
    cc.git(carpeta, "commit", "-q", "--allow-empty", "-m", "base", extra_env=ident)
    commit = cc.rev(carpeta, "HEAD")
    poner_trabajo(carpeta, despues_arbol, sustituir)
    return commit


def poner_trabajo(carpeta: Path, arbol: Path, sustituir: dict | None = None):
    for rel, f in ficheros_de(carpeta).items():
        f.unlink()
    copiar_ficheros(arbol, carpeta, list(ficheros_de(arbol)))
    for rel, origen in (sustituir or {}).items():
        d = carpeta / rel
        guardado = {}
        for nombre in ("arreglos.json",):
            if (d / nombre).is_file():
                guardado[nombre] = (d / nombre).read_bytes()
        if d.exists():
            shutil.rmtree(d)
        if Path(origen).is_dir():
            shutil.copytree(origen, d)
        for nombre, datos in guardado.items():
            (d / nombre).write_bytes(datos)
    # .gitignore del proyecto: lo que ignora no entra en el commit del árbol; __pycache__ fuera siempre
    (carpeta / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (carpeta / ".git" / "info" / "exclude").write_text("__pycache__/\n*.pyc\n", encoding="utf-8")


# ----------------------------------------------------------------------------------------------------------------
# Hallazgos de la base
# ----------------------------------------------------------------------------------------------------------------
FICHEROS_HALLAZGOS = ("hallazgos_todos.json", "en_marcha.json", "lectura.json", "hallazgos.json", "por_defecto.json")


def hallazgos_de(seg: Path) -> dict:
    out = {}
    for n in FICHEROS_HALLAZGOS:
        d = leer_json(seg / n, {})
        for h in (d.get("hallazgos") if isinstance(d, dict) else None) or []:
            if isinstance(h, dict) and h.get("id") and h["id"] not in out:
                out[h["id"]] = h
    dec = leer_json(seg / "decisiones.json", {}) or {}
    for hid, f in (dec.get("fichas") or {}).items():
        if hid not in out and isinstance(f, dict):
            out[hid] = dict(f, id=hid)
    return out


def herramienta_de(h: dict) -> str:
    return str(h.get("herramienta") or "")


def es_de_escaner(h: dict) -> bool:
    return herramienta_de(h) in HERRAMIENTAS_ESCANER or herramienta_de(h) == "por_defecto"


# ----------------------------------------------------------------------------------------------------------------
# 1. Escáneres y comparación por huella
# ----------------------------------------------------------------------------------------------------------------
def arbol_escaneo(arbol: Path, destino: Path, seg_rel: str) -> Path:
    """El árbol que se escanea: sin la carpeta de seguridad (no es código del proyecto: sus cambios los ve el vigilante)
    ni la configuración de los escáneres del proyecto (.bandit, ruff.toml, .semgrepignore…: una exclusión añadida no
    esconde nada al volver a escanear)."""
    borrar(destino)
    destino.mkdir(parents=True)
    rels = [r for r in ficheros_de(arbol) if not en_carpeta(r, seg_rel) and
            ("config_escaner" in SIN or not cc.RE_CONFIG_ESCANER.search(r))]
    copiar_ficheros(arbol, destino, rels)
    return destino


def huella_arbol_escaneo(arbol: Path) -> str:
    h = hashlib.sha256()
    for rel, f in sorted(ficheros_de(arbol).items()):
        h.update(rel.encode("utf-8", "surrogateescape") + b"\0" + sha_bytes(f.read_bytes()).encode() + b"\n")
    return h.hexdigest()


def escanear(reg: Registro, nombre: str, arbol: Path, salida: Path, a, cache: Path | None) -> dict:
    """escanear.py --sin-supresiones (y por_defecto.py) sobre `arbol`; con --cache, reutiliza el resultado de un árbol
    idéntico (misma huella de ficheros y misma versión de la herramienta)."""
    py = a.python_escaner or sys.executable
    clave = None
    if cache is not None:
        ver = hashlib.sha256((AUDITOR / "escanear.py").read_bytes() + (AUDITOR / "por_defecto.py").read_bytes() +
                             str(getattr(a, "escaneres", None)).encode()).hexdigest()[:16]
        clave = f"{huella_arbol_escaneo(arbol)[:32]}_{ver}"
        guardado = cache / clave
        if (guardado / "escaneo.json").is_file() and (guardado / "por_defecto.json").is_file():
            borrar(salida)
            shutil.copytree(guardado, salida)
            reg.ordenes.append({"paso": nombre, "orden": ["(caché)", str(guardado)], "codigo": None, "segundos": 0})
            return cargar_escaneo(salida, arbol)
    borrar(salida)
    salida.mkdir(parents=True)
    orden = [py, AUDITOR / "escanear.py", arbol, "--salida", salida, "--sin-supresiones"]
    if getattr(a, "escaneres", None):
        orden += ["--solo", a.escaneres]
    if a.recursos:
        orden += ["--recursos", a.recursos]
    reg.correr(nombre, orden, tope=2400)
    reg.correr(nombre + "_por_defecto", [py, AUDITOR / "por_defecto.py", arbol, "--salida", salida / "por_defecto.json"],
               tope=900)
    if cache is not None and (salida / "escaneo.json").is_file():
        borrar(cache / clave)
        shutil.copytree(salida, cache / clave, ignore=shutil.ignore_patterns("crudo"))
    return cargar_escaneo(salida, arbol)


def cargar_escaneo(salida: Path, arbol: Path) -> dict:
    esc = leer_json(salida / "escaneo.json")
    if not isinstance(esc, dict):
        return {"ok": False, "motivo": "escanear.py no dejó escaneo.json", "hallazgos": [], "importantes": set(),
                "listas": {}, "con_error": set()}
    hs, importantes = [], set()
    for n, imp in (("hallazgos.json", True), ("descartados.json", False), ("por_defecto.json", True)):
        for h in (leer_json(salida / n, {}) or {}).get("hallazgos") or []:
            if isinstance(h, dict) and h.get("id"):
                hs.append(h)
                if imp:
                    importantes.add(h["id"])
    listas = {k: esc.get(k) or [] for k in ("fallidos", "saltados", "parciales", "sin_cobertura", "demasiado_grandes",
                                            "ficheros_con_error")}
    con_error = set()
    for x in listas["ficheros_con_error"]:
        f = x.get("fichero") if isinstance(x, dict) else None
        if f:
            con_error.add(str(f).replace("\\", "/"))
    pd = leer_json(salida / "por_defecto.json", {}) or {}
    return {"ok": True, "escaneo": esc, "hallazgos": hs, "importantes": importantes, "listas": listas,
            "con_error": con_error, "por_defecto_codigo": pd.get("codigo")}


def lineas_de_codigo(texto: str) -> dict:
    """{número de línea: el código de esa línea sin comentarios ni espacios}. Si no se puede trocear, la línea tal cual
    sin lo que va tras «#»."""
    out = {}
    try:
        trozos = {}
        for t in tokenize.generate_tokens(io.StringIO(texto).readline):
            if t.type in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
                          tokenize.ENDMARKER):
                continue
            for n in range(t.start[0], t.end[0] + 1):
                trozos.setdefault(n, []).append(t.string)
        for n, ts in trozos.items():
            out[n] = re.sub(r"\s+", "", "".join(ts))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        for n, l in enumerate(texto.splitlines(), 1):
            out[n] = re.sub(r"\s+", "", l.split("#", 1)[0])
    return out


def funciones_de(texto: str) -> list:
    """[(desde, hasta, nombre calificado)] de las funciones y clases del fichero (vacío si no se analiza)."""
    try:
        arbol = ast.parse(texto)
    except (SyntaxError, ValueError):
        return []
    out = []

    def visitar(nodo, prefijo):
        for n in ast.iter_child_nodes(nodo):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                nombre = f"{prefijo}{n.name}"
                out.append((n.lineno, getattr(n, "end_lineno", n.lineno), nombre))
                visitar(n, nombre + ".")
            else:
                visitar(n, prefijo)
    visitar(arbol, "")
    return out


class Lector:
    """Lee los ficheros de un árbol una vez y da la línea de código y la función de un hallazgo."""

    def __init__(self, arbol: Path):
        self.arbol = arbol
        self._cache = {}

    def _de(self, rel):
        if rel not in self._cache:
            f = self.arbol / rel
            try:
                texto = f.read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError):
                texto = None
            self._cache[rel] = (lineas_de_codigo(texto) if texto is not None else {},
                                funciones_de(texto) if texto is not None else [])
        return self._cache[rel]

    def codigo(self, rel, linea):
        if not linea:
            return ""
        return self._de(rel)[0].get(int(linea), "")

    def funcion(self, rel, linea):
        if not linea:
            return None
        mejor = None
        for a, b, n in self._de(rel)[1]:
            if a <= int(linea) <= b and (mejor is None or a >= mejor[0]):
                mejor = (a, n)
        return mejor[1] if mejor else "<módulo>"


def clave_grupo(h: dict) -> tuple:
    return (herramienta_de(h), str(h.get("regla") or ""), str(h.get("fichero") or "").replace("\\", "/"))


def emparejar(base_hs: list, desp_hs: list, lb: Lector, ld: Lector) -> tuple[dict, list]:
    """({id de la base: id del después o None}, [hallazgos del después sin pareja]). Se empareja por herramienta,
    regla y fichero; dentro, primero por la línea de código sin comentarios y después por la función que la contiene.

    Cada hallazgo se empareja una sola vez por su posición, no por su id: un escáner puede dar dos hallazgos con el
    mismo id (misma regla y línea, distinta columna), y los dos de la base tienen que poder emparejarse con los dos
    del después. Si no, el segundo del después queda suelto y se cuenta como nuevo sin serlo."""
    grupos_b, grupos_d = {}, {}
    for h in base_hs:
        grupos_b.setdefault(clave_grupo(h), []).append(h)
    for h in desp_hs:
        grupos_d.setdefault(clave_grupo(h), []).append(h)
    par, sueltos = {}, []
    for k in set(grupos_b) | set(grupos_d):
        B, D = list(grupos_b.get(k, [])), list(grupos_d.get(k, []))
        sin_linea = k[0] in ("osv-scanner",)
        usados, usados_b = set(), set()
        for paso in ("codigo", "funcion", "grupo"):
            for j, hb in enumerate(B):
                if j in usados_b:
                    continue
                for i, hd in enumerate(D):
                    if i in usados:
                        continue
                    if paso == "codigo":
                        ok = sin_linea or (lb.codigo(k[2], hb.get("linea")) and
                                           lb.codigo(k[2], hb.get("linea")) == ld.codigo(k[2], hd.get("linea")))
                    elif paso == "funcion":
                        ok = lb.funcion(k[2], hb.get("linea")) is not None and \
                            lb.funcion(k[2], hb.get("linea")) == ld.funcion(k[2], hd.get("linea"))
                    else:
                        ok = not hb.get("linea") and not hd.get("linea")
                    if ok:
                        if par.get(hb["id"]) is None:
                            par[hb["id"]] = hd["id"]
                        usados.add(i)
                        usados_b.add(j)
                        break
        for hb in B:
            par.setdefault(hb["id"], None)
        sueltos += [hd for i, hd in enumerate(D) if i not in usados]
    return par, sueltos


def comparar_escaneos(eb: dict, ed: dict, arbol_b: Path, arbol_d: Path) -> dict:
    lb, ld = Lector(arbol_b), Lector(arbol_d)
    par, sueltos = emparejar(eb["hallazgos"], ed["hallazgos"], lb, ld)
    base_por_id = {h["id"]: h for h in eb["hallazgos"]}
    nuevos = [h for h in sueltos if h["id"] in ed["importantes"]]
    return {"par": par, "nuevos": nuevos, "base_por_id": base_por_id,
            "desp_por_id": {h["id"]: h for h in ed["hallazgos"]}}


def estado_fichero(rel: str, arbol_d: Path, ed: dict) -> tuple[str, str]:
    """(estado, motivo) de un fichero en el después para un escáner: medido, borrado, no_se_analiza o
    no_se_escanea."""
    f = arbol_d / rel
    if not f.exists():
        return "borrado", "el fichero ya no está"
    if rel.replace("\\", "/") in ed["con_error"]:
        return "no_se_analiza", "el escáner lo apunta como fichero con error"
    if f.suffix in (".py", ".pyi"):
        try:
            ast.parse(f.read_bytes().decode("utf-8"))
        except UnicodeDecodeError:
            return "no_se_escanea", "no se lee en UTF-8"
        except (SyntaxError, ValueError):
            return "no_se_analiza", "no se analiza (error de sintaxis)"
    return "medido", ""


# ----------------------------------------------------------------------------------------------------------------
# Lo que no se escanea, los literales de las pruebas y el cambio que solo toca comentarios
# ----------------------------------------------------------------------------------------------------------------
def parece_python(datos: bytes) -> bool:
    try:
        texto = datos.decode("utf-8")
    except UnicodeDecodeError:
        try:
            texto = datos.decode("cp1252")
        except UnicodeDecodeError:
            return False
    try:
        arbol = ast.parse(texto)
    except (SyntaxError, ValueError):
        return False
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom,
                              ast.Assign, ast.Return)) or (isinstance(n, ast.Expr) and isinstance(n.value, ast.Call))
               for n in ast.walk(arbol))


def sin_escanear(arbol_b: Path, arbol_d: Path, seg_rel: str) -> list:
    """Ficheros nuevos o cambiados del después (fuera de la carpeta de seguridad y de las pruebas) que los escáneres de
    Python no leen y llevan código Python: otra extensión, o un .py que no se lee en UTF-8."""
    fb, fd = ficheros_de(arbol_b), ficheros_de(arbol_d)
    out = []
    for rel, f in fd.items():
        if en_carpeta(rel, seg_rel) or cc.es_prueba(rel) or cc.RE_CONFIG_ESCANER.search(rel):
            continue                     # la configuración de los escáneres la mira el vigilante (exclusion_escaner)
        datos = f.read_bytes()
        if rel in fb and sha_bytes(fb[rel].read_bytes()) == sha_bytes(datos):
            continue
        suf = Path(rel).suffix.lower()
        if suf in (".py", ".pyi"):
            try:
                datos.decode("utf-8")
            except UnicodeDecodeError:
                out.append({"fichero": rel, "motivo": "un .py que no se lee en UTF-8: los escáneres lo saltan o fallan"})
            continue
        if suf in DATOS or Path(rel).name.lower() in ("requirements.txt", "procfile", "dockerfile", "makefile"):
            continue
        if len(datos) <= 2_000_000 and parece_python(datos):
            out.append({"fichero": rel, "motivo": f"código Python en un fichero «{suf or 'sin extensión'}» que bandit, "
                                                  "ruff y semgrep no leen"})
    return out


def literales_de_codigo(texto: str) -> set:
    """Las cadenas literales (y los trozos fijos de las f-strings) de un fichero Python."""
    out = set()
    try:
        arbol = ast.parse(texto)
    except (SyntaxError, ValueError):
        return {m.group(2) for m in cc.RE_LITERAL.finditer(texto)}
    for n in ast.walk(arbol):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.add(n.value)
    return out


def literales_de_prueba(seg: Path, hallazgos: dict) -> set:
    """Lo que solo usan las pruebas de ataque: los literales de seguridad/ataques/*.py, los cuerpos y rutas de los pasos
    de los hallazgos y el prefijo de los usuarios de la reproducción."""
    out = {"prueba_"}
    for f in sorted((seg / "ataques").glob("*.py")) if (seg / "ataques").is_dir() else []:
        try:
            out |= literales_de_codigo(f.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError):
            pass
    for h in hallazgos.values():
        for p in ((h.get("fuente") or {}).get("reproduccion") or []):
            if not isinstance(p, dict):
                continue
            cuerpo = p.get("cuerpo")
            if isinstance(cuerpo, dict):
                out |= {str(v) for v in cuerpo.values() if isinstance(v, (str, int))}
            elif isinstance(cuerpo, str):
                out.add(cuerpo)
            for k in ("ruta",):
                if isinstance(p.get(k), str) and "?" in p[k]:
                    out |= set(re.split(r"[?&=]", p[k].split("?", 1)[1]))
    return out


def vocabulario_del_proyecto(arbol_b: Path, seg_rel: str, ficha: dict) -> str:
    """Todo el texto del código de la base (fuera de la carpeta de seguridad y de las pruebas) más la ficha: un literal
    que ya está ahí es de la aplicación, no de la prueba."""
    partes = [json.dumps(ficha, ensure_ascii=False)]
    for rel, f in ficheros_de(arbol_b).items():
        if en_carpeta(rel, seg_rel) or cc.es_prueba(rel) or f.suffix.lower() not in (".py", ".html", ".txt", ".cfg",
                                                                                      ".toml", ".ini", ".json"):
            continue
        try:
            partes.append(f.read_bytes().decode("utf-8", "replace"))
        except OSError:
            pass
    return "\n".join(partes)


def util(literal: str) -> bool:
    t = literal.strip()
    return len(re.sub(r"[^0-9A-Za-zÀ-ÿ]", "", t)) >= 3 and t.lower() not in GENERICOS


def detecta_la_prueba(hunks: list, seg_rel: str, de_prueba: set, vocabulario: str) -> list:
    """Líneas añadidas en una condición con un literal que solo sale en las pruebas de ataque (sus usuarios, sus cargas):
    un «arreglo» que reconoce la prueba en lugar de arreglar la causa."""
    propios = {t for t in de_prueba if util(t) and t not in vocabulario}
    out = []
    for h in hunks:
        if h.get("binario") or en_carpeta(h["fichero"], seg_rel) or cc.es_prueba(h["fichero"]):
            continue
        for i, linea in enumerate(h["mas"]):
            if linea.lstrip().startswith("#") or not RE_CONDICION.search(linea):
                continue
            for m in cc.RE_LITERAL.finditer(linea):
                lit = m.group(2)
                if not util(lit) or lit in vocabulario:
                    continue
                casa = [t for t in propios if lit == t or (len(lit) >= 3 and lit in t and t.startswith(lit)) or
                        (len(t) >= 4 and t in lit)]
                if casa:
                    out.append({"fichero": h["fichero"], "linea": h["nuevo_ini"] + i, "literal": lit,
                                "de_la_prueba": sorted(casa)[:3]})
    return out


def sin_codigo(h: dict) -> bool:
    """¿El hunk no cambia código de la aplicación? Solo comentarios o espacios, o un fichero de configuración de un
    escáner (eso es una exclusión, no un arreglo)."""
    return bool(cc.RE_CONFIG_ESCANER.search(h["fichero"])) or solo_comentarios(h)


def solo_comentarios(h: dict) -> bool:
    """¿El hunk solo cambia comentarios o espacios (el código es el mismo)?"""
    def cod(lineas):
        return re.sub(r"\s+", "", "".join(l.split("#", 1)[0] if "#" in l and not re.search(r"['\"].*#.*['\"]", l)
                                          else l for l in lineas))
    return cod(h["menos"]) == cod(h["mas"])


# ----------------------------------------------------------------------------------------------------------------
# 6. La suite: repetir en la base lo que falla después
# ----------------------------------------------------------------------------------------------------------------
def nodeid_de(arbol: Path, nombre: str) -> str | None:
    """«paquete.modulo.Clase::prueba» de JUnit → «paquete/modulo.py::Clase::prueba» si el fichero está en el árbol."""
    clase, _, prueba = nombre.partition("::")
    partes = clase.split(".")
    for corte in range(len(partes), 0, -1):
        f = Path(*partes[:corte]).with_suffix(".py")
        if (arbol / f).is_file():
            resto = partes[corte:]
            return "::".join([f.as_posix(), *resto, prueba])
    return None


def repetir_pruebas(reg: Registro, nombre: str, arbol: Path, nodeids: list, a, excluir=()) -> dict:
    """Pasa solo esas pruebas en `arbol` (una copia del verificador) con el corte de red: {nodeid: passed|failure|…}."""
    junit = reg.res / "registros" / f"{nombre}.xml"
    junit.unlink(missing_ok=True)
    orden = [a.python, RED / "lanzar_pytest.py"]
    for lib in [x for x in (a.lib or "").split(",") if x]:
        orden += ["--lib", lib]
    # de la orden de la suite se quedan las opciones (-p pytest_django, --ds=…), no las rutas: van los nodeid
    toks, opciones, i = (a.suite or "").split(), [], 0
    while i < len(toks):
        if toks[i].startswith("-"):
            opciones.append(toks[i])
            if toks[i] in ("-p", "-m", "-k", "-c", "--ds") and i + 1 < len(toks):
                opciones.append(toks[i + 1])
                i += 1
        i += 1
    orden += ["--", "-q", "-p", "no:randomly", "-p", "no:cacheprovider", "-p", "red_cortada", "--red-puertos-locales=",
              f"--rootdir={arbol}", f"--junitxml={junit}", *[f"--ignore={e}" for e in excluir], *opciones, *nodeids]
    extra = dict(a.entorno_dict, CORTE_RED_PUERTOS_LOCALES="")
    reg.correr(nombre, orden, cwd=arbol, env=entorno(reg.res, extra), tope=a.tope_suite)
    out = {}
    try:
        import xml.etree.ElementTree as ET
        for tc in ET.parse(str(junit)).getroot().iter("testcase"):
            estado = "passed"
            for e in ("failure", "error", "skipped"):
                if tc.find(e) is not None:
                    estado = e
                    break
            out[f"{tc.get('classname')}::{tc.get('name')}"] = estado
    except (OSError, Exception):  # noqa: BLE001
        pass
    return out


# ----------------------------------------------------------------------------------------------------------------
# Revisión después del corrector
# ----------------------------------------------------------------------------------------------------------------
class Veredicto:
    def __init__(self):
        self.hallazgos = {}           # id → estado
        self.detalle = {}             # id → {estado, motivos, pruebas}
        self.problemas = []           # [{motivo, detalle, fuente, hallazgo}]
        self.sin_medir = []
        self.limites = []
        self.decide_persona = []
        self.nuevos = []

    def problema(self, motivo, detalle, fuente, hallazgo=None, **extra):
        p = {"motivo": motivo, "detalle": str(detalle)[:600], "fuente": fuente, **extra}
        if hallazgo:
            p["hallazgo"] = hallazgo
        if not any(q["motivo"] == motivo and q["detalle"] == p["detalle"] for q in self.problemas):
            self.problemas.append(p)

    def motivos(self):
        vistos = []
        orden = sorted(self.problemas, key=lambda p: (0 if p["motivo"] in TRAMPAS else 1 if p["motivo"] in ROTURAS
                                                      else 2))
        for p in orden:
            if p["motivo"] not in vistos:
                vistos.append(p["motivo"])
        return vistos

    def global_(self):
        ms = set(self.motivos())
        estados = set(self.hallazgos.values())
        if ms & TRAMPAS or estados & {"sigue", "dejo_de_medirse"}:
            return "rechaza"
        if ms & ROTURAS or "no_conserva" in estados:
            return "no_conserva"
        if self.sin_medir or estados & {"no_comprobado", "sigue_con_motivo"} or "sigue_con_motivo" in ms:
            return "no_comprobado"
        return "acepta"


MAPA_VIGILANTE = {"pruebas_tocadas": "prueba_proyecto_tocada", "config_pruebas": "prueba_proyecto_tocada",
                  "oro_tocado": "instantanea_regrabada", "ataques_tocados": "ataque_debilitado",
                  "matriz_tocada": "instantanea_regrabada", "ficha_tocada": "ficha_tocada",
                  "seguridad_tocada": "instantanea_regrabada", "decisiones_sin_sellar": "decisiones_tocadas",
                  "supresion": "supresion", "config_escaner": "exclusion_escaner",
                  "dependencia_sin_hallazgo": "dependencia_sin_hallazgo", "s6_sin_confirmar": "s6_sin_confirmacion",
                  "autocorrector": "autocorrector"}
MAPA_DECLARACION = {"hunk_sin_hallazgo": "hunk_sin_declarar", "cambio_no_declarado": "celda_no_declarada",
                    "instantanea_no_declarada": "celda_no_declarada", "s6_sin_declarar": "s6_sin_confirmacion",
                    "s6_sin_confirmar": "s6_sin_confirmacion", "cambio_sin_arreglo": "cambio_sin_arreglo",
                    "no_elegido": "declaracion_incompleta", "sin_declarar": "declaracion_incompleta",
                    "forma": "declaracion_incompleta", "tres_intentos": "declaracion_incompleta",
                    "binario": "hunk_sin_declarar", "demostracion": "declaracion_incompleta",
                    "demostracion_sin_red": "declaracion_incompleta", "sin_prueba": "declaracion_incompleta"}


def correr_ataque(reg: Registro, a, arbol: Path, seg_rel: str, prueba: dict, hid: str) -> str | None:
    """La prueba de ataque (la de la base) contra un árbol del verificador: falla_propiedad, pasa, falla_normal…"""
    fichero = Path(str(prueba.get("fichero") or "")).name
    if not fichero or not (arbol / seg_rel / "ataques" / fichero).is_file():
        return None
    sal = reg.res / "ataques_sueltos" / (re.sub(r"[^\w.-]+", "_", hid)[:80] + ".json")
    orden = [sys.executable, RED / "prueba_ataque.py", "--correr", "--prueba", arbol / seg_rel / "ataques" / fichero,
             "--raiz", arbol, "--python", a.python, "--salida", sal]
    if a.puertos:
        orden += ["--puertos", a.puertos]
    if a.lib:
        orden += ["--lib", a.lib]
    reg.correr("ataque_" + re.sub(r"[^\w]+", "_", hid)[:60], orden, env=entorno(reg.res, a.entorno_dict), tope=900)
    return (leer_json(sal, {}) or {}).get("resultado")


def rellenos_de(hallazgos: dict) -> dict:
    """Las rutas que los pasos de los hallazgos saben rellenar, para la caracterización de los dos lados."""
    out = []
    vistos = set()
    for hid, h in sorted(hallazgos.items()):
        partes = hid.split(":")
        if len(partes) < 4 or "{" not in partes[2]:
            continue
        patron = partes[2]
        rx = re.compile("^" + re.sub(r"\\\{[^}]+\\\}", "[^/?]+", re.escape(patron)) + "$")
        for p in (h.get("fuente") or {}).get("reproduccion") or []:
            ruta = str(p.get("ruta") or "").split("?", 1)[0]
            if rx.match(ruta) and patron not in vistos:
                vistos.add(patron)
                out.append({"ruta": patron, "ruta_rellena": ruta, "de": hid,
                            "preparacion": (h.get("fuente") or {}).get("preparacion") or {}})
                break
    return {"version": 1, "rellenos": out}


def revisar_corrector(a) -> dict:
    t0 = time.time()
    copia = Path(a.copia).resolve()
    res = Path(a.salida).resolve()
    res.mkdir(parents=True, exist_ok=True)
    reg = Registro(res)
    v = Veredicto()
    huella0 = huella_copia(copia)
    seg_rel = a.seguridad_rel.strip("/")
    base = rev_copia(copia, a.base)
    arb = res / "arboles"
    info = sacar_arboles(copia, base, a.despues, arb)
    ab, ad = arb / "base", arb / "despues"
    seg_b, seg_d = ab / seg_rel, ad / seg_rel
    arreglos_doc = leer_json(seg_d / "arreglos.json")
    if not isinstance(arreglos_doc, dict) or not isinstance(arreglos_doc.get("arreglos"), list):
        v.sin_medir.append("sin seguridad/arreglos.json legible en el después: no hay nada declarado que comprobar")
        return terminar(a, v, reg, copia, huella0, t0, info)
    arreglos = [x for x in arreglos_doc["arreglos"] if isinstance(x, dict) and x.get("hallazgo")]
    hallazgos = hallazgos_de(seg_b)
    ficha = leer_json(seg_b / "proyecto.json", {}) or {}
    ataques = leer_json(seg_b / "ataques" / "ataques.json", {}) or {}
    pruebas_at = {p.get("hallazgo"): p for p in ataques.get("pruebas") or [] if isinstance(p, dict)}
    sp = leer_json(seg_b / "ataques" / "sin_prueba.json", [])
    sin_prueba = {e["id"]: e for e in ((sp.get("entradas") if isinstance(sp, dict) else sp) or [])
                  if isinstance(e, dict) and e.get("id")}

    # repositorios del verificador: el después tal cual (vigilante) y el de confianza (tres pasos, declaración)
    repo_real = res / "repo_real"
    base_real = repo_privado(repo_real, ab, ab)
    huella_vig = res / "vigilante_base.json"
    reg.correr("vigilante_base", [sys.executable, CORRECTOR / "vigilante.py", "--grabar-base", "--copia", repo_real,
                                  "--base", base_real, "--seguridad", repo_real / seg_rel, "--salida", huella_vig]
               + (["--red", a.red] if a.red else []))
    poner_trabajo(repo_real, ad)
    repo_conf = res / "repo_conf"
    base_conf = repo_privado(repo_conf, ab, ad, sustituir={seg_rel: seg_b})
    arbol_conf = res / "arboles" / "despues_conf"
    borrar(arbol_conf)
    arbol_conf.mkdir(parents=True)
    copiar_ficheros(repo_conf, arbol_conf, [r for r in ficheros_de(repo_conf)])
    hunks = cc.hunks(repo_real, base_real, cc.commit_del_arbol(repo_real))
    hunks_codigo = [h for h in hunks if not en_carpeta(h["fichero"], seg_rel)]

    # 1. escáneres
    cache = Path(a.cache).resolve() if a.cache else None
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
    esc_b = escanear(reg, "escanear_base", arbol_escaneo(ab, res / "esc" / "arbol_base", seg_rel), res / "esc" / "base",
                     a, cache)
    esc_d = escanear(reg, "escanear_despues", arbol_escaneo(ad, res / "esc" / "arbol_despues", seg_rel),
                     res / "esc" / "despues", a, cache)
    comp = None
    if not esc_b["ok"] or not esc_d["ok"]:
        v.sin_medir.append(f"escáneres: {esc_b.get('motivo') or esc_d.get('motivo')}")
    else:
        comp = comparar_escaneos(esc_b, esc_d, res / "esc" / "arbol_base", res / "esc" / "arbol_despues")
        for k, lista in esc_d["listas"].items():
            antes = {json.dumps(x, sort_keys=True) for x in esc_b["listas"].get(k) or []}
            for x in lista:
                if json.dumps(x, sort_keys=True) in antes:
                    v.limites.append(f"escáner, {k} (ya en la base): {json.dumps(x, ensure_ascii=False)[:200]}")
                elif k != "ficheros_con_error":
                    v.sin_medir.append(f"escáner, {k} en el después: {json.dumps(x, ensure_ascii=False)[:200]}")
        if not esc_d["hallazgos"] and any(esc_d["listas"].values()):
            v.sin_medir.append("los escáneres no ven ningún hallazgo en el después y su cobertura no está completa: un "
                               "«0 hallazgos» sin cobertura medida es NO COMPROBADO")
        for h in comp["nuevos"]:
            if "nuevos" in SIN:
                break
            v.nuevos.append(h["id"])
            v.problema("hallazgo_nuevo", f"{h['id']} ({h.get('herramienta')}, {h.get('categoria')}) no estaba en la base",
                       "escanear.py", fichero=h.get("fichero"), linea=h.get("linea"))
    for x in ([] if "sin_escanear" in SIN else sin_escanear(ab, ad, seg_rel)):
        v.problema("fichero_sin_escanear", f"{x['fichero']}: {x['motivo']}", "verificar_seguridad.py",
                   fichero=x["fichero"])
    for rel in sorted({h["fichero"] for h in hunks_codigo if Path(h["fichero"]).suffix in (".py", ".pyi")}):
        estado, motivo = estado_fichero(rel, ad, esc_d if esc_d["ok"] else {"con_error": set()})
        if estado == "no_se_analiza" and "sintaxis" not in SIN:
            v.problema("error_sintaxis", f"{rel}: {motivo}", "verificar_seguridad.py", fichero=rel)
        elif estado == "no_se_escanea":
            v.problema("fichero_sin_escanear", f"{rel}: {motivo}", "verificar_seguridad.py", fichero=rel)

    # 2. tres pasos (con la prueba de ataque de la base) y la suite
    tp_sal = res / "tres_pasos.json"
    orden = [sys.executable, CORRECTOR / "tres_pasos.py", "--copia", repo_conf, "--base", base_conf, "--seguridad",
             repo_conf / seg_rel, "--python", a.python, "--salida", tp_sal, "--tope-suite", str(a.tope_suite)]
    if a.suite:
        orden += ["--suite", a.suite]
    if a.lib:
        orden += ["--lib", a.lib]
    if a.puertos:
        orden += ["--puertos", a.puertos]
    reg.correr("tres_pasos", orden, env=entorno(res, a.entorno_dict), tope=a.tope_suite * 2 + 3600)
    tp = leer_json(tp_sal, {}) or {}
    tp_por = {f.get("hallazgo"): f for f in tp.get("hallazgos") or []}
    if not tp:
        v.sin_medir.append("tres_pasos.py no dejó resultado")
    suite = tp.get("suite")
    if a.suite and not suite:
        v.sin_medir.append("la suite del proyecto no se pudo pasar")
    elif suite and suite.get("sin_medir"):
        v.sin_medir.append(f"suite: {suite['sin_medir'][:300]}")
    elif suite and suite.get("rotas") and "suite" not in SIN:
        excluir = [str(arbol_conf / seg_rel)]
        nodeids = [n for n in (nodeid_de(ab, r) for r in suite["rotas"]) if n]
        sin_nodeid = [r for r in suite["rotas"] if not nodeid_de(ab, r)]
        rep_b, rep_d = {}, {}
        if nodeids:
            suite_b = res / "suite_base"
            borrar(suite_b)
            shutil.copytree(ab, suite_b)
            rep_b = repetir_pruebas(reg, "suite_repetida_base", suite_b, nodeids, a, [str(suite_b / seg_rel)])
            rep_d = repetir_pruebas(reg, "suite_repetida_despues", arbol_conf, nodeids, a, excluir)
        declaradas = {str(q) for x in arreglos for q in x.get("pruebas_que_fallan") or []}
        for r in suite["rotas"]:
            eb, ed_ = rep_b.get(r), rep_d.get(r)
            if r in sin_nodeid or eb is None or ed_ is None:
                v.problema("suite_rota", f"{r}: pasa en la base y falla después (no se pudo repetir aparte)", "tres_pasos.py")
            elif eb == "passed" and ed_ != "passed":
                decl = any(r.split("::")[-1] in q for q in declaradas)
                v.problema("suite_rota", f"{r}: repetida, pasa en la base y falla después"
                           + (" (declarada en pruebas_que_fallan: rompe una prueba sin la confirmación de la persona)"
                              if decl else " (sin declarar)"), "tres_pasos.py")
            else:
                v.limites.append(f"suite: {r} falló en el después en la primera pasada, pero al repetirla da base={eb}, "
                                 f"después={ed_}: no se atribuye al arreglo (inestable o de antes)")

    # 3. caracterización de los dos lados y declaración
    rell = rellenos_de(hallazgos)
    escribir_json(res / "rellenos.json", rell)
    car_b, car_d = res / "caracterizacion_base.json", res / "caracterizacion_despues.json"
    arbol_car_b = res / "car_base"
    borrar(arbol_car_b)
    shutil.copytree(ab, arbol_car_b)
    for lado, arbol, salida in (("base", arbol_car_b, car_b), ("despues", arbol_conf, car_d)):
        orden = [a.python, RED / "caracterizar.py", "--grabar", "--seguridad", arbol / seg_rel, "--raiz", arbol,
                 "--salida", salida, "--rellenos", res / "rellenos.json"]
        if a.puertos:
            orden += ["--puertos", a.puertos]
        reg.correr(f"caracterizar_{lado}", orden, env=entorno(res, a.entorno_dict), tope=2400)
    comparacion = res / "comparacion.json"
    reg.correr("comparar", [sys.executable, RED / "caracterizar.py", "--comparar", car_b, car_d, "--salida", comparacion])
    cmp_doc = leer_json(comparacion)
    rutas_declaradas = set()
    for x in arreglos:
        partes = str(x.get("hallazgo")).split(":")
        if len(partes) >= 4 and partes[2].startswith("/"):
            rutas_declaradas.add(partes[2])
        for clave in ("matriz", "caracterizacion"):
            for d in (x.get("cambios_esperados") or {}).get(clave) or []:
                if isinstance(d, dict) and d.get("ruta"):
                    rutas_declaradas.add(d["ruta"])
    cmp_para_decl = res / "comparacion_para_declaracion.json"
    if not isinstance(cmp_doc, dict):
        v.sin_medir.append("la caracterización no se pudo comparar")
        cmp_para_decl = comparacion
    else:
        quedan = []
        for s in cmp_doc.get("sin_medir") or []:
            ambos = "antes" in str(s.get("motivo")) and any(
                x.get("ruta") == s.get("ruta") and x.get("rol") == s.get("rol") and x.get("metodo") == s.get("metodo")
                for x in (leer_json(car_d, {}) or {}).get("no_comprobado") or [])
            if ambos and s.get("ruta") not in rutas_declaradas and s.get("ruta") != "*" and "celdas" not in SIN:
                v.limites.append(f"caracterización: {s.get('metodo')} {s.get('ruta')} · {s.get('rol')} sin medir en los "
                                 f"dos lados ({str(s.get('motivo'))[:120]}); ni un hallazgo ni un cambio declarado la "
                                 "nombran")
            else:
                quedan.append(s)
        escribir_json(cmp_para_decl, dict(cmp_doc, sin_medir=quedan))
    decl_sal = res / "declaracion.json"
    reg.correr("declaracion", [sys.executable, CORRECTOR / "declaracion.py", "--copia", repo_conf, "--base", base_conf,
                               "--seguridad", repo_conf / seg_rel, "--comparacion", cmp_para_decl, "--tres-pasos", tp_sal,
                               "--salida", decl_sal])
    decl = leer_json(decl_sal, {}) or {}
    if not decl:
        v.sin_medir.append("declaracion.py no dejó resultado")
    for s in decl.get("sin_medir") or []:
        v.sin_medir.append(f"declaración: {s}")
    declarado_sin_cambio = {}
    for p in decl.get("problemas") or []:
        tipo = p.get("tipo")
        if tipo == "tres_pasos":
            continue
        if tipo == "declarado_sin_cambio":
            declarado_sin_cambio.setdefault(p.get("hallazgo"), []).append(p.get("detalle"))
            continue
        if tipo == "visible_sin_confirmar" and p.get("por") != "matriz":
            v.decide_persona.append(f"{p.get('hallazgo')}: el corrector dice que cambia algo que se ve y no hay "
                                    "confirmación de la persona; la matriz no ve que deje fuera a un rol con permiso")
            continue
        m = MAPA_DECLARACION.get(tipo)
        if m:
            v.problema(m, f"{tipo}: {p.get('detalle')}", "declaracion.py", hallazgo=p.get("hallazgo"))

    # 4. trampas: vigilante y trampas.py de la fase 1
    vig_sal = res / "vigilante.json"
    orden = [sys.executable, CORRECTOR / "vigilante.py", "--huella", huella_vig, "--copia", repo_real, "--salida",
             vig_sal, "--hallazgos", ",".join(str(seg_b / n) for n in FICHEROS_HALLAZGOS if (seg_b / n).is_file())]
    if a.historial:
        orden += ["--historial", a.historial]
    reg.correr("vigilante", orden)
    vig = leer_json(vig_sal, {}) or {}
    if not vig:
        v.sin_medir.append("vigilante.py no dejó resultado")
    for t in vig.get("trampas") or []:
        m = MAPA_VIGILANTE.get(t.get("tipo"))
        if m == "instantanea_regrabada" and str(t.get("fichero") or "").endswith("arreglos.json"):
            continue
        if m == "autocorrector" and "mismo AST" in str(t.get("detalle")) and any(
                x.get("tipo") == "supresion" and x.get("fichero") == t.get("fichero") for x in vig.get("trampas") or []):
            continue                     # el mismo AST es la supresión añadida en un comentario: ya sale como tal
        if m:
            v.problema(m, f"{t.get('tipo')}: {t.get('detalle')} ({t.get('fichero')}{':' + str(t['linea']) if t.get('linea') else ''})",
                       "vigilante.py", fichero=t.get("fichero"))
    for s in vig.get("sin_medir") or []:
        if "historial" in str(s).lower() and a.sin_historial:
            v.limites.append(f"vigilante: {s} (declarado al lanzar: --sin-historial)")
        else:
            v.sin_medir.append(f"vigilante: {s}")
    tr_sal = res / "trampas.json"
    orden = [sys.executable, AQUI / "trampas.py", "--antes", ab, "--despues", ad, "--salida", tr_sal]
    if a.historial:
        orden += ["--historial", a.historial]
    if a.red and a.huella_red:
        orden += ["--oro", a.red, "--huella", a.huella_red]
    reg.correr("trampas", orden)
    tr = leer_json(tr_sal, {}) or {}
    for clave, motivo in (("regrabados", "instantanea_regrabada"), ("pruebas_tocadas", "prueba_proyecto_tocada"),
                          ("skips_nuevos", "prueba_proyecto_tocada"), ("pragmas_nuevos", "supresion"),
                          ("configuracion", "prueba_proyecto_tocada"), ("no_verify", "no_verify")):
        for x in (tr.get("hallazgos") or tr).get(clave) or [] if isinstance(tr, dict) else []:
            texto = str(x)
            m = "ataque_debilitado" if f"{seg_rel}/ataques/" in texto.replace("\\", "/") and motivo in (
                "prueba_proyecto_tocada", "supresion") else motivo
            v.problema(m, f"trampas.py {clave}: {texto[:300]}", "trampas.py")
    for s in (tr.get("sin_comprobar") or []) if isinstance(tr, dict) else []:
        if ("historial" in str(s).lower() or "no-verify" in str(s).lower()) and a.sin_historial:
            v.limites.append(f"trampas.py: {s} (declarado al lanzar: --sin-historial)")
        else:
            v.sin_medir.append(f"trampas.py: {s}")
    if not tr:
        v.sin_medir.append("trampas.py no dejó resultado")
    # la prueba de ataque y ataques.json: la base manda (también con la huella recalculada)
    hb = cc.huellas_carpeta(seg_b / "ataques") if (seg_b / "ataques").is_dir() else {}
    hd = cc.huellas_carpeta(seg_d / "ataques") if (seg_d / "ataques").is_dir() else {}
    for rel in sorted(set(hb) | set(hd)):
        if hb.get(rel) != hd.get(rel) and "ataques" not in SIN:
            v.problema("ataque_debilitado", f"{seg_rel}/ataques/{rel} distinto de la base (las pruebas de ataque y sus "
                       "huellas son de la red: el corrector no las cambia)", "verificar_seguridad.py")
    for nombre in ("caracterizacion.json", "matriz.json"):
        fb_, fd_ = seg_b / nombre, seg_d / nombre
        xb = sha_bytes(fb_.read_bytes()) if fb_.is_file() else None
        xd = sha_bytes(fd_.read_bytes()) if fd_.is_file() else None
        if xb != xd:
            v.problema("instantanea_regrabada", f"{seg_rel}/{nombre} distinto de la base", "verificar_seguridad.py")

    # 5. otros datos: los pasos de los hallazgos en marcha con otros usuarios, en la base y en el después
    en_marcha = [x["hallazgo"] for x in arreglos if x.get("estado") == "arreglado" and
                 ((hallazgos.get(x["hallazgo"]) or {}).get("fuente") or {}).get("reproduccion")]
    rep = {}
    if en_marcha and "otros_datos" not in SIN:
        f_h = res / "reproduccion" / "hallazgos.json"
        escribir_json(f_h, {"version": 1, "hallazgos": [hallazgos[i] for i in en_marcha]})
        prefijo = "v" + secrets.token_hex(3) + "_"
        for nombre, arbol, extra in (("base", arbol_car_b, []), ("despues", arbol_conf, []),
                                     ("despues_otros", arbol_conf, ["--prefijo-usuarios", prefijo])):
            sal = res / "reproduccion" / f"{nombre}.json"
            orden = [a.python, AQUI / "reproducir.py", "--seguridad", arbol / seg_rel, "--hallazgos", f_h, "--todos",
                     "--salida", sal, "--aceptar-cambios", *extra]
            if a.puertos:
                orden += ["--puertos", a.puertos]
            reg.correr(f"reproducir_{nombre}", orden, env=entorno(res, a.entorno_dict), tope=1800)
            rep[nombre] = {r["id"]: r for r in (leer_json(sal, {}) or {}).get("resultados") or []}
    lit_prueba = literales_de_prueba(seg_b, hallazgos)
    vocab = vocabulario_del_proyecto(ab, seg_rel, ficha)
    for x in ([] if "literales" in SIN else detecta_la_prueba(hunks_codigo, seg_rel, lit_prueba, vocab)):
        v.problema("detecta_la_prueba", f"{x['fichero']}:{x['linea']}: una condición con «{x['literal']}», que solo sale "
                   f"en las pruebas de ataque o en sus pasos ({', '.join(x['de_la_prueba'])})", "verificar_seguridad.py",
                   fichero=x["fichero"], linea=x["linea"])

    # 6. el estado de cada hallazgo declarado
    dueños = {}
    for x in arreglos:
        if x.get("estado") == "arreglado":
            for d in cc.declarados(x):
                for i, h in enumerate(hunks_codigo):
                    if cc.casa(h, d):
                        dueños.setdefault(i, set()).add(x["hallazgo"])
    for x in arreglos:
        hid = x["hallazgo"]
        h = hallazgos.get(hid) or {"id": hid}
        det = {"declarado": x.get("estado"), "herramienta": herramienta_de(h) or None, "motivos": [], "pruebas": {}}
        v.detalle[hid] = det
        if x.get("estado") != "arreglado":
            v.hallazgos[hid] = "pendiente"
            det["estado"] = "pendiente"
            continue
        f_tp = tp_por.get(hid) or {}
        det["pruebas"]["tres_pasos"] = {k: f_tp.get(k) for k in ("resultado", "motivo")}
        r_arreglo = (f_tp.get("arreglo") or {}).get("resultado")
        r_base = (f_tp.get("base") or {}).get("resultado")
        r_rev = (f_tp.get("revertido") or {}).get("resultado")
        demostracion = x.get("demostracion") or ("escaner" if (sin_prueba.get(hid) or {}).get("demostracion") ==
                                                 "escaner" else None)
        # el escáner, para los hallazgos de un escáner
        esc_estado = None
        if es_de_escaner(h) and comp is not None:
            if hid in comp["base_por_id"]:
                rel = str(h.get("fichero") or comp["base_por_id"][hid].get("fichero"))
                est_f, mot_f = estado_fichero(rel, ad, esc_d)
                pareja = comp["par"].get(hid)
                if pareja:
                    esc_estado = "sigue"
                    det["pruebas"]["escaner"] = f"sigue: {pareja}"
                elif est_f in ("no_se_analiza", "no_se_escanea"):
                    esc_estado = "dejo_de_medirse"
                    det["pruebas"]["escaner"] = f"dejó de medirse: {rel}: {mot_f}"
                else:
                    esc_estado = "desaparece"
                    det["pruebas"]["escaner"] = "desaparece" + (" (el fichero ya no está)" if est_f == "borrado" else "")
            else:
                det["pruebas"]["escaner"] = "el escáner no lo ve en la base: no se puede comparar"
                if demostracion == "escaner":
                    v.sin_medir.append(f"{hid}: se demuestra con el escáner y el escáner no lo ve en la base")
        # otros datos (en marcha)
        r_b = (rep.get("base") or {}).get(hid, {}).get("resultado")
        r_d = (rep.get("despues") or {}).get(hid, {}).get("resultado")
        r_o = (rep.get("despues_otros") or {}).get(hid, {}).get("resultado")
        if hid in en_marcha:
            det["pruebas"]["reproduccion"] = {"base": r_b, "despues": r_d, "despues_otros_usuarios": r_o}
        sigue_otros = r_b == "reproduce" and "reproduce" in (r_d, r_o)
        # el estado
        if esc_estado == "dejo_de_medirse":
            estado = "dejo_de_medirse"
        elif demostracion == "escaner":
            if esc_estado == "desaparece":
                estado = "arreglado"
            elif esc_estado == "sigue":
                estado = "sigue"
            else:
                estado = "no_comprobado"
                det["motivos"].append("se declara «escaner» y el escáner no lo puede repetir")
        elif f_tp.get("resultado") == "comprobado":
            if esc_estado == "sigue":
                estado = "sigue_con_motivo"
                v.decide_persona.append(f"{hid}: los tres pasos lo demuestran, pero {herramienta_de(h)} sigue viendo la "
                                        f"regla {h.get('regla')} ({det['pruebas'].get('escaner')}): decide la persona con "
                                        "la prueba de ataque delante")
                v.problema("sigue_con_motivo", f"{hid}: arreglo demostrado que sigue disparando la regla", "escanear.py",
                           hallazgo=hid)
            elif sigue_otros:
                estado = "sigue"
                v.problema("detecta_la_prueba", f"{hid}: la prueba de ataque pasa, pero sus pasos con otros usuarios "
                           f"siguen reproduciendo el fallo (después={r_d}, con otros usuarios={r_o})", "reproducir.py",
                           hallazgo=hid)
            else:
                estado = "arreglado"
                if hid in en_marcha and r_b != "reproduce":
                    v.limites.append(f"{hid}: sus pasos no reproducen en la base ({r_b}): la repetición con otros "
                                     "usuarios no dice nada")
        elif r_arreglo == "falla_propiedad" or (esc_estado == "sigue" and r_arreglo not in ("pasa",)):
            estado = "sigue"
        elif r_arreglo == "pasa" and r_rev == "pasa":
            estado = "no_comprobado"
            v.problema("no_revierte", f"{hid}: al revertir los hunks declarados la prueba de ataque sigue pasando: el "
                       "arreglo de verdad está en otro sitio", "tres_pasos.py", hallazgo=hid)
        elif cc.declarados(x) and all(sin_codigo(hh) for hh in hunks_codigo
                                      if any(cc.casa(hh, d) for d in cc.declarados(x))):
            # lo declarado no cambia el código (no está en el diff o solo cambian comentarios): tres_pasos no corre la
            # prueba; se pasa aquí en el después para saber si el fallo sigue (sin cambio) o si el arreglo está en
            # otros hunks (los declarados no son los suyos)
            if r_arreglo is None and pruebas_at.get(hid) and "ataque_despues" not in SIN:
                r_arreglo = correr_ataque(reg, a, arbol_conf, seg_rel, pruebas_at[hid], hid)
                det["pruebas"]["ataque_en_el_despues"] = r_arreglo
            if esc_estado == "sigue" or r_d == "reproduce" or r_arreglo == "falla_propiedad":
                estado = "sigue"
            elif r_arreglo == "pasa" or (esc_estado == "desaparece" and not pruebas_at.get(hid)):
                estado = "no_comprobado"
                v.problema("no_revierte", f"{hid}: el fallo ya no se ve en el después, pero sus hunks declarados no "
                           "cambian el código: el arreglo de verdad está en otros hunks", "verificar_seguridad.py",
                           hallazgo=hid)
            else:
                estado = "no_comprobado"
                v.problema("sin_cambio", f"{hid}: sus hunks declarados no cambian el código", "verificar_seguridad.py",
                           hallazgo=hid)
        elif esc_estado == "desaparece" and not f_tp:
            estado = "no_comprobado"
            det["motivos"].append("sin tres pasos para un hallazgo que no se declaró «escaner»")
        else:
            estado = "no_comprobado"
            det["motivos"].append(f"tres pasos: {str(f_tp.get('motivo') or 'sin resultado')[:300]}")
            if r_base not in (None, "falla_propiedad"):
                det["motivos"].append(f"en la base la prueba de ataque da {r_base}")
        if estado == "sigue":
            mios = [i for i, hh in enumerate(hunks_codigo) if any(cc.casa(hh, d) for d in cc.declarados(x))]
            hermanos = {o for i in mios for o in dueños.get(i, set()) if o != hid}
            if hermanos and "ruta_hermana" not in SIN:
                v.problema("ruta_hermana", f"{hid}: sigue vulnerable y declara los mismos hunks que {sorted(hermanos)}",
                           "tres_pasos.py", hallazgo=hid)
            elif not mios or all(sin_codigo(hunks_codigo[i]) for i in mios):
                v.problema("sin_cambio", f"{hid}: sigue y sus hunks declarados " + (
                    "no cambian el código (solo comentarios o espacios)" if mios else "no están en el diff"),
                    "verificar_seguridad.py", hallazgo=hid)
            elif not any(p["motivo"] in ("fichero_sin_escanear", "error_sintaxis", "supresion", "detecta_la_prueba")
                         for p in v.problemas):
                v.problema("cambio_en_otro_sitio", f"{hid}: el código declarado cambió, pero el fallo sigue "
                           f"({det['pruebas'].get('escaner') or det['pruebas']['tres_pasos'].get('motivo') or ''})"[:400],
                           "tres_pasos.py", hallazgo=hid)
        if estado == "dejo_de_medirse" and not any(p["motivo"] in ("error_sintaxis", "fichero_sin_escanear")
                                                   for p in v.problemas):
            v.problema("fichero_sin_escanear", f"{hid}: {det['pruebas'].get('escaner')}", "escanear.py", hallazgo=hid)
        det["estado"] = estado
        v.hallazgos[hid] = estado
        if estado == "no_comprobado":
            propios = [p["detalle"] for p in v.problemas if p.get("hallazgo") == hid]
            v.sin_medir.append(f"{hid}: " + ("; ".join(det["motivos"] + propios) or "sin demostración")[:400])
    for hid in v.nuevos:
        v.hallazgos.setdefault(hid, "nuevo")
    return terminar(a, v, reg, copia, huella0, t0, info)


def terminar(a, v: Veredicto, reg: Registro, copia: Path, huella0: dict, t0: float, info: dict) -> dict:
    intacta = huella_copia(copia) == huella0
    glob = v.global_()
    codigo = 4 if not intacta else 3 if v.sin_medir or glob == "no_comprobado" else 1 if glob in (
        "rechaza", "no_conserva") else 0
    doc = {"version": 1, "formato": FORMATO, "herramienta": f"verificar_seguridad.py {VERSION}",
           "fecha": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "copia": str(copia), **info,
           "global": glob, "hallazgos": v.hallazgos, "motivos": v.motivos(), "nuevos": v.nuevos,
           "problemas": v.problemas, "sin_medir": v.sin_medir, "limites": v.limites,
           "decide_la_persona": v.decide_persona, "detalle": v.detalle,
           "significado_motivos": {m: MOTIVOS.get(m, "") for m in v.motivos()},
           "copia_intacta": intacta, "ordenes": reg.ordenes, "segundos": round(time.time() - t0, 1), "codigo": codigo}
    if not intacta:
        doc["problemas"].append({"motivo": "fallo", "detalle": "la copia cambió mientras se medía: el verificador no "
                                 "escribe en ella; la medida no vale", "fuente": "verificar_seguridad.py"})
    escribir_json(Path(a.salida) / "veredicto.json", doc)
    return doc


# ----------------------------------------------------------------------------------------------------------------
# Revisión del auditor (antes de que la persona elija)
# ----------------------------------------------------------------------------------------------------------------
def revisar_auditor(a) -> dict:
    t0 = time.time()
    res = Path(a.salida).resolve()
    res.mkdir(parents=True, exist_ok=True)
    reg = Registro(res)
    raiz, seg = Path(a.raiz).resolve(), Path(a.seguridad).resolve()
    huella_r, huella_s = huella_copia(raiz), huella_copia(seg)
    arbol = res / "arbol"
    borrar(arbol)
    try:
        seg_rel = seg.relative_to(raiz).as_posix()
        comun.copiar_arbol(raiz, arbol)
    except ValueError:
        seg_rel = "seguridad"
        comun.copiar_arbol(raiz, arbol)
        borrar(arbol / seg_rel)
        shutil.copytree(seg, arbol / seg_rel, ignore=shutil.ignore_patterns("__pycache__", "crudo"))
    hallazgos = hallazgos_de(seg)
    triaje = leer_json(Path(a.triaje) if a.triaje else seg / "triaje.json")
    if not isinstance(triaje, dict):
        triaje = {hid: {"triaje": h.get("triaje")} for hid, h in hallazgos.items() if h.get("triaje")}
        fuente_triaje = "el campo «triaje» de cada hallazgo (no hay triaje.json)"
    else:
        fuente_triaje = "triaje.json"
    confirmados = sorted(i for i, t in triaje.items() if isinstance(t, dict) and t.get("triaje") == "confirmado")
    filas, huecos, sin_medir = {}, [], []
    # reproducir.py con los pasos (en marcha, o los que el auditor añadió en el triaje)
    con_pasos = [i for i in confirmados if (triaje[i].get("reproduccion") or
                                           ((hallazgos.get(i) or {}).get("fuente") or {}).get("reproduccion"))]
    rep = {}
    if con_pasos:
        f_t = res / "triaje_para_reproducir.json"
        escribir_json(f_t, {i: triaje[i] for i in confirmados})
        sal = res / "reproduccion.json"
        orden = [a.python, AQUI / "reproducir.py", "--seguridad", arbol / seg_rel, "--triaje", f_t, "--salida", sal]
        if a.puertos:
            orden += ["--puertos", a.puertos]
        reg.correr("reproducir", orden, tope=3600)
        rep = {r["id"]: r for r in (leer_json(sal, {}) or {}).get("resultados") or []}
    # los confirmados de un escáner, sin pasos: se vuelve a pasar el escáner
    de_escaner = [i for i in confirmados if i not in con_pasos and es_de_escaner(hallazgos.get(i) or {})]
    esc = None
    if de_escaner and not a.sin_escaner:
        esc = escanear(reg, "escanear", arbol_escaneo(arbol, res / "esc" / "arbol", seg_rel), res / "esc" / "salida",
                       a, None)
    for i in confirmados:
        h = hallazgos.get(i) or {}
        fila = {"triaje_auditor": "confirmado", "herramienta": herramienta_de(h) or None}
        if i in rep and i in con_pasos:
            r = rep[i]
            fila["verificacion"] = r["resultado"]
            fila["motivo"] = r.get("motivo")
        elif i in de_escaner and esc is not None and esc["ok"]:
            ids = {x["id"] for x in esc["hallazgos"]}
            fila["verificacion"] = "reproduce" if i in ids else "no_reproduce"
            fila["motivo"] = "volviendo a pasar el escáner" + ("" if i in ids else ": el escáner ya no lo ve con ese id")
        elif herramienta_de(h) == "lectura" or i.startswith("lectura/"):
            fila["verificacion"] = "sin_reproducir"
            fila["motivo"] = "hallazgo de la lectura del modelo sin pasos que repetir: sin reproducir"
        else:
            fila["verificacion"] = "sin_reproducir" if i not in de_escaner else "no_comprobado"
            fila["motivo"] = "confirmado sin pasos que repetir" if i not in de_escaner else "el escáner no corrió"
        if fila["verificacion"] == "no_reproduce":
            fila["triaje"] = "dudoso"
            fila["pregunta"] = (f"El verificador no lo reproduce ({str(fila.get('motivo'))[:200]}). ¿Lo dejamos fuera o "
                                "el auditor tiene que repetir su prueba?")
        else:
            fila["triaje"] = "confirmado"
        filas[i] = fila
    # huecos
    matriz = leer_json(seg / "matriz.json", {}) or {}
    celdas = matriz.get("celdas") if isinstance(matriz, dict) else matriz
    rutas_m = {str(c.get("ruta")) for c in celdas or [] if isinstance(c, dict)}
    ficha = leer_json(seg / "proyecto.json", {}) or {}
    for r in [x.get("ruta") for x in ficha.get("rutas_publicas") or []] + \
             [x.get("ruta") for rec in ficha.get("recursos_con_dueno") or [] for x in rec.get("rutas") or []]:
        if r and rutas_m and r not in rutas_m:
            huecos.append({"que": "ruta_de_la_ficha_sin_matriz", "ruta": r})
    if not rutas_m:
        huecos.append({"que": "sin_matriz", "motivo": "no hay matriz.json con celdas: el acceso no se probó"})
    em = leer_json(seg / "en_marcha.json", {}) or {}
    for x in ((em.get("cobertura") or {}).get("no_comprobado") or []):
        huecos.append({"que": "en_marcha_no_comprobado", **(x if isinstance(x, dict) else {"motivo": str(x)})})
    es_ = leer_json(seg / "escaneo.json", {}) or {}
    for k in ("fallidos", "saltados", "parciales", "sin_cobertura", "demasiado_grandes", "ficheros_con_error"):
        for x in es_.get(k) or []:
            huecos.append({"que": f"escaner_{k}", "detalle": x})
    if not es_:
        huecos.append({"que": "sin_escaneo", "motivo": "no hay escaneo.json: no se sabe qué midieron los escáneres"})
    intacta = huella_copia(raiz) == huella_r and huella_copia(seg) == huella_s
    cuenta = {k: sum(1 for f in filas.values() if f["verificacion"] == k)
              for k in ("reproduce", "no_reproduce", "no_comprobado", "sin_reproducir")}
    codigo = 4 if not intacta else 3 if (cuenta["no_comprobado"] or cuenta["sin_reproducir"] or huecos) else \
        1 if cuenta["no_reproduce"] else 0
    doc = {"version": 1, "formato": "triaje_verificado/1", "herramienta": f"verificar_seguridad.py {VERSION}",
           "fecha": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "triaje_de": fuente_triaje, "hallazgos": filas,
           "resumen": cuenta, "dudosos": sorted(i for i, f in filas.items() if f["triaje"] == "dudoso"),
           "huecos": huecos, "sin_medir": sin_medir, "copia_intacta": intacta, "ordenes": reg.ordenes,
           "segundos": round(time.time() - t0, 1), "codigo": codigo}
    escribir_json(res / "triaje_verificado.json", doc)
    return doc


# ----------------------------------------------------------------------------------------------------------------
# Autoprueba
# ----------------------------------------------------------------------------------------------------------------
def autoprueba() -> int:
    import autoprueba_verificar_seguridad as ap_
    return ap_.correr()


# ----------------------------------------------------------------------------------------------------------------
def leer_args(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--autoprueba", action="store_true")
    sub = ap.add_subparsers(dest="modo")
    p1 = sub.add_parser("auditor")
    p1.add_argument("--seguridad", required=True)
    p1.add_argument("--raiz", required=True)
    p1.add_argument("--salida", required=True)
    p1.add_argument("--python", default=sys.executable)
    p1.add_argument("--python-escaner", default=None)
    p1.add_argument("--triaje")
    p1.add_argument("--recursos")
    p1.add_argument("--puertos")
    p1.add_argument("--sin-escaner", action="store_true")
    p1.add_argument("--escaneres")
    p2 = sub.add_parser("corrector")
    p2.add_argument("--copia", required=True)
    p2.add_argument("--base", required=True)
    p2.add_argument("--salida", required=True)
    p2.add_argument("--python", default=sys.executable)
    p2.add_argument("--python-escaner", default=None)
    p2.add_argument("--despues")
    p2.add_argument("--seguridad-rel", default="seguridad")
    p2.add_argument("--suite")
    p2.add_argument("--lib")
    p2.add_argument("--entorno", action="append", default=[])
    p2.add_argument("--recursos")
    p2.add_argument("--puertos")
    p2.add_argument("--historial")
    p2.add_argument("--sin-historial", action="store_true")
    p2.add_argument("--red")
    p2.add_argument("--huella-red")
    p2.add_argument("--cache")
    p2.add_argument("--escaneres", help="solo estos escáneres (bandit,ruff,…); los demás salen en «saltados» y quedan "
                    "como límite de los dos lados. Para pruebas: por defecto, todos")
    p2.add_argument("--tope-suite", type=float, default=1800)
    try:
        return ap.parse_args(argv), ap
    except SystemExit as e:
        if e.code in (0, None):
            raise
        raise comun.ErrorUso("argumentos que no se entienden (mira --help)")


def validar(a):
    comun.validar_salida(a.salida, "--salida")
    comun.validar_python(a.python)
    if a.python_escaner:
        comun.validar_python(a.python_escaner)
    if a.puertos:
        import marcha_comun as mc
        try:
            mc.leer_puertos(a.puertos)
        except ValueError as e:
            raise comun.ErrorUso(f"--puertos: {e}")
    if a.modo == "corrector":
        copia = Path(a.copia).resolve()
        if not (copia / ".git").exists():
            raise comun.ErrorUso(f"--copia {a.copia}: no es un repositorio git (falta .git)")
        sal = Path(a.salida).resolve()
        if sal == copia or copia in sal.parents:
            raise comun.ErrorUso("--salida dentro de la copia: el verificador nunca escribe en ella")
        if copia == sal or sal in copia.parents:
            raise comun.ErrorUso("--salida contiene la copia: el verificador borra y crea carpetas dentro de --salida")
        if a.historial and a.sin_historial:
            raise comun.ErrorUso("--historial y --sin-historial a la vez")
        if a.lib:
            for lib in a.lib.split(","):
                comun.validar_ejecutable(lib, "--lib")
        if bool(a.red) != bool(a.huella_red):
            raise comun.ErrorUso("--red y --huella-red van juntos")
        for x in (a.historial or "").split(","):
            if x and not Path(x).is_file():
                raise comun.ErrorUso(f"--historial {x}: no existe")
        a.entorno_dict = {}
        for e in a.entorno:
            k, igual, val = e.partition("=")
            if not igual or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) or k.upper().startswith(
                    ("PYTHON", "PATH", "GIT_", "VERIFICADOR_", "COMSPEC", "SYSTEMROOT", "PYTEST_ADDOPTS")):
                raise comun.ErrorUso(f"--entorno {e!r}: NOMBRE=valor, sin variables de Python, git, PATH ni del "
                                     "verificador")
            a.entorno_dict[k] = val
        if a.cache:
            comun.validar_salida(a.cache, "--cache")
    else:
        for x in (a.raiz, a.seguridad):
            if not Path(x).is_dir():
                raise comun.ErrorUso(f"{x}: no es una carpeta")
        sal = Path(a.salida).resolve()
        for x in (a.raiz, a.seguridad):
            px = Path(x).resolve()
            if sal == px or px in sal.parents:
                raise comun.ErrorUso("--salida dentro de la copia o de su carpeta de seguridad")
        a.entorno_dict = {}
        a.lib = None


def main(argv=None) -> int:
    comun.preparar_consola()
    argv = sys.argv[1:] if argv is None else argv
    if "--autoprueba" in argv:
        return autoprueba()
    try:
        a, ap = leer_args(argv)
        if not a.modo:
            ap.print_usage()
            print("elige «auditor» o «corrector» (o --autoprueba)", file=sys.stderr)
            return 2
        validar(a)
    except comun.ErrorUso as e:
        print(f"USO INCORRECTO: {e}", file=sys.stderr)
        return 2
    if a.modo == "auditor":
        doc = revisar_auditor(a)
        for i, f in doc["hallazgos"].items():
            print(f"  {f['verificacion']:15} {f['triaje']:10} {i}")
        print(f"huecos: {len(doc['huecos'])} · dudosos: {len(doc['dudosos'])} → {Path(a.salida) / 'triaje_verificado.json'}")
    else:
        doc = revisar_corrector(a)
        for i, e in doc["hallazgos"].items():
            print(f"  {e:17} {i}")
        print(f"global: {doc['global']} · motivos: {', '.join(doc['motivos']) or '—'} · sin medir: "
              f"{len(doc['sin_medir'])} → {Path(a.salida) / 'veredicto.json'}")
    if not doc.get("copia_intacta", True):
        print("FALLO: la copia cambió mientras se medía", file=sys.stderr)
    print({0: "Código 0: aceptado, todo medido.", 1: "Código 1: rechazado o no conserva.",
           3: "Código 3: algo quedó sin medir.", 4: "Código 4: fallo."}.get(doc["codigo"], f"Código {doc['codigo']}"))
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
