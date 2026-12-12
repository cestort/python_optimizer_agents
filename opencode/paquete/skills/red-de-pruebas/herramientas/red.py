"""red: orquesta la red de pruebas para una lista de funciones o ficheros y escribe el informe (contrato 3).

Antes de que nadie cambie nada, y sobre la COPIA donde están las pruebas añadidas (`--proyecto`):
 0. comprueba que la base, la caché, la cola y el correo del entorno no apuntan a servicios reales;
 1. cobertura de ramas ANTES de la red (solo las pruebas existentes) y DESPUÉS (con las añadidas);
 2. graba el oro (contrato 1) con oro_plugin y comprueba que el plugin no cambió el resultado de ninguna prueba;
    lo graba DOS veces y compara: si no sale idéntico, el oro no sirve para comparar (inestable);
 3. graba las instantáneas HTTP (contrato 2) si se dan rutas, también dos veces;
 4. pasa el detector de pruebas vacías (R8, R4) sobre las pruebas añadidas;
 5. pasa el centinela por cada función y, con --mutacion, cosmic-ray sobre sus ficheros;
 6. escribe <salida>/red/informe.md y <salida>/red/red.json.

Todas las pasadas de pytest van con la red cortada (red_cortada, solo 127.0.0.1 y los puertos dados), sin
cacheprovider y en orden fijo (-p no:randomly). Las pruebas añadidas NUNCA van en el proyecto original: en una
copia (`git worktree add --detach`).

Uso:
    python red.py --proyecto COPIA --salida CARPETA --objetivo paquete.modulo:funcion [--objetivo ...]
        [--fichero paquete/modulo.py] [--pruebas tests] [--pruebas-nuevas tests_red] [--python PY] [--lib DIR]
        [--entorno entorno.sh] [--pytest-extra "--ds=config.settings"] [--puertos-locales 5470]
        [--puertos-prohibidos 5432,6379] [--fijar reloj,uuid,random]
        [--instantaneas "--framework flask --app m:create_app --rutas r.json ..."] [--cov paquete]
        [--mutacion] [--tope-mutacion 1800] [--sin-centinela] [--tope 1800]
    python red.py --autoprueba | --help

Códigos: 0 todo con red y medido; 1 hay funciones con red parcial o sin red (hallazgos); 2 uso incorrecto;
3 algo quedó sin medir (manda sobre el 1); 4 entorno (servicios reales, pytest no arranca, tiempo agotado).
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import filecmp
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.append(AQUI)
import _comun  # noqa: E402

VERSION = "1.5.0"
# --rehacer: qué pasos agrupa cada nombre
GRUPOS = {"antes": "cobertura", "despues": "cobertura", "oro1": "oro", "oro2": "oro", "instantaneas1": "instantaneas",
          "instantaneas2": "instantaneas", "pruebas_vacias": "vacias", "centinela": "centinela", "mutacion": "mutacion"}
PASOS_REHACER = sorted(set(GRUPOS.values()))
CLAVES_SERVICIO = re.compile(r"(DATABASE|DB_HOST|DB_URL|POSTGRES|MYSQL|REDIS|CACHE|BROKER|CELERY|AMQP|RABBIT|"
                             r"EMAIL_HOST|MAIL_SERVER|SMTP|MONGO|ELASTIC|MEMCACHE|KAFKA|S3_ENDPOINT)", re.I)
LOCALES = {"127.0.0.1", "localhost", "::1", "", "0.0.0.0"}  # 0.0.0.0: dirección muerta (en Windows falla al instante)


# ----------------------------------------------------------------------------------------------------------------
# 0. servicios
# ----------------------------------------------------------------------------------------------------------------

def lista_de_puertos(texto: str | None, origen: str) -> set[int]:
    """«5432, 6379, 8000-8010» → {5432, 6379, 8000, …, 8010}. Comas o espacios; rangos a-b. Lo que no se entiende es
    un error (ValueError con el motivo), nunca se descarta en silencio: una lista que pierde valores sin avisar deja
    pasar justo lo que se quería parar."""
    puertos: set[int] = set()
    for trozo in (texto or "").replace(",", " ").split():
        trozo = trozo.strip()
        a, guion, b = trozo.partition("-")
        try:
            if guion:
                ini, fin = int(a), int(b)
                if not (0 < ini <= fin < 65536):
                    raise ValueError
                puertos.update(range(ini, fin + 1))
            else:
                p = int(trozo)
                if not 0 < p < 65536:
                    raise ValueError
                puertos.add(p)
        except ValueError:
            raise ValueError(f"{origen}: «{trozo}» no es un puerto (1-65535) ni un rango a-b") from None
    return puertos


def comprobar_servicios(entorno: dict, prohibidos: set[int]) -> list[dict]:
    """Variables de servicio que apuntan fuera de la máquina o a un puerto local prohibido."""
    problemas = []
    for k, v in sorted(entorno.items()):
        if not CLAVES_SERVICIO.search(k) or not v:
            continue
        host, puerto = None, None
        if "://" in v:
            u = urlparse(v)
            if u.scheme.startswith(("sqlite", "memory", "locmem", "file", "dummy", "cache+memory")):
                continue
            host, puerto = (u.hostname or ""), u.port
        elif k.upper().endswith(("HOST", "SERVER")):
            host = v.strip()
        elif k.upper().endswith("PORT"):
            try:
                puerto = int(v)
            except ValueError:
                continue
            host = "127.0.0.1"
        else:
            continue
        if host not in LOCALES and not host.startswith("127."):
            problemas.append({"variable": k, "valor": v, "motivo": "apunta fuera de la máquina"})
        elif puerto is not None and puerto in prohibidos:
            problemas.append({"variable": k, "valor": v, "motivo": f"puerto local {puerto} prohibido (servicio real)"})
    return problemas


# ----------------------------------------------------------------------------------------------------------------
# utilidades
# ----------------------------------------------------------------------------------------------------------------

def leer_junit(ruta: str) -> dict[str, str]:
    """nodeid aproximado -> passed|failed|error|skipped."""
    salida = {}
    if not os.path.exists(ruta):
        return salida
    for caso in ET.parse(ruta).getroot().iter("testcase"):
        clave = f"{caso.get('classname')}::{caso.get('name')}"
        estado = "passed"
        for hijo in caso:
            if hijo.tag in ("failure",):
                estado = "failed"
            elif hijo.tag == "error":
                estado = "error"
            elif hijo.tag == "skipped":
                estado = "skipped"
        salida[clave] = estado
    return salida


def objetivos_de_fichero(proyecto: str, fichero: str) -> list[str]:
    ruta = os.path.join(proyecto, fichero)
    with open(ruta, encoding="utf-8") as f:
        arbol = ast.parse(f.read())
    modulo = fichero[:-3].replace("\\", "/").replace("/", ".")
    if modulo.endswith(".__init__"):
        modulo = modulo[: -len(".__init__")]
    salida = []
    for n in arbol.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            salida.append(f"{modulo}:{n.name}")
        elif isinstance(n, ast.ClassDef):
            for m in n.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    salida.append(f"{modulo}:{n.name}.{m.name}")
    return salida


def cobertura_de(cov_json: str, proyecto: str, objetivo: str) -> dict | None:
    if not os.path.exists(cov_json):
        return None
    with open(cov_json, encoding="utf-8") as f:
        datos = json.load(f)
    modulo, ruta = _comun.separar_objetivo(objetivo)
    fichero = _comun.fichero_de_modulo(proyecto, modulo)
    if not fichero:
        return None
    rel = os.path.normcase(os.path.relpath(fichero, proyecto))
    for k, v in datos.get("files", {}).items():
        if os.path.normcase(os.path.normpath(k)) == rel or os.path.normcase(os.path.abspath(k)) == os.path.normcase(fichero):
            fn = v.get("functions", {}).get(ruta)
            if fn is None:
                return {"medida": False, "motivo": "la función no está en el informe de cobertura"}
            s = fn["summary"]
            return {"medida": True, "ramas_cubiertas": s.get("covered_branches", 0),
                    "ramas": s.get("num_branches", 0), "lineas_cubiertas": s.get("covered_lines", 0),
                    "lineas": s.get("num_statements", 0), "lineas_sin_cubrir": fn.get("missing_lines", []),
                    "ramas_sin_cubrir": fn.get("missing_branches", [])}
    return {"medida": False, "motivo": "el fichero no aparece en la cobertura (no se importó en las pruebas)"}


def pct(c: dict | None, clave: str) -> str:
    if not c or not c.get("medida"):
        return "no medida"
    total = c["ramas"] if clave == "ramas" else c["lineas"]
    cub = c["ramas_cubiertas"] if clave == "ramas" else c["lineas_cubiertas"]
    if total == 0:
        return "sin ramas" if clave == "ramas" else "0/0"
    if clave == "lineas":
        return f"{cub}/{total}"
    return f"{cub}/{total} ({100 * cub / total:.0f} %)"


def comparar_carpetas(a: str, b: str, ignorar=("indice.json",)) -> list[str]:
    distintos = []
    nombres = set(os.listdir(a)) | set(os.listdir(b)) if os.path.isdir(a) and os.path.isdir(b) else set()
    for n in sorted(nombres - set(ignorar)):
        fa, fb = os.path.join(a, n), os.path.join(b, n)
        if not (os.path.exists(fa) and os.path.exists(fb)) or not filecmp.cmp(fa, fb, shallow=False):
            distintos.append(n)
    return distintos


# ----------------------------------------------------------------------------------------------------------------
# Programa
# ----------------------------------------------------------------------------------------------------------------

class Red:
    def __init__(self, a):
        self.a = a
        self.proyecto = os.path.abspath(a.proyecto)
        self.salida = os.path.abspath(a.salida)
        self.dir_red = os.path.join(self.salida, "red")
        self.trabajo = os.path.join(self.dir_red, "trabajo")
        os.makedirs(self.trabajo, exist_ok=True)
        base = dict(os.environ)
        self.entorno_proyecto = _comun.leer_entorno(a.entorno) if a.entorno else {}
        base.update(self.entorno_proyecto)
        base["COVERAGE_FILE"] = os.path.join(self.trabajo, ".coverage")
        self.entorno = _comun.entorno_pytest(base)
        self.ordenes: list[dict] = []
        self.errores: list[str] = []
        self.avisos: list[str] = []
        self.codigo = 0
        self.rehacer = {x.strip() for x in (a.rehacer or "").split(",") if x.strip()}
        self.rehechos_por_huella: dict = {}
        self.huella: dict = {}
        self.previo = None
        self.previas = {}
        if self.rehacer:
            with open(os.path.join(self.dir_red, "red.json"), encoding="utf-8") as f:
                self.previo = json.load(f)
            self.previas = {o["paso"]: o for o in self.previo.get("ordenes", [])}

    # ------------------------------------------------------------------------------------------------------------
    # Huellas (N7): un paso solo se reutiliza con --rehacer si TODO lo que lo determina es igual que cuando se pasó
    # ------------------------------------------------------------------------------------------------------------
    EXT_HUELLA = (".py", ".pyi", ".html", ".htm", ".txt", ".json", ".toml", ".ini", ".cfg", ".yaml", ".yml", ".sql",
                  ".jinja", ".jinja2", ".j2", ".xml", ".csv", ".env", ".sh")
    SIN_HUELLA = {".hypothesis", "htmlcov", ".coverage"}

    @staticmethod
    def _sha(ruta: str) -> str | None:
        """sha256 del contenido. En un fichero de texto (sin bytes nulos), con los CRLF cambiados a LF: con
        core.autocrlf=true (Git para Windows) la copia de la red sale en CRLF y el commit que saca el verificador en LF,
        y la huella tiene que ser la misma. Un cambio que solo toca fines de línea no cambia la huella."""
        try:
            with open(ruta, "rb") as f:
                datos = f.read()
        except OSError:
            return None
        if b"\0" not in datos[:8192]:
            datos = datos.replace(b"\r\n", b"\n")
        return hashlib.sha256(datos).hexdigest()

    def _ficheros_de_pruebas(self) -> list[str]:
        """Las pruebas que se ejecutan (--pruebas y --pruebas-nuevas, recorridas) y todos los conftest.py desde la
        raíz del proyecto hasta ellas."""
        rutas = set()
        entradas = [p.split("::")[0] for p in list(self.a.pruebas) + list(self.a.pruebas_nuevas)] or ["."]
        for entrada in entradas:
            completa = os.path.join(self.proyecto, entrada)
            if os.path.isdir(completa):
                for raiz, dirs, nombres in os.walk(completa):
                    dirs[:] = [d for d in dirs if d not in _comun.EXCLUIR_COPIA and d not in self.SIN_HUELLA]
                    rutas |= {os.path.join(raiz, n) for n in nombres if n.endswith(".py")}
                base = completa
            else:
                rutas.add(completa)
                base = os.path.dirname(completa)
            # conftest.py de los directorios de arriba, hasta la raíz del proyecto
            d = os.path.abspath(base)
            while os.path.commonpath([d, self.proyecto]) == self.proyecto:
                c = os.path.join(d, "conftest.py")
                if os.path.exists(c):
                    rutas.add(c)
                if d == self.proyecto:
                    break
                d = os.path.dirname(d)
        return sorted(rutas)

    def calcular_huella(self, objetivos: list[str]) -> dict:
        a = self.a
        rel = lambda r: os.path.relpath(r, self.proyecto).replace("\\", "/")  # noqa: E731
        ficheros_obj = sorted({_comun.fichero_de_modulo(self.proyecto, o.split(":")[0]) for o in objetivos} - {None})
        proyecto = hashlib.sha256()
        n = 0
        for raiz, dirs, nombres in os.walk(self.proyecto):
            dirs[:] = sorted(d for d in dirs if d not in _comun.EXCLUIR_COPIA and d not in self.SIN_HUELLA
                             and d not in (a.excluir or []))
            for nombre in sorted(nombres):
                if nombre.endswith(self.EXT_HUELLA):
                    ruta = os.path.join(raiz, nombre)
                    proyecto.update(rel(ruta).encode() + b"\0" + (self._sha(ruta) or "").encode() + b"\n")
                    n += 1
        try:
            import versiones as _versiones

            herramientas = _versiones.versiones()
        except Exception as exc:  # noqa: BLE001
            herramientas = {"error": str(exc)}
        try:
            interprete = subprocess.run([a.python, "-c", "import sys; print(sys.executable); print(sys.version)"],
                                        capture_output=True, text=True, timeout=60).stdout.strip()
        except Exception as exc:  # noqa: BLE001
            interprete = f"error: {exc}"
        argumentos = {k: v for k, v in sorted(vars(a).items()) if k not in ("rehacer", "conservar_trabajo")}
        return {
            "objetivos": {rel(f): self._sha(f) for f in ficheros_obj},
            "pruebas": {rel(f): self._sha(f) for f in self._ficheros_de_pruebas()},
            "proyecto": {"sha256": proyecto.hexdigest(), "ficheros": n},
            "entorno": self._sha(a.entorno) if a.entorno else None,
            "herramientas": herramientas,
            "argumentos": json.loads(json.dumps(argumentos, default=str)),
            "interprete": interprete,
        }

    @staticmethod
    def _diferencias(antes: dict, ahora: dict) -> list[str]:
        motivos = []
        for clave in ("objetivos", "pruebas", "proyecto", "entorno", "herramientas", "argumentos", "interprete"):
            va, vb = (antes or {}).get(clave), ahora.get(clave)
            if va == vb:
                continue
            if isinstance(va, dict) and isinstance(vb, dict) and clave in ("objetivos", "pruebas", "herramientas",
                                                                           "argumentos"):
                cambiados = sorted(k for k in set(va) | set(vb) if va.get(k) != vb.get(k))
                motivos.append(f"{clave}: {', '.join(cambiados[:6])}{'…' if len(cambiados) > 6 else ''}")
            else:
                motivos.append(clave)
        return motivos

    def toca(self, etiqueta: str) -> bool:
        """¿Se ejecuta este paso? Sin --rehacer, siempre. Con --rehacer, los pasos pedidos y, además, cualquier
        paso cuya huella guardada no coincida con la actual (o que no tenga huella): esos también se rehacen y se
        dice por qué. Solo se reutiliza lo que se pasó sobre el MISMO código, pruebas, entorno, herramientas,
        argumentos e intérprete."""
        if not self.rehacer:
            return True
        if GRUPOS.get(etiqueta) in self.rehacer or etiqueta not in self.previas:
            return True
        previa = self.previas[etiqueta]
        if "huella" not in previa:
            motivos = ["la pasada anterior no guardó huella"]
        else:
            motivos = self._diferencias(previa["huella"], self.huella)
        if motivos:
            if etiqueta not in self.rehechos_por_huella:
                self.rehechos_por_huella[etiqueta] = motivos
                self.avisos.append(f"--rehacer: el paso «{etiqueta}» no se reutiliza, se rehace: "
                                   f"{'; '.join(motivos)}")
            return True
        return False

    def reutilizar(self, etiqueta: str):
        previa = dict(self.previas[etiqueta])
        previa["reutilizado"] = True
        self.ordenes.append(previa)
        return previa.get("codigo"), "", 0.0

    def pytest(self, etiqueta: str, extra: list[str], pruebas: list[str], tope: float | None = None):
        a = self.a
        if not self.toca(etiqueta):
            return self.reutilizar(etiqueta)
        args = ["-q", "-p", "no:randomly", "-p", "no:cacheprovider", "-p", "red_cortada",
                "--rootdir=" + self.proyecto,
                "--red-informe=" + os.path.join(self.trabajo, f"red_{etiqueta}.json")]
        if a.puertos_locales is not None:            # vacía = ninguno, nunca «todos»
            args += ["--red-puertos-locales=" + a.puertos_locales]
        args += shlex.split(a.pytest_extra or "") + extra + pruebas
        orden = _comun.orden_pytest(a.python, args, a.lib)
        cod, out, seg = _comun.ejecutar(orden, self.proyecto, self.entorno, tope or a.tope,
                                        salida=os.path.join(self.trabajo, f"{etiqueta}.log"),
                                        progreso=f"red: {etiqueta}")
        self.ordenes.append({"paso": etiqueta, "orden": " ".join(shlex.quote(x) for x in orden),
                             "cwd": self.proyecto, "codigo": cod, "segundos": round(seg, 1), "huella": self.huella})
        return cod, out, seg

    def herramienta(self, etiqueta: str, orden: list[str], tope: float, cwd: str | None = None,
                    entorno: dict | None = None):
        if not self.toca(etiqueta):
            return self.reutilizar(etiqueta)
        cod, out, seg = _comun.ejecutar(orden, cwd or self.proyecto, entorno or self.entorno, tope,
                                        salida=os.path.join(self.trabajo, f"{etiqueta}.log"),
                                        progreso=f"red: {etiqueta}")
        self.ordenes.append({"paso": etiqueta, "orden": " ".join(shlex.quote(x) for x in orden),
                             "cwd": cwd or self.proyecto, "codigo": cod, "segundos": round(seg, 1),
                             "huella": self.huella})
        return cod, out, seg

    def ejecutar(self) -> dict:
        a = self.a
        inicio = time.monotonic()
        objetivos = list(a.objetivo)
        for f in a.fichero:
            objetivos += [o for o in objetivos_de_fichero(self.proyecto, f) if o not in objetivos]
        # funciones «de control»: se miden (cobertura, centinela, mutación) pero NO se observan en el oro, para que
        # una función sin pruebas a propósito no deje incompleto el oro de las demás
        control = [o for o in a.control]
        objetivos = [o for o in objetivos if o not in control] + control
        observadas = [o for o in objetivos if o not in control]
        paquetes = a.cov or sorted({o.split(":")[0].split(".")[0] for o in objetivos})
        self.huella = self.calcular_huella(objetivos)
        if objetivos and not observadas:
            self.errores.append("todas las funciones son de control (--control): no queda ninguna que observar en el "
                                "oro; quita alguna de --control o añade objetivos")
            r0 = {"version": VERSION, "fecha": dt.datetime.now().isoformat(timespec="seconds"),
                  "proyecto": self.proyecto, "python": a.python, "versiones": {"red.py": VERSION},
                  "objetivos": [], "control": control, "codigo": 2}
            return self.cerrar(r0, objetivos, inicio)
        r = {"version": VERSION, "fecha": dt.datetime.now().isoformat(timespec="seconds"),
             "proyecto": self.proyecto, "python": a.python,
             "versiones": {"pytest": _comun.version_de("pytest", a.python) or _comun.version_de("pytest"),
                           "coverage": _comun.version_de("coverage", a.python) or _comun.version_de("coverage"),
                           "cosmic-ray": _comun.version_de("cosmic-ray"), "red.py": VERSION},
             "objetivos": [], "pruebas_existentes": a.pruebas, "pruebas_nuevas": a.pruebas_nuevas,
             "control": control}

        # 0) servicios
        # los puertos por defecto de bases, cachés y colas, más los de los servicios reales de ESTA máquina
        # (PUERTOS_PROHIBIDOS=8080,9999…: se suman; la lista de la máquina no va en el repositorio)
        prohibidos = lista_de_puertos(a.puertos_prohibidos, "--puertos-prohibidos") | \
            lista_de_puertos(os.environ.get("PUERTOS_PROHIBIDOS"), "PUERTOS_PROHIBIDOS")
        problemas = comprobar_servicios({**os.environ, **self.entorno_proyecto}, prohibidos)
        r["servicios"] = problemas
        if problemas:
            self.errores.append("el entorno apunta a servicios reales: " + "; ".join(
                f"{p['variable']}={p['valor']} ({p['motivo']})" for p in problemas))
            r["codigo"] = 4
            return self.cerrar(r, objetivos, inicio)

        cov_args = [f"--cov={p}" for p in paquetes] + ["--cov-branch"]
        existentes = list(a.pruebas)
        todas = existentes + list(a.pruebas_nuevas) if existentes else []
        # Si no se dan pruebas existentes, se pasa la suite (lo que diga la configuración del proyecto) y las
        # nuevas tienen que estar dentro de ella; para «antes» se excluyen con --ignore.
        ignorar_nuevas = [f"--ignore={p}" for p in a.pruebas_nuevas]

        # 1) cobertura antes y después
        cov_antes = os.path.join(self.dir_red, "cobertura_antes.json")
        cov_despues = os.path.join(self.dir_red, "cobertura_despues.json")
        junit_antes = os.path.join(self.dir_red, "junit_antes.xml")
        junit_despues = os.path.join(self.dir_red, "junit_despues.xml")
        cod_a, _, _ = self.pytest("antes", cov_args + [f"--cov-report=json:{cov_antes}", f"--junitxml={junit_antes}"]
                                  + ignorar_nuevas, existentes)
        consultas_despues = os.path.join(self.trabajo, "consultas_despues.json")
        cod_d, _, _ = self.pytest("despues", cov_args + ["-p", "contar_consultas",
                                                         "--consultas-informe=" + consultas_despues,
                                                         f"--cov-report=json:{cov_despues}",
                                                         f"--junitxml={junit_despues}"], todas)
        r["pytest_antes"], r["pytest_despues"] = cod_a, cod_d
        for nombre, cod in (("antes", cod_a), ("despues", cod_d)):
            if cod is None:
                self.errores.append(f"pytest «{nombre}» agotó el tiempo")
                self.codigo = max(self.codigo, 4)
            elif cod not in (0, 1):
                self.errores.append(f"pytest «{nombre}» salió {cod} (ver red/trabajo/{nombre}.log)")
                self.codigo = max(self.codigo, 3)
        ja, jd = leer_junit(junit_antes), leer_junit(junit_despues)
        rojas = sorted(k for k, v in jd.items() if v in ("failed", "error"))
        r["pruebas_en_rojo"] = rojas
        if rojas:
            self.errores.append(f"{len(rojas)} prueba(s) en rojo contra el código actual: la red debe estar en "
                                f"verde antes de cambiar nada (R1)")
            self.codigo = max(self.codigo, 3)
        cambiadas = sorted(k for k in ja if k in jd and ja[k] != jd[k])
        r["pruebas_que_cambian_entre_pasadas"] = cambiadas
        if cambiadas:
            self.errores.append(f"{len(cambiadas)} prueba(s) existentes cambian de resultado al añadir las nuevas")
            self.codigo = max(self.codigo, 3)

        # 2) oro dos veces
        oro_dirs = [self.salida, os.path.join(self.trabajo, "oro_repeticion")]
        oro_cods = []
        for i, carpeta in enumerate(oro_dirs, 1):
            if self.toca(f"oro{i}") and os.path.isdir(os.path.join(carpeta, "oro")):
                shutil.rmtree(os.path.join(carpeta, "oro"))
            extra = ["-p", "oro_plugin", "--oro-grabar=" + carpeta, "--oro-observar=" + ",".join(observadas),
                     "--junitxml=" + os.path.join(self.trabajo, f"junit_oro{i}.xml")]
            if a.fijar:
                extra += ["--oro-fijar=" + a.fijar]
            if a.estado_modulos:
                extra += ["--oro-estado-modulos=" + ",".join(a.estado_modulos)]
            extra += shlex.split(a.pytest_extra_oro or "")
            if control:
                extra += ["--oro-control=" + ",".join(control)]
            extra += ["-p", "contar_consultas",
                      "--consultas-informe=" + os.path.join(self.trabajo, f"consultas_oro{i}.json")]
            cod, _, _ = self.pytest(f"oro{i}", extra, todas)
            oro_cods.append(cod)
        r["pytest_oro"] = oro_cods
        jo = leer_junit(os.path.join(self.trabajo, "junit_oro1.xml"))
        distintas = sorted(k for k in jd if k in jo and jd[k] != jo[k]) + sorted(set(jd) ^ set(jo))
        r["oro_cambia_resultados"] = distintas
        if distintas:
            self.errores.append(f"con oro_plugin cambian {len(distintas)} resultado(s) de prueba: el oro no vale "
                                f"para esas pruebas (o son inestables: mira «pruebas_inestables»)")
            self.codigo = max(self.codigo, 3)
        # N1: el plugin no puede hacer consultas de más: mismo número de sentencias SQL por prueba con y sin él
        try:
            cd = json.load(open(consultas_despues, encoding="utf-8"))
            co = json.load(open(os.path.join(self.trabajo, "consultas_oro1.json"), encoding="utf-8"))
            pruebas_obs = set()
            carpeta_oro = os.path.join(self.salida, "oro")
            for nombre in os.listdir(carpeta_oro):
                if nombre.endswith(".jsonl"):
                    with open(os.path.join(carpeta_oro, nombre), encoding="utf-8") as f:
                        pruebas_obs |= {json.loads(l)["prueba"] for l in f if l.strip()}
            cambian = sorted(f"{p}: {cd.get(p)} -> {co.get(p)}" for p in pruebas_obs if cd.get(p) != co.get(p))
            r["consultas_cambian"] = cambian
            if cambian:
                self.errores.append(f"con oro_plugin cambia el número de sentencias SQL en {len(cambian)} prueba(s) "
                                    f"que llaman a funciones observadas: el plugin altera lo que graba ({cambian[:5]})")
                self.codigo = max(self.codigo, 3)
        except (OSError, ValueError) as exc:
            r["consultas_cambian"] = None
            self.errores.append(f"no se pudo comparar el número de consultas con y sin el plugin: {exc}")
            self.codigo = max(self.codigo, 3)
        # misma orden dos veces (oro1 y oro2): lo que cambia es inestable, no culpa del plugin
        jo2 = leer_junit(os.path.join(self.trabajo, "junit_oro2.xml"))
        inestables = sorted(k for k in jo if k in jo2 and jo[k] != jo2[k])
        r["pruebas_inestables"] = inestables
        if inestables:
            self.errores.append(f"{len(inestables)} prueba(s) cambian de resultado entre dos pasadas idénticas "
                                f"(inestables): {', '.join(inestables[:10])}")
            self.codigo = max(self.codigo, 3)
        indice_oro = {}
        try:
            with open(os.path.join(self.salida, "oro", "indice.json"), encoding="utf-8") as f:
                indice_oro = json.load(f)
        except OSError:
            self.errores.append("no se escribió oro/indice.json")
            self.codigo = max(self.codigo, 3)
        inestables_oro = comparar_carpetas(os.path.join(oro_dirs[0], "oro"), os.path.join(oro_dirs[1], "oro"))
        r["oro_inestable"] = inestables_oro
        if inestables_oro:
            self.errores.append(f"el oro no sale idéntico dos veces en: {', '.join(inestables_oro)}")
            self.codigo = max(self.codigo, 3)
        r["oro_indice"] = {k: indice_oro.get(k) for k in ("formato", "fecha", "commit", "orden", "fijado",
                                                          "completo", "avisos")}
        # «sin llamadas» ya sale como «sin red» en su función; lo demás (no observada, recortada, avisos del
        # plugin: fallos al representar, fijado que no se pudo aplicar...) deja el oro sin medir.
        malas = [f"{f['objetivo']}: {f['estado']}" for f in indice_oro.get("funciones", [])
                 if f.get("estado") not in ("observada", "sin llamadas")]
        if malas or indice_oro.get("avisos"):
            self.errores.append("oro incompleto: " + "; ".join(malas + list(indice_oro.get("avisos") or [])))
            self.codigo = max(self.codigo, 3)

        # 3) instantáneas dos veces
        if a.instantaneas:
            inst = []
            for i, carpeta in enumerate([self.salida, os.path.join(self.trabajo, "inst_repeticion")], 1):
                if self.toca(f"instantaneas{i}") and os.path.isdir(os.path.join(carpeta, "instantaneas")):
                    shutil.rmtree(os.path.join(carpeta, "instantaneas"))
                orden = [a.python, os.path.join(AQUI, "instantaneas.py")] + shlex.split(a.instantaneas) + \
                    ["--salida", carpeta, "--raiz", self.proyecto] + sum((["--lib", x] for x in a.lib), []) +                     (["--puertos-locales=" + a.puertos_locales] if a.puertos_locales is not None else [])
                cod, _, _ = self.herramienta(f"instantaneas{i}", orden, a.tope)
                inst.append(cod)
            r["instantaneas_codigos"] = inst
            if any(c != 0 for c in inst):
                self.errores.append(f"instantáneas: salidas {inst} (ver red/trabajo/instantaneas*.log)")
                self.codigo = max(self.codigo, 3)
            dif = comparar_carpetas(os.path.join(self.salida, "instantaneas"),
                                    os.path.join(self.trabajo, "inst_repeticion", "instantaneas"))
            r["instantaneas_inestables"] = dif
            if dif:
                self.errores.append(f"instantáneas que no salen idénticas dos veces: {', '.join(dif)}")
                self.codigo = max(self.codigo, 3)
            try:
                with open(os.path.join(self.salida, "instantaneas", "indice.json"), encoding="utf-8") as f:
                    r["instantaneas"] = [x["fichero"] for x in json.load(f).get("rutas", [])]
            except OSError:
                r["instantaneas"] = []

        # 4) pruebas vacías
        vacias_motivo = None
        if a.pruebas_nuevas:
            nombres = sorted({o.split(":")[1].split(".")[-1] for o in objetivos})
            vac_json = os.path.join(self.dir_red, "pruebas_vacias.json")
            orden = [sys.executable, os.path.join(AQUI, "pruebas_vacias.py"),
                     *[os.path.join(self.proyecto, p.split("::")[0]) for p in a.pruebas_nuevas],
                     "--funciones", ",".join(nombres), "--json", vac_json]
            cod, _, _ = self.herramienta("pruebas_vacias", orden, 300)
            r["pruebas_vacias_codigo"] = cod
            try:
                with open(vac_json, encoding="utf-8") as f:
                    r["pruebas_vacias"] = json.load(f)
            except OSError:
                r["pruebas_vacias"] = None
            if cod == 3 or cod is None:
                self.codigo = max(self.codigo, 3)
            elif cod == 1:
                # A3: una prueba vacía entre las añadidas no protege nada; la red no puede salir «con red» ni 0
                hall = (r.get("pruebas_vacias") or {}).get("hallazgos", [])
                lista = sorted({f"{os.path.basename(h['fichero'])}::{h['prueba']} ({h['regla']})" for h in hall})
                self.errores.append(f"{len(hall)} hallazgo(s) del detector de pruebas vacías en las pruebas "
                                    f"añadidas: {'; '.join(lista[:10])}")
                self.codigo = max(self.codigo, 1) if self.codigo < 3 else self.codigo
                vacias_motivo = "pruebas vacías entre las añadidas: " + "; ".join(lista[:5])
        else:
            r["pruebas_vacias"] = None

        # 5) centinela y mutación
        centinela = {}
        if not a.sin_centinela:
            cjson = os.path.join(self.dir_red, "centinela.json")
            orden = [sys.executable, os.path.join(AQUI, "centinela.py"), "--raiz", self.proyecto,
                     "--python", a.python, "--json", cjson, "--trabajo", os.path.join(self.trabajo, "centinela"),
                     "--maximo", str(a.centinelas), "--tope", str(a.tope)]
            for o in objetivos:
                orden += ["--objetivo", o]
            for p in todas:
                orden += ["--pruebas", p]
            for x in a.lib:
                orden += ["--lib", x]
            if a.entorno:
                orden += ["--entorno", a.entorno]
            if a.pytest_extra:
                orden += ["--pytest-extra=" + a.pytest_extra]
            if a.puertos_locales is not None:            # vacía = ninguno, nunca «todos»
                orden += ["--puertos-locales", a.puertos_locales]
            for x in a.excluir:
                orden += ["--excluir", x]
            cod, _, _ = self.herramienta("centinela", orden, a.tope * (2 + a.centinelas * len(objetivos)),
                                         entorno=dict(os.environ, PYTHONIOENCODING="utf-8"))
            r["centinela_codigo"] = cod
            if cod == 3:
                self.errores.append("centinela: alguna función quedó sin medir (no admite mutaciones o no se recogió "
                                    "ninguna prueba); ver red/centinela.json")
            elif cod not in (0, 1):
                self.errores.append(f"centinela salió {cod} (ver red/trabajo/centinela.log)")
            try:
                with open(cjson, encoding="utf-8") as f:
                    cent = json.load(f)
                centinela = {o["objetivo"]: o for o in cent.get("objetivos", [])}
                r["centinela_errores"] = cent.get("errores", [])
            except OSError:
                r["centinela_errores"] = ["no se escribió centinela.json"]
            if cod not in (0, 1):
                self.codigo = max(self.codigo, 3 if cod != 4 else 4)
        mutacion = None
        if a.mutacion:
            mjson = os.path.join(self.dir_red, "mutacion.json")
            ficheros = sorted({os.path.relpath(_comun.fichero_de_modulo(self.proyecto, o.split(":")[0]),
                                               self.proyecto) for o in objetivos
                               if _comun.fichero_de_modulo(self.proyecto, o.split(":")[0])})
            orden = [sys.executable, os.path.join(AQUI, "mutacion.py"), "--raiz", self.proyecto, "--python", a.python,
                     "--json", mjson, "--trabajo", os.path.join(self.trabajo, "mutacion"),
                     "--tope", str(a.tope_mutacion), "--tope-mutante", str(a.tope_mutante)]
            for f in ficheros:
                orden += ["--fichero", f]
            for o in objetivos:
                orden += ["--objetivo", o]
            for p in todas:
                orden += ["--pruebas", p]
            for x in a.lib:
                orden += ["--lib", x]
            if a.entorno:
                orden += ["--entorno", a.entorno]
            if a.pytest_extra:
                orden += ["--pytest-extra=" + a.pytest_extra]
            if a.puertos_locales is not None:            # vacía = ninguno, nunca «todos»
                orden += ["--puertos-locales", a.puertos_locales]
            for x in a.excluir:
                orden += ["--excluir", x]
            cod, _, _ = self.herramienta("mutacion", orden, a.tope_mutacion + 600,
                                         entorno=dict(os.environ, PYTHONIOENCODING="utf-8"))
            r["mutacion_codigo"] = cod
            try:
                with open(mjson, encoding="utf-8") as f:
                    mutacion = json.load(f)
            except OSError:
                mutacion = None
            if cod not in (0, 1):
                self.codigo = max(self.codigo, 3)
                cuentas = (mutacion or {}).get("cuentas") or {}
                self.errores.append(
                    f"mutación sin terminar (salida {cod}): {cuentas.get('pendientes', '?')} mutantes pendientes, "
                    f"{cuentas.get('incompetentes', '?')} incompetentes; "
                    + "; ".join((mutacion or {}).get("errores") or []) + " — lo pendiente NO cuenta como protegido")
        r["mutacion"] = {k: mutacion.get(k) for k in ("cuentas", "errores", "version_cosmic_ray",
                                                      "pendientes_por_fichero")} if mutacion else None

        # 6) por objetivo
        funciones_oro = {f["objetivo"]: f for f in indice_oro.get("funciones", [])}
        nuevas_prefijos = [p.replace("\\", "/").split("::")[0].rstrip("/") for p in a.pruebas_nuevas]
        hay_hallazgos = False
        for o in objetivos:
            antes = cobertura_de(cov_antes, self.proyecto, o)
            despues = cobertura_de(cov_despues, self.proyecto, o)
            fo = funciones_oro.get(o, {})
            pruebas_anadidas = []
            fichero_oro = fo.get("fichero")
            if fichero_oro and os.path.exists(os.path.join(self.salida, "oro", fichero_oro)):
                with open(os.path.join(self.salida, "oro", fichero_oro), encoding="utf-8") as f:
                    pruebas = {json.loads(l)["prueba"] for l in f if l.strip()}
                pruebas_anadidas = sorted(p for p in pruebas if any(p.startswith(n) for n in nuevas_prefijos))
            cent = centinela.get(o)
            surv = [s for s in (mutacion or {}).get("supervivientes", []) if _en_funcion(self.proyecto, o, s)]
            motivos = []
            if not fo or fo.get("llamadas", 0) == 0:
                motivos.append("sin llamadas en el oro: ninguna prueba la ejecuta")
            if fichero_oro in inestables_oro:
                motivos.append("el oro de esta función no es estable")
            if not despues or not despues.get("medida"):
                motivos.append("cobertura no medida")
            if o in control:
                motivos.insert(0, "función de control (--control): no se observa en el oro a propósito")
            if a.sin_centinela:
                motivos.append("centinela no pasado")
            elif cent and str(cent.get("estado", "")).startswith("sin fallos sembrables"):
                pass  # se anota abajo como red parcial (no es un fallo de medida)
            elif not cent or not cent.get("fallos"):
                motivos.append("centinela sin medir")
            elif any(f["resultado"] == "NO cazado" for f in cent["fallos"]):
                motivos.append("algún fallo sembrado NO hace caer ninguna prueba")
            elif any(f["resultado"].startswith("sin medir") for f in cent["fallos"]):
                motivos.append("algún fallo sembrado quedó sin medir")
            parcial = []
            if despues and despues.get("medida") and despues["ramas"] and despues["ramas_cubiertas"] < despues["ramas"]:
                parcial.append(f"ramas sin cubrir: {despues['ramas_sin_cubrir']}")
            if surv:
                parcial.append(f"{len(surv)} mutante(s) sobreviven")
            if mutacion is None and a.mutacion:
                parcial.append("mutación sin resultado")
            elif mutacion is not None:
                # B5: los pendientes de SU fichero, no los de todos
                c = mutacion.get("cuentas") or {}
                fich = _comun.fichero_de_modulo(self.proyecto, o.split(":")[0])
                rel = os.path.relpath(fich, self.proyecto).replace("\\", "/") if fich else None
                pend = (mutacion.get("pendientes_por_fichero") or {}).get(rel, 0)
                if pend:
                    parcial.append(f"mutación sin terminar en su fichero {rel} ({pend} pendientes): no se sabe "
                                   f"si la protege")
                elif c.get("incompetentes"):
                    parcial.append(f"mutación con {c['incompetentes']} mutantes incompetentes: no se sabe si la "
                                   f"protege")
            if cent and str(cent.get("estado", "")).startswith("sin fallos sembrables"):
                parcial.append(f"centinela {cent['estado']}")
                self.avisos.append(f"{o}: centinela {cent['estado']}")
            if vacias_motivo:
                parcial.append(vacias_motivo)
            if fo.get("llamadas_con_recursos") and not indice_oro.get("efectos_bd_ganchos"):
                parcial.append(f"{fo['llamadas_con_recursos']} llamada(s) con recursos reducidos a marcador y sin "
                               f"ganchos de efectos en la base: lo que haga en la base no está grabado")
            if fo.get("llamadas_debiles"):
                parcial.append(f"{fo['llamadas_debiles']} llamada(s) débiles en el oro (representación por __repr__ "
                               f"o sin estado del ORM): la comparación no es estricta")
            estado = "sin red" if motivos else ("red parcial" if parcial else "con red")
            if estado == "con red" and mutacion is None:
                # N3: sin mutación no se sabe si quedan mutantes vivos; no es lo mismo que «con red» con mutación
                estado = "con red (sin mutación)"
                parcial.append("mutación no pasada: no se sabe si quedan mutantes vivos")
            if estado not in ("con red", "con red (sin mutación)"):
                hay_hallazgos = True
            r["objetivos"].append({
                "objetivo": o, "estado": estado, "motivos": motivos + parcial,
                "cobertura_antes": antes, "cobertura_despues": despues,
                "llamadas_oro": fo.get("llamadas", 0), "pruebas_oro": fo.get("pruebas", 0),
                "llamadas_debiles": fo.get("llamadas_debiles", 0), "estado_oro": fo.get("estado"),
                "llamadas_con_recursos": fo.get("llamadas_con_recursos", 0),
                "llamadas_con_efectos_bd": fo.get("llamadas_con_efectos_bd", 0),
                "fichero_oro": fichero_oro, "pruebas_anadidas": pruebas_anadidas,
                "centinela": cent, "mutantes_supervivientes": surv,
            })
        if hay_hallazgos:
            self.codigo = max(self.codigo, 1) if self.codigo < 3 else self.codigo
        r["codigo"] = self.codigo
        return self.cerrar(r, objetivos, inicio)

    def cerrar(self, r: dict, objetivos: list[str], inicio: float) -> dict:
        r["errores"] = self.errores
        r["avisos"] = self.avisos
        r["ordenes"] = self.ordenes
        if self.rehacer:
            r["rehecho"] = list((self.previo or {}).get("rehecho", [])) + [{
                "pasos": sorted(self.rehacer), "huellas_comprobadas": True,
                "rehechos_por_huella": self.rehechos_por_huella,
                "reutilizados": sorted(o["paso"] for o in self.ordenes if o.get("reutilizado")),
                "fecha": dt.datetime.now().isoformat(timespec="seconds"),
                "orden": "python red.py " + " ".join(shlex.quote(x) for x in sys.argv[1:])}]
        r["segundos"] = round(time.monotonic() - inicio, 1)
        r.setdefault("codigo", self.codigo)
        with open(os.path.join(self.dir_red, "red.json"), "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=2)
        with open(os.path.join(self.dir_red, "informe.md"), "w", encoding="utf-8") as f:
            f.write(informe_md(r))
        if not self.a.conservar_trabajo:
            for sub in ("centinela", "mutacion"):
                _comun.borrar_copia(os.path.join(self.trabajo, sub), self.trabajo)
        return r


def _en_funcion(proyecto: str, objetivo: str, superviviente: dict) -> bool:
    modulo, ruta = _comun.separar_objetivo(objetivo)
    fichero = _comun.fichero_de_modulo(proyecto, modulo)
    if not fichero or os.path.relpath(fichero, proyecto).replace("\\", "/") != superviviente["fichero"]:
        return False
    with open(fichero, encoding="utf-8") as f:
        nodo = _comun.buscar_definicion(ast.parse(f.read()), ruta)
    return bool(nodo) and nodo.lineno <= superviviente["linea"] <= nodo.end_lineno


def informe_md(r: dict) -> str:
    L = []
    L.append("# Red de pruebas: informe (contrato 3)\n")
    L.append(f"- Fecha: {r['fecha']} · proyecto (copia): `{r['proyecto']}`")
    L.append(f"- Python del proyecto: `{r['python']}` · versiones: " +
             ", ".join(f"{k} {v}" for k, v in r.get("versiones", {}).items()))
    L.append(f"- Código de salida: **{r.get('codigo')}** (0 todo con red · 1 red parcial o sin red · 3 algo sin medir · "
             f"4 entorno)")
    L.append(f"- Duración: {r.get('segundos')} s\n")
    if r.get("rehecho"):
        for x in r["rehecho"]:
            L.append(f"> **Pasos rehechos con `--rehacer`** ({x['fecha']}): {', '.join(x['pasos'])}. Huellas "
                     f"comprobadas: {'sí' if x.get('huellas_comprobadas') else 'NO (versión antigua)'}. Reutilizados: "
                     f"{', '.join(x.get('reutilizados', [])) or 'ninguno'}. Rehechos además porque su huella no "
                     f"coincide: {json.dumps(x.get('rehechos_por_huella') or {}, ensure_ascii=False)}. Orden: "
                     f"`{x['orden']}`\n")
    if any(o.get("estado") == "con red (sin mutación)" for o in r.get("objetivos", [])):
        L.append("> **Ojo: hay funciones «con red (sin mutación)»**: la mutación no se pasó, así que no se sabe si "
                 "quedan mutantes vivos. No es lo mismo que «con red».\n")
    if r.get("avisos"):
        L.append("## Avisos\n")
        for x in r["avisos"]:
            L.append(f"- {x}")
        L.append("")
    if r.get("control"):
        L.append(f"Funciones de control (se miden, NO se observan en el oro): {', '.join(r['control'])}\n")
    if r.get("nota_posterior"):
        L.append(f"> **Retocado después de la pasada:** {r['nota_posterior']}\n")
    if r.get("errores"):
        L.append("## Lo que impide dar la red por buena\n")
        for e in r["errores"]:
            L.append(f"- {e}")
        L.append("")
    if r.get("objetivos"):
        L.append("## Funciones\n")
        L.append("| Función | Estado | Ramas antes | Ramas después | Líneas antes → después | Llamadas en el oro | "
                 "Pruebas añadidas que la ejecutan | Centinela | Mutantes vivos |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for o in r["objetivos"]:
            cent = o.get("centinela") or {}
            L.append(f"| `{o['objetivo']}` | **{o['estado']}** | {pct(o['cobertura_antes'], 'ramas')} | "
                     f"{pct(o['cobertura_despues'], 'ramas')} | {pct(o['cobertura_antes'], 'lineas')} → "
                     f"{pct(o['cobertura_despues'], 'lineas')} | {o['llamadas_oro']} ({o['pruebas_oro']} pruebas"
                     f"{', ' + str(o['llamadas_debiles']) + ' débiles' if o['llamadas_debiles'] else ''}) | "
                     f"{len(o['pruebas_anadidas'])} | {cent.get('estado', 'no pasado')} | "
                     f"{len(o['mutantes_supervivientes']) if r.get('mutacion') else 'no pasada'} |")
        L.append("")
        sin = [o for o in r["objetivos"] if o["estado"] != "con red"]
        if sin:
            L.append("## Sin red o con red parcial (nunca cuentan como cubiertas)\n")
            for o in sin:
                L.append(f"- `{o['objetivo']}` — **{o['estado']}**: " + "; ".join(o["motivos"]))
            L.append("")
        L.append("## Detalle del centinela\n")
        for o in r["objetivos"]:
            cent = o.get("centinela")
            if not cent:
                continue
            for fa in cent.get("fallos", []):
                L.append(f"- `{o['objetivo']}` línea {fa['linea']}: `{fa['antes']}` → `{fa['despues']}`: "
                         f"**{fa['resultado']}**")
        L.append("")
        vivos = [(o["objetivo"], s) for o in r["objetivos"] for s in o["mutantes_supervivientes"]]
        if r.get("mutacion"):
            L.append("## Mutación (cosmic-ray)\n")
            L.append(f"Cuentas: `{json.dumps(r['mutacion'].get('cuentas'), ensure_ascii=False)}`\n")
            for objetivo, s in vivos:
                L.append(f"- NO PROTEGIDO `{objetivo}` {s['fichero']}:{s['linea']} {s['operador']}")
            L.append("")
    pv = r.get("pruebas_vacias")
    if pv:
        L.append("## Pruebas vacías (R8) y esperados calculados (R4) en las pruebas añadidas\n")
        if not pv.get("hallazgos"):
            L.append("Ninguno.")
        for h in pv.get("hallazgos", []):
            L.append(f"- {h['regla']}: {h['fichero']}:{h['linea']} {h['prueba']} — {h['detalle']}")
        L.append("")
    if r.get("instantaneas") is not None:
        L.append(f"## Instantáneas HTTP\n\n{len(r['instantaneas'])} grabadas en `instantaneas/`; inestables: "
                 f"{r.get('instantaneas_inestables') or 'ninguna'}.\n")
    L.append("## Oro\n")
    L.append(f"Índice: `{json.dumps(r.get('oro_indice'), ensure_ascii=False)}`. Inestable entre dos grabaciones: "
             f"{r.get('oro_inestable') or 'nada'}. Resultados de prueba que cambian con el plugin: "
             f"{r.get('oro_cambia_resultados') or 'ninguno'}.\n")
    L.append("## Órdenes exactas\n")
    for o in r.get("ordenes", []):
        L.append(f"- **{o['paso']}** (salida {o['codigo']}, {o['segundos']} s, cwd `{o['cwd']}`):\n  `{o['orden']}`")
    L.append("")
    return "\n".join(L)


# ----------------------------------------------------------------------------------------------------------------

def autoprueba() -> int:
    fallos = []
    # servicios: debe saltar y no debe saltar
    malos = comprobar_servicios({"DATABASE_URL": "postgres://u:p@db.ejemplo.test:5432/x",
                                 "CELERY_BROKER_URL": "redis://127.0.0.1:6379/0", "DB_HOST": "198.51.100.5"},
                                {6379})
    if len(malos) != 3:
        fallos.append(f"servicios reales: se esperaban 3 problemas y hay {malos}")
    buenos = comprobar_servicios({"DATABASE_URL": "sqlite:///x.db", "CELERY_BROKER_URL": "memory://",
                                  "DB_HOST": "127.0.0.1", "DB_PORT": "5470", "CACHE_TYPE": "simple"}, {6379})
    if buenos:
        fallos.append(f"servicios locales dieron problemas: {buenos}")
    # extremo a extremo con un proyecto mínimo
    raiz = tempfile.mkdtemp(prefix="red_auto_")
    try:
        os.makedirs(os.path.join(raiz, "paq"))
        os.makedirs(os.path.join(raiz, "tests"))
        os.makedirs(os.path.join(raiz, "tests_red"))
        open(os.path.join(raiz, "paq", "__init__.py"), "w").close()
        with open(os.path.join(raiz, "paq", "m.py"), "w", encoding="utf-8") as f:
            f.write("def tope(x):\n    if x > 10:\n        return -1\n    return x\n\n\n"
                    "def nadie(x):\n    return x + 1\n\n\nclass Vacio:\n    def __init__(self):\n"
                    "        self.x = []\n")
        with open(os.path.join(raiz, "tests", "test_m.py"), "w", encoding="utf-8") as f:
            f.write("from paq.m import tope, Vacio\n\n\ndef test_bajo():\n    assert tope(3) == 3\n\n\n"
                    "def test_vacio():\n    assert Vacio().x == []\n")
        with open(os.path.join(raiz, "tests_red", "test_red_m.py"), "w", encoding="utf-8") as f:
            f.write("from paq.m import tope\n\n\ndef test_alto():\n    assert tope(11) == -1\n\n\n"
                    "def test_frontera():\n    assert tope(10) == 10\n")
        salida = tempfile.mkdtemp(prefix="red_auto_salida_")
        ns = construir_parser().parse_args([
            "--proyecto", raiz, "--salida", salida, "--objetivo", "paq.m:tope", "--objetivo", "paq.m:Vacio.__init__",
            "--control", "paq.m:nadie",
            "--pruebas", "tests", "--pruebas-nuevas", "tests_red", "--python", sys.executable, "--tope", "300",
            "--centinelas", "2"])
        r = Red(ns).ejecutar()
        estados = {o["objetivo"]: o["estado"] for o in r["objetivos"]}
        # sin mutación: «con red (sin mutación)», nunca «con red» a secas (N3)
        if estados.get("paq.m:tope") != "con red (sin mutación)":
            fallos.append(f"tope debía tener red (sin mutación): {json.dumps(r['objetivos'][0], ensure_ascii=False)[:1500]}")
        # un __init__ sin nada que sembrar: red parcial con aviso, no salida 3
        vacio = next(o for o in r["objetivos"] if o["objetivo"] == "paq.m:Vacio.__init__")
        if vacio["estado"] != "red parcial" or not any("sin fallos sembrables" in m for m in vacio["motivos"]):
            fallos.append(f"Vacio.__init__ debía salir «red parcial» por centinela sin fallos sembrables: {vacio['estado']} "
                          f"{vacio['motivos']}")
        if estados.get("paq.m:nadie") != "sin red":
            fallos.append(f"nadie debía salir «sin red»: {estados}")
        if r.get("codigo") != 1:
            fallos.append(f"código esperado 1 (una función sin red) y salió {r.get('codigo')}: {r.get('errores')}")
        t = r["objetivos"][0]
        if not (t["cobertura_antes"]["ramas_cubiertas"] < t["cobertura_despues"]["ramas_cubiertas"]):
            fallos.append(f"la cobertura de ramas debía subir: {t['cobertura_antes']} -> {t['cobertura_despues']}")
        if not os.path.exists(os.path.join(salida, "red", "informe.md")):
            fallos.append("no se escribió red/informe.md")
        indice = json.load(open(os.path.join(salida, "oro", "indice.json"), encoding="utf-8"))
        if not indice.get("completo") or "paq.m:nadie" in [f["objetivo"] for f in indice["funciones"]] or \
                indice.get("control") != ["paq.m:nadie"]:
            fallos.append(f"la función de control no debe entrar en el oro ni dejarlo incompleto, y debe constar en "
                          f"«control»: {indice}")
        # --rehacer: repite solo el centinela sobre la misma salida; lo demás se reutiliza y queda apuntado
        ns_r = construir_parser().parse_args([
            "--proyecto", raiz, "--salida", salida, "--objetivo", "paq.m:tope", "--objetivo", "paq.m:Vacio.__init__",
            "--control", "paq.m:nadie", "--pruebas", "tests", "--pruebas-nuevas", "tests_red", "--python",
            sys.executable, "--tope", "300", "--centinelas", "2", "--rehacer", "centinela"])
        rr = Red(ns_r).ejecutar()
        reutilizados = {o["paso"] for o in rr["ordenes"] if o.get("reutilizado")}
        if not rr.get("rehecho") or "centinela" in reutilizados or "oro1" not in reutilizados or \
                rr.get("codigo") != r.get("codigo"):
            fallos.append(f"--rehacer centinela: rehecho={rr.get('rehecho')} reutilizados={sorted(reutilizados)} "
                          f"código {rr.get('codigo')} (antes {r.get('codigo')})")
        # N7: si el código cambió, --rehacer NO reutiliza nada de lo que dependa de él (huellas)
        m_py = os.path.join(raiz, "paq", "m.py")
        original_m = open(m_py, encoding="utf-8").read()
        with open(m_py, "w", encoding="utf-8") as f:
            f.write(original_m.replace("def tope(x):\n", "def tope(x):\n    if x == 77:\n        return 0\n", 1))
        rh = Red(construir_parser().parse_args([
            "--proyecto", raiz, "--salida", salida, "--objetivo", "paq.m:tope", "--objetivo", "paq.m:Vacio.__init__",
            "--control", "paq.m:nadie", "--pruebas", "tests", "--pruebas-nuevas", "tests_red", "--python",
            sys.executable, "--tope", "300", "--centinelas", "2", "--rehacer", "centinela"])).ejecutar()
        reut_h = {o["paso"] for o in rh["ordenes"] if o.get("reutilizado")}
        t_h = next(o for o in rh["objetivos"] if o["objetivo"] == "paq.m:tope")
        if reut_h or not rh["rehecho"][-1].get("rehechos_por_huella") or \
                t_h["cobertura_despues"]["ramas"] != 4 or t_h["estado"] == "con red (sin mutación)":
            fallos.append(f"--rehacer con el código cambiado reutilizó {sorted(reut_h)} o no vio el cambio: "
                          f"ramas {t_h['cobertura_despues']}, estado {t_h['estado']}")
        with open(m_py, "w", encoding="utf-8") as f:
            f.write(original_m)
        # todas en control -> 2 con mensaje claro
        ns_c = construir_parser().parse_args([
            "--proyecto", raiz, "--salida", tempfile.mkdtemp(prefix="red_auto_control_"), "--objetivo",
            "paq.m:nadie", "--control", "paq.m:nadie", "--pruebas", "tests", "--python", sys.executable])
        rc = Red(ns_c).ejecutar()
        if rc.get("codigo") != 2 or not any("control" in e for e in rc.get("errores", [])):
            fallos.append(f"todas en control debía salir 2 con mensaje: {rc.get('codigo')} {rc.get('errores')}")
        # debe fallar: una prueba vacía entre las añadidas -> la función no puede quedar «con red», código 1
        with open(os.path.join(raiz, "tests_red", "test_red_vacia.py"), "w", encoding="utf-8") as f:
            f.write("from paq.m import tope\n\n\ndef test_vacia():\n    tope(5)\n")
        salida2 = tempfile.mkdtemp(prefix="red_auto_salida2_")
        ns2 = construir_parser().parse_args([
            "--proyecto", raiz, "--salida", salida2, "--objetivo", "paq.m:tope", "--pruebas", "tests",
            "--pruebas-nuevas", "tests_red", "--python", sys.executable, "--tope", "300", "--centinelas", "1"])
        r2 = Red(ns2).ejecutar()
        shutil.rmtree(salida2, ignore_errors=True)
        o2 = r2["objetivos"][0]
        sin_motivo = not any("pruebas vacías" in m for m in o2["motivos"])
        if o2["estado"] == "con red" or r2.get("codigo") == 0 or sin_motivo:
            fallos.append(f"con una prueba vacía añadida no debe salir «con red» ni 0: {o2['estado']}, "
                          f"{r2.get('codigo')}, {o2['motivos']}")
    finally:
        shutil.rmtree(raiz, ignore_errors=True)
        if "salida" in locals():
            shutil.rmtree(salida, ignore_errors=True)
    for f in fallos:
        print("FALLO:", f)
    print("autoprueba de red: " + ("BIEN" if not fallos else f"{len(fallos)} fallo(s)"))
    return 0 if not fallos else 1


def construir_parser():
    p = argparse.ArgumentParser(description="Red de pruebas: cobertura, oro, instantáneas, vacías, centinela.")
    p.add_argument("--proyecto")
    p.add_argument("--salida")
    p.add_argument("--objetivo", action="append", default=[])
    p.add_argument("--control", action="append", default=[],
                   help="función de control (sin pruebas a propósito): se mide pero no se observa en el oro")
    p.add_argument("--fichero", action="append", default=[], help="ruta relativa: todas sus funciones y métodos")
    p.add_argument("--pruebas", action="append", default=[], help="pruebas existentes (repetible)")
    p.add_argument("--pruebas-nuevas", action="append", default=[], help="pruebas añadidas por la red (repetible)")
    p.add_argument("--python", default=sys.executable)
    p.add_argument("--lib", action="append", default=[])
    p.add_argument("--entorno", default=None)
    p.add_argument("--pytest-extra", default="")
    p.add_argument("--pytest-extra-oro", default="",
                   help="argumentos solo para grabar el oro (p. ej. --create-db: base nueva, id deterministas)")
    p.add_argument("--puertos-locales", default=None)
    p.add_argument("--puertos-prohibidos", default="5432,3306,6379,27017,5672,11211",
                   help="puertos locales de servicios reales (por defecto, los de Postgres, MySQL, Redis, MongoDB, "
                        "RabbitMQ y Memcached); PUERTOS_PROHIBIDOS añade los de esta máquina. Comas o espacios y "
                        "rangos a-b; lo que no se entiende sale con 2")
    p.add_argument("--fijar", default="reloj,uuid,random")
    p.add_argument("--estado-modulos", action="append", default=[],
                   help="oro/5: módulos del proyecto (además del de cada función) cuyos globales se miran en cada "
                        "llamada, p. ej. paquete.config (repetible)")
    p.add_argument("--instantaneas", default=None, help="argumentos para instantaneas.py (sin --salida)")
    p.add_argument("--cov", action="append", default=[])
    p.add_argument("--sin-centinela", action="store_true")
    p.add_argument("--centinelas", type=int, default=3)
    p.add_argument("--mutacion", action="store_true")
    p.add_argument("--tope-mutacion", type=float, default=1800)
    p.add_argument("--tope-mutante", type=float, default=120)
    p.add_argument("--tope", type=float, default=1800, help="tope de cada pasada de pytest (s)")
    p.add_argument("--excluir", action="append", default=[], help="carpetas que no se copian para el centinela")
    p.add_argument("--conservar-trabajo", action="store_true")
    p.add_argument("--rehacer", default=None,
                   help=f"repite solo estos pasos sobre la misma --salida y recalcula estados y código con los "
                        f"artefactos que ya hay ({','.join(PASOS_REHACER)}); se apunta en red.json -> rehecho")
    p.add_argument("--autoprueba", action="store_true")
    p.add_argument("--version", action="version", version=VERSION)
    return p


def main(argv=None) -> int:
    _comun.utf8()
    a = construir_parser().parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if not a.proyecto or not a.salida or not (a.objetivo or a.fichero):
        construir_parser().print_usage(sys.stderr)
        return 2
    try:
        for o in a.objetivo:
            _comun.separar_objetivo(o)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    try:                                  # los puertos prohibidos, legibles ANTES de medir nada
        lista_de_puertos(a.puertos_prohibidos, "--puertos-prohibidos")
        lista_de_puertos(os.environ.get("PUERTOS_PROHIBIDOS"), "PUERTOS_PROHIBIDOS")
    except ValueError as exc:
        print(f"uso incorrecto: {exc}", file=sys.stderr)
        return 2
    if not os.path.isdir(a.proyecto):
        print(f"uso incorrecto: --proyecto {a.proyecto}: no existe o no es una carpeta", file=sys.stderr)
        return 2
    pro, sal = os.path.abspath(a.proyecto), os.path.abspath(a.salida)
    if os.path.commonpath([pro, sal]) == pro:
        print("--salida no puede estar dentro de --proyecto (el centinela copia el proyecto)", file=sys.stderr)
        return 2
    r = Red(a).ejecutar()
    for o in r.get("objetivos", []):
        print(f"{o['estado']:23} {o['objetivo']}  ramas {pct(o['cobertura_antes'], 'ramas')} -> "
              f"{pct(o['cobertura_despues'], 'ramas')} · oro {o['llamadas_oro']} · "
              f"centinela {(o.get('centinela') or {}).get('estado', '-')}")
    for e in r.get("errores", []):
        print("ERROR:", e)
    print(f"informe: {os.path.join(os.path.abspath(a.salida), 'red', 'informe.md')}")
    return r.get("codigo", 4)


if __name__ == "__main__":
    sys.exit(main())
