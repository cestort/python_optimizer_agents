"""Mutación con cosmic-ray sobre las líneas cambiadas: cada mutante que sobrevive sale como «no protegido».

Uso:
  mutacion_diff.py --antes ARBOL_A --despues ARBOL_B --salida CARPETA [--python PY] [--pruebas "tests/ -k x"]
                   [--tope S] [--tope-mutante S] [--max-mutantes N] [--todo-el-fichero] [--equivalentes F]
                   [--red CARPETA_DE_LA_RED --plugin-dir DIR]
  mutacion_diff.py --autoprueba

Qué hace:
1. saca los ficheros de código (no de pruebas) cambiados entre ARBOL_A y ARBOL_B y sus líneas cambiadas;
2. copia ARBOL_B a CARPETA/arbol_mutacion (cosmic-ray ESCRIBE cada mutante en el fichero y lo restaura: nunca se
   ejecuta en el proyecto ni en la copia que usan las otras herramientas);
3. por fichero: `cosmic-ray init`, `cr-filter-lines` (solo las líneas cambiadas; con --todo-el-fichero, todas),
   `cosmic-ray baseline` (las pruebas tienen que pasar sin mutar: si no, la mutación no vale → 4) y `cosmic-ray
   exec`, con la orden de pruebas `PY -m pytest -x -q -p no:cacheprovider -p no:randomly -p corte_red <--pruebas>`;
4. lee `cosmic-ray dump` y lista cada superviviente con su línea, su operador y el cambio que hizo.

--red: el mutante se da por muerto si lo ve CUALQUIER parte de la red (pytest, oro o instantáneas), con
prueba_con_red.py como orden de pruebas. Es la misma red con la que decide el verificador; sin --red, solo pytest.

--equivalentes F: mutantes que una persona (o el agente, con su argumento) declaró EQUIVALENTES (no pueden cambiar
el comportamiento: por ejemplo `> 4` → `!= 4` justo después de un `if len(x) < 4: raise`). Una línea por mutante:
  fichero | operador | texto de la línea original (sin sangría) | motivo
  fichero | operador | texto de la línea original | texto de la línea mutada | motivo
(la segunda forma distingue dos mutantes del mismo operador en la misma línea: `> 90` → `> 91` frente a `> 89`)
Los que casan no cuentan como supervivientes, pero salen listados aparte con su motivo: son una decisión, no una
medida. Uno sin motivo no se acepta.

Si las pruebas ya fallan en el después (baseline roto), la mutación no se puede medir: SIN MEDIR (3), no un error.

BORRADOS: una sentencia quitada no existe en el después y no se puede mutar. Se mide al revés, sobre el ANTES: para
cada sentencia que el cambio quita entera (como mucho 30), se hace una copia del antes con esa sentencia cambiada por
`pass` y se pasa la red (pytest, o la red entera con --red). Si la red NO lo nota, quitar esa sentencia no está
protegido: «borrado no protegido» (1). Si lo nota, el cambio lo compensó en otra parte (una refactorización que mueve
la lógica). Pasó en la verificación independiente: quitar una cabecera de una respuesta (R5) salía CONSERVA.

CAMBIOS SIN MUTANTE MUERTO (arreglos finales): un bloque cambiado del después donde ningún mutante murió (no había
mutantes posibles: un valor por defecto `len("x")`, una línea nueva en __init__.py que corre al importar, un
decorador) se revierte SOLO, en una copia del después, a su versión del antes (lo añadido sin equivalente, por
`pass` si quitarlo no deja Python válido), y se pasa la red, tras comprobar que el después sin tocar la pasa. Si la
red no lo nota: «cambio no protegido» (1) → el verificador dice NO COMPROBADO. Se saltan los bloques cuyo después es
solo imports, comentarios o líneas en blanco, y los que revertidos solo cambian docstrings o anotaciones de tipo
dentro de funciones. Bloques separados solo por líneas en blanco o comentarios cuentan como uno. Como mucho 30; los
demás, SIN MEDIR. Es prudente a propósito: la red está grabada sobre el antes, así que revertir hacia el antes casi
nunca la rompe; el bloque solo queda libre si revertirlo rompe algo que la red ve. Pasó en la segunda verificación:
D4 (efecto al importar en __init__.py) y D5b (valor por defecto sin literal) salían CONSERVA.

cosmic-ray (no mutmut) porque funciona en Windows sin fork. Se ejecuta con el intérprete del verificador; la orden de
pruebas, con --python (el del proyecto).

Topes: --tope (total, 3600 s), --tope-mutante (timeout de cada prueba en cosmic-ray, 60 s), --max-mutantes (200 por
fichero). Lo que no se llega a ejecutar sale como SIN MEDIR.

Códigos: 0 ningún superviviente (o ningún mutante posible en lo cambiado, dicho así) · 1 supervivientes, borrados o cambios no protegidos · 2 uso ·
3 mutantes sin ejecutar (tope, máximo, baseline roto) · 4 cosmic-ray falló o no está.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import time
from pathlib import Path

from comun import (validar_argv, validar_args_pytest, borrar_arbol, BIEN, FALLO, HALLAZGOS, SIN_MEDIR, USO, ahora_iso, autoprueba, carpeta_temporal, combinar,
                   copiar_arbol, ejecutar, entorno_aislado, escribir_json, preparar_consola, salir)
from cobertura_diff import diff_codigo
from diff_declarado import EXCLUIR, tramos_arboles


def _exe(nombre: str) -> str | None:
    p = Path(sys.executable).parent / (f"{nombre}.exe" if sys.platform == "win32" else nombre)
    return str(p) if p.is_file() else shutil.which(nombre)


def _toml_str(s: str) -> str:
    return json.dumps(s)          # una cadena JSON es una cadena básica TOML válida


def leer_equivalentes(ruta: str | None) -> dict:
    r = {}
    if not ruta:
        return r
    for linea in Path(ruta).read_text(encoding="utf-8-sig").splitlines():
        if not linea.strip() or linea.lstrip().startswith("#"):
            continue
        partes = [x.strip() for x in linea.split("|")]
        if len(partes) < 4 or not partes[-1]:
            raise ValueError(f"mutante equivalente sin motivo: {linea!r} (formato: fichero | operador | línea | motivo)")
        mutada = partes[3] if len(partes) >= 5 else "*"
        r.setdefault((partes[0], partes[1], partes[2]), []).append((mutada, partes[-1]))
    return r


def _motivo_equivalente(equivalentes: dict, rel: str, operador: str, original: str, mutada: str) -> str | None:
    for patron, motivo in equivalentes.get((rel, operador, original), []):
        if patron == "*" or patron == mutada:
            return motivo
    return None


def mutar_fichero(arbol: Path, rel: str, tramos: list | None, salida: Path, python: str, pruebas: str,
                  tope_mutante: float, max_mutantes: int, fin: float, equivalentes: dict | None = None,
                  red: Path | None = None, plugin_dir: Path | None = None) -> dict:
    equivalentes = equivalentes or {}
    import shlex
    pruebas = shlex.join(validar_args_pytest(shlex.split(pruebas or "")))
    nombre = rel.replace("/", "__")
    conf, sesion = salida / f"cr_{nombre}.toml", salida / f"cr_{nombre}.sqlite"
    sesion.unlink(missing_ok=True)
    py = python.replace("\\", "/")                   # cosmic-ray parte la orden con shlex (POSIX): sin «\»
    if red:
        herr = (Path(__file__).resolve().parent / "prueba_con_red.py").as_posix()
        yo = sys.executable.replace("\\", "/")
        orden_pruebas = (f'"{yo}" "{herr}" --red "{red.as_posix()}" --python "{py}"'
                         + (f' --plugin-dir "{plugin_dir.as_posix()}"' if plugin_dir else "")
                         + (f" -- {pruebas}" if pruebas else ""))
    else:
        orden_pruebas = f'"{py}" -m pytest -x -q -p no:cacheprovider -p no:randomly -p corte_red {pruebas}'.strip()
    lineas = ([f"{a}-{b}" for a, b in tramos] if tramos is not None else ["1-1000000"])
    conf.write_text(
        "[cosmic-ray]\n"
        f"module-path = {_toml_str(rel)}\n"
        f"timeout = {float(tope_mutante)}\n"
        "excluded-modules = []\n"
        f"test-command = {_toml_str(orden_pruebas)}\n\n"
        "[cosmic-ray.distributor]\nname = \"local\"\n\n"
        "[cosmic-ray.filters.line-filter]\n"
        f"lines = {{ {_toml_str(rel)} = [{', '.join(_toml_str(x) for x in lineas)}] }}\n", encoding="utf-8")
    env = entorno_aislado(salida / "_entorno_mutacion")
    motivo_f = salida / f"cr_{nombre}_motivo.txt"
    motivo_f.unlink(missing_ok=True)
    env["PRUEBA_CON_RED_MOTIVO"] = str(motivo_f)
    cr, filtro = _exe("cosmic-ray"), _exe("cr-filter-lines")
    r = {"fichero": rel, "lineas": lineas, "orden_pruebas": orden_pruebas}

    def paso(orden, tope, etiqueta):
        res = ejecutar(orden, cwd=arbol, env=env, tope=max(30, min(tope, fin - time.monotonic())),
                       registro=salida / f"cr_{nombre}_{etiqueta}.log")
        return res

    p = paso([cr, "init", str(conf), str(sesion)], 600, "init")
    if p["codigo"] != 0:
        return {**r, "error": f"cosmic-ray init falló ({p['codigo']})"}
    p = paso([filtro, "--config", str(conf), str(sesion)], 600, "filtro")
    if p["codigo"] != 0:
        return {**r, "error": f"cr-filter-lines falló ({p['codigo']})"}
    pendientes = _dump(cr, sesion, arbol, env)
    en_lineas = [x for x in pendientes if x[1] is None]
    r["mutantes_en_lineas"] = len(en_lineas)
    if not en_lineas:
        return {**r, "supervivientes": [], "muertos": 0, "incompetentes": 0, "sin_ejecutar": 0,
                "nota": "ningún mutante posible en las líneas cambiadas (comentarios, nombres, formato…)"}
    p = paso([cr, "baseline", str(conf)], tope_mutante * 3 + 60, "baseline")
    if p["codigo"] != 0:
        # qué vio la red sin mutar: prueba_con_red escribe «MUERE (pytest salió con N | oro NO EQUIVALENTE |
        # instantáneas distintas)»; sin --red, es pytest
        motivo = re.search(r"prueba_con_red: MUERE \(([^)]*)\)", _leer(motivo_f) and f"prueba_con_red: MUERE ({_leer(motivo_f).strip()})" or (p["salida"] + _leer(salida / f"cr_{nombre}_baseline.log")))
        que = motivo.group(1) if motivo else ("pytest no pasa" if not red else "la red ve diferencias")
        return {**r, "sin_medir": f"baseline: sin mutar, el después ya no pasa la red ({que}); la mutación no se "
                                  "puede medir. Lo que cambia lo nombran suite.py, equivalencia.py o "
                                  "instantaneas_cmp.py", "baseline": que, "supervivientes": [],
                "sin_ejecutar": len(en_lineas)}
    if len(en_lineas) > max_mutantes:
        r["recortado"] = f"{len(en_lineas)} mutantes; se ejecutan como mucho {max_mutantes}"
        _saltar(sesion, [x[0]["job_id"] for x in en_lineas[max_mutantes:]], arbol, env)
    p = paso([cr, "exec", str(conf), str(sesion)], fin - time.monotonic(), "exec")
    agotado = p["agotado"]
    todos = _dump(cr, sesion, arbol, env)
    sup, muertos, incomp, sin = [], 0, 0, 0
    lineas_muertas = set()
    for item, res in todos:
        if res is None:
            sin += 1
            continue
        if res.get("worker_outcome") == "skipped":
            if "line-filter" not in str(res.get("output", "")):
                sin += 1
            continue
        t = res.get("test_outcome")
        if t == "survived":
            m = item["mutations"][0]
            cambio = "".join(l for l in (res.get("diff") or "").splitlines(keepends=True)
                             if l[:1] in "+-" and not l.startswith(("+++", "---")))[:400]
            original = next((l[1:].strip() for l in cambio.splitlines() if l.startswith("-")), "")
            mutada = next((l[1:].strip() for l in cambio.splitlines() if l.startswith("+")), "")
            s = {"linea": m["start_pos"][0], "operador": m["operator_name"], "ocurrencia": m["occurrence"],
                 "cambio": cambio, "original": original, "mutada": mutada}
            motivo = _motivo_equivalente(equivalentes, rel, m["operator_name"], original, mutada)
            if motivo:
                r.setdefault("equivalentes_declarados", []).append({**s, "motivo": motivo})
            else:
                sup.append(s)
        elif t == "killed":
            muertos += 1
            mu = item["mutations"][0]
            lineas_muertas.update(range(mu["start_pos"][0], (mu.get("end_pos") or mu["start_pos"])[0] + 1))
        else:
            incomp += 1
    return {**r, "supervivientes": sorted(sup, key=lambda s: s["linea"]), "muertos": muertos, "incompetentes": incomp,
            "sin_ejecutar": sin, "agotado": agotado, "lineas_muertas": sorted(lineas_muertas)}


def _leer(ruta: Path) -> str:
    try:
        return ruta.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _dump(cr, sesion, arbol, env) -> list:
    p = ejecutar([cr, "dump", str(sesion)], cwd=arbol, env=env, tope=300)
    filas = []
    for linea in p["salida"].splitlines():
        linea = linea.strip()
        if linea.startswith("["):
            try:
                filas.append(tuple(json.loads(linea)))
            except json.JSONDecodeError:
                pass
    return filas


def _saltar(sesion: Path, job_ids: list[str], arbol, env) -> None:
    codigo = ("import sys\nfrom cosmic_ray.work_db import use_db, WorkDB\nfrom cosmic_ray.work_item import WorkResult, "
              "WorkerOutcome\nwith use_db(sys.argv[1], WorkDB.Mode.open) as db:\n    db.set_multiple_results(sys.argv[2:], "
              "WorkResult(output='recortado por --max-mutantes', worker_outcome=WorkerOutcome.SKIPPED))\n")
    ejecutar([sys.executable, "-c", codigo, str(sesion), *job_ids], cwd=arbol, env=env, tope=300)


def sentencias_borradas(antes: Path, despues: Path) -> list[tuple[str, int, int, str]]:
    """(fichero, primera línea, última línea, texto) de cada sentencia del ANTES que el cambio quita entera (bloques
    «delete» del diff, o el fichero borrado). Solo la más exterior: si se quita un bloque, se prueba el bloque."""
    import ast
    import difflib
    from cobertura_diff import py_de
    from trampas import es_prueba
    fa, fb = py_de(antes), py_de(despues)
    r = []
    for rel in sorted(fa):
        if es_prueba(rel):
            continue
        texto_a = fa[rel].read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace")
        la = texto_a.split("\n")
        if rel not in fb:
            quitadas = set(range(1, len(la) + 1))
        else:
            lb = fb[rel].read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace").split("\n")
            quitadas = {i + 1 for op, i1, i2, _a, _b in difflib.SequenceMatcher(None, la, lb, autojunk=False)
                        .get_opcodes() if op == "delete" for i in range(i1, i2)}
        if not quitadas:
            continue
        try:
            arbol = ast.parse(texto_a)
            # una sentencia que sigue en el después (movida: imports reordenados, código desplazado) no se borró
            siguen = {ast.dump(n) for n in ast.walk(ast.parse(fb[rel].read_bytes()))
                      if isinstance(n, ast.stmt)} if rel in fb else set()
        except SyntaxError:
            continue
        candidatos = []
        for n in ast.walk(arbol):
            if isinstance(n, ast.stmt) and ast.dump(n) not in siguen:
                ini = min([n.lineno] + [d.lineno for d in getattr(n, "decorator_list", [])])
                if set(range(ini, n.end_lineno + 1)) <= quitadas:
                    candidatos.append((ini, n.end_lineno))
        elegidos = []
        for ini, fin in sorted(candidatos, key=lambda x: (x[0], -(x[1] - x[0]))):
            if not any(a <= ini and fin <= b for a, b in elegidos):
                elegidos.append((ini, fin))
        r += [(rel, ini, fin, la[ini - 1].strip()[:120]) for ini, fin in elegidos]
    return r


def probar_borrados(antes: Path, despues: Path, salida: Path, python: str, pruebas: str, red: Path | None,
                    plugin_dir: Path | None, tope_mutante: float, maximo: int = 30) -> dict:
    import shlex
    sentencias = sentencias_borradas(antes, despues)
    r = {"probados": 0, "no_protegidos": [], "protegidos": 0, "sin_probar": max(0, len(sentencias) - maximo)}
    env = entorno_aislado(salida / "_entorno_borrados")
    if not sentencias:
        return r

    def orden_red():
        if red:
            return [sys.executable, str(Path(__file__).resolve().parent / "prueba_con_red.py"), "--red", str(red),
                    "--python", python] + (["--plugin-dir", str(plugin_dir)] if plugin_dir else []) + (
                ["--", *shlex.split(pruebas)] if pruebas else [])
        return [python, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "-p", "no:randomly", "-p", "corte_red",
                *shlex.split(pruebas or "")]
    base = salida / "borrado_base"
    if base.exists():
        borrar_arbol(base)
    copiar_arbol(antes, base)
    p0 = ejecutar(orden_red(), cwd=base, env=env, tope=max(60, tope_mutante * 5), registro=salida / "borrado_base.log")
    borrar_arbol(base)
    if p0["codigo"] != 0 or p0["agotado"]:
        r["sin_probar"] = len(sentencias)
        r["aviso"] = "el antes sin tocar no pasa la red: los borrados no se pueden medir"
        return r
    for k, (rel, ini, fin, texto) in enumerate(sentencias[:maximo]):
        copia = salida / f"borrado_{k}"
        if copia.exists():
            borrar_arbol(copia)
        copiar_arbol(antes, copia)
        f = copia / rel
        lineas = f.read_bytes().decode("utf-8", "replace").split("\n")
        sangria = lineas[ini - 1][:len(lineas[ini - 1]) - len(lineas[ini - 1].lstrip())]
        lineas[ini - 1:fin] = [sangria + "pass"] + [""] * (fin - ini)
        f.write_bytes("\n".join(lineas).encode("utf-8"))
        p = ejecutar(orden_red(), cwd=copia, env=env, tope=max(60, tope_mutante * 5), registro=salida / f"borrado_{k}.log")
        r["probados"] += 1
        if p["codigo"] == 0 and not p["agotado"]:
            r["no_protegidos"].append(f"{rel}:{ini}-{fin} «{texto}»")
        else:
            r["protegidos"] += 1
        borrar_arbol(copia)
    return r


# ------------------------------------------------------------------ cambios sin mutante muerto (arreglos finales)
# Un bloque cambiado donde ningún mutante murió (no había mutantes posibles: un valor por defecto `len("x")`, una
# línea nueva en __init__.py que se ejecuta al importar, un decorador…) no está protegido por la mutación. Se prueba
# REVIRTIENDO ese bloque solo, en una copia del DESPUÉS, a su versión del antes, y pasando la red. Si la red no lo
# nota, «cambio no protegido» → NO COMPROBADO. Es una prueba prudente: la red está grabada sobre el antes, así que
# revertir hacia el antes casi nunca la rompe; solo libera el bloque cuando revertirlo solo rompe algo que la red ve
# (un nombre que otro bloque usa, una función nueva que se llama…). Pasó en la segunda verificación: D4 (efecto al
# importar en __init__.py) y D5b (valor por defecto sin literal) salían CONSERVA.

def _solo_imports_o_comentarios(lineas: list[str]) -> bool:
    return all(not l.strip() or l.strip().startswith(("#", "import ", "from ")) for l in lineas)


class _Normalizar:
    """AST sin docstrings ni anotaciones de tipo (sin efecto en ejecución dentro de funciones)."""

    @staticmethod
    def texto(src: str) -> str | None:
        import ast
        try:
            arbol = ast.parse(src)
        except SyntaxError:
            return None

        class Q(ast.NodeTransformer):
            def __init__(self):
                self.en_funcion = 0

            def _sin_docstring(self, n):
                cuerpo = getattr(n, "body", None)
                if (isinstance(cuerpo, list) and cuerpo and isinstance(cuerpo[0], ast.Expr)
                        and isinstance(getattr(cuerpo[0], "value", None), ast.Constant)
                        and isinstance(cuerpo[0].value.value, str)):
                    n.body = cuerpo[1:] or [ast.Pass()]

            def visit_Module(self, n):
                self._sin_docstring(n)
                self.generic_visit(n)
                return n

            def visit_ClassDef(self, n):
                self._sin_docstring(n)
                self.generic_visit(n)
                return n

            def _funcion(self, n):
                self._sin_docstring(n)
                n.returns = None
                for a in n.args.posonlyargs + n.args.args + n.args.kwonlyargs + [n.args.vararg, n.args.kwarg]:
                    if a is not None:
                        a.annotation = None
                self.en_funcion += 1
                self.generic_visit(n)
                self.en_funcion -= 1
                return n

            visit_FunctionDef = visit_AsyncFunctionDef = _funcion

            def visit_AnnAssign(self, n):
                if not self.en_funcion:          # en módulo o clase la anotación cuenta (dataclasses, pydantic)
                    return n
                if n.value is None:
                    return ast.Pass()
                return ast.copy_location(ast.Assign(targets=[n.target], value=n.value), n)

        return ast.dump(Q().visit(arbol), include_attributes=False)


def bloques_cambiados(antes: Path, despues: Path) -> list[dict]:
    """Bloques del diff por fichero de código del después (no pruebas), con sus líneas en el después y en el antes.
    Bloques separados solo por líneas en blanco o comentarios se juntan (extraer una función: la llamada y la función
    nueva son un mismo cambio)."""
    import difflib
    from cobertura_diff import py_de
    from trampas import es_prueba
    fa, fb = py_de(antes), py_de(despues)
    r = []
    for rel in sorted(fb):
        if es_prueba(rel):
            continue
        lb = fb[rel].read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace").split("\n")
        la = (fa[rel].read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace").split("\n")
              if rel in fa else [])
        if la == lb:
            continue
        ops = [o for o in difflib.SequenceMatcher(None, la, lb, autojunk=False).get_opcodes()]
        grupos = []
        for k, (op, i1, i2, j1, j2) in enumerate(ops):
            if op == "equal":
                continue
            if grupos:
                pi1, pi2, pj1, pj2 = grupos[-1]
                entre = lb[pj2:j1]
                if all(not l.strip() or l.strip().startswith("#") for l in entre):
                    grupos[-1] = (pi1, i2, pj1, j2)
                    continue
            grupos.append((i1, i2, j1, j2))
        for i1, i2, j1, j2 in grupos:
            r.append({"fichero": rel, "antes": (i1, i2), "despues": (j1, j2), "texto_antes": la[i1:i2],
                      "texto_despues": lb[j1:j2], "nuevo": rel not in fa})
    return r


def probar_cambios(antes: Path, despues: Path, salida: Path, python: str, pruebas: str, red: Path | None,
                   plugin_dir: Path | None, tope_mutante: float, protegidas: dict, medidos: set,
                   maximo: int = 30) -> dict:
    """protegidas: {fichero: líneas del después con un mutante muerto o vivo}; medidos: ficheros cuya mutación se
    ejecutó (los que no, ya son SIN MEDIR)."""
    import shlex
    from cobertura_diff import py_de
    r = {"probados": 0, "no_protegidos": [], "protegidos": 0, "saltados": [], "sin_probar": []}
    candidatos = []
    for b in bloques_cambiados(antes, despues):
        rel, (j1, j2) = b["fichero"], b["despues"]
        donde = f"{rel}:{j1 + 1}-{max(j1 + 1, j2)}"
        if rel not in medidos:
            continue
        if any(l in protegidas.get(rel, ()) for l in range(j1 + 1, j2 + 1)):
            continue                                            # un mutante en el bloque: lo mide la mutación
        if _solo_imports_o_comentarios(b["texto_despues"]):
            r["saltados"].append(f"{donde} (solo imports, comentarios o líneas en blanco)")
            continue
        candidatos.append((b, donde))
    if not candidatos:
        return r
    env = entorno_aislado(salida / "_entorno_cambios")

    def orden_red():
        if red:
            return [sys.executable, str(Path(__file__).resolve().parent / "prueba_con_red.py"), "--red", str(red),
                    "--python", python] + (["--plugin-dir", str(plugin_dir)] if plugin_dir else []) + (
                ["--", *shlex.split(pruebas)] if pruebas else [])
        return [python, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "-p", "no:randomly", "-p", "corte_red",
                *shlex.split(pruebas or "")]

    tope = max(60, tope_mutante * 5)
    base = salida / "cambio_base"
    if base.exists():
        borrar_arbol(base)
    copiar_arbol(despues, base)
    p0 = ejecutar(orden_red(), cwd=base, env=env, tope=tope, registro=salida / "cambio_base.log")
    borrar_arbol(base)
    if p0["codigo"] != 0 or p0["agotado"]:
        r["sin_probar"] = [d for _b, d in candidatos]
        r["aviso"] = "el después sin tocar no pasa la red: los cambios sin mutante no se pueden probar"
        return r
    fb = py_de(despues)
    for k, (b, donde) in enumerate(candidatos):
        if k >= maximo:
            r["sin_probar"].append(f"{donde} (tope de {maximo} bloques)")
            continue
        rel, (j1, j2) = b["fichero"], b["despues"]
        lb = fb[rel].read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace").split("\n")
        revertido = lb[:j1] + b["texto_antes"] + lb[j2:]
        forma = "revertido al antes"
        if _Normalizar.texto("\n".join(revertido)) is None and not b["texto_antes"]:
            sangria = b["texto_despues"][0][:len(b["texto_despues"][0]) - len(b["texto_despues"][0].lstrip())]
            revertido = lb[:j1] + [sangria + "pass"] + lb[j2:]      # cambio estructural: lo nuevo, cambiado por pass
            forma = "lo añadido cambiado por pass"
        n_rev, n_des = _Normalizar.texto("\n".join(revertido)), _Normalizar.texto("\n".join(lb))
        if n_rev is None:
            r["sin_probar"].append(f"{donde} (revertido solo, el fichero no es Python válido)")
            continue
        if n_rev == n_des:
            r["saltados"].append(f"{donde} (solo docstrings o anotaciones de tipo)")
            continue
        copia = salida / f"cambio_{k}"
        if copia.exists():
            borrar_arbol(copia)
        copiar_arbol(despues, copia)
        (copia / rel).write_bytes("\n".join(revertido).encode("utf-8"))
        p = ejecutar(orden_red(), cwd=copia, env=env, tope=tope, registro=salida / f"cambio_{k}.log")
        borrar_arbol(copia)
        r["probados"] += 1
        texto = next((l.strip() for l in b["texto_despues"] if l.strip()), "(líneas quitadas)")[:120]
        if p["codigo"] == 0 and not p["agotado"]:
            r["no_protegidos"].append(f"{donde} «{texto}» ({forma}: la red no lo nota)")
        else:
            r["protegidos"] += 1
    return r


def ejecutar_todo(antes: Path, despues: Path, salida: Path, python: str, pruebas: str, tope: float,
                  tope_mutante: float, max_mutantes: int, todo: bool = False, equivalentes: dict | None = None,
                  red: Path | None = None, plugin_dir: Path | None = None) -> dict:
    if not _exe("cosmic-ray") or not _exe("cr-filter-lines"):
        return {"codigo": FALLO, "veredicto": "cosmic-ray no está instalado en el intérprete del verificador"}
    salida.mkdir(parents=True, exist_ok=True)
    cambiados, _ = diff_codigo(antes, despues)
    tramos, _ = tramos_arboles(antes, despues, EXCLUIR)
    res = {"fecha": ahora_iso(), "ficheros": [], "cambiados": cambiados}
    import shlex
    pruebas = shlex.join(validar_args_pytest(shlex.split(pruebas or "")))
    res["borrados"] = probar_borrados(antes, despues, salida, python, pruebas, red, plugin_dir, tope_mutante)
    cod_borrados = combinar(HALLAZGOS if res["borrados"]["no_protegidos"] else BIEN,
                           SIN_MEDIR if res["borrados"]["sin_probar"] else BIEN)
    if not cambiados:
        res.update(codigo=cod_borrados, veredicto="sin líneas cambiadas que mutar" + (
            f" · {len(res['borrados']['no_protegidos'])} BORRADOS NO PROTEGIDOS" if res["borrados"]["no_protegidos"]
            else ""))
        return res
    arbol = salida / "arbol_mutacion"
    if arbol.exists():
        shutil.rmtree(arbol)
    copiar_arbol(despues, arbol)
    fin = time.monotonic() + tope
    codigos = []
    for rel in cambiados:
        if time.monotonic() >= fin:
            res["ficheros"].append({"fichero": rel, "error": "SIN MEDIR: se agotó el tope total"})
            codigos.append(SIN_MEDIR)
            continue
        t = None if todo else (tramos.get(rel, {}).get("tramos") or [(1, 1000000)])
        r = mutar_fichero(arbol, rel, t, salida, python, pruebas, tope_mutante, max_mutantes, fin, equivalentes,
                          red, plugin_dir)
        res["ficheros"].append(r)
        if "error" in r:
            codigos.append(FALLO)
        elif "sin_medir" in r:
            codigos.append(SIN_MEDIR)
        else:
            codigos.append(HALLAZGOS if r["supervivientes"] else BIEN)
            if r.get("sin_ejecutar") or r.get("agotado") or r.get("recortado"):
                codigos.append(SIN_MEDIR)
    n_sup = sum(len(f.get("supervivientes", [])) for f in res["ficheros"])
    if any("sin_medir" in f for f in res["ficheros"]):
        res["codigo"] = combinar(*codigos, cod_borrados)
        ques = sorted({f.get("baseline", "?") for f in res["ficheros"] if "sin_medir" in f})
        res["veredicto"] = f"SIN MEDIR: sin mutar, el después ya no pasa la red ({'; '.join(ques)})"
        return res
    protegidas = {f["fichero"]: set(f.get("lineas_muertas", [])) | {s["linea"] for s in f.get("supervivientes", [])}
                  | {s["linea"] for s in f.get("equivalentes_declarados", [])} for f in res["ficheros"]}
    medidos = {f["fichero"] for f in res["ficheros"] if "error" not in f and "sin_medir" not in f}
    res["cambios"] = probar_cambios(antes, despues, salida, python, pruebas, red, plugin_dir, tope_mutante,
                                    protegidas, medidos)
    cod_cambios = combinar(HALLAZGOS if res["cambios"]["no_protegidos"] else BIEN,
                           SIN_MEDIR if res["cambios"]["sin_probar"] else BIEN)
    res["codigo"] = combinar(*codigos, cod_borrados, cod_cambios)
    res["veredicto"] = (f"{n_sup} mutantes sobreviven (NO PROTEGIDO)" if n_sup else "ningún superviviente") + (
        " · hay mutantes sin ejecutar" if SIN_MEDIR in codigos else "") + (" · hubo errores" if FALLO in codigos else "") + (
        f" · {len(res['borrados']['no_protegidos'])} BORRADOS NO PROTEGIDOS" if res["borrados"]["no_protegidos"] else "") + (
        f" · {len(res['cambios']['no_protegidos'])} CAMBIOS NO PROTEGIDOS (sin mutante muerto; revertidos, la red no "
        "lo nota)" if res["cambios"]["no_protegidos"] else "") + (
        f" · {len(res['cambios']['sin_probar'])} cambios sin mutante sin probar" if res["cambios"]["sin_probar"] else "")
    return res


def imprimir(r: dict) -> None:
    print(f"VEREDICTO: {r['veredicto']}")
    b = r.get("borrados") or {}
    if b.get("probados") or b.get("sin_probar"):
        print(f"  sentencias borradas probadas en el antes: {b['probados']} · la red nota su falta: {b['protegidos']}"
              f" · NO la nota: {len(b['no_protegidos'])} · sin probar (tope): {b['sin_probar']}")
        for x in b["no_protegidos"]:
            print(f"    BORRADO NO PROTEGIDO {x}")
    c = r.get("cambios") or {}
    if c.get("probados") or c.get("sin_probar") or c.get("saltados"):
        print(f"  bloques cambiados sin mutante muerto, revertidos uno a uno en el después: {c['probados']} · la red "
              f"lo nota: {c['protegidos']} · NO lo nota: {len(c['no_protegidos'])} · sin probar: {len(c['sin_probar'])}"
              f" · saltados: {len(c['saltados'])}" + (f" · {c['aviso']}" if c.get("aviso") else ""))
        for x in c["no_protegidos"]:
            print(f"    CAMBIO NO PROTEGIDO {x}")
        for x in c["sin_probar"]:
            print(f"    sin probar {x}")
        for x in c["saltados"]:
            print(f"    saltado {x}")
    for f in r.get("ficheros", []):
        if "error" in f:
            print(f"  {f['fichero']}: ERROR {f['error']}")
            continue
        if "sin_medir" in f:
            print(f"  {f['fichero']}: SIN MEDIR {f['sin_medir']}")
            continue
        print(f"  {f['fichero']} (líneas {', '.join(f['lineas'])}): {f.get('mutantes_en_lineas', 0)} mutantes · "
              f"muertos {f.get('muertos', 0)} · sobreviven {len(f.get('supervivientes', []))} · incompetentes "
              f"{f.get('incompetentes', 0)} · sin ejecutar {f.get('sin_ejecutar', 0)}"
              + (f" · {f['nota']}" if f.get("nota") else "") + (f" · {f['recortado']}" if f.get("recortado") else ""))
        for s in f.get("supervivientes", []):
            print(f"    NO PROTEGIDO línea {s['linea']} ({s['operador']}): {s['cambio'].strip()[:160]!r}")
        for s in f.get("equivalentes_declarados", []):
            print(f"    equivalente DECLARADO (no medido) línea {s['linea']} ({s['operador']}): {s['motivo']}")


def _autoprueba():
    tmp = carpeta_temporal("mutacion")
    codigo = "def f(x):\n    if x > 0:\n        return 1\n    return 0\n"
    fuerte = "from m import f\n\ndef test_f():\n    assert f(1) == 1\n    assert f(0) == 0\n    assert f(-1) == 0\n"
    debil = "from m import f\n\ndef test_f():\n    assert f(5) in (0, 1)\n"

    def caso(nombre, pruebas):
        a, b = tmp / nombre / "a", tmp / nombre / "b"
        for d, c in ((a, codigo.replace("x > 0", "0 < x")), (b, codigo)):
            d.mkdir(parents=True)
            (d / "m.py").write_text(c, encoding="utf-8")
            (d / "test_m.py").write_text(pruebas, encoding="utf-8")
        return ejecutar_todo(a, b, tmp / nombre / "salida", sys.executable, "", 900, 60, 50)

    casos = [("pruebas fuertes: ningún superviviente en la línea cambiada (0)",
              lambda: caso("fuerte", fuerte)["codigo"] == BIEN),
             ("pruebas débiles: sobreviven mutantes (1)", lambda: caso("debil", debil)["codigo"] == HALLAZGOS)]

    def borrado(nombre, quitar):
        a, b = tmp / nombre / "a", tmp / nombre / "b"
        base = "REG = []\n\n\ndef g(x):\n    REG.append(x)\n    x = x + 1\n    return x\n"
        for d, c in ((a, base), (b, base.replace(quitar, ""))):
            d.mkdir(parents=True)
            (d / "m.py").write_text(c, encoding="utf-8")
            (d / "test_m.py").write_text("from m import g\n\ndef test_g():\n    assert g(1) == 2\n", encoding="utf-8")
        return ejecutar_todo(a, b, tmp / nombre / "salida", sys.executable, "", 900, 60, 50)["borrados"]
    casos += [("borrar una sentencia cuyo efecto nadie mira → BORRADO NO PROTEGIDO (caso R5)",
               lambda: len(borrado("efecto", "    REG.append(x)\n")["no_protegidos"]) == 1),
              ("borrar una sentencia que cambia el resultado → la red lo nota (protegido)",
               lambda: borrado("resultado", "    x = x + 1\n") == {"probados": 1, "no_protegidos": [], "protegidos": 1,
                                                                   "sin_probar": 0})]

    def cambio(nombre, a_txt, b_txt, extra=None):
        a, b = tmp / nombre / "a", tmp / nombre / "b"
        for d, c in ((a, a_txt), (b, b_txt)):
            d.mkdir(parents=True)
            (d / "m.py").write_text(c, encoding="utf-8")
            (d / "test_m.py").write_text("from m import f\n\ndef test_f():\n    assert f(1, 2) == 3\n", encoding="utf-8")
            for rel, txt in (extra or {}).items():
                if d == b:
                    (d / rel).write_text(txt, encoding="utf-8")
        return ejecutar_todo(a, b, tmp / nombre / "salida", sys.executable, "", 900, 60, 50)

    base_f = "def f(x, y=0):\n    return x + y\n"
    casos += [("valor por defecto sin literal (len('x')) que nadie mira → CAMBIO NO PROTEGIDO (caso D5b)",
               lambda: len(cambio("defecto", base_f, base_f.replace("y=0", 'y=len("x")'))["cambios"]["no_protegidos"])
               == 1),
              ("__init__.py nuevo con efecto al importar → CAMBIO NO PROTEGIDO (caso D4)",
               lambda: len(cambio("init", base_f, base_f, {"__init__.py": 'import os\n\nos.environ.setdefault("X", '
                                                                          '"1")\n'})["cambios"]["no_protegidos"]) == 1),
              ("solo anotaciones de tipo → se salta, no se prueba",
               lambda: (lambda c: c["probados"] == 0 and len(c["saltados"]) == 1)(cambio(
                   "anotaciones", base_f + "\n\ndef g(x):\n    return x\n",
                   base_f + "\n\ndef g(x: int) -> int:\n    return x\n")["cambios"]))]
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

    import shlex
    validar_args_pytest(shlex.split(op("--pruebas", "") or ""))
    if not (op("--antes") and op("--despues") and op("--salida")):
        print(__doc__)
        return USO
    r = ejecutar_todo(Path(op("--antes")).resolve(), Path(op("--despues")).resolve(), Path(op("--salida")).resolve(),
                      op("--python", sys.executable), op("--pruebas", ""), float(op("--tope", "3600")),
                      float(op("--tope-mutante", "60")), int(op("--max-mutantes", "200")), "--todo-el-fichero" in argv,
                      leer_equivalentes(op("--equivalentes")),
                      Path(op("--red")).resolve() if op("--red") else None,
                      Path(op("--plugin-dir")).resolve() if op("--plugin-dir") else None)
    imprimir(r)
    escribir_json(Path(op("--salida")) / "mutacion.json", r)
    return r["codigo"]


if __name__ == "__main__":
    preparar_consola()
    sys.exit(main(sys.argv[1:]))
