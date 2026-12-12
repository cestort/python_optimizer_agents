"""Inventario de lo que NECESITA UN MOTIVO: usos que no son fallos por sí mismos, pero que alguien tiene que poder
justificar. Lee el código con ast y las plantillas como texto; no importa el proyecto.

  python inventario_riesgo.py <raiz> --salida <trabajo>/seguridad/inventario.json
  python inventario_riesgo.py --autoprueba

Qué lista (herramienta «inventario», regla «inventario/<tipo>», con «necesita_motivo»: true):
  csrf-exempt            @csrf_exempt (D2)
  mark-safe              mark_safe(...) (D3)
  markup                 Markup(...) (F4 en Flask, C23 si no)
  safe-en-plantilla      |safe en una plantilla (D3 en Django, C23 si no)
  autoescape-apagado     {% autoescape off %} o {% autoescape false %} en una plantilla, Environment(autoescape=False)
  sql-crudo              .raw(), .extra(), RawSQL(), cursor/connection/session.execute(), text(); con
                         «consulta»: "constante" si la consulta es un literal, "construida" si lleva f-string, +, % o
                         .format() (C1, o D4 en .raw/.extra/RawSQL)
  send-file              send_file(...) y FileResponse(...) (F5 en Flask, C12 si no)
  render-template-string render_template_string(...) (F4)
  allow-any              AllowAny en permission_classes, permission_classes = [] (D6), y un REST_FRAMEWORK sin
                         DEFAULT_PERMISSION_CLASSES (DRF deja entonces AllowAny por defecto) (D6)
  openapi-por-defecto    FastAPI(...) sin openapi_url=None: /openapi.json existe salvo que se apague (A6)
En S1 no compara contra la ficha del proyecto (rutas públicas a propósito, roles): eso es S2. Cada entrada es un
candidato a revisar, no un fallo confirmado.

Códigos: 0 nada que justificar · 1 entradas · 2 uso · 3 algo no se pudo leer (manda sobre el 1) · 4 fallo.
"""
from __future__ import annotations

import argparse
import ast
import re
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import comun_seguridad as cs  # noqa: E402

VERSION = "0.2.0-s1"
PLANTILLA_SAFE = re.compile(r"\{\{[^}]*\|\s*safe\b[^}]*\}\}")
PLANTILLA_AUTOESCAPE = re.compile(r"\{%-?\s*autoescape\s+(off|false)\b", re.I)


def nombre_llamada(n: ast.Call) -> str:
    f, partes = n.func, []
    while isinstance(f, ast.Attribute):
        partes.append(f.attr)
        f = f.value
    if isinstance(f, ast.Name):
        partes.append(f.id)
    return ".".join(reversed(partes))


def forma_consulta(arg: ast.AST | None, asignaciones: dict) -> str:
    if arg is None:
        return "sin argumento"
    if isinstance(arg, ast.Name) and arg.id in asignaciones:
        arg = asignaciones[arg.id]
    if isinstance(arg, ast.Call) and nombre_llamada(arg).split(".")[-1] == "text" and arg.args:
        arg = arg.args[0]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return "constante"
    if isinstance(arg, ast.JoinedStr) or isinstance(arg, ast.BinOp) or (
            isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr == "format"):
        return "construida"
    return "variable (no se sabe de dónde viene)"


def revisar_py(rel: str, arbol: ast.AST, poner) -> None:
    usa_flask = any(isinstance(n, (ast.Import, ast.ImportFrom)) and "flask" in ast.unparse(n) for n in ast.walk(arbol))
    asignaciones = {}
    for n in ast.walk(arbol):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            asignaciones[n.targets[0].id] = n.value
    for n in ast.walk(arbol):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for d in n.decorator_list:
                txt = ast.unparse(d)
                if re.search(r"\bcsrf_exempt\b", txt):
                    poner("csrf-exempt", rel, d.lineno, "D2", f"@{txt} sobre {n.name}")
        if isinstance(n, ast.Assign):
            objetivo = " ".join(ast.unparse(t) for t in n.targets)
            if objetivo.endswith("permission_classes"):
                if isinstance(n.value, (ast.List, ast.Tuple)) and not n.value.elts:
                    poner("allow-any", rel, n.lineno, "D6", f"{objetivo} = []: cualquiera, sin comprobar permisos")
                elif "AllowAny" in ast.unparse(n.value):
                    poner("allow-any", rel, n.lineno, "D6", f"{objetivo} = {ast.unparse(n.value)[:80]}")
            if objetivo == "REST_FRAMEWORK" and isinstance(n.value, ast.Dict):
                claves = {k.value for k in n.value.keys if isinstance(k, ast.Constant)}
                if "DEFAULT_PERMISSION_CLASSES" not in claves:
                    poner("allow-any", rel, n.lineno, "D6",
                          "REST_FRAMEWORK sin DEFAULT_PERMISSION_CLASSES: DRF deja AllowAny por defecto")
                elif "AllowAny" in ast.unparse(n.value):
                    poner("allow-any", rel, n.lineno, "D6", "DEFAULT_PERMISSION_CLASSES con AllowAny")
        if not isinstance(n, ast.Call):
            continue
        nombre = nombre_llamada(n)
        fin = nombre.split(".")[-1]
        kw = {k.arg: k.value for k in n.keywords if k.arg}
        if fin == "mark_safe":
            poner("mark-safe", rel, n.lineno, "D3", ast.unparse(n)[:120])
        elif fin == "Markup" and n.args and not (isinstance(n.args[0], ast.Constant)):
            poner("markup", rel, n.lineno, "F4" if usa_flask else "C23", ast.unparse(n)[:120])
        elif fin == "render_template_string":
            poner("render-template-string", rel, n.lineno, "F4", ast.unparse(n)[:120])
        elif fin in ("send_file", "FileResponse"):
            poner("send-file", rel, n.lineno, "F5" if usa_flask and fin == "send_file" else "C12", ast.unparse(n)[:120])
        elif fin == "Environment" and isinstance(kw.get("autoescape"), ast.Constant) and kw["autoescape"].value is False:
            poner("autoescape-apagado", rel, n.lineno, "F4", ast.unparse(n)[:120])
        elif fin in ("raw", "extra") and isinstance(n.func, ast.Attribute) and (
                "objects" in ast.unparse(n.func.value) or "Manager" in ast.unparse(n.func.value) or fin == "extra"):
            poner("sql-crudo", rel, n.lineno, "D4", ast.unparse(n)[:120],
                  consulta=forma_consulta(n.args[0] if n.args else kw.get("where"), asignaciones))
        elif fin == "RawSQL":
            poner("sql-crudo", rel, n.lineno, "D4", ast.unparse(n)[:120],
                  consulta=forma_consulta(n.args[0] if n.args else None, asignaciones))
        elif fin in ("execute", "executemany", "executescript") and isinstance(n.func, ast.Attribute):
            poner("sql-crudo", rel, n.lineno, "C1", ast.unparse(n)[:120],
                  consulta=forma_consulta(n.args[0] if n.args else None, asignaciones))
        elif nombre in ("text", "sqlalchemy.text", "sa.text") and n.args:
            poner("sql-crudo", rel, n.lineno, "C1", ast.unparse(n)[:120], consulta=forma_consulta(n.args[0], asignaciones))
        elif fin == "FastAPI" and not (isinstance(kw.get("openapi_url"), ast.Constant) and kw["openapi_url"].value is None):
            poner("openapi-por-defecto", rel, n.lineno, "A6",
                  f"{ast.unparse(n)[:100]}: /openapi.json (y /docs) activos salvo openapi_url=None")


def revisar_plantilla(rel: str, texto: str, poner, django: bool) -> None:
    for num, linea in enumerate(texto.splitlines(), 1):
        if PLANTILLA_SAFE.search(linea):
            poner("safe-en-plantilla", rel, num, "D3" if django else "C23", linea.strip()[:120])
        if PLANTILLA_AUTOESCAPE.search(linea):
            poner("autoescape-apagado", rel, num, "D3" if django else "F4", linea.strip()[:120])


def revisar(raiz: Path) -> dict:
    enum = cs.enumerar(raiz)
    orden = ["python", "inventario_riesgo.py", "<raiz>"]
    entradas, sin_medir, vistos = [], [], set()
    django = any(Path(f).name in ("manage.py", "settings.py") for f in enum["py"])

    def poner(tipo, rel, linea, cat, salida, **extra):
        regla = f"inventario/{tipo}"
        if (regla, rel, linea) in vistos:
            return
        vistos.add((regla, rel, linea))
        entradas.append(cs.hallazgo(regla, "inventario", None, rel, linea, cat, orden,
                                    f"inventario_riesgo.py {VERSION}", salida, importante=True, necesita_motivo=True,
                                    **extra))

    for rel in enum["py"]:
        try:
            revisar_py(rel, ast.parse((raiz / rel).read_bytes(), filename=rel), poner)
        except (SyntaxError, ValueError) as e:
            sin_medir.append({"fichero": rel, "motivo": f"{type(e).__name__}: {e}"})
    for rel in enum["plantillas"]:
        try:
            revisar_plantilla(rel, (raiz / rel).read_text(encoding="utf-8"), poner, django)
        except (OSError, UnicodeDecodeError) as e:
            sin_medir.append({"fichero": rel, "motivo": f"{type(e).__name__}: {e}"})
    codigo = 3 if sin_medir else 1 if entradas else 0
    return {**cs.documento(raiz, entradas), "herramienta": f"inventario_riesgo.py {VERSION}", "codigo": codigo,
            "ficheros": {"py": len(enum["py"]), "plantillas": len(enum["plantillas"])}, "sin_medir": sin_medir,
            "excluidos": enum["excluidos"],
            "no_incluye": "rutas sin autenticación frente a la ficha del proyecto (S2)"}


# ----------------------------------------------------------------------------------------------------------------
CASOS = {
    "vistas.py": ('''from django.db import connection
from django.db.models.expressions import RawSQL
from django.utils.safestring import mark_safe
from django.views.decorators.csrf import csrf_exempt
from rest_framework.permissions import AllowAny


@csrf_exempt
def webhook(request):
    return mark_safe(request.GET["x"])


def buscar(nombre):
    with connection.cursor() as c:
        c.execute(f"SELECT * FROM t WHERE n = '{nombre}'")
        c.execute("SELECT 1")
    return Libro.objects.raw("SELECT * FROM libro")


class Publica:
    permission_classes = [AllowAny]


class Abierta:
    permission_classes = []


REST_FRAMEWORK = {"DEFAULT_RENDERER_CLASSES": []}
q = RawSQL("SELECT 1", [])
''', {("csrf-exempt", 8), ("mark-safe", 10), ("sql-crudo", 15), ("sql-crudo", 16), ("sql-crudo", 17),
      ("allow-any", 21), ("allow-any", 25), ("allow-any", 28), ("sql-crudo", 29)}),
    "app_flask.py": ('''from flask import Flask, render_template_string, request, send_file
from markupsafe import Markup
from fastapi import FastAPI

app = Flask(__name__)


@app.route("/a")
def a():
    return render_template_string(request.args["t"])


@app.route("/b")
def b():
    return send_file("informe.pdf")


def c(x):
    return Markup(x)


api = FastAPI()
api_cerrada = FastAPI(openapi_url=None)
''', {("render-template-string", 10), ("send-file", 15), ("markup", 19), ("openapi-por-defecto", 22)}),
    "seguro.py": ('''from markupsafe import Markup

REST_FRAMEWORK = {"DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"]}
TITULO = Markup("<b>fijo</b>")


def suma(a, b):
    return a + b
''', set()),
    "templates/pagina.html": ('''<p>{{ nombre }}</p>
<div>{{ cuerpo|safe }}</div>
{% autoescape off %}{{ x }}{% endautoescape %}
''', {("safe-en-plantilla", 2), ("autoescape-apagado", 3)}),
}


def autoprueba() -> int:
    fallos, bien = [], []

    def comprobar(nombre, cond, detalle=""):
        (bien if cond else fallos).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {detalle}"), flush=True)

    with tempfile.TemporaryDirectory(prefix="autoprueba_inventario_") as tmp:
        raiz = Path(tmp) / "proy"
        for nombre, (texto, _) in CASOS.items():
            (raiz / nombre).parent.mkdir(parents=True, exist_ok=True)
            (raiz / nombre).write_text(texto, encoding="utf-8")
        r = revisar(raiz)
        por = {}
        for h in r["hallazgos"]:
            por.setdefault(h["fichero"], set()).add((h["regla"].split("/", 1)[1], h["linea"]))
        for nombre, (_, esperado) in CASOS.items():
            obtenido = por.get(nombre, set())
            for e in sorted(esperado):
                comprobar(f"{nombre}: {e[0]} en la línea {e[1]}", e in obtenido, str(sorted(obtenido)))
            comprobar(f"{nombre}: nada de más", not (obtenido - esperado), str(sorted(obtenido - esperado)))
        formas = {h["linea"]: h.get("consulta") for h in r["hallazgos"] if h["fichero"] == "vistas.py"
                  and h["regla"] == "inventario/sql-crudo"}
        comprobar("SQL crudo: f-string = construida, literal = constante",
                  formas.get(15) == "construida" and formas.get(16) == "constante", str(formas))
        comprobar("cada entrada con necesita_motivo", all(h.get("necesita_motivo") for h in r["hallazgos"]))
        (raiz / "templates" / "rota.html").write_bytes(b"\xff\xfe no es utf-8 \xff")
        comprobar("una plantilla que no se lee → 3", revisar(raiz)["codigo"] == 3)
        vacio = Path(tmp) / "vacio"
        vacio.mkdir()
        (vacio / "a.py").write_text("x = 1\n", encoding="utf-8")
        comprobar("nada que justificar → 0", revisar(vacio)["codigo"] == 0)
    print(f"autoprueba de inventario_riesgo.py: {len(bien)} bien, {len(fallos)} mal →", "BIEN" if not fallos else "MAL")
    return 0 if not fallos else 4


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("raiz", nargs="?")
    ap.add_argument("--salida")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not a.raiz or not a.salida:
        ap.print_usage()
        return 2
    raiz = Path(a.raiz).resolve()
    if not raiz.is_dir() or cs.dentro_de(Path(a.salida), raiz):
        print("la raíz no es una carpeta o --salida está dentro de ella", file=sys.stderr)
        return 2
    Path(a.salida).unlink(missing_ok=True)
    r = revisar(raiz)
    cs.escribir_json(Path(a.salida), r)
    for h in r["hallazgos"]:
        print(f"  {h['categoria']:4} {h['regla']} · {h['fichero']}:{h['linea']}" +
              (f" · consulta {h['consulta']}" if h.get("consulta") else ""))
    for s in r["sin_medir"]:
        print(f"  SIN MEDIR: {s['fichero']}: {s['motivo']}")
    print({0: "Código 0: nada que justificar.", 1: f"Código 1: {len(r['hallazgos'])} entradas que necesitan motivo.",
           3: "Código 3: algo no se pudo leer."}[r["codigo"]])
    return r["codigo"]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(4)
