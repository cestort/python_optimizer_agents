"""Lanza los escáneres de seguridad sobre una copia del proyecto, sin conexión, y escribe qué se midió y qué no
(contrato 4) y los hallazgos en el formato fijo (contrato 5, la parte de herramienta). Las órdenes las genera este
guion: no se escriben a mano.

  python escanear.py <raiz> --salida <trabajo>/seguridad [--recursos <carpeta>] [--config <fichero.json>]
                     [--conjuntos a,b] [--solo bandit,ruff,semgrep,detect-secrets,osv-scanner] [--todo] [--tope 1800]
                     [--sin-supresiones]
  python escanear.py --autoprueba
  python escanear.py --help

Escáneres (todos del venv de las herramientas salvo osv-scanner, que es el binario descargado por el preparador):
  bandit          python -m bandit -r . -f json, con las carpetas excluidas; `errors[]` son ficheros con error y
                  `metrics` dice qué ficheros leyó.
  ruff            ruff check --select S --isolated (sin la configuración del proyecto, que podría excluir ficheros)
                  --no-respect-gitignore; la cobertura sale de una segunda pasada con --show-files. Antes se
                  comprueba la tabla de códigos S contra `ruff rule --all` de la versión instalada.
  semgrep         una pasada por conjunto: «propias» (reglas/ de esta skill) y cada conjunto de terceros elegido,
                  siempre con --metrics=off, --disable-version-check, SEMGREP_ENABLE_VERSION_CHECK=0 y
                  SEMGREP_SEND_METRICS=off, --config de carpetas locales (nunca del registro), --no-git-ignore,
                  --x-ignore-semgrepignore-files (sin él, semgrep 1.189 salta tests/ en silencio) y
                  --max-target-bytes 20000000. La severidad se lee del SARIF: resultado, luego regla, luego «warning».
  detect-secrets  su biblioteca, en un subproceso con PYTHONUTF8=1 (sin él, en Windows abre los ficheros en cp1252 y
                  salta en silencio los que no decodifican), sin verificación por red; nunca se escribe el secreto ni
                  su huella: solo tipo, fichero y línea.
  osv-scanner     scan source --offline --all-packages -L <cada fichero de dependencias>, con
                  OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY=<recursos>/osv. Si la base no está, «fallido»: nunca consulta en
                  línea. Un paquete sin versión fija (requests>=2) sale en «saltados»: osv-scanner le pondría la cota
                  inferior como versión.

Todos corren con HTTP(S)_PROXY apuntando a un sumidero propio en 127.0.0.1:9041-9049: lo que intente salir por el
proxy se apunta en «intentos_de_red» y ese escáner pasa a «fallidos».

Salidas (en --salida, que no puede estar dentro de la raíz; se borran las de una pasada anterior al empezar):
  escaneo.json      contrato 4: por escáner la orden exacta, la versión, el código de salida, la fecha de la base (osv)
                    y las listas fallidos, saltados, parciales, sin_cobertura, demasiado_grandes, ficheros_con_error.
  hallazgos.json    {"version": 1, "raiz", "app", "hallazgos": [...]} con lo importante (filtro «solo importante» por
                    categoría, confianza e impacto; --todo lo quita).
  descartados.json  lo que el filtro dejó fuera, en el mismo formato.
  crudo/            la salida cruda de cada escáner (la de detect-secrets, sin secretos ni huellas).

Configuración (--config, por defecto configuracion.json de esta skill; JSON leído con utf-8-sig):
  {"conjuntos_terceros": [...]}   conjuntos de reglas de terceros (lista vacía = ninguno, solo las propias)
  {"conjuntos_por_framework": {conjunto: framework}}  esos conjuntos solo corren si el proyecto usa ese framework
                                  (por sus imports); si no se reconoce ninguno, corren todos. Los que no corren por
                                  eso salen en «no_aplican» de escaneo.json (no es «sin medir»: no aplican).
  --conjuntos a,b la sustituye (--conjuntos "" = ninguno; sin filtro por framework).

--sin-supresiones (S4, para el verificador): los escáneres no hacen caso de las supresiones escritas en el código
  (bandit --ignore-nosec, ruff --ignore-noqa, semgrep --disable-nosem): un `# nosec` añadido no esconde el hallazgo
  al volver a escanear. La configuración del proyecto (.bandit, ruff.toml…) la quita el verificador de su copia.

Códigos: 0 todo medido y sin hallazgos · 1 hallazgos · 2 uso incorrecto · 3 algo sin medir (cualquier lista del
contrato 4 no vacía; manda sobre el 1) · 4 la herramienta falló.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
SKILL = AQUI.parent
sys.path.insert(0, str(AQUI))
import comun_seguridad as cs  # noqa: E402

VERSION = "0.3.0-s4"
#: --sin-supresiones (S4): el verificador vuelve a escanear sin hacer caso de `# nosec`, `# noqa` ni `# nosemgrep`
SIN_SUPRESIONES = False
ESCANERES = ["bandit", "ruff", "semgrep", "detect-secrets", "osv-scanner"]
LISTAS = ["fallidos", "saltados", "parciales", "sin_cobertura", "demasiado_grandes", "ficheros_con_error"]

#: código (sin letra) → (nombre bandit, nombre ruff, categoría, importante). Los nombres se comprueban contra la
#: versión instalada antes de escanear: un código que cambió de significado da «parciales» (3).
TABLA = {
    "101": ("assert_used", "assert", "sin_categoria", False),
    "102": ("exec_used", "exec", "C4", True),
    "103": ("set_bad_file_permissions", "bad-file-permissions", "sin_categoria", False),
    "104": ("hardcoded_bind_all_interfaces", "hardcoded-bind-all-interfaces", "sin_categoria", False),
    "105": ("hardcoded_password_string", "hardcoded-password-string", "C5", True),
    "106": ("hardcoded_password_funcarg", "hardcoded-password-argument", "C5", True),
    "107": ("hardcoded_password_default", "hardcoded-password-parameter-default", "C5", True),
    "108": ("hardcoded_tmp_directory", "hardcoded-temp-file", "sin_categoria", False),
    "110": ("try_except_pass", "try-except-pass", "sin_categoria", False),
    "112": ("try_except_continue", "try-except-continue", "sin_categoria", False),
    "113": ("request_without_timeout", "request-without-timeout", "sin_categoria", False),
    "201": ("flask_debug_true", "flask-debug-true", "F1", True),
    "202": ("tarfile_unsafe_members", "tarfile-unsafe-members", "C12", True),
    "301": ("pickle", "suspicious-pickle-usage", "C3", True),
    "302": ("marshal", "suspicious-marshal-usage", "C3", True),
    "303": ("md5", "suspicious-insecure-hash-usage", "C7", True),
    "304": ("ciphers", "suspicious-insecure-cipher-usage", "C7", True),
    "305": ("cipher_modes", "suspicious-insecure-cipher-mode-usage", "C7", True),
    "306": ("mktemp_q", "suspicious-mktemp-usage", "sin_categoria", False),
    "307": ("eval", "eval", "C4", True),
    "308": ("mark_safe", "suspicious-mark-safe-usage", "D3", True),
    "310": ("urllib_urlopen", "suspicious-url-open-usage", "C9", True),
    "311": ("random", "suspicious-non-cryptographic-random-usage", "C7", True),
    "312": ("telnetlib", "suspicious-telnetlib-usage", "sin_categoria", False),
    "313": ("xml_bad_cElementTree", "suspicious-xmlc-element-tree-usage", "C10", True),
    "314": ("xml_bad_ElementTree", "suspicious-xml-element-tree-usage", "C10", True),
    "315": ("xml_bad_expatreader", "suspicious-xml-expat-reader-usage", "C10", True),
    "316": ("xml_bad_expatbuilder", "suspicious-xml-expat-builder-usage", "C10", True),
    "317": ("xml_bad_sax", "suspicious-xml-sax-usage", "C10", True),
    "318": ("xml_bad_minidom", "suspicious-xml-mini-dom-usage", "C10", True),
    "319": ("xml_bad_pulldom", "suspicious-xml-pull-dom-usage", "C10", True),
    "321": ("ftplib", "suspicious-ftplib-usage", "sin_categoria", False),
    "323": ("unverified_context", "suspicious-unverified-context-usage", "C8", True),
    "324": ("hashlib_insecure_functions", "hashlib-insecure-hash-function", "C7", True),
    "403": ("import_pickle", "suspicious-pickle-import", "C3", False),
    "404": ("import_subprocess", "suspicious-subprocess-import", "C2", False),
    "501": ("request_with_no_cert_validation", "request-with-no-cert-validation", "C8", True),
    "502": ("ssl_with_bad_version", "ssl-insecure-version", "C8", True),
    "503": ("ssl_with_bad_defaults", "ssl-with-bad-defaults", "C8", True),
    "504": ("ssl_with_no_version", "ssl-with-no-version", "C8", True),
    "505": ("weak_cryptographic_key", "weak-cryptographic-key", "C7", True),
    "506": ("yaml_load", "unsafe-yaml-load", "C3", True),
    "507": ("ssh_no_host_key_verification", "ssh-no-host-key-verification", "C8", True),
    "601": ("paramiko_calls", "paramiko-call", "C2", True),
    "602": ("subprocess_popen_with_shell_equals_true", "subprocess-popen-with-shell-equals-true", "C2", True),
    "603": ("subprocess_without_shell_equals_true", "subprocess-without-shell-equals-true", "C2", False),
    "604": ("any_other_function_with_shell_equals_true", "call-with-shell-equals-true", "C2", True),
    "605": ("start_process_with_a_shell", "start-process-with-a-shell", "C2", True),
    "606": ("start_process_with_no_shell", "start-process-with-no-shell", "C2", False),
    "607": ("start_process_with_partial_path", "start-process-with-partial-path", "C2", False),
    "608": ("hardcoded_sql_expressions", "suspicious-sql-string-construction", "C1", True),
    "609": ("linux_commands_wildcard_injection", "unix-command-wildcard-injection", "C2", True),
    "610": ("django_extra_used", "django-extra", "D4", True),
    "611": ("django_rawsql_used", "django-raw-sql", "D4", True),
    "701": ("jinja2_autoescape_false", "jinja2-autoescape-false", "F4", True),
    "702": ("use_of_mako_templates", "mako-templates", "F4", True),
    "703": ("django_mark_safe", None, "D3", True),
    "704": ("markupsafe_markup_xss", "unsafe-markup-use", "C23", True),
}
#: categorías de las reglas de terceros por las palabras de su id (en orden: la primera que casa)
PALABRAS = [
    (r"csrf", None), (r"xxe|\bxml|lxml|etree|minidom|expat|\bsax\b", "C10"),
    (r"pickle|marshal|yaml.?load|unsafe.?yaml|deserializ|shelve|dill|jsonpickle", "C3"),
    (r"jwt", "A4"), (r"cors", None), (r"debug", None),
    (r"ssti|template.?string|render.?template.?string|autoescape|jinja", None),
    (r"mark.?safe|safestring|html.?safe|\bsafe\b|markup|xss|unescaped|raw.?html|format.?html", None),
    (r"\beval\b|\bexec\b|code.?injection|\bcompile\b", "C4"),
    (r"\bsql|raw.?query|\braw\b|\bextra\b|executemany|cursor", None),
    (r"subprocess|os.?system|command|\bshell\b|popen|spawn", "C2"),
    (r"verify|cert|\bssl\b|\btls\b|insecure.?transport", "C8"),
    (r"ssrf|tainted.?url|urlopen|request.?data|requests", "C9"),
    (r"md5|sha1|insecure.?hash|weak.?hash|crypto|cipher|random|\bdes\b|rc4|\becb\b", "C7"),
    (r"path.?traversal|traversal|send.?file|sendfile|file.?path|zip.?slip|tarfile", "C12"),
    (r"secret|password|hardcoded|credential|api.?key|clave|contrase|secreto|credencial", "C5"),
    (r"open.?redirect|redirect", "D-M5"), (r"cookie", "C17"),
    (r"allowany|permission", "D6"), (r"openapi|docs.?url", "A6"),
    (r"data.?upload|max.?content", None),
]


# ----------------------------------------------------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------------------------------------------------
def ejecutables() -> dict:
    """Dónde está cada escáner: junto al Python que ejecuta este guion (el venv de las herramientas)."""
    scripts = Path(sys.executable).parent
    exe = ".exe" if os.name == "nt" else ""
    return {"python": sys.executable, "ruff": str(scripts / f"ruff{exe}"), "semgrep": str(scripts / f"semgrep{exe}")}


def marco_de(rel: str) -> str | None:
    t = rel.lower()
    for m in ("django", "flask", "fastapi"):
        if m in t:
            return m
    return None


def categoria_por_palabras(texto: str) -> str:
    t = texto.lower().replace("_", "-")
    m = marco_de(t)
    for patron, cat in PALABRAS:
        if not re.search(patron, t):
            continue
        if cat:
            return cat
        if patron == "csrf":
            return {"django": "D2", "flask": "F3", "fastapi": "A7"}.get(m, "D2")
        if patron == "cors":
            return "A2" if m == "fastapi" else "C19"
        if patron == "debug":
            return {"django": "D1", "flask": "F1", "fastapi": "A1"}.get(m, "C18")
        if patron.startswith("ssti"):
            return "F4" if m != "django" else "D3"
        if patron.startswith("mark"):
            return "D3" if m == "django" else ("F4" if m == "flask" else "C23")
        if patron.startswith(r"\bsql"):
            return "D4" if m == "django" and re.search(r"\braw\b|\bextra\b|rawsql", t) else "C1"
        if patron.startswith("data"):
            return "D8" if m == "django" else "F7"
    return "sin_categoria"


def nivel_sarif(resultado: dict, reglas: dict, indice_regla: dict | None = None) -> tuple[str, str]:
    """Severidad de un resultado SARIF como dice la especificación: el del resultado, si no el de la regla
    (defaultConfiguration.level), si no «warning». Devuelve (nivel, de dónde salió)."""
    if isinstance(resultado.get("level"), str):
        return resultado["level"], "resultado"
    regla = None
    rid = resultado.get("ruleId")
    if rid is not None and rid in reglas:
        regla = reglas[rid]
    elif isinstance(resultado.get("ruleIndex"), int) and indice_regla is not None:
        regla = indice_regla.get(resultado["ruleIndex"])
    nivel = ((regla or {}).get("defaultConfiguration") or {}).get("level")
    if isinstance(nivel, str):
        return nivel, "regla"
    return "warning", "valor por defecto de SARIF"


def version_de(orden: list[str], env: dict | None = None) -> str:
    try:
        p = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                           env=env)
        txt = (p.stdout or p.stderr).strip().splitlines()
        return txt[0].strip() if txt else f"(sin versión: código {p.returncode})"
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"(no se pudo pedir la versión: {type(e).__name__})"


def lanzar(orden: list[str], cwd: Path, env: dict, tope: float, stdout_a: Path | None = None) -> dict:
    t0 = time.time()
    try:
        if stdout_a is not None:
            with open(stdout_a, "w", encoding="utf-8", newline="\n") as f:
                p = subprocess.run(orden, cwd=str(cwd), env=env, stdout=f, stderr=subprocess.PIPE, text=True,
                                   encoding="utf-8", errors="replace", timeout=tope)
            salida = None
        else:
            p = subprocess.run(orden, cwd=str(cwd), env=env, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=tope)
            salida = p.stdout
        return {"codigo": p.returncode, "stdout": salida, "stderr": p.stderr, "segundos": round(time.time() - t0, 1)}
    except FileNotFoundError as e:
        return {"codigo": None, "error": f"no está: {e.filename or orden[0]}", "segundos": 0}
    except subprocess.TimeoutExpired:
        return {"codigo": None, "error": f"agotó el tope de {tope:g} s", "segundos": round(time.time() - t0, 1)}
    except OSError as e:
        return {"codigo": None, "error": f"{type(e).__name__}: {e}", "segundos": 0}


def orden_visible(orden: list[str], raiz: Path, salida: Path, recursos: Path | None) -> list[str]:
    """La orden tal cual, con las rutas de la máquina sustituidas por marcadores (para el informe y el banco)."""
    out = []
    for x in orden:
        y = str(x)
        for ruta, marca in ((salida, "<salida>"), (raiz, "<raiz>"), (recursos, "<recursos>"), (SKILL, "<skill>"),
                            (Path(sys.executable).parent, "<venv>")):
            if ruta is None:
                continue
            for forma in {str(ruta), ruta.as_posix()}:
                if forma and forma in y:
                    y = y.replace(forma, marca)
        out.append(y)
    return out


SECRETOS = ("C5", "C6", "F2")


def tapar_literales(texto):
    """Los literales entre comillas de un texto de aviso (bandit pone ahí la contraseña que encontró)."""
    if not isinstance(texto, str):
        return texto
    return re.sub(r"(['\"])(?:(?!\1).)*\1", r"\1<omitido>\1", texto)


def limpiar_crudo_bandit(crudo: Path, d: dict) -> None:
    """La salida cruda de bandit, sin el código ni el literal de los avisos de secretos."""
    cambiado = False
    for res in d.get("results", []):
        fila = TABLA.get(str(res.get("test_id", ""))[1:])
        if fila and fila[2] in SECRETOS:
            res["code"] = "<omitido: aviso de secreto>"
            res["issue_text"] = tapar_literales(res.get("issue_text"))
            cambiado = True
    if cambiado:
        cs.escribir_json(crudo, d)


def quitar_fragmentos_sarif(sa: Path, s: dict) -> None:
    """El SARIF de semgrep copia la línea de código de cada resultado (snippet): puede llevar un secreto escrito.
    Se quita; fichero y línea bastan."""
    cambiado = False
    for run in s.get("runs", []):
        for res in run.get("results", []):
            for loc in res.get("locations", []):
                region = (loc.get("physicalLocation") or {}).get("region") or {}
                if "snippet" in region:
                    del region["snippet"]
                    cambiado = True
    if cambiado:
        cs.escribir_json(sa, s)


class Estado:
    """Lo que se va sabiendo: las seis listas del contrato 4, los escáneres y los hallazgos."""

    def __init__(self, raiz: Path, salida: Path, recursos: Path | None):
        self.raiz, self.salida, self.recursos = raiz, salida, recursos
        self.listas = {k: [] for k in LISTAS}
        self.escaneres: dict[str, dict] = {}
        self.hallazgos: list[dict] = []
        self.descartados: list[dict] = []
        self.notas: list[str] = []

    def anotar(self, lista: str, escaner: str, que: str, **extra):
        self.listas[lista].append({"escaner": escaner, "que": que, **extra})

    def ver(self, orden):
        return orden_visible(orden, self.raiz, self.salida, self.recursos)

    def poner(self, h: dict, importante: bool, todo: bool):
        h["importante"] = bool(importante)
        (self.hallazgos if importante or todo else self.descartados).append(h)


def cobertura(est: Estado, escaner: str, esperados: list[str], leidos: set[str], tamanos: dict[str, int],
              limite: int | None = None) -> dict:
    """Compara los ficheros que se esperaba leer con los que el escáner dice que leyó."""
    claves = {cs.clave(x) for x in leidos}
    faltan = [f for f in esperados if cs.clave(f) not in claves]
    if esperados and not leidos:
        est.anotar("sin_cobertura", escaner, f"no leyó ningún fichero de {len(esperados)} esperados")
    else:
        for f in faltan:
            if limite is not None and tamanos.get(f, 0) > limite:
                est.anotar("demasiado_grandes", escaner, f, bytes=tamanos.get(f))
            else:
                est.anotar("saltados", escaner, f"no leyó {f}")
    esperados_c = {cs.clave(x) for x in esperados}
    return {"esperados": len(esperados), "leidos": len(leidos), "faltan": len(faltan),
            "fuera_de_lo_previsto": sorted(x for x in leidos if cs.clave(x) not in esperados_c)[:50]}


# ----------------------------------------------------------------------------------------------------------------
# bandit
# ----------------------------------------------------------------------------------------------------------------
def comprobar_tabla_bandit(py: str) -> list[str]:
    codigo = ("import json;from bandit.core import extension_loader as e;m=e.MANAGER;"
              "d={k:v.name for k,v in m.plugins_by_id.items()};d.update({k:v['name'] for k,v in m.blacklist_by_id.items()});"
              "print(json.dumps(d))")
    p = subprocess.run([py, "-c", codigo], capture_output=True, text=True, encoding="utf-8", timeout=120)
    if p.returncode != 0:
        return [f"no se pudo listar los tests de bandit: {p.stderr.strip()[-200:]}"]
    instalados = json.loads(p.stdout)
    return [f"B{c}: la tabla dice «{b}» y bandit instalado dice «{instalados.get('B' + c)}»"
            for c, (b, _, _, _) in TABLA.items() if b is not None and instalados.get("B" + c) != b]


def correr_bandit(est: Estado, ex: dict, env: dict, tope: float, todo: bool, enum: dict, tamanos: dict):
    crudo = est.salida / "crudo" / "bandit.json"
    globs = []
    for g in cs.globs_excluidos(enum["excluidos"]):
        globs += [f"*/{g}/*", f"*\\{g.replace('/', chr(92))}\\*"]
    orden = [ex["python"], "-m", "bandit", "-r", ".", "-f", "json", "-o", str(crudo), "-q", "-x", ",".join(globs)]
    if SIN_SUPRESIONES:
        orden.append("--ignore-nosec")
    v = version_de([ex["python"], "-m", "bandit", "--version"], env)
    m = re.search(r"\d+\.\d+(\.\d+)?", v)
    info = {"orden": est.ver(orden), "version": f"bandit {m.group(0)}" if m else v}
    est.escaneres["bandit"] = info
    malos = comprobar_tabla_bandit(ex["python"])
    for m in malos:
        est.anotar("parciales", "bandit", f"tabla de códigos: {m}")
    r = lanzar(orden, est.raiz, env, tope)
    info.update({"codigo_salida": r["codigo"], "segundos": r["segundos"]})
    if r["codigo"] not in (0, 1) or not crudo.exists():
        est.anotar("fallidos", "bandit", r.get("error") or f"salió con {r['codigo']}: {(r.get('stderr') or '')[-300:]}")
        return
    try:
        d = json.loads(crudo.read_text(encoding="utf-8"))
    except ValueError as e:
        est.anotar("fallidos", "bandit", f"JSON ilegible: {e}")
        return
    for e in d.get("errors", []):
        est.anotar("ficheros_con_error", "bandit", cs.rel_posix(e.get("filename", ""), est.raiz),
                   motivo=e.get("reason"))
    limpiar_crudo_bandit(crudo, d)
    leidos = {cs.rel_posix(k, est.raiz) for k in d.get("metrics", {}) if k != "_totals"}
    errores = {cs.clave(cs.rel_posix(e.get("filename", ""), est.raiz)) for e in d.get("errors", [])}
    leidos_ok = {x for x in leidos if cs.clave(x) not in errores}
    info["cobertura"] = cobertura(est, "bandit", [f for f in enum["py"] if cs.clave(f) not in errores], leidos_ok,
                                  tamanos)
    for res in d.get("results", []):
        tid = str(res.get("test_id", ""))
        fila = TABLA.get(tid[1:])
        cat = fila[2] if fila else "sin_categoria"
        sev, conf = res.get("issue_severity"), res.get("issue_confidence")
        importante = (fila[3] if fila else False) or (sev in ("MEDIUM", "HIGH") and conf in ("MEDIUM", "HIGH"))
        extracto = {k: res.get(k) for k in ("test_id", "test_name", "issue_text", "issue_severity",
                                             "issue_confidence", "issue_cwe", "line_number", "line_range")}
        if cat in SECRETOS:
            extracto["issue_text"] = tapar_literales(extracto.get("issue_text"))
        else:
            extracto["code"] = res.get("code")
        h = cs.hallazgo(tid, "bandit", None, cs.rel_posix(res.get("filename", ""), est.raiz),
                        int(res.get("line_number") or 0), cat, info["orden"], info["version"],
                        json.dumps(extracto, ensure_ascii=False), severidad=sev, confianza=conf)
        est.poner(h, importante, todo)


# ----------------------------------------------------------------------------------------------------------------
# ruff
# ----------------------------------------------------------------------------------------------------------------
def comprobar_tabla_ruff(ruff: str, env: dict) -> list[str]:
    p = subprocess.run([ruff, "rule", "--all", "--output-format", "json"], capture_output=True, text=True,
                       encoding="utf-8", timeout=120, env=env)
    if p.returncode != 0:
        return [f"no se pudo listar las reglas de ruff: {p.stderr.strip()[-200:]}"]
    instaladas = {r.get("code"): r for r in json.loads(p.stdout) if r.get("code")}
    malos = []
    for c, (_, nombre, _, _) in TABLA.items():
        if nombre is None:
            continue
        r = instaladas.get("S" + c)
        estado = r and r.get("status")
        if r is None or r.get("name") != nombre:
            malos.append(f"S{c}: la tabla dice «{nombre}» y ruff instalado dice «{r and r.get('name')}»")
        elif isinstance(estado, dict) and "Removed" in estado or estado == "Removed":
            malos.append(f"S{c}: retirada en esta versión de ruff")
    return malos


def correr_ruff(est: Estado, ex: dict, env: dict, tope: float, todo: bool, enum: dict, tamanos: dict):
    excl = ",".join(cs.globs_excluidos(enum["excluidos"]))
    orden = [ex["ruff"], "check", "--select", "S", "--output-format", "json", "--no-cache", "--isolated",
             "--no-respect-gitignore", "--exclude", excl, "--exit-zero", "."]
    if SIN_SUPRESIONES:
        orden.insert(-1, "--ignore-noqa")
    info = {"orden": est.ver(orden), "version": version_de([ex["ruff"], "--version"], env)}
    est.escaneres["ruff"] = info
    if not Path(ex["ruff"]).exists():
        est.anotar("fallidos", "ruff", f"no está: {ex['ruff']}")
        return
    for m in comprobar_tabla_ruff(ex["ruff"], env):
        est.anotar("parciales", "ruff", f"tabla de códigos: {m}")
    crudo = est.salida / "crudo" / "ruff.json"
    r = lanzar(orden, est.raiz, env, tope, stdout_a=crudo)
    info.update({"codigo_salida": r["codigo"], "segundos": r["segundos"]})
    if r["codigo"] != 0:
        est.anotar("fallidos", "ruff", r.get("error") or f"salió con {r['codigo']}: {(r.get('stderr') or '')[-300:]}")
        return
    try:
        d = json.loads(crudo.read_text(encoding="utf-8") or "[]")
    except ValueError as e:
        est.anotar("fallidos", "ruff", f"JSON ilegible: {e}")
        return
    orden_cob = orden[:-1] + ["--show-files", "."]
    orden_cob.remove("--output-format")
    orden_cob.remove("json")
    if "--ignore-noqa" in orden_cob:          # --show-files no admite --ignore-noqa (sale con 2)
        orden_cob.remove("--ignore-noqa")
    rc = lanzar(orden_cob, est.raiz, env, tope)
    info["orden_cobertura"] = est.ver(orden_cob)
    if rc["codigo"] != 0:
        est.anotar("fallidos", "ruff", f"la pasada de cobertura (--show-files) salió con {rc['codigo']}")
        return
    leidos = {cs.rel_posix(x.strip(), est.raiz) for x in (rc["stdout"] or "").splitlines() if x.strip()}
    rotos = set()
    for res in d:
        codigo = res.get("code") or ""
        fichero = cs.rel_posix(res.get("filename", ""), est.raiz)
        if not re.fullmatch(r"S\d+", codigo):
            if cs.clave(fichero) not in rotos:
                rotos.add(cs.clave(fichero))
                est.anotar("ficheros_con_error", "ruff", fichero, motivo=f"{codigo or 'sin código'}: {res.get('message')}")
            continue
        fila = TABLA.get(codigo[1:])
        cat = fila[2] if fila else "sin_categoria"
        extracto = {k: res.get(k) for k in ("code", "message", "location", "url")}
        h = cs.hallazgo(codigo, "ruff", None, fichero, int((res.get("location") or {}).get("row") or 0), cat,
                        info["orden"], info["version"], json.dumps(extracto, ensure_ascii=False))
        est.poner(h, fila[3] if fila else False, todo)
    info["cobertura"] = cobertura(est, "ruff", [f for f in enum["py"] if cs.clave(f) not in rotos],
                                  {x for x in leidos if x.endswith(".py") and cs.clave(x) not in rotos}, tamanos)


# ----------------------------------------------------------------------------------------------------------------
# semgrep
# ----------------------------------------------------------------------------------------------------------------
def entorno_semgrep(base: dict, estado: Path) -> dict:
    # SEMGREP_SETTINGS_FILE apunta a una CARPETA: semgrep 1.189 reescribe su fichero de ajustes al arrancar cada hilo
    # y en Windows la lectura choca con ese os.replace (PermissionError sin capturar en --test). Con una carpeta no lo
    # lee nunca y el guardado falla por su lado, capturado (deja settings*.yml sueltos aquí, que se borran).
    (estado / "ajustes").mkdir(parents=True, exist_ok=True)
    return dict(base, SEMGREP_ENABLE_VERSION_CHECK="0", SEMGREP_SEND_METRICS="off",
                SEMGREP_SETTINGS_FILE=str(estado / "ajustes"), SEMGREP_LOG_FILE=str(estado / "semgrep.log"),
                SEMGREP_VERSION_CACHE_PATH=str(estado / "version_cache"))


RE_FRAMEWORK = {"django": re.compile(r"^\s*(from|import)\s+django\b", re.M),
                "flask": re.compile(r"^\s*(from|import)\s+flask\b", re.M),
                "fastapi": re.compile(r"^\s*(from|import)\s+(fastapi|starlette)\b", re.M)}


def frameworks_del_proyecto(raiz: Path) -> set:
    """Los frameworks que importa el código del proyecto (fuera de entornos virtuales y carpetas excluidas)."""
    vistos = set()
    for rel in cs.enumerar(raiz)["py"]:
        try:
            texto = (raiz / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for fw, rx in RE_FRAMEWORK.items():
            if fw not in vistos and rx.search(texto):
                vistos.add(fw)
        if len(vistos) == len(RE_FRAMEWORK):
            break
    return vistos


def filtrar_por_framework(elegidos: list[str], mapa: dict, detectados: set) -> tuple[list, list]:
    """(los que corren, [{conjunto, motivo}] de los que no aplican). Sin framework reconocido, corren todos."""
    if not detectados or not mapa:
        return list(elegidos), []
    corren, fuera = [], []
    for c in elegidos:
        fw = mapa.get(c)
        if fw and fw not in detectados:
            fuera.append({"conjunto": c, "motivo": f"el proyecto no usa {fw} (usa {', '.join(sorted(detectados))})"})
        else:
            corren.append(c)
    return corren, fuera


NO_APLICAN: list = []


def conjuntos_a_correr(est: Estado, elegidos: list[str]) -> list[dict]:
    """[{nombre, cwd, rutas}] para «propias» y cada conjunto de terceros elegido que exista en recursos.json."""
    out = [{"nombre": "propias", "cwd": SKILL, "rutas": ["reglas"], "quitar": "reglas."}]
    datos = {}
    if est.recursos is not None and (est.recursos / "recursos.json").exists():
        try:
            datos = cs.leer_config(est.recursos / "recursos.json")
        except ValueError as e:
            est.notas.append(f"recursos.json ilegible: {e}")
    for nombre in elegidos:
        c = (datos.get("conjuntos") or {}).get(nombre)
        if c is None:
            est.anotar("fallidos", "semgrep", f"conjunto {nombre}: no está descargado (recursos.json de "
                       f"{'<recursos>' if est.recursos else 'ninguna carpeta: falta --recursos'})")
            continue
        if not c.get("rutas"):
            est.anotar("fallidos", "semgrep", f"conjunto {nombre}: {c.get('motivo') or 'sin reglas'}")
            continue
        fuente = (datos.get("recursos") or {}).get(c["fuente"], {})
        cwd = est.recursos / (fuente.get("ruta") or f"semgrep/{c['fuente']}")
        faltan = [r for r in c["rutas"] if not (cwd / r).is_dir()]
        if faltan:
            est.anotar("fallidos", "semgrep", f"conjunto {nombre}: faltan las carpetas {faltan}")
            continue
        if not c.get("comprobado"):
            est.anotar("parciales", "semgrep", f"conjunto {nombre}: no se comprobó que sus reglas cargan "
                       f"({c.get('motivo')})")
        out.append({"nombre": nombre, "cwd": cwd, "rutas": c["rutas"], "quitar": "",
                    "commit": fuente.get("commit"), "licencia": fuente.get("licencia"),
                    "excluidas_al_preparar": c.get("excluidas", [])})
    return out


def importante_semgrep(sev: str | None, meta: dict, propias: bool) -> bool:
    if propias:
        return True
    cat = str(meta.get("category") or "security").lower()
    conf = str(meta.get("confidence") or "").upper()
    imp = str(meta.get("impact") or "").upper()
    if cat != "security" or conf == "LOW" or imp == "LOW":
        return False
    return (sev or "").upper() != "INFO" or imp in ("MEDIUM", "HIGH")


def correr_semgrep(est: Estado, ex: dict, env: dict, tope: float, todo: bool, enum: dict, tamanos: dict,
                   elegidos: list[str]):
    version = version_de([ex["semgrep"], "--version"], entorno_semgrep(env, est.salida / "crudo" / "semgrep_estado"))
    info = {"version": version, "conjuntos": {}}
    est.escaneres["semgrep"] = info
    if not Path(ex["semgrep"]).exists():
        est.anotar("fallidos", "semgrep", f"no está: {ex['semgrep']}")
        return
    excl = cs.globs_excluidos(enum["excluidos"])
    # medido con semgrep 1.189: un .py con error de sintaxis se analiza a medias (tree-sitter se recupera) y el JSON
    # no lo dice; solo el resumen de texto pone «Partially analyzed», sin el fichero. Se mide aquí con ast.
    no_parsean = []
    for f in enum["py"]:
        try:
            ast.parse((est.raiz / f).read_bytes(), filename=f)
        except (SyntaxError, ValueError) as e:
            no_parsean.append(f)
            est.anotar("ficheros_con_error", "semgrep", f, motivo=f"no parsea con Python {sys.version.split()[0]} "
                       f"({type(e).__name__}: {e}); semgrep lo analiza a medias sin avisar")
    for c in conjuntos_a_correr(est, elegidos):
        nombre = c["nombre"]
        ficha = re.sub(r"[^\w.-]+", "_", nombre)
        js = est.salida / "crudo" / f"semgrep_{ficha}.json"
        sa = est.salida / "crudo" / f"semgrep_{ficha}.sarif"
        orden = [ex["semgrep"], "scan", "--metrics=off", "--disable-version-check", "--json", "--output", str(js),
                 "--sarif-output", str(sa), "--quiet", "--no-git-ignore", "--x-ignore-semgrepignore-files",
                 "--max-target-bytes", str(cs.MAX_BYTES), "--timeout", "30", "--timeout-threshold", "0"]
        if SIN_SUPRESIONES:
            orden.append("--disable-nosem")
        for g in excl:
            orden += ["--exclude", g]
        for r in c["rutas"]:
            orden += ["--config", r]
        orden.append(str(est.raiz))
        ic = {"orden": est.ver(orden), "commit": c.get("commit"), "licencia": c.get("licencia"),
              "excluidas_al_preparar": c.get("excluidas_al_preparar", [])}
        info["conjuntos"][nombre] = ic
        r = lanzar(orden, c["cwd"], entorno_semgrep(env, est.salida / "crudo" / "semgrep_estado"), tope)
        ic.update({"codigo_salida": r["codigo"], "segundos": r["segundos"]})
        if r["codigo"] is None or not js.exists():
            est.anotar("fallidos", "semgrep", f"conjunto {nombre}: " + (r.get("error") or
                       f"salió con {r['codigo']} sin JSON: {(r.get('stderr') or '')[-300:]}"))
            continue
        try:
            d = json.loads(js.read_text(encoding="utf-8"))
        except ValueError as e:
            est.anotar("fallidos", "semgrep", f"conjunto {nombre}: JSON ilegible ({e})")
            continue
        if r["codigo"] not in (0, 1, 2):
            est.anotar("fallidos", "semgrep", f"conjunto {nombre}: salió con {r['codigo']}")
            continue
        rotos = {cs.clave(f) for f in no_parsean}
        for e in d.get("errors", []):
            tipo = str(e.get("type"))
            if e.get("rule_id") or "rule" in tipo.lower():
                est.anotar("parciales", "semgrep", f"conjunto {nombre}: regla {e.get('rule_id')} no compiló",
                           error=str(e.get("message", ""))[:300])
            elif e.get("path"):
                f = cs.rel_posix(e["path"], est.raiz)
                rotos.add(cs.clave(f))
                est.anotar("ficheros_con_error", "semgrep", f, conjunto=nombre, motivo=f"{tipo}: "
                           + str(e.get("message", ""))[:200])
            else:
                est.anotar("parciales", "semgrep", f"conjunto {nombre}: error sin fichero ni regla: {tipo}",
                           error=str(e.get("message", ""))[:300])
        leidos = {cs.rel_posix(x, est.raiz) for x in (d.get("paths") or {}).get("scanned", [])}
        esperados = [f for f in enum["py"] if cs.clave(f) not in rotos]
        ic["cobertura"] = cobertura(est, f"semgrep:{nombre}", esperados,
                                    {x for x in leidos if x.endswith(".py") and cs.clave(x) not in rotos}, tamanos,
                                    limite=cs.MAX_BYTES)
        if nombre == "propias":
            plant = [p for p in enum["plantillas"] if cs.clave(p) not in rotos]
            ic["cobertura_plantillas"] = cobertura(est, "semgrep:propias(plantillas)", plant,
                                                   {x for x in leidos if cs.clave(x) in {cs.clave(p) for p in plant}},
                                                   tamanos, limite=cs.MAX_BYTES)
        # severidad desde el SARIF: resultado → regla → «warning»
        niveles = {}
        try:
            s = json.loads(sa.read_text(encoding="utf-8"))
            quitar_fragmentos_sarif(sa, s)
            for run in s.get("runs", []):
                lista = ((run.get("tool") or {}).get("driver") or {}).get("rules") or []
                reglas = {x.get("id"): x for x in lista}
                indice = dict(enumerate(lista))
                for res in run.get("results", []):
                    loc = ((res.get("locations") or [{}])[0].get("physicalLocation") or {})
                    uri = (loc.get("artifactLocation") or {}).get("uri", "")
                    linea = (loc.get("region") or {}).get("startLine")
                    niveles[(res.get("ruleId"), cs.clave(cs.rel_posix(uri, est.raiz)), linea)] = \
                        nivel_sarif(res, reglas, indice)
        except (OSError, ValueError) as e:
            est.anotar("parciales", "semgrep", f"conjunto {nombre}: SARIF ilegible ({e}); severidad sin leer")
        for res in d.get("results", []):
            cid = str(res.get("check_id", ""))
            regla = cid[len(c["quitar"]):] if c["quitar"] and cid.startswith(c["quitar"]) else cid
            fichero = cs.rel_posix(res.get("path", ""), est.raiz)
            linea = int((res.get("start") or {}).get("line") or 0)
            extra = res.get("extra") or {}
            meta = extra.get("metadata") or {}
            nivel = niveles.get((cid, cs.clave(fichero), linea))
            cat = meta.get("categoria") if nombre == "propias" and meta.get("categoria") else \
                categoria_por_palabras(cid + " " + " ".join(map(str, meta.get("cwe", []) if isinstance(meta.get("cwe"), list) else [meta.get("cwe") or ""])))
            extracto = {"check_id": cid, "severity": extra.get("severity"), "message": extra.get("message"),
                        "metadata": {k: meta.get(k) for k in ("category", "confidence", "impact", "likelihood",
                                                              "cwe", "categoria") if k in meta},
                        "start": res.get("start"), "end": res.get("end")}
            h = cs.hallazgo(regla, "semgrep", nombre, fichero, linea, cat, ic["orden"], version,
                            json.dumps(extracto, ensure_ascii=False), severidad=extra.get("severity"),
                            severidad_sarif=nivel[0] if nivel else None, severidad_sarif_de=nivel[1] if nivel else None,
                            confianza=meta.get("confidence"), impacto=meta.get("impact"))
            if nivel is None:
                est.notas.append(f"semgrep {nombre}: {regla} en {fichero}:{linea} sin resultado SARIF a juego")
            est.poner(h, importante_semgrep(extra.get("severity"), meta, nombre == "propias"), todo)


# ----------------------------------------------------------------------------------------------------------------
# detect-secrets (su biblioteca, en un subproceso con PYTHONUTF8=1)
# ----------------------------------------------------------------------------------------------------------------
def interno_secretos(raiz: str, lista: str) -> int:
    """Modo interno: escanea los ficheros de la lista y escribe en stdout un JSON sin secretos ni huellas."""
    from detect_secrets.core import scan
    from detect_secrets.settings import default_settings, get_settings
    ficheros = json.loads(Path(lista).read_text(encoding="utf-8"))
    out = {"ficheros": [], "filtrados": [], "binarios": [], "errores": [], "resultados": []}
    with default_settings():
        filtros = list(get_settings().filters)
        if any("verification" in f for f in filtros):
            print(json.dumps({"error": "hay un filtro de verificación por red activo: no se escanea"}))
            return 4
        for rel in ficheros:
            f = os.path.join(raiz, rel)
            if scan._is_filtered_out(required_filter_parameters=["filename"], filename=f):  # noqa: SLF001
                out["filtrados"].append(rel)
                continue
            try:
                datos = Path(f).read_bytes()
            except OSError as e:
                out["errores"].append({"fichero": rel, "motivo": f"{type(e).__name__}: {e}"})
                continue
            try:
                datos.decode("utf-8")
            except UnicodeDecodeError:
                if b"\0" in datos[:8192]:
                    out["binarios"].append(rel)
                else:
                    out["errores"].append({"fichero": rel, "motivo": "no es UTF-8: detect-secrets lo saltaría"})
                continue
            out["ficheros"].append(rel)
            for s in scan.scan_file(f):
                out["resultados"].append({"fichero": rel, "linea": s.line_number, "tipo": s.type})
    print(json.dumps(out, ensure_ascii=False))
    return 0


def correr_detect_secrets(est: Estado, ex: dict, env: dict, tope: float, todo: bool, enum: dict, tamanos: dict):
    lista = est.salida / "crudo" / "detect_secrets_ficheros.json"
    cs.escribir_json(lista, enum["texto"])
    orden = [ex["python"], str(Path(__file__).resolve()), "--interno-secretos", str(est.raiz), str(lista)]
    info = {"orden": est.ver(orden), "version": "detect-secrets " + version_de(
        [ex["python"], "-c", "import importlib.metadata as m;print(m.version('detect-secrets'))"], env)}
    est.escaneres["detect-secrets"] = info
    crudo = est.salida / "crudo" / "detect_secrets.json"
    r = lanzar(orden, est.raiz, dict(env, PYTHONUTF8="1", PYTHONIOENCODING="utf-8"), tope, stdout_a=crudo)
    info.update({"codigo_salida": r["codigo"], "segundos": r["segundos"]})
    if r["codigo"] != 0:
        est.anotar("fallidos", "detect-secrets", r.get("error") or f"salió con {r['codigo']}: "
                   f"{(r.get('stderr') or '')[-300:]}")
        return
    try:
        d = json.loads(crudo.read_text(encoding="utf-8"))
    except ValueError as e:
        est.anotar("fallidos", "detect-secrets", f"JSON ilegible: {e}")
        return
    for e in d["errores"]:
        est.anotar("ficheros_con_error", "detect-secrets", e["fichero"], motivo=e["motivo"])
    info["filtrados_por_detect_secrets"] = d["filtrados"]
    info["binarios"] = len(d["binarios"])
    info["cobertura"] = {"esperados": len(enum["texto"]), "leidos": len(d["ficheros"]),
                         "filtrados": len(d["filtrados"]), "binarios": len(d["binarios"]), "con_error": len(d["errores"])}
    if enum["texto"] and not d["ficheros"]:
        est.anotar("sin_cobertura", "detect-secrets", f"no leyó ningún fichero de {len(enum['texto'])}")
    for s in d["resultados"]:
        h = cs.hallazgo("detect-secrets/" + re.sub(r"\s+", "-", s["tipo"].strip().lower()), "detect-secrets", None,
                        s["fichero"], int(s["linea"]), "C5", info["orden"], info["version"],
                        json.dumps({"tipo": s["tipo"], "fichero": s["fichero"], "linea": s["linea"],
                                    "nota": "el valor y su huella no se guardan"}, ensure_ascii=False))
        est.poner(h, True, todo)


# ----------------------------------------------------------------------------------------------------------------
# osv-scanner
# ----------------------------------------------------------------------------------------------------------------
def normal_paquete(n: str) -> str:
    return re.sub(r"[-_.]+", "-", n).lower()


def requisitos_sin_fijar(texto: str) -> dict[str, tuple[int, str]]:
    """De un requirements.txt: los paquetes sin versión exacta (== o ===), con su línea."""
    out = {}
    for n, linea in enumerate(texto.splitlines(), 1):
        l = linea.split(" #", 1)[0].strip()
        if not l or l.startswith(("#", "-")) or "://" in l:
            continue
        m = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$", l)
        if not m:
            continue
        resto = m.group(3).split(";", 1)[0].strip()
        if not re.fullmatch(r"===?\s*[A-Za-z0-9_.+!-]+", resto) or "*" in resto:
            out[normal_paquete(m.group(1))] = (n, l)
    return out


def linea_paquete(texto: str, paquete: str) -> int:
    objetivo = normal_paquete(paquete)
    for n, linea in enumerate(texto.splitlines(), 1):
        for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", linea):
            if normal_paquete(token) == objetivo:
                return n
    return 0


def correr_osv(est: Estado, ex: dict, env: dict, tope: float, todo: bool, enum: dict, tamanos: dict):
    info = {}
    est.escaneres["osv-scanner"] = info
    datos = {}
    if est.recursos is not None and (est.recursos / "recursos.json").exists():
        datos = cs.leer_config(est.recursos / "recursos.json").get("recursos", {})
    b, base = datos.get("osv-scanner"), datos.get("osv-base-pypi")
    exe = est.recursos / b["ruta"] if b and est.recursos else None
    zipdb = est.recursos / base["ruta"] if base and est.recursos else None
    info["fecha_base"] = base.get("fecha_base") if base else None
    info["base_descargada"] = base.get("fecha_descarga") if base else None
    if exe is None or not exe.exists():
        est.anotar("fallidos", "osv-scanner", "no está el binario (descargar_recursos.py del preparador)")
        return
    if zipdb is None or not zipdb.exists():
        est.anotar("fallidos", "osv-scanner", "no está la base OSV de PyPI: sin ella no se consulta en línea")
        return
    info["version"] = version_de([str(exe), "--version"], env).replace("osv-scanner version:", "osv-scanner").strip()
    if not enum["dependencias"]:
        est.anotar("saltados", "osv-scanner", "no hay ficheros de dependencias (requirements*.txt, *.lock…)")
        return
    crudo = est.salida / "crudo" / "osv.json"
    orden = [str(exe), "scan", "source", "--offline", "--all-packages", "--format", "json", "--output-file",
             str(crudo)]
    for f in enum["dependencias"]:
        orden += ["-L", f]
    info["orden"] = est.ver(orden)
    env_osv = dict(env, OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY=str(est.recursos / "osv"))
    r = lanzar(orden, est.raiz, env_osv, tope)
    info.update({"codigo_salida": r["codigo"], "segundos": r["segundos"]})
    registro = (r.get("stderr") or "") + (r.get("stdout") or "")
    (est.salida / "crudo" / "osv.log").write_text(registro, encoding="utf-8", newline="\n")
    if r["codigo"] not in (0, 1):
        # medido con osv-scanner 2.7.1: sin base sale con 127, pero ESCRIBE un JSON con los paquetes y 0 avisos
        est.anotar("fallidos", "osv-scanner", r.get("error") or f"salió con {r['codigo']}: "
                   + " ".join(registro.strip().splitlines()[-2:])[:300])
        return
    if "local db" not in registro.lower():
        est.anotar("fallidos", "osv-scanner", "no dice que cargó la base local: no se fía de su resultado")
        return
    try:
        d = json.loads(crudo.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        est.anotar("fallidos", "osv-scanner", f"JSON ilegible: {e}")
        return
    vistos = set()
    textos = {f: (est.raiz / f).read_text(encoding="utf-8-sig", errors="replace") for f in enum["dependencias"]}
    sin_fijar = {f: requisitos_sin_fijar(t) for f, t in textos.items() if f.lower().endswith((".txt", ".in"))}
    for res in d.get("results", []):
        fichero = cs.rel_posix((res.get("source") or {}).get("path", ""), est.raiz)
        vistos.add(cs.clave(fichero))
        for p in res.get("packages", []):
            pk = p.get("package") or {}
            nombre = pk.get("name", "")
            nf = sin_fijar.get(fichero, {}).get(normal_paquete(nombre))
            if nf:
                est.anotar("saltados", "osv-scanner", f"{fichero}:{nf[0]}: «{nf[1]}» sin versión fija; osv-scanner "
                           f"supone {pk.get('version')}", fichero=fichero, linea=nf[0])
                continue
            grupos = p.get("groups") or []
            vulns = p.get("vulnerabilities") or []
            if not vulns:
                continue
            linea = linea_paquete(textos.get(fichero, ""), nombre)
            avisos = [{"ids": g.get("ids"), "max_severity": g.get("max_severity")} for g in grupos] or \
                     [{"ids": [v.get("id")]} for v in vulns]
            extracto = {"paquete": nombre, "version": pk.get("version"), "avisos": avisos[:40],
                        "total_avisos": len(vulns)}
            h = cs.hallazgo(f"osv-pypi/{normal_paquete(nombre)}", "osv-scanner", None, fichero, linea or None, "C11",
                            info["orden"], info["version"], json.dumps(extracto, ensure_ascii=False),
                            paquete=nombre, version_paquete=pk.get("version"), avisos=[a["ids"][0] for a in avisos if a.get("ids")])
            if not linea:                       # no es una ausencia: el paquete está, pero no se encontró su línea
                h.pop("ausencia", None)
                h["linea_desconocida"] = True
                h["id"] = h["id"].replace(":ausente", ":sin_linea")
            est.poner(h, True, todo)
    for f in enum["dependencias"]:
        if cs.clave(f) not in vistos:
            est.anotar("sin_cobertura", "osv-scanner", f"{f}: osv-scanner no lo leyó")


# ----------------------------------------------------------------------------------------------------------------
def escanear(raiz: Path, salida: Path, recursos: Path | None, elegidos: list[str], solo: list[str], todo: bool,
             tope: float, ex: dict | None = None, sumidero: bool = True) -> dict:
    ex = ex or ejecutables()
    raiz, salida = raiz.resolve(), salida.resolve()      # sin nombres cortos 8.3 de Windows
    recursos = recursos.resolve() if recursos is not None else None
    salida.mkdir(parents=True, exist_ok=True)
    for viejo in ("escaneo.json", "hallazgos.json", "descartados.json"):
        (salida / viejo).unlink(missing_ok=True)                 # nada de una pasada anterior sobrevive a una caída
    if (salida / "crudo").exists():
        shutil.rmtree(salida / "crudo")
    (salida / "crudo").mkdir(parents=True)
    est = Estado(raiz, salida, recursos)
    t0 = time.time()
    enum = cs.enumerar(raiz)
    tamanos = {f: (raiz / f).stat().st_size for f in enum["texto"]}
    base_env = {k: v for k, v in os.environ.items() if not k.upper().endswith("_PROXY")}
    base_env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    sm = cs.Sumidero() if sumidero else None
    if sm is not None:
        sm.__enter__()
        base_env.update(sm.entorno())
    try:
        for nombre in ESCANERES:
            if nombre not in solo:
                est.anotar("saltados", nombre, "no se pidió (--solo)")
                continue
            antes = len(sm.intentos) if sm else 0
            try:
                {"bandit": correr_bandit, "ruff": correr_ruff, "detect-secrets": correr_detect_secrets,
                 "osv-scanner": correr_osv}.get(nombre, lambda *a: None)(est, ex, base_env, tope, todo, enum, tamanos) \
                    if nombre != "semgrep" else correr_semgrep(est, ex, base_env, tope, todo, enum, tamanos, elegidos)
            except Exception as e:  # noqa: BLE001 — un escáner que revienta no se toma por limpio
                est.anotar("fallidos", nombre, f"error del adaptador: {type(e).__name__}: {e}")
            if sm is not None:
                time.sleep(0.3)
                nuevos = sm.intentos[antes:]
                if nuevos:
                    est.escaneres.setdefault(nombre, {})["intentos_de_red"] = nuevos
                    est.anotar("fallidos", nombre, f"intentó salir a la red {len(nuevos)} veces (por el proxy): "
                               + "; ".join(i["peticion"] for i in nuevos[:3]))
    finally:
        if sm is not None:
            sm.__exit__()
    if not enum["py"]:
        est.anotar("sin_cobertura", "todos", "no hay ningún fichero .py en la raíz")
    elegidos_v = ["propias"] + list(elegidos)
    lleno = [k for k in LISTAS if est.listas[k]]
    codigo = 3 if lleno else (1 if est.hallazgos else 0)
    escaneo = {"version": 1, "herramienta": f"escanear.py {VERSION}", "fecha": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "raiz": raiz.as_posix(), "app": raiz.name, "segundos": round(time.time() - t0, 1),
               "codigo": codigo, "filtro": "todo" if todo else "solo importante", "sin_supresiones": SIN_SUPRESIONES,
               "conjuntos_semgrep": elegidos_v, "no_aplican": NO_APLICAN, "escaneres_pedidos": solo,
               "ficheros": {"py": len(enum["py"]), "plantillas": len(enum["plantillas"]), "texto": len(enum["texto"]),
                            "dependencias": enum["dependencias"]},
               "excluidos": enum["excluidos"], "escaneres": est.escaneres, **est.listas,
               "tiempos": {**{n: i.get("segundos") for n, i in est.escaneres.items() if n != "semgrep"},
                           **{f"semgrep:{c}": ic.get("segundos") for c, ic in
                              (est.escaneres.get("semgrep") or {}).get("conjuntos", {}).items()}},
               "hallazgos": len(est.hallazgos), "descartados": len(est.descartados),
               "sumidero_de_red": {"puerto": sm.puerto if sm else None, "intentos": sm.intentos if sm else []},
               "notas": est.notas}
    cs.escribir_json(salida / "hallazgos.json", cs.documento(raiz, est.hallazgos))
    cs.escribir_json(salida / "descartados.json", cs.documento(raiz, est.descartados))
    cs.escribir_json(salida / "escaneo.json", escaneo)
    return escaneo


def imprimir(e: dict) -> None:
    print(f"Escaneo de {e['app']} ({e['segundos']} s, filtro: {e['filtro']}):")
    for n, i in e["escaneres"].items():
        if n == "semgrep":
            for c, ic in i.get("conjuntos", {}).items():
                cob = ic.get("cobertura") or {}
                print(f"  semgrep {c}: código {ic.get('codigo_salida')} · leyó {cob.get('leidos')}/{cob.get('esperados')} .py")
        else:
            cob = i.get("cobertura") or {}
            print(f"  {n}: código {i.get('codigo_salida')} · {i.get('version', '')} · leyó {cob.get('leidos')}/{cob.get('esperados')}"
                  + (f" · base del {i.get('fecha_base')}" if n == "osv-scanner" else ""))
    print(f"  hallazgos: {e['hallazgos']} · descartados por el filtro: {e['descartados']}")
    for k in LISTAS:
        for x in e[k][:20]:
            print(f"  {k.upper()}: {x['escaner']}: {x['que']}")
        if len(e[k]) > 20:
            print(f"  {k.upper()}: … y {len(e[k]) - 20} más (escaneo.json)")
    print({0: "Código 0: todo medido y sin hallazgos.", 1: "Código 1: hay hallazgos (sin triar).",
           3: "Código 3: algo quedó SIN MEDIR: no cuenta como limpio."}[e["codigo"]])


# ----------------------------------------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--interno-secretos"] and len(argv) == 3:
        return interno_secretos(argv[1], argv[2])
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("raiz", nargs="?")
    ap.add_argument("--salida")
    ap.add_argument("--recursos")
    ap.add_argument("--config")
    ap.add_argument("--conjuntos")
    ap.add_argument("--solo")
    ap.add_argument("--todo", action="store_true")
    ap.add_argument("--sin-supresiones", action="store_true")
    ap.add_argument("--tope", type=float, default=1800)
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        import autoprueba_escanear
        return autoprueba_escanear.correr()
    if not a.raiz or not a.salida:
        ap.print_usage()
        print("faltan <raiz> y --salida", file=sys.stderr)
        return 2
    raiz, salida = Path(a.raiz).resolve(), Path(a.salida).resolve()
    if not raiz.is_dir():
        print(f"la raíz no es una carpeta: {raiz}", file=sys.stderr)
        return 2
    if cs.dentro_de(salida, raiz):
        print("--salida no puede estar dentro de la raíz escaneada (el auditor no escribe en el proyecto)",
              file=sys.stderr)
        return 2
    recursos = a.recursos or os.environ.get("PYTHON_OPTIMIZER_RECURSOS")
    recursos = Path(recursos).resolve() if recursos else None
    if a.conjuntos is not None:
        elegidos = [x.strip() for x in a.conjuntos.split(",") if x.strip()]
    else:
        cfg_ruta = Path(a.config) if a.config else SKILL / "configuracion.json"
        try:
            cfg = cs.leer_config(cfg_ruta)
        except (OSError, ValueError) as e:
            print(f"configuración ilegible ({cfg_ruta}): {e}", file=sys.stderr)
            return 2
        if not isinstance(cfg.get("conjuntos_terceros"), list):
            print(f"{cfg_ruta}: falta la lista «conjuntos_terceros» (vacía = ninguno de terceros)", file=sys.stderr)
            return 2
        elegidos = [str(x) for x in cfg["conjuntos_terceros"]]
        mapa = cfg.get("conjuntos_por_framework") or {}
        if mapa:
            elegidos, fuera = filtrar_por_framework(elegidos, mapa, frameworks_del_proyecto(raiz))
            NO_APLICAN[:] = fuera
            for f in fuera:
                print(f"  no aplica: {f['conjunto']} ({f['motivo']})")
    solo = ESCANERES if a.solo is None else [x.strip() for x in a.solo.split(",") if x.strip()]
    malos = [x for x in solo if x not in ESCANERES]
    if malos:
        print(f"--solo: desconocidos {malos} (valen {ESCANERES})", file=sys.stderr)
        return 2
    global SIN_SUPRESIONES
    SIN_SUPRESIONES = bool(a.sin_supresiones)
    e = escanear(raiz, salida, recursos, elegidos, solo, a.todo, a.tope)
    imprimir(e)
    return e["codigo"]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(4)
