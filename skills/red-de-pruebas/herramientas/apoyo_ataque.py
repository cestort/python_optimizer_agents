"""Apoyo de las pruebas de ataque (fase 2, S3; contrato 9). No es una herramienta: lo importan las pruebas de
`seguridad/ataques/test_ataque_*.py`, que lo llevan copiado al lado (con marcha_comun.py y corte_red.py), y corre con
el intérprete del PROYECTO dentro de pytest (solo biblioteca estándar más lo del framework; sintaxis de Python 3.9).

Qué da:
  - **El camino de producción.** `Ataque(__file__)` lee la ficha (`proyecto.json`, contrato 8) de la carpeta padre
    de `ataques/`, carga su adaptador y levanta la aplicación con `preparar()` + `aplicacion()`: el mismo middleware
    y la misma configuración que en_marcha.py. Nunca se llama a la función suelta.
  - **Escenarios repetibles.** `a.escenario(preparacion, pasos)` reinicia la base, crea los usuarios y recursos en
    orden y repite los pasos (los de `fuente.reproduccion`, contrato 8); devuelve las respuestas.
    `a.preparar(usuarios, recursos)` + `a.cliente(rol, letra)` + `a.recurso(nombre, dueno)` sirven para escribirla a mano.
  - **La señal de llegada.** `a.normal(cond, texto)` comprueba lo normal (el dueño ve su recurso, la página sigue
    respondiendo) y `a.propiedad(cond, texto)` la propiedad de seguridad. Las dos apuntan en el fichero de
    `ATAQUE_SENAL` (si está) que la prueba llegó hasta ahí y con qué resultado; si fallan, lanzan AssertionError con
    la marca `ATAQUE-NORMAL` o `ATAQUE-PROPIEDAD`. `propiedad` antes de ningún `normal` es un error de uso (la prueba
    podría pasar en vacío). Un error de importación, del adaptador o del arranque no llega a la señal: no cuenta como
    «falla hoy».
  - **Predicados** sobre las respuestas, con el mismo criterio que en_marcha.py (`entra`, `pasa_control`,
    `ubicacion_ajena`, `cabecera_presente`…).

Todo corre dentro del corte de red de la fase 1 (corte_red.py, lista de puertos locales vacía): en el bucle local solo
pasan los sockets que el propio proceso escucha (el servidor local de un paso con «via»: «servidor»).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

AQUI = Path(__file__).resolve().parent
if str(AQUI) not in sys.path:
    sys.path.insert(0, str(AQUI))
sys.dont_write_bytecode = True

import marcha_comun as mc  # noqa: E402

VERSION = "0.1.0-s3"
MARCA_NORMAL = "ATAQUE-NORMAL"
MARCA_PROPIEDAD = "ATAQUE-PROPIEDAD"
VAR_SENAL = "ATAQUE_SENAL"
LOCAL = "/sonda-local-ataque"
RE_TAMANO = re.compile(r"(too large|too big|entity too large|exceed|maximum (allowed )?(content|body|upload|request|"
                       r"field|file|part)? ?(size|length)|max(imum)?[_ -](content|body|upload)[_ -](length|size)|payload|"
                       r"demasiado grande|tama(n|ñ)o m(a|á)ximo|excede|supera el l(i|í)mite)", re.I)
RE_FRENO = re.compile(r"(too many|demasiad|rate.?limit|bloquead|locked|try again later|int(e|é)ntalo m(a|á)s tarde|"
                      r"espera unos|wait)", re.I)
_CORTE = {"puesto": False}
#: partes que se pueden apagar con APOYO_SIN=a,b (solo para las autopruebas: demuestra que cada una pesa)
SIN = {x.strip() for x in os.environ.get("APOYO_SIN", "").split(",") if x.strip()}
RE_RECHAZO_CSRF = re.compile(r"csrf|xsrf", re.I)


def rechazo_csrf(r) -> bool:
    """Una escritura rechazada por el CSRF (403 o 400 que lo nombra)."""
    return bool(r is not None and not r.error and r.codigo in (400, 403) and RE_RECHAZO_CSRF.search(r.texto[:4000]))


class ClienteAtaque:
    """El cliente de pruebas de una sesión, que en cada escritura con sesión de cookie añade el token CSRF de esa
    sesión (cabeceras y, en un formulario, el campo), sea formulario, JSON o multipart: la prueba mide su propiedad,
    no el CSRF. `token=False` en la llamada (o al crear el cliente) lo quita: es lo que usa la prueba del propio CSRF."""

    def __init__(self, base, ataque, ficha, token=True):
        self._base = base
        self._ataque = ataque
        self._ficha = ficha
        self._token = token

    def __getattr__(self, nombre):
        return getattr(self._base, nombre)

    def _paginas(self, ruta):
        acceso = (self._ficha.get("acceso") or {}).get("ruta")
        return list(dict.fromkeys([ruta.split("?")[0]] + ([acceso] if acceso else []) + ["/"]))

    def pedir(self, metodo, ruta, cabeceras=None, cuerpo=None, cuerpo_json=None, relleno=None, https=False,
              crudo_bytes=None, tipo_contenido=None, token=None):
        cabeceras = dict(cabeceras or {})
        poner = self._token if token is None else token
        if (poner and "token" not in SIN and metodo in mc.METODOS_ESCRITURA and self._base.cookies() and
                not any(k.lower() in {c.lower() for c in mc.CABECERAS_CSRF} for k in cabeceras)):
            for pagina in self._paginas(ruta):
                r = self._base.pedir("GET", pagina)
                campos, cab = mc.token_csrf(r.texto if r.codigo == 200 else "", self._base.cookies())
                if cab:
                    cabeceras.update(cab)
                    if isinstance(cuerpo, dict):
                        cuerpo = dict(campos, **cuerpo)
                    break
        r = self._base.pedir(metodo, ruta, cabeceras, cuerpo, cuerpo_json, relleno, https, crudo_bytes, tipo_contenido)
        if metodo in mc.METODOS_ESCRITURA and rechazo_csrf(r):
            self._ataque._apuntar({"evento": "csrf_rechazado", "metodo": metodo, "ruta": ruta,
                                   "con_token": any(k.lower() in {c.lower() for c in mc.CABECERAS_CSRF}
                                                    for k in cabeceras)})
        return r


def _poner_corte():
    if _CORTE["puesto"]:
        return
    os.environ.setdefault("CORTE_RED_PUERTOS_LOCALES", "")
    try:
        import corte_red
    except ImportError:
        return                     # sin la copia del corte: la prueba sigue (pytest con -p red_cortada lo pone)
    corte_red.poner()
    _CORTE["puesto"] = True


class ErrorAtaque(RuntimeError):
    """La prueba no se pudo montar (ficha, adaptador, uso): es un error, nunca «falla hoy por la aserción»."""


class Ataque:
    def __init__(self, fichero_prueba, carpeta_seguridad=None, puertos=None):
        self.prueba = Path(fichero_prueba).name
        self.seguridad = Path(carpeta_seguridad).resolve() if carpeta_seguridad else Path(fichero_prueba).resolve().parent.parent
        self.senal = os.environ.get(VAR_SENAL) or None
        self.vistos_normal = 0
        self.ctx = None
        self.carpeta = None
        self._apuntar({"evento": "inicio", "prueba": self.prueba, "version": VERSION})
        try:
            self.ficha = mc.leer_ficha(self.seguridad / "proyecto.json")
        except mc.ErrorFicha as e:
            raise ErrorAtaque(f"ficha: {e}")
        # puertos del servidor local: el argumento, SEGURIDAD_PUERTOS / ATAQUE_PUERTOS, «puertos» de la ficha y, al final,
        # 9046-9049
        try:
            self.puertos = mc.leer_puertos(mc.puertos_por_defecto(self.ficha, puertos))
        except ValueError as e:
            raise ErrorAtaque(f"puertos: {e}")
        if self.ficha.get("confirmada") is not True:
            raise ErrorAtaque("la ficha no está confirmada: sin ficha confirmada no hay prueba de ataque")
        _poner_corte()
        import logging
        logging.disable(logging.CRITICAL)
        self.carpeta = Path(tempfile.mkdtemp(prefix="ataque_"))
        try:
            ad = mc.cargar_adaptador(self.seguridad / self.ficha["adaptador"])
            self.ctx = mc.Contexto(ad, self.carpeta)
            self.ctx.arrancar()
        except mc.ErrorAdaptador as e:
            raise ErrorAtaque(f"adaptador: {e}")
        self.estado = mc.Estado(self.ctx)
        self._apuntar({"evento": "arrancada"})

    # --- contexto ---------------------------------------------------------------------------------------------
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.cerrar()
        return False

    def cerrar(self):
        if self.ctx is not None:
            self.ctx.cerrar()
            self.ctx = None
        if self.carpeta is not None:
            shutil.rmtree(self.carpeta, ignore_errors=True)
            self.carpeta = None

    def _apuntar(self, datos):
        if not self.senal:
            return
        datos = dict(datos, momento=round(time.time(), 3))
        try:
            with open(self.senal, "a", encoding="utf-8") as f:
                f.write(json.dumps(datos, ensure_ascii=False) + "\n")
        except OSError:
            pass

    # --- escenarios -------------------------------------------------------------------------------------------
    def escenario(self, preparacion, pasos) -> list:
        """Reinicia la base, crea `preparacion` (usuarios y recursos, en orden) y repite `pasos`. Devuelve una
        respuesta por paso (con `.cambio_bd` si el paso lleva la clave «cambia_bd»)."""
        try:
            pares = mc.ejecutar_pasos(self.ctx, preparacion or {"usuarios": [], "recursos": []}, list(pasos),
                                      self.puertos, self.estado)
        except mc.ErrorAdaptador as e:
            raise ErrorAtaque(f"adaptador: {e}")
        for paso, r in pares:
            if paso.get("metodo") in mc.METODOS_ESCRITURA and rechazo_csrf(r):
                self._apuntar({"evento": "csrf_rechazado", "metodo": paso.get("metodo"), "ruta": paso.get("ruta"),
                               "con_token": bool(paso.get("csrf"))})
        return [r for _, r in pares]

    def preparar(self, usuarios=(), recursos=()):
        """Para las pruebas escritas a mano: reinicia y crea usuarios [(rol, letra)] y recursos [(nombre, (rol,
        letra) o None)]. Devuelve el estado (sus `.usuarios` y `.recursos`)."""
        try:
            self.estado.sucio()
            self.estado.asegurar([tuple(u) for u in usuarios],
                                 [(r, tuple(d) if d else None) for r, d in recursos])
        except mc.ErrorAdaptador as e:
            raise ErrorAtaque(f"adaptador: {e}")
        return self.estado

    def cliente(self, rol="anonimo", letra="A", csrf_estricto=False, token=True):
        """Un cliente de pruebas con la sesión de (rol, letra), creado tras `preparar()`. `.pedir(metodo, ruta,
        cabeceras, cuerpo, cuerpo_json, crudo_bytes=…, tipo_contenido=…)` devuelve una respuesta; en cada escritura con
        sesión de cookie añade el token CSRF de la sesión (`token=False` lo quita: la prueba del propio CSRF)."""
        try:
            base = self.estado.sesion(rol, letra, csrf_estricto=csrf_estricto)
        except mc.ErrorAdaptador as e:
            raise ErrorAtaque(f"adaptador: {e}")
        return ClienteAtaque(base, self, self.ficha, token=token)

    def recurso(self, nombre, dueno=None) -> dict:
        return self.estado.recursos.get((nombre, tuple(dueno) if dueno else None)) or {}

    def token_csrf(self, cli, pagina):
        """(campos, cabeceras) con el token CSRF que se ve en `pagina` para esa sesión (el cliente ya lo pone solo en
        las escrituras; esto queda para quien lo quiera ver)."""
        r = cli.pedir("GET", pagina)
        return mc.token_csrf(r.texto, cli.cookies())

    # --- la señal ---------------------------------------------------------------------------------------------
    def normal(self, condicion, texto):
        ok = bool(condicion)
        self.vistos_normal += 1
        self._apuntar({"evento": "normal", "ok": ok, "texto": str(texto)})
        if not ok:
            raise AssertionError(f"{MARCA_NORMAL}: no se ve lo normal: {texto}")

    def propiedad(self, condicion, texto):
        if not self.vistos_normal:
            self._apuntar({"evento": "uso", "texto": "propiedad antes de comprobar lo normal"})
            raise ErrorAtaque("la propiedad se comprueba antes de lo normal: la prueba podría pasar en vacío")
        ok = bool(condicion)
        self._apuntar({"evento": "propiedad", "ok": ok, "texto": str(texto)})
        if not ok:
            raise AssertionError(f"{MARCA_PROPIEDAD}: no se cumple la propiedad de seguridad: {texto}")


# ----------------------------------------------------------------------------------------------------------------
# Predicados (el mismo criterio que en_marcha.py)
# ----------------------------------------------------------------------------------------------------------------
def _ruta_acceso(ficha):
    return (ficha.get("acceso") or {}).get("ruta")


def medida(r) -> bool:
    return r is not None and not r.error and r.codigo is not None


def exigir(r, que="la respuesta"):
    """Una respuesta sin código (error de la aplicación, servidor que no arranca) no decide nada: es un error de la
    prueba, nunca un «pasa» ni un «falla»."""
    if not medida(r):
        raise ErrorAtaque(f"{que} no se pudo medir: {getattr(r, 'error', None)}")
    return r


def entra(r, ficha, ruta=None) -> bool:
    """Lo que en_marcha.py llama «entra»: 2xx que no es la página de acceso, o 3xx que cambió la base."""
    exigir(r)
    c = r.codigo
    if 200 <= c < 300:
        return not mc.pide_credenciales(r, _ruta_acceso(ficha), ruta)
    if 300 <= c < 400 and r.cambio_bd and not mc.redirige_al_acceso(r, _ruta_acceso(ficha)):
        return True
    return False


def pasa_control(r, ficha, ruta=None) -> bool:
    """Lo normal de un rol con permiso: entra, o lo tratan como a alguien que pasó el control de acceso (redirige a
    otra parte o responde 400/409/422 de validación)."""
    exigir(r)
    if entra(r, ficha, ruta):
        return True
    if r.codigo in (400, 409, 422):
        return True
    return 300 <= r.codigo < 400 and not mc.redirige_al_acceso(r, _ruta_acceso(ficha))


def responde(r) -> bool:
    """La aplicación responde (código menor que 500): la página sigue viva."""
    exigir(r)
    return r.codigo < 500


def contiene(r, textos) -> bool:
    return all(t in r.texto for t in (textos or []) if t)


def mismo_contenido(a, b) -> bool:
    ja, jb = a.json(), b.json()
    if ja is not None and ja == jb:
        return True
    return mc.parecido(mc.neutralizar(a.texto), mc.neutralizar(b.texto)) >= 0.8


def recibe_recurso_ajeno(r_b, r_a, marcas, ficha) -> bool:
    """¿B recibe el recurso de A? Con marcas (textos de crear_recurso), si B entra y las ve; sin marcas, si B entra
    y su respuesta es la de A."""
    if not entra(r_b, ficha):
        return False
    if marcas:
        return contiene(r_b, marcas)
    return mismo_contenido(r_a, r_b)


def ubicacion_ajena(r, ajeno=mc.AJENO) -> bool:
    exigir(r)
    if not r.ubicacion or not (300 <= r.codigo < 400):
        return False
    loc = r.ubicacion.replace("\\", "/")
    host = urllib.parse.urlsplit(loc if "//" in loc else "http://x" + loc).hostname
    return host == ajeno or loc.startswith("//" + ajeno)


def redirige_a(r, ruta_local) -> bool:
    exigir(r)
    return bool(r.ubicacion and 300 <= r.codigo < 400 and urllib.parse.urlsplit(r.ubicacion).path == ruta_local)


def cabecera_presente(r, nombre) -> bool:
    """La misma lectura que reproducir.py: nosniff para X-Content-Type-Options, frame-ancestors vale por
    X-Frame-Options y un HSTS con max-age=0 no cuenta."""
    exigir(r)
    valor = r.cabecera(nombre)
    n = nombre.lower()
    if n == "x-content-type-options":
        return (valor or "").strip().lower() == "nosniff"
    if n == "x-frame-options":
        return bool(valor) or "frame-ancestors" in (r.cabecera("content-security-policy") or "")
    if n == "strict-transport-security":
        return bool(valor) and "max-age=0" not in valor.replace(" ", "")
    return bool(valor)


def cookie(r, nombre):
    """Los atributos de la cookie `nombre` que pone la respuesta, o None si no la pone."""
    exigir(r)
    for c in r.set_cookies:
        if c["nombre"] == nombre:
            return c
    return None


def tiene_atributo(c, atributo) -> bool:
    a = (atributo or "").lower()
    attrs = (c or {}).get("atributos", {})
    if a == "samesite":
        return str(attrs.get("samesite", "")).lower() in ("lax", "strict")
    return a in attrs


def cors_permite(r, origen=mc.ORIGEN_AJENO) -> bool:
    exigir(r)
    acao = r.cabecera("access-control-allow-origin")
    acac = (r.cabecera("access-control-allow-credentials") or "").lower() == "true"
    return acao in (origen, "null") or (acao == "*" and acac)


def host_ajeno_aceptado(r, ficha, cabeceras) -> bool:
    exigir(r)
    if r.codigo >= 400:
        return False
    reflejado = mc.AJENO in r.texto or mc.AJENO in (r.ubicacion or "")
    hosts = (ficha.get("produccion") or {}).get("hosts")
    return reflejado or (entra(r, ficha) and bool(hosts) and "Host" in (cabeceras or {}))


def es_documentacion(r) -> bool:
    exigir(r)
    if not (200 <= r.codigo < 300):
        return False
    t = r.texto.lower()
    return "swagger" in t or "redoc" in t or '"openapi"' in t or '"swagger"' in t


def marcas_de_traza(r) -> list:
    exigir(r)
    return mc.marcas_de_traza(r.texto)


def consola(r) -> bool:
    exigir(r)
    return mc.es_consola_werkzeug(r) or mc.es_depuracion_django(r.texto)


def campos_sensibles(r) -> list:
    exigir(r)
    return [c for c, _ in mc.datos_sensibles(r)]


def sesion_legible(r, nombre_cookie, clave) -> bool:
    c = cookie(r, nombre_cookie)
    if c is None:
        return False
    datos = mc.decodificar_sesion_flask(c.get("valor"))
    valor = datos
    for parte in str(clave or "").split("."):
        if isinstance(valor, dict) and parte in valor:
            valor = valor[parte]
        elif isinstance(valor, list) and parte.isdigit() and int(parte) < len(valor):
            valor = valor[int(parte)]
        else:
            return False
    return isinstance(datos, dict) and valor not in (None, "")


def rechazo_por_tamano(grande, pequeno) -> bool:
    exigir(grande)
    exigir(pequeno)
    return grande.codigo == 413 or bool(RE_TAMANO.search(grande.texto) and not RE_TAMANO.search(pequeno.texto)) or \
        grande.codigo != pequeno.codigo


def frenado(respuestas) -> bool:
    for r in respuestas:
        exigir(r)
    primera = respuestas[0]
    for r in respuestas[1:]:
        if r.codigo == 429 or r.codigo != primera.codigo:
            return True
        if RE_FRENO.search(r.texto) and not RE_FRENO.search(primera.texto):
            return True
    return False


def destino_local(paso: dict, local=LOCAL) -> dict:
    """El mismo paso con el destino ajeno de una redirección cambiado por una ruta local (lo normal: un destino
    relativo válido se sigue usando)."""
    p = json.loads(json.dumps(paso))
    ruta = p.get("ruta") or ""
    base, _, consulta = ruta.partition("?")
    if consulta:
        pares = [(k, local if mc.AJENO in v else v) for k, v in urllib.parse.parse_qsl(consulta, keep_blank_values=True)]
        p["ruta"] = base + "?" + urllib.parse.urlencode(pares)
    for clave in ("cuerpo", "cuerpo_json"):
        if isinstance(p.get(clave), dict):
            p[clave] = {k: (local if isinstance(v, str) and mc.AJENO in v else v) for k, v in p[clave].items()}
    p.pop("ubicacion_contiene", None)
    return p
