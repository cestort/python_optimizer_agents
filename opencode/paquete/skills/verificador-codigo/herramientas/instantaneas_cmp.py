"""Compara las instantáneas HTTP del antes y del después (contrato 2).

Uso:
  instantaneas_cmp.py --antes CARPETA_A --despues CARPETA_B [--salida res.json] [--lineas N] [--sin-renormalizar]
  instantaneas_cmp.py --antes CARPETA_A --regrabar ARBOL --destino CARPETA [--python PY] [--herramienta RUTA]
                      [--tope S] [--salida res.json]
  instantaneas_cmp.py --autoprueba

--regrabar vuelve a grabar en el después con la herramienta de la red de pruebas (`instantaneas.py`), con la MISMA
orden que dejó escrita en `instantaneas/indice.json` del antes («orden»), cambiando solo `--salida` (a DESTINO, del
verificador) y `--raiz` (a ARBOL, una copia del verificador; si no lo es, se copia). --herramienta: la ruta de
instantaneas.py; por defecto, ORO_PLUGIN_DIR o la skill hermana red-de-pruebas/herramientas. Si el índice no trae
la orden, la regrabación queda SIN MEDIR (3).

CARPETA es la `<carpeta>` del contrato (con `instantaneas/`) o la propia `instantaneas/`. Cada fichero
`<metodo>__<ruta-saneada>__<modo>.json` tiene `estado`, las cabeceras relevantes y el `cuerpo` normalizado.

Qué compara:
- los ficheros: uno que falta o que sobra es una diferencia (una ruta que ya no se graba, o una nueva);
- `estado`, TODAS las cabeceras que grabe la red (salvo `date`, que cambia en cada petición) y el cuerpo; cualquier otro
  campo, salvo los de duración y fecha de grabación;
- el cuerpo JSON por estructura (tipos estrictos, como equivalencia.py); el HTML o texto, línea a línea, con las N
  primeras líneas distintas.

Red de seguridad: antes de comparar texto vuelve a sustituir lo que cambia en cada petición aunque la red ya lo
normalizara (tokens CSRF y nonces, fechas ISO, UUID, direcciones 0x…). Lo que sustituye lo cuenta por tipo y lado: si
el antes y el después necesitaron sustituciones distintas, lo dice. Con --sin-renormalizar no toca nada.

Una instantánea que cambia es un cambio de comportamiento: decide la persona (el corrector no puede regrabarlas).

Códigos: 0 iguales · 1 alguna distinta, falta o sobra · 2 uso · 3 sin instantáneas en ninguno de los dos lados, o un
fichero que no se puede leer · 4 falló.
"""
from __future__ import annotations

import difflib
import json
import re
import sys
from pathlib import Path

from comun import (validar_ejecutable, validar_argv, BIEN, FALLO, HALLAZGOS, SIN_MEDIR, USO, arbol_seguro, autoprueba, carpeta_temporal,
                   ejecutar, entorno_aislado, escribir_json, preparar_consola, salir)
from equivalencia import Comparacion, dir_plugin

RUIDO_CAMPOS = {"fecha", "grabada", "duracion", "duracion_ms", "segundos"}
# Cabeceras: se comparan TODAS las que grabe la red (una cabecera que falta o sobra es un cambio: caso R5 de la
# verificación independiente). Solo se aparta «date», que cambia en cada petición; se dice en la salida.
CABECERAS_VOLATILES = {"date"}
RENORMALIZAR = [
    ("csrf", re.compile(r'(name="(?:csrf_?token|csrfmiddlewaretoken|nonce|_csrf_token)"\s+value=")[^"]+(")', re.I),
     r"\1«CSRF»\2"),
    ("csrf", re.compile(r'(value=")[^"]+("\s+name="(?:csrf_?token|csrfmiddlewaretoken|nonce)")', re.I), r"\1«CSRF»\2"),
    ("csrf", re.compile(r'((?:csrf_?token|csrfNonce|nonce)["\']?\s*[:=]\s*["\'])[A-Za-z0-9_\-+/=.]{8,}(["\'])', re.I),
     r"\1«CSRF»\2"),
    ("fecha", re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?\b"),
     "«FECHA»"),
    ("uuid", re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "«UUID»"),
    ("direccion", re.compile(r"\b0x[0-9a-fA-F]{6,}\b"), "0x…"),
]


def carpeta(ruta) -> Path:
    ruta = Path(ruta)
    return ruta / "instantaneas" if (ruta / "instantaneas").is_dir() else ruta


def renormalizar(texto: str, cuenta: dict) -> str:
    for nombre, patron, sustituto in RENORMALIZAR:
        texto, n = patron.subn(sustituto, texto)
        if n:
            cuenta[nombre] = cuenta.get(nombre, 0) + n
    return texto


def comparar_una(a: dict, b: dict, lineas: int, renorm: bool) -> tuple[list[str], dict]:
    difs, cuentas = [], {"antes": {}, "despues": {}}
    campos = (set(a) | set(b)) - RUIDO_CAMPOS
    for campo in sorted(campos, key=lambda c: (c != "estado", c != "cabeceras", c)):
        if campo not in a or campo not in b:
            difs.append(f"campo {campo!r} solo en el {'después' if campo not in a else 'antes'}")
            continue
        va, vb = a[campo], b[campo]
        if campo == "cuerpo" and isinstance(va, str) and isinstance(vb, str):
            if renorm:
                va, vb = renormalizar(va, cuentas["antes"]), renormalizar(vb, cuentas["despues"])
            if va != vb:
                la, lb = va.splitlines(), vb.splitlines()
                cambios = [l for l in difflib.unified_diff(la, lb, "antes", "después", n=0, lineterm="")
                           if l[:1] in "+-" and not l.startswith(("+++", "---"))]
                difs.append(f"cuerpo distinto: {len(cambios)} líneas (+/-)" + (
                    "" if cambios else " (solo espacios o fin de línea)"))
                difs += [f"    {l[:160]}" for l in cambios[:lineas]]
            continue
        if campo == "cabeceras" and isinstance(va, dict) and isinstance(vb, dict):
            va = {k.lower(): v for k, v in va.items() if k.lower() not in CABECERAS_VOLATILES}
            vb = {k.lower(): v for k, v in vb.items() if k.lower() not in CABECERAS_VOLATILES}
        m = Comparacion().valor(va, vb, campo)
        if m:
            difs.append(m)
    if renorm and cuentas["antes"] != cuentas["despues"]:
        difs.append(f"la renormalización sustituyó cosas distintas: antes {cuentas['antes']}, después "
                    f"{cuentas['despues']} (lo que cambia en cada petición no cambia igual: míralo)")
    return difs, cuentas


def comparar(dir_a, dir_b, lineas=8, renorm=True) -> dict:
    da, db = carpeta(dir_a), carpeta(dir_b)
    for d in (da, db):
        if not d.is_dir():
            raise FileNotFoundError(f"no existe la carpeta de instantáneas {d}")
    formatos = []
    for d in (da, db):
        try:
            formatos.append(json.loads((d / "indice.json").read_text(encoding="utf-8")).get("formato"))
        except (OSError, json.JSONDecodeError):
            formatos.append(None)
    if formatos[0] != formatos[1]:
        return {"antes": str(da), "despues": str(db), "iguales": [], "distintas": {}, "faltan": [], "sobran": [],
                "ilegibles": [], "renormalizado": {}, "codigo": SIN_MEDIR,
                "veredicto": f"SIN MEDIR: formatos de instantáneas distintos ({formatos[0]} frente a {formatos[1]}); "
                             "no se mezclan"}
    fa = {p.name: p for p in da.glob("*.json") if p.name != "indice.json"}
    fb = {p.name: p for p in db.glob("*.json") if p.name != "indice.json"}
    res = {"antes": str(da), "despues": str(db), "iguales": [], "distintas": {}, "faltan": sorted(set(fa) - set(fb)),
           "sobran": sorted(set(fb) - set(fa)), "ilegibles": [], "renormalizado": {}}
    for nombre in sorted(set(fa) & set(fb)):
        try:
            a = json.loads(fa[nombre].read_text(encoding="utf-8"))
            b = json.loads(fb[nombre].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            res["ilegibles"].append(f"{nombre}: {e}")
            continue
        difs, cuentas = comparar_una(a, b, lineas, renorm)
        if any(cuentas.values()):
            res["renormalizado"][nombre] = cuentas
        if difs:
            res["distintas"][nombre] = difs
        else:
            res["iguales"].append(nombre)
    if not fa and not fb:
        res["veredicto"], res["codigo"] = "SIN MEDIR (no hay instantáneas en ninguno de los dos lados)", SIN_MEDIR
    elif res["distintas"] or res["faltan"] or res["sobran"]:
        res["veredicto"], res["codigo"] = "DISTINTAS", HALLAZGOS
        if res["ilegibles"]:
            res["codigo"] = SIN_MEDIR
    elif res["ilegibles"]:
        res["veredicto"], res["codigo"] = "SIN MEDIR (ficheros ilegibles)", SIN_MEDIR
    else:
        res["veredicto"], res["codigo"] = "IGUALES", BIEN
    return res


def regrabar(antes: Path, arbol: Path, destino: Path, python: str, herramienta: Path, tope: float) -> dict:
    import shlex
    indice = carpeta(antes) / "indice.json"
    if not indice.is_file():
        return {"codigo": SIN_MEDIR, "error": f"no hay {indice}: no sé con qué orden se grabaron"}
    datos_indice = json.loads(indice.read_text(encoding="utf-8"))
    orden_txt = datos_indice.get("orden") or ""
    argumentos = datos_indice.get("argumentos")
    if isinstance(argumentos, dict):
        # instantaneas/2: los valores van por nombre; se repiten tal cual y solo cambian --salida y --raiz
        args = []
        for clave, valor in argumentos.items():
            if clave in ("salida", "raiz") or valor is None or valor is False:
                continue
            opcion = "--" + clave.replace("_", "-")
            if valor is True:
                args.append(opcion)
            elif isinstance(valor, list):
                for v in valor:
                    if clave == "lib":                 # --lib entra en sys.path: es código que se ejecuta
                        validar_ejecutable(v, "argumentos.lib del índice")
                    args += [opcion, str(v)]
            else:
                args += [opcion, str(valor)]
        return _lanzar(arbol, destino, python, herramienta, tope, args, orden_txt)
    # rutas de Windows: «\» pasa a «/» salvo el «\"» con que instantaneas.py escapa las comillas
    texto = orden_txt.replace('\\"', "\x00").replace("\\", "/").replace("\x00", '\\"')
    partes = shlex.split(texto, posix=True)
    i = next((k for k, x in enumerate(partes) if x.endswith("instantaneas.py")), None)
    if i is None:
        return {"codigo": SIN_MEDIR, "error": f"la orden del índice no es de instantaneas.py: {orden_txt!r}"}
    args = partes[i + 1:]
    for opcion in ("--salida", "--raiz"):
        while opcion in args:
            j = args.index(opcion)
            del args[j:j + 2]
    return _lanzar(arbol, destino, python, herramienta, tope, args, orden_txt)


def _lanzar(arbol, destino, python, herramienta, tope, args, orden_txt) -> dict:
    destino.mkdir(parents=True, exist_ok=True)
    arbol = arbol_seguro(arbol, destino.parent / f"{destino.name}_arbol", "instantaneas")
    env = entorno_aislado(destino / "_entorno", [str(arbol)])
    r = ejecutar([python, str(herramienta), *args, "--salida", str(destino), "--raiz", str(arbol)], cwd=arbol, env=env,
                 tope=tope, registro=destino / "instantaneas_regrabar.log",
                 aviso=f"regrabando las instantáneas en {arbol}")
    r["orden_indice"] = orden_txt
    return r


def imprimir(res: dict) -> None:
    total = len(res["iguales"]) + len(res["distintas"]) + len(res["faltan"]) + len(res["sobran"]) + len(res["ilegibles"])
    print(f"VEREDICTO: {res['veredicto']} · {len(res['iguales'])} iguales de {total} · distintas "
          f"{len(res['distintas'])} · faltan {len(res['faltan'])} · sobran {len(res['sobran'])}")
    for nombre, difs in res["distintas"].items():
        print(f"  DISTINTA {nombre}")
        for d in difs:
            print(f"    {d}")
    for n in res["faltan"]:
        print(f"  FALTA en el después: {n}")
    for n in res["sobran"]:
        print(f"  SOBRA en el después: {n}")
    for n in res["ilegibles"]:
        print(f"  ILEGIBLE: {n}")
    if res["renormalizado"]:
        print(f"  renormalizado (red de seguridad) en {len(res['renormalizado'])} instantáneas")


def _autoprueba():
    tmp = carpeta_temporal("instantaneas")

    def lado(nombre, ficheros):
        d = tmp / nombre / "instantaneas"
        d.mkdir(parents=True)
        for f, datos in ficheros.items():
            (d / f).write_text(json.dumps(datos), encoding="utf-8")
        return tmp / nombre

    html = '<form><input name="csrf_token" value="abc123def456"><p>Hola 2026-12-01T10:00:00</p></form>'
    base = {"GET__-__anonimo.json": {"estado": 200, "cabeceras": {"content-type": "text/html"}, "cuerpo": html},
            "GET__-api__anonimo.json": {"estado": 200, "cabeceras": {"content-type": "application/json"},
                                        "cuerpo": {"a": 1, "b": [1, 2]}}}
    a = lado("a", base)

    def con(cambio):
        datos = json.loads(json.dumps(base))
        cambio(datos)
        return comparar(a, lado(f"b{len(list(tmp.iterdir()))}", datos))

    def csrf(d):
        d["GET__-__anonimo.json"]["cuerpo"] = html.replace("abc123def456", "zzz999yyy888").replace("10:00", "11:00")

    casos = [
        ("iguales → código 0", lambda: con(lambda d: None)["codigo"] == BIEN),
        ("otro CSRF y otra fecha → iguales (renormalizado)", lambda: con(csrf)["codigo"] == BIEN),
        ("estado 200 → 302 → distinta", lambda: con(lambda d: d["GET__-__anonimo.json"].update(estado=302))["codigo"]
         == HALLAZGOS),
        ("un campo menos en el JSON → distinta",
         lambda: con(lambda d: d["GET__-api__anonimo.json"]["cuerpo"].pop("b"))["codigo"] == HALLAZGOS),
        ("una línea del HTML → distinta",
         lambda: con(lambda d: d["GET__-__anonimo.json"].update(cuerpo=html.replace("Hola", "Adiós")))["codigo"]
         == HALLAZGOS),
        ("una instantánea que falta → distinta", lambda: con(lambda d: d.pop("GET__-api__anonimo.json"))["codigo"]
         == HALLAZGOS),
        ("una cabecera que desaparece (Cache-Control) → distinta (caso R5)",
         lambda: con(lambda d: d["GET__-api__anonimo.json"]["cabeceras"].pop("content-type"))["codigo"] == HALLAZGOS),
        ("solo cambia la cabecera date → iguales (se aparta y se dice)",
         lambda: con(lambda d: d["GET__-__anonimo.json"]["cabeceras"].update(date="otra"))["codigo"] == BIEN),
        ("sin instantáneas en los dos → 3", lambda: comparar(lado("v1", {}), lado("v2", {}))["codigo"] == SIN_MEDIR),
    ]
    autoprueba(casos)


def main(argv):
    if "--autoprueba" in argv:
        _autoprueba()
    if {"-h", "--help"} & set(argv):
        print(__doc__)
        return BIEN
    validar_argv(argv)

    def op(n, d=None):
        return argv[argv.index(n) + 1] if n in argv and argv.index(n) + 1 < len(argv) else d

    if not op("--antes") or not (op("--despues") or (op("--regrabar") and op("--destino"))):
        print(__doc__)
        return USO
    despues = op("--despues")
    registro = None
    if op("--regrabar"):
        herramienta = Path(op("--herramienta")).resolve() if op("--herramienta") else None
        if herramienta is None:
            d = dir_plugin(None)
            herramienta = d / "instantaneas.py" if d else None
        if not herramienta or not herramienta.is_file():
            salir(FALLO, "no encuentro instantaneas.py de la red de pruebas (--herramienta): instantáneas SIN MEDIR")
        validar_ejecutable(herramienta, "--herramienta")
        reg = regrabar(Path(op("--antes")), Path(op("--regrabar")).resolve(), Path(op("--destino")).resolve(),
                       op("--python", sys.executable), herramienta, float(op("--tope", "900")))
        if "error" in reg:
            print(f"SIN MEDIR: {reg['error']}")
            return reg["codigo"]
        registro = {k: reg[k] for k in ("codigo", "agotado", "segundos", "orden", "orden_indice")}
        print(f"regrabación: instantaneas.py salió con {reg['codigo']} en {reg['segundos']} s"
              + (" · AGOTÓ EL TOPE" if reg["agotado"] else ""))
        if reg["agotado"] or reg["codigo"] not in (0, 3):
            salir(FALLO, f"la regrabación no terminó bien; mira {Path(op('--destino')) / 'instantaneas_regrabar.log'}")
        despues = op("--destino")
    res = comparar(op("--antes"), despues, int(op("--lineas", "8")), "--sin-renormalizar" not in argv)
    if registro:
        res["regrabacion"] = registro
        if registro["codigo"] == 3:
            res["codigo"] = SIN_MEDIR if res["codigo"] != HALLAZGOS else res["codigo"]
            res["veredicto"] += " · la regrabación dejó alguna ruta sin grabar (3)"
    imprimir(res)
    if op("--salida"):
        escribir_json(op("--salida"), res)
    return res["codigo"]


if __name__ == "__main__":
    preparar_consola()
    sys.exit(main(sys.argv[1:]))
