"""Reúne en seguridad/hallazgos_todos.json los hallazgos de las herramientas del auditor que corrieron, con el mismo
formato fijo, y deja en escaneo.json qué herramientas faltaron.

  python juntar.py --seguridad <trabajo>/seguridad [--pedidas escanear,ajustes,por_defecto,inventario,en_marcha]
  python juntar.py --autoprueba

Lee (de --seguridad): hallazgos.json (escanear.py), ajustes.json, por_defecto.json, inventario.json y en_marcha.json
(en_marcha.py, S2: sus NO COMPROBADO van en «sin_medir» y cuentan como «sin_medir_en»). Sin --pedidas se piden todas.
  - Una herramienta pedida cuyo fichero falta o no se puede leer va a «faltan» (código 3). Lista vacía = ninguna
    pedida (y entonces no hay nada que juntar: código 3 si tampoco hay ficheros).
  - Una herramienta que corrió pero dejó algo sin medir (código 3 o 4, «sin_medir», «error», o en escaneo.json
    cualquiera de las seis listas del contrato 4) va a «sin_medir_en» (código 3).
  - Quita los duplicados EXACTOS (el mismo id: misma regla, fichero y línea); el que se queda dice en «tambien_en»
    qué otras herramientas lo dieron. No funde reglas distintas en la misma línea: son hallazgos distintos.
  - Cada hallazgo lleva «origen»: el fichero de donde salió. Las entradas del inventario llevan «necesita_motivo».
Escribe hallazgos_todos.json ({"version": 1, "raiz", "app", "hallazgos", "juntado": {...}}) y añade a escaneo.json
la clave «juntar» (lo crea con solo esa clave si escanear.py no corrió).

Códigos: 0 todo junto y sin hallazgos · 1 hallazgos · 2 uso · 3 falta una herramienta pedida o algo quedó sin medir
(manda sobre el 1) · 4 fallo.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import comun_seguridad as cs  # noqa: E402

VERSION = "0.3.0-s2"
FICHEROS = {"escanear": "hallazgos.json", "ajustes": "ajustes.json", "por_defecto": "por_defecto.json",
            "inventario": "inventario.json", "en_marcha": "en_marcha.json"}
LISTAS = ["fallidos", "saltados", "parciales", "sin_cobertura", "demasiado_grandes", "ficheros_con_error"]


def juntar(seguridad: Path, pedidas: list[str]) -> dict:
    faltan, sin_medir_en, leidas = [], [], []
    hallazgos, por_id = [], {}
    raiz = app = None
    escaneo_previo = {}
    if (seguridad / "escaneo.json").exists():
        try:
            escaneo_previo = cs.leer_config(seguridad / "escaneo.json")
        except ValueError:
            escaneo_previo = {}
    for herramienta, fichero in FICHEROS.items():
        ruta = seguridad / fichero
        if not ruta.exists():
            if herramienta in pedidas:
                faltan.append({"herramienta": herramienta, "fichero": fichero, "motivo": "no está"})
            continue
        try:
            datos = cs.leer_config(ruta)
            lista = datos["hallazgos"]
            assert isinstance(lista, list)
        except (ValueError, KeyError, AssertionError) as e:
            faltan.append({"herramienta": herramienta, "fichero": fichero, "motivo": f"ilegible: {type(e).__name__}"})
            continue
        leidas.append(herramienta)
        raiz, app = raiz or datos.get("raiz"), app or datos.get("app")
        motivos = []
        if datos.get("codigo") in (3, 4):
            motivos.append(f"código {datos['codigo']}")
        if datos.get("sin_medir"):
            motivos.append(f"{len(datos['sin_medir'])} sin medir")
        if datos.get("error"):
            motivos.append(f"error: {str(datos['error'])[:120]}")
        if herramienta == "escanear":
            llenas = [k for k in LISTAS if escaneo_previo.get(k)]
            if llenas or not escaneo_previo:
                motivos.append("escaneo.json: " + (", ".join(llenas) if llenas else "no está"))
        if motivos:
            sin_medir_en.append({"herramienta": herramienta, "motivos": motivos})
        for h in lista:
            h = dict(h, origen=fichero)
            if herramienta == "inventario":
                h["necesita_motivo"] = True
            previo = por_id.get(h.get("id"))
            if previo is not None:
                if h.get("herramienta") not in [previo.get("herramienta")] + previo.get("tambien_en", []):
                    previo.setdefault("tambien_en", []).append(h.get("herramienta"))
                continue
            por_id[h.get("id")] = h
            hallazgos.append(h)
    codigo = 3 if (faltan or sin_medir_en or not leidas) else 1 if hallazgos else 0
    juntado = {"herramienta": f"juntar.py {VERSION}", "pedidas": pedidas, "leidas": leidas, "faltan": faltan,
               "sin_medir_en": sin_medir_en, "hallazgos": len(hallazgos), "codigo": codigo}
    doc = {"version": cs.VERSION_FORMATO, "raiz": raiz, "app": app, "hallazgos": hallazgos, "juntado": juntado}
    cs.escribir_json(seguridad / "hallazgos_todos.json", doc)
    escaneo_previo["juntar"] = juntado
    cs.escribir_json(seguridad / "escaneo.json", escaneo_previo)
    return doc


def autoprueba() -> int:
    fallos, bien = [], []

    def comprobar(nombre, cond, detalle=""):
        (bien if cond else fallos).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {detalle}"), flush=True)

    def h(regla, herr, fichero, linea, **k):
        return cs.hallazgo(regla, herr, None, fichero, linea, "C1", [], "", "", **k)

    with tempfile.TemporaryDirectory(prefix="autoprueba_juntar_") as tmp:
        s = Path(tmp) / "seguridad"
        raiz = Path(tmp) / "app"
        cs.escribir_json(s / "hallazgos.json", cs.documento(raiz, [h("B608", "bandit", "a.py", 3),
                                                                   h("S608", "ruff", "a.py", 3)]))
        cs.escribir_json(s / "escaneo.json", {"codigo": 1, **{k: [] for k in LISTAS}})
        cs.escribir_json(s / "por_defecto.json", {**cs.documento(raiz, [h("por-defecto/x", "por_defecto", "b.py", 1),
                                                                        h("por-defecto/x", "por_defecto", "b.py", 1)]),
                                                  "codigo": 1, "sin_medir": []})
        cs.escribir_json(s / "inventario.json", {**cs.documento(raiz, [h("inventario/sql-crudo", "inventario", "a.py", 3)]),
                                                 "codigo": 1, "sin_medir": []})
        cs.escribir_json(s / "ajustes.json", {**cs.documento(raiz, [h("flask-sin-csrf-global", "ajustes", "a.py", None)]),
                                              "codigo": 1, "sin_medir": []})
        marcha = [dict(h("cabeceras", "en_marcha", None, None), id="cabeceras:GET:/:anonimo:X-Frame-Options"),
                  dict(h("cabeceras", "en_marcha", None, None), id="cabeceras:GET:/:anonimo:Content-Security-Policy")]
        cs.escribir_json(s / "en_marcha.json", {**cs.documento(raiz, marcha), "herramienta": "en_marcha", "codigo": 1,
                                                "sin_medir": []})
        d = juntar(s, list(FICHEROS))
        ids = [x["id"] for x in d["hallazgos"]]
        comprobar("todo leído y con hallazgos → 1", d["juntado"]["codigo"] == 1, str(d["juntado"]))
        comprobar("el duplicado exacto (misma regla, fichero y línea) sale una vez", ids.count("por-defecto/x:b.py:1") == 1)
        comprobar("no funde reglas distintas en la misma línea (B608, S608 e inventario en a.py:3)",
                  {"B608:a.py:3", "S608:a.py:3", "inventario/sql-crudo:a.py:3"} <= set(ids))
        comprobar("el inventario lleva necesita_motivo y cada hallazgo su origen",
                  all(x.get("origen") for x in d["hallazgos"]) and
                  all(x.get("necesita_motivo") for x in d["hallazgos"] if x["herramienta"] == "inventario"))
        comprobar("la ausencia conserva linea null", any(x["linea"] is None and x.get("ausencia") for x in d["hallazgos"]))
        comprobar("en_marcha entra: dos cabeceras distintas de la misma celda no se funden",
                  {"cabeceras:GET:/:anonimo:X-Frame-Options", "cabeceras:GET:/:anonimo:Content-Security-Policy"} <= set(ids)
                  and "en_marcha" in d["juntado"]["leidas"], ids)
        e = json.loads((s / "escaneo.json").read_text(encoding="utf-8"))
        comprobar("escaneo.json conserva lo de escanear y añade «juntar»", e.get("codigo") == 1 and "juntar" in e)
        cs.escribir_json(s / "en_marcha.json", {**cs.documento(raiz, marcha), "herramienta": "en_marcha", "codigo": 3,
                                                "sin_medir": ["limite_cuerpo * [*]: limites.cuerpo_max_bytes es null"]})
        d = juntar(s, list(FICHEROS))
        comprobar("en_marcha con NO COMPROBADO → 3 y sale en sin_medir_en", d["juntado"]["codigo"] == 3 and
                  any(x["herramienta"] == "en_marcha" for x in d["juntado"]["sin_medir_en"]), str(d["juntado"]))
        (s / "en_marcha.json").unlink()
        d = juntar(s, ["escanear", "ajustes", "por_defecto", "inventario", "en_marcha"])
        comprobar("en_marcha pedida y sin ejecutar → 3 (falta)", d["juntado"]["codigo"] == 3 and
                  [f["herramienta"] for f in d["juntado"]["faltan"]] == ["en_marcha"], str(d["juntado"]))
        (s / "ajustes.json").unlink()
        d = juntar(s, ["escanear", "ajustes", "por_defecto", "inventario"])
        comprobar("falta una herramienta pedida → 3 y se nombra",
                  d["juntado"]["codigo"] == 3 and [f["herramienta"] for f in d["juntado"]["faltan"]] == ["ajustes"])
        d = juntar(s, ["escanear", "por_defecto", "inventario"])
        comprobar("si no se pidió, que falte no cuenta", d["juntado"]["codigo"] == 1, str(d["juntado"]))
        cs.escribir_json(s / "por_defecto.json", {**cs.documento(raiz, []), "codigo": 3, "sin_medir": [{"fichero": "x"}]})
        d = juntar(s, ["escanear", "por_defecto", "inventario"])
        comprobar("una herramienta que dejó algo sin medir → 3", d["juntado"]["codigo"] == 3
                  and d["juntado"]["sin_medir_en"][0]["herramienta"] == "por_defecto")
        cs.escribir_json(s / "por_defecto.json", {**cs.documento(raiz, []), "codigo": 0, "sin_medir": []})
        cs.escribir_json(s / "escaneo.json", {"codigo": 3, **{k: [] for k in LISTAS}, "fallidos": [{"escaner": "ruff"}]})
        d = juntar(s, ["escanear", "por_defecto", "inventario"])
        comprobar("escaneo.json con un escáner fallido → 3", d["juntado"]["codigo"] == 3)
        (s / "inventario.json").write_text("{ roto", encoding="utf-8")
        d = juntar(s, ["inventario"])
        comprobar("un fichero ilegible cuenta como que falta", d["juntado"]["faltan"][0]["motivo"].startswith("ilegible"))
        vacia = Path(tmp) / "vacia"
        vacia.mkdir()
        d = juntar(vacia, [])
        comprobar("lista vacía y nada que leer → 3 (nada juntado no es limpio)", d["juntado"]["codigo"] == 3)
    print(f"autoprueba de juntar.py: {len(bien)} bien, {len(fallos)} mal →", "BIEN" if not fallos else "MAL")
    return 0 if not fallos else 4


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--seguridad")
    ap.add_argument("--pedidas")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not a.seguridad:
        ap.print_usage()
        return 2
    pedidas = list(FICHEROS) if a.pedidas is None else [x.strip() for x in a.pedidas.split(",") if x.strip()]
    malas = [x for x in pedidas if x not in FICHEROS]
    if malas:
        print(f"--pedidas: desconocidas {malas} (valen {list(FICHEROS)})", file=sys.stderr)
        return 2
    seguridad = Path(a.seguridad).resolve()
    if not seguridad.is_dir():
        print(f"no es una carpeta: {seguridad}", file=sys.stderr)
        return 2
    d = juntar(seguridad, pedidas)
    j = d["juntado"]
    print(f"Juntados {j['hallazgos']} hallazgos de {', '.join(j['leidas']) or 'ninguna herramienta'}")
    for f in j["faltan"]:
        print(f"  FALTA: {f['herramienta']} ({f['fichero']}): {f['motivo']}")
    for s in j["sin_medir_en"]:
        print(f"  SIN MEDIR en {s['herramienta']}: {'; '.join(s['motivos'])}")
    print({0: "Código 0: todo junto y sin hallazgos.", 1: "Código 1: hay hallazgos (sin triar).",
           3: "Código 3: falta una herramienta o algo quedó sin medir."}[j["codigo"]])
    return j["codigo"]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(4)
