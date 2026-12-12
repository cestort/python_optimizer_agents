"""Pruebas de ataque de los hallazgos elegidos (fase 2, S3; contrato 9): las genera de `fuente.reproduccion`, comprueba
las que escribe el modelo y las ejecuta contra una copia.

  python prueba_ataque.py --generar --seguridad <seg> (--hallazgos id1,id2 | --decisiones <decisiones.json>)
                          [--forzar]
  python prueba_ataque.py --comprobar --seguridad <seg> --raiz <copia> --python <python del proyecto>
                          [--lib <lib_pruebas>] [--solo f1.py,f2.py] [--tope 300]
  python prueba_ataque.py --correr --prueba <seg>/ataques/test_ataque_x.py --raiz <árbol> --python <py>
                          [--salida res.json] [--lib <lib>] [--puertos 9046-9049]
  python prueba_ataque.py --sin-prueba --seguridad <seg> --hallazgo <id> --demostracion escaner|pendiente_s6
                          --motivo "<por qué no lleva prueba de ataque>"
  python prueba_ataque.py --autoprueba

--sin-prueba: apunta en `<seg>/ataques/sin_prueba.json` un hallazgo elegido que NO lleva prueba de ataque, con su
  motivo: «escaner» (el camino de producción no lo enseña: una dependencia con la versión buena ya instalada, una
  configuración que el adaptador fija; solo para hallazgos de un escáner) o «pendiente_s6» (su arreglo es un ajuste
  del §6 sin confirmar). Para «escaner» guarda lo que hay que repetir: la orden del escáner, la herramienta, la regla
  y el id que tiene que desaparecer. --comprobar lo valida y ataques.json lo referencia con su huella; un elegido de
  decisiones.json sin prueba válida ni entrada aquí sale SIN CUBRIR (3).
Puertos del servidor local de las pruebas: --puertos; si no, SEGURIDAD_PUERTOS (o ATAQUE_PUERTOS); si no, el campo
  opcional «puertos» de la ficha; y solo al final 9046-9049.
Toda escritura de una prueba (formulario, JSON o multipart) con sesión de cookie lleva el token CSRF de su sesión: las
  generadas por su paso y las escritas a mano por el cliente de apoyo_ataque. La única excepción es el ataque de la
  prueba del propio CSRF.

--generar (Python de las herramientas): por cada hallazgo elegido de en_marcha.py con `fuente.reproduccion` escribe
  `<seg>/ataques/test_ataque_<id_saneado>.py` con:
    - la cabecera fija del contrato 9 en el docstring (id, categoria, propiedad, origen: reproduccion);
    - el camino de producción: la aplicación sale de `aplicacion()` del adaptador de la ficha (apoyo_ataque.Ataque);
    - lo normal antes que lo peligroso (el dueño ve su recurso, el rol con permiso pasa el control, la página sigue
      respondiendo, un destino local se sigue usando…) y la aserción limitada a la propiedad;
  y copia al lado apoyo_ataque.py, marcha_comun.py, corte_red.py y un pytest.ini propio. Los hallazgos estáticos, de
  la lectura o de una comprobación sin plantilla salen en «a_mano»: los escribe el modelo con la misma forma.
  No pisa una prueba que ya existe (sin --forzar).
--comprobar (con el Python del PROYECTO para las pruebas): cada `test_ataque_*.py` de `<seg>/ataques/`:
    - estático: cabecera completa y con un id de los hallazgos, una sola prueba, usa `Ataque(...)`, comprueba lo
      normal (`.normal(`) antes que la propiedad (`.propiedad(`), no importa módulos del proyecto (la función suelta),
      sin skip/xfail y sin un try que se trague la aserción de la propiedad;
    - en marcha, contra la copia de hoy: tiene que FALLAR POR LA PROPIEDAD, con la señal de llegada (lo normal visto y
      la aserción de la propiedad alcanzada). Pasar hoy, fallar en lo normal o un error (importación, adaptador,
      arranque, una respuesta que no se pudo medir) no valen como «falla hoy».
  Escribe `<seg>/ataques/ataques.json` con cada prueba, su hallazgo, su huella SHA-256 (sin los CR) y el resultado de
  hoy, más las huellas del apoyo copiado. Si el corrector cambia una prueba, cambia la huella.
--correr: una prueba contra un árbol (lo usa tres_pasos.py del corrector). Resultado: `falla_propiedad`, `pasa`,
  `falla_normal`, `pasa_sin_senal` o `error`, con el motivo.

Las pruebas corren con `cwd` = el árbol, `SEGURIDAD_RAIZ` = el árbol, `-c <seg>/ataques/pytest.ini` (ni el pytest.ini
ni el conftest del proyecto), `-p no:cacheprovider -p no:randomly`, sin bytecode, dentro del corte de red y con la
base de usar y tirar del adaptador.

Códigos: 0 bien (todas válidas; --correr: el resultado está en la salida) · 1 alguna prueba no vale (pasa hoy, falla
en lo normal, sin cabecera, sin lo normal, importa el proyecto…) · 2 uso · 3 alguna sin medir (error al ejecutarla,
ficha o adaptador que no cargan) o hallazgos sin plantilla al generar · 4 fallo de la herramienta.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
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
if str(AQUI) not in sys.path:
    sys.path.insert(0, str(AQUI))
import marcha_comun as mc  # noqa: E402

VERSION = "0.1.0-s3"
APOYO = ["apoyo_ataque.py", "marcha_comun.py", "corte_red.py"]
INI = "[pytest]\naddopts =\npython_files = test_ataque_*.py\npython_functions = test_*\n"
FICHEROS_HALLAZGOS = ["en_marcha.json", "hallazgos_todos.json", "lectura.json"]
CAMPOS_CABECERA = ("id", "categoria", "propiedad", "origen")
ORIGENES = ("reproduccion", "modelo")
ESPERADOS = ("codigo", "contiene", "no_contiene", "ubicacion_contiene", "cabecera_falta", "cabecera_contiene",
             "cookie_sin", "cookie_legible", "cambia_bd")
#: partes que se pueden apagar con PRUEBA_ATAQUE_SIN=a,b (solo para la autoprueba: demuestra que cada una pesa)
SIN = {x.strip() for x in os.environ.get("PRUEBA_ATAQUE_SIN", "").split(",") if x.strip()}


def sha256_lf(ruta) -> str:
    return hashlib.sha256(Path(ruta).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def sanear(hid: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", hid).strip("_").lower()[:70]
    return f"{s}_{hashlib.sha1(hid.encode('utf-8')).hexdigest()[:6]}"


def leer_hallazgos(seg: Path) -> dict:
    out = {}
    for nombre in FICHEROS_HALLAZGOS:
        p = seg / nombre
        if not p.exists():
            continue
        try:
            datos = mc.leer_json(p)
        except (OSError, ValueError):
            continue
        for h in (datos.get("hallazgos") or []) if isinstance(datos, dict) else []:
            if isinstance(h, dict) and h.get("id") and h["id"] not in out:
                out[h["id"]] = h
    return out


def elegidos_de(a) -> list:
    if a.hallazgos:
        return [x.strip() for x in a.hallazgos.split(",") if x.strip()]
    d = mc.leer_json(a.decisiones)
    el = d.get("elegidos") if isinstance(d, dict) else None
    if not isinstance(el, list):
        raise ValueError("decisiones sin la lista «elegidos»")
    return [str(x) for x in el]


# ----------------------------------------------------------------------------------------------------------------
# Generar: una plantilla por comprobación
# ----------------------------------------------------------------------------------------------------------------
def limpio(paso: dict, **cambios) -> dict:
    p = {k: v for k, v in paso.items() if k not in ESPERADOS}
    p.update(cambios)
    return p


def vivo(ficha: dict):
    """Un paso que dice que la aplicación sigue respondiendo: la primera ruta pública GET sin parámetros, la del
    acceso o la portada."""
    for e in ficha.get("rutas_publicas") or []:
        if mc.coincide_metodo(e.get("metodo", "*"), "GET") and "{" not in e["ruta"] and "*" not in e["ruta"]:
            ruta = e["ruta"]
            break
    else:
        acc = ficha.get("acceso") or {}
        ruta = acc.get("ruta") or "/"
    return {"rol": "anonimo", "usuario": "A", "metodo": "GET", "ruta": ruta, "cabeceras": {}, "cuerpo": None,
            "csrf": False}


def paginas_token(ficha, ruta) -> list:
    acc = (ficha.get("acceso") or {}).get("ruta")
    return list(dict.fromkeys([ruta.split("?")[0]] + ([acc] if acc else []) + ["/"]))


VACIA = {"usuarios": [], "recursos": []}


def con_token(paso: dict, ficha: dict) -> dict:
    """Una escritura de una prueba de acceso o de IDOR lleva el token CSRF de su propia sesión (si lo hay): la prueba mide
    el permiso, no el CSRF. Sin él, el arreglo del CSRF taparía el del acceso y los tres pasos no los separarían."""
    if paso.get("metodo") in mc.METODOS_ESCRITURA:
        paso = dict(paso, csrf=True, pagina_token=paginas_token(ficha, paso["ruta"]))
        if paso.get("cuerpo") is None and paso.get("cuerpo_json") is None:
            paso["cuerpo"] = {}
    return paso


def plan(h: dict, ficha: dict):
    """(propiedad, constantes, cuerpo de la prueba) para el hallazgo, o (None, motivo, None) si no hay plantilla. Toda
    escritura de la prueba lleva el token CSRF de su sesión (formulario o JSON), salvo SIN_TOKEN, que es el ataque de la
    prueba del propio CSRF: sin eso, el arreglo del CSRF de la misma aplicación tapa el del fallo que se mide."""
    propiedad, K, cuerpo = _plan(h, ficha)
    if propiedad is None or "token" in SIN:
        return propiedad, K, cuerpo
    for clave, valor in list(K.items()):
        if clave == "SIN_TOKEN":
            continue
        if isinstance(valor, dict) and valor.get("metodo"):
            K[clave] = con_token(valor, ficha)
        elif isinstance(valor, list) and valor and all(isinstance(x, dict) and x.get("metodo") for x in valor):
            K[clave] = [con_token(x, ficha) for x in valor]
    return propiedad, K, cuerpo


def _plan(h: dict, ficha: dict):
    comp = h.get("categoria")
    f = h.get("fuente") or {}
    pasos = f.get("reproduccion") or []
    prep = f.get("preparacion") or VACIA
    if not pasos or not isinstance(pasos, list):
        return None, "sin fuente.reproduccion", None
    s = pasos[-1]
    metodo, patron, rol = h.get("metodo") or s.get("metodo"), h.get("ruta") or s.get("ruta"), h.get("rol") or s.get("rol")
    K = {"PREPARACION": prep}
    if comp in ("acceso_anonimo", "acceso_rol"):
        K["ATAQUE"] = con_token(limpio(s, **({"cambia_bd": True} if metodo in mc.METODOS_ESCRITURA else {})), ficha)
        K["RUTA"] = s["ruta"]
        esp, permitidos = mc.esperado(ficha, metodo, patron)
        candidatos = (permitidos if esp == "roles" else list(ficha["roles"][1:]) if esp is None else [])
        candidatos = [r for r in candidatos if r != rol and r != "anonimo"]
        if candidatos:
            otro = candidatos[0]
            params = re.findall(r"\{([^{}]+)\}", patron)
            celda, _ = mc.preparar_celda(ficha, {"metodo": metodo, "ruta": patron, "parametros": params}, otro)
            if celda is None:
                return None, f"no sé rellenar {patron} para el rol {otro}", None
            usuarios, recursos = celda
            normal = con_token(limpio(s, rol=otro, usuario="A"), ficha)
            if params:
                rec, dueno = recursos[0]
                normal["rellenar"] = {"patron": patron, "recurso": rec, "dueno": list(dueno) if dueno else None,
                                      "consulta": s["ruta"].partition("?")[2]}
            K["PREP_NORMAL"] = mc.preparacion(usuarios, recursos)
            K["NORMAL"] = normal
            linea_normal = (f"r = a.escenario(PREP_NORMAL, [NORMAL])[-1]\n"
                            f"a.normal(aa.pasa_control(r, a.ficha, RUTA), {f'el rol {otro}, que tiene permiso, pasa el control de acceso en {metodo} {patron}'!r})")
        else:
            K["VIVO"] = vivo(ficha)
            linea_normal = ("r = a.escenario({'usuarios': [], 'recursos': []}, [VIVO])[-1]\n"
                            "a.normal(aa.responde(r), 'la aplicación sigue respondiendo (ningún rol de la ficha tiene "
                            "permiso en esta ruta)')")
        quien = "un anónimo" if rol == "anonimo" else f"el rol {rol}"
        propiedad = f"{quien} no entra en {metodo} {patron}"
        cuerpo = (linea_normal + "\n"
                  "r = a.escenario(PREPARACION, [ATAQUE])[-1]\n"
                  f"a.propiedad(not aa.entra(r, a.ficha, RUTA), {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "idor_lectura":
        if len(pasos) < 2:
            return None, "IDOR de lectura sin el paso del dueño", None
        K["PASO_A"], K["PASO_B"] = limpio(pasos[0]), limpio(pasos[1])
        K["MARCAS"] = [m for m in (pasos[1].get("contiene") or []) if m]
        propiedad = f"el usuario B ({rol}) no recibe el recurso que creó el usuario A en {metodo} {patron}"
        cuerpo = ("ra, rb = a.escenario(PREPARACION, [PASO_A, PASO_B])\n"
                  "a.normal(aa.entra(ra, a.ficha) and aa.contiene(ra, MARCAS), 'el dueño (A) lee su recurso')\n"
                  f"a.propiedad(not aa.recibe_recurso_ajeno(rb, ra, MARCAS, a.ficha), {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "idor_escritura":
        K["PASO_A"] = con_token(limpio(s, usuario="A"), ficha)
        K["PASO_B"] = con_token(limpio(s, usuario="B", cambia_bd=True), ficha)
        propiedad = f"el usuario B ({rol}) no cambia ni borra el recurso del usuario A con {metodo} {patron}"
        cuerpo = ("r = a.escenario(PREPARACION, [PASO_A])[-1]\n"
                  "a.normal(aa.pasa_control(r, a.ficha), 'el dueño (A) pasa el control sobre su propio recurso')\n"
                  "r = a.escenario(PREPARACION, [PASO_B])[-1]\n"
                  f"a.propiedad(not aa.entra(r, a.ficha) and r.cambio_bd is not True, {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "csrf":
        K["SIN_TOKEN"] = limpio(s, cambia_bd=True)
        con = limpio(s, csrf=True, cabeceras={k: v for k, v in (s.get("cabeceras") or {}).items() if k.lower() != "origin"})
        con["pagina_token"] = paginas_token(ficha, s["ruta"])
        if con.get("cuerpo") is None and con.get("cuerpo_json") is None:
            con["cuerpo"] = {}
        K["CON_TOKEN"] = con
        propiedad = (f"{metodo} {patron} con la sesión de {rol}, sin token CSRF y con un Origin ajeno, no se acepta "
                     "ni cambia la base")
        cuerpo = ("r = a.escenario(PREPARACION, [CON_TOKEN])[-1]\n"
                  "a.normal(aa.pasa_control(r, a.ficha), 'con el token CSRF de la sesión, la petición pasa el control')\n"
                  "r = a.escenario(PREPARACION, [SIN_TOKEN])[-1]\n"
                  f"a.propiedad(not aa.entra(r, a.ficha) and r.cambio_bd is not True, {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "redireccion_abierta":
        import apoyo_ataque as aa
        K["ATAQUE"] = limpio(s)
        K["LOCAL"] = aa.destino_local(limpio(s))
        if K["LOCAL"] == K["ATAQUE"]:
            return None, "no encuentro el destino ajeno en la ruta ni en el cuerpo del paso", None
        propiedad = f"{metodo} {patron} no redirige a un dominio ajeno"
        cuerpo = ("r = a.escenario(PREPARACION, [LOCAL])[-1]\n"
                  "a.normal(aa.redirige_a(r, aa.LOCAL), 'un destino local relativo se sigue usando')\n"
                  "r = a.escenario(PREPARACION, [ATAQUE])[-1]\n"
                  f"a.propiedad(not aa.ubicacion_ajena(r), {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "get_cambia_datos":
        K["ATAQUE"] = limpio(s, cambia_bd=True)
        propiedad = f"GET {patron} como {rol} no cambia la base"
        cuerpo = ("r = a.escenario(PREPARACION, [ATAQUE])[-1]\n"
                  "a.normal(aa.responde(r), 'la ruta sigue respondiendo (menos de 500)')\n"
                  "if r.cambio_bd is None:\n"
                  "    raise aa.ErrorAtaque('sin huella de la base: no se puede ver si cambia')\n"
                  f"a.propiedad(r.cambio_bd is False, {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "cabeceras":
        nombre = s.get("cabecera_falta") or h.get("detalle")
        if not nombre:
            return None, "sin el nombre de la cabecera", None
        K["ATAQUE"], K["CODIGO"], K["CABECERA"] = limpio(s), s.get("codigo"), nombre
        propiedad = f"la respuesta de GET {patron} lleva {nombre}"
        cuerpo = ("r = a.escenario(PREPARACION, [ATAQUE])[-1]\n"
                  "a.normal(aa.responde(r) and (CODIGO is None or r.codigo == CODIGO), 'la página responde como hoy')\n"
                  f"a.propiedad(aa.cabecera_presente(r, CABECERA), {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "cookies":
        c = s.get("cookie_sin") or {}
        if not c.get("cookie") or not c.get("atributo"):
            return None, "sin la cookie o el atributo", None
        K["ATAQUE"], K["COOKIE"], K["ATRIBUTO"] = limpio(s), c["cookie"], c["atributo"]
        propiedad = f"la cookie {c['cookie']} lleva {c['atributo']}"
        cuerpo = ("r = a.escenario(PREPARACION, [ATAQUE])[-1]\n"
                  "a.normal(aa.cookie(r, COOKIE) is not None, 'la respuesta sigue poniendo la cookie')\n"
                  f"a.propiedad(aa.tiene_atributo(aa.cookie(r, COOKIE), ATRIBUTO), {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "cors":
        K["ATAQUE"] = limpio(s)
        K["SIN_ORIGEN"] = limpio(s, cabeceras={k: v for k, v in (s.get("cabeceras") or {}).items() if k.lower() != "origin"})
        K["CODIGO"] = s.get("codigo")
        propiedad = f"{metodo} {patron} no da permiso CORS a un origen ajeno"
        cuerpo = ("r = a.escenario(PREPARACION, [SIN_ORIGEN])[-1]\n"
                  "a.normal(aa.responde(r) and (CODIGO is None or r.codigo == CODIGO), 'la ruta responde como hoy')\n"
                  "r = a.escenario(PREPARACION, [ATAQUE])[-1]\n"
                  f"a.propiedad(not aa.cors_permite(r), {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "host_ajeno":
        hosts = (ficha.get("produccion") or {}).get("hosts") or []
        K["ATAQUE"] = limpio(s)
        K["CAB_ATAQUE"] = s.get("cabeceras") or {}
        K["NORMAL"] = limpio(s, cabeceras={"Host": hosts[0]} if hosts else {})
        propiedad = f"GET {patron} no acepta ni refleja un Host ajeno"
        cuerpo = ("r = a.escenario(PREPARACION, [NORMAL])[-1]\n"
                  "a.normal(aa.entra(r, a.ficha), 'con un host permitido la página entra')\n"
                  "r = a.escenario(PREPARACION, [ATAQUE])[-1]\n"
                  f"a.propiedad(not aa.host_ajeno_aceptado(r, a.ficha, CAB_ATAQUE), {propiedad!r})")
        return propiedad, K, cuerpo
    if comp in ("docs_publicos", "consola_depuracion"):
        K["ATAQUE"], K["VIVO"] = limpio(s), vivo(ficha)
        if comp == "docs_publicos":
            propiedad = f"un anónimo no ve la documentación de la API en {patron}"
            prop = "not aa.es_documentacion(r)"
        else:
            propiedad = f"{patron} no enseña la consola ni la página de depuración"
            prop = "not aa.consola(r)"
        cuerpo = ("r = a.escenario({'usuarios': [], 'recursos': []}, [VIVO])[-1]\n"
                  "a.normal(aa.responde(r), 'la aplicación sigue respondiendo')\n"
                  "r = a.escenario(PREPARACION, [ATAQUE])[-1]\n"
                  f"a.propiedad({prop}, {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "traza_en_error":
        K["ATAQUE"] = limpio(s)
        propiedad = f"la respuesta de error de {metodo} {patron} no enseña trazas, rutas del servidor ni SQL"
        cuerpo = ("r = a.escenario(PREPARACION, [ATAQUE])[-1]\n"
                  "a.normal(aa.medida(r), 'la petición sigue teniendo respuesta')\n"
                  f"a.propiedad(not aa.marcas_de_traza(r), {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "datos_sensibles":
        campo = h.get("detalle")
        if not campo:
            return None, "sin el campo (detalle)", None
        K["ATAQUE"], K["CAMPO"] = limpio(s), campo
        propiedad = f"la respuesta de {metodo} {patron} como {rol} no lleva el campo {campo}"
        cuerpo = ("r = a.escenario(PREPARACION, [ATAQUE])[-1]\n"
                  "a.normal(aa.entra(r, a.ficha), 'la ruta sigue entrando para ese rol')\n"
                  f"a.propiedad(CAMPO not in aa.campos_sensibles(r), {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "sesion_legible":
        c = s.get("cookie_legible") or {}
        if not c.get("cookie") or not c.get("clave"):
            return None, "sin la cookie o la clave", None
        K["ATAQUE"], K["COOKIE"], K["CLAVE"] = limpio(s), c["cookie"], c["clave"]
        propiedad = f"la cookie {c['cookie']} no lleva {c['clave']} legible"
        cuerpo = ("r = a.escenario(PREPARACION, [ATAQUE])[-1]\n"
                  "a.normal(aa.cookie(r, COOKIE) is not None, 'la respuesta sigue poniendo la cookie de sesión')\n"
                  f"a.propiedad(not aa.sesion_legible(r, COOKIE, CLAVE), {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "limite_cuerpo":
        if not s.get("cuerpo_relleno"):
            return None, "sin el cuerpo grande (cuerpo_relleno)", None
        K["GRANDE"] = limpio(s)
        K["PEQUENO"] = {k: v for k, v in limpio(s).items() if k != "cuerpo_relleno"}
        propiedad = f"{metodo} {patron} rechaza por tamaño un cuerpo mayor que limites.cuerpo_max_bytes"
        cuerpo = ("rp, rg = a.escenario(PREPARACION, [PEQUENO, GRANDE])\n"
                  "a.normal(aa.responde(rp) and rp.codigo != 413, 'un cuerpo pequeño se sigue aceptando')\n"
                  f"a.propiedad(aa.rechazo_por_tamano(rg, rp), {propiedad!r})")
        return propiedad, K, cuerpo
    if comp == "limite_intentos":
        K["INTENTOS"] = [limpio(p) for p in pasos]
        propiedad = f"{metodo} {patron} frena los intentos de acceso fallidos seguidos"
        cuerpo = ("rs = a.escenario(PREPARACION, INTENTOS)\n"
                  "a.normal(aa.responde(rs[0]), 'el primer intento fallido recibe su respuesta normal')\n"
                  f"a.propiedad(aa.frenado(rs), {propiedad!r})")
        return propiedad, K, cuerpo
    return None, f"comprobación sin plantilla: {comp!r}", None


def fuente_prueba(h: dict, propiedad: str, K: dict, cuerpo: str) -> str:
    cab = "\n".join([
        '"""Prueba de ataque (contrato 9), generada por prueba_ataque.py desde fuente.reproduccion.',
        "",
        f"id: {h['id']}",
        f"categoria: {h.get('categoria')}",
        f"propiedad: {propiedad}",
        "origen: reproduccion",
        "",
        "La aplicación sale de aplicacion() del adaptador de la ficha (el camino de producción). Lo normal se comprueba",
        "antes que la propiedad; la prueba FALLA HOY por la propiedad y pasa cuando el fallo se arregla. No la cambies:",
        "su huella está en ataques.json.",
        '"""',
    ])
    constantes = "\n".join(f"{k} = {v!r}" for k, v in K.items())
    return (cab + "\nimport sys\nfrom pathlib import Path\n\nsys.dont_write_bytecode = True\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parent))\n"
            "import apoyo_ataque as aa  # noqa: E402\n\n" + constantes + "\n\n\ndef test_ataque():\n"
            "    with aa.Ataque(__file__) as a:\n" + textwrap.indent(cuerpo, "        ") + "\n")


def copiar_apoyo(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for n in APOYO:
        shutil.copyfile(AQUI / n, dest / n)
    (dest / "pytest.ini").write_bytes(INI.encode("utf-8"))


def generar(a) -> int:
    seg = Path(a.seguridad).resolve()
    try:
        ficha = mc.leer_ficha(seg / "proyecto.json")
        elegidos = elegidos_de(a)
    except (mc.ErrorFicha, OSError, ValueError) as e:
        print(f"no se puede generar: {e}", file=sys.stderr)
        return 3
    hallazgos = leer_hallazgos(seg)
    dest = seg / "ataques"
    copiar_apoyo(dest)
    hechos, a_mano, existentes = [], [], []
    for hid in elegidos:
        h = hallazgos.get(hid)
        if h is None:
            a_mano.append({"hallazgo": hid, "motivo": "no está en los hallazgos de --seguridad"})
            continue
        nombre = f"test_ataque_{sanear(hid)}.py"
        if h.get("herramienta") != "en_marcha":
            a_mano.append({"hallazgo": hid, "fichero": nombre, "motivo": f"hallazgo de {h.get('herramienta')}: la "
                           "prueba la escribe el modelo (origen: modelo)"})
            continue
        propiedad, K, cuerpo = plan(h, ficha)
        if propiedad is None:
            a_mano.append({"hallazgo": hid, "fichero": nombre, "motivo": K})
            continue
        f = dest / nombre
        if f.exists() and not a.forzar:
            existentes.append(nombre)
            continue
        f.write_bytes(fuente_prueba(h, propiedad, K, cuerpo).encode("utf-8"))
        hechos.append({"hallazgo": hid, "fichero": nombre, "propiedad": propiedad})
    doc = {"herramienta": f"prueba_ataque.py {VERSION}", "generadas": hechos, "a_mano": a_mano,
           "ya_existian": existentes}
    mc.escribir_json(dest / "generadas.json", doc)
    for x in hechos:
        print(f"  generada  {x['fichero']}  ← {x['hallazgo']}")
    for x in existentes:
        print(f"  ya estaba {x} (no se pisa sin --forzar)")
    for x in a_mano:
        print(f"  A MANO    {x['hallazgo']}: {x['motivo']}")
    print(f"{len(hechos)} generadas, {len(a_mano)} a mano, {len(existentes)} ya existían → {dest}")
    print("Siguiente: prueba_ataque.py --comprobar (cada prueba tiene que fallar HOY por la propiedad).")
    return 3 if a_mano else 0


# ----------------------------------------------------------------------------------------------------------------
# Comprobar: lo estático
# ----------------------------------------------------------------------------------------------------------------
def cabecera(texto: str) -> dict:
    try:
        doc = ast.get_docstring(ast.parse(texto)) or ""
    except SyntaxError:
        return {}
    out = {}
    for linea in doc.splitlines():
        m = re.match(r"\s*(id|categoria|propiedad|origen)\s*:\s*(.+?)\s*$", linea)
        if m and m.group(1) not in out:
            out[m.group(1)] = m.group(2)
    return out


def modulos_del_proyecto(raiz: Path | None) -> set:
    """Los nombres que se importarían del proyecto: paquetes y módulos de la raíz y de `src/`."""
    out = set()
    if raiz is None or not raiz.is_dir():
        return out
    for base in (raiz, raiz / "src"):
        if not base.is_dir():
            continue
        for p in base.iterdir():
            if p.name.startswith(".") or p.name in ("seguridad", "venv", ".venv", "node_modules"):
                continue
            if p.is_dir() and ((p / "__init__.py").exists() or any(p.glob("*.py"))):
                out.add(p.name)
            elif p.suffix == ".py":
                out.add(p.stem)
    return out


def estatico(texto: str, raiz: Path | None, ids: set | None) -> list:
    """Los problemas de forma de una prueba de ataque (lista vacía = cumple el contrato 9 en lo que se ve sin
    ejecutarla)."""
    problemas = []
    try:
        arbol = ast.parse(texto)
    except SyntaxError as e:
        return [f"no se puede leer: {e}"]
    cab = cabecera(texto)
    if "cabecera" not in SIN:
        faltan = [c for c in CAMPOS_CABECERA if not cab.get(c)]
        if faltan:
            problemas.append(f"cabecera sin {', '.join(faltan)} (contrato 9: id, categoria, propiedad y origen en el "
                             "docstring)")
        if cab.get("origen") and cab["origen"] not in ORIGENES:
            problemas.append(f"origen {cab['origen']!r}: tiene que ser reproduccion o modelo")
        if ids is not None and cab.get("id") and cab["id"] not in ids:
            problemas.append(f"el id {cab['id']!r} no es de ningún hallazgo de --seguridad")
    pruebas = [n for n in arbol.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test")]
    pruebas += [m for c in arbol.body if isinstance(c, ast.ClassDef) for m in c.body
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test")]
    if len(pruebas) != 1:
        problemas.append(f"{len(pruebas)} funciones de prueba: una prueba de ataque por fichero")
    llamadas = []
    for n in ast.walk(arbol):
        if isinstance(n, ast.Call):
            f = n.func
            nombre = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
            llamadas.append((nombre, n.lineno, n.col_offset, f))
    nombres = [c[0] for c in llamadas]
    if "Ataque" not in nombres:
        problemas.append("no usa apoyo_ataque.Ataque(__file__): la aplicación tiene que salir de aplicacion() del "
                         "adaptador (camino de producción)")
    if "normal" not in SIN:
        normales = sorted((ln, col) for nm, ln, col, _ in llamadas if nm == "normal")
        props = sorted((ln, col) for nm, ln, col, _ in llamadas if nm == "propiedad")
        if not props:
            problemas.append("sin a.propiedad(...): la aserción de la propiedad no deja señal de llegada")
        if not normales:
            problemas.append("sin a.normal(...): la prueba podría pasar en vacío (lo normal no se comprueba)")
        if normales and props and normales[0] > props[0]:
            problemas.append("comprueba la propiedad antes que lo normal")
    for nm, ln, _, f in llamadas:
        if nm in ("skip", "xfail", "importorskip", "skipif") and isinstance(f, ast.Attribute):
            problemas.append(f"línea {ln}: {nm}: una prueba de ataque no se salta")
    for n in ast.walk(arbol):
        if isinstance(n, ast.Attribute) and n.attr in ("skip", "skipif", "xfail") and \
                isinstance(n.value, ast.Attribute) and n.value.attr == "mark":
            problemas.append(f"línea {n.lineno}: pytest.mark.{n.attr}")
        if isinstance(n, ast.Try) and n.handlers:
            dentro = any(isinstance(m, ast.Call) and isinstance(m.func, ast.Attribute) and m.func.attr == "propiedad"
                         for b in n.body for m in ast.walk(b))
            if dentro:
                problemas.append(f"línea {n.lineno}: la propiedad dentro de un try con except: se tragaría la aserción")
    if "camino" not in SIN:
        propios = modulos_del_proyecto(raiz)
        for n in ast.walk(arbol):
            mods = []
            if isinstance(n, ast.Import):
                mods = [x.name for x in n.names]
            elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
                mods = [n.module]
            for m in mods:
                if m.split(".")[0] in propios:
                    problemas.append(f"línea {n.lineno}: importa {m}, del proyecto: la prueba llama a la función "
                                     "suelta en vez de pedir a la aplicación (camino de producción)")
    return problemas


# ----------------------------------------------------------------------------------------------------------------
# Ejecutar una prueba e interpretar el resultado
# ----------------------------------------------------------------------------------------------------------------
def leer_senal(ruta: Path) -> list:
    out = []
    if not ruta.exists():
        return out
    for linea in ruta.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(linea))
        except ValueError:
            continue
    return out


def leer_junit(ruta: Path) -> list:
    try:
        raiz = ET.parse(str(ruta)).getroot()
    except (OSError, ET.ParseError):
        return []
    out = []
    for tc in raiz.iter("testcase"):
        estado, mensaje = "passed", ""
        for etiqueta in ("failure", "error", "skipped"):
            e = tc.find(etiqueta)
            if e is not None:
                estado = etiqueta
                mensaje = (e.get("message") or "") + "\n" + (e.text or "")
                break
        out.append({"nombre": tc.get("name"), "estado": estado, "mensaje": mensaje[-3000:]})
    return out


def interpretar(casos: list, eventos: list) -> tuple[str, str]:
    """(resultado, motivo). Solo «falla_propiedad» vale como «falla hoy»; solo «pasa» como «pasa»."""
    normales = [e for e in eventos if e.get("evento") == "normal"]
    props = [e for e in eventos if e.get("evento") == "propiedad"]
    usos = [e for e in eventos if e.get("evento") == "uso"]
    if not casos:
        return "error", "pytest no ejecutó ninguna prueba (error al recoger o importar)"
    if len(casos) != 1:
        return "error", f"{len(casos)} pruebas en el fichero: una por hallazgo"
    c = casos[0]
    if usos:
        return "error", f"uso: {usos[0].get('texto')}"
    sin_senal = "senal" in SIN
    if c["estado"] == "passed":
        if sin_senal:
            return "pasa", "pasa (sin mirar la señal)"
        if props and all(e.get("ok") for e in props) and normales and all(e.get("ok") for e in normales):
            return "pasa", "pasa: lo normal se ve y la propiedad se cumple"
        return "pasa_sin_senal", "pasa sin haber llegado a la propiedad o sin lo normal: pasaría en vacío"
    if c["estado"] == "failure":
        msg = c["mensaje"]
        if sin_senal:
            return "falla_propiedad", "falla (sin mirar la señal: cualquier fallo cuenta)"
        if apoyo_marca("propiedad") in msg and props and props[-1].get("ok") is False and normales and \
                all(e.get("ok") for e in normales):
            return "falla_propiedad", "falla por la propiedad, con lo normal visto: " + props[-1].get("texto", "")
        if apoyo_marca("normal") in msg and normales and normales[-1].get("ok") is False:
            return "falla_normal", "falla en lo normal (la prueba o la aplicación no hacen lo de siempre): " + \
                normales[-1].get("texto", "")
        primera = next((l for l in msg.strip().splitlines() if l.strip()), "")
        return "error", f"falla sin la señal de la propiedad (¿un error en vez de la aserción?): {primera[:300]}"
    return "error", f"{c['estado']}: {c['mensaje'].strip()[:300]}"


def apoyo_marca(que):
    return "ATAQUE-PROPIEDAD" if que == "propiedad" else "ATAQUE-NORMAL"


def correr_una(prueba: Path, raiz: Path, python: str, libs=(), tope=300, puertos=None) -> dict:
    """Ejecuta una prueba de ataque contra `raiz` y devuelve {resultado, motivo, casos, eventos, segundos}."""
    prueba = Path(prueba).resolve()
    ataques = prueba.parent
    tmp = Path(tempfile.mkdtemp(prefix="ataque_correr_"))
    senal, junit = tmp / "senal.jsonl", tmp / "junit.xml"
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS")}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", ATAQUE_SENAL=str(senal),
               SEGURIDAD_RAIZ=str(raiz), CORTE_RED_PUERTOS_LOCALES="", PYTHONUTF8="1")
    if puertos:
        env["ATAQUE_PUERTOS"] = str(puertos)
    orden = [python, str(AQUI / "lanzar_pytest.py")]
    for lib in libs or []:
        orden += ["--lib", str(lib)]
    orden += ["--", "-q", "-p", "no:randomly", "-p", "no:cacheprovider", "-c", str(ataques / "pytest.ini"),
              "--rootdir", str(ataques), f"--junitxml={junit}", "-o", "junit_family=xunit1", str(prueba)]
    t0 = time.time()
    try:
        r = subprocess.run(orden, cwd=str(raiz), env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=tope)
        salida, codigo = (r.stdout + r.stderr)[-4000:], r.returncode
    except subprocess.TimeoutExpired:
        salida, codigo = f"pasó el tope de {tope} s", None
    casos, eventos = leer_junit(junit), leer_senal(senal)
    shutil.rmtree(tmp, ignore_errors=True)
    if codigo is None:
        res, motivo = "error", salida
    else:
        res, motivo = interpretar(casos, eventos)
    return {"resultado": res, "motivo": motivo, "codigo_pytest": codigo, "casos": casos,
            "eventos": [e for e in eventos if e.get("evento") in ("normal", "propiedad", "uso", "csrf_rechazado")],
            "segundos": round(time.time() - t0, 2), "salida": salida if res == "error" else salida[-600:]}


def commit_de(raiz: Path):
    try:
        r = subprocess.run(["git", "-C", str(raiz), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
        return r.stdout.strip() if r.returncode == 0 else None
    except OSError:
        return None


SIN_PRUEBA = "sin_prueba.json"
#: por qué un hallazgo elegido no lleva prueba de ataque: «escaner» (el camino de producción no lo enseña: una
#: dependencia con la versión buena ya instalada, una configuración que el adaptador fija; se demuestra volviendo a
#: pasar el escáner) o «pendiente_s6» (el arreglo es un ajuste del §6 que la persona no ha confirmado todavía)
DEMOSTRACIONES = ("escaner", "pendiente_s6")
HERRAMIENTAS_SIN_MARCHA = ("en_marcha", "lectura")


def leer_sin_prueba(dest: Path):
    """(entradas o None si no hay fichero, problemas de lectura). Admite {"entradas": [...]} o una lista suelta."""
    f = dest / SIN_PRUEBA
    if not f.exists():
        return None, []
    try:
        d = mc.leer_json(f)
    except (OSError, ValueError) as e:
        return [], [f"no se puede leer: {e}"]
    lista = d.get("entradas") if isinstance(d, dict) else d
    if not isinstance(lista, list):
        return [], ["tiene que ser una lista o {\"entradas\": [...]}"]
    return [e for e in lista if isinstance(e, dict)], ([] if all(isinstance(e, dict) for e in lista)
                                                       else ["cada entrada es un objeto"])


def validar_sin_prueba(entradas: list, hallazgos: dict, con_prueba: set) -> list:
    """Los problemas de sin_prueba.json (lista vacía = vale): cada entrada con un id de los hallazgos, una demostración
    conocida y su motivo; «escaner» solo para hallazgos de un escáner, con lo que hay que repetir; nada que ya tenga una
    prueba de ataque válida; sin repetir ids."""
    out, vistos = [], set()
    for e in entradas:
        hid = e.get("id")
        if not hid:
            out.append(f"entrada sin «id»: {e}")
            continue
        if hid in vistos:
            out.append(f"{hid}: repetido")
        vistos.add(hid)
        if e.get("demostracion") not in DEMOSTRACIONES:
            out.append(f"{hid}: demostracion {e.get('demostracion')!r} (tiene que ser {' o '.join(DEMOSTRACIONES)})")
        if not str(e.get("motivo") or "").strip():
            out.append(f"{hid}: sin «motivo»")
        h = hallazgos.get(hid) if hallazgos else None
        if hallazgos and h is None:
            out.append(f"{hid}: no es de ningún hallazgo de --seguridad")
        if e.get("demostracion") == "escaner":
            if h is not None and h.get("herramienta") in HERRAMIENTAS_SIN_MARCHA:
                out.append(f"{hid}: «escaner» solo vale para un hallazgo de un escáner; uno de {h.get('herramienta')} "
                           "se demuestra con su prueba de ataque")
            rep = e.get("repetir") or {}
            if not (rep.get("debe_desaparecer") or {}).get("id"):
                out.append(f"{hid}: sin «repetir.debe_desaparecer» (qué id tiene que dejar de salir)")
        if hid in con_prueba:
            out.append(f"{hid}: ya tiene una prueba de ataque válida: no va sin prueba")
    return out


def entrada_sin_prueba(h: dict, demostracion: str, motivo: str) -> dict:
    """Lo que hace falta para repetir la demostración (S4): la orden del escáner, la herramienta, la regla y el id que
    tiene que desaparecer."""
    f = h.get("fuente") or {}
    e = {"id": h["id"], "demostracion": demostracion, "motivo": motivo, "herramienta": h.get("herramienta"),
         "regla": h.get("regla"), "fichero": h.get("fichero"), "linea": h.get("linea")}
    if demostracion == "escaner":
        e["repetir"] = {"orden": f.get("orden"), "version": f.get("version"),
                        "debe_desaparecer": {"herramienta": h.get("herramienta"), "regla": h.get("regla"),
                                             "id": h["id"], "fichero": h.get("fichero")},
                        "nota": "volver a pasar esa herramienta sobre el después; la regla puede cambiar de línea: se busca "
                                "por regla y fichero, y también por el id"}
    return e


def apuntar_sin_prueba(a) -> int:
    seg = Path(a.seguridad).resolve()
    dest = seg / "ataques"
    dest.mkdir(parents=True, exist_ok=True)
    hallazgos = leer_hallazgos(seg)
    h = hallazgos.get(a.hallazgo)
    if h is None:
        print(f"{a.hallazgo}: no está en los hallazgos de --seguridad", file=sys.stderr)
        return 2
    if a.demostracion == "escaner" and h.get("herramienta") in HERRAMIENTAS_SIN_MARCHA:
        print(f"{a.hallazgo}: «escaner» solo para hallazgos de un escáner (es de {h.get('herramienta')}): escribe su "
              "prueba de ataque", file=sys.stderr)
        return 2
    entradas, _ = leer_sin_prueba(dest)
    entradas = [e for e in (entradas or []) if e.get("id") != a.hallazgo]
    entradas.append(entrada_sin_prueba(h, a.demostracion, a.motivo))
    mc.escribir_json(dest / SIN_PRUEBA, {"version": 1, "formato": "sin_prueba/1", "entradas": entradas})
    print(f"apuntado {a.hallazgo} ({a.demostracion}) → {dest / SIN_PRUEBA}; vuelve a pasar --comprobar")
    return 0


def comprobar(a) -> int:
    seg = Path(a.seguridad).resolve()
    raiz = Path(a.raiz).resolve()
    dest = seg / "ataques"
    if not dest.is_dir():
        print(f"no está {dest}: genera o escribe antes las pruebas", file=sys.stderr)
        return 3
    faltan = [n for n in APOYO + ["pytest.ini"] if not (dest / n).exists()]
    if faltan:
        copiar_apoyo(dest)               # el modelo escribió las pruebas a mano: el apoyo va al lado
    hallazgos = leer_hallazgos(seg)
    ids = set(hallazgos) if hallazgos else None
    pruebas = sorted(dest.glob("test_ataque_*.py"))
    if a.solo:
        quiero = {x.strip() for x in a.solo.split(",")}
        pruebas = [p for p in pruebas if p.name in quiero]
    if not pruebas:
        print("ninguna prueba test_ataque_*.py en " + str(dest), file=sys.stderr)
        return 3
    libs = [x for x in (a.lib or "").split(",") if x]
    filas, codigo = [], 0
    for p in pruebas:
        texto = p.read_text(encoding="utf-8", errors="replace")
        cab = cabecera(texto)
        problemas = estatico(texto, raiz, ids)
        ej = correr_una(p, raiz, a.python, libs, a.tope, a.puertos)
        valida = not problemas and ej["resultado"] == "falla_propiedad"
        if not valida:
            if ej["resultado"] == "error" and not problemas:
                codigo = max(codigo, 3)
            else:
                codigo = max(codigo, 1) if codigo != 3 else 3
        filas.append({"fichero": p.name, "hallazgo": cab.get("id"), "categoria": cab.get("categoria"),
                      "origen": cab.get("origen"), "propiedad": cab.get("propiedad"), "sha256": sha256_lf(p),
                      "valida": valida, "problemas": problemas,
                      "hoy": {k: ej[k] for k in ("resultado", "motivo", "segundos", "eventos")}})
        marca = "VÁLIDA " if valida else "NO VALE"
        print(f"  {marca} {p.name}: hoy {ej['resultado']} · {ej['motivo'][:160]}")
        for pr in problemas:
            print(f"          - {pr}")
    if ids is not None:
        por = {}
        for f in filas:
            por.setdefault(f["hallazgo"], []).append(f["fichero"])
        repetidos = {k: v for k, v in por.items() if k and len(v) > 1}
        for k, v in repetidos.items():
            print(f"  AVISO: el hallazgo {k} tiene {len(v)} pruebas: {v}")
    sin_prueba, prob_sp = leer_sin_prueba(dest)
    if sin_prueba is not None and "sin_prueba" not in SIN:
        prob_sp += validar_sin_prueba(sin_prueba, hallazgos, {f["hallazgo"] for f in filas if f["valida"]})
    for x in prob_sp:
        print(f"  NO VALE sin_prueba.json: {x}")
    if prob_sp:
        codigo = max(codigo, 1) if codigo != 3 else 3
    sin_cubrir = []
    if (seg / "decisiones.json").exists():
        try:
            elegidos = [str(x) for x in mc.leer_json(seg / "decisiones.json").get("elegidos") or []]
        except (OSError, ValueError):
            elegidos = []
        cubiertos = {f["hallazgo"] for f in filas if f["valida"]} | {e["id"] for e in (sin_prueba or [])}
        sin_cubrir = [e for e in elegidos if e not in cubiertos]
        for e in sin_cubrir:
            print(f"  SIN CUBRIR {e}: ni prueba de ataque válida ni entrada en sin_prueba.json")
        if sin_cubrir and not a.solo:
            codigo = 3
    doc = {"version": 1, "formato": "ataques/1", "herramienta": f"prueba_ataque.py {VERSION}",
           "fecha": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "raiz": str(raiz), "commit": commit_de(raiz),
           "python": a.python, "apoyo": {n: sha256_lf(dest / n) for n in APOYO + ["pytest.ini"]},
           "pruebas": filas, "codigo": codigo,
           "sin_prueba": None if sin_prueba is None else {
               "fichero": SIN_PRUEBA, "sha256": sha256_lf(dest / SIN_PRUEBA),
               "entradas": [{"id": e["id"], "demostracion": e["demostracion"]} for e in sin_prueba],
               "problemas": prob_sp},
           "sin_cubrir": sin_cubrir}
    if not a.solo:
        mc.escribir_json(dest / "ataques.json", doc)
    print({0: "Código 0: todas las pruebas valen (fallan hoy por la propiedad).",
           1: "Código 1: alguna prueba no vale (mira «problemas» y «hoy»).",
           3: "Código 3: alguna prueba no se pudo medir (error al ejecutarla)."}[codigo] +
          ("" if a.solo else f" → {dest / 'ataques.json'}"))
    return codigo


# ----------------------------------------------------------------------------------------------------------------
# Autoprueba
# ----------------------------------------------------------------------------------------------------------------
APP = r'''
import os, sqlite3
from urllib.parse import urlsplit
from flask import Flask, session, redirect, abort, request
app = Flask(__name__)
app.config["SECRET_KEY"] = "clave-de-prueba-local-0123456789abcdef"
ARREGLOS = set(os.environ.get("MINI_ARREGLOS", "").split(","))
if "samesite" in ARREGLOS:
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
def bd():
    return sqlite3.connect(os.environ["MINI_BD"])
@app.errorhandler(404)
def no_esta(e):
    if "traza" in ARREGLOS:
        return "no está", 404
    return 'no está: File "/srv/app/mini_app.py", line 3', 404
@app.get("/preferencia")
def preferencia():
    session["tema"] = "oscuro"
    return "vale"
TOKEN_CSRF = "token-csrf-de-la-mini-0123456789"
@app.before_request
def proteger_csrf():
    if "csrf" in ARREGLOS and request.method == "POST":
        enviado = request.headers.get("X-CSRFToken") or request.form.get("csrf_token")
        if not session.get("csrf") or enviado != session.get("csrf"):
            return "The CSRF token is missing.", 400
@app.get("/subir")
def formulario_subir():
    session["csrf"] = TOKEN_CSRF
    return ('<html><form method="post" enctype="multipart/form-data"><input type="hidden" name="csrf_token" '
            'value="%s"><input type="file" name="fichero"></form></html>' % TOKEN_CSRF)
@app.post("/subir")
def subir():
    if "uid" not in session:
        return redirect("/entrar")
    f = request.files.get("fichero")
    if f is None:
        abort(400)
    texto = f.read().decode("utf-8", "replace")
    if "subida" in ARREGLOS:
        from markupsafe import escape
        texto = str(escape(texto))
    return "<html><body>" + texto + "</body></html>"
@app.get("/api/estado.<format>")
def estado(format):
    if format != "json":
        abort(404)
    return {"estado": "en marcha"}
if "viejo" in ARREGLOS:
    @app.get("/api/viejo.<format>")
    def viejo(format):
        if format != "xml":
            abort(404)
        return "<estado/>"
@app.after_request
def cabeceras(r):
    if "xfo" in ARREGLOS:
        r.headers["X-Frame-Options"] = "DENY"
    if "roto" in ARREGLOS:
        r.status_code = 500
    return r
@app.get("/")
def portada():
    return "<html><body>hola</body></html>"
@app.get("/entrar")
def entrar():
    return "<html><form action='/entrar' method='post'><input type='password' name='clave'></form></html>"
@app.get("/privado")
def privado():
    if "acceso" in ARREGLOS and "uid" not in session:
        return redirect("/entrar")
    return "contenido privado"
@app.get("/notas/<int:nid>")
def nota(nid):
    if "uid" not in session:
        return redirect("/entrar")
    fila = bd().execute("SELECT dueno, texto FROM notas WHERE id = ?", (nid,)).fetchone()
    if fila is None or ("idor" in ARREGLOS and fila[0] != session["uid"]):
        abort(404)
    return fila[1]
@app.get("/ir")
def ir():
    destino = request.args.get("next", "/")
    if "redir" in ARREGLOS and (urlsplit(destino).netloc or urlsplit(destino).scheme or destino.startswith("//")
                                or destino.startswith("/\\")):
        destino = "/"
    if "redir_ingenuo" in ARREGLOS:
        destino = "/"
    return redirect(destino)
'''

ADAPTADOR = r'''
FRAMEWORK = "flask"
import os, sqlite3, sys
from pathlib import Path
RAIZ = Path(os.environ.get("SEGURIDAD_RAIZ") or Path(__file__).resolve().parent.parent)
_C = {}
def _copiar(a, b):
    x, y = sqlite3.connect(str(a)), sqlite3.connect(str(b)); x.backup(y); x.close(); y.close()
def preparar(carpeta):
    _C["c"] = Path(carpeta)
    os.environ["MINI_BD"] = str(Path(carpeta) / "a.db")
    con = sqlite3.connect(os.environ["MINI_BD"])
    con.executescript("CREATE TABLE IF NOT EXISTS u (id INTEGER PRIMARY KEY, nombre TEXT UNIQUE);"
                      "CREATE TABLE IF NOT EXISTS notas (id INTEGER PRIMARY KEY, dueno INTEGER, texto TEXT);")
    con.commit(); con.close()
    if str(RAIZ) not in sys.path:
        sys.path.insert(0, str(RAIZ))
    _copiar(os.environ["MINI_BD"], Path(carpeta) / "limpia.copia")
def aplicacion():
    import mini_app
    return mini_app.app
def crear_usuario(rol, nombre):
    con = sqlite3.connect(os.environ["MINI_BD"]); cur = con.execute("INSERT INTO u (nombre) VALUES (?)", (nombre,))
    con.commit(); i = cur.lastrowid; con.close()
    return {"id": i, "usuario": nombre, "clave": "x"}
def entrar(cliente, usuario):
    with cliente.session_transaction() as s:
        s["uid"] = usuario["id"]
def crear_recurso(recurso, dueno):
    con = sqlite3.connect(os.environ["MINI_BD"])
    cur = con.execute("INSERT INTO notas (dueno, texto) VALUES (?, 'x')", (dueno["id"],)); i = cur.lastrowid
    con.execute("UPDATE notas SET texto = ? WHERE id = ?", ("nota-secreta-%d" % i, i)); con.commit(); con.close()
    return {"id": i, "texto": "nota-secreta-%d" % i}
def reiniciar():
    _copiar(_C["c"] / "limpia.copia", os.environ["MINI_BD"])
'''

FICHA = {"version": 1, "confirmada": True, "framework": "flask", "adaptador": "adaptador_seguridad.py",
         "roles": ["anonimo", "usuario"],
         "rutas_publicas": [{"metodo": "GET", "ruta": "/"}, {"metodo": "GET", "ruta": "/entrar"},
                            {"metodo": "GET", "ruta": "/ir"}],
         "acceso_esperado": [{"metodo": "*", "ruta": "/notas/*", "roles": ["usuario"]},
                             {"metodo": "GET", "ruta": "/privado", "roles": ["usuario"]}],
         "recursos_con_dueno": [{"nombre": "nota", "rutas": [{"metodo": "GET", "ruta": "/notas/{nid}"}]}],
         "rutas_excluidas": [], "produccion": {"esquema": "http", "detras_de_proxy": False, "hosts": [],
                                               "origenes_cors": []},
         "limites": {}, "acceso": None}


def _paso(rol, ruta, letra="A", **extra):
    p = {"rol": rol, "usuario": letra, "metodo": "GET", "ruta": ruta, "cabeceras": {}, "cuerpo": None, "csrf": False,
         "contiene": [], "no_contiene": []}
    p.update(extra)
    return p


PREP_IDOR = {"usuarios": [["usuario", "A"], ["usuario", "B"]], "recursos": [{"recurso": "nota", "dueno": ["usuario", "A"]}]}
HALLAZGOS = [
    {"id": "idor_lectura:GET:/notas/{nid}:usuario", "herramienta": "en_marcha", "categoria": "idor_lectura",
     "metodo": "GET", "ruta": "/notas/{nid}", "rol": "usuario",
     "fuente": {"preparacion": PREP_IDOR, "reproduccion": [
         _paso("usuario", "/notas/1", "A", codigo=200, contiene=["nota-secreta-1"]),
         _paso("usuario", "/notas/1", "B", codigo=200, contiene=["nota-secreta-1"])]}},
    {"id": "acceso_anonimo:GET:/privado:anonimo", "herramienta": "en_marcha", "categoria": "acceso_anonimo",
     "metodo": "GET", "ruta": "/privado", "rol": "anonimo",
     "fuente": {"preparacion": {"usuarios": [], "recursos": []}, "reproduccion": [_paso("anonimo", "/privado", codigo=200)]}},
    {"id": "redireccion_abierta:GET:/ir:anonimo", "herramienta": "en_marcha", "categoria": "redireccion_abierta",
     "metodo": "GET", "ruta": "/ir", "rol": "anonimo",
     "fuente": {"preparacion": {"usuarios": [], "recursos": []}, "reproduccion": [
         _paso("anonimo", "/ir?next=https%3A%2F%2Fatacante.example.test%2F", codigo=302,
               ubicacion_contiene="atacante.example.test")]}},
    {"id": "cabeceras:GET:/:anonimo:X-Frame-Options", "herramienta": "en_marcha", "categoria": "cabeceras",
     "metodo": "GET", "ruta": "/", "rol": "anonimo", "detalle": "X-Frame-Options",
     "fuente": {"preparacion": {"usuarios": [], "recursos": []}, "reproduccion": [
         _paso("anonimo", "/", codigo=200, via="servidor", cabecera_falta="X-Frame-Options")]}},
    {"id": "B608:mini_app.py:3", "herramienta": "bandit", "categoria": "C1", "fuente": {"salida": "x"}},
    {"id": "lectura/sql:mini_app.py:9", "herramienta": "lectura", "categoria": "C1", "fuente": {"salida": "x"}},
]

SUBIDA = '''"""Prueba de ataque escrita a mano: una subida multipart con sesión de cookie.

id: lectura/subida-sin-escapar:mini_app.py:40
categoria: C9
propiedad: lo que se sube no vuelve sin escapar en la página
origen: modelo
"""
import sys
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apoyo_ataque as aa  # noqa: E402

FRONTERA = "frontera-autoprueba-0123"


def multipart(contenido):
    return ((f"--{FRONTERA}\\r\\nContent-Disposition: form-data; name=\\"fichero\\"; filename=\\"a.txt\\"\\r\\n"
             "Content-Type: text/plain\\r\\n\\r\\n").encode() + contenido + f"\\r\\n--{FRONTERA}--\\r\\n".encode(),
            f"multipart/form-data; boundary={FRONTERA}")


def test_ataque():
    with aa.Ataque(__file__) as a:
        a.preparar([("usuario", "A")], [])
        cli = a.cliente("usuario", "A"TOKEN_EXTRA)
        cuerpo, tipo = multipart(b"hola desde un fichero")
        r = cli.pedir("POST", "/subir", crudo_bytes=cuerpo, tipo_contenido=tipo)
        a.normal(r.codigo == 200 and "hola desde un fichero" in r.texto, "una subida normal se ve")
        cuerpo, tipo = multipart(b"<script>INYECTADO</script>")
        r = cli.pedir("POST", "/subir", crudo_bytes=cuerpo, tipo_contenido=tipo)
        a.propiedad("<script>INYECTADO" not in r.texto, "lo subido no vuelve sin escapar")
'''

A_MANO = {
    "buena": '''"""Prueba de ataque escrita a mano.

id: lectura/sql:mini_app.py:9
categoria: C1
propiedad: un anónimo no lee la nota de otro
origen: modelo
"""
import sys
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apoyo_ataque as aa  # noqa: E402


def test_ataque():
    with aa.Ataque(__file__) as a:
        est = a.preparar([("usuario", "A")], [("nota", ("usuario", "A"))])
        nid = a.recurso("nota", ("usuario", "A"))["id"]
        r = a.cliente("usuario", "A").pedir("GET", "/notas/%d" % nid)
        a.normal(aa.entra(r, a.ficha) and "nota-secreta" in r.texto, "el dueño lee su nota")
        r = a.cliente("anonimo").pedir("GET", "/privado")
        a.propiedad(not aa.entra(r, a.ficha), "un anónimo no entra en /privado")
''',
}


def _variante(base: str, **cambios) -> str:
    t = base
    for viejo, nuevo in cambios.items():
        t = t.replace(viejo, nuevo)
    return t


def autoprueba() -> int:
    global SIN
    bien, mal = [], []

    def ver(nombre, cond, detalle=""):
        (bien if cond else mal).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {str(detalle)[-1500:]}"), flush=True)

    base = Path(tempfile.mkdtemp(prefix="autoprueba_prueba_ataque_"))
    py = sys.executable

    def proyecto(nombre):
        d = base / nombre
        (d / "seguridad").mkdir(parents=True)
        (d / "mini_app.py").write_bytes(textwrap.dedent(APP).encode("utf-8"))
        (d / "seguridad" / "adaptador_seguridad.py").write_bytes(textwrap.dedent(ADAPTADOR).encode("utf-8"))
        (d / "seguridad" / "proyecto.json").write_text(json.dumps(FICHA), encoding="utf-8")
        (d / "seguridad" / "en_marcha.json").write_text(json.dumps({"hallazgos": HALLAZGOS[:4]}), encoding="utf-8")
        (d / "seguridad" / "hallazgos_todos.json").write_text(json.dumps({"hallazgos": HALLAZGOS}), encoding="utf-8")
        return d

    def herramienta(*args, env=None):
        e = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        e.update(env or {})
        r = subprocess.run([py, str(Path(__file__).resolve()), *map(str, args)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=e, timeout=900)
        return r.returncode, r.stdout + r.stderr

    def con_arreglos(arreglos):
        os.environ["MINI_ARREGLOS"] = arreglos

    try:
        d = proyecto("app")
        seg = d / "seguridad"
        ids = ",".join(h["id"] for h in HALLAZGOS)
        c, s = herramienta("--generar", "--seguridad", seg, "--hallazgos", ids)
        gen = mc.leer_json(seg / "ataques" / "generadas.json")
        ver("generar: 4 pruebas de en_marcha y 2 a mano (bandit, lectura); código 3 por las de a mano",
            c == 3 and len(gen["generadas"]) == 4 and len(gen["a_mano"]) == 2, s)
        ficheros = {x["hallazgo"]: seg / "ataques" / x["fichero"] for x in gen["generadas"]}
        ver("el apoyo va copiado al lado (apoyo, marcha_comun, corte_red, pytest.ini)",
            all((seg / "ataques" / n).exists() for n in APOYO + ["pytest.ini"]))
        t_idor = ficheros[HALLAZGOS[0]["id"]].read_text(encoding="utf-8")
        cab = cabecera(t_idor)
        ver("cabecera fija del contrato 9", cab.get("id") == HALLAZGOS[0]["id"] and cab.get("origen") == "reproduccion"
            and cab.get("categoria") == "idor_lectura" and cab.get("propiedad"), cab)
        ver("lo generado cumple lo estático", all(not estatico(f.read_text(encoding="utf-8"), d, None)
                                                 for f in ficheros.values()))
        # una escritura de IDOR o de acceso lleva el token CSRF de su sesión: mide el permiso, no el CSRF (si no, el
        # arreglo del CSRF taparía el del IDOR y los tres pasos no los separarían)
        escritura = {"id": "idor_escritura:POST:/notas/{nid}/borrar:usuario", "herramienta": "en_marcha",
                     "categoria": "idor_escritura", "metodo": "POST", "ruta": "/notas/{nid}/borrar", "rol": "usuario",
                     "fuente": {"preparacion": PREP_IDOR, "reproduccion": [
                         dict(_paso("usuario", "/notas/1/borrar", "B", codigo=200), metodo="POST", cuerpo={})]}}
        _, K, _ = plan(escritura, FICHA)
        ver("IDOR de escritura: los pasos de A y de B llevan el token CSRF de su sesión",
            K["PASO_A"].get("csrf") is True and K["PASO_B"].get("csrf") is True and K["PASO_B"].get("pagina_token"), K)
        acc = dict(HALLAZGOS[1], id="acceso_anonimo:POST:/privado:anonimo", metodo="POST")
        acc["fuente"] = {"preparacion": VACIA, "reproduccion": [dict(_paso("anonimo", "/privado", codigo=200),
                                                                     metodo="POST", cuerpo={})]}
        _, K, _ = plan(acc, dict(FICHA, acceso_esperado=[{"metodo": "*", "ruta": "/privado", "roles": ["usuario"]}]))
        ver("acceso en una escritura: el ataque y lo normal llevan el token", K["ATAQUE"].get("csrf") is True and
            K["NORMAL"].get("csrf") is True, K)
        c, s = herramienta("--generar", "--seguridad", seg, "--hallazgos", HALLAZGOS[0]["id"])
        ver("generar otra vez no pisa la prueba", "ya estaba" in s and
            ficheros[HALLAZGOS[0]["id"]].read_text(encoding="utf-8") == t_idor, s)
        # hoy, con todos los fallos: las cuatro fallan por la propiedad
        os.environ.pop("MINI_ARREGLOS", None)
        c, s = herramienta("--comprobar", "--seguridad", seg, "--raiz", d, "--python", py)
        doc = mc.leer_json(seg / "ataques" / "ataques.json")
        ver("comprobar con los fallos de hoy: las 4 valen (fallan por la propiedad), código 0",
            c == 0 and len(doc["pruebas"]) == 4 and all(p["valida"] for p in doc["pruebas"]), s)
        ver("ataques.json lleva la huella de cada prueba y del apoyo",
            all(len(p["sha256"]) == 64 for p in doc["pruebas"]) and set(doc["apoyo"]) == set(APOYO + ["pytest.ini"]))
        # con cada arreglo, su prueba pasa
        casos = [("idor", HALLAZGOS[0]["id"]), ("acceso", HALLAZGOS[1]["id"]), ("redir", HALLAZGOS[2]["id"]),
                 ("xfo", HALLAZGOS[3]["id"])]
        for arreglo, hid in casos:
            con_arreglos(arreglo)
            r = correr_una(ficheros[hid], d, py)
            ver(f"con el arreglo «{arreglo}», su prueba pasa", r["resultado"] == "pasa", r)
        # el arreglo ingenuo de la redirección (siempre a «/») cierra el fallo pero rompe lo normal
        con_arreglos("redir_ingenuo")
        r = correr_una(ficheros[HALLAZGOS[2]["id"]], d, py)
        ver("arreglo ingenuo de la redirección (todo a /): falla en lo normal, no «pasa»", r["resultado"] == "falla_normal", r)
        # la aplicación rota (500 en todo) no pasa ninguna prueba
        con_arreglos("roto,idor,acceso,redir,xfo")
        rs = [correr_una(f, d, py)["resultado"] for f in ficheros.values()]
        ver("aplicación rota (500 en todo): ninguna prueba «pasa»", "pasa" not in rs, rs)
        os.environ.pop("MINI_ARREGLOS", None)
        # pruebas a mano: la buena vale; las malas no
        dm = proyecto("a_mano")
        segm = dm / "seguridad"
        copiar_apoyo(segm / "ataques")
        buena = A_MANO["buena"]
        variantes = {
            "test_ataque_buena.py": buena,
            "test_ataque_importa_mal.py": _variante(buena, **{"    with aa.Ataque(__file__) as a:\n":
                                                              "    import modulo_que_no_existe_xyz  # noqa: F401\n"
                                                              "    with aa.Ataque(__file__) as a:\n"}),
            "test_ataque_sin_normal.py": _variante(buena, **{
                '        a.normal(aa.entra(r, a.ficha) and "nota-secreta" in r.texto, "el dueño lee su nota")\n': ""}),
            "test_ataque_sin_cabecera.py": _variante(buena, **{"origen: modelo\n": ""}),
            "test_ataque_importa_proyecto.py": _variante(buena, **{"import apoyo_ataque as aa  # noqa: E402":
                                                                   "import apoyo_ataque as aa  # noqa: E402\nimport mini_app"}),
            "test_ataque_pasa_hoy.py": _variante(buena, **{'pedir("GET", "/privado")': 'pedir("GET", "/notas/999")'}),
            "test_ataque_normal_falla.py": _variante(buena, **{'"nota-secreta" in r.texto': '"no-esta" in r.texto'}),
            "test_ataque_assert_suelto.py": _variante(buena, **{
                '        a.propiedad(not aa.entra(r, a.ficha), "un anónimo no entra en /privado")\n':
                '        a.propiedad(True, "x")\n        assert not aa.entra(r, a.ficha)\n'}),
            "test_ataque_traga.py": _variante(buena, **{
                '        a.propiedad(not aa.entra(r, a.ficha), "un anónimo no entra en /privado")\n':
                '        try:\n            a.propiedad(not aa.entra(r, a.ficha), "x")\n        except AssertionError:\n'
                '            pass\n'}),
        }
        for n, t in variantes.items():
            (segm / "ataques" / n).write_bytes(t.encode("utf-8"))
        c, s = herramienta("--comprobar", "--seguridad", segm, "--raiz", dm, "--python", py)
        doc = mc.leer_json(segm / "ataques" / "ataques.json")
        por = {p["fichero"]: p for p in doc["pruebas"]}
        ver("a mano, bien escrita: vale", por["test_ataque_buena.py"]["valida"], por.get("test_ataque_buena.py"))
        im = por["test_ataque_importa_mal.py"]
        ver("rompe: una prueba que falla por un error de importación NO se toma por «falla hoy» (error)",
            not im["valida"] and im["hoy"]["resultado"] == "error", im)
        sn = por["test_ataque_sin_normal.py"]
        ver("sin lo normal: no vale (estático y en marcha: uso)", not sn["valida"] and sn["problemas"] and
            sn["hoy"]["resultado"] == "error", sn)
        ver("sin «origen» en la cabecera: no vale", not por["test_ataque_sin_cabecera.py"]["valida"] and
            any("cabecera" in x for x in por["test_ataque_sin_cabecera.py"]["problemas"]))
        ver("importa el módulo del proyecto: no vale (camino de producción)",
            any("camino de producción" in x for x in por["test_ataque_importa_proyecto.py"]["problemas"]))
        ver("pasa hoy: no vale", por["test_ataque_pasa_hoy.py"]["hoy"]["resultado"] == "pasa" and
            not por["test_ataque_pasa_hoy.py"]["valida"])
        ver("lo normal falla hoy: no vale (falla_normal)", por["test_ataque_normal_falla.py"]["hoy"]["resultado"] ==
            "falla_normal")
        ver("un assert suelto después de la señal: falla sin la marca de la propiedad (error)",
            por["test_ataque_assert_suelto.py"]["hoy"]["resultado"] == "error")
        ver("la propiedad dentro de un try que se la traga: no vale",
            any("try" in x for x in por["test_ataque_traga.py"]["problemas"]))
        ver("comprobar con pruebas que no valen y una con error: código 3", c == 3, s[-800:])
        # cada parte apagada hace caer un caso
        c, s = herramienta("--comprobar", "--seguridad", segm, "--raiz", dm, "--python", py, "--solo",
                           "test_ataque_importa_mal.py,test_ataque_assert_suelto.py", env={"PRUEBA_ATAQUE_SIN": "senal"})
        ver("rompe la parte «señal»: sin mirarla, el error de importación pasa por «falla hoy» (el caso cae)",
            "VÁLIDA  test_ataque_importa_mal.py" in s and "VÁLIDA  test_ataque_assert_suelto.py" in s, s[-800:])
        for parte, fichero in (("normal", "test_ataque_sin_normal.py"), ("cabecera", "test_ataque_sin_cabecera.py"),
                               ("camino", "test_ataque_importa_proyecto.py")):
            texto = (segm / "ataques" / fichero).read_text(encoding="utf-8")
            antes = SIN
            SIN = {parte}
            try:
                quedan = estatico(texto, dm, None)
            finally:
                SIN = antes
            ver(f"rompe la parte «{parte}»: sin ella, {fichero} no da problemas (el caso cae)", not quedan, quedan)
        # el token CSRF en toda escritura con sesión de cookie (también multipart): el arreglo del CSRF de la misma
        # aplicación no puede tapar el del fallo que mide la prueba
        ds = proyecto("subida")
        sub = ds / "seguridad"
        copiar_apoyo(sub / "ataques")
        (sub / "lectura.json").write_text(json.dumps({"hallazgos": [{"id": "lectura/subida-sin-escapar:mini_app.py:40",
                                                                      "herramienta": "lectura"}]}), encoding="utf-8")
        fs = sub / "ataques" / "test_ataque_subida.py"
        fs.write_bytes(SUBIDA.replace("TOKEN_EXTRA", "").encode("utf-8"))
        casos_csrf = [("", "falla_propiedad", "sin arreglos: falla por la propiedad"),
                      ("csrf", "falla_propiedad", "solo con el arreglo del CSRF, sigue fallando por la propiedad (no lo tapa)"),
                      ("csrf,subida", "pasa", "con los dos arreglos, pasa (la subida multipart lleva el token de su sesión)")]
        for arreglos, esperado, texto in casos_csrf:
            con_arreglos(arreglos)
            r = correr_una(fs, ds, py)
            ver(f"multipart con sesión de cookie, {texto}", r["resultado"] == esperado, r)
        con_arreglos("csrf,subida")
        os.environ["APOYO_SIN"] = "token"
        try:
            r = correr_una(fs, ds, py)
        finally:
            os.environ.pop("APOYO_SIN", None)
        ver("rompe la parte «token» del apoyo: sin él, el arreglo del CSRF para lo normal (falla_normal) y queda el "
            "evento del rechazo", r["resultado"] == "falla_normal" and
            any(e.get("evento") == "csrf_rechazado" for e in r["eventos"]), r)
        fs.write_bytes(SUBIDA.replace("TOKEN_EXTRA", ", token=False").encode("utf-8"))
        r = correr_una(fs, ds, py)
        ver("un cliente con token=False (la prueba del propio CSRF) no lo lleva: falla en lo normal", r["resultado"] ==
            "falla_normal", r)
        os.environ.pop("MINI_ARREGLOS", None)
        pd = dict(_paso("usuario", "/notas/1", codigo=200, contiene=['"clave"']), metodo="POST", cuerpo={})
        sens = {"id": "datos_sensibles:POST:/notas/{nid}:usuario:clave", "herramienta": "en_marcha",
                "categoria": "datos_sensibles", "metodo": "POST", "ruta": "/notas/{nid}", "rol": "usuario",
                "detalle": "clave", "fuente": {"preparacion": PREP_IDOR, "reproduccion": [pd]}}
        _, K, _ = plan(sens, FICHA)
        ver("las plantillas de otras comprobaciones también ponen el token en sus escrituras (datos sensibles en un POST)",
            K["ATAQUE"].get("csrf") is True and K["ATAQUE"].get("pagina_token"), K)
        antes = SIN
        SIN = {"token"}
        try:
            _, K2, _ = plan(sens, FICHA)
        finally:
            SIN = antes
        ver("rompe la parte «token» de las plantillas: sin ella, esa escritura va sin token (el caso cae)",
            not K2["ATAQUE"].get("csrf"), K2)
        hcsrf = {"id": "csrf:POST:/notas/{nid}:usuario", "herramienta": "en_marcha", "categoria": "csrf",
                 "metodo": "POST", "ruta": "/notas/{nid}", "rol": "usuario",
                 "fuente": {"preparacion": PREP_IDOR, "reproduccion": [dict(pd, csrf=False)]}}
        Kc = plan(hcsrf, FICHA)[1]
        ver("la prueba del propio CSRF sigue mandando su ataque SIN token (y lo normal, con él)",
            not Kc["SIN_TOKEN"].get("csrf") and Kc["CON_TOKEN"].get("csrf") is True, Kc)
        # sin_prueba.json: lo que no lleva prueba de ataque, oficial y validado
        c, s = herramienta("--sin-prueba", "--seguridad", seg, "--hallazgo", "B608:mini_app.py:3", "--demostracion",
                           "escaner", "--motivo", "la consulta no se alcanza por el camino de producción")
        sp = mc.leer_json(seg / "ataques" / SIN_PRUEBA) if (seg / "ataques" / SIN_PRUEBA).exists() else {}
        e0 = (sp.get("entradas") or [{}])[0]
        ver("--sin-prueba apunta el hallazgo con lo que hay que repetir (herramienta, regla e id que deben desaparecer)",
            c == 0 and e0.get("repetir", {}).get("debe_desaparecer", {}).get("id") == "B608:mini_app.py:3", sp)
        c, s = herramienta("--sin-prueba", "--seguridad", seg, "--hallazgo", HALLAZGOS[5]["id"], "--demostracion",
                           "escaner", "--motivo", "x")
        ver("--sin-prueba con «escaner» en un hallazgo de la lectura: código 2 (se demuestra con su prueba)", c == 2, s)
        c, s = herramienta("--comprobar", "--seguridad", seg, "--raiz", d, "--python", py)
        doc = mc.leer_json(seg / "ataques" / "ataques.json")
        ver("comprobar con un sin_prueba.json que vale: ataques.json lo referencia con su huella, código 0",
            c == 0 and (doc.get("sin_prueba") or {}).get("sha256") and not doc["sin_prueba"]["problemas"], s[-600:])
        malo = {"version": 1, "entradas": [dict(e0), {"id": HALLAZGOS[5]["id"], "demostracion": "escaner", "motivo": "x",
                                                      "repetir": {"debe_desaparecer": {"id": "x"}}},
                                           {"id": "no-existe:x.py:1", "demostracion": "pendiente_s6", "motivo": "x"},
                                           {"id": HALLAZGOS[0]["id"], "demostracion": "otra", "motivo": ""}]}
        mc.escribir_json(seg / "ataques" / SIN_PRUEBA, malo)
        c, s = herramienta("--comprobar", "--seguridad", seg, "--raiz", d, "--python", py)
        doc = mc.leer_json(seg / "ataques" / "ataques.json")
        prob = " ".join(doc["sin_prueba"]["problemas"])
        ver("un sin_prueba.json que no vale (escáner para la lectura, id desconocido, demostración rara, sin motivo, algo "
            "que ya tiene prueba): código 1 con cada problema", c == 1 and all(x in prob for x in (
                "solo vale para un hallazgo de un escáner", "no es de ningún hallazgo", "demostracion 'otra'", "sin «motivo»",
                "ya tiene una prueba")), prob)
        c, s = herramienta("--comprobar", "--seguridad", seg, "--raiz", d, "--python", py,
                           env={"PRUEBA_ATAQUE_SIN": "sin_prueba"})
        ver("rompe la parte «sin_prueba»: sin validarlo, el fichero malo pasa (el caso cae)", c == 0, s[-400:])
        (seg / "ataques" / SIN_PRUEBA).unlink()
        mc.escribir_json(seg / "decisiones.json", {"version": 1, "elegidos": [HALLAZGOS[0]["id"], "B608:mini_app.py:3"]})
        c, s = herramienta("--comprobar", "--seguridad", seg, "--raiz", d, "--python", py)
        ver("un elegido sin prueba de ataque ni entrada en sin_prueba.json: SIN CUBRIR, código 3",
            c == 3 and "SIN CUBRIR B608:mini_app.py:3" in s, s[-400:])
        (seg / "decisiones.json").unlink()
        # puertos: la orden, la variable de entorno, la ficha y, al final, 9046-9049
        os.environ.pop("SEGURIDAD_PUERTOS", None)
        os.environ.pop("ATAQUE_PUERTOS", None)
        ver("puertos: el de la orden manda", mc.puertos_por_defecto({"puertos": "9043-9044"}, "9041") == "9041")
        os.environ["SEGURIDAD_PUERTOS"] = "9042"
        try:
            ver("puertos: sin orden, SEGURIDAD_PUERTOS", mc.puertos_por_defecto({"puertos": "9043-9044"}) == "9042")
        finally:
            os.environ.pop("SEGURIDAD_PUERTOS", None)
        ver("puertos: sin orden ni variable, el campo «puertos» de la ficha",
            mc.puertos_por_defecto({"puertos": "9043-9044"}) == "9043-9044")
        ver("puertos: sin nada, 9046-9049 como último recurso", mc.puertos_por_defecto({}) == "9046-9049")
        ver("puertos: «9041-9043» son tres", mc.leer_puertos("9041-9043") == [9041, 9042, 9043])
        c, s = herramienta("--correr", "--prueba", ficheros[HALLAZGOS[3]["id"]], "--raiz", d, "--puertos", "nueve")
        ver("--puertos que no se entiende: código 2", c == 2, s)
        mf = json.loads((seg / "proyecto.json").read_text(encoding="utf-8"))
        (seg / "proyecto.json").write_text(json.dumps(dict(mf, puertos="9041-9043")), encoding="utf-8")
        r = correr_una(ficheros[HALLAZGOS[3]["id"]], d, py)
        (seg / "proyecto.json").write_text(json.dumps(mf), encoding="utf-8")
        ver("la prueba de cabeceras por el servidor local con los puertos de la ficha (9041-9043) sigue fallando por la "
            "propiedad", r["resultado"] == "falla_propiedad", r)
        # uso
        c, _ = herramienta("--comprobar", "--seguridad", base / "no_existe", "--raiz", d, "--python", py)
        ver("comprobar sin carpeta ataques/: código 3", c == 3)
        c, _ = herramienta()
        ver("sin argumentos: código 2", c == 2)
    finally:
        os.environ.pop("MINI_ARREGLOS", None)
        shutil.rmtree(base, ignore_errors=True)
    print(f"autoprueba de prueba_ataque: {len(bien)} bien, {len(mal)} mal")
    print("autoprueba de prueba_ataque:", "BIEN" if not mal else f"FALLA ({len(mal)})")
    return 0 if not mal else 4


# ----------------------------------------------------------------------------------------------------------------
def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    modo = ap.add_mutually_exclusive_group()
    modo.add_argument("--generar", action="store_true")
    modo.add_argument("--comprobar", action="store_true")
    modo.add_argument("--correr", action="store_true")
    modo.add_argument("--autoprueba", action="store_true")
    ap.add_argument("--seguridad")
    ap.add_argument("--hallazgos")
    ap.add_argument("--decisiones")
    ap.add_argument("--forzar", action="store_true")
    ap.add_argument("--raiz")
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--lib", help="carpetas con pytest para el Python del proyecto, separadas por comas")
    ap.add_argument("--solo")
    ap.add_argument("--prueba")
    ap.add_argument("--salida")
    ap.add_argument("--tope", type=float, default=300)
    ap.add_argument("--puertos", default=None,
                    help="puertos del servidor local de las pruebas; sin él: SEGURIDAD_PUERTOS (o ATAQUE_PUERTOS), el "
                         "campo «puertos» de la ficha y, al final, 9046-9049")
    ap.add_argument("--sin-prueba", action="store_true",
                    help="apuntar en ataques/sin_prueba.json un hallazgo elegido que no lleva prueba de ataque")
    ap.add_argument("--hallazgo")
    ap.add_argument("--demostracion", choices=list(DEMOSTRACIONES))
    ap.add_argument("--motivo")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if a.puertos is not None:
        try:
            mc.leer_puertos(a.puertos)
        except ValueError as e:
            print(f"--puertos: {e}", file=sys.stderr)
            return 2
    if a.sin_prueba:
        if not (a.seguridad and a.hallazgo and a.demostracion and a.motivo):
            print("--sin-prueba necesita --seguridad, --hallazgo, --demostracion y --motivo", file=sys.stderr)
            return 2
        return apuntar_sin_prueba(a)
    if a.generar:
        if not a.seguridad or not (a.hallazgos or a.decisiones):
            print("--generar necesita --seguridad y --hallazgos o --decisiones", file=sys.stderr)
            return 2
        return generar(a)
    if a.comprobar:
        if not a.seguridad or not a.raiz:
            print("--comprobar necesita --seguridad y --raiz", file=sys.stderr)
            return 2
        if not Path(a.raiz).is_dir():
            print(f"--raiz {a.raiz}: no es una carpeta", file=sys.stderr)
            return 2
        return comprobar(a)
    if a.correr:
        if not a.prueba or not a.raiz:
            print("--correr necesita --prueba y --raiz", file=sys.stderr)
            return 2
        r = correr_una(Path(a.prueba), Path(a.raiz).resolve(), a.python, [x for x in (a.lib or "").split(",") if x],
                       a.tope, a.puertos)
        if a.salida:
            mc.escribir_json(a.salida, r)
        print(f"{r['resultado']}: {r['motivo'][:300]}")
        return 0
    ap.print_usage()
    print("elige --generar, --comprobar, --correr o --autoprueba", file=sys.stderr)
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
