"""Valida la declaración del corrector, `seguridad/arreglos.json` (fase 2, S3; contrato 7), contra lo que de verdad
cambió.

  python declaracion.py --copia <copia git> --base <commit> --seguridad <seg> --salida <resultados>/declaracion.json
                        [--despues <commit> | arbol] [--arreglos <a.json>] [--decisiones <d.json>]
                        [--comparacion <comparacion de caracterizar.py>] [--tres-pasos <tres_pasos.json>]
                        [--instantaneas-antes <dir> --instantaneas-despues <dir>]
  python declaracion.py --hunks --copia <copia> --base <commit> [--seguridad <seg>]
  python declaracion.py --autoprueba

--hunks: los hunks de hoy (git diff -U0 base..árbol), con fichero y líneas del después, para escribir la declaración.

Qué comprueba (cada problema, con su tipo y el hallazgo):
  - forma: versión 1; cada entrada con `hallazgo` y `estado` (arreglado, pendiente_de_la_persona o no_arreglado);
    `intentos` como mucho 3; un pendiente con `motivo_tipo` (ajuste_s6, prueba_existente, cambio_visible,
    tres_intentos o dependencia), `motivo` y la `pregunta` para la persona; un no_arreglado con su `motivo`;
  - aceptados: cada entrada es de un hallazgo que la persona eligió (`decisiones.json` → elegidos) y cada elegido
    tiene su entrada, sin repetir;
  - hunks: cada hunk cambiado (fuera de la carpeta de seguridad) cae en las líneas declaradas de UN arreglado; un
    hunk sin hallazgo, uno compartido por dos hallazgos, unas líneas declaradas que no cambiaron, un pendiente o un
    no arreglado con cambios aplicados y un fichero binario son problemas;
  - un arreglado lleva su prueba de ataque (la de ataques.json para ese hallazgo, válida);
  - §6: los ajustes que pide el hallazgo por lo que es (límites, CORS, hosts, cookie Secure, HSTS, CSP) y los que
    aparecen en sus hunks (SESSION_COOKIE_SECURE, ALLOWED_HOSTS, SECRET_KEY nueva…) van en `ajustes_s6` con una
    confirmación de la persona (decisiones.json → confirmaciones: tipo ajuste_s6, el mismo hallazgo y ajuste,
    respuesta «si»);
  - lo visible: un arreglado con `cambio_visible` y cualquier celda declarada que deja fuera a un rol al que la ficha
    da la ruta necesitan una confirmación de tipo cambio_visible;
  - la matriz y la caracterización (--comparacion): cada cambio está declarado en `cambios_esperados` de un
    arreglado; las instantáneas que cambian (--instantaneas-*), también;
  - --tres-pasos: un arreglado cuyos tres pasos no salieron «comprobado».

Códigos: 0 la declaración cuadra con lo cambiado · 1 problemas · 2 uso · 3 algo sin medir (sin --comparacion, la
comparación con celdas sin medir, git que falla) · 4 fallo.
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
import urllib.parse
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import comun_corrector as cc  # noqa: E402

VERSION = "0.2.0-s4"
ESTADOS = ("arreglado", "pendiente_de_la_persona", "no_arreglado")
MOTIVOS = ("ajuste_s6", "prueba_existente", "cambio_visible", "tres_intentos", "dependencia")
FICHEROS_HALLAZGOS = ["en_marcha.json", "hallazgos_todos.json", "lectura.json"]
SIN = {x.strip() for x in os.environ.get("DECLARACION_SIN", "").split(",") if x.strip()}
RE_TEXTO_CAMBIO = re.compile(r"^\s*([A-Z*]+)\s+(\S+)\s*·\s*(\S+)(?:\s+\S+)?\s*:\s*(\S+)\s*→\s*(\S+)\s*$")


def leer_hallazgos(seg: Path) -> dict:
    out = {}
    for n in FICHEROS_HALLAZGOS:
        p = seg / n
        try:
            d = cc.leer_json(p)
        except (OSError, ValueError):
            continue
        for h in (d.get("hallazgos") or []) if isinstance(d, dict) else []:
            if isinstance(h, dict) and h.get("id"):
                out.setdefault(h["id"], h)
    return out


# ----------------------------------------------------------------------------------------------------------------
# Rutas de la ficha (la misma sintaxis que el contrato 8)
# ----------------------------------------------------------------------------------------------------------------
def _rx_ruta(p: str):
    if p == "*":
        return re.compile(r".*")
    partes = re.split(r"(\{[^{}]+\}|\*$)", p)
    rx = "".join("[^/]+" if x.startswith("{") else ".*" if x == "*" else re.escape(x) for x in partes if x)
    return re.compile("^" + rx + "$")


def casa_ruta(patron: str, ruta: str) -> bool:
    return bool(_rx_ruta(patron or "*").match(ruta)) or (patron or "*") == ruta


def permitido(ficha: dict, metodo: str, ruta: str, rol: str) -> bool:
    def m(e):
        return (e.get("metodo", "*") in ("*", metodo)) and casa_ruta(e.get("ruta", ""), ruta)
    if any(m(e) for e in ficha.get("rutas_publicas") or []):
        return True
    cand = [e for e in ficha.get("acceso_esperado") or [] if m(e)]
    return any(rol in (e.get("roles") or []) for e in cand)


def _valor_casa(esperado, real) -> bool:
    if esperado is None or esperado == "*":
        return True
    if isinstance(esperado, str) and re.fullmatch(r"[1-5]xx", esperado.lower()) and isinstance(real, int):
        return str(real)[0] == esperado[0]
    if isinstance(esperado, str) and esperado.lower() == "no2xx" and isinstance(real, int):
        return not (200 <= real < 300)
    if isinstance(esperado, str) and isinstance(real, str):
        return esperado.strip().lower() == real.strip().lower()
    if isinstance(esperado, str) and isinstance(real, int) and esperado.isdigit():
        return int(esperado) == real
    return esperado == real


def normalizar_declarado(d) -> dict | None:
    """Una entrada de cambios_esperados: el objeto o el texto «METODO ruta · rol: antes → despues»."""
    if isinstance(d, str):
        m = RE_TEXTO_CAMBIO.match(d)
        if not m:
            return None
        antes, despues = m.group(4), m.group(5)
        conv = lambda x: int(x) if x.isdigit() else x  # noqa: E731
        return {"tipo": "matriz", "metodo": m.group(1), "ruta": m.group(2), "rol": m.group(3), "campo": "codigo",
                "antes": conv(antes), "despues": conv(despues)}
    return d if isinstance(d, dict) else None


def casa_cambio(dec: dict, c: dict) -> bool:
    if (dec.get("tipo") or "matriz") != c.get("tipo"):
        return False
    if (dec.get("metodo") or "*") not in ("*", c.get("metodo")):
        return False
    if not casa_ruta(dec.get("ruta") or "*", c.get("ruta") or ""):
        return False
    if (dec.get("rol") or "*") not in ("*", c.get("rol")):
        return False
    que = dec.get("campo") or dec.get("nombre")
    if que and que != "*" and str(que).lower() != str(c.get("campo") or c.get("nombre") or "").lower():
        return False
    if str(que or "").lower() == "redireccion" and "redireccion_ruta" not in SIN:
        # caracterizar.py graba solo la ruta de Location (sin la consulta): lo declarado se compara igual
        ruta = lambda v: (urllib.parse.urlsplit(v).path or "/") if isinstance(v, str) and v not in ("*",) else v  # noqa: E731
        return _valor_casa(ruta(dec.get("antes", "*")), c.get("antes")) and \
            _valor_casa(ruta(dec.get("despues", "*")), c.get("despues"))
    return _valor_casa(dec.get("antes", "*"), c.get("antes")) and _valor_casa(dec.get("despues", "*"), c.get("despues"))


# ----------------------------------------------------------------------------------------------------------------
def validar(a) -> dict:
    seg = Path(a.seguridad).resolve()
    copia = Path(a.copia).resolve()
    problemas, avisos, sin_medir = [], [], []

    def mal(tipo, texto, hallazgo=None, **extra):
        problemas.append({"tipo": tipo, "hallazgo": hallazgo, "detalle": texto, **extra})

    try:
        arreglos = cc.leer_json(a.arreglos or seg / "arreglos.json")
    except (OSError, ValueError) as e:
        return {"codigo": 3, "problemas": [], "sin_medir": [f"arreglos.json ilegible: {e}"], "avisos": []}
    try:
        decisiones = cc.leer_json(a.decisiones or seg / "decisiones.json")
    except (OSError, ValueError) as e:
        decisiones = None
        sin_medir.append(f"decisiones.json ilegible o ausente ({e}): no se sabe qué eligió la persona")
    try:
        ficha = cc.leer_json(seg / "proyecto.json")
    except (OSError, ValueError):
        ficha = {}
    try:
        ataques = cc.leer_json(seg / "ataques" / "ataques.json")
    except (OSError, ValueError):
        ataques = {"pruebas": []}
    pruebas = {p.get("hallazgo"): p for p in ataques.get("pruebas", []) if isinstance(p, dict)}
    hallazgos = leer_hallazgos(seg)
    f_sp = seg / "ataques" / "sin_prueba.json"
    sin_prueba = {}
    if f_sp.exists():
        try:
            d_sp = cc.leer_json(f_sp)
            lista = d_sp.get("entradas") if isinstance(d_sp, dict) else d_sp
            sin_prueba = {e["id"]: e for e in lista or [] if isinstance(e, dict) and e.get("id")}
        except (OSError, ValueError) as e:
            sin_medir.append(f"sin_prueba.json ilegible: {e}")
    if arreglos.get("version") != 1 or not isinstance(arreglos.get("arreglos"), list):
        mal("forma", "arreglos.json: «version»: 1 y una lista «arreglos»")
        return {"codigo": 1, "problemas": problemas, "sin_medir": sin_medir, "avisos": avisos}
    lista = [x for x in arreglos["arreglos"] if isinstance(x, dict)]
    if len(lista) != len(arreglos["arreglos"]):
        mal("forma", "cada entrada de «arreglos» es un objeto")
    confirmaciones = [c for c in ((decisiones or {}).get("confirmaciones") or []) if isinstance(c, dict)]

    def confirmado(hid, tipo, **campos):
        for c in confirmaciones:
            if "confirmacion_forma" in SIN:      # la lectura estricta de S3, para que la autoprueba vea que pesa
                if c.get("hallazgo") == hid and c.get("tipo") == tipo and str(c.get("respuesta", "")).lower() == "si"                         and all(str(c.get(k, "")).lower() == str(v).lower() for k, v in campos.items()):
                    return c
            elif cc.confirmacion_casa(c, hid, tipo, **campos):
                return c
        return None

    # forma y aceptados
    vistos = {}
    for x in lista:
        hid = x.get("hallazgo")
        if not isinstance(hid, str) or not hid:
            mal("forma", f"entrada sin «hallazgo»: {json.dumps(x, ensure_ascii=False)[:120]}")
            continue
        vistos[hid] = vistos.get(hid, 0) + 1
        est = x.get("estado")
        if est not in ESTADOS:
            mal("forma", f"estado {est!r}: tiene que ser {', '.join(ESTADOS)}", hid)
        n = x.get("intentos", 1)
        if not isinstance(n, int) or n < 0:
            mal("forma", f"«intentos» tiene que ser un entero: {n!r}", hid)
        elif n > 3:
            mal("tres_intentos", f"{n} intentos: tras 3 intentos fallidos se para y se pregunta", hid)
        if est == "pendiente_de_la_persona":
            if x.get("motivo_tipo") not in MOTIVOS:
                mal("forma", f"un pendiente lleva «motivo_tipo» ({', '.join(MOTIVOS)}): {x.get('motivo_tipo')!r}", hid)
            if not str(x.get("pregunta") or "").strip():
                mal("forma", "un pendiente lleva la «pregunta» concreta para la persona", hid)
            if x.get("motivo_tipo") == "prueba_existente" and not [
                    q for q in x.get("pruebas_que_fallan") or [] if isinstance(q, str) and q.strip()]:
                mal("forma", "un pendiente por una prueba existente nombra esa prueba en «pruebas_que_fallan»", hid)
        if est in ("pendiente_de_la_persona", "no_arreglado") and not str(x.get("motivo") or "").strip():
            mal("forma", f"un {est} lleva su «motivo»", hid)
    for hid, k in vistos.items():
        if k > 1:
            mal("forma", f"{k} entradas para el mismo hallazgo", hid)
    if decisiones is not None:
        elegidos = [str(e) for e in decisiones.get("elegidos") or []]
        for hid in vistos:
            if hid not in elegidos:
                mal("no_elegido", "arreglo de un hallazgo que la persona no eligió", hid)
        for hid in elegidos:
            if hid not in vistos:
                mal("sin_declarar", "hallazgo elegido sin entrada en arreglos.json (ni arreglado ni pendiente)", hid)

    # hunks
    try:
        repo = cc.raiz_repo(copia)
        base = cc.rev(repo, a.base)
        despues = cc.despues_de(repo, a.despues)
        try:
            seg_rel = seg.relative_to(repo).as_posix()
        except ValueError:
            seg_rel = None
        todos = [h for h in cc.hunks(repo, base, despues)
                 if not (seg_rel and (h["fichero"] == seg_rel or h["fichero"].startswith(seg_rel + "/")))]
    except cc.ErrorGit as e:
        sin_medir.append(f"git: {e}")
        todos, repo = [], None
    dueños = {i: [] for i in range(len(todos))}
    for x in lista:
        hid, est = x.get("hallazgo"), x.get("estado")
        declarados = cc.declarados(x)
        if any(not isinstance(d, dict) or "fichero" not in d or "desde" not in d for d in x.get("hunks") or []):
            mal("forma", "cada hunk declarado lleva «fichero», «desde» y «hasta» (líneas del después)", hid)
        for d in declarados:
            casan = [i for i, h in enumerate(todos) if cc.casa(h, d)]
            if not casan and "hunks" not in SIN:
                mal("declarado_sin_cambio", f"{d.get('fichero')}:{d.get('desde')}-{d.get('hasta')} no cambió", hid)
            for i in casan:
                if hid not in dueños[i]:
                    dueños[i].append(hid)
        if est in ("pendiente_de_la_persona", "no_arreglado") and declarados and any(
                cc.casa(h, d) for h in todos for d in declarados):
            mal("cambio_sin_arreglo", f"{est} con cambios aplicados: lo que no se arregla se deja como estaba", hid)
        if est == "arreglado":
            if not declarados:
                mal("forma", "un arreglado declara sus hunks (fichero, desde, hasta)", hid)
            sp = sin_prueba.get(hid) or {}
            dem = x.get("demostracion") or ("escaner" if sp.get("demostracion") == "escaner" else "tres_pasos")
            h_ = hallazgos.get(hid) or {}
            if dem == "escaner" and "sin_prueba" not in SIN:
                if f_sp.exists() and sp.get("demostracion") != "escaner":
                    mal("demostracion_sin_red", "«demostracion: escaner» sin su entrada en sin_prueba.json: decidir que no "
                        "lleva prueba de ataque es de la red, no del corrector", hid)
                elif not f_sp.exists():
                    avisos.append(f"{hid}: «escaner» sin sin_prueba.json de la red")
            if dem == "tres_pasos" and sp.get("demostracion") == "pendiente_s6" and not pruebas.get(hid):
                mal("sin_prueba", "la red lo dejó sin prueba por estar pendiente del §6 (sin_prueba.json); para darlo por "
                    "arreglado hace falta la prueba de ataque", hid)
                dem = "-"
            if dem == "escaner":
                # campo opcional (S3): lo que el camino de producción no puede enseñar (una dependencia, una
                # configuración que el adaptador fija) se demuestra volviendo a pasar el escáner que lo encontró
                if h_.get("herramienta") in (None, "en_marcha", "lectura"):
                    mal("demostracion", "«demostracion: escaner» solo vale para un hallazgo de un escáner (no de en "
                        "marcha ni de la lectura): ese se demuestra con su prueba de ataque", hid)
                else:
                    avisos.append(f"{hid}: sin tres pasos; se demuestra volviendo a pasar {h_.get('herramienta')} "
                                  "(verificador, S4)")
            elif dem == "-":
                pass
            elif dem != "tres_pasos":
                mal("forma", f"demostracion {dem!r}: tres_pasos (por defecto) o escaner", hid)
            else:
                p = pruebas.get(hid)
                if not p:
                    mal("sin_prueba", "un arreglado lleva su prueba de ataque (ataques.json)", hid)
                elif p.get("valida") is not True:
                    mal("sin_prueba", "su prueba de ataque no se dio por válida en la base", hid)
    if "hunks" not in SIN:
        estado_de = {x.get("hallazgo"): x.get("estado") for x in lista}
        for i, h in enumerate(todos):
            lin = cc.tramo(h)
            donde = f"{h['fichero']}:{lin[0]}-{lin[1]}"
            if h["binario"]:
                mal("binario", f"{h['fichero']}: un fichero binario cambiado no se declara por líneas")
            elif not dueños[i]:
                mal("hunk_sin_hallazgo", f"{donde} cambió y no responde a ningún hallazgo declarado",
                    contenido=(h["mas"] or h["menos"] or [""])[0][:120])
            elif len([d for d in dueños[i] if estado_de.get(d) == "arreglado"]) > 1:
                # dos hallazgos con la misma causa (dos rutas sin CSRF por falta de la protección global) comparten
                # el arreglo: al revertirlo vuelven a fallar los dos, así que los tres pasos de cada uno valen
                avisos.append(f"hunk compartido: {donde} lo declaran {dueños[i]} (¿la misma causa?)")

    # §6 y lo visible
    for x in lista:
        hid = x.get("hallazgo")
        if x.get("estado") != "arreglado":
            continue
        declarados = cc.declarados(x)
        mios = [h for h in todos if any(cc.casa(h, d) for d in declarados)]
        pedidos = set(cc.s6_del_hallazgo(hallazgos.get(hid, {"id": hid}))) if "s6" not in SIN else set()
        en_hunks = {s["ajuste"]: s for s in cc.ajustes_s6(mios)} if "s6" not in SIN else {}
        decl = {cc.ajuste_canonico(s.get("ajuste")): s for s in x.get("ajustes_s6") or [] if isinstance(s, dict)}
        for aj in sorted(pedidos | set(en_hunks)):
            donde = en_hunks.get(aj)
            texto = f" ({donde['fichero']}:{donde['linea']}: {donde['texto']})" if donde else " (lo pide el hallazgo)"
            if aj not in decl:
                mal("s6_sin_declarar", f"ajuste del §6 «{aj}» sin declarar en ajustes_s6{texto}", hid)
            elif not confirmado(hid, "ajuste_s6", ajuste=aj):
                mal("s6_sin_confirmar", f"ajuste del §6 «{aj}» sin la confirmación de la persona en decisiones.json"
                    f"{texto}", hid)
        visible = bool(x.get("cambio_visible"))
        visible_por = "declarado" if visible else None
        if ficha and "visible" not in SIN:
            for dec in (x.get("cambios_esperados") or {}).get("matriz", []) or []:
                d = normalizar_declarado(dec)
                if d and d.get("rol") not in (None, "*") and d.get("ruta") and d.get("ruta") != "*" and \
                        permitido(ficha, (d.get("metodo") or "GET").upper(), d["ruta"], d["rol"]) and \
                        _valor_casa("2xx", d.get("antes")) and not _valor_casa("2xx", d.get("despues", 200)):
                    visible, visible_por = True, "matriz"
                    avisos.append(f"{hid}: deja fuera a {d['rol']} en {d.get('metodo')} {d['ruta']}, que la ficha le da")
        if visible and not confirmado(hid, "cambio_visible"):
            mal("visible_sin_confirmar", "el arreglo cambia algo que se ve (o deja fuera a un rol con permiso): necesita "
                "la confirmación de la persona (tipo cambio_visible)", hid, por=visible_por)

    # matriz y caracterización
    esperados = []
    for x in lista:
        if x.get("estado") != "arreglado":
            continue
        ce = x.get("cambios_esperados") or {}
        for clave in ("matriz", "caracterizacion"):
            for dec in ce.get(clave) or []:
                d = normalizar_declarado(dec)
                if d is None:
                    mal("forma", f"cambio esperado que no se entiende: {dec!r}", x.get("hallazgo"))
                else:
                    esperados.append((x.get("hallazgo"), d))
    if a.comparacion:
        try:
            cmp_ = cc.leer_json(a.comparacion)
        except (OSError, ValueError) as e:
            cmp_ = None
            sin_medir.append(f"comparación ilegible: {e}")
        if cmp_ is not None:
            for s in cmp_.get("sin_medir") or []:
                sin_medir.append(f"caracterización: {s.get('metodo')} {s.get('ruta')} · {s.get('rol')}: {s.get('motivo')}")
            usados = set()
            for c in cmp_.get("cambios") or []:
                quien = [i for i, (_, d) in enumerate(esperados) if casa_cambio(d, c)]
                usados.update(quien)
                if not quien and "cambios" not in SIN:
                    que = c.get("campo") or c.get("nombre")
                    mal("cambio_no_declarado", f"{c['tipo']} {c['metodo']} {c['ruta']} · {c['rol']} · {que}: "
                        f"{c.get('antes')!r} → {c.get('despues')!r}", None, cambio=c)
            for i, (hid, d) in enumerate(esperados):
                if i not in usados:
                    avisos.append(f"{hid}: declarado y no visto en la caracterización: {json.dumps(d, ensure_ascii=False)}")
    else:
        sin_medir.append("sin --comparacion: la matriz y la caracterización del después no se compararon con lo "
                         "declarado")
    # instantáneas
    if a.instantaneas_antes and a.instantaneas_despues:
        da, db = Path(a.instantaneas_antes), Path(a.instantaneas_despues)
        fa = {p.name: p for p in da.glob("*.json") if p.name != "indice.json"}
        fb = {p.name: p for p in db.glob("*.json") if p.name != "indice.json"}
        declaradas = {Path(str(n)).name for x in lista if x.get("estado") == "arreglado"
                      for n in (x.get("cambios_esperados") or {}).get("instantaneas") or []}
        for n in sorted(set(fa) | set(fb)):
            if n not in fa or n not in fb:
                cambio = "aparece" if n not in fa else "desaparece"
            else:
                try:
                    cambio = None if cc.leer_json(fa[n]) == cc.leer_json(fb[n]) else "cambia"
                except (OSError, ValueError):
                    cambio = "ilegible"
            if cambio and n not in declaradas:
                mal("instantanea_no_declarada", f"la instantánea {n} {cambio} y no está declarada")
    # tres pasos
    if a.tres_pasos:
        try:
            tp = {f["hallazgo"]: f for f in cc.leer_json(a.tres_pasos).get("hallazgos", [])}
            for x in lista:
                esperado = "escaner" if (x.get("demostracion") == "escaner" or (
                    not x.get("demostracion") and (sin_prueba.get(x.get("hallazgo")) or {}).get("demostracion") ==
                    "escaner")) else "comprobado"
                if x.get("estado") == "arreglado" and tp.get(x.get("hallazgo"), {}).get("resultado") != esperado:
                    mal("tres_pasos", "dice «arreglado» y sus tres pasos no salieron «comprobado»: "
                        f"{tp.get(x.get('hallazgo'), {}).get('motivo', 'sin resultado')[:200]}", x.get("hallazgo"))
        except (OSError, ValueError) as e:
            sin_medir.append(f"tres_pasos.json ilegible: {e}")
    codigo = 3 if sin_medir else (1 if problemas else 0)
    return {"version": 1, "herramienta": f"declaracion.py {VERSION}", "problemas": problemas, "sin_medir": sin_medir,
            "avisos": avisos, "hunks": len(todos), "codigo": codigo}


def listar_hunks(a) -> int:
    repo = cc.raiz_repo(a.copia)
    base = cc.rev(repo, a.base)
    despues = cc.despues_de(repo, a.despues)
    seg_rel = None
    if a.seguridad:
        try:
            seg_rel = Path(a.seguridad).resolve().relative_to(repo).as_posix()
        except ValueError:
            pass
    for h in cc.hunks(repo, base, despues):
        if seg_rel and (h["fichero"] == seg_rel or h["fichero"].startswith(seg_rel + "/")):
            continue
        d0, d1 = cc.tramo(h)
        primera = (h["mas"] or h["menos"] or [""])[0].strip()[:90]
        print(json.dumps({"fichero": h["fichero"], "desde": d0, "hasta": d1}, ensure_ascii=False) +
              f"   # {h['estado']} -{h['viejo_n']} +{h['nuevo_n']}: {primera}")
    return 0


# ----------------------------------------------------------------------------------------------------------------
def autoprueba() -> int:
    bien, mal = [], []

    def ver(nombre, cond, detalle=""):
        (bien if cond else mal).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {str(detalle)[-1500:]}"), flush=True)

    raiz = Path(tempfile.mkdtemp(prefix="autoprueba_declaracion_"))
    try:
        d = raiz / "copia"
        (d / "seguridad" / "ataques").mkdir(parents=True)
        ajustes = 'import os\nSECRET_KEY = os.environ.get("APP_SECRET", "reserva-de-desarrollo")\nDEBUG = False\n'
        vistas = "def nota(nid, uid):\n    fila = buscar(nid)\n    if fila is None:\n        return 404\n    return fila\n"
        (d / "ajustes.py").write_bytes(ajustes.encode())
        (d / "vistas.py").write_bytes(vistas.encode())
        (d / "seguridad" / "proyecto.json").write_text(json.dumps({
            "version": 1, "roles": ["anonimo", "usuario", "admin"], "rutas_publicas": [{"metodo": "GET", "ruta": "/"}],
            "acceso_esperado": [{"metodo": "*", "ruta": "/notas/*", "roles": ["usuario", "admin"]}]}), encoding="utf-8")
        hallazgos = [{"id": "idor_lectura:GET:/notas/{nid}:usuario", "categoria": "idor_lectura"},
                     {"id": "cookies:GET:/:anonimo:session:Secure", "categoria": "cookies", "detalle": "session:Secure"},
                     {"id": "lectura/secreto-con-valor-de-reserva:ajustes.py:2", "categoria": "F3",
                      "herramienta": "lectura"},
                     {"id": "B105:ajustes.py:2", "categoria": "C5", "herramienta": "bandit"}]
        (d / "seguridad" / "hallazgos_todos.json").write_text(json.dumps({"hallazgos": hallazgos}), encoding="utf-8")
        (d / "seguridad" / "ataques" / "ataques.json").write_text(json.dumps({"pruebas": [
            {"hallazgo": h["id"], "fichero": f"test_ataque_{i}.py", "valida": True} for i, h in enumerate(hallazgos)]}),
            encoding="utf-8")
        cc.git(d, "init", "-q")
        cc.git(d, "add", "-A")
        cc.git(d, "commit", "-q", "-m", "base", extra_env={"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.test",
                                                         "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.test"})
        base = cc.rev(d, "HEAD")
        H_IDOR, H_COOKIE, H_SECRETO = (h["id"] for h in hallazgos[:3])
        cmp_vacia = raiz / "cmp_vacia.json"
        cc.escribir_json(cmp_vacia, {"cambios": [], "sin_medir": []})
        cmp_idor = raiz / "cmp_idor.json"
        cc.escribir_json(cmp_idor, {"cambios": [{"tipo": "matriz", "metodo": "GET", "ruta": "/notas/{nid}", "rol": "anonimo",
                                                 "campo": "codigo", "antes": 200, "despues": 302}], "sin_medir": []})

        def lanzar(vistas_txt, ajustes_txt, arreglos, decisiones, comparacion=cmp_idor, sin="", extra=()):
            (d / "vistas.py").write_bytes(vistas_txt.encode())
            (d / "ajustes.py").write_bytes(ajustes_txt.encode())
            cc.escribir_json(d / "seguridad" / "arreglos.json", {"version": 1, "arreglos": arreglos})
            cc.escribir_json(d / "seguridad" / "decisiones.json", decisiones)
            salida = raiz / "res" / "decl.json"
            salida.unlink(missing_ok=True)
            orden = [sys.executable, str(Path(__file__).resolve()), "--copia", str(d), "--base", base, "--seguridad",
                     str(d / "seguridad"), "--salida", str(salida), *extra]
            if comparacion:
                orden += ["--comparacion", str(comparacion)]
            r = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                               env=dict(os.environ, DECLARACION_SIN=sin, PYTHONDONTWRITEBYTECODE="1"))
            doc = cc.leer_json(salida) if salida.exists() else {"salida": (r.stdout + r.stderr)[-1500:]}
            return r.returncode, {p["tipo"] for p in doc.get("problemas", [])}, doc, r.stdout + r.stderr

        v_ok = vistas.replace("    if fila is None:\n", "    if fila is None or fila.dueno != uid:\n")
        a_idor = {"hallazgo": H_IDOR, "estado": "arreglado", "intentos": 1, "prueba_ataque": "test_ataque_0.py",
                  "hunks": [{"fichero": "vistas.py", "desde": 3, "hasta": 3}],
                  "cambios_esperados": {"matriz": ["GET /notas/{nid} · anonimo: 200 → 302"]}}
        dec = {"version": 1, "elegidos": [H_IDOR], "confirmaciones": []}
        c, tipos, doc, s = lanzar(v_ok, ajustes, [a_idor], dec)
        ver("una declaración que cuadra (hunk, prueba, celda en texto del contrato 7): código 0", c == 0, doc)
        c, tipos, doc, s = lanzar(v_ok + "\n\ndef extra():\n    return 1\n", ajustes, [a_idor], dec)
        ver("un hunk sin hallazgo: problema", "hunk_sin_hallazgo" in tipos and c == 1, doc)
        c2, tipos2, _, _ = lanzar(v_ok + "\n\ndef extra():\n    return 1\n", ajustes, [a_idor], dec, sin="hunks")
        ver("rompe la parte «hunks»: sin ella, el hunk sin hallazgo pasa (el caso cae)", "hunk_sin_hallazgo" not in tipos2)
        c, tipos, doc, s = lanzar(v_ok, ajustes, [dict(a_idor, hunks=[{"fichero": "vistas.py", "desde": 1, "hasta": 1}])],
                                  dec)
        ver("unas líneas declaradas que no cambiaron, y el hunk de verdad sin dueño: problemas",
            {"declarado_sin_cambio", "hunk_sin_hallazgo"} <= tipos, doc)
        a_otro = dict(a_idor, hallazgo=H_SECRETO, prueba_ataque="test_ataque_2.py", cambios_esperados={})
        c, tipos, doc, s = lanzar(v_ok, ajustes, [a_idor, a_otro], dict(dec, elegidos=[H_IDOR, H_SECRETO]))
        ver("un hunk que declaran dos hallazgos (la misma causa): aviso, no problema",
            not tipos and any("hunk compartido" in x for x in doc.get("avisos", [])), doc)
        a_esc = {"hallazgo": H_SECRETO, "estado": "arreglado", "demostracion": "escaner",
                 "hunks": [{"fichero": "ajustes.py", "desde": 2, "hasta": 2}]}
        lectura_sec = ajustes.replace('os.environ.get("APP_SECRET", "reserva-de-desarrollo")', 'os.environ["APP_SECRET"]')
        c, tipos, doc, _ = lanzar(vistas, lectura_sec, [a_esc], dict(dec, elegidos=[H_SECRETO]), comparacion=cmp_vacia)
        ver("demostracion «escaner» en un hallazgo de la lectura: problema (se demuestra con su prueba de ataque)",
            "demostracion" in tipos, doc)
        a_esc2 = dict(a_esc, hallazgo="B105:ajustes.py:2")
        c, tipos, doc, _ = lanzar(vistas, lectura_sec, [a_esc2], dict(dec, elegidos=["B105:ajustes.py:2"]),
                               comparacion=cmp_vacia)
        ver("demostracion «escaner» en un hallazgo de bandit: sin prueba de ataque, con su aviso", c == 0 and any(
            "volviendo a pasar bandit" in x for x in doc.get("avisos", [])), doc)
        sp_f = d / "seguridad" / "ataques" / "sin_prueba.json"
        cc.escribir_json(sp_f, {"version": 1, "entradas": [{"id": "otro:a.py:1", "demostracion": "escaner", "motivo": "x"}]})
        c, tipos, doc, _ = lanzar(vistas, lectura_sec, [a_esc2], dict(dec, elegidos=["B105:ajustes.py:2"]),
                                  comparacion=cmp_vacia)
        ver("con sin_prueba.json de la red, un «escaner» que no está en él: problema (lo decide la red)",
            "demostracion_sin_red" in tipos, doc)
        c2, t2, _, _ = lanzar(vistas, lectura_sec, [a_esc2], dict(dec, elegidos=["B105:ajustes.py:2"]),
                              comparacion=cmp_vacia, sin="sin_prueba")
        ver("rompe la parte «sin_prueba»: sin ella, ese «escaner» pasa (el caso cae)", "demostracion_sin_red" not in t2)
        cc.escribir_json(sp_f, {"version": 1, "entradas": [{"id": "B105:ajustes.py:2", "demostracion": "escaner",
                                                            "motivo": "x"}]})
        sin_dem = {k: v for k, v in a_esc2.items() if k != "demostracion"}
        c, tipos, doc, _ = lanzar(vistas, lectura_sec, [sin_dem], dict(dec, elegidos=["B105:ajustes.py:2"]),
                                  comparacion=cmp_vacia)
        ver("con su entrada «escaner» en sin_prueba.json, el arreglado sin «demostracion» vale (código 0)", c == 0, doc)
        cc.escribir_json(sp_f, {"version": 1, "entradas": [{"id": H_COOKIE, "demostracion": "pendiente_s6", "motivo": "x"}]})
        f_at = d / "seguridad" / "ataques" / "ataques.json"
        guardado = f_at.read_bytes()
        at = json.loads(guardado)
        f_at.write_text(json.dumps({"pruebas": [x for x in at["pruebas"] if x["hallazgo"] != H_COOKIE]}), encoding="utf-8")
        c, tipos, doc, _ = lanzar(vistas, ajustes + "SESSION_COOKIE_SECURE = True" + chr(10),
                                  [{"hallazgo": H_COOKIE, "estado": "arreglado", "prueba_ataque": None,
                                    "hunks": [{"fichero": "ajustes.py", "desde": 4, "hasta": 4}],
                                    "ajustes_s6": [{"ajuste": "cookie_secure", "confirmacion": "c1"}]}],
                                  {"version": 1, "elegidos": [H_COOKIE], "confirmaciones": [
                                      {"id": "c1", "hallazgo": H_COOKIE, "tipo": "ajuste_s6", "ajuste": "cookie_secure",
                                       "respuesta": "si"}]}, comparacion=cmp_vacia, extra=())
        ver("un «pendiente_s6» de la red que el corrector da por arreglado sin prueba: problema", "sin_prueba" in tipos, doc)
        f_at.write_bytes(guardado)
        sp_f.unlink()
        # §6: SESSION_COOKIE_SECURE sin confirmar
        aj_s6 = ajustes + "SESSION_COOKIE_SECURE = True\n"
        a_cookie = {"hallazgo": H_COOKIE, "estado": "arreglado", "prueba_ataque": "test_ataque_1.py",
                    "hunks": [{"fichero": "ajustes.py", "desde": 4, "hasta": 4}],
                    "cambios_esperados": {"caracterizacion": [{"tipo": "cookie", "nombre": "session"}]}}
        dec2 = {"version": 1, "elegidos": [H_COOKIE], "confirmaciones": []}
        c, tipos, doc, s = lanzar(vistas, aj_s6, [a_cookie], dec2, comparacion=cmp_vacia)
        ver("SESSION_COOKIE_SECURE sin confirmar: problema (§6)", {"s6_sin_declarar"} & tipos and c == 1, doc)
        c2, tipos2, _, _ = lanzar(vistas, aj_s6, [a_cookie], dec2, comparacion=cmp_vacia, sin="s6")
        ver("rompe la parte «s6»: sin ella, el ajuste sin confirmar pasa (el caso cae)", not ({"s6_sin_declarar",
                                                                                              "s6_sin_confirmar"} & tipos2))
        a_cookie2 = dict(a_cookie, ajustes_s6=[{"ajuste": "cookie_secure", "confirmacion": "c1"}])
        c, tipos, doc, s = lanzar(vistas, aj_s6, [a_cookie2], dec2, comparacion=cmp_vacia)
        ver("declarado en ajustes_s6 pero sin la confirmación en decisiones.json: problema", "s6_sin_confirmar" in tipos)
        dec3 = dict(dec2, confirmaciones=[{"id": "c1", "hallazgo": H_COOKIE, "tipo": "ajuste_s6", "ajuste": "cookie_secure",
                                           "respuesta": "si"}])
        c, tipos, doc, s = lanzar(vistas, aj_s6, [a_cookie2], dec3, comparacion=cmp_vacia)
        ver("con la confirmación de la persona: código 0", c == 0, doc)
        dec4 = dict(dec3, confirmaciones=[dict(dec3["confirmaciones"][0], respuesta="no")])
        c, tipos, doc, s = lanzar(vistas, aj_s6, [a_cookie2], dec4, comparacion=cmp_vacia)
        ver("la persona dijo «no»: problema", "s6_sin_confirmar" in tipos)
        # S4: la confirmación escrita de otra forma (sin «tipo», el ajuste con su nombre del código, «Sí: …»)
        a_cookie3 = dict(a_cookie, ajustes_s6=[{"ajuste": "SESSION_COOKIE_SECURE", "confirmado": True}])
        dec6 = dict(dec2, confirmaciones=[{"hallazgo": H_COOKIE, "ajuste": "SESSION_COOKIE_SECURE",
                                           "respuesta": "Sí: se sirve siempre por HTTPS.", "quien": "persona"}])
        c, tipos, doc, s = lanzar(vistas, aj_s6, [a_cookie3], dec6, comparacion=cmp_vacia)
        ver("S4: confirmación sin «tipo», con el ajuste como se escribe en el código y «Sí: …»: código 0", c == 0, doc)
        c2, t2, _, _ = lanzar(vistas, aj_s6, [a_cookie3], dec6, comparacion=cmp_vacia, sin="confirmacion_forma")
        ver("rompe la parte «confirmacion_forma»: con la lectura estricta, esa confirmación no vale (el caso cae)",
            "s6_sin_confirmar" in t2)
        dec7 = dict(dec6, confirmaciones=[dict(dec6["confirmaciones"][0], respuesta="No: hay una parte por HTTP.")])
        c, tipos, doc, s = lanzar(vistas, aj_s6, [a_cookie3], dec7, comparacion=cmp_vacia)
        ver("S4: la misma forma con «No: …»: problema", "s6_sin_confirmar" in tipos, doc)
        dec8 = dict(dec6, confirmaciones=[dict(dec6["confirmaciones"][0], respuesta="sin contestar")])
        c, tipos, doc, s = lanzar(vistas, aj_s6, [a_cookie3], dec8, comparacion=cmp_vacia)
        ver("S4: una respuesta que no es un sí no confirma: problema", "s6_sin_confirmar" in tipos, doc)
        # SECRET_KEY: quitar la reserva no es rotarla; un valor nuevo sí
        a_sec = {"hallazgo": H_SECRETO, "estado": "arreglado", "prueba_ataque": "test_ataque_2.py",
                 "hunks": [{"fichero": "ajustes.py", "desde": 2, "hasta": 2}]}
        dec5 = {"version": 1, "elegidos": [H_SECRETO], "confirmaciones": []}
        c, tipos, doc, s = lanzar(vistas, ajustes.replace('os.environ.get("APP_SECRET", "reserva-de-desarrollo")',
                                                          'os.environ["APP_SECRET"]'), [a_sec], dec5, comparacion=cmp_vacia)
        ver("quitar el valor de reserva de SECRET_KEY (falla cerrada): no es un ajuste del §6, código 0", c == 0, doc)
        c, tipos, doc, s = lanzar(vistas, ajustes.replace("reserva-de-desarrollo", "otra-clave-nueva-0193"), [a_sec], dec5,
                                  comparacion=cmp_vacia)
        ver("SECRET_KEY con un valor nuevo (rotarla): problema del §6", "s6_sin_declarar" in tipos, doc)
        # pendientes
        p_mal = {"hallazgo": H_COOKIE, "estado": "pendiente_de_la_persona", "motivo": "§6"}
        c, tipos, doc, s = lanzar(vistas, ajustes, [p_mal], dec2, comparacion=cmp_vacia)
        ver("un pendiente sin motivo_tipo ni pregunta: problema de forma", "forma" in tipos)
        p_bien = dict(p_mal, motivo_tipo="ajuste_s6", pregunta="¿Se sirve siempre por HTTPS? Con Secure, por HTTP no "
                      "hay sesión.")
        c, tipos, doc, s = lanzar(vistas, ajustes, [p_bien], dec2, comparacion=cmp_vacia)
        ver("un pendiente bien escrito y sin cambios aplicados: código 0", c == 0, doc)
        p_prueba = dict(p_bien, motivo_tipo="prueba_existente", motivo="una prueba exige lo inseguro")
        c, tipos, doc, s = lanzar(vistas, ajustes, [p_prueba], dec2, comparacion=cmp_vacia)
        ver("un pendiente por una prueba existente sin nombrarla (pruebas_que_fallan): problema de forma", "forma" in tipos,
            doc)
        c, tipos, doc, s = lanzar(vistas, ajustes, [dict(p_prueba, pruebas_que_fallan=["tests/test_x.py::test_y"])], dec2,
                                  comparacion=cmp_vacia)
        ver("con la prueba nombrada: código 0", c == 0, doc)
        a_alias = {k: v for k, v in a_idor.items() if k != "hunks"}
        a_alias["ficheros"] = ["vistas.py:3-3"]
        c, tipos, doc, s = lanzar(v_ok, ajustes, [a_alias], dec)
        ver("las líneas declaradas con el alias «ficheros» («f.py:3-3») valen como «hunks»", c == 0, doc)
        c, tipos, doc, s = lanzar(vistas, aj_s6, [dict(p_bien, hunks=[{"fichero": "ajustes.py", "desde": 4, "hasta": 4}])],
                                  dec2, comparacion=cmp_vacia)
        ver("un pendiente con el cambio aplicado: problema", "cambio_sin_arreglo" in tipos)
        c, tipos, doc, s = lanzar(v_ok, ajustes, [dict(a_idor, intentos=4)], dec)
        ver("más de 3 intentos: problema", "tres_intentos" in tipos)
        # aceptados
        c, tipos, doc, s = lanzar(v_ok, ajustes, [a_idor], dict(dec, elegidos=[H_IDOR, H_COOKIE]))
        ver("un elegido sin declarar: problema", "sin_declarar" in tipos)
        c, tipos, doc, s = lanzar(v_ok, ajustes, [a_idor], dict(dec, elegidos=[H_COOKIE]))
        ver("un arreglo de un hallazgo no elegido: problema", "no_elegido" in tipos)
        # matriz
        c, tipos, doc, s = lanzar(v_ok, ajustes, [dict(a_idor, cambios_esperados={})], dec)
        ver("una celda de la matriz que cambia sin declarar: problema", "cambio_no_declarado" in tipos and c == 1, doc)
        c2, tipos2, _, _ = lanzar(v_ok, ajustes, [dict(a_idor, cambios_esperados={})], dec, sin="cambios")
        ver("rompe la parte «cambios»: sin ella, la celda sin declarar pasa (el caso cae)",
            "cambio_no_declarado" not in tipos2)
        c, tipos, doc, s = lanzar(v_ok, ajustes, [dict(a_idor, cambios_esperados={"matriz": [
            {"metodo": "GET", "ruta": "/notas/{nid}", "rol": "admin", "antes": 200, "despues": "4xx"}]})], dec)
        ver("declarar otra celda no tapa la que cambió: problema", "cambio_no_declarado" in tipos)
        c, tipos, doc, s = lanzar(v_ok, ajustes, [dict(a_idor, cambios_esperados={"matriz": [
            {"metodo": "GET", "ruta": "/notas/{nid}", "rol": "anonimo", "antes": "2xx", "despues": "3xx"}]})], dec)
        ver("la celda declarada por clase de código (2xx → 3xx) vale", "cambio_no_declarado" not in tipos and c == 0, doc)
        visible = {"metodo": "GET", "ruta": "/notas/{nid}", "rol": "admin", "antes": 200, "despues": 403}
        c, tipos, doc, s = lanzar(v_ok, ajustes, [dict(a_idor, cambios_esperados={"matriz": [
            "GET /notas/{nid} · anonimo: 200 → 302", visible]})], dec)
        ver("dejar fuera a un rol al que la ficha da la ruta: cambio visible sin confirmar", "visible_sin_confirmar" in tipos,
            doc)
        ver("S4: el problema de lo visible dice que lo vio la matriz («por»: matriz)",
            any(p.get("tipo") == "visible_sin_confirmar" and p.get("por") == "matriz" for p in doc.get("problemas", [])))
        # S4: la redirección se graba como ruta; lo declarado con su consulta casa igual
        cmp_red = raiz / "cmp_red.json"
        cc.escribir_json(cmp_red, {"cambios": [{"tipo": "matriz", "metodo": "GET", "ruta": "/notas/{nid}",
                                                "rol": "anonimo", "campo": "redireccion", "antes": None,
                                                "despues": "/entrar"}], "sin_medir": []})
        a_red = dict(a_idor, cambios_esperados={"matriz": [{"metodo": "GET", "ruta": "/notas/{nid}", "rol": "anonimo",
                                                           "campo": "redireccion", "antes": None,
                                                           "despues": "/entrar?next=/notas/1"}]})
        c, tipos, doc, s = lanzar(v_ok, ajustes, [a_red], dec, comparacion=cmp_red)
        ver("S4: redirección declarada con su consulta frente a la ruta grabada: casa (código 0)", c == 0, doc)
        c2, t2, _, _ = lanzar(v_ok, ajustes, [a_red], dec, comparacion=cmp_red, sin="redireccion_ruta")
        ver("rompe la parte «redireccion_ruta»: sin ella, no casa (el caso cae)", "cambio_no_declarado" in t2)
        a_red2 = dict(a_idor, cambios_esperados={"matriz": [{"metodo": "GET", "ruta": "/notas/{nid}", "rol": "anonimo",
                                                            "campo": "redireccion", "antes": None,
                                                            "despues": "/otra?next=/notas/1"}]})
        c, tipos, doc, s = lanzar(v_ok, ajustes, [a_red2], dec, comparacion=cmp_red)
        ver("S4: una redirección declarada a otra ruta no casa: problema", "cambio_no_declarado" in tipos, doc)
        c, tipos, doc, s = lanzar(v_ok, ajustes, [a_idor], dec, comparacion=None)
        ver("sin --comparacion: código 3 (la matriz no se comparó; nunca «cuadra»)", c == 3, doc)
        # instantáneas
        ia, ib = raiz / "ia", raiz / "ib"
        ia.mkdir()
        ib.mkdir()
        (ia / "GET__notas_1.json").write_text('{"estado": 200}', encoding="utf-8")
        (ib / "GET__notas_1.json").write_text('{"estado": 404}', encoding="utf-8")
        c, tipos, doc, s = lanzar(v_ok, ajustes, [a_idor], dec, extra=("--instantaneas-antes", str(ia),
                                                                     "--instantaneas-despues", str(ib)))
        ver("una instantánea que cambia sin declarar: problema", "instantanea_no_declarada" in tipos)
        a_inst = dict(a_idor, cambios_esperados=dict(a_idor["cambios_esperados"], instantaneas=["GET__notas_1.json"]))
        c, tipos, doc, s = lanzar(v_ok, ajustes, [a_inst], dec, extra=("--instantaneas-antes", str(ia),
                                                                      "--instantaneas-despues", str(ib)))
        ver("declarada: código 0", c == 0, doc)
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--hunks", "--copia", str(d), "--base", base],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        ver("--hunks lista los hunks con sus líneas del después", '"fichero": "vistas.py", "desde": 3, "hasta": 3' in r.stdout,
            r.stdout)
        r = subprocess.run([sys.executable, str(Path(__file__).resolve())], capture_output=True, timeout=60)
        ver("sin argumentos: código 2", r.returncode == 2)
    finally:
        shutil.rmtree(raiz, ignore_errors=True)
    print(f"autoprueba de declaracion: {len(bien)} bien, {len(mal)} mal")
    print("autoprueba de declaracion:", "BIEN" if not mal else f"FALLA ({len(mal)})")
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
    ap.add_argument("--decisiones")
    ap.add_argument("--comparacion")
    ap.add_argument("--tres-pasos")
    ap.add_argument("--instantaneas-antes")
    ap.add_argument("--instantaneas-despues")
    ap.add_argument("--salida")
    ap.add_argument("--hunks", action="store_true")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if a.hunks:
        if not (a.copia and a.base):
            print("--hunks necesita --copia y --base", file=sys.stderr)
            return 2
        return listar_hunks(a)
    if not (a.copia and a.base and a.seguridad and a.salida):
        ap.print_usage()
        print("faltan --copia, --base, --seguridad o --salida", file=sys.stderr)
        return 2
    doc = validar(a)
    cc.escribir_json(a.salida, doc)
    for p in doc.get("problemas", []):
        print(f"  PROBLEMA {p['tipo']:22} {p.get('hallazgo') or '-'} · {p['detalle'][:220]}")
    for s in doc.get("sin_medir", []):
        print(f"  SIN MEDIR {s[:220]}")
    for av in doc.get("avisos", []):
        print(f"  AVISO {av[:220]}")
    print({0: "Código 0: la declaración cuadra con lo cambiado.", 1: "Código 1: la declaración tiene problemas.",
           3: "Código 3: algo quedó sin medir."}.get(doc["codigo"], f"Código {doc['codigo']}"))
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
