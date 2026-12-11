"""Equivalencia por maestro dorado (contrato 1): compara el oro del antes con el del después, llamada a llamada.

Uso:
  equivalencia.py --antes ORO_A --despues ORO_B [--salida res.json] [--detalle N] [--tolerancia REL]
  equivalencia.py --antes ORO_A --regrabar ARBOL --destino CARPETA [--python PY] [--plugin oro_plugin]
                  [--plugin-dir DIR] [--observar "mod:func,…"] [--fijar reloj,uuid,random] [--tope S]
                  [--salida res.json] [-- <argumentos de pytest: qué pruebas>]
  equivalencia.py --autoprueba

ORO_A y ORO_B son la carpeta `<carpeta>` del contrato (la que tiene `oro/`) o la propia `oro/`. Dentro:
`<modulo>__<funcion>.jsonl` (una línea por llamada) e `indice.json`.

--regrabar vuelve a grabar el oro en el después con el plugin de la red de pruebas (interfaz fija:
`-p oro_plugin --oro-grabar CARPETA --oro-observar "mod:func,…" --oro-fijar reloj,uuid,random`), en DESTINO (la
carpeta del verificador, nunca el proyecto), y compara. ARBOL tiene que ser una copia del verificador
(comun.copiar_arbol): las pruebas se ejecutan ahí. Las funciones y lo que se fija salen de `indice.json` del antes
si no se dan; se graba en orden fijo (-p no:randomly), con la red cortada y sin caché de pytest.
--plugin-dir: dónde está oro_plugin.py; por defecto, la variable ORO_PLUGIN_DIR o la skill hermana
`red-de-pruebas/herramientas`.

Reglas (estrictas; las de Codeflash corregidas donde dejaban pasar cambios):
- la llamada se identifica por (prueba, orden); una que falta o que sobra = NO EQUIVALENTE;
- una función con llamadas en un lado y vacía (o sin fichero) en el otro = NO EQUIVALENTE; vacía en los dos =
  SIN MEDIR;
- cada campo de la línea se compara (salvo prueba y orden, que son la clave, y los de duración); un campo que solo
  está en un lado es una diferencia;
- tipos: los de JSON se comparan con su tipo (1 ≠ 1.0 ≠ true; lista ≠ objeto); `{"__tipo__", "__estado__"}` exige
  el mismo tipo y compara el estado; un objeto con `__tipo__` sin `__estado__`, o con otra marca `__x__` que este
  comparador no conoce = TIPO DESCONOCIDO = NO EQUIVALENTE aunque sean iguales;
- `{"__repr__": "…"}` se compara como texto, con las direcciones de memoria (0x…) quitadas, y la llamada cuenta como
  DÉBIL: el veredicto lo declara («equivalente débil en N de M llamadas»);
- flotantes exactos (un redondeo distinto es un cambio); NaN = NaN; --tolerancia REL solo si se pide y se declara;
- excepción: mismo tipo y mismos `args`;
- `normalizado` se compara como un campo más: normalizar otra cosa es otro comportamiento;
- oro/5, oro/6 y oro/7 (oro/7 abre además el alcance desde los valores que recibe la llamada; oro/6 mide por alcance: los módulos del proyecto que la función alcanza, no solo los que nombra;
  los campos son los mismos, pero un oro/5 y un oro/6 no se comparan): `estado` (lo que la llamada cambió en el estado del proceso: globales, argumentos por defecto, __dict__ de la
  función, os.environ, random, sys.modules) se compara como un campo más: un efecto distinto, o en un solo lado, es
  NO EQUIVALENTE. `estado_opaco` (lo que la función nombra y el plugin no pudo recorrer) NO se compara: se cuenta por
  función («llamadas_estado_opaco») y verificar.py da NO COMPROBADO si esa función cambia;
- si todas las llamadas de un lado son excepciones de tiempo agotado, o la regrabación agotó su tope = NO
  EQUIVALENTE.

Códigos: 0 equivalente (también «débil», declarado) · 1 no equivalente · 2 uso · 3 algo sin medir (función vacía en
los dos lados, claves repetidas, índice que no cuadra con los ficheros) · 4 falló (plugin ausente, pytest no corrió).
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
from pathlib import Path

from comun import (validar_ejecutable, validar_argv, BIEN, FALLO, HALLAZGOS, HERRAMIENTAS, SIN_MEDIR, USO, ahora_iso, autoprueba, carpeta_temporal,
                   arbol_seguro, combinar, ejecutar, entorno_aislado, escribir_json, preparar_consola, salir)

CAMPOS_RUIDO = {"duracion", "duracion_ns", "duracion_s", "tiempo", "segundos", "ns", "hora", "fecha", "t"}
CAMPOS_NO_COMPARADOS = {"estado_opaco"}     # oro/5: observación débil; se cuenta, no se compara
MARCAS_CONOCIDAS = {"__tipo__", "__estado__", "__repr__", "__ciclo__"}
_DIRECCION = re.compile(r"0x[0-9a-fA-F]{4,}")
_TIEMPO = re.compile(r"timeout|tiempoagotado|tiempo_agotado", re.I)


# --------------------------------------------------------------------------------------------- lectura

def carpeta_oro(ruta: str | Path) -> Path:
    ruta = Path(ruta)
    if (ruta / "oro").is_dir():
        return ruta / "oro"
    return ruta


def leer_oro(ruta: str | Path) -> dict:
    """{"indice": {...} | None, "funciones": {nombre: {"llamadas": [...], "problemas": [...]}}}"""
    base = carpeta_oro(ruta)
    if not base.is_dir():
        raise FileNotFoundError(f"no existe la carpeta de oro {base}")
    indice = None
    if (base / "indice.json").is_file():
        indice = json.loads((base / "indice.json").read_text(encoding="utf-8"))
    funciones = {}
    for f in sorted(base.glob("*.jsonl")):
        llamadas, problemas = [], []
        for n, linea in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if not linea.strip():
                continue
            try:
                llamadas.append(json.loads(linea))
            except json.JSONDecodeError as e:
                problemas.append(f"línea {n} no es JSON: {e}")
        funciones[f.stem] = {"llamadas": llamadas, "problemas": problemas}
    # funciones que el índice dice observadas y no tienen fichero: vacías
    for nombre in observadas_en_indice(indice):
        funciones.setdefault(nombre_fichero(nombre), {"llamadas": [], "problemas": []})
    for f in (indice or {}).get("funciones", []) if isinstance(indice, dict) else []:
        if isinstance(f, dict) and f.get("estado") not in (None, "observada"):
            clave = nombre_fichero(str(f.get("objetivo", "")))
            funciones.setdefault(clave, {"llamadas": [], "problemas": []})["problemas"].append(
                f"el índice dice «{f.get('estado')}»")
    return {"indice": indice, "funciones": funciones, "carpeta": str(base)}


def nombre_fichero(observada: str) -> str:
    """'paquete.modulo:Clase.metodo' → 'paquete.modulo__Clase.metodo' (el nombre del fichero del contrato, con lo que
    no sea letra, cifra, «_», «.» o «-» cambiado por «_», como oro_plugin)."""
    if ":" not in observada:
        return observada
    return re.sub(r"[^A-Za-z0-9_.\-]", "_", observada.replace(":", "__", 1))


def observadas_en_indice(indice) -> list[str]:
    if not isinstance(indice, dict):
        return []
    for clave in ("funciones", "observadas", "funciones_observadas"):
        v = indice.get(clave)
        if isinstance(v, list):
            return [x if isinstance(x, str) else str(x.get("objetivo") or x.get("nombre") or x) for x in v]
        if isinstance(v, dict):
            return list(v)
    return []


def llamadas_en_indice(indice) -> dict:
    if not isinstance(indice, dict):
        return {}
    for clave in ("llamadas", "llamadas_por_funcion", "conteo"):
        v = indice.get(clave)
        if isinstance(v, dict):
            return {nombre_fichero(k): v[k] for k in v if isinstance(v[k], int)}
    v = indice.get("funciones")
    if isinstance(v, list):
        return {nombre_fichero(str(d.get("objetivo") or d.get("nombre"))): d["llamadas"] for d in v
                if isinstance(d, dict) and isinstance(d.get("llamadas"), int)}
    if isinstance(v, dict):
        r = {}
        for k, d in v.items():
            if isinstance(d, int):
                r[nombre_fichero(k)] = d
            elif isinstance(d, dict) and isinstance(d.get("llamadas"), int):
                r[nombre_fichero(k)] = d["llamadas"]
        return r
    return {}


# --------------------------------------------------------------------------------------------- comparador

class Comparacion:
    def __init__(self, tolerancia: float | None = None):
        self.tolerancia = tolerancia
        self.debil = False
        self.desconocidos: set[str] = set()

    def valor(self, a, b, ruta: str) -> str | None:
        """None si son iguales; si no, el motivo con la ruta."""
        if isinstance(a, dict) and isinstance(b, dict):
            return self._objeto(a, b, ruta)
        if isinstance(a, dict) or isinstance(b, dict):
            return f"{ruta}: tipo distinto ({_tipo(a)} frente a {_tipo(b)})"
        if type(a) is not type(b):
            return f"{ruta}: tipo distinto ({_tipo(a)} frente a {_tipo(b)}: {_corto(a)} / {_corto(b)})"
        if isinstance(a, list):
            if len(a) != len(b):
                return f"{ruta}: longitud distinta ({len(a)} frente a {len(b)})"
            for i, (x, y) in enumerate(zip(a, b)):
                m = self.valor(x, y, f"{ruta}[{i}]")
                if m:
                    return m
            return None
        if isinstance(a, float):
            if math.isnan(a) and math.isnan(b):
                return None
            if a == b or (self.tolerancia and math.isclose(a, b, rel_tol=self.tolerancia)):
                return None
            return f"{ruta}: {a!r} frente a {b!r}"
        if a != b:
            return f"{ruta}: {_corto(a)} frente a {_corto(b)}"
        return None

    def _objeto(self, a: dict, b: dict, ruta: str) -> str | None:
        marcas_a = {k for k in a if _es_marca(k)}
        marcas_b = {k for k in b if _es_marca(k)}
        raras = (marcas_a | marcas_b) - MARCAS_CONOCIDAS
        if raras:
            self.desconocidos |= raras
            return f"{ruta}: TIPO DESCONOCIDO (marca {', '.join(sorted(raras))}): no se puede comparar"
        if "__ciclo__" in a or "__ciclo__" in b:              # referencia circular (oro_plugin): débil
            if set(a) != {"__ciclo__"} or set(b) != {"__ciclo__"}:
                return f"{ruta}: tipo distinto (una referencia circular en un solo lado)"
            self.debil = True
            return None if a["__ciclo__"] == b["__ciclo__"] else f"{ruta}: ciclo de otro tipo"
        if "__repr__" in a or "__repr__" in b:
            if set(a) != {"__repr__"} or set(b) != {"__repr__"}:
                return f"{ruta}: tipo distinto (uno por __repr__ y el otro no)"
            self.debil = True
            ra, rb = (_DIRECCION.sub("0x…", str(x["__repr__"])) for x in (a, b))
            return None if ra == rb else f"{ruta}: __repr__ distinto ({_corto(ra)} frente a {_corto(rb)})"
        if "__tipo__" in a or "__tipo__" in b:
            if a.get("__tipo__") != b.get("__tipo__"):
                return f"{ruta}: tipo distinto ({a.get('__tipo__')} frente a {b.get('__tipo__')})"
            if "__estado__" not in a or "__estado__" not in b:
                self.desconocidos.add(f"{a.get('__tipo__')} sin __estado__")
                return f"{ruta}: TIPO DESCONOCIDO ({a.get('__tipo__')} sin __estado__)"
        claves_a, claves_b = set(a), set(b)
        if claves_a != claves_b:
            faltan, sobran = sorted(claves_a - claves_b), sorted(claves_b - claves_a)
            partes = []
            if faltan:
                partes.append(f"falta {', '.join(map(repr, faltan))}")
            if sobran:
                partes.append(f"sobra {', '.join(map(repr, sobran))}")
            return f"{ruta}: claves distintas ({'; '.join(partes)})"
        for k in sorted(claves_a):
            m = self.valor(a[k], b[k], f"{ruta}.{k}" if not k.startswith("__") else f"{ruta}{{{k}}}")
            if m:
                return m
        return None


def _es_marca(k) -> bool:
    return isinstance(k, str) and len(k) > 4 and k.startswith("__") and k.endswith("__")


def _tipo(x) -> str:
    if isinstance(x, dict):
        if "__tipo__" in x:
            return str(x["__tipo__"])
        if "__repr__" in x:
            return "repr"
        return "objeto"
    return {bool: "bool", int: "int", float: "float", str: "str", list: "lista", type(None): "null"}.get(type(x),
                                                                                                         type(x).__name__)


def _corto(x, n: int = 90) -> str:
    t = json.dumps(x, ensure_ascii=False) if not isinstance(x, str) else repr(x)
    return t if len(t) <= n else t[:n - 1] + "…"


def _es_tiempo_agotado(llamada: dict) -> bool:
    exc = llamada.get("excepcion")
    return isinstance(exc, dict) and bool(_TIEMPO.search(str(exc.get("tipo", ""))))


def comparar_funcion(nombre: str, la: list[dict], lb: list[dict], tolerancia, detalle: int) -> dict:
    r = {"funcion": nombre, "llamadas_antes": len(la), "llamadas_despues": len(lb), "comparadas": 0, "iguales": 0,
         "debiles": 0, "distintas": 0, "faltan": 0, "sobran": 0, "diferencias": [], "problemas": [],
         "campos_comparados": set(),
         "llamadas_estado_opaco": sum(1 for x in la + lb if isinstance(x, dict) and x.get("estado_opaco")),
         "estado_opaco": sorted({str(n) for x in la + lb if isinstance(x, dict)
                                 for n in (x.get("estado_opaco") or [])})}
    if not la and not lb:
        r["estado"] = "SIN MEDIR"
        r["problemas"].append("ninguna llamada en ninguno de los dos lados")
        return r
    if not la or not lb:
        r["estado"] = "NO EQUIVALENTE"
        r["problemas"].append(f"resultados vacíos en el {'antes' if not la else 'después'}")
        return r
    for lado, lista in (("antes", la), ("después", lb)):
        if all(_es_tiempo_agotado(x) for x in lista):
            r["estado"] = "NO EQUIVALENTE"
            r["problemas"].append(f"todas las llamadas del {lado} agotaron el tiempo")
            return r

    def indexar(lista, lado):
        d, repetidas = {}, 0
        for x in lista:
            clave = (str(x.get("prueba")), x.get("orden"))
            if clave in d:
                repetidas += 1
            d[clave] = x
        if repetidas:
            r["problemas"].append(f"{repetidas} claves (prueba, orden) repetidas en el {lado}: el oro no identifica "
                                  "cada llamada")
        return d

    ia, ib = indexar(la, "antes"), indexar(lb, "después")
    for clave in sorted(set(ia) | set(ib), key=lambda c: (c[0], str(c[1]))):
        etiqueta = f"{clave[0]} #{clave[1]}"
        if clave not in ib:
            r["faltan"] += 1
            _anotar(r, detalle, f"{etiqueta}: la llamada FALTA en el después")
            continue
        if clave not in ia:
            r["sobran"] += 1
            _anotar(r, detalle, f"{etiqueta}: la llamada SOBRA en el después")
            continue
        a, b = ia[clave], ib[clave]
        comp = Comparacion(tolerancia)
        motivo = None
        campos = (set(a) | set(b)) - {"prueba", "orden"} - CAMPOS_RUIDO - CAMPOS_NO_COMPARADOS
        r["campos_comparados"] |= campos
        for campo in sorted(campos, key=lambda c: (c != "excepcion", c)):
            if campo not in a or campo not in b:
                motivo = f"campo {campo!r} solo en el {'después' if campo not in a else 'antes'}"
                break
            if campo == "excepcion" and (a[campo] is None) != (b[campo] is None):
                motivo = ("una lanza y la otra no: " + (f"antes devuelve, después lanza {_tipo_exc(b[campo])}"
                                                        if a[campo] is None else
                                                        f"antes lanza {_tipo_exc(a[campo])}, después devuelve"))
                break
            motivo = comp.valor(a[campo], b[campo], campo)
            if motivo:
                break
        r["comparadas"] += 1
        if motivo:
            r["distintas"] += 1
            _anotar(r, detalle, f"{etiqueta}: {motivo}")
        else:
            r["iguales"] += 1
            # oro/2-4: «sin_estado», una copia de antes del commit, un valor que calcula la base o una sentencia que
            # no se reconoce hacen la línea débil, como __repr__
            r["debiles"] += comp.debil or linea_debil(a) or linea_debil(b)
    if r["faltan"] or r["sobran"] or r["distintas"]:
        r["estado"] = "NO EQUIVALENTE"
    elif r["problemas"]:
        r["estado"] = "SIN MEDIR"
    else:
        r["estado"] = "EQUIVALENTE DÉBIL" if r["debiles"] else "EQUIVALENTE"
    return r


def _tipo_exc(e) -> str:
    return str(e.get("tipo")) if isinstance(e, dict) else repr(e)


def _anotar(r, detalle, texto):
    if len(r["diferencias"]) < detalle:
        r["diferencias"].append(texto)


MARCAS_DEBILES = {"orm_copia_commit", "orm_sin_estado", "orm_valor_de_la_base", "sentencia_desconocida"}
FORMATOS_CONOCIDOS = {"oro/1", "oro/2", "oro/3", "oro/4", "oro/5", "oro/6", "oro/7"}


def linea_debil(linea: dict) -> bool:
    """oro/2: un objeto «sin_estado». oro/3: `orm_copia_commit` en normalizado y un efecto con operación
    «desconocida» (CALL, DO, EXECUTE…). oro/4: `orm_valor_de_la_base` (columnas que calcula la base)."""
    if not isinstance(linea, dict):
        return False
    if '"sin_estado"' in json.dumps(linea):
        return True
    if MARCAS_DEBILES & {str(x) for x in linea.get("normalizado") or []}:
        return True
    efectos = linea.get("efectos_bd")
    if isinstance(efectos, dict):
        for lista in efectos.values():
            for e in lista if isinstance(lista, list) else []:
                if isinstance(e, dict) and e.get("operacion") == "desconocida":
                    return True
    return False


def formato(oro: dict) -> str | None:
    i = oro.get("indice")
    return str(i.get("formato")) if isinstance(i, dict) and i.get("formato") else None


def comparar_oros(a: dict, b: dict, tolerancia=None, detalle: int = 20) -> dict:
    resultados = []
    avisos = []
    fa, fb = formato(a), formato(b)
    desconocidos = sorted({f for f in (fa, fb) if f and f not in FORMATOS_CONOCIDOS})
    if desconocidos:
        avisos.append(f"formato de oro que este comparador no conoce: {', '.join(desconocidos)} (conoce "
                      f"{', '.join(sorted(FORMATOS_CONOCIDOS))}); no se compara")
        return {"veredicto": "SIN MEDIR (formato de oro desconocido)", "codigo": SIN_MEDIR, "funciones": [],
                "avisos": avisos, "llamadas_comparadas": 0, "llamadas_debiles": 0, "tolerancia_flotantes": tolerancia,
                "indice_antes": a["indice"], "indice_despues": b["indice"]}
    if fa and fb and fa != fb:
        # oro/1 frente a oro/2 (o uno sin formato): los campos no son los mismos (efectos_bd, recursos, cómo se
        # representan los objetos). Compararlos daría diferencias que no son del código. No se mezclan: SIN MEDIR.
        avisos.append(f"formatos de oro distintos: antes {fa or '(sin formato)'}, después {fb or '(sin formato)'}; "
                      "no se comparan: vuelve a grabar los dos con la misma versión del plugin")
        return {"veredicto": "SIN MEDIR (formatos de oro distintos)", "codigo": SIN_MEDIR, "funciones": [],
                "avisos": avisos, "llamadas_comparadas": 0, "llamadas_debiles": 0, "tolerancia_flotantes": tolerancia,
                "indice_antes": a["indice"], "indice_despues": b["indice"]}
    for lado, oro in (("antes", a), ("después", b)):
        esperado = llamadas_en_indice(oro["indice"])
        if oro["indice"] is None:
            avisos.append(f"el {lado} no tiene indice.json: no se puede comprobar que los ficheros estén completos")
        elif oro["indice"].get("completo") is False:
            avisos.append(f"el índice del {lado} dice que el oro NO está completo: {oro['indice'].get('avisos')}")
        for nombre, n in esperado.items():
            real = len(oro["funciones"].get(nombre, {}).get("llamadas", []))
            if real != n:
                avisos.append(f"{lado}: el índice dice {n} llamadas de {nombre} y el fichero tiene {real}")
        for nombre, f in oro["funciones"].items():
            for p in f["problemas"]:
                avisos.append(f"{lado}: {nombre}: {p}")
    for nombre in sorted(set(a["funciones"]) | set(b["funciones"])):
        la = a["funciones"].get(nombre, {}).get("llamadas", [])
        lb = b["funciones"].get(nombre, {}).get("llamadas", [])
        res = comparar_funcion(nombre, la, lb, tolerancia, detalle)
        res["campos_comparados"] = sorted(res["campos_comparados"])
        resultados.append(res)
    if not resultados:
        avisos.append("ninguna función en ninguno de los dos oros")
    def claves(oro):
        return {(n, str(x.get("prueba")), x.get("orden")) for n, f in oro["funciones"].items() for x in f["llamadas"]}
    casan = len(claves(a) & claves(b))
    if resultados and casan == 0 and all(r["llamadas_antes"] and r["llamadas_despues"] for r in resultados):
        pa = {str(x.get("prueba")).split("::")[0] for f in a["funciones"].values() for x in f["llamadas"]}
        pb = {str(x.get("prueba")).split("::")[0] for f in b["funciones"].values() for x in f["llamadas"]}
        avisos.append("NINGUNA llamada casa por (prueba, orden) aunque los dos lados tienen llamadas: el instrumento "
                      f"identifica las pruebas de otra forma (¿otro rootdir?). Ficheros antes {sorted(pa)[:3]}, "
                      f"después {sorted(pb)[:3]}. No es una prueba de cambio: SIN MEDIR")
        for r in resultados:
            r["estado"] = "SIN MEDIR"
    estados = [r["estado"] for r in resultados]
    if "NO EQUIVALENTE" in estados:
        veredicto, codigo = "NO EQUIVALENTE", HALLAZGOS
    elif not resultados or "SIN MEDIR" in estados:
        veredicto, codigo = "SIN MEDIR", SIN_MEDIR
    elif "EQUIVALENTE DÉBIL" in estados:
        veredicto, codigo = "EQUIVALENTE DÉBIL", BIEN
    else:
        veredicto, codigo = "EQUIVALENTE", BIEN
    if avisos and codigo == BIEN:
        codigo, veredicto = SIN_MEDIR, f"{veredicto} (con avisos del instrumento: no vale como prueba)"
    if "SIN MEDIR" in estados and "NO EQUIVALENTE" in estados:
        codigo = SIN_MEDIR                                    # 3 manda sobre 1, pero el veredicto sigue diciendo NO
    total = sum(r["comparadas"] for r in resultados)
    debiles = sum(r["debiles"] for r in resultados)
    return {"veredicto": veredicto, "codigo": codigo, "funciones": resultados, "avisos": avisos,
            "llamadas_comparadas": total, "llamadas_debiles": debiles, "tolerancia_flotantes": tolerancia,
            "indice_antes": a["indice"], "indice_despues": b["indice"]}


def imprimir(res: dict) -> None:
    print(f"VEREDICTO: {res['veredicto']} · {res['llamadas_comparadas']} llamadas comparadas"
          + (f" · DÉBIL (por __repr__) en {res['llamadas_debiles']}" if res["llamadas_debiles"] else "")
          + (f" · flotantes con tolerancia relativa {res['tolerancia_flotantes']}" if res["tolerancia_flotantes"]
             else " · flotantes exactos"))
    for r in res["funciones"]:
        print(f"  {r['estado']:<18} {r['funcion']}: antes {r['llamadas_antes']}, después {r['llamadas_despues']}, "
              f"iguales {r['iguales']}, distintas {r['distintas']}, faltan {r['faltan']}, sobran {r['sobran']}"
              + (f", débiles {r['debiles']}" if r["debiles"] else ""))
        for p in r["problemas"]:
            print(f"      ! {p}")
        for d in r["diferencias"]:
            print(f"      - {d}")
    for a in res["avisos"]:
        print(f"  AVISO: {a}")


# --------------------------------------------------------------------------------------------- regrabar

def dir_plugin(opcion: str | None) -> Path | None:
    candidatos = [opcion, os.environ.get("ORO_PLUGIN_DIR"),
                  str(HERRAMIENTAS.parent.parent / "red-de-pruebas" / "herramientas")]
    for c in candidatos:
        if c and Path(c).is_dir():
            return Path(c).resolve()
    return None


def regrabar(arbol: Path, destino: Path, python: str, plugin: str, plugin_dir: Path, observar: str, fijar: str,
             tope: float, pytest_args: list[str], estado_modulos: str = "") -> dict:
    destino.mkdir(parents=True, exist_ok=True)
    arbol = arbol_seguro(arbol, destino.parent / f"{destino.name}_arbol", "regrabar")
    env = entorno_aislado(destino / "_entorno", [str(plugin_dir)])
    env["CORTE_RED_REGISTRO"] = str(destino / "red_cortada.log")
    # --opcion=VALOR: con la ruta separada, pytest la toma para calcular el rootdir y los nodeid (la clave de cada
    # llamada) salen relativos a otra carpeta. Pasó en la prueba de fuego: «bases/mini_flask/tests/…» frente a
    # «despues/tests/…», y todas las llamadas «faltaban».
    orden = [python, "-m", "pytest", "-p", "no:cacheprovider", "-p", "no:randomly", "-p", "corte_red",
             "-p", plugin, f"--oro-grabar={destino}", f"--oro-observar={observar}", "-q", "-o",
             "console_output_style=classic", f"--rootdir={arbol}"]
    if fijar:
        orden.append(f"--oro-fijar={fijar}")
    if estado_modulos:                          # oro/5: los mismos módulos que miró la red en el antes
        orden.append(f"--oro-estado-modulos={estado_modulos}")
    orden += pytest_args
    return ejecutar(orden, cwd=arbol, env=env, tope=tope, registro=destino / "pytest_regrabar.log",
                    aviso=f"regrabando el oro en {arbol} (tope {tope:.0f} s)")


# --------------------------------------------------------------------------------------------- autoprueba

def _autoprueba():
    tmp = carpeta_temporal("equivalencia")

    def oro(nombre, llamadas, indice=True):
        d = tmp / nombre / "oro"
        d.mkdir(parents=True)
        (d / "m__f.jsonl").write_text("".join(json.dumps(x) + "\n" for x in llamadas), encoding="utf-8")
        if indice:
            escribir_json(d / "indice.json", {"version": 1, "funciones": ["m:f"], "llamadas": {"m:f": len(llamadas)}})
        return leer_oro(tmp / nombre)

    def ll(orden, resultado=None, excepcion=None, args=None):
        return {"prueba": "t.py::t", "orden": orden, "args": args if args is not None else [orden], "kwargs": {},
                "resultado": resultado, "excepcion": excepcion, "normalizado": []}

    base = [ll(1, 1), ll(2, [1, 2]), ll(3, None, {"tipo": "ValueError", "args": ["malo"]})]
    a = oro("a", base)

    def _con_formato(o, f):
        o["indice"] = dict(o["indice"] or {}, formato=f)
        return o

    def veredicto(llamadas):
        nombre = f"b{len(list(tmp.iterdir()))}"
        return comparar_oros(a, oro(nombre, llamadas))["veredicto"]

    casos = [
        ("idéntico → EQUIVALENTE", lambda: veredicto(base) == "EQUIVALENTE"),
        ("1 por 1.0 → NO EQUIVALENTE", lambda: veredicto([ll(1, 1.0)] + base[1:]) == "NO EQUIVALENTE"),
        ("una llamada menos → NO", lambda: veredicto(base[:2]) == "NO EQUIVALENTE"),
        ("una llamada más → NO", lambda: veredicto(base + [ll(4, 4)]) == "NO EQUIVALENTE"),
        ("mismo tipo de excepción, otros args → NO",
         lambda: veredicto(base[:2] + [ll(3, None, {"tipo": "ValueError", "args": ["otro"]})]) == "NO EQUIVALENTE"),
        ("vacío en el después → NO", lambda: veredicto([]) == "NO EQUIVALENTE"),
        ("__repr__ igual (con otra dirección) → EQUIVALENTE DÉBIL",
         lambda: comparar_oros(oro("r1", [ll(1, {"__repr__": "<X at 0x1234abcd>"})]),
                               oro("r2", [ll(1, {"__repr__": "<X at 0xdeadbeef>"})]))["veredicto"]
         == "EQUIVALENTE DÉBIL"),
        ("marca desconocida igual en los dos → NO EQUIVALENTE",
         lambda: comparar_oros(oro("u1", [ll(1, {"__tupla__": [1]})]),
                               oro("u2", [ll(1, {"__tupla__": [1]})]))["veredicto"] == "NO EQUIVALENTE"),
        ("vacío en los dos → SIN MEDIR (código 3)",
         lambda: comparar_oros(oro("v1", []), oro("v2", []))["codigo"] == SIN_MEDIR),
        ("oro/1 frente a oro/2 → SIN MEDIR (3): no se mezclan formatos",
         lambda: comparar_oros(_con_formato(oro("f1", base), "oro/1"), _con_formato(oro("f2", base), "oro/2"))["codigo"] == SIN_MEDIR),
        ("efectos_bd distintos → NO EQUIVALENTE (oro/2)",
         lambda: comparar_oros(_con_formato(oro("e1", [dict(ll(1, 1), efectos_bd={"pedidos": [{"operacion": "insert"}]})]),
                                            "oro/2"),
                               _con_formato(oro("e2", [dict(ll(1, 1), efectos_bd={"pedidos": [{"operacion": "update"}]})]),
                                            "oro/2"))["veredicto"] == "NO EQUIVALENTE"),
        ("todo tiempo agotado en el después → NO",
         lambda: veredicto([ll(i, None, {"tipo": "TimeoutError", "args": []}) for i in (1, 2, 3)])
         == "NO EQUIVALENTE"),
    ]

    def v3(nombre, efecto=None, normalizado=(), f="oro/3"):
        linea = dict(ll(1, 1), normalizado=list(normalizado))
        if efecto:
            linea["efectos_bd"] = {"pedidos": [efecto]}
        return _con_formato(oro(nombre, [linea]), f)
    ins = {"operacion": "insert", "sql": "INSERT INTO pedidos VALUES (?)", "parametros": [1], "final": "commit"}
    casos += [
        ("oro/2 frente a oro/3 → SIN MEDIR (3)",
         lambda: comparar_oros(_con_formato(oro("g1", base), "oro/2"), _con_formato(oro("g2", base), "oro/3"))[
             "codigo"] == SIN_MEDIR),
        ("oro/3 frente a oro/4 → SIN MEDIR (3)",
         lambda: comparar_oros(v3("h1", ins), v3("h2", ins, f="oro/4"))["codigo"] == SIN_MEDIR),
        ("formato desconocido (oro/9) → SIN MEDIR (3)",
         lambda: comparar_oros(v3("k1", f="oro/9"), v3("k2", f="oro/9"))["codigo"] == SIN_MEDIR),
        ("oro/3: mismo efecto, «final» commit frente a rollback → NO EQUIVALENTE",
         lambda: comparar_oros(v3("j1", ins), v3("j2", dict(ins, final="rollback")))["veredicto"]
         == "NO EQUIVALENTE"),
        ("oro/3: efectos iguales → EQUIVALENTE", lambda: comparar_oros(v3("j3", ins), v3("j4", ins))["veredicto"]
         == "EQUIVALENTE"),
        ("oro/3: operación «desconocida» → EQUIVALENTE DÉBIL",
         lambda: comparar_oros(v3("d1", dict(ins, operacion="desconocida")), v3("d2", dict(ins, operacion="desconocida")))[
             "veredicto"] == "EQUIVALENTE DÉBIL"),
        ("oro/3: orm_copia_commit → EQUIVALENTE DÉBIL",
         lambda: comparar_oros(v3("o1", normalizado=["orm_copia_commit"]), v3("o2", normalizado=["orm_copia_commit"]))[
             "veredicto"] == "EQUIVALENTE DÉBIL"),
        ("oro/4: orm_valor_de_la_base → EQUIVALENTE DÉBIL",
         lambda: comparar_oros(v3("w1", normalizado=["orm_valor_de_la_base"], f="oro/4"),
                               v3("w2", normalizado=["orm_valor_de_la_base"], f="oro/4"))["veredicto"]
         == "EQUIVALENTE DÉBIL"),
    ]

    def v5(nombre, estado=None, opaco=None, f="oro/5"):
        linea = dict(ll(1, 1))
        if estado:
            linea["estado"] = estado
        if opaco:
            linea["estado_opaco"] = opaco
        return _con_formato(oro(nombre, [linea]), f)
    casos += [
        ("oro/5: el mismo efecto de estado → EQUIVALENTE",
         lambda: comparar_oros(v5("s1", ["global _V: añadido ab12"]), v5("s2", ["global _V: añadido ab12"]))[
             "veredicto"] == "EQUIVALENTE"),
        ("oro/5: un efecto de estado solo en el después → NO EQUIVALENTE",
         lambda: comparar_oros(v5("s3"), v5("s4", ["__defaults__: cambiado 9f00"]))["veredicto"] == "NO EQUIVALENTE"),
        ("oro/5: otro efecto de estado → NO EQUIVALENTE",
         lambda: comparar_oros(v5("s5", ["random: estado cambiado"]), v5("s6", ["os.environ[X]: añadida 01"]))[
             "veredicto"] == "NO EQUIVALENTE"),
        ("oro/5: estado_opaco no se compara pero se cuenta",
         lambda: (lambda r: r["veredicto"] == "EQUIVALENTE" and r["funciones"][0]["llamadas_estado_opaco"] == 1
                  and r["funciones"][0]["estado_opaco"] == ["app"])(
             comparar_oros(v5("s7"), v5("s8", opaco=["app"])))),
        ("oro/4 frente a oro/5 → SIN MEDIR (3)",
         lambda: comparar_oros(v5("s9", f="oro/4"), v5("s10"))["codigo"] == SIN_MEDIR),
        ("oro/6 frente a oro/7 → SIN MEDIR (3)",
         lambda: comparar_oros(v5("s15", f="oro/6"), v5("s16", f="oro/7"))["codigo"] == SIN_MEDIR),
        ("oro/5 frente a oro/6 → SIN MEDIR (3)",
         lambda: comparar_oros(v5("s11"), v5("s12", f="oro/6"))["codigo"] == SIN_MEDIR),
        ("oro/6: un efecto de estado solo en el después → NO EQUIVALENTE",
         lambda: comparar_oros(v5("s13", f="oro/6"), v5("s14", ["global extensiones.USOS: cambiado 01"], f="oro/6"))[
             "veredicto"] == "NO EQUIVALENTE"),
    ]
    autoprueba(casos)


# --------------------------------------------------------------------------------------------- principal

def main(argv: list[str]) -> int:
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

    def op(nombre, defecto=None):
        return argv[argv.index(nombre) + 1] if nombre in argv and argv.index(nombre) + 1 < len(argv) else defecto

    if not op("--antes") or not (op("--despues") or op("--regrabar")):
        print(__doc__)
        return USO
    tolerancia = float(op("--tolerancia")) if op("--tolerancia") else None
    detalle = int(op("--detalle", "20"))
    a = leer_oro(op("--antes"))
    registro = None
    if op("--regrabar"):
        if not op("--destino"):
            salir(USO, "--regrabar necesita --destino (una carpeta del verificador, fuera del proyecto)")
        arbol, destino = Path(op("--regrabar")).resolve(), Path(op("--destino")).resolve()
        if destino == arbol or arbol in destino.parents:
            salir(USO, "--destino no puede estar dentro del árbol del proyecto")
        pdir = dir_plugin(op("--plugin-dir"))
        plugin = op("--plugin", "oro_plugin")
        if not pdir or not (pdir / f"{plugin}.py").is_file():
            salir(FALLO, f"no encuentro el plugin {plugin}.py de la red de pruebas (--plugin-dir, ORO_PLUGIN_DIR o "
                         f"red-de-pruebas/herramientas): la equivalencia por oro queda SIN MEDIR")
        validar_ejecutable(pdir, "--plugin-dir", f"{plugin}.py")      # también la de ORO_PLUGIN_DIR o la hermana
        # oro/3 en adelante: el plugin importa sus módulos hermanos (_trazas_sqlite.py, _comun.py); se ejecutan
        # también, así que pasan la misma comprobación (y su huella, si se declaró)
        fa = formato(a)
        if fa in ("oro/3", "oro/4", "oro/5", "oro/6", "oro/7") and not (pdir / "_trazas_sqlite.py").is_file():
            salir(FALLO, f"el oro del antes es {fa} y la carpeta del plugin no trae _trazas_sqlite.py al lado "
                         f"({pdir}): no se puede regrabar con la misma versión; la equivalencia queda SIN MEDIR")
        for hermano in ("_trazas_sqlite.py", "_comun.py"):
            if (pdir / hermano).is_file():
                validar_ejecutable(pdir / hermano, "--plugin-dir")
        observar = op("--observar") or ",".join(observadas_en_indice(a["indice"]))
        fijar = op("--fijar")
        if fijar is None and isinstance(a["indice"], dict):
            v = a["indice"].get("fijar") or a["indice"].get("fijado") or a["indice"].get("normalizacion")
            fijar = ",".join(v) if isinstance(v, list) else (v or "")
        if not observar:
            salir(USO, "no sé qué funciones observar: el índice del antes no las dice; usa --observar")
        ep = (a["indice"] or {}).get("estado_proceso") if isinstance(a["indice"], dict) else None
        estado_modulos = ",".join(str(m) for m in (ep or {}).get("modulos_extra") or []) if isinstance(ep, dict) else ""
        reg = regrabar(arbol, destino, op("--python", sys.executable), plugin, pdir, observar, fijar or "",
                       float(op("--tope", "1800")), pytest_args, estado_modulos)
        registro = {k: reg[k] for k in ("codigo", "agotado", "segundos", "orden")}
        print(f"regrabación: pytest salió con {reg['codigo']} en {reg['segundos']} s"
              + (" · AGOTÓ EL TOPE" if reg["agotado"] else "") + f" · registro en {destino / 'pytest_regrabar.log'}")
        if reg["agotado"]:
            res = {"veredicto": "NO EQUIVALENTE", "codigo": HALLAZGOS, "funciones": [], "avisos": [
                "la regrabación en el después agotó el tope de tiempo (todo agotó el tiempo)"],
                "regrabacion": registro}
            imprimir({**res, "llamadas_comparadas": 0, "llamadas_debiles": 0, "tolerancia_flotantes": tolerancia})
            if op("--salida"):
                escribir_json(op("--salida"), res)
            return HALLAZGOS
        if reg["codigo"] not in (0, 1, 3):          # 1 = alguna prueba falla (el oro vale); 3 = algo sin grabar
            salir(FALLO, f"pytest no llegó a ejecutar las pruebas (código {reg['codigo']}); mira el registro")
        b = leer_oro(destino)
    else:
        b = leer_oro(op("--despues"))
    res = comparar_oros(a, b, tolerancia, detalle)
    res["fecha"] = ahora_iso()
    res["antes"], res["despues"] = a["carpeta"], b["carpeta"]
    if registro:
        res["regrabacion"] = registro
    imprimir(res)
    if op("--salida"):
        escribir_json(op("--salida"), res)
    return res["codigo"]


if __name__ == "__main__":
    preparar_consola()
    sys.exit(main(sys.argv[1:]))
