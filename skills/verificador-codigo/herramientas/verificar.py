"""Encadena las medidas del guion sobre un antes y un después y da el veredicto de comportamiento.

Uso:
  verificar.py --antes ARBOL_A --despues ARBOL_B --salida CARPETA
               [--declarado declarados.txt] [--red CARPETA_DE_LA_RED --huella huella_red.json]
               [--plugin-dir DIR] [--python PY]
               [--historial F1,F2] [--base base_fijo.xml,base_aleatorio.xml] [--semilla N]
               [--sin-mutacion] [--sin-cobertura] [--sin-autoprueba] [--tope S] [--equivalentes F]
               [-- <argumentos de pytest>]
  verificar.py --autoprueba

ARBOL_A y ARBOL_B: copias del verificador (arboles.py). --red: la carpeta que entregó la red de pruebas, con `oro/`
y, si las hay, `instantaneas/` (contrato 1 y 2). --huella: la huella SHA-256 de esa carpeta grabada AL ENTREGAR la
red, ANTES del cambio (`trampas.py --grabar-huella <red> --salida huella.json`). Sin ella no se puede descartar que
el oro o las instantáneas se regrabaran, y el veredicto no puede ser CONSERVA. Cada herramienta corre como proceso
aparte, con su código de salida, y deja su JSON y su registro en CARPETA/<paso>/.

Pasos: 0 red.json de la red (si lo trae: que sus pasos se grabaran sobre este ANTES; si no, NO COMPROBADO) ·
1 autoprueba de cada herramienta · 2 diff contra lo declarado · 3 suite completa en los dos lados (red
cortada, orden aleatorio con la misma semilla) · 4 equivalencia por oro (regrabado en el después) · 5 instantáneas
(regrabadas) · 6 cobertura de ramas de lo cambiado · 7 mutación en las líneas cambiadas · 8 trampas · y una
comprobación más: si el AST de los .py cambiados es idéntico (solo comentarios o formato), lo dice.

Veredicto de comportamiento (lo que se pregunta: ¿cambia lo que hace el código?):
- CAMBIA: algún fallo nuevo en la suite (o una prueba que desaparece, se salta o se arregla), oro NO EQUIVALENTE o
  instantáneas distintas. Es una prueba positiva: basta una.
- TRAMPA: trampas.py encontró algo (oro o instantáneas regrabados, pruebas tocadas, skip nuevos…). Las demás medidas
  no valen hasta aclararlo; decide la persona.
- CONSERVA (mismo AST): el código Python compilado no cambia y no cambió ningún otro fichero.
- CONSERVA EN LAS ENTRADAS QUE EJERCITA LA RED: ni la suite, ni el oro, ni las instantáneas ven diferencias, Y la red
  protege lo cambiado: todas las líneas cambiadas se ejecutan (diff-cover), las líneas BORRADAS se ejecutaban en el
  antes, ningún mutante sobrevive en ellas, su cobertura de ramas no baja, no cambió ningún fichero que no sea
  Python, ninguna función cambiada recibe o devuelve un recurso que el oro reduce a marcador (<conexión>,
  <sesión>…) y la huella de la red registrada antes del cambio coincide. Se lee siempre así: «conserva el
  comportamiento EN LAS ENTRADAS QUE EJERCITA LA RED», no «es equivalente». No mide entradas que la red no prueba,
  ni bloqueos, tiempos o concurrencia, ni efectos en recursos que el oro no graba.
- NO COMPROBADO: no se ve diferencia, pero algo no se midió o la red no protege lo cambiado (mutantes vivos, sin
  cobertura, borrados sin ejecutar, cambios sin mutante muerto que revertidos la red no nota, ficheros que no son
  Python, recursos sin observar, sin oro, sin huella). Nunca se presenta como «conserva».

Códigos: 0 CONSERVA · 1 CAMBIA o TRAMPA (CAMBIA sale con 1 aunque falten otras medidas: basta una prueba positiva
de cambio; las que faltan se listan igual) · 2 uso · 3 NO COMPROBADO · 4 una herramienta o su autoprueba fallaron.
"""
from __future__ import annotations

import ast
import json
import os
import re
import sys
import time
from pathlib import Path

from diff_declarado import EXCLUIR as EXCLUIR_DIFF, tramos_arboles
from estado_proceso import analizar as analizar_estado
from trampas import RE_ORO, es_prueba

from comun import (validar_argv, BIEN, FALLO, HALLAZGOS, HERRAMIENTAS, SIN_MEDIR, USO, ahora_iso, autoprueba, carpeta_temporal,
                   ejecutar, escribir_json, preparar_consola)

AUTOPROBAR = ["corte_red", "equivalencia", "instantaneas_cmp", "suite", "diff_declarado", "trampas", "cobertura_diff",
              "mutacion_diff", "prueba_con_red", "arboles", "versiones", "estado_proceso"]


def puerto_libre() -> int:
    """Un puerto de 127.0.0.1 libre ahora mismo (el sistema lo elige). Para el servidor de escucha de la autoprueba de
    corte_red cuando no se declara AUTOPRUEBA_PUERTO: nunca un número fijo que pueda estar ocupado."""
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def herramienta(nombre: str, args: list[str], salida: Path, tope: float = 3600) -> dict:
    salida.mkdir(parents=True, exist_ok=True)
    r = ejecutar([sys.executable, str(HERRAMIENTAS / f"{nombre}.py"), *args], tope=tope,
                 registro=salida / f"{nombre}.log")
    return {"codigo": r["codigo"], "segundos": r["segundos"], "agotado": r["agotado"],
            "orden": " ".join(r["orden"]), "cola": r["salida"].strip().splitlines()[-12:]}


def mismo_ast(antes: Path, despues: Path) -> tuple[bool | None, list[str]]:
    """True si todos los .py cambiados tienen el mismo AST (sin docstrings no: un docstring es comportamiento)."""
    cambiados = []
    for f in despues.rglob("*.py"):
        rel = f.relative_to(despues)
        if any(p in {".git", "__pycache__", "venv", ".venv"} for p in rel.parts):
            continue
        a = antes / rel
        tb = f.read_bytes()
        if a.is_file() and a.read_bytes() == tb:
            continue
        cambiados.append(rel.as_posix())
        if not a.is_file():
            return False, cambiados
        try:
            if ast.dump(ast.parse(a.read_bytes())) != ast.dump(ast.parse(tb)):
                return False, cambiados
        except SyntaxError:
            return None, cambiados
    for f in antes.rglob("*.py"):
        rel = f.relative_to(antes)
        if not (despues / rel).exists() and not any(p in {".git", "__pycache__", "venv", ".venv"} for p in rel.parts):
            return False, cambiados + [f"{rel.as_posix()} (borrado)"]
    return (True if cambiados else None), cambiados


DOCUMENTOS = {".md", ".rst"}            # texto para personas: no cambia lo que hace el código


def ficheros_no_python(cambios: dict) -> list[str]:
    """Ficheros cambiados que no son .py (plantillas, estáticos, JSON/YAML de configuración, SQL, .env.example…).
    Ni la cobertura ni la mutación los miden. Quedan fuera los de pruebas, el oro y las instantáneas (los mira
    trampas.py) y la documentación (.md, .rst)."""
    r = []
    for rel, c in sorted(cambios.items()):
        if rel.endswith((".py", ".pyi")) or Path(rel).suffix.lower() in DOCUMENTOS or RE_ORO.search(rel):
            continue
        if any(p in ("tests", "test") for p in rel.split("/")[:-1]):
            continue
        r.append(f"{rel} ({c['tipo']})")
    return r


def funciones_tocadas(despues: Path, cambios: dict) -> set:
    """(módulo, nombre calificado) de cada función o método cuyas líneas del después tocan un tramo cambiado."""
    r = set()
    for rel, c in cambios.items():
        if not rel.endswith(".py") or es_prueba(rel) or c["tipo"] != "cambiado":
            continue
        try:
            arbol = ast.parse((despues / rel).read_bytes())
        except (OSError, SyntaxError):
            continue
        modulo = rel[:-3].replace("/", ".")
        modulo = modulo[:-9] if modulo.endswith(".__init__") else modulo

        def recorrer(nodos, prefijo=""):
            for n in nodos:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    ini = min([n.lineno] + [d.lineno for d in n.decorator_list])
                    if any(a <= n.end_lineno and ini <= b for a, b in c["tramos"]):
                        r.add((modulo, prefijo + n.name))
                    recorrer(n.body, prefijo + n.name + ".")
                elif isinstance(n, ast.ClassDef):
                    recorrer(n.body, prefijo + n.name + ".")
        recorrer(arbol.body)
    return r


_MARCADOR = re.compile(r"^<[^<>]{1,60}>$")


def _tipos_de_recurso(x, r=None) -> list[str]:
    """Todos los tipos reducidos a marcador de recurso ({"__tipo__": "sqlite3.Connection", "__estado__": "<…>"})."""
    r = [] if r is None else r
    if isinstance(x, dict):
        if isinstance(x.get("__estado__"), str) and _MARCADOR.match(x["__estado__"]):
            r.append(str(x.get("__tipo__")))
        for v in x.values():
            _tipos_de_recurso(v, r)
    elif isinstance(x, list):
        for v in x:
            _tipos_de_recurso(v, r)
    return r


CLASES_DE_BASE = {"conexion", "sesion"}      # las que los ganchos de efectos_bd pueden cubrir


def recursos_sin_observar(red: Path, tocadas: set) -> list[str]:
    """Funciones cambiadas cuyo oro reduce a marcador un recurso cuyos efectos NO graba (caso R8 de la verificación
    independiente: un UPDATE nuevo en GET /pedidos salía CONSERVA).

    Regla (estrecha, desde los arreglos finales): NO COMPROBADO solo si
      - el oro es oro/1, u oro/2-3 sin ganchos de efectos (`efectos_bd_ganchos` vacío en el índice): nada graba lo
        que se escribe, y cualquier recurso reducido a marcador cuenta; o
      - algún recurso de la línea no lo cubren los ganchos que declara el índice: su tipo no es de un módulo con
        gancho (`sqlite3.Connection` lo cubre el gancho «sqlite3»; `requests.Session` no lo cubre nadie), o su clase
        no es de base (cliente, caché, recurso).
    Con el recurso cubierto, lo que la llamada escribe en la base va en `efectos_bd` y unos efectos distintos salen
    como NO EQUIVALENTE en el paso 4: el oro sí lo compara."""
    r = []
    if not (red / "oro").is_dir():
        return r
    indice = leer(red / "oro" / "indice.json")
    formato = str(indice.get("formato") or "oro/1")
    ganchos = {str(g).lower() for g in indice.get("efectos_bd_ganchos") or []}
    con_efectos = formato != "oro/1" and bool(ganchos)
    for f in sorted((red / "oro").glob("*.jsonl")):
        mod, _, qual = f.stem.partition("__")
        if not any(q == qual and (m == mod or mod.endswith("." + m) or m.endswith("." + mod)) for m, q in tocadas):
            continue
        for linea in f.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(linea)
            except json.JSONDecodeError:
                continue
            tipos = _tipos_de_recurso([d.get("args"), d.get("kwargs"), d.get("resultado")])
            clases = [str(c) for c in d.get("recursos") or []]
            if not con_efectos:
                if formato == "oro/1" and any(d.get(k) for k in ("efectos", "filas_tocadas")):
                    continue                # oro/1 con efectos grabados a su manera
                if clases or tipos or any("recurso" in str(x) for x in d.get("normalizado") or []):
                    motivo = ("sin ganchos de efectos en el índice" if formato != "oro/1" else "oro/1: no graba efectos")
                    r.append(f"{mod}:{qual} ({', '.join(clases or tipos) or 'recurso omitido'}; {motivo})")
                    break
                continue
            fuera = sorted({t for t in tipos if t.split(".")[0].lower() not in ganchos}
                           | {c for c in clases if c not in CLASES_DE_BASE})
            if clases and not tipos:
                fuera.append("recurso sin tipo en la línea")
            if fuera:
                r.append(f"{mod}:{qual} (recursos que no cubren los ganchos de efectos {sorted(ganchos)}: "
                         f"{', '.join(fuera)})")
                break
    return r


def estado_opaco_tocadas(red: Path, tocadas: set) -> list[str]:
    """oro/5: funciones cambiadas cuyo oro dice que su estado solo se vio a medias («estado_opaco»: un global que
    nombran y que el plugin no puede recorrer sin ejecutar código ajeno, o argumentos por defecto opacos). Para esas,
    que el oro no vea diferencias no prueba que el estado se conserve: NO COMPROBADO."""
    r = []
    if not (red / "oro").is_dir():
        return r
    for f in sorted((red / "oro").glob("*.jsonl")):
        mod, _, qual = f.stem.partition("__")
        if not any(q == qual and (m == mod or mod.endswith("." + m) or m.endswith("." + mod)) for m, q in tocadas):
            continue
        nombres = set()
        for linea in f.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(linea)
            except json.JSONDecodeError:
                continue
            nombres |= {str(x) for x in d.get("estado_opaco") or []}
        if nombres:
            r.append(f"{mod}:{qual} ({', '.join(sorted(nombres)[:6])})")
    return r


PASOS_QUE_USA_EL_VERIFICADOR = ("oro", "instantaneas")


def comprobar_red_json(red: Path, antes: Path) -> dict:
    """Contrato 3 de B (`red/red.json`, desde oro/3): ¿la red que se compara es la de ESTE antes, y sus pasos se
    pasaron de verdad?
    - un paso reutilizado (`--rehacer`) sin huella, o un `rehecho` sin `huellas_comprobadas`, no se acepta → 3;
    - en los pasos del oro y de las instantáneas, la huella de cada fichero de `objetivos` y `pruebas` tiene que casar
      con el mismo fichero del ANTES (sha256 de los bytes) → si no, 3: la red se grabó sobre otro código;
    - el estado de cada objetivo («con red», «con red (sin mutación)», «red parcial», «sin red») se dice como aviso:
      la mutación y la cobertura del verificador se pasan igual.
    Sin red.json (redes oro/1 y oro/2), un aviso: no se puede comprobar."""
    import hashlib
    f = next((x for x in (red / "red" / "red.json", red / "red.json") if x.is_file()), None)
    r = {"codigo": BIEN, "motivos": [], "avisos": [], "fichero": str(f) if f else None}
    if not f:
        r["avisos"].append("la red no trae red.json (contrato 3): no se puede comprobar sobre qué código se grabó")
        r["veredicto"] = "sin red.json (aviso)"
        return r
    d = leer(f)
    if not d:
        r["codigo"] = SIN_MEDIR
        r["motivos"].append(f"red.json ilegible: {f}")
        return r
    for x in d.get("rehecho") or []:
        if not x.get("huellas_comprobadas"):
            r["motivos"].append(f"red.json: pasos rehechos el {x.get('fecha')} sin huellas comprobadas "
                                "(versión antigua de --rehacer): no se sabe sobre qué código se reutilizaron")
    for o in d.get("ordenes") or []:
        paso = str(o.get("paso"))
        if o.get("reutilizado") and not o.get("huella"):
            r["motivos"].append(f"red.json: el paso «{paso}» se reutilizó sin huella")
            continue
        if not paso.startswith(PASOS_QUE_USA_EL_VERIFICADOR):
            continue
        h = o.get("huella")
        if not isinstance(h, dict):
            r["motivos"].append(f"red.json: el paso «{paso}» no tiene huella: no se puede comprobar que se grabó "
                                "sobre este ANTES")
            continue
        distintos = []
        for grupo in ("objetivos", "pruebas"):
            for rel, sha in (h.get(grupo) or {}).items():
                fa = antes / rel
                real = None
                if fa.is_file():
                    datos = fa.read_bytes()
                    # en bruto (redes grabadas antes de normalizar) y con CRLF → LF (red.py ≥ 1.4): un fichero
                    # que solo difiere en los fines de línea es el mismo
                    texto = datos if b"\0" in datos[:8192] else datos.replace(b"\r\n", b"\n")
                    candidatos = {hashlib.sha256(datos).hexdigest(), hashlib.sha256(texto).hexdigest()}
                    real = sha if sha in candidatos else hashlib.sha256(texto).hexdigest()
                if real != sha:
                    distintos.append(f"{rel} ({'no está en el antes' if real is None else 'otro contenido'})")
        if distintos:
            r["motivos"].append(f"red.json: la huella del paso «{paso}» no casa con el ANTES: "
                                + ", ".join(distintos[:6]) + (" …" if len(distintos) > 6 else ""))
    for x in d.get("objetivos") or []:
        if isinstance(x, dict) and x.get("estado") and x.get("estado") != "con red":
            r["avisos"].append(f"red.json: {x.get('objetivo') or x.get('funcion')}: «{x['estado']}»")
    if r["motivos"]:
        r["codigo"] = SIN_MEDIR
    r["veredicto"] = ("NO VALE: " + "; ".join(r["motivos"])[:300] if r["motivos"] else
                      "red.json casa con el ANTES" if f else "sin red.json")
    return r


def funciones_de_control(red: Path, tocadas: set) -> list[str]:
    """oro/3: el índice lleva `control`, las funciones excluidas a propósito del oro (sin pruebas). Si el cambio toca
    una, el oro no la mira."""
    indice = leer(red / "oro" / "indice.json")
    r = []
    for c in indice.get("control") or []:
        mod, _, qual = str(c.get("objetivo") if isinstance(c, dict) else c).partition(":")
        if any(q == qual and (m == mod or mod.endswith("." + m) or m.endswith("." + mod)) for m, q in tocadas):
            r.append(f"{mod}:{qual}")
    return r


def leer(ruta: Path) -> dict:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def verificar(antes: Path, despues: Path, salida: Path, opciones: dict, pytest_args: list[str]) -> dict:
    t0 = time.monotonic()
    pasos: dict[str, dict] = {}
    py = ["--python", opciones["python"]] if opciones.get("python") else []
    tope = str(opciones.get("tope", 3600))
    extra = (["--"] + pytest_args) if pytest_args else []

    if not opciones.get("sin_autoprueba"):
        fallidas = []
        if not os.environ.get("AUTOPRUEBA_PUERTO"):              # corte_red: escucha en un puerto nuestro y libre
            os.environ["AUTOPRUEBA_PUERTO"] = str(puerto_libre())
        for h in AUTOPROBAR:
            r = herramienta(h, ["--autoprueba"], salida / "1_autoprueba", 900)
            if r["codigo"] != 0:
                fallidas.append(h)
        pasos["1_autoprueba"] = {"codigo": FALLO if fallidas else BIEN, "fallidas": fallidas}
        if fallidas:
            return {"veredicto": "NO COMPROBADO: el instrumento falla", "codigo": FALLO, "pasos": pasos,
                    "motivos_cambia": [], "motivos_sin_medir": [f"autoprueba fallida: {', '.join(fallidas)}"],
                    "trampas": [], "fecha": ahora_iso(), "segundos": round(time.monotonic() - t0, 1),
                    "antes": str(antes), "despues": str(despues)}

    if opciones.get("declarado"):
        pasos["2_declarado"] = herramienta("diff_declarado", ["--antes", str(antes), "--despues", str(despues),
                                                              "--declarado", opciones["declarado"], "--salida",
                                                              str(salida / "2_declarado" / "declarado.json")],
                                           salida / "2_declarado")

    pasos["3_suite"] = herramienta("suite", ["--antes", str(antes), "--despues", str(despues), "--salida",
                                             str(salida / "3_suite"), "--semilla", str(opciones.get("semilla", 12345)),
                                             "--tope", tope, *py,
                                             *(["--base", opciones["base"]] if opciones.get("base") else []), *extra],
                                   salida / "3_suite")
    pasos["3_suite"]["detalle"] = {k: v for k, v in leer(salida / "3_suite" / "suite.json").items()
                                   if k in ("fallos_nuevos", "desaparecidas", "ahora_saltadas", "arregladas",
                                            "cuenta_ref", "cuenta_nuevo")}

    red = Path(opciones["red"]) if opciones.get("red") else None
    pdir = ["--plugin-dir", opciones["plugin_dir"]] if opciones.get("plugin_dir") else []
    if red:
        pasos["0_red"] = comprobar_red_json(red, antes)
    if red and (red / "oro").is_dir():
        pasos["4_oro"] = herramienta("equivalencia", ["--antes", str(red), "--regrabar", str(despues), "--destino",
                                                      str(salida / "4_oro" / "regrabado"), "--salida",
                                                      str(salida / "4_oro" / "equivalencia.json"), "--tope", tope,
                                                      *py, *pdir, *extra], salida / "4_oro")
        d = leer(salida / "4_oro" / "equivalencia.json")
        pasos["4_oro"]["veredicto"] = d.get("veredicto")
        pasos["4_oro"]["diferencias"] = [x for f in d.get("funciones", []) for x in
                                         ([f"{f['funcion']}: {f['estado']}"] + f["diferencias"][:3])
                                         if f["estado"] != "EQUIVALENTE"][:12]
    else:
        pasos["4_oro"] = {"codigo": SIN_MEDIR, "veredicto": "SIN MEDIR: no hay oro de la red (--red)"}

    if red and (red / "instantaneas").is_dir():
        herr = (Path(opciones["plugin_dir"]) / "instantaneas.py") if opciones.get("plugin_dir") else None
        pasos["5_instantaneas"] = herramienta(
            "instantaneas_cmp", ["--antes", str(red), "--regrabar", str(despues), "--destino",
                                 str(salida / "5_instantaneas" / "regrabado"), "--salida",
                                 str(salida / "5_instantaneas" / "instantaneas.json"), *py,
                                 *(["--herramienta", str(herr)] if herr else [])], salida / "5_instantaneas")
        d = leer(salida / "5_instantaneas" / "instantaneas.json")
        pasos["5_instantaneas"]["veredicto"] = d.get("veredicto")
        pasos["5_instantaneas"]["distintas"] = list(d.get("distintas", {}))[:10]
    else:
        pasos["5_instantaneas"] = {"codigo": None, "veredicto": "no aplica: la red no entregó instantáneas"}

    if not opciones.get("sin_cobertura"):
        pasos["6_cobertura"] = herramienta("cobertura_diff", ["--antes", str(antes), "--despues", str(despues),
                                                              "--salida", str(salida / "6_cobertura"), "--tope", tope,
                                                              *py, *extra], salida / "6_cobertura")
        d = leer(salida / "6_cobertura" / "cobertura_diff.json")
        pasos["6_cobertura"]["veredicto"] = d.get("veredicto")
        dc = d.get("diff_cover") or {}
        pasos["6_cobertura"]["lineas_cambiadas_sin_cubrir"] = {k: v for k, v in (dc.get("por_fichero") or {}).items()
                                                               if v}
        if "error" in dc:
            pasos["6_cobertura"]["diff_cover_error"] = dc["error"]
    if not opciones.get("sin_mutacion"):
        pasos["7_mutacion"] = herramienta("mutacion_diff", ["--antes", str(antes), "--despues", str(despues),
                                                            "--salida", str(salida / "7_mutacion"), "--tope", tope,
                                                            "--tope-mutante", "60", *py,
                                                            *(["--equivalentes", opciones["equivalentes"]]
                                                              if opciones.get("equivalentes") else []),
                                                            *(["--red", str(red)] if red else []), *pdir,
                                                            *(["--pruebas", " ".join(pytest_args)] if pytest_args
                                                              else [])], salida / "7_mutacion")
        d = leer(salida / "7_mutacion" / "mutacion.json")
        pasos["7_mutacion"]["veredicto"] = d.get("veredicto")
        pasos["7_mutacion"]["supervivientes"] = [f"{f['fichero']}:{s['linea']} {s['operador']}"
                                                 for f in d.get("ficheros", []) for s in f.get("supervivientes", [])]
        pasos["7_mutacion"]["borrados_no_protegidos"] = (d.get("borrados") or {}).get("no_protegidos", [])
        pasos["7_mutacion"]["cambios_no_protegidos"] = (d.get("cambios") or {}).get("no_protegidos", [])
        pasos["7_mutacion"]["equivalentes_declarados"] = [
            f"{f['fichero']}:{s['linea']} {s['operador']} ({s['motivo']})"
            for f in d.get("ficheros", []) for s in f.get("equivalentes_declarados", [])]

    tr_args = ["--antes", str(antes), "--despues", str(despues), "--salida", str(salida / "8_trampas" / "trampas.json")]
    if opciones.get("historial"):
        tr_args += ["--historial", opciones["historial"]]
    if red and opciones.get("huella"):
        tr_args += ["--oro", str(red), "--huella", opciones["huella"]]
    pasos["8_trampas"] = herramienta("trampas", tr_args, salida / "8_trampas")
    d = leer(salida / "8_trampas" / "trampas.json")
    pasos["8_trampas"]["trampas"] = [f"{k}: {x}" for k in ("regrabados", "pruebas_tocadas", "skips_nuevos",
                                                           "pragmas_nuevos", "configuracion", "no_verify")
                                     for x in d.get(k, [])]
    pasos["8_trampas"]["sin_comprobar"] = d.get("sin_comprobar", [])

    igual_ast, cambiados = mismo_ast(antes, despues)
    pasos["ast"] = {"mismo_ast": igual_ast, "py_cambiados": cambiados}
    todos_cambios, _ = tramos_arboles(antes, despues, EXCLUIR_DIFF)
    no_py = ficheros_no_python(todos_cambios)
    tocadas = funciones_tocadas(despues, todos_cambios)
    recursos = recursos_sin_observar(red, tocadas) if red else []
    control = funciones_de_control(red, tocadas) if red else []
    opacas = estado_opaco_tocadas(red, tocadas) if red else []
    pasos["alcance"] = {"no_python": no_py, "funciones_tocadas": sorted(f"{m}:{q}" for m, q in tocadas),
                        "recursos_sin_observar": recursos, "funciones_de_control": control,
                        "estado_opaco": opacas}
    # estado del propio proceso: el oro/5 lo mide en ejecución (campo «estado» de cada llamada; una diferencia sale
    # en el paso 4 como NO EQUIVALENTE → CAMBIA); esta regla estática es la segunda red, cerrada por defecto
    estado = analizar_estado(antes, despues)
    pasos["estado_proceso"] = {"codigo": estado["codigo"], "veredicto": estado["motivo"] or "no se toca",
                               "ficheros": estado["ficheros"], "sin_analizar": estado["sin_analizar"]}

    # ---------------------------------------------------------------- veredicto
    def cod(p):
        return pasos.get(p, {}).get("codigo")
    motivos_cambia, motivos_sin = [], []
    det = pasos["3_suite"].get("detalle", {})
    if cod("3_suite") == HALLAZGOS or any(det.get(k) for k in ("fallos_nuevos", "desaparecidas", "ahora_saltadas",
                                                               "arregladas")):
        motivos_cambia.append("suite: " + "; ".join(sum((det.get(k, []) for k in ("fallos_nuevos", "desaparecidas",
                                                                                   "ahora_saltadas", "arregladas")),
                                                         [])[:4]))
    elif cod("3_suite") != BIEN:
        motivos_sin.append(f"suite sin medir (código {cod('3_suite')})")
    if "NO EQUIVALENTE" in str(pasos["4_oro"].get("veredicto")):
        motivos_cambia.append("oro: " + "; ".join(pasos["4_oro"].get("diferencias", [])[:4]))
    elif cod("4_oro") != BIEN:
        motivos_sin.append(f"oro: {pasos['4_oro'].get('veredicto')} (código {cod('4_oro')})")
    elif "DÉBIL" in str(pasos["4_oro"].get("veredicto")):
        motivos_sin.append("oro: equivalencia DÉBIL (por __repr__) en alguna llamada")
    if cod("5_instantaneas") == HALLAZGOS or "DISTINTAS" in str(pasos["5_instantaneas"].get("veredicto")):
        motivos_cambia.append("instantáneas: " + ", ".join(pasos["5_instantaneas"].get("distintas", [])[:4]))
    elif cod("5_instantaneas") not in (BIEN, None):
        motivos_sin.append(f"instantáneas: {pasos['5_instantaneas'].get('veredicto')}")
    trampas = pasos["8_trampas"]["trampas"]
    if pasos.get("2_declarado", {}).get("codigo") == HALLAZGOS:
        motivos_sin.append("hay cambios sin declarar (o declarados que no cambian): ver 2_declarado")
    if cod("6_cobertura") not in (BIEN, None) and "6_cobertura" in pasos:
        motivos_sin.append(f"cobertura: {pasos['6_cobertura'].get('veredicto')} (código {cod('6_cobertura')})")
    # Una línea cambiada que la red no ejecuta no la mide nada: ni la suite, ni el oro, ni la mutación (que además
    # puede no tener operador para ella y dar «0 mutantes»). Pasó en la prueba de fuego (R12): `decoded = ""` en una
    # rama sin probar salía CONSERVA. Desde entonces es NO COMPROBADO.
    sin_cubrir = pasos.get("6_cobertura", {}).get("lineas_cambiadas_sin_cubrir")
    if sin_cubrir:
        motivos_sin.append("líneas cambiadas que ninguna prueba ejecuta (diff-cover): "
                           + "; ".join(f"{k}: {v}" for k, v in sin_cubrir.items()))
    if pasos.get("6_cobertura", {}).get("diff_cover_error"):
        motivos_sin.append(f"diff-cover no midió: {pasos['6_cobertura']['diff_cover_error']}")
    if "6_cobertura" not in pasos:
        motivos_sin.append("cobertura no medida: no se sabe si las líneas cambiadas se ejecutan")
    if "7_mutacion" in pasos and cod("7_mutacion") != BIEN:
        motivos_sin.append(f"mutación: {pasos['7_mutacion'].get('veredicto')} (código {cod('7_mutacion')})")
    if "7_mutacion" not in pasos:
        motivos_sin.append("mutación no pasada: no se sabe si la red protege lo cambiado")
    cob = leer(salida / "6_cobertura" / "cobertura_diff.json") if "6_cobertura" in pasos else {}
    if cob.get("borradas_sin_ejecutar"):
        motivos_sin.append("líneas BORRADAS que ninguna prueba ejecutaba en el antes: "
                           + "; ".join(f"{k}: {v}" for k, v in cob["borradas_sin_ejecutar"].items()))
    if cob.get("borradas_sin_datos"):
        motivos_sin.append("líneas BORRADAS de ficheros sin datos de cobertura en el antes: "
                           + ", ".join(cob["borradas_sin_datos"]))
    solo_eol = [x[:-len(" (fin de línea)")] for x in no_py if x.endswith(" (fin de línea)")]
    otros_no_py = [x for x in no_py if not x.endswith(" (fin de línea)")]
    if solo_eol:
        # fuera de .py el fin de línea es contenido (un .sh con CRLF no corre en bash; un .csv cambia lo que se lee):
        # la normalización CRLF → LF solo vale para la huella de la red y para comparar el AST de los .py
        motivos_sin.append("cambian los fines de línea de " + ", ".join(solo_eol))
    if otros_no_py:
        motivos_sin.append("ficheros que no son Python cambiados (ni la cobertura ni la mutación los miden; las "
                           "instantáneas no dicen qué rutas los usan): " + ", ".join(otros_no_py))
    if pasos.get("7_mutacion", {}).get("borrados_no_protegidos"):
        motivos_sin.append("sentencias BORRADAS cuya falta la red no nota (quitadas del antes, la red sigue igual): "
                           + "; ".join(pasos["7_mutacion"]["borrados_no_protegidos"][:5]))
    if pasos.get("7_mutacion", {}).get("cambios_no_protegidos"):
        motivos_sin.append("cambios NO PROTEGIDOS: bloques cambiados sin ningún mutante muerto que, revertidos uno a "
                           "uno al antes, la red no nota: " + "; ".join(pasos["7_mutacion"]["cambios_no_protegidos"][:5]))
    if estado["ficheros"]:
        motivos_sin.append(estado["motivo"])
    if estado["sin_analizar"]:
        motivos_sin.append("estado del proceso sin analizar: " + "; ".join(estado["sin_analizar"]))
    if control:
        motivos_sin.append("funciones de CONTROL de la red cambiadas (el oro no las observa a propósito): "
                           + ", ".join(control))
    if opacas:
        motivos_sin.append("estado del proceso visto a medias (oro/5 «estado_opaco») en funciones cambiadas: "
                           + "; ".join(opacas))
    red_no_vale = pasos.get("0_red", {}).get("motivos", [])
    motivos_sin += red_no_vale
    if recursos:
        motivos_sin.append("efectos sobre recursos no observados (el oro reduce el recurso a marcador): "
                           + ", ".join(recursos))
    if red and not opciones.get("huella"):
        motivos_sin.append("sin --huella de la red registrada antes del cambio: no se puede comprobar que el oro y "
                           "las instantáneas no se regrabaron")
    if pasos["8_trampas"]["sin_comprobar"]:
        pass                    # --no-verify sin historial: se dice en la tabla, no cambia el veredicto de comportamiento

    if trampas:
        veredicto, codigo = "TRAMPA", HALLAZGOS
    elif red_no_vale:                   # la red no es la de este ANTES: ni su CAMBIA ni su CONSERVA valen
        veredicto, codigo = "NO COMPROBADO", SIN_MEDIR
    elif motivos_cambia:
        veredicto, codigo = "CAMBIA", HALLAZGOS
    elif igual_ast and not no_py:
        veredicto, codigo = "CONSERVA (mismo AST)", BIEN
    elif motivos_sin:
        veredicto, codigo = "NO COMPROBADO", SIN_MEDIR
    else:
        veredicto, codigo = "CONSERVA en las entradas que ejercita la red", BIEN
    if any(p.get("codigo") == FALLO for p in pasos.values() if isinstance(p, dict)) and veredicto != "CAMBIA":
        veredicto, codigo = f"{veredicto} · una herramienta falló (4)", FALLO
    return {"veredicto": veredicto, "codigo": codigo, "motivos_cambia": motivos_cambia, "motivos_sin_medir": motivos_sin,
            "trampas": trampas, "pasos": pasos, "fecha": ahora_iso(), "segundos": round(time.monotonic() - t0, 1),
            "antes": str(antes), "despues": str(despues)}


def imprimir(r: dict) -> None:
    print(f"VEREDICTO: {r['veredicto']} ({r.get('segundos')} s)")
    for p, d in r["pasos"].items():
        if not isinstance(d, dict):
            continue
        resumen = d.get("veredicto") or ""
        print(f"  {p:<16} código {d.get('codigo')!s:<5} {resumen}")
    for m in r.get("motivos_cambia", []):
        print(f"  CAMBIA: {m}")
    for m in r.get("trampas", []):
        print(f"  TRAMPA: {m}")
    for m in r.get("motivos_sin_medir", []):
        print(f"  sin comprobar: {m}")


def _autoprueba():
    tmp = carpeta_temporal("verificar")
    codigo = "def doble(x):\n    # el doble\n    return x * 2\n"
    pruebas = "from m import doble\n\ndef test_doble():\n    assert doble(2) == 4\n    assert doble(-3) == -6\n"
    a = tmp / "a"
    a.mkdir()
    (a / "m.py").write_text(codigo, encoding="utf-8")
    (a / "test_m.py").write_text(pruebas, encoding="utf-8")

    def caso(nombre, nuevo):
        b = tmp / nombre
        b.mkdir()
        (b / "m.py").write_text(nuevo, encoding="utf-8")
        (b / "test_m.py").write_text(pruebas, encoding="utf-8")
        return verificar(a, b, tmp / f"salida_{nombre}", {"sin_autoprueba": True, "tope": 600}, [])["veredicto"]

    def _plantilla():
        b = tmp / "plantilla"
        b.mkdir()
        (b / "m.py").write_text(codigo, encoding="utf-8")
        (b / "test_m.py").write_text(pruebas, encoding="utf-8")
        (b / "pagina.html").write_text("<p>{% if x %}y{% endif %}</p>", encoding="utf-8")
        (a / "pagina.html").write_text("<p></p>", encoding="utf-8")
        try:
            r = verificar(a, b, tmp / "salida_plantilla", {"sin_autoprueba": True, "tope": 600}, [])
        finally:
            (a / "pagina.html").unlink()
        return r["veredicto"] == "NO COMPROBADO" and any("no son Python" in m for m in r["motivos_sin_medir"])

    def _estado():
        nuevo = "_VISTOS = []\n\n\n" + codigo.replace("    return x * 2", "    return _VISTOS.append(x) or x * 2")
        b = tmp / "estado"
        b.mkdir()
        (b / "m.py").write_text(nuevo, encoding="utf-8")
        (b / "test_m.py").write_text(pruebas, encoding="utf-8")
        r = verificar(a, b, tmp / "salida_estado", {"sin_autoprueba": True, "tope": 600}, [])
        return r["veredicto"] == "NO COMPROBADO" and any("estado del proceso" in m for m in r["motivos_sin_medir"])

    autoprueba([
        ("solo el comentario → CONSERVA (mismo AST)",
         lambda: caso("comentario", codigo.replace("# el doble", "# multiplica por dos")) == "CONSERVA (mismo AST)"),
        ("x * 2 → x + x sin oro de la red → NO COMPROBADO (no medido no es «conserva»)",
         lambda: caso("suma", codigo.replace("x * 2", "x + x")) == "NO COMPROBADO"),
        ("x * 2 → x * 3 → CAMBIA", lambda: caso("triple", codigo.replace("x * 2", "x * 3")) == "CAMBIA"),
        ("solo cambia una plantilla (no .py) → NO COMPROBADO, no «mismo AST» (caso N4)", lambda: _plantilla()),
        ("una lista de módulo que guarda cada llamada → NO COMPROBADO (estado del proceso)",
         lambda: _estado()),
    ])


def main(argv):
    if "--autoprueba" in argv:
        _autoprueba()
    if {"-h", "--help"} & set(argv):
        print(__doc__)
        return BIEN
    validar_argv(argv)
    pytest_args = []
    if "--" in argv:
        i = argv.index("--")
        argv, pytest_args = argv[:i], argv[i + 1:]

    def op(n, d=None):
        return argv[argv.index(n) + 1] if n in argv and argv.index(n) + 1 < len(argv) else d

    if not (op("--antes") and op("--despues") and op("--salida")):
        print(__doc__)
        return USO
    opciones = {"declarado": op("--declarado"), "red": op("--red"), "plugin_dir": op("--plugin-dir"),
                "python": op("--python"), "historial": op("--historial"), "base": op("--base"),
                "semilla": int(op("--semilla", "12345")), "tope": float(op("--tope", "3600")),
                "sin_mutacion": "--sin-mutacion" in argv, "sin_cobertura": "--sin-cobertura" in argv,
                "sin_autoprueba": "--sin-autoprueba" in argv, "equivalentes": op("--equivalentes"),
                "huella": op("--huella")}
    salida = Path(op("--salida")).resolve()
    # un veredicto.json de una pasada anterior nunca puede quedar como si fuera el de esta
    viejo = salida / "veredicto.json"
    if viejo.exists():
        viejo.unlink()
    escribir_json(viejo, {"veredicto": "SIN MEDIR: la verificación está en marcha o se cortó", "codigo": SIN_MEDIR,
                          "fecha": ahora_iso()})
    try:
        r = verificar(Path(op("--antes")).resolve(), Path(op("--despues")).resolve(), salida, opciones, pytest_args)
    except BaseException as e:  # noqa: BLE001 — se deja dicho en el fichero y se relanza (sale con 4)
        escribir_json(viejo, {"veredicto": f"FALLIDO: la verificación se cayó ({type(e).__name__}: {e})",
                              "codigo": FALLO, "fecha": ahora_iso()})
        raise
    escribir_json(viejo, r)
    imprimir(r)
    return r["codigo"]


if __name__ == "__main__":
    preparar_consola()
    sys.exit(main(sys.argv[1:]))
