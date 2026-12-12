"""Caracterización de seguridad antes de tocar nada (fase 2, S3; §4.C.1): la matriz rol × ruta × método (contrato 6),
las cabeceras de seguridad, las cookies y las respuestas de error TAL COMO SON HOY, y la comparación con lo de después.

  <python del proyecto> caracterizar.py --grabar --seguridad <seg> --raiz <copia> --salida <caracterizacion.json>
                                        [--carpeta <temporal>] [--tope 1800] [--puertos 9046-9049]
                                        [--rellenos <rellenos.json>]
  python caracterizar.py --comparar <antes.json> <despues.json> --salida <comparacion.json>
  python caracterizar.py --autoprueba

--grabar (con el intérprete del PROYECTO, dentro del corte de red, con la base de usar y tirar del adaptador): por
  cada ruta de la aplicación cargada (sin las excluidas de la ficha, los estáticos ni los websockets) y cada rol de la
  ficha, desde la base reiniciada: los usuarios y el recurso que pide la celda (como en_marcha.py), la petición con
  la sesión del rol (las escrituras con el token CSRF que se vea, como la matriz de en_marcha.py: así se mide el
  acceso, no el CSRF) y de la respuesta:
    - código, la ruta de la redirección y si cambió la base (contrato 6);
    - las cabeceras de seguridad (X-Content-Type-Options, X-Frame-Options, Content-Security-Policy,
      Strict-Transport-Security, Referrer-Policy, Permissions-Policy, Cross-Origin-*, Access-Control-*,
      Cache-Control), con los nonces tapados;
    - las cookies que pone (nombre y atributos, sin el valor);
  y las respuestas de error: un 404 inventado (código, si enseña trazas, rutas o SQL, y si es la página de depuración),
  pedido al servidor local si arranca (puertos: --puertos, SEGURIDAD_PUERTOS, el campo «puertos» de la ficha y, al
  final, 9046-9049) y si no al cliente de pruebas.
  Un sufijo de formato conocido (`/x.{format}` de DRF) se rellena con «json»; si la ruta no lo sirve (404, 406), la
  celda sale NO COMPROBADO.
  Una celda que no se puede pedir (sin valor para un parámetro, el adaptador falla) sale en «no_comprobado», nunca
  como «igual».
  --rellenos (S4, campo opcional): cómo rellenar las rutas que la ficha no sabe rellenar, sacado de los pasos de los
  hallazgos (`fuente.reproduccion` con su `preparacion`): {"version": 1, "rellenos": [{"ruta": "/x/{pk}/y",
  "ruta_rellena": "/x/1/y", "preparacion": {"usuarios": [...], "recursos": [...]}, "de": "<id del hallazgo>"}]}.
  Para esa ruta, cada celda crea los usuarios y los recursos de la preparación (más el usuario A del rol de la celda)
  y pide la ruta rellena. La celda lleva «relleno_de» con el hallazgo. Así lo usa el verificador en los dos lados.
--comparar: la lista de lo que cambió entre dos caracterizaciones (celda a celda: código, redirección, cambio de la
  base, cada cabecera, cada cookie, cada error; celdas nuevas o que faltan). Decidir si cada cambio estaba declarado
  lo hace declaracion.py del corrector, con arreglos.json (contrato 7).

La comparación la hace esta herramienta, no el modelo: lo que cambia sale aunque nadie lo busque.

Códigos: 0 todo medido (--comparar: y nada cambió) · 1 --comparar: hay cambios · 2 uso · 3 algo sin medir (celdas o
errores no comprobados en cualquiera de los dos lados; ficha o adaptador que no cargan) · 4 fallo.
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
import time
import urllib.parse
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
if str(AQUI) not in sys.path:
    sys.path.insert(0, str(AQUI))
import marcha_comun as mc  # noqa: E402

VERSION = "0.2.0-s4"
FORMATO = "caracterizacion/1"
CABECERAS = ["x-content-type-options", "x-frame-options", "content-security-policy",
             "content-security-policy-report-only", "strict-transport-security", "referrer-policy",
             "permissions-policy", "cross-origin-opener-policy", "cross-origin-resource-policy",
             "cross-origin-embedder-policy", "access-control-allow-origin", "access-control-allow-credentials",
             "access-control-allow-methods", "access-control-allow-headers", "cache-control"]
RUTA_404 = "/no-existe-caracterizacion-404"
#: partes que se pueden apagar con CARACTERIZAR_SIN=a,b (solo para la autoprueba: demuestra que cada una pesa)
SIN = {x.strip() for x in os.environ.get("CARACTERIZAR_SIN", "").split(",") if x.strip()}


def normalizar_valor(nombre, valor):
    if valor is None:
        return None
    v = re.sub(r"nonce-[A-Za-z0-9+/=_-]+", "nonce-X", str(valor))
    return re.sub(r"\s+", " ", v).strip()


def cookies_de(resp) -> dict:
    out = {}
    for c in resp.set_cookies:
        attrs = {}
        for k, v in sorted(c["atributos"].items()):
            if k in ("expires", "max-age"):
                attrs[k] = True if v is True else ("0" if str(v).strip() in ("0", "Thu, 01 Jan 1970 00:00:00 GMT") else "*")
            else:
                attrs[k] = v if v is True else str(v)
        out[c["nombre"]] = {"atributos": attrs, "borra": not c["valor"]}
    return out


def resumen_respuesta(resp) -> dict:
    loc = resp.ubicacion
    d = {"codigo": resp.codigo, "error": resp.error,
         "redireccion": (urllib.parse.urlsplit(loc).path or "/") if loc else None,
         "cambio_bd": resp.cambio_bd}
    if "cabeceras" not in SIN:
        d["cabeceras"] = {h: normalizar_valor(h, resp.cabecera(h)) for h in CABECERAS if resp.cabecera(h) is not None}
    if "cookies" not in SIN:
        d["cookies"] = cookies_de(resp)
    return d


def token_escritura(ctx, cli, ficha, fila, filas, ruta):
    """(cabeceras, campos) con el token CSRF de la sesión, buscado como en la matriz de en_marcha.py."""
    if ctx.framework == "django":
        return {}, {}
    propia = [ruta] if any(f["ruta"] == fila["ruta"] and f["metodo"] == "GET" for f in filas) else []
    acceso = (ficha.get("acceso") or {}).get("ruta")
    for pg in dict.fromkeys(propia + ([acceso] if acceso else []) + ["/"]):
        pagina = cli.pedir("GET", pg)
        if pagina.codigo == 200:
            campos, cab = mc.token_csrf(pagina.texto, cli.cookies())
            if cab:
                return cab, campos
    return {}, {}


def leer_rellenos(ruta) -> dict:
    """{patrón de ruta: relleno} de --rellenos; ValueError si no se entiende."""
    if not ruta:
        return {}
    d = mc.leer_json(ruta)
    lista = d.get("rellenos") if isinstance(d, dict) else None
    if not isinstance(lista, list):
        raise ValueError("--rellenos: tiene que ser {\"version\": 1, \"rellenos\": [...]}")
    out = {}
    for r in lista:
        if not isinstance(r, dict) or not isinstance(r.get("ruta"), str) or not isinstance(r.get("ruta_rellena"), str) \
                or not r["ruta_rellena"].startswith("/"):
            raise ValueError(f"--rellenos: cada relleno lleva «ruta» y «ruta_rellena» (que empieza por /): {r!r}")
        prep = r.get("preparacion") or {}
        usuarios = [tuple(u) for u in prep.get("usuarios") or [] if isinstance(u, (list, tuple)) and len(u) == 2]
        recursos = []
        for x in prep.get("recursos") or []:
            if isinstance(x, dict) and x.get("recurso"):
                d_ = x.get("dueno")
                recursos.append((x["recurso"], tuple(d_) if isinstance(d_, (list, tuple)) and len(d_) == 2 else None))
        out.setdefault(r["ruta"], {"ruta_rellena": r["ruta_rellena"], "usuarios": usuarios, "recursos": recursos,
                                   "de": r.get("de")})
    return out


def prep_de_relleno(rel: dict, rol: str):
    """La preparación de una celda con un relleno: los usuarios y recursos de los pasos, más el usuario A del rol."""
    usuarios = ([(rol, "A")] if rol != "anonimo" else [])
    for u in rel["usuarios"]:
        if u not in usuarios:
            usuarios.append(u)
    for _, dueno in rel["recursos"]:
        if dueno is not None and dueno not in usuarios:
            usuarios.append(dueno)
    return usuarios, list(rel["recursos"])


def grabar(a) -> int:
    seg = Path(a.seguridad).resolve()
    raiz = Path(a.raiz).resolve()
    t0 = time.time()
    doc = {"version": 1, "formato": FORMATO, "herramienta": f"caracterizar.py {VERSION}",
           "fecha": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "raiz": str(raiz), "celdas": [], "errores": {},
           "no_comprobado": [], "roles": [], "ficha_sha256": mc.sha256_fichero(seg / "proyecto.json")}

    def cerrar(codigo, motivo):
        doc["no_comprobado"].append({"que": "*", "motivo": motivo})
        doc["codigo"] = codigo
        doc["segundos"] = round(time.time() - t0, 2)
        mc.escribir_json(a.salida, doc)
        print(f"NO COMPROBADO: {motivo}\nCódigo {codigo}.")
        return codigo

    try:
        ficha = mc.leer_ficha(seg / "proyecto.json")
    except mc.ErrorFicha as e:
        return cerrar(3, f"ficha: {e}")
    if ficha.get("confirmada") is not True:
        return cerrar(3, "la ficha no está confirmada")
    doc["roles"] = ficha["roles"]
    try:
        rellenos = {} if "rellenos" in SIN else leer_rellenos(getattr(a, "rellenos", None))
    except (OSError, ValueError) as e:
        return cerrar(3, f"rellenos: {e}")
    if rellenos:
        doc["rellenos"] = {k: v.get("de") for k, v in rellenos.items()}
    try:
        puertos = mc.leer_puertos(mc.puertos_por_defecto(ficha, a.puertos))
    except ValueError as e:
        return cerrar(3, f"puertos: {e}")
    doc["puertos"] = [puertos[0], puertos[-1]]
    os.environ[mc.VAR_RAIZ] = str(raiz)
    os.environ["CORTE_RED_PUERTOS_LOCALES"] = ""
    import corte_red
    corte_red.poner()
    import logging
    logging.disable(logging.CRITICAL)
    carpeta = Path(a.carpeta).resolve() if a.carpeta else Path(tempfile.mkdtemp(prefix="caracterizar_"))
    ruta_ad = seg / ficha["adaptador"]
    doc["adaptador_sha256"] = mc.sha256_fichero(ruta_ad)
    ctx = None
    try:
        ad = mc.cargar_adaptador(ruta_ad)
        ctx = mc.Contexto(ad, carpeta)
        ctx.arrancar()
        estado = mc.Estado(ctx)
        filas, _ = mc.enumerar(ctx.app, ctx.framework)
        filas = sorted([f for f in filas if f["tipo"] not in ("estatico", "websocket", "montada")
                        and not mc.excluida(ficha, f["metodo"], f["ruta"])], key=lambda f: (f["ruta"], f["metodo"]))
        if "get_extra" not in SIN:
            # (S4) una ruta que no declara GET también responde a un GET (405, o lo que haga su protección antes): lo
            # que responde es comportamiento, y un arreglo que pone el control delante lo cambia
            con_get = {f["ruta"] for f in filas if f["metodo"] == "GET"}
            extra = []
            for f in filas:
                if f["ruta"] not in con_get and not mc.excluida(ficha, "GET", f["ruta"]):
                    con_get.add(f["ruta"])
                    extra.append(dict(f, metodo="GET", metodo_no_declarado=True, metodo_origen=f["metodo"]))
            filas = sorted(filas + extra, key=lambda f: (f["ruta"], f["metodo"]))
        for fila in filas:
            if time.time() - t0 > a.tope:
                doc["no_comprobado"].append({"que": "celda", "metodo": fila["metodo"], "ruta": fila["ruta"],
                                             "rol": "*", "motivo": "pasó el tope"})
                continue
            for rol in ficha["roles"]:
                celda = {"metodo": fila["metodo"], "ruta": fila["ruta"], "rol": rol}
                if fila.get("metodo_no_declarado"):
                    celda["metodo_no_declarado"] = True
                prep, motivo = mc.preparar_celda(ficha, dict(fila, metodo=fila.get("metodo_origen") or fila["metodo"]), rol)
                relleno = rellenos.get(fila["ruta"]) if prep is None else None
                if relleno is not None:
                    prep = prep_de_relleno(relleno, rol)
                    celda["relleno_de"] = relleno.get("de")
                if prep is None:
                    doc["no_comprobado"].append(dict(celda, que="celda", motivo=motivo))
                    continue
                try:
                    if "reinicio" in SIN:
                        estado.asegurar(*prep) if estado.actual is None else None
                    else:
                        estado.sucio()
                        estado.asegurar(*prep)
                    valores = estado.recursos.get(prep[1][0]) if prep[1] else {}
                    if relleno is not None:
                        ruta, faltan = relleno["ruta_rellena"], []
                    elif "formato" in SIN and [x for x in fila["parametros"] if x.split(":")[0] in mc.SUFIJOS_FORMATO]:
                        ruta, faltan = None, ["format"]
                    else:
                        ruta, faltan = mc.rellenar(fila["ruta"], valores or {})
                    if ruta is None:
                        doc["no_comprobado"].append(dict(celda, que="celda", motivo=f"sin valor para {faltan}"))
                        continue
                    cli = estado.sesion(rol)
                    cab, cuerpo, cuerpo_json = {}, None, None
                    if fila["metodo"] in mc.METODOS_ESCRITURA:
                        cab, campos = token_escritura(ctx, cli, ficha, fila, filas, ruta)
                        if ctx.framework == "fastapi":
                            cuerpo_json = {}
                        else:
                            cuerpo = dict(campos)
                    antes = ctx.huella()
                    resp = cli.pedir(fila["metodo"], ruta, cab, cuerpo, cuerpo_json)
                    cambios = mc.tablas_cambiadas(antes, ctx.huella())
                    resp.cambio_bd = None if cambios is None else bool(cambios)
                except mc.ErrorAdaptador as e:
                    doc["no_comprobado"].append(dict(celda, que="celda", motivo=str(e)))
                    continue
                celda.update(ruta_rellena=ruta, **resumen_respuesta(resp))
                sufijo = [x.split(":")[0] for x in fila["parametros"] if x.split(":")[0] in mc.SUFIJOS_FORMATO and
                          x.split(":")[0] not in (valores or {})]
                if sufijo and resp.codigo in (404, 406):
                    # el sufijo de formato se rellenó con «json» y la ruta no lo sirve: no se sabe qué respondería
                    doc["no_comprobado"].append(dict(celda, que="celda", motivo=f"el sufijo de formato «json» no lo sirve "
                                                     f"la ruta ({resp.codigo}): rellena «{sufijo[0]}» en la ficha"))
                    continue
                if resp.error:
                    doc["no_comprobado"].append(dict(celda, que="celda", motivo=f"error: {resp.error}"))
                doc["celdas"].append(celda)
        if "errores" not in SIN:
            estado.sucio()
            estado.asegurar([], [])
            # el 404 se pide al servidor local (en los puertos de --puertos, SEGURIDAD_PUERTOS, la ficha o 9046-9049),
            # que es lo más parecido al servidor de verdad; si no arranca, al cliente de pruebas
            r, via = None, "cliente"
            servidor = mc.Servidor(ctx.app, ctx.framework, puertos)
            if servidor.arrancar():
                try:
                    r = servidor.pedir("GET", RUTA_404, {}, None, None)
                    via = f"servidor:{servidor.puerto}"
                finally:
                    servidor.parar()
            if r is None or r.error or r.codigo is None:
                r, via = ctx.cliente().pedir("GET", RUTA_404), "cliente"
            doc["via_404"] = via
            if r.error or r.codigo is None:
                doc["no_comprobado"].append({"que": "error", "ruta": RUTA_404, "motivo": f"sin respuesta: {r.error}"})
            else:
                doc["errores"][RUTA_404] = {"codigo": r.codigo, "trazas": mc.marcas_de_traza(r.texto),
                                            "depuracion": mc.es_depuracion_django(r.texto) or mc.es_consola_werkzeug(r),
                                            **({"cabeceras": {h: normalizar_valor(h, r.cabecera(h)) for h in CABECERAS
                                                              if r.cabecera(h) is not None}}
                                               if "cabeceras" not in SIN else {})}
        if ctx.huella() is None:
            doc["no_comprobado"].append({"que": "cambio_bd", "motivo": "sin SQLite en la carpeta temporal ni huella_bd() "
                                         "del adaptador: el cambio de la base no se mide"})
    except mc.ErrorAdaptador as e:
        return cerrar(3, f"adaptador: {e}")
    finally:
        if ctx is not None:
            ctx.cerrar()
        corte_red.quitar()
        if not a.carpeta:
            shutil.rmtree(carpeta, ignore_errors=True)
    doc["salidas_cortadas"] = [{"via": b.get("que"), "destino": str(b.get("destino"))} for b in corte_red.BLOQUEADOS]
    doc["codigo"] = 3 if doc["no_comprobado"] else 0
    doc["segundos"] = round(time.time() - t0, 2)
    mc.escribir_json(a.salida, doc)
    print(f"{len(doc['celdas'])} celdas, {len(doc['errores'])} errores, {len(doc['no_comprobado'])} sin comprobar · "
          f"{doc['segundos']} s → {a.salida}")
    print("Código 0: todo medido." if doc["codigo"] == 0 else "Código 3: algo quedó sin medir (no_comprobado).")
    return doc["codigo"]


# ----------------------------------------------------------------------------------------------------------------
def clave(c) -> str:
    return f"{c['metodo']} {c['ruta']} · {c['rol']}"


def comparar_docs(antes: dict, despues: dict) -> dict:
    cambios, sin_medir = [], []
    A = {clave(c): c for c in antes.get("celdas", [])}
    B = {clave(c): c for c in despues.get("celdas", [])}
    nc_a = {f"{x.get('metodo')} {x.get('ruta')} · {x.get('rol')}" for x in antes.get("no_comprobado", [])}
    nc_b = {f"{x.get('metodo')} {x.get('ruta')} · {x.get('rol')}" for x in despues.get("no_comprobado", [])}
    for k in sorted(set(A) | set(B)):
        a, b = A.get(k), B.get(k)
        base = {"metodo": (a or b)["metodo"], "ruta": (a or b)["ruta"], "rol": (a or b)["rol"]}
        if a is None or b is None:
            lado_nc = (nc_a if a is None else nc_b)
            if k in lado_nc:
                sin_medir.append(dict(base, motivo=f"sin comprobar {'antes' if a is None else 'después'}"))
            else:
                cambios.append(dict(base, tipo="celda", campo="existe", antes=a is not None, despues=b is not None))
            continue
        if a.get("error") or b.get("error"):
            sin_medir.append(dict(base, motivo=f"error de la aplicación: {a.get('error') or b.get('error')}"))
            continue
        for campo in ("codigo", "redireccion", "cambio_bd"):
            if campo == "cambio_bd" and (a.get(campo) is None or b.get(campo) is None):
                continue
            if a.get(campo) != b.get(campo):
                cambios.append(dict(base, tipo="matriz", campo=campo, antes=a.get(campo), despues=b.get(campo)))
        ca, cb = a.get("cabeceras") or {}, b.get("cabeceras") or {}
        for h in sorted(set(ca) | set(cb)):
            if ca.get(h) != cb.get(h):
                cambios.append(dict(base, tipo="cabecera", nombre=h, antes=ca.get(h), despues=cb.get(h)))
        ka, kb = a.get("cookies") or {}, b.get("cookies") or {}
        for n in sorted(set(ka) | set(kb)):
            if ka.get(n) != kb.get(n):
                cambios.append(dict(base, tipo="cookie", nombre=n, antes=ka.get(n), despues=kb.get(n)))
    ea, eb = antes.get("errores") or {}, despues.get("errores") or {}
    for ruta in sorted(set(ea) | set(eb)):
        if ruta not in ea or ruta not in eb:
            sin_medir.append({"metodo": "GET", "ruta": ruta, "rol": "anonimo", "motivo": "error sin medir en un lado"})
            continue
        for campo in sorted(set(ea[ruta]) | set(eb[ruta])):
            if ea[ruta].get(campo) != eb[ruta].get(campo):
                cambios.append({"metodo": "GET", "ruta": ruta, "rol": "anonimo", "tipo": "error", "campo": campo,
                                "antes": ea[ruta].get(campo), "despues": eb[ruta].get(campo)})
    vistos = set()
    for lado, d in (("antes", antes), ("despues", despues)):
        for x in d.get("no_comprobado", []):
            if x.get("que") in ("*", "cambio_bd"):
                sin_medir.append({"metodo": "*", "ruta": "*", "rol": "*", "motivo": f"{lado}: {x.get('motivo')}"})
            elif x.get("que") == "celda":
                # una celda que no se pudo pedir no se compara: no es «igual», es «sin medir»
                k = (x.get("metodo"), x.get("ruta"), x.get("rol"))
                if k not in vistos:
                    vistos.add(k)
                    sin_medir.append({"metodo": k[0], "ruta": k[1], "rol": k[2],
                                      "motivo": f"celda sin comprobar ({lado}): {x.get('motivo')}"})
    if antes.get("formato") != FORMATO or despues.get("formato") != FORMATO:
        sin_medir.append({"metodo": "*", "ruta": "*", "rol": "*", "motivo": "formato desconocido en un lado"})
    if antes.get("ficha_sha256") != despues.get("ficha_sha256"):
        sin_medir.append({"metodo": "*", "ruta": "*", "rol": "*", "motivo": "la ficha no es la misma en los dos lados"})
    return {"cambios": cambios, "sin_medir": sin_medir}


def comparar(a) -> int:
    antes, despues = mc.leer_json(a.comparar[0]), mc.leer_json(a.comparar[1])
    r = comparar_docs(antes, despues)
    codigo = 3 if r["sin_medir"] else (1 if r["cambios"] else 0)
    doc = {"version": 1, "formato": "comparacion_caracterizacion/1", "herramienta": f"caracterizar.py {VERSION}",
           "antes": str(Path(a.comparar[0]).resolve()), "despues": str(Path(a.comparar[1]).resolve()), **r,
           "codigo": codigo}
    mc.escribir_json(a.salida, doc)
    for c in r["cambios"][:80]:
        que = c.get("campo") or c.get("nombre")
        print(f"  CAMBIA  {c['tipo']:8} {c['metodo']} {c['ruta']} · {c['rol']} · {que}: {c['antes']!r} → {c['despues']!r}")
    for c in r["sin_medir"][:40]:
        print(f"  SIN MEDIR {c['metodo']} {c['ruta']} · {c['rol']}: {c['motivo']}")
    print(f"{len(r['cambios'])} cambios, {len(r['sin_medir'])} sin medir → {a.salida}")
    return codigo


# ----------------------------------------------------------------------------------------------------------------
def autoprueba() -> int:
    import prueba_ataque as pa
    bien, mal = [], []

    def ver(nombre, cond, detalle=""):
        (bien if cond else mal).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {str(detalle)[-1500:]}"), flush=True)

    base = Path(tempfile.mkdtemp(prefix="autoprueba_caracterizar_"))
    py = sys.executable

    def lanzar(*args, arreglos="", sin=""):
        e = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", MINI_ARREGLOS=arreglos,
                 CARACTERIZAR_SIN=sin)
        r = subprocess.run([py, str(Path(__file__).resolve()), *map(str, args)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=e, timeout=600)
        return r.returncode, r.stdout + r.stderr

    try:
        d = base / "app"
        (d / "seguridad").mkdir(parents=True)
        (d / "mini_app.py").write_bytes(pa.textwrap.dedent(pa.APP).encode("utf-8"))
        (d / "seguridad" / "adaptador_seguridad.py").write_bytes(pa.textwrap.dedent(pa.ADAPTADOR).encode("utf-8"))
        (d / "seguridad" / "proyecto.json").write_text(json.dumps(pa.FICHA), encoding="utf-8")
        seg = d / "seguridad"

        def grabar_(nombre, arreglos="", sin=""):
            c, s = lanzar("--grabar", "--seguridad", seg, "--raiz", d, "--salida", base / nombre, arreglos=arreglos,
                          sin=sin)
            return c, s, (mc.leer_json(base / nombre) if (base / nombre).exists() else {})

        c1, s1, d1 = grabar_("a1.json")
        c2, s2, d2 = grabar_("a2.json")
        ver("grabar hoy: celdas de todas las rutas y roles, código 0", c1 == 0 and len(d1.get("celdas", [])) >= 12, s1)
        ver("dos grabaciones seguidas: misma caracterización (determinista)",
            json.dumps(d1.get("celdas"), sort_keys=True) == json.dumps(d2.get("celdas"), sort_keys=True) and
            d1.get("errores") == d2.get("errores"))
        c, s = lanzar("--comparar", base / "a1.json", base / "a2.json", "--salida", base / "cmp0.json")
        ver("comparar dos grabaciones de hoy: 0 cambios, código 0", c == 0, s)
        celdas = {(c["ruta"], c["rol"]): c for c in d1.get("celdas", [])}
        ver("un sufijo de formato (/api/estado.{format}) se rellena con «json» y la celda se mide",
            celdas.get(("/api/estado.{format}", "anonimo"), {}).get("ruta_rellena") == "/api/estado.json" and
            celdas[("/api/estado.{format}", "anonimo")].get("codigo") == 200, sorted(celdas)[:6])
        _, _, dv = grabar_("v.json", arreglos="viejo")
        ver("si la ruta no sirve «json» (/api/viejo.{format}: 404), la celda sale NO COMPROBADO, no como un 404 medido",
            not any(c["ruta"] == "/api/viejo.{format}" for c in dv.get("celdas", [])) and
            any(x.get("ruta") == "/api/viejo.{format}" and "sufijo" in x.get("motivo", "")
                for x in dv.get("no_comprobado", [])), dv.get("no_comprobado"))
        ver("el 404 se pidió al servidor local", str(d1.get("via_404", "")).startswith("servidor:"), d1.get("via_404"))
        _, _, df = grabar_("f.json", sin="formato")
        ver("rompe la parte «formato»: sin rellenar el sufijo, la celda queda sin medir (el caso cae)",
            not any(c["ruta"] == "/api/estado.{format}" for c in df.get("celdas", [])))
        c, s, dp = (lambda r: (r[0], r[1], mc.leer_json(base / "p.json") if (base / "p.json").exists() else {}))(
            lanzar("--grabar", "--seguridad", seg, "--raiz", d, "--salida", base / "p.json", "--puertos", "9041-9043"))
        ver("--puertos 9041-9043: el 404 va a uno de esos puertos", str(dp.get("via_404", "")).split(":")[-1] in
            ("9041", "9042", "9043") and dp.get("puertos") == [9041, 9043], dp.get("via_404"))
        c, s = lanzar("--grabar", "--seguridad", seg, "--raiz", d, "--salida", base / "q.json", "--puertos", "uno")
        ver("--puertos que no se entiende: código 2", c == 2, s)
        nc = {"que": "celda", "metodo": "POST", "ruta": "/x/{id}", "rol": "usuario", "motivo": "sin valor para id"}
        r_nc = comparar_docs(dict(d1, no_comprobado=[nc]), dict(d2, no_comprobado=[nc]))
        ver("una celda sin comprobar en los dos lados no cuenta como «igual»: sale sin medir",
            any(x["ruta"] == "/x/{id}" for x in r_nc["sin_medir"]), r_nc["sin_medir"])
        c3, s3, _ = grabar_("b.json", arreglos="acceso,xfo,samesite,traza")
        c, s = lanzar("--comparar", base / "a1.json", base / "b.json", "--salida", base / "cmp1.json")
        cmp1 = mc.leer_json(base / "cmp1.json")
        tipos = {(x["tipo"], x["ruta"], x["rol"], x.get("campo") or x.get("nombre")) for x in cmp1["cambios"]}
        ver("tras los arreglos: código 1 con cambios", c == 1, s)
        ver("matriz: GET /privado · anonimo cambia de código", ("matriz", "/privado", "anonimo", "codigo") in tipos, tipos)
        ver("matriz: GET /privado · usuario NO cambia", ("matriz", "/privado", "usuario", "codigo") not in tipos)
        ver("cabeceras: X-Frame-Options nueva en las celdas", ("cabecera", "/", "anonimo", "x-frame-options") in tipos)
        ver("cookies: la cookie de sesión cambia de atributos", ("cookie", "/preferencia", "anonimo", "session") in tipos,
            tipos)
        ver("errores: el 404 deja de enseñar la ruta del servidor", ("error", RUTA_404, "anonimo", "trazas") in tipos)
        # cada parte apagada hace caer un caso
        for parte, buscado in (("cabeceras", ("cabecera", "/", "anonimo", "x-frame-options")),
                               ("cookies", ("cookie", "/preferencia", "anonimo", "session")),
                               ("errores", ("error", RUTA_404, "anonimo", "trazas"))):
            grabar_(f"a_{parte}.json", sin=parte)
            grabar_(f"b_{parte}.json", arreglos="acceso,xfo,samesite,traza", sin=parte)
            lanzar("--comparar", base / f"a_{parte}.json", base / f"b_{parte}.json", "--salida", base / f"c_{parte}.json")
            cmpx = mc.leer_json(base / f"c_{parte}.json")
            t = {(x["tipo"], x["ruta"], x["rol"], x.get("campo") or x.get("nombre")) for x in cmpx["cambios"]}
            ver(f"rompe la parte «{parte}»: sin ella, el cambio no se ve (el caso cae)", buscado not in t)
        # sin reinicio entre celdas: el IDOR... la celda de la nota pide un recurso que ya no está o sí: no determinista
        _, _, dr1 = grabar_("r1.json", sin="reinicio")
        ver("rompe la parte «reinicio»: sin reiniciar la base entre celdas, la celda de la nota del anónimo ya no "
            "se pide desde un estado limpio (cambia lo que se graba)",
            json.dumps(dr1.get("celdas"), sort_keys=True) != json.dumps(d1.get("celdas"), sort_keys=True))
        # sin medir: un adaptador que no carga
        (seg / "adaptador_seguridad.py").write_text("raise RuntimeError('roto')\n", encoding="utf-8")
        c, s, dx = grabar_("x.json")
        ver("adaptador que no carga: código 3 con el motivo", c == 3 and dx.get("no_comprobado"), s)
        c, s = lanzar("--comparar", base / "a1.json", base / "x.json", "--salida", base / "cmpx.json")
        ver("comparar con un lado sin medir: código 3 (nunca «igual»)", c == 3, s)
        # S4: --rellenos con los pasos de un hallazgo para una ruta que la ficha no sabe rellenar
        (seg / "adaptador_seguridad.py").write_bytes(pa.textwrap.dedent(pa.ADAPTADOR).encode("utf-8"))
        ficha_sin = dict(pa.FICHA, recursos_con_dueno=[])
        (seg / "proyecto.json").write_text(json.dumps(ficha_sin), encoding="utf-8")
        rel = base / "rellenos.json"
        rel.write_text(json.dumps({"version": 1, "rellenos": [{
            "ruta": "/notas/{nid}", "ruta_rellena": "/notas/1", "de": "idor_lectura:GET:/notas/{nid}:usuario",
            "preparacion": {"usuarios": [["usuario", "A"]], "recursos": [{"recurso": "nota", "dueno": ["usuario", "A"]}]}}]}),
            encoding="utf-8")
        c, s, dn = (lambda r: (r[0], r[1], mc.leer_json(base / "n.json") if (base / "n.json").exists() else {}))(
            lanzar("--grabar", "--seguridad", seg, "--raiz", d, "--salida", base / "n.json"))
        ver("sin --rellenos, la ruta que la ficha no sabe rellenar queda sin comprobar",
            any(x.get("ruta") == "/notas/{nid}" for x in dn.get("no_comprobado", [])), dn.get("no_comprobado"))
        c, s, dr = (lambda r: (r[0], r[1], mc.leer_json(base / "nr.json") if (base / "nr.json").exists() else {}))(
            lanzar("--grabar", "--seguridad", seg, "--raiz", d, "--salida", base / "nr.json", "--rellenos", rel))
        celda_u = [x for x in dr.get("celdas", []) if x["ruta"] == "/notas/{nid}" and x["rol"] == "usuario"]
        ver("con --rellenos: la celda se pide con la ruta rellena y la preparación de los pasos (el dueño lee: 200)",
            celda_u and celda_u[0].get("ruta_rellena") == "/notas/1" and celda_u[0].get("codigo") == 200 and
            celda_u[0].get("relleno_de") and c == 0, (c, s[-600:], celda_u))
        c, s, drs = (lambda r: (r[0], r[1], mc.leer_json(base / "ns.json") if (base / "ns.json").exists() else {}))(
            lanzar("--grabar", "--seguridad", seg, "--raiz", d, "--salida", base / "ns.json", "--rellenos", rel,
                   sin="rellenos"))
        ver("rompe la parte «rellenos»: sin ella, la celda vuelve a quedar sin comprobar (el caso cae)",
            not any(x["ruta"] == "/notas/{nid}" for x in drs.get("celdas", [])))
        (base / "mal.json").write_text(json.dumps({"rellenos": [{"ruta": "/x"}]}), encoding="utf-8")
        c, s = lanzar("--grabar", "--seguridad", seg, "--raiz", d, "--salida", base / "nm.json", "--rellenos",
                      base / "mal.json")
        ver("--rellenos mal formado: código 3 con el motivo", c == 3 and "rellenos" in s, s[-300:])
        # S4: una ruta que solo acepta POST también se pide con GET (la celda dice que el método no está declarado)
        (seg / "proyecto.json").write_text(json.dumps(pa.FICHA), encoding="utf-8")
        app_txt = (d / "mini_app.py").read_text(encoding="utf-8")
        (d / "mini_app.py").write_text(app_txt + '\n@app.post("/solo-post")\ndef solo_post():\n    return "vale"\n',
                                       encoding="utf-8")
        _, _, dg = grabar_("g.json")
        _, _, dgs = grabar_("gs.json", sin="get_extra")
        (d / "mini_app.py").write_text(app_txt, encoding="utf-8")
        ver("S4: la ruta solo POST tiene también su celda GET (405), marcada metodo_no_declarado",
            any(c["ruta"] == "/solo-post" and c["metodo"] == "GET" and c.get("metodo_no_declarado") and
                c.get("codigo") == 405 for c in dg.get("celdas", [])), [c for c in dg.get("celdas", [])
                                                                      if c["ruta"] == "/solo-post"])
        ver("rompe la parte «get_extra»: sin ella, no hay celda GET de esa ruta (el caso cae)",
            not any(c["ruta"] == "/solo-post" and c["metodo"] == "GET" for c in dgs.get("celdas", [])))
        c, _ = lanzar()
        ver("sin argumentos: código 2", c == 2)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print(f"autoprueba de caracterizar: {len(bien)} bien, {len(mal)} mal")
    print("autoprueba de caracterizar:", "BIEN" if not mal else f"FALLA ({len(mal)})")
    return 0 if not mal else 4


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--grabar", action="store_true")
    ap.add_argument("--comparar", nargs=2, metavar=("ANTES", "DESPUES"))
    ap.add_argument("--autoprueba", action="store_true")
    ap.add_argument("--seguridad")
    ap.add_argument("--raiz")
    ap.add_argument("--salida")
    ap.add_argument("--carpeta")
    ap.add_argument("--tope", type=float, default=1800)
    ap.add_argument("--rellenos", default=None)
    ap.add_argument("--puertos", default=None,
                    help="puertos del servidor local (para el 404); sin él: SEGURIDAD_PUERTOS (o ATAQUE_PUERTOS), el "
                         "campo «puertos» de la ficha y, al final, 9046-9049")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if a.puertos is not None:
        try:
            mc.leer_puertos(a.puertos)
        except ValueError as e:
            print(f"--puertos: {e}", file=sys.stderr)
            return 2
    if a.grabar:
        if not (a.seguridad and a.raiz and a.salida):
            print("--grabar necesita --seguridad, --raiz y --salida", file=sys.stderr)
            return 2
        if not Path(a.seguridad).is_dir() or not Path(a.raiz).is_dir():
            print("--seguridad y --raiz tienen que ser carpetas", file=sys.stderr)
            return 2
        return grabar(a)
    if a.comparar:
        if not a.salida:
            print("--comparar necesita --salida", file=sys.stderr)
            return 2
        return comparar(a)
    ap.print_usage()
    print("elige --grabar, --comparar o --autoprueba", file=sys.stderr)
    return 2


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
