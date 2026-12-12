"""Comprobaciones de seguridad con la aplicación EN MARCHA, en la copia y solo contra 127.0.0.1 (fase 2, S2): la
matriz de acceso rol × ruta (contrato 6), IDOR, redirección abierta, CSRF, GET que cambian la base, cabeceras,
cookies, CORS, Host ajeno, documentación pública, trazas en los errores, datos sensibles en las respuestas, límites
de cuerpo y de intentos, la sesión de Flask legible y la consola de depuración (vocabulario del contrato 8).

  <python del proyecto> en_marcha.py --seguridad <trabajo>/seguridad [--ficha <proyecto.json>] [--adaptador <a.py>]
                                     [--raiz <copia>] [--carpeta <temporal>] [--puertos 9046-9049] [--tope 1800]
                                     [--solo acceso_anonimo,csrf,…] [--sin-servidor]
  python en_marcha.py --autoprueba

Se ejecuta con el intérprete del PROYECTO (como ajustes.py): solo biblioteca estándar más lo del propio framework.
Todo va dentro del corte de red de la fase 1 (corte_red.py), con CORTE_RED_PUERTOS_LOCALES vacío: en el bucle local
solo pasan los sockets que el propio proceso tiene escuchando (el servidor local de las comprobaciones). La base es la
de usar y tirar que deja el adaptador en la carpeta temporal.

Lee de --seguridad la ficha (`proyecto.json`, contrato 8, con utf-8-sig) y su adaptador (`adaptador_seguridad.py` o
el que diga la ficha, junto a ella). Escribe en --seguridad:
  en_marcha.json   los hallazgos (formato de hallazgos.json, herramienta «en_marcha», id
                   «<comprobación>:<MÉTODO>:<ruta>:<rol>», con «:<detalle>» cuando hay varios del mismo tipo en la
                   misma celda), la cobertura con lo NO COMPROBADO y su motivo, y en `fuente.reproduccion` los pasos
                   que repite reproducir.py del verificador
  matriz.json      la matriz rol × ruta × método: código, redirección, si cambió la base y el juicio

Cerrado por defecto:
  - ficha sin confirmar («confirmada» distinto de true) → no lanza nada, código 3;
  - ficha confirmada con preguntas del borrador sin contestar (campo opcional «preguntas», de ficha_borrador.py) → no
    lanza nada, código 3: sería una ficha confirmada a ciegas;
  - el adaptador o la aplicación escriben en el proyecto (--raiz) fuera de --carpeta → se compara una foto del árbol
    antes de cargar el adaptador, tras preparar() y aplicacion() (código 3, no sigue) y al terminar (código 3 con el
    motivo): la base y los ficheros de prueba van SIEMPRE en la carpeta temporal;
  - adaptador que no carga o falla → código 3 con el motivo; una función que falla deja NO COMPROBADO solo lo que
    dependía de ella;
  - un rol cuya sesión no se distingue de la anónima → sus celdas NO COMPROBADO;
  - un dato de la ficha a null → su comprobación NO COMPROBADO;
  - una respuesta vacía, un 5xx, un 4xx de validación o un error de la aplicación no cuentan como «protegido»;
  - centinela: antes de dar por bueno que algo peligroso no está, cada comprobación tiene que ver lo normal (alguien
    con permiso entra en la ruta, el dueño lee su recurso, la petición con token pasa, el origen permitido recibe
    permiso, el acceso con la clave buena entra…). Si no lo ve, NO COMPROBADO.
  - la base se reinicia entre celdas (reiniciar() del adaptador): dos pasadas dan la misma matriz.

Códigos: 0 todo comprobado y sin hallazgos · 1 hallazgos · 2 uso incorrecto · 3 algo quedó NO COMPROBADO (manda
sobre el 1) · 4 la herramienta falló.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
VERSION = "0.2.0-s2"

COMPROBACIONES = ["acceso_anonimo", "acceso_rol", "idor_lectura", "idor_escritura", "redireccion_abierta", "csrf",
                  "get_cambia_datos", "cabeceras", "cookies", "cors", "host_ajeno", "docs_publicos", "traza_en_error",
                  "datos_sensibles", "limite_cuerpo", "limite_intentos", "sesion_legible", "consola_depuracion"]
#: la fila de las tablas de la investigación (contrato 5) de cada comprobación
CATEGORIA_TABLA = {"acceso_anonimo": "D5", "acceso_rol": "D5", "idor_lectura": "D5", "idor_escritura": "D5",
                   "redireccion_abierta": "D-M5", "csrf": "A7", "get_cambia_datos": "C15", "cabeceras": "C16",
                   "cookies": "C17", "cors": "C19", "host_ajeno": "C22", "docs_publicos": "A6", "traza_en_error": "C18",
                   "datos_sensibles": "A5", "limite_cuerpo": "C20", "limite_intentos": "C21", "sesion_legible": "F6",
                   "consola_depuracion": "F1"}
PARAMS_REDIRECCION = ["next", "url", "redirect", "redirect_to", "redirect_uri", "return", "return_to", "returnTo",
                      "continue", "goto", "r", "siguiente", "destino", "volver"]
RUTAS_DOCS = ["/docs", "/redoc", "/openapi.json", "/swagger", "/swagger-ui", "/api/docs", "/schema"]
RUTA_404 = "/no-existe-en-marcha-404"
#: hallazgos de cabeceras por ruta como mucho, por cabecera (las que pasan se cuentan en la cobertura)
TOPE_CABECERAS = 40
#: señal de un rechazo por tamaño en el texto de una respuesta
RE_TAMANO = re.compile(r"(too large|too big|entity too large|exceed|maximum (allowed )?(content|body|upload|request|"
                       r"field|file|part)? ?(size|length)|max(imum)?[_ -](content|body|upload)[_ -](length|size)|payload|"
                       r"demasiado grande|tama(n|ñ)o m(a|á)ximo|excede|supera el l(i|í)mite)", re.I)
#: señal de un freno en el acceso (cuenta solo si no estaba en la primera respuesta)
RE_FRENO = re.compile(r"(too many|demasiad|rate.?limit|bloquead|locked|try again later|int(e|é)ntalo m(a|á)s tarde|"
                      r"espera unos|wait)", re.I)
#: partes que se pueden apagar con EN_MARCHA_SIN=a,b (solo para la autoprueba: demuestra que cada parte pesa)
SIN = {x.strip() for x in os.environ.get("EN_MARCHA_SIN", "").split(",") if x.strip()}


def poner_corte():
    """El corte de red de la fase 1 con la lista de puertos locales VACÍA: solo pasan los sockets que este proceso
    tiene escuchando (el servidor local). Se pone antes de cargar el adaptador y la aplicación."""
    os.environ["CORTE_RED_PUERTOS_LOCALES"] = ""
    if str(AQUI) not in sys.path:
        sys.path.insert(0, str(AQUI))
    import corte_red
    corte_red.poner()
    return corte_red


import marcha_comun as mc  # noqa: E402


class Marcha:
    def __init__(self, ficha, ruta_ficha, ruta_adaptador, raiz, carpeta, puertos, tope, solo, con_servidor, orden):
        self.ficha, self.ruta_ficha, self.ruta_adaptador = ficha, Path(ruta_ficha), Path(ruta_adaptador)
        self.raiz, self.carpeta, self.puertos, self.tope = Path(raiz), Path(carpeta), puertos, tope
        self.solo = set(solo or COMPROBACIONES)
        self.con_servidor = con_servidor
        self.orden = orden
        self.roles = list(ficha["roles"])
        self.hallazgos = {}
        self.no_comprobado = []
        self.no_aplica = []
        self.bien = {c: 0 for c in COMPROBACIONES}
        self.celdas = []
        self.respuestas = {}
        self.cookies_vistas = []
        self.sensibles = {}
        self.errores = []
        self.roles_info = {}
        self.ruido = {}
        self.t0 = time.time()
        self.ctx = self.estado = self.ad = None
        self.servidor = None
        self.servidor_info = {"arrancado": False}
        self._acceso = None
        self._pagina_token = None

    # --------------------------------------------------------------------------------------------------------
    def agotado(self):
        return time.time() - self.t0 > self.tope

    def nc(self, comprobacion, ruta, rol, motivo, metodo=None):
        e = {"comprobacion": comprobacion, "ruta": ruta, "rol": rol, "motivo": motivo}
        if metodo:
            e["metodo"] = metodo
        if e not in self.no_comprobado:
            self.no_comprobado.append(e)

    def na(self, comprobacion, motivo, ruta="*"):
        e = {"comprobacion": comprobacion, "ruta": ruta, "motivo": motivo}
        if e not in self.no_aplica:
            self.no_aplica.append(e)

    def pide(self, comprobacion):
        if comprobacion not in self.solo:
            return False
        if self.agotado():
            self.nc(comprobacion, "*", "*", f"pasó el tope de {self.tope:g} s antes de llegar a esta comprobación")
            return False
        return True

    def rel(self, fichero):
        if not fichero:
            return None
        try:
            return Path(fichero).resolve().relative_to(self.raiz.resolve()).as_posix()
        except ValueError:
            return None

    def hallazgo(self, comp, metodo, ruta, rol, salida, pasos, preparacion=None, detalle=None, fila=None, nota=None):
        hid = f"{comp}:{metodo}:{ruta}:{rol}" + (f":{detalle}" if detalle else "")
        if hid in self.hallazgos:
            return
        fichero = self.rel(fila.get("fichero")) if fila else None
        self.hallazgos[hid] = {
            "id": hid, "regla": comp, "herramienta": "en_marcha", "conjunto_reglas": None, "fichero": fichero,
            "linea": fila.get("linea") if (fila and fichero) else None, "categoria": comp,
            "categoria_tabla": CATEGORIA_TABLA.get(comp), "metodo": metodo, "ruta": ruta, "rol": rol,
            "detalle": detalle, "prioridad": None, "triaje": "sin_triar",
            "fuente": {"orden": self.orden, "version": f"en_marcha.py {VERSION}", "salida": salida[:2000],
                       "preparacion": preparacion or {"usuarios": [], "recursos": []}, "reproduccion": pasos},
            "ficha": None, **({"nota": nota} if nota else {})}

    def escrito_fuera(self) -> list:
        """Lo que apareció o cambió en el proyecto (fuera de la carpeta temporal) desde la foto de arrancar()."""
        if getattr(self, "foto", None) is None or "foto" in SIN:
            return []
        return mc.cambios_arbol(self.foto, mc.foto_arbol(self.raiz, [self.carpeta]))

    # --------------------------------------------------------------------------------------------------------
    def arrancar(self):
        # la foto del proyecto ANTES de cargar el adaptador: si preparar() o aplicacion() escriben fuera de la carpeta
        # temporal (la base por defecto del proyecto, un fichero de claves…), se para aquí con código 3
        self.foto = mc.foto_arbol(self.raiz, [self.carpeta])
        self.ad = mc.cargar_adaptador(self.ruta_adaptador)
        if self.ad.FRAMEWORK != self.ficha["framework"]:
            raise mc.ErrorAdaptador(f"la ficha dice {self.ficha['framework']} y el adaptador {self.ad.FRAMEWORK}")
        if "reinicio" in SIN:
            self.ad.reiniciar = lambda: None
        self.ctx = mc.Contexto(self.ad, self.carpeta)
        self.ctx.arrancar()
        fuera = self.escrito_fuera()
        if fuera:
            raise mc.ErrorAdaptador("preparar() o aplicacion() escribieron en el proyecto, fuera de la carpeta temporal "
                                    f"({len(fuera)}: {'; '.join(fuera[:8])}): la base y los ficheros de prueba van "
                                    "SIEMPRE en `carpeta`, nunca los del proyecto. Redirige la base (y lo que escriba "
                                    "la aplicación) a la carpeta que recibe preparar()")
        self.estado = mc.Estado(self.ctx)
        if "huella_bd" in SIN:
            self.ctx.huella = lambda: None
        filas, avisos = mc.enumerar(self.ctx.app, self.ctx.framework)
        for a in avisos:
            self.nc("acceso_anonimo", "*", "*", f"rutas sin recorrer: {a}")
        self.filas = []
        for f in filas:
            if f["tipo"] in ("estatico", "websocket", "montada"):
                self.na("acceso_anonimo", f"{f['tipo']}: no se prueba", f["ruta"])
                continue
            motivo = mc.excluida(self.ficha, f["metodo"], f["ruta"])
            if motivo:
                self.nc("*", f["ruta"], "*", f"excluida en la ficha: {motivo}", f["metodo"])
                continue
            self.filas.append(f)
        self.filas.sort(key=lambda f: (f["ruta"], f["metodo"]))
        if self.ctx.huella() is None:
            self.nc("get_cambia_datos", "*", "*", "no hay una base SQLite en la carpeta temporal ni huella_bd() en el "
                    "adaptador: no se puede saber si una petición cambia la base")

    def ruta_acceso(self):
        return (self.ficha.get("acceso") or {}).get("ruta")

    def es_docs(self, ruta):
        app = self.ctx.app
        extra = [getattr(app, n, None) for n in ("docs_url", "redoc_url", "openapi_url")] if \
            self.ctx.framework == "fastapi" else []
        return ruta in RUTAS_DOCS or ruta in [e for e in extra if e] or ruta.startswith("/docs/") or \
            bool(re.search(r"/(swagger|openapi)(\.json|\.ya?ml)?$|/(docs|redoc|swagger-ui|swaggerui)/?$", ruta))

    # --------------------------------------------------------------------------------------------------------
    # Recursos para rellenar los parámetros
    # --------------------------------------------------------------------------------------------------------
    def recurso_para(self, ruta):
        return mc.recurso_para(self.ficha, ruta)[0]

    def preparar_celda(self, fila, rol):
        return mc.preparar_celda(self.ficha, fila, rol)

    def preparacion(self, usuarios, recursos):
        return mc.preparacion(usuarios, recursos)

    # --------------------------------------------------------------------------------------------------------
    # Sesiones: ¿entra de verdad cada rol?
    # --------------------------------------------------------------------------------------------------------
    def distinguir_roles(self):
        sondas = mc.sondas_de_sesion(self.ficha, self.filas, self.es_docs)
        for rol in self.roles[1:]:
            if "distincion_sesion" in SIN:
                self.roles_info[rol] = {"distinguible": True, "tipo_sesion": None, "ruta": None,
                                        "motivo": "(prueba: distinción apagada)"}
                continue
            info = mc.distinguir_sesion(self.ctx, self.estado, self.ficha, sondas, rol)
            self.roles_info[rol] = info
            if not info["distinguible"]:
                self.nc("*", "*", rol, info["motivo"])

    def ruido_por_rol(self):
        """Tablas que cambian con cualquier petición (sesiones, último acceso): las que cambia un 404."""
        for rol in self.roles:
            if rol != "anonimo" and not self.roles_info.get(rol, {}).get("distinguible"):
                continue
            try:
                usuarios = [(rol, "A")] if rol != "anonimo" else []
                antes = self.estado.asegurar(usuarios, [])
                cli = self.estado.sesion(rol)
                cli.pedir("GET", RUTA_404)
                despues = self.ctx.huella()
                self.estado.sucio()
                self.ruido[rol] = set(mc.tablas_cambiadas(antes, despues) or [])
            except mc.ErrorAdaptador as e:
                self.ruido[rol] = set()
                self.errores.append(str(e))

    def rol_valido(self, rol):
        return rol == "anonimo" or self.roles_info.get(rol, {}).get("distinguible")

    # --------------------------------------------------------------------------------------------------------
    # La matriz (contrato 6)
    # --------------------------------------------------------------------------------------------------------
    def cuerpo_escritura(self, fila, cli, ruta, csrf_estricto=False):
        """(cabeceras, cuerpo, cuerpo_json, csrf) para un POST/PUT/PATCH/DELETE de la matriz: con el token CSRF de la
        sesión si se ve (en Django el cliente no lo exige). Así la matriz mide el acceso, no el CSRF."""
        cab, cuerpo, cuerpo_json, csrf = {}, None, None, False
        extra = self.cuerpo_de_ficha(fila["metodo"], fila["ruta"])
        if self.ctx.framework == "fastapi":
            cuerpo_json = extra.get("cuerpo_json", extra.get("cuerpo", {})) if extra else {}
        else:
            cuerpo = dict(extra.get("cuerpo", {})) if extra else {}
        if (self.ctx.framework != "django" or csrf_estricto) and "csrf_token" not in SIN:
            # el token se busca en la propia ruta (si tiene GET), en la de acceso y en la portada: una ruta de API
            # responde JSON sin token, pero la sesión es la misma
            propia = [ruta] if any(f["ruta"] == fila["ruta"] and f["metodo"] == "GET" for f in self.filas) else []
            paginas = propia + [self.ruta_acceso() or "/", "/"]
            campos, cab_tok = {}, {}
            for pg in dict.fromkeys(paginas):
                pagina = cli.pedir("GET", pg)
                if pagina.codigo == 200:
                    campos, cab_tok = mc.token_csrf(pagina.texto, cli.cookies())
                    if cab_tok:
                        self._pagina_token = pg
                        break
            if cab_tok:
                cab.update(cab_tok)
                csrf = True
                if cuerpo is not None:
                    cuerpo.update(campos)
        return cab, cuerpo, cuerpo_json, csrf

    def cuerpo_de_ficha(self, metodo, ruta):
        for rec in self.ficha.get("recursos_con_dueno", []):
            for r in rec.get("rutas", []):
                if mc.coincide_entrada(r, metodo, ruta) and ("cuerpo" in r or "cuerpo_json" in r):
                    return r
        return None

    def pedir_celda(self, fila, rol, usuarios, recursos, letra="A", csrf_estricto=False, sin_token=False,
                    cab_extra=None):
        """Pide una celda desde su estado limpio. Devuelve (resp, ruta_rellena, paso) o (None, motivo, None)."""
        self.estado.asegurar(usuarios, recursos)
        valores = self.estado.recursos.get(recursos[0]) if recursos else {}
        ruta, faltan = mc.rellenar(fila["ruta"], valores or {})
        if ruta is None:
            return None, f"crear_recurso no da valor para {', '.join(faltan)}", None
        cli = self.estado.sesion(rol, letra, csrf_estricto=csrf_estricto)
        cab, cuerpo, cuerpo_json, csrf = ({}, None, None, False)
        if fila["metodo"] in mc.METODOS_ESCRITURA:
            if sin_token:
                cuerpo_json = {} if self.ctx.framework == "fastapi" else None
                cuerpo = None if self.ctx.framework == "fastapi" else {}
            else:
                cab, cuerpo, cuerpo_json, csrf = self.cuerpo_escritura(fila, cli, ruta, csrf_estricto)
        cab = dict(cab, **(cab_extra or {}))
        antes = self.ctx.huella()
        resp = cli.pedir(fila["metodo"], ruta, cab, cuerpo, cuerpo_json)
        despues = self.ctx.huella()
        cambios = mc.tablas_cambiadas(antes, despues, self.ruido.get(rol, set()))
        resp.cambio_bd = None if cambios is None else bool(cambios)
        resp.tablas_cambiadas = cambios or []
        if antes != despues:
            self.estado.sucio()
        self.recoger(resp, fila["metodo"], fila["ruta"], rol, ruta, self.preparacion(usuarios, recursos))
        paso = {"rol": rol, "usuario": letra, "metodo": fila["metodo"], "ruta": ruta,
                "cabeceras": {k: v for k, v in (cab_extra or {}).items()}, "cuerpo": cuerpo, "csrf": csrf,
                "codigo": resp.codigo, "contiene": [], "no_contiene": []}
        if cuerpo_json is not None:
            paso["cuerpo_json"] = cuerpo_json
        if csrf:
            paso["pagina_token"] = self._pagina_token
        if csrf_estricto:
            paso["forzar_csrf"] = True
        if resp.cambio_bd:
            paso["cambia_bd"] = True
        return resp, ruta, paso

    def recoger(self, resp, metodo, patron, rol, ruta, prep, paso=None):
        """Lo que se mira de cada respuesta: cookies puestas, datos sensibles, errores 5xx."""
        for c in resp.set_cookies:
            self.cookies_vistas.append({"cookie": c, "metodo": metodo, "ruta": patron, "rol": rol, "ruta_rellena": ruta,
                                        "preparacion": prep, "via": resp.via, "paso": paso})
        if resp.codigo and 200 <= resp.codigo < 300 and resp.cuerpo and not self.es_docs(patron):
            for campo, prueba in mc.datos_sensibles(resp):
                clave = (campo, metodo, patron, rol)
                if clave not in self.sensibles:
                    self.sensibles[clave] = {"prueba": prueba, "ruta_rellena": ruta, "preparacion": prep,
                                             "resp": resp.resumen(200), "codigo": resp.codigo, "paso": paso}

    def clasificar(self, resp, ruta=None):
        if resp is None or resp.error or resp.codigo is None:
            return "indeterminado"
        c = resp.codigo
        if 200 <= c < 300:
            if mc.pide_credenciales(resp, self.ruta_acceso(), ruta):
                return "pide_credenciales"
            return "entra_vacio" if (c == 200 and not resp.cuerpo) else "entra"
        if c in (401, 403):
            return "no_entra"
        if mc.redirige_al_acceso(resp, self.ruta_acceso()):
            return "no_entra"
        if 300 <= c < 400:
            return "entra" if resp.cambio_bd else "redirige"
        if c == 404:
            return "no_encontrado"
        if c == 405:
            return "metodo_no"
        return "indeterminado"

    def matriz(self):
        # la matriz se recorre siempre: es la base de casi todas las demás comprobaciones (rutas de muestra, cookies,
        # datos sensibles, 5xx); solo se juzga lo pedido con --solo
        for fila in self.filas:
            if self.agotado():
                self.nc("acceso_anonimo", fila["ruta"], "*", "pasó el tope", fila["metodo"])
                continue
            for rol in self.roles:
                celda = {"metodo": fila["metodo"], "ruta": fila["ruta"], "rol": rol, "ruta_rellena": None,
                         "codigo": None, "redireccion": None, "cambio_bd": None, "error": None}
                self.celdas.append(celda)
                if not self.rol_valido(rol):
                    celda.update(juicio="no_comprobado", motivo=self.roles_info.get(rol, {}).get("motivo"))
                    continue
                comp = "acceso_anonimo" if rol == "anonimo" else "acceso_rol"
                prep, motivo = self.preparar_celda(fila, rol)
                if prep is None:
                    celda.update(juicio="no_comprobado", motivo=motivo)
                    self.nc(comp, fila["ruta"], rol, motivo, fila["metodo"])
                    continue
                try:
                    resp, ruta, paso = self.pedir_celda(fila, rol, *prep)
                except mc.ErrorAdaptador as e:
                    celda.update(juicio="no_comprobado", motivo=str(e))
                    self.nc(comp, fila["ruta"], rol, str(e), fila["metodo"])
                    continue
                if resp is None:
                    celda.update(juicio="no_comprobado", motivo=ruta)
                    self.nc(comp, fila["ruta"], rol, ruta, fila["metodo"])
                    continue
                celda.update(ruta_rellena=ruta, codigo=resp.codigo, redireccion=resp.ubicacion,
                             cambio_bd=resp.cambio_bd, error=resp.error)
                self.respuestas[(fila["metodo"], fila["ruta"], rol)] = (resp, paso, self.preparacion(*prep), fila)
        self.juzgar_matriz()

    def juzgar_matriz(self):
        por_ruta = {}
        for c in self.celdas:
            por_ruta.setdefault((c["metodo"], c["ruta"]), []).append(c)
        filas = {(f["metodo"], f["ruta"]): f for f in self.filas}
        for (metodo, ruta), celdas in por_ruta.items():
            fila = filas[(metodo, ruta)]
            esp, permitidos = mc.esperado(self.ficha, metodo, ruta)
            clases = {}
            for c in celdas:
                r = self.respuestas.get((metodo, ruta, c["rol"]))
                clases[c["rol"]] = self.clasificar(r[0], c.get("ruta_rellena")) if r else None
            medidas = [k for k in clases.values() if k is not None]
            if medidas and all(k == "metodo_no" for k in medidas):
                for c in celdas:
                    if c.get("juicio") is None:
                        c.update(juicio="no_aplica", motivo="405 para todos: el método no se sirve")
                self.na("acceso_anonimo", "405 para todos los roles: el método no se sirve", f"{metodo} {ruta}")
                continue
            if esp == "publica":
                con_permiso = list(self.roles)
            elif esp == "roles":
                con_permiso = permitidos
            else:
                con_permiso = []
            def vio_normal(rol_denegado, candidatos):
                """Lo normal: un rol con permiso pasa el control de acceso. Entra, o lo tratan distinto que al rol
                denegado sin pararlo en el acceso: redirige a otra parte o responde un 400/409/422 de validación (el
                cuerpo vacío de la matriz no es válido, pero el control ya lo dejó pasar)."""
                if "centinela" in SIN:
                    return True
                den = self.respuestas.get((metodo, ruta, rol_denegado))
                for r in candidatos:
                    rr = self.respuestas.get((metodo, ruta, r))
                    if not rr or r == rol_denegado:
                        continue
                    cl = clases.get(r)
                    if cl == "entra":
                        return True
                    if (cl == "redirige" or rr[0].codigo in (400, 409, 422)) and den is not None and                             mc.firma(rr[0]) != mc.firma(den[0]):
                        return True
                return False
            # el anónimo se juzga por rutas_publicas aunque ningún patrón de acceso_esperado cubra la ruta (contrato 8:
            # «si una ruta que no está aquí responde 2xx a un anónimo, es candidata»); lo normal, entonces, es que
            # entre algún rol con cuenta
            candidatos_anon = con_permiso or (self.roles[1:] if esp is None else [])
            for c in celdas:
                if c.get("juicio"):
                    continue
                rol = c["rol"]
                clase = clases.get(rol)
                comp = "acceso_anonimo" if rol == "anonimo" else "acceso_rol"
                if comp == "acceso_anonimo" and self.es_docs(ruta):
                    c.update(juicio="sin_expectativa", motivo="documentación: la juzga docs_publicos")
                    continue
                if esp is None and rol != "anonimo":
                    c.update(juicio="sin_expectativa", clase=clase)
                    continue
                if rol in con_permiso:
                    c.update(juicio="bien" if clase == "entra" else "esperaba_entrar", clase=clase, esperado="entra")
                    continue
                c.update(esperado="no_entra", clase=clase)
                igual = self.igual_que_permitido(metodo, ruta, rol, permitidos if esp == "roles" else None)
                if clase in ("entra", "entra_vacio") and igual:
                    c.update(juicio="bien", motivo=f"responde lo mismo que {igual}, que la ficha le permite")
                    self.bien[comp] += 1
                    continue
                if clase in ("entra", "entra_vacio"):
                    c["juicio"] = "hallazgo"
                    resp, paso, prep, _ = self.respuestas[(metodo, ruta, rol)]
                    if comp in self.solo:
                        paso = dict(paso)
                        if "html" in resp.tipo:
                            paso["no_contiene"] = ['type="password"']
                        quien = "un anónimo" if rol == "anonimo" else f"el rol {rol}"
                        self.hallazgo(comp, metodo, ruta, rol,
                                      f"{metodo} {c['ruta_rellena']} como {rol} → {resp.resumen()}", [paso], prep,
                                      fila=fila, nota=f"{quien} entra; la ficha da la ruta a "
                                      f"{'nadie sin cuenta' if esp == 'roles' and not permitidos else permitidos}")
                elif clase in ("no_entra", "redirige", "no_encontrado", "pide_credenciales") and                         vio_normal(rol, candidatos_anon if rol == "anonimo" else con_permiso):
                    c["juicio"] = "bien"
                    self.bien[comp] += 1
                else:
                    vio = vio_normal(rol, candidatos_anon if rol == "anonimo" else con_permiso)
                    motivo = ("nadie con permiso entra en la ruta: no se ve lo normal (¿cuerpo, CSRF o parámetros?)"
                              if not vio else f"respuesta que no decide: {clase}")
                    c.update(juicio="no_comprobado", motivo=motivo)
                    if comp in self.solo:
                        self.nc(comp, ruta, rol, motivo, metodo)
        # GET que cambian la base
        if "get_cambia_datos" in self.solo:
            hubo_huella = False
            for c in self.celdas:
                if c["metodo"] != "GET" or c.get("codigo") is None:
                    continue
                if c["cambio_bd"] is None:
                    continue
                hubo_huella = True
                if c["cambio_bd"]:
                    resp, paso, prep, fila = self.respuestas[("GET", c["ruta"], c["rol"])]
                    self.hallazgo("get_cambia_datos", "GET", c["ruta"], c["rol"],
                                  f"GET {c['ruta_rellena']} como {c['rol']} cambió las tablas {resp.tablas_cambiadas} → "
                                  f"{resp.resumen(120)}", [dict(paso, cambia_bd=True)], prep, fila=fila)
                else:
                    self.bien["get_cambia_datos"] += 1
            if not hubo_huella and self.ctx.huella() is not None:
                self.nc("get_cambia_datos", "*", "*", "ninguna petición GET se pudo medir")

    # --------------------------------------------------------------------------------------------------------
    # IDOR
    # --------------------------------------------------------------------------------------------------------
    def idor(self):
        if not (self.pide("idor_lectura") or self.pide("idor_escritura")):
            return
        recursos = self.ficha.get("recursos_con_dueno", [])
        if not recursos:
            self.na("idor_lectura", "la ficha no declara recursos con dueño")
            self.na("idor_escritura", "la ficha no declara recursos con dueño")
            return
        for rec in recursos:
            for entrada in rec.get("rutas", []):
                metodo = (entrada.get("metodo") or "GET").upper()
                comp = "idor_lectura" if metodo == "GET" else "idor_escritura"
                if comp not in self.solo:
                    continue
                patron = entrada.get("ruta", "")
                fila = mc.ruta_de_ficha(self.filas, metodo, patron)
                if fila is None:
                    self.nc(comp, patron, "*", "la ruta de la ficha no está en la aplicación (o está excluida)", metodo)
                    continue
                roles = self.roles_idor(rec, metodo, fila["ruta"])
                if not roles:
                    self.nc(comp, patron, "*", "no hay roles con cuenta: no hay usuario A ni B", metodo)
                    continue
                motivos = []
                for rol in roles:
                    if self.agotado():
                        motivos.append(f"{rol}: pasó el tope")
                        break
                    if not self.rol_valido(rol):
                        motivos.append(f"{rol}: {self.roles_info.get(rol, {}).get('motivo')}")
                        continue
                    try:
                        hecho, motivo = self.idor_una(comp, rec["nombre"], fila, rol)
                    except mc.ErrorAdaptador as e:
                        hecho, motivo = False, str(e)
                    if hecho:
                        if not rec.get("roles"):
                            break                      # el primer rol (en el orden de la ficha) en que el dueño entra
                        continue
                    motivos.append(f"{rol}: {motivo}")
                else:
                    if motivos:
                        self.nc(comp, fila["ruta"], "*", "; ".join(motivos)[:600], metodo)

    def roles_idor(self, rec, metodo, ruta):
        """Con qué roles se prueba el IDOR: los de `roles` del recurso (campo opcional) o, si no, los roles con cuenta a
        los que la ficha da la ruta (en su orden; se para en el primero en que el dueño entra: un rol superior que lo
        ve todo a propósito no cuenta), o todos los roles con cuenta si la ficha no dice nada de la ruta."""
        if rec.get("roles"):
            return [r for r in rec["roles"] if r in self.roles[1:]]
        esp, permitidos = mc.esperado(self.ficha, metodo, ruta)
        if esp == "roles":
            return [r for r in self.roles[1:] if r in permitidos]
        return list(self.roles[1:])

    def idor_una(self, comp, recurso, fila, rol):
        """(hecho, motivo): hecho si se pudo decidir (hallazgo o bien); si no, el motivo de NO COMPROBADO."""
        usuarios = [(rol, "A"), (rol, "B")]
        recursos = [(recurso, (rol, "A"))]
        prep = self.preparacion(usuarios, recursos)
        metodo = fila["metodo"]
        r_a, ruta_a, paso_a = self.pedir_celda(fila, rol, usuarios, recursos, "A")
        if r_a is None:
            return False, ruta_a
        valores = self.estado.recursos.get(recursos[0]) or {}
        nombres = [str(u.get(k)) for u in self.estado.usuarios.values() for k in ("usuario", "email") if u.get(k)]
        self.estado.sucio()
        r_b, ruta_b, paso_b = self.pedir_celda(fila, rol, usuarios, recursos, "B")
        clase_a, clase_b = self.clasificar(r_a), self.clasificar(r_b)
        if clase_a != "entra" and "centinela" not in SIN:
            return False, f"el dueño (A) tampoco entra ({r_a.codigo or r_a.error}): no se ve lo normal"
        if clase_b in ("entra", "entra_vacio"):
            marca = None
            if comp == "idor_lectura":
                marca, motivo = self.reconocer(r_a, r_b, valores, nombres, fila, rol, ruta_b)
                if marca is None:
                    return False, motivo
            if comp == "idor_lectura":
                pa, pb = dict(paso_a), dict(paso_b)
                txt = [m for m in (str(v) for v in valores.values() if isinstance(v, str) and len(v) >= 4)
                       if m in r_b.texto][:1]
                pa["contiene"] = pb["contiene"] = txt
                pasos = [pa, pb]
            else:
                pasos = [paso_b]
            self.hallazgo(comp, metodo, fila["ruta"], rol,
                          f"A ({rol}) crea el recurso «{recurso}»; {metodo} {ruta_b} como B ({rol}) → {r_b.resumen()}",
                          pasos, prep, fila=fila, nota=(marca or ("la base cambió" if r_b.cambio_bd else
                                                                   "B recibe 2xx sobre el recurso de A")))
            return True, None
        if clase_b in ("no_entra", "no_encontrado", "redirige"):
            self.bien[comp] += 1
            return True, None
        return False, f"la respuesta a B no decide: {r_b.codigo or r_b.error}"

    def reconocer(self, r_a, r_b, valores, nombres, fila, rol, ruta_b):
        """¿Lo que recibe B es el recurso de A? Por el mismo JSON, por los textos de crear_recurso() o comparando: la
        respuesta de B se parece a la de A (sin tokens, fechas ni los nombres de los usuarios) más que a la de un id
        que no existe pedido por B. Devuelve (marca, None) o (None, motivo)."""
        ja, jb = r_a.json(), r_b.json()
        if ja is not None and ja == jb:
            return "la misma respuesta JSON que el dueño", None
        marcas = [str(v) for v in valores.values() if isinstance(v, str) and len(v) >= 4]
        if marcas and all(m in r_b.texto for m in marcas):
            return f"contiene {marcas[0]!r}, que es del recurso de A", None
        na, nb = mc.neutralizar(r_a.texto, nombres), mc.neutralizar(r_b.texto, nombres)
        sim = mc.parecido(na, nb)
        otros = {}
        for k, v in valores.items():
            s = str(v)
            otros[k] = 987654321 if s.isdigit() else ("00000000-0000-0000-0000-00000000dead" if re.fullmatch(
                r"[0-9a-fA-F-]{32,36}", s) else s + "x")
        ruta_c, _ = mc.rellenar(fila["ruta"], otros)
        r_c = self.estado.sesion(rol, "B").pedir("GET", ruta_c) if ruta_c else None
        self.estado.sucio()
        if r_c is not None and not r_c.error and r_c.codigo and not (200 <= r_c.codigo < 300):
            if sim >= 0.8:
                return f"se parece a la del dueño ({sim:.2f}) y un id que no existe da {r_c.codigo}", None
        elif r_c is not None and not r_c.error and r_c.codigo:
            sim_c = mc.parecido(mc.neutralizar(r_c.texto, nombres), nb)
            if sim >= 0.8 and sim - sim_c >= 0.05:
                return (f"se parece más a la del dueño ({sim:.2f}) que a la de un id que no existe ({sim_c:.2f})"), None
        return None, (f"B recibe {r_b.codigo} pero su respuesta no se distingue: parecido con la del dueño {sim:.2f}, "
                      f"un id que no existe da {getattr(r_c, 'codigo', None)}")

    # --------------------------------------------------------------------------------------------------------
    # CSRF
    # --------------------------------------------------------------------------------------------------------
    def csrf(self):
        if not self.pide("csrf"):
            return
        escrituras = [f for f in self.filas if f["metodo"] in mc.METODOS_ESCRITURA]
        if not escrituras:
            self.na("csrf", "la aplicación no tiene rutas que escriban")
            return
        for fila in escrituras:
            if self.agotado():
                self.nc("csrf", fila["ruta"], "*", "pasó el tope", fila["metodo"])
                continue
            esp, permitidos = mc.esperado(self.ficha, fila["metodo"], fila["ruta"])
            candidatos = [r for r in self.roles[1:] if self.rol_valido(r)]
            orden = ([r for r in candidatos if esp == "publica" or (esp == "roles" and r in permitidos)] +
                     [r for r in candidatos if self.clasificar((self.respuestas.get((fila["metodo"], fila["ruta"], r))
                                                                or (None,))[0]) == "entra"])
            rol = orden[0] if orden else None
            if rol is None:
                self.nc("csrf", fila["ruta"], "*", "ningún rol con cuenta tiene permiso o entra en la ruta",
                        fila["metodo"])
                continue
            try:
                self.csrf_una(fila, rol)
            except mc.ErrorAdaptador as e:
                self.nc("csrf", fila["ruta"], rol, str(e), fila["metodo"])

    def csrf_una(self, fila, rol):
        metodo, patron = fila["metodo"], fila["ruta"]
        self.estado.asegurar([(rol, "A")], [])
        tipo = self.estado.sesion(rol).tipo_sesion()
        self.estado.sucio()
        if tipo == "cabecera":
            self.na("csrf", f"la sesión de {rol} va en una cabecera, no en una cookie", f"{metodo} {patron}")
            return
        if tipo != "cookie":
            self.nc("csrf", patron, rol, "la sesión no deja cookie ni cabecera", metodo)
            return
        prep, motivo = self.preparar_celda(fila, rol)
        if prep is None:
            self.nc("csrf", patron, rol, motivo, metodo)
            return
        estricto = self.ctx.framework == "django"
        sin, ruta, paso = self.pedir_celda(fila, rol, *prep, csrf_estricto=estricto, sin_token=True,
                                           cab_extra={"Origin": mc.ORIGEN_AJENO})
        if sin is None:
            self.nc("csrf", patron, rol, ruta, metodo)
            return
        clase = self.clasificar(sin)
        if clase in ("entra", "entra_vacio"):
            samesite = self.samesite_sesion()
            self.hallazgo("csrf", metodo, patron, rol,
                          f"{metodo} {ruta} con la sesión de {rol}, sin token y con Origin {mc.ORIGEN_AJENO} → "
                          f"{sin.resumen()}", [paso], self.preparacion(*prep), fila=fila,
                          nota=f"cookie de sesión SameSite={samesite}" if samesite else None)
            return
        self.estado.sucio()
        con, ruta2, _ = self.pedir_celda(fila, rol, *prep, csrf_estricto=estricto)
        normal = con is not None and (self.clasificar(con) == "entra" or (
            (self.clasificar(con) == "redirige" or con.codigo in (400, 409, 422)) and mc.firma(con) != mc.firma(sin)))
        if (normal or "centinela" in SIN) and clase in ("no_entra", "indeterminado", "redirige", "no_encontrado"):
            self.bien["csrf"] += 1
        else:
            self.nc("csrf", patron, rol, f"sin token da {sin.codigo or sin.error}, pero con token tampoco entra "
                    f"({con.codigo if con else '-'}): no se ve lo normal", metodo)

    def samesite_sesion(self):
        for c in self.cookies_vistas:
            if self.es_cookie_sesion(c["cookie"]["nombre"]):
                return c["cookie"]["atributos"].get("samesite")
        return None

    # --------------------------------------------------------------------------------------------------------
    # Acceso por el formulario (credenciales adivinando los campos)
    # --------------------------------------------------------------------------------------------------------
    def acceso_formulario(self, cli, usuario, clave, consulta=None, relleno=None):
        resp, paso = mc.acceso_formulario(cli, self.ficha, usuario, clave, consulta, relleno)
        self.recoger(resp, paso["metodo"], self.ficha["acceso"]["ruta"], "anonimo", paso["ruta"], self.prep_acceso(),
                     paso)
        return resp, paso

    def prep_acceso(self):
        """El estado de las pruebas del acceso: el usuario A del primer rol con cuenta (sus credenciales van en el
        cuerpo del paso)."""
        return self.preparacion([(self.roles[1], "A")] if len(self.roles) > 1 else [], [])

    def firma_acceso(self, resp):
        return mc.firma_acceso(resp)

    def acceso(self):
        """¿Sé entrar por el formulario de acceso? (ok, usuario, motivo). Una vez."""
        if self._acceso is None:
            def recoger(resp, paso):
                self.recoger(resp, paso["metodo"], self.ficha["acceso"]["ruta"], "anonimo", paso["ruta"],
                             self.prep_acceso(), paso)
            self._acceso = mc.probar_acceso(self.ctx, self.estado, self.ficha, recoger)
        return self._acceso

    # --------------------------------------------------------------------------------------------------------
    # Redirección abierta
    # --------------------------------------------------------------------------------------------------------
    def redireccion(self):
        if not self.pide("redireccion_abierta"):
            return
        destinos = [mc.ORIGEN_AJENO + "/", "//" + mc.AJENO + "/", "/\\" + mc.AJENO + "/"]

        def ajena(resp):
            if not resp.ubicacion or not resp.codigo or not (300 <= resp.codigo < 400):
                return False
            loc = resp.ubicacion.replace("\\", "/")
            return urllib.parse.urlsplit(loc if "//" in loc else "http://x" + loc).hostname == mc.AJENO or \
                loc.startswith("//" + mc.AJENO)

        # 1. el acceso con ?next=
        ok, u, motivo = self.acceso()
        ruta_acc = self.ruta_acceso()
        if not ok:
            self.nc("redireccion_abierta", ruta_acc or "*", "anonimo", motivo)
        else:
            rol = self.roles[1]
            local = "/sonda-local-en-marcha"
            visto_local = None
            for p in ("next", "return_to", "redirect", "url", "continue", "siguiente"):
                self.estado.sucio()
                self.estado.asegurar([(rol, "A")], [])
                r, _ = self.acceso_formulario(self.ctx.cliente(), u, u.get("clave"), {p: local})
                self.estado.sucio()
                if r.ubicacion and urllib.parse.urlsplit(r.ubicacion).path == local:
                    visto_local = p
                    break
            if visto_local is None:
                self.nc("redireccion_abierta", ruta_acc, "anonimo", "el acceso no usa ?next= (ni return_to, redirect, "
                        "url, continue): no se ve lo normal")
            else:
                encontrado = False
                for d in destinos:
                    self.estado.asegurar([(rol, "A")], [])
                    r, paso = self.acceso_formulario(self.ctx.cliente(), u, u.get("clave"), {visto_local: d})
                    self.estado.sucio()
                    if ajena(r):
                        paso["ubicacion_contiene"] = mc.AJENO
                        self.hallazgo("redireccion_abierta", (self.ficha["acceso"].get("metodo") or "POST").upper(),
                                      ruta_acc, "anonimo", f"acceso con ?{visto_local}={d} → {r.resumen(80)}", [paso],
                                      self.preparacion([(rol, "A")], []), nota=f"parámetro {visto_local}")
                        encontrado = True
                        break
                if not encontrado:
                    self.bien["redireccion_abierta"] += 1
        # 2. las GET que redirigen: solo positivos (sin ver que usan el parámetro, el negativo no vale)
        for (metodo, patron, rol), (resp, paso, prep, fila) in sorted(self.respuestas.items(), key=lambda x: x[0]):
            if metodo != "GET" or not self.rol_valido(rol) or self.agotado():
                continue
            if resp.codigo is None or resp.error:
                continue
            base = paso["ruta"]
            for d in (destinos if (resp.codigo and 300 <= resp.codigo < 400) else destinos[:1]):
                consulta = urllib.parse.urlencode({p: d for p in PARAMS_REDIRECCION})
                usuarios = [tuple(x) for x in prep["usuarios"]]
                recursos = [(x["recurso"], tuple(x["dueno"]) if x["dueno"] else None) for x in prep["recursos"]]
                try:
                    self.estado.asegurar(usuarios, recursos)
                    cli = self.estado.sesion(rol)
                    r = cli.pedir("GET", base + ("&" if "?" in base else "?") + consulta)
                except mc.ErrorAdaptador:
                    break
                self.estado.sucio()
                if ajena(r):
                    param = None
                    for p in PARAMS_REDIRECCION:
                        self.estado.asegurar(usuarios, recursos)
                        r1 = self.estado.sesion(rol).pedir("GET", base + ("&" if "?" in base else "?") +
                                                           urllib.parse.urlencode({p: d}))
                        self.estado.sucio()
                        if ajena(r1):
                            param = p
                            break
                    ruta_q = base + ("&" if "?" in base else "?") + urllib.parse.urlencode({param: d} if param else
                                                                                           {p: d for p in PARAMS_REDIRECCION})
                    self.hallazgo("redireccion_abierta", "GET", patron, rol, f"GET {ruta_q} como {rol} → {r.resumen(80)}",
                                  [dict(paso, ruta=ruta_q, codigo=r.codigo, ubicacion_contiene=mc.AJENO)], prep, fila=fila,
                                  nota=f"parámetro {param}" if param else None)
                    break

    # --------------------------------------------------------------------------------------------------------
    # Lo de toda la aplicación
    # --------------------------------------------------------------------------------------------------------
    def igual_que_permitido(self, metodo, ruta, rol, _):
        """Otro método de la misma ruta que la ficha permite a ese rol y que responde lo mismo (mismo código y el mismo
        contenido, sin tokens): un PUT que la vista trata como el POST público no da acceso a nada nuevo."""
        actual = self.respuestas.get((metodo, ruta, rol))
        if not actual:
            return None
        for (m, r, rl), (resp, _, _, _) in self.respuestas.items():
            if r != ruta or rl != rol or m == metodo:
                continue
            esp, perm = mc.esperado(self.ficha, m, ruta)
            if not (esp == "publica" or (esp == "roles" and rol in perm)):
                continue
            if resp.codigo == actual[0].codigo and mc.parecido(mc.neutralizar(resp.texto), mc.neutralizar(
                    actual[0].texto)) >= 0.95:
                return f"{m} {ruta}"
        return None

    def muestra(self, solo_html=False):
        """Una ruta GET que da 2xx con contenido: primero anónima y pública, luego con el primer rol."""
        cand = []
        for (metodo, patron, rol), (resp, paso, prep, fila) in self.respuestas.items():
            if metodo != "GET" or self.clasificar(resp) != "entra" or self.es_docs(patron):
                continue
            if solo_html and "html" not in resp.tipo:
                continue
            publica = mc.esperado(self.ficha, "GET", patron)[0] == "publica"
            cand.append(((rol != "anonimo", not publica, "html" not in resp.tipo, patron.count("/"), patron),
                         (patron, rol, paso, prep, fila, resp)))
        cand.sort(key=lambda x: x[0])
        return cand[0][1] if cand else None

    def sesion_de(self, prep, rol):
        usuarios = [tuple(x) for x in prep["usuarios"]]
        recursos = [(x["recurso"], tuple(x["dueno"]) if x["dueno"] else None) for x in prep["recursos"]]
        self.estado.asegurar(usuarios, recursos)
        return self.estado.sesion(rol)

    def arrancar_servidor(self):
        if not self.con_servidor or "servidor" in SIN:
            self.servidor_info = {"arrancado": False, "motivo": "sin servidor (--sin-servidor)"}
            return None
        s = mc.Servidor(self.ctx.app, self.ctx.framework, self.puertos)
        if s.arrancar():
            self.servidor = s
            self.servidor_info = {"arrancado": True, "puerto": s.puerto, "framework": self.ctx.framework}
            return s
        self.servidor_info = {"arrancado": False, "motivo": s.error}
        return None

    def faltan_cabeceras(self, r, html_=None):
        """Las cabeceras de seguridad que faltan en una respuesta: X-Content-Type-Options en todas; X-Frame-Options (o
        CSP con frame-ancestors) y Content-Security-Policy en las HTML."""
        html_ = ("html" in (r.tipo or "")) if html_ is None else html_
        csp = r.cabecera("content-security-policy") or ""
        faltan = []
        if (r.cabecera("x-content-type-options") or "").lower().strip() != "nosniff":
            faltan.append("X-Content-Type-Options")
        if html_:
            if not r.cabecera("x-frame-options") and "frame-ancestors" not in csp:
                faltan.append("X-Frame-Options")
            if not csp:
                faltan.append("Content-Security-Policy")
        return faltan

    def cabeceras(self):
        """En cada respuesta 2xx de la matriz (toda ruta y rol): si una cabecera falta en todas, un hallazgo agrupado en
        la ruta de muestra, confirmado con el servidor local; si falta solo en algunas rutas, un hallazgo por ruta
        (hasta TOPE_CABECERAS por cabecera; las que pasan del tope se cuentan en la cobertura, no se pierden)."""
        if not self.pide("cabeceras"):
            return
        m = self.muestra()
        if m is None:
            self.nc("cabeceras", "*", "*", "ninguna ruta GET da 2xx: no hay respuesta donde mirar las cabeceras")
            return
        patron, rol, paso, prep, fila, resp_cli = m
        ruta = paso["ruta"]
        esquema = self.ficha["produccion"].get("esquema")
        # 1. por ruta, con las respuestas de la matriz
        aplicables, falta_en = {}, {}
        for (metodo, pat, rl), (resp, ps, pr, fl) in sorted(self.respuestas.items(),
                                                             key=lambda x: (x[0][1], x[0][0], self.roles.index(x[0][2]))):
            if metodo != "GET" or self.clasificar(resp, ps["ruta"]) != "entra" or self.es_docs(pat):
                continue
            html_ = "html" in (resp.tipo or "")
            for h in ("X-Content-Type-Options",) + (("X-Frame-Options", "Content-Security-Policy") if html_ else ()):
                aplicables.setdefault(h, set()).add(pat)
            for h in self.faltan_cabeceras(resp, html_):
                falta_en.setdefault(h, {}).setdefault(pat, (rl, ps, pr, fl, resp))
        # 2. la ruta de muestra en el servidor de verdad
        r = None
        if self.servidor is None:
            self.nc("cabeceras", patron, rol, f"el servidor local no arrancó: {self.servidor_info.get('motivo')}")
        else:
            cli = self.sesion_de(prep, rol)
            cab = mc.cabeceras_de_sesion(cli)
            if self.ficha["produccion"].get("detras_de_proxy") and esquema:
                cab["X-Forwarded-Proto"] = esquema
            r = self.servidor.pedir("GET", ruta, cab)
            self.estado.sucio()
            if r.error or not r.codigo:
                self.nc("cabeceras", patron, rol, f"el servidor no respondió: {r.error}")
                r = None
        faltan_muestra = self.faltan_cabeceras(r, "html" in (r.tipo or resp_cli.tipo)) if r is not None else []
        if r is not None and "html" not in (r.tipo or resp_cli.tipo):
            self.na("cabeceras", "la respuesta de muestra no es HTML: X-Frame-Options y CSP se miran en las rutas HTML",
                    patron)
        for h in ("X-Content-Type-Options", "X-Frame-Options", "Content-Security-Policy"):
            todas = aplicables.get(h, set())
            sin = falta_en.get(h, {})
            if not todas:
                continue
            if set(sin) == todas and (r is None or h in faltan_muestra):
                # falta en toda la aplicación: uno agrupado
                if r is not None:
                    p = dict(paso, via="servidor", codigo=r.codigo, cabecera_falta=h, cabeceras={})
                    if self.ficha["produccion"].get("detras_de_proxy") and esquema:
                        p["cabeceras"] = {"X-Forwarded-Proto": esquema}
                    self.hallazgo("cabeceras", "GET", patron, rol, f"GET {ruta} (servidor local) → {r.codigo}, sin {h}; "
                                  f"falta también en las {len(todas)} rutas 2xx de la matriz donde aplica. Cabeceras: "
                                  f"{', '.join(k for k, _ in r.cabeceras)[:500]}", [p], prep, detalle=h,
                                  nota=f"en toda la aplicación ({len(todas)} rutas)")
                else:
                    self.nc("cabeceras", "*", "*", f"{h} falta en las {len(todas)} rutas de la matriz, pero sin servidor "
                            "local no se confirma en la respuesta real")
                continue
            if not sin:
                self.bien["cabeceras"] += 1
                continue
            # falta solo en algunas rutas: uno por ruta
            for n, (pat, (rl, ps, pr, fl, resp)) in enumerate(sorted(sin.items())):
                if n >= TOPE_CABECERAS:
                    self.nc("cabeceras", "*", "*", f"{h}: {len(sin) - TOPE_CABECERAS} rutas más sin la cabecera, no "
                            f"listadas como hallazgo (tope de {TOPE_CABECERAS}): {sorted(sin)[TOPE_CABECERAS:][:20]}")
                    break
                p = dict(ps, codigo=resp.codigo, cabecera_falta=h)
                self.hallazgo("cabeceras", "GET", pat, rl, f"GET {ps['ruta']} como {rl} → {resp.codigo}, sin {h}; "
                              f"está en {len(todas) - len(sin)} de las {len(todas)} rutas donde aplica", [p], pr,
                              detalle=h, fila=fl, nota="solo en algunas rutas")
            self.bien["cabeceras"] += 1
        # HSTS: la respuesta a una petición HTTPS (cliente de pruebas en modo https)
        if esquema is None:
            self.nc("cabeceras", patron, rol, "produccion.esquema es null: Strict-Transport-Security sin comprobar")
        elif esquema != "https":
            self.na("cabeceras", "esquema http: Strict-Transport-Security no aplica", patron)
        else:
            cli = self.sesion_de(prep, rol)
            r = cli.pedir("GET", ruta, {"X-Forwarded-Proto": "https"}, https=True)
            self.estado.sucio()
            if r.error or not r.codigo:
                self.nc("cabeceras", patron, rol, f"la petición HTTPS falló: {r.error}")
            else:
                hsts = r.cabecera("strict-transport-security") or ""
                mx = re.search(r"max-age=(\d+)", hsts)
                if not mx or int(mx.group(1)) <= 0:
                    p = dict(paso, https=True, cabeceras={"X-Forwarded-Proto": "https"}, codigo=r.codigo,
                             cabecera_falta="Strict-Transport-Security")
                    self.hallazgo("cabeceras", "GET", patron, rol, f"GET {ruta} por HTTPS → {r.codigo}, sin "
                                  f"Strict-Transport-Security (o max-age 0): {hsts!r}", [p], prep,
                                  detalle="Strict-Transport-Security")
                else:
                    self.bien["cabeceras"] += 1

    def es_cookie_sesion(self, nombre):
        n = nombre.lower()
        conocidos = set()
        try:
            if self.ctx.framework == "flask":
                conocidos.add(str(self.ctx.app.config.get("SESSION_COOKIE_NAME", "session")).lower())
                conocidos.add(str(self.ctx.app.config.get("REMEMBER_COOKIE_NAME", "remember_token")).lower())
            elif self.ctx.framework == "django":
                from django.conf import settings
                conocidos |= {settings.SESSION_COOKIE_NAME.lower(), settings.CSRF_COOKIE_NAME.lower()}
        except Exception:  # noqa: BLE001
            pass
        return n in conocidos or bool(re.search(r"(sess|sid$|csrf|xsrf|token|auth|remember|jwt)", n))

    def cookies(self):
        if not self.pide("cookies"):
            return
        ok, _, _ = self.acceso()                     # una entrada de verdad, para ver el Set-Cookie del acceso
        esquema = self.ficha["produccion"].get("esquema")
        vistas = {}
        for c in self.cookies_vistas:
            nombre = c["cookie"]["nombre"]
            if not self.es_cookie_sesion(nombre) or not c["cookie"]["valor"]:
                continue
            vistas.setdefault(nombre, c)
        if not vistas:
            tipos = {self.roles_info.get(r, {}).get("tipo_sesion") for r in self.roles[1:]}
            if tipos and tipos <= {"cabecera"}:
                self.na("cookies", "la sesión va en una cabecera y la aplicación no pone cookies de sesión")
            else:
                self.nc("cookies", "*", "*", "no se vio ningún Set-Cookie de sesión ni de CSRF en las respuestas")
            return
        if esquema is None:
            self.nc("cookies", "*", "*", "produccion.esquema es null: el atributo Secure sin comprobar")
        for nombre, c in sorted(vistas.items()):
            attrs = c["cookie"]["atributos"]
            faltan = []
            if "httponly" not in attrs:
                faltan.append("HttpOnly")
            ss = str(attrs.get("samesite", "")).lower()
            if ss not in ("lax", "strict"):
                faltan.append("SameSite")
            if esquema == "https" and "secure" not in attrs:
                faltan.append("Secure")
            paso = c["paso"] or {"rol": c["rol"], "usuario": "A", "metodo": c["metodo"], "ruta": c["ruta_rellena"],
                                 "cabeceras": {}, "cuerpo": None, "csrf": False, "contiene": [], "no_contiene": []}
            for a in faltan:
                p = dict(paso, cookie_sin={"cookie": nombre, "atributo": a})
                p.pop("codigo", None)
                self.hallazgo("cookies", c["metodo"], c["ruta"], c["rol"], f"Set-Cookie en {c['metodo']} "
                              f"{c['ruta_rellena']} como {c['rol']}: {c['cookie']['texto'].split('=')[0]}=…; "
                              f"atributos {sorted(attrs)}", [p], c["preparacion"], detalle=f"{nombre}:{a}")
            self.bien["cookies"] += (3 if esquema == "https" else 2) - len(faltan)

    def cors(self):
        if not self.pide("cors"):
            return
        permitidos = self.ficha["produccion"].get("origenes_cors")
        if permitidos is None:
            self.nc("cors", "*", "*", "produccion.origenes_cors es null")
            return
        ajeno = mc.ORIGEN_AJENO
        muestras, segmentos = [], set()
        for (metodo, patron, rol), (resp, paso, prep, fila) in sorted(self.respuestas.items()):
            if metodo != "GET" or self.clasificar(resp) != "entra":
                continue
            seg = patron.strip("/").split("/")[0]
            if (seg, rol) in segmentos or len(muestras) >= 10:
                continue
            segmentos.add((seg, rol))
            muestras.append((patron, rol, paso, prep, fila))
        if not muestras:
            self.nc("cors", "*", "*", "ninguna ruta GET da 2xx: no hay dónde probar el origen ajeno")
            return
        visto_permitido = False
        for patron, rol, paso, prep, fila in muestras:
            cli = self.sesion_de(prep, rol)
            r = cli.pedir("GET", paso["ruta"], {"Origin": ajeno})
            self.estado.sucio()
            acao = r.cabecera("access-control-allow-origin")
            acac = (r.cabecera("access-control-allow-credentials") or "").lower() == "true"
            if acao in (ajeno, "null") or (acao == "*" and acac):
                self.hallazgo("cors", "GET", patron, rol, f"GET {paso['ruta']} con Origin {ajeno} → {r.codigo}, "
                              f"Access-Control-Allow-Origin: {acao}, Allow-Credentials: {acac}",
                              [dict(paso, cabeceras={"Origin": ajeno}, codigo=r.codigo,
                                    cabecera_contiene={"Access-Control-Allow-Origin": acao})], prep,
                              nota="con credenciales" if acac else "sin credenciales")
                return
            if permitidos:
                r2 = self.sesion_de(prep, rol).pedir("GET", paso["ruta"], {"Origin": permitidos[0]})
                self.estado.sucio()
                if r2.cabecera("access-control-allow-origin") in (permitidos[0], "*"):
                    visto_permitido = True
        # el preflight de una ruta que escribe
        escr = next((f for f in self.filas if f["metodo"] in mc.METODOS_ESCRITURA and not f["parametros"]), None)
        if escr is not None:
            r = self.ctx.cliente().pedir("OPTIONS", escr["ruta"], {"Origin": ajeno,
                                                                   "Access-Control-Request-Method": escr["metodo"]})
            acao = r.cabecera("access-control-allow-origin")
            acac = (r.cabecera("access-control-allow-credentials") or "").lower() == "true"
            if acao in (ajeno, "null") or (acao == "*" and acac):
                self.hallazgo("cors", "OPTIONS", escr["ruta"], "anonimo",
                              f"OPTIONS {escr['ruta']} (preflight {escr['metodo']}) con Origin {ajeno} → {r.codigo}, "
                              f"Access-Control-Allow-Origin: {acao}, Allow-Credentials: {acac}",
                              [{"rol": "anonimo", "usuario": "A", "metodo": "OPTIONS", "ruta": escr["ruta"],
                                "cabeceras": {"Origin": ajeno, "Access-Control-Request-Method": escr["metodo"]},
                                "cuerpo": None, "csrf": False, "codigo": r.codigo, "contiene": [], "no_contiene": [],
                                "cabecera_contiene": {"Access-Control-Allow-Origin": acao}}],
                              nota="con credenciales" if acac else "sin credenciales")
                return
        if permitidos and not visto_permitido and "centinela" not in SIN:
            self.nc("cors", "*", "*", f"ni el origen permitido {permitidos[0]} recibe permiso en las {len(muestras)} rutas "
                    "probadas: no se ve lo normal")
        else:
            self.bien["cors"] += 1

    def host_ajeno(self):
        if not self.pide("host_ajeno"):
            return
        hosts = self.ficha["produccion"].get("hosts")
        if hosts is None:
            self.nc("host_ajeno", "*", "*", "produccion.hosts es null")
            return
        m = self.muestra()
        if m is None:
            self.nc("host_ajeno", "*", "*", "ninguna ruta GET da 2xx")
            return
        patron, rol, paso, prep, fila, _ = m
        normal = None
        for h in list(hosts) + [None]:
            cli = self.sesion_de(prep, rol)
            r = cli.pedir("GET", paso["ruta"], {"Host": h} if h else None)
            self.estado.sucio()
            if self.clasificar(r) == "entra":
                normal = (h, r)
                break
        if normal is None and "centinela" not in SIN:
            self.nc("host_ajeno", patron, rol, "la ruta de muestra no da 2xx con ningún host permitido: no se ve lo normal")
            return
        for cab in ({"Host": mc.AJENO}, {"X-Forwarded-Host": mc.AJENO}):
            cli = self.sesion_de(prep, rol)
            r = cli.pedir("GET", paso["ruta"], cab)
            self.estado.sucio()
            reflejado = mc.AJENO in r.texto or mc.AJENO in (r.ubicacion or "")
            acepta = self.clasificar(r) == "entra"
            if (r.codigo and r.codigo < 400) and (reflejado or (acepta and hosts and "Host" in cab)):
                p = dict(paso, cabeceras=cab, codigo=r.codigo)
                if reflejado:
                    p["contiene" if mc.AJENO in r.texto else "ubicacion_contiene"] = (
                        [mc.AJENO] if mc.AJENO in r.texto else mc.AJENO)
                self.hallazgo("host_ajeno", "GET", patron, rol, f"GET {paso['ruta']} con {cab} → {r.resumen(120)}", [p],
                              prep, nota=("acaba en una URL absoluta" if reflejado else
                                          f"se acepta (hosts esperados: {hosts})") + f" ({list(cab)[0]})")
                return
        self.bien["host_ajeno"] += 1

    def docs(self):
        if not self.pide("docs_publicos"):
            return
        rutas = list(RUTAS_DOCS)
        if self.ctx.framework == "fastapi":
            rutas += [getattr(self.ctx.app, n, None) for n in ("docs_url", "redoc_url", "openapi_url")]
        rutas += [f["ruta"] for f in self.filas if f["metodo"] == "GET" and not f["parametros"] and self.es_docs(f["ruta"])]
        vistas = []
        for ruta in dict.fromkeys(r for r in rutas if r):
            r = self.ctx.cliente().pedir("GET", ruta)
            if not (r.codigo and 200 <= r.codigo < 300):
                continue
            t = r.texto.lower()
            if not ("swagger" in t or "redoc" in t or '"openapi"' in t or '"swagger"' in t):
                continue
            vistas.append(ruta)
            if mc.esperado(self.ficha, "GET", ruta)[0] == "publica":
                self.bien["docs_publicos"] += 1
                continue
            self.hallazgo("docs_publicos", "GET", ruta, "anonimo", f"GET {ruta} como anónimo → {r.resumen(120)}",
                          [{"rol": "anonimo", "usuario": "A", "metodo": "GET", "ruta": ruta, "cabeceras": {},
                            "cuerpo": None, "csrf": False, "codigo": r.codigo, "contiene": [], "no_contiene": []}])
        if not vistas:
            self.bien["docs_publicos"] += 1

    def errores_y_depuracion(self):
        quiere_traza = self.pide("traza_en_error")
        quiere_consola = self.pide("consola_depuracion")
        if not (quiere_traza or quiere_consola):
            return
        paso404 = {"rol": "anonimo", "usuario": "A", "metodo": "GET", "ruta": RUTA_404, "cabeceras": {}, "cuerpo": None,
                   "csrf": False, "contiene": [], "no_contiene": []}
        via = "servidor" if self.servidor else "cliente"
        r404 = self.servidor.pedir("GET", RUTA_404) if self.servidor else self.ctx.cliente().pedir("GET", RUTA_404)
        if r404.error or not r404.codigo:
            r404 = self.ctx.cliente().pedir("GET", RUTA_404)
            via = "cliente"
        if quiere_traza:
            if r404.error or not r404.codigo:
                self.nc("traza_en_error", RUTA_404, "anonimo", f"el 404 no respondió: {r404.error}")
            else:
                marcas = mc.marcas_de_traza(r404.texto)
                if marcas:
                    self.hallazgo("traza_en_error", "GET", RUTA_404, "anonimo", f"GET {RUTA_404} → {r404.resumen()}",
                                  [dict(paso404, via=via, codigo=r404.codigo, contiene=[self.marca_literal(r404.texto)])],
                                  nota="404: " + ", ".join(marcas))
                else:
                    self.bien["traza_en_error"] += 1
        if quiere_consola and self.ctx.framework == "django":
            if r404.codigo and mc.es_depuracion_django(r404.texto):
                self.hallazgo("consola_depuracion", "GET", RUTA_404, "anonimo", f"GET {RUTA_404} → la página de "
                              f"depuración de Django: {r404.resumen(160)}",
                              [dict(paso404, via=via, codigo=r404.codigo, contiene=["DEBUG = True"])])
            elif r404.codigo:
                self.bien["consola_depuracion"] += 1
        # el 500
        if quiere_traza:
            self.traza_500()
        if quiere_consola:
            if self.ctx.framework == "flask":
                self.consola_flask()
            elif self.ctx.framework == "fastapi":
                self.na("consola_depuracion", "FastAPI no tiene consola de depuración (la traza del 500 la mira "
                        "traza_en_error)")

    def marca_literal(self, texto):
        for m, _ in mc.MARCAS_TRAZA:
            if m in texto:
                return m
        for rx, _ in mc.RE_TRAZA:
            x = rx.search(texto)
            if x:
                return x.group(0)[:60]
        return ""

    def traza_500(self):
        candidatos = []
        for (metodo, patron, rol), (resp, paso, prep, fila) in sorted(self.respuestas.items()):
            if resp.error or (resp.codigo and resp.codigo >= 500):
                candidatos.append((paso, prep, patron, rol, metodo))
        if not candidatos:
            # provocarlo: un número que no cabe en un entero de la base en un parámetro de la ruta
            for f in self.filas:
                if f["metodo"] != "GET" or not f["parametros"] or len(candidatos) >= 1 or self.agotado():
                    continue
                ruta = f["ruta"]
                for p in f["parametros"]:
                    ruta = ruta.replace("{" + p + "}", "99999999999999999999999")
                for rol in self.roles[:2]:
                    if not self.rol_valido(rol):
                        continue
                    usuarios = [(rol, "A")] if rol != "anonimo" else []
                    try:
                        self.estado.asegurar(usuarios, [])
                        r = self.estado.sesion(rol).pedir("GET", ruta)
                    except mc.ErrorAdaptador:
                        continue
                    self.estado.sucio()
                    if r.error or (r.codigo and r.codigo >= 500):
                        candidatos.append(({"rol": rol, "usuario": "A", "metodo": "GET", "ruta": ruta, "cabeceras": {},
                                            "cuerpo": None, "csrf": False, "contiene": [], "no_contiene": []},
                                           self.preparacion(usuarios, []), f["ruta"], rol, "GET"))
                        break
        if not candidatos:
            self.nc("traza_en_error", "*", "*", "no se pudo provocar un 500 (ninguna celda dio 5xx ni con un número "
                    "fuera de rango en los parámetros)")
            return
        paso, prep, patron, rol, metodo = candidatos[0]
        resp = None
        via = "cliente"
        if self.servidor:
            try:
                cli = self.sesion_de(prep, rol)
                cab = dict(mc.cabeceras_de_sesion(cli), **(paso.get("cabeceras") or {}))
                resp = self.servidor.pedir(metodo, paso["ruta"], cab, paso.get("cuerpo"), paso.get("cuerpo_json"))
                via = "servidor"
            except mc.ErrorAdaptador:
                resp = None
            self.estado.sucio()
        if resp is None or resp.error or not resp.codigo:
            try:
                cli = self.sesion_de(prep, rol)
                resp = cli.pedir(metodo, paso["ruta"], paso.get("cabeceras"), paso.get("cuerpo"), paso.get("cuerpo_json"))
                via = "cliente"
            except mc.ErrorAdaptador as e:
                resp = mc.Respuesta(error=str(e))
            self.estado.sucio()
        if resp.error or not resp.codigo:
            self.nc("traza_en_error", patron, rol, f"el 500 sale como excepción en el cliente de pruebas y el servidor "
                    f"local no lo sirvió: {resp.error}", metodo)
            return
        marcas = mc.marcas_de_traza(resp.texto)
        if marcas:
            self.hallazgo("traza_en_error", metodo, patron, rol, f"{metodo} {paso['ruta']} → {resp.resumen()}",
                          [dict(paso, via=via, codigo=resp.codigo, contiene=[self.marca_literal(resp.texto)])], prep,
                          nota="500: " + ", ".join(marcas))
        elif resp.codigo >= 500:
            self.bien["traza_en_error"] += 1
        else:
            self.nc("traza_en_error", patron, rol, f"la petición que daba 5xx da ahora {resp.codigo}", metodo)

    def consola_flask(self):
        visto = False
        # la aplicación tal cual (un DebuggedApplication puesto por el proyecto)
        r = self.ctx.cliente().pedir("GET", "/console")
        if mc.es_consola_werkzeug(r):
            self.hallazgo("consola_depuracion", "GET", "/console", "anonimo", f"GET /console → {r.resumen(160)}",
                          [{"rol": "anonimo", "usuario": "A", "metodo": "GET", "ruta": "/console", "cabeceras": {},
                            "cuerpo": None, "csrf": False, "codigo": r.codigo, "contiene": ["Werkzeug"],
                            "no_contiene": []}], nota="la aplicación ya va envuelta en el depurador")
            return
        depurar = bool(getattr(self.ctx.app, "debug", False))
        if not depurar:
            self.bien["consola_depuracion"] += 1
            return
        if not self.con_servidor or "servidor" in SIN:
            self.nc("consola_depuracion", "/console", "anonimo", "app.debug es True y no hay servidor local para ver "
                    "si la consola responde")
            return
        s = mc.Servidor(self.ctx.app, "flask", self.puertos, depurador=True)
        if not s.arrancar():
            self.nc("consola_depuracion", "/console", "anonimo", f"app.debug es True y el servidor con depurador no "
                    f"arrancó: {s.error}")
            return
        try:
            r = s.pedir("GET", "/console")
        finally:
            s.parar()
        if mc.es_consola_werkzeug(r):
            visto = True
            self.hallazgo("consola_depuracion", "GET", "/console", "anonimo",
                          f"app.debug es True: servida como app.run() la sirve (Werkzeug con depurador), "
                          f"GET /console → {r.resumen(160)}",
                          [{"rol": "anonimo", "usuario": "A", "metodo": "GET", "ruta": "/console", "cabeceras": {},
                            "cuerpo": None, "csrf": False, "codigo": r.codigo, "contiene": ["Werkzeug"],
                            "no_contiene": [], "via": "servidor_depuracion"}], nota="app.debug = True")
        if not visto:
            self.bien["consola_depuracion"] += 1

    def revisar_sensibles(self):
        if not self.pide("datos_sensibles"):
            return
        for (campo, metodo, patron, rol), d in sorted(self.sensibles.items()):
            paso = dict(d["paso"] or {"rol": rol, "usuario": "A", "metodo": metodo, "ruta": d["ruta_rellena"],
                                      "cabeceras": {}, "cuerpo": None, "csrf": False, "no_contiene": []})
            paso["codigo"] = d["codigo"]
            paso["contiene"] = [f'"{campo}"'] if campo != "hash" else []
            fila = next((f for f in self.filas if f["metodo"] == metodo and f["ruta"] == patron), None)
            self.hallazgo("datos_sensibles", metodo, patron, rol, f"{metodo} {d['ruta_rellena']} como {rol}: {d['prueba']}"
                          f" · {d['resp']}", [paso], d["preparacion"], detalle=campo, fila=fila)
        if not self.sensibles:
            vistas = sum(1 for (r, _, _, _) in self.respuestas.values() if r.codigo and 200 <= r.codigo < 300)
            if vistas:
                self.bien["datos_sensibles"] += 1
            else:
                self.nc("datos_sensibles", "*", "*", "ninguna respuesta 2xx que mirar")

    def sesion_legible(self):
        if not self.pide("sesion_legible"):
            return
        if self.ctx.framework != "flask":
            self.na("sesion_legible", "solo Flask guarda la sesión en la cookie firmada")
            return
        self.acceso()
        nombre = str(self.ctx.app.config.get("SESSION_COOKIE_NAME", "session"))
        if self.ctx.app.config.get("SESSION_TYPE") or getattr(self.ctx.app, "session_interface", None).__class__.__name__ \
                not in ("SecureCookieSessionInterface",):
            self.na("sesion_legible", "la sesión no es la cookie firmada de Flask (otra session_interface)")
            return
        vistas = [c for c in self.cookies_vistas if c["cookie"]["nombre"] == nombre and c["cookie"]["valor"]]
        if not vistas:
            self.nc("sesion_legible", "*", "*", f"no se vio ningún Set-Cookie de «{nombre}»")
            return
        legibles = 0
        for c in vistas:
            datos = mc.decodificar_sesion_flask(c["cookie"]["valor"])
            if not isinstance(datos, dict):
                continue
            legibles += 1
            encontrados = mc.datos_en_sesion(datos)
            malas = [k for k, _ in encontrados]
            if malas:
                paso = dict(c["paso"] or {"rol": c["rol"], "usuario": "A", "metodo": c["metodo"],
                                          "ruta": c["ruta_rellena"], "cabeceras": {}, "cuerpo": None, "csrf": False,
                                          "contiene": [], "no_contiene": []})
                paso.pop("codigo", None)
                paso["cookie_legible"] = {"cookie": nombre, "clave": malas[0]}
                self.hallazgo("sesion_legible", c["metodo"], c["ruta"], c["rol"],
                              f"la cookie {nombre} de {c['metodo']} {c['ruta_rellena']} se lee sin la clave: lleva "
                              f"{encontrados}", [paso], c["preparacion"],
                              nota="campos: " + ", ".join(f"{k} ({m})" for k, m in encontrados))
                return
        if legibles:
            self.bien["sesion_legible"] += 1
        else:
            self.nc("sesion_legible", "*", "*", f"no se pudo leer ninguna cookie «{nombre}»")

    def limite_cuerpo(self):
        """Se acepta un cuerpo mayor que el límite si, con él, el acceso responde como con uno pequeño (mismo código
        y sin ninguna señal de tamaño). Rechazado POR TAMAÑO: un 413, o el cuerpo grande cambia la respuesta (otro
        código o un mensaje de tamaño que el pequeño no da) mientras un cuerpo justo por debajo del límite responde como
        el pequeño. Lo demás, NO COMPROBADO."""
        if not self.pide("limite_cuerpo"):
            return
        maximo = self.ficha["limites"].get("cuerpo_max_bytes")
        if maximo is None:
            self.nc("limite_cuerpo", "*", "*", "limites.cuerpo_max_bytes es null")
            return
        ok, u, motivo = self.acceso()
        if u is None:
            self.nc("limite_cuerpo", self.ruta_acceso() or "*", "anonimo", motivo)
            return
        acc = self.ficha["acceso"]
        metodo = (acc.get("metodo") or "POST").upper()
        rol = self.roles[1]
        maximo = int(maximo)
        tamanos = [("pequeño", 1024), ("grande", maximo + 65536)]
        if maximo > 16384:
            tamanos.insert(1, ("debajo", maximo - 8192))
        resultados = {}
        for nombre, n in tamanos:
            self.estado.sucio()
            self.estado.asegurar([(rol, "A")], [])
            r, paso = self.acceso_formulario(self.ctx.cliente(), u, "clave-equivocada-1234",
                                             relleno={"campo": "relleno_en_marcha", "bytes": n})
            resultados[nombre] = (r, paso)
        self.estado.sucio()
        peq, grande = resultados["pequeño"][0], resultados["grande"][0]
        debajo = resultados.get("debajo", (peq,))[0]

        def tamano(r):
            return bool(RE_TAMANO.search(r.texto)) and not RE_TAMANO.search(peq.texto)

        def como_pequeno(r):
            return r.codigo == peq.codigo and not tamano(r)
        if peq.error or not peq.codigo or peq.codigo >= 500:
            self.nc("limite_cuerpo", acc["ruta"], "anonimo", f"con un cuerpo pequeño el acceso ya falla "
                    f"({peq.codigo or peq.error}): no se ve lo normal", metodo)
        elif grande.error or not grande.codigo:
            self.nc("limite_cuerpo", acc["ruta"], "anonimo", f"el cuerpo grande no tuvo respuesta: {grande.error}", metodo)
        elif como_pequeno(grande):
            paso = resultados["grande"][1]
            self.hallazgo("limite_cuerpo", metodo, acc["ruta"], "anonimo",
                          f"{metodo} {acc['ruta']} con {maximo + 65536} bytes (límite de la ficha {maximo}) → "
                          f"{grande.resumen(100)}; con 1 KiB → {peq.codigo}: la misma respuesta, sin señal de tamaño",
                          [paso], self.preparacion([(rol, "A")], []))
        elif grande.codigo == 413 or tamano(grande):
            self.bien["limite_cuerpo"] += 1            # 413 o un mensaje de tamaño: señal clara
        elif grande.codigo != peq.codigo and "debajo" in resultados and como_pequeno(debajo):
            self.bien["limite_cuerpo"] += 1            # justo por debajo del límite pasa; por encima, otra respuesta
        else:
            self.nc("limite_cuerpo", acc["ruta"], "anonimo", f"con el cuerpo grande da {grande.codigo} y con el "
                    f"pequeño {peq.codigo}, sin señal de tamaño: no se distingue un rechazo por tamaño de otro", metodo)

    def limite_intentos(self):
        if not self.pide("limite_intentos"):
            return
        n = self.ficha["limites"].get("intentos_acceso")
        if n is None:
            self.nc("limite_intentos", "*", "*", "limites.intentos_acceso es null")
            return
        ok, u, motivo = self.acceso()
        ruta = self.ruta_acceso() or "*"
        if not ok and "centinela" not in SIN:
            self.nc("limite_intentos", ruta, "anonimo", motivo)
            return
        acc = self.ficha["acceso"]
        metodo = (acc.get("metodo") or "POST").upper()
        rol = self.roles[1]
        self.estado.sucio()
        self.estado.asegurar([(rol, "A")], [])
        cli = self.ctx.cliente()
        respuestas, pasos = [], []
        for _ in range(int(n) + 2):
            r, paso = self.acceso_formulario(cli, u, "clave-equivocada-1234")
            respuestas.append(r)
            pasos.append(paso)
        primera = respuestas[0]
        frenado = any(r.codigo == 429 or r.codigo != primera.codigo or (
            RE_FRENO.search(r.texto) and not RE_FRENO.search(primera.texto)) for r in respuestas[1:])
        if not frenado:
            bueno, _ = self.acceso_formulario(cli, u, u.get("clave"))
            if self.firma_acceso(bueno) == self.firma_acceso(respuestas[0]):
                frenado = True                      # la cuenta quedó bloqueada aunque el mensaje no lo diga
        self.estado.sucio()
        if frenado:
            self.bien["limite_intentos"] += 1
            return
        for p in pasos:
            p["codigo"] = respuestas[0].codigo
            p["no_contiene"] = ["Too Many", "demasiad"]
        self.hallazgo("limite_intentos", metodo, ruta, "anonimo",
                      f"{int(n) + 2} intentos de acceso fallidos seguidos (la ficha admite {n}): todos {respuestas[0].codigo}"
                      f", sin freno; después la clave buena entra", pasos, self.preparacion([(rol, "A")], []))

    # --------------------------------------------------------------------------------------------------------
    def correr(self):
        self.arrancar()
        self.distinguir_roles()
        self.ruido_por_rol()
        self.matriz()
        self.idor()
        self.csrf()
        self.redireccion()
        self.arrancar_servidor()
        try:
            self.cabeceras()
            self.cors()
            self.host_ajeno()
            self.docs()
            self.errores_y_depuracion()
        finally:
            if self.servidor:
                self.servidor.parar()
        self.revisar_sensibles()
        self.cookies()
        self.sesion_legible()
        self.limite_cuerpo()
        self.limite_intentos()            # la última: puede dejar frenado el acceso


# ----------------------------------------------------------------------------------------------------------------
def normalizar(texto: str) -> str:
    """El cuerpo sin lo que cambia en cada petición (tokens, nonces, fechas): para comparar dos respuestas."""
    texto = re.sub(r"[A-Za-z0-9_\-]{16,}", "X", texto or "")
    return re.sub(r"\d{4}-\d\d-\d\d[T ][\d:.]+Z?", "F", texto)


def documento(raiz, hallazgos, codigo, sin_medir, cobertura, extra):
    return {"version": 1, "raiz": Path(raiz).resolve().as_posix(), "app": Path(raiz).resolve().name,
            "herramienta": "en_marcha", "version_herramienta": VERSION, "codigo": codigo, "hallazgos": hallazgos,
            "sin_medir": sin_medir, "cobertura": cobertura, **extra}


def todas_nc(motivo, solo=None):
    return [{"comprobacion": c, "ruta": "*", "rol": "*", "motivo": motivo} for c in (solo or COMPROBACIONES)]


def correr(a) -> int:
    seguridad = Path(a.seguridad).resolve()
    ruta_ficha = Path(a.ficha).resolve() if a.ficha else seguridad / "proyecto.json"
    raiz = Path(a.raiz or os.getcwd()).resolve()
    orden = ["<python del proyecto>", "en_marcha.py", "--seguridad", str(seguridad)]
    solo = [c.strip() for c in a.solo.split(",")] if a.solo else None
    malas = [c for c in (solo or []) if c not in COMPROBACIONES]
    if malas:
        print(f"comprobaciones desconocidas: {malas} (hay {COMPROBACIONES})", file=sys.stderr)
        return 2
    t0 = time.time()
    salida = seguridad / "en_marcha.json"
    salida.unlink(missing_ok=True)
    (seguridad / "matriz.json").unlink(missing_ok=True)
    extra = {"orden": orden, "ficha": str(ruta_ficha), "ficha_sha256": mc.sha256_fichero(ruta_ficha),
             "zap": mc.detectar_zap()}
    zap_nc = [{"comprobacion": "zap", "ruta": "*", "rol": "*",
               "motivo": ("ZAP no está instalado: no se cubre " + mc.QUE_SE_PIERDE_SIN_ZAP) if not extra["zap"]["encontrado"]
               else extra["zap"]["nota"]}]

    def cerrar(codigo, motivo):
        nc = todas_nc(motivo, solo) + zap_nc
        doc = documento(raiz, [], codigo, [motivo], {"no_comprobado": nc, "no_aplica": [], "roles": {}}, extra)
        doc["segundos"] = round(time.time() - t0, 2)
        mc.escribir_json(salida, doc)
        print(f"NO COMPROBADO: {motivo}")
        print(f"Código {codigo}.")
        return codigo

    try:
        ficha = mc.leer_ficha(ruta_ficha)
    except mc.ErrorFicha as e:
        return cerrar(3, f"ficha: {e}")
    if ficha.get("confirmada") is not True:
        return cerrar(3, "la ficha no está confirmada («confirmada» no es true): la persona tiene que revisarla y "
                         "confirmarla antes de las comprobaciones en marcha")
    pendientes = mc.preguntas_pendientes(ficha)
    if pendientes and "preguntas" not in SIN:
        motivos = "; ".join(f"{p.get('id')}: {mc.respuesta_invalida(p, ficha['roles'])}" for p in pendientes[:12])
        return cerrar(3, f"la ficha está confirmada con {len(pendientes)} preguntas del borrador sin una respuesta "
                         f"válida y aplicada ({motivos}): contéstalas una a una y aplica las respuestas con "
                         "ficha_borrador.py --aplicar, o bórralas si ya corregiste la ficha a mano")
    os.environ[mc.VAR_RAIZ] = str(raiz)
    ruta_ad = Path(a.adaptador).resolve() if a.adaptador else (ruta_ficha.parent / ficha["adaptador"]).resolve()
    extra["adaptador"] = str(ruta_ad)
    extra["adaptador_sha256"] = mc.sha256_fichero(ruta_ad)
    puertos = rango_puertos(a.puertos)
    import logging
    logging.disable(logging.CRITICAL)          # los registros de la aplicación y del servidor no tapan la salida
    corte = poner_corte()
    carpeta = Path(a.carpeta).resolve() if a.carpeta else Path(tempfile.mkdtemp(prefix="en_marcha_"))
    m = Marcha(ficha, ruta_ficha, ruta_ad, raiz, carpeta, puertos, a.tope, solo, not a.sin_servidor, orden)
    try:
        m.correr()
    except mc.ErrorAdaptador as e:
        if m.ctx is not None:
            m.ctx.cerrar()
        return cerrar(3, f"adaptador: {e}")
    finally:
        if m.ctx is not None:
            m.ctx.cerrar()
    fuera = m.escrito_fuera()
    if fuera:
        m.no_comprobado.append({"comprobacion": "*", "ruta": "*", "rol": "*", "motivo": (
            f"durante la pasada se escribió en el proyecto, fuera de la carpeta temporal ({len(fuera)}: "
            f"{'; '.join(fuera[:8])}): el adaptador no redirige todo lo que escribe la aplicación")})
    hallazgos = sorted(m.hallazgos.values(), key=lambda h: h["id"])
    nc = m.no_comprobado + zap_nc
    cobertura = {
        "comprobaciones": {c: {"hallazgos": sum(1 for h in hallazgos if h["categoria"] == c), "bien": m.bien[c],
                               "no_comprobado": sum(1 for e in m.no_comprobado if e["comprobacion"] in (c, "*"))}
                           for c in (solo or COMPROBACIONES)},
        "no_comprobado": nc, "no_aplica": m.no_aplica, "roles": m.roles_info,
        "rutas": len({(f["metodo"], f["ruta"]) for f in m.filas}), "celdas": len(m.celdas),
        "reinicios": m.estado.reinicios if m.estado else 0, "servidor": m.servidor_info,
        "huella_bd": "sqlite de la carpeta temporal" if m.ctx and m.ctx.ficheros_bd else
        ("huella_bd() del adaptador" if m.ad is not None and callable(getattr(m.ad, "huella_bd", None)) else None),
        "salidas_cortadas": [{"via": b.get("que"), "destino": str(b.get("destino"))} for b in corte.BLOQUEADOS],
        "errores": m.errores}
    sin_medir = [f"{e['comprobacion']} {e.get('metodo', '')} {e['ruta']} [{e['rol']}]: {e['motivo']}".replace("  ", " ")
                 for e in nc]
    codigo = 3 if nc else (1 if hallazgos else 0)
    doc = documento(raiz, hallazgos, codigo, sin_medir, cobertura, extra)
    doc["segundos"] = round(time.time() - t0, 2)
    doc["carpeta"] = str(carpeta)
    mc.escribir_json(salida, doc)
    celdas = sorted(m.celdas, key=lambda c: (c["ruta"], c["metodo"], m.roles.index(c["rol"])))
    mc.escribir_json(seguridad / "matriz.json", {"version": 1, "roles": m.roles, "herramienta": f"en_marcha.py {VERSION}",
                                                  "celdas": celdas})
    print(f"{len(hallazgos)} hallazgos en {len(m.celdas)} celdas de {cobertura['rutas']} rutas y métodos; "
          f"{len(nc)} entradas NO COMPROBADO · {doc['segundos']} s → {salida}")
    for h in hallazgos[:60]:
        print(f"  {h['id']}")
    for rol, info in m.roles_info.items():
        print(f"  sesión de {rol}: {'entra' if info['distinguible'] else 'NO SE DISTINGUE'} ({info['motivo']})")
    print({0: "Código 0: todo comprobado, sin hallazgos.", 1: "Código 1: hallazgos (sin triar).",
           3: "Código 3: algo quedó NO COMPROBADO (mira cobertura.no_comprobado)."}[codigo])
    return codigo


def rango_puertos(texto):
    a, _, b = (texto or "9046-9049").partition("-")
    return list(range(int(a), int(b or a) + 1))


def argumentos():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--seguridad")
    ap.add_argument("--ficha")
    ap.add_argument("--adaptador")
    ap.add_argument("--raiz")
    ap.add_argument("--carpeta")
    ap.add_argument("--puertos", default="9046-9049")
    ap.add_argument("--tope", type=float, default=1800)
    ap.add_argument("--solo")
    ap.add_argument("--sin-servidor", action="store_true")
    ap.add_argument("--autoprueba", action="store_true")
    return ap


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argumentos()
    a = ap.parse_args(argv)
    if a.autoprueba:
        sys.path.insert(0, str(AQUI))
        import autoprueba_en_marcha
        return autoprueba_en_marcha.correr()
    if not a.seguridad:
        ap.print_usage()
        print("falta --seguridad <trabajo>/seguridad", file=sys.stderr)
        return 2
    if not Path(a.seguridad).is_dir():
        print(f"--seguridad {a.seguridad}: no es una carpeta", file=sys.stderr)
        return 2
    return correr(a)


if __name__ == "__main__":
    try:
        codigo = main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        codigo = 4
    for _flujo in (sys.stdout, sys.stderr):
        try:
            _flujo.flush()
        except Exception:  # noqa: BLE001
            pass
    os._exit(codigo)
