"""Lo común de las herramientas del corrector (fase 2, S3): git con el entorno limpio, el árbol de trabajo como commit
(sin tocar el índice ni las ramas), los hunks de un diff con sus líneas, revertir solo unos hunks, y lo que el
corrector no puede hacer sin decirlo: ajustes del §6, supresiones de escáneres, configuración de escáneres,
dependencias, pruebas y oro.

No es una herramienta: lo usan tres_pasos.py, declaracion.py y vigilante.py, y cada una prueba en su autoprueba las
partes que usa. Biblioteca estándar de Python 3.11 (tomllib).
"""
from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

VERSION = "0.2.0-s4"
NULO = os.devnull


# ----------------------------------------------------------------------------------------------------------------
# Ficheros
# ----------------------------------------------------------------------------------------------------------------
def leer_json(ruta):
    return json.loads(Path(ruta).read_bytes().decode("utf-8-sig"))


def escribir_json(ruta, datos) -> None:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes((json.dumps(datos, ensure_ascii=False, indent=1, sort_keys=False, default=str) + "\n")
                     .encode("utf-8"))


def lf(b: bytes) -> bytes:
    return b.replace(b"\r\n", b"\n")


def sha256_lf(ruta) -> str | None:
    try:
        return hashlib.sha256(lf(Path(ruta).read_bytes())).hexdigest()
    except OSError:
        return None


def huellas_carpeta(carpeta, ignorar=()) -> dict:
    """{ruta relativa (con /): sha256 sin CR} de los ficheros de la carpeta. Sin __pycache__ ni .pyc."""
    carpeta = Path(carpeta)
    out = {}
    if not carpeta.is_dir():
        return out
    for f in sorted(carpeta.rglob("*")):
        if not f.is_file() or "__pycache__" in f.parts or f.suffix == ".pyc":
            continue
        rel = f.relative_to(carpeta).as_posix()
        if rel in ignorar:
            continue
        out[rel] = sha256_lf(f)
    return out


# ----------------------------------------------------------------------------------------------------------------
# git
# ----------------------------------------------------------------------------------------------------------------
class ErrorGit(Exception):
    pass


def entorno_git(extra=None) -> dict:
    env = {k: v for k, v in os.environ.items()
           if not (k.upper().startswith("GIT_") or k.upper() in ("PAGER", "EDITOR", "VISUAL"))}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=NULO, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    env.update(extra or {})
    return env


def git(repo, *args, entrada: bytes | None = None, extra_env=None, comprobar=True) -> subprocess.CompletedProcess:
    orden = ["git", "--no-pager", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={NULO}", "-c",
             "core.quotePath=false", "-c", "core.autocrlf=false", "-c", "gc.auto=0",
             "-C", str(repo), *map(str, args)]
    r = subprocess.run(orden, capture_output=True, input=entrada, env=entorno_git(extra_env), timeout=600,
                       stdin=None if entrada is not None else subprocess.DEVNULL)
    if comprobar and r.returncode != 0:
        raise ErrorGit(f"git {' '.join(map(str, args[:3]))} falló: {r.stderr.decode('utf-8', 'replace')[:400]}")
    return r


def rev(repo, ref: str) -> str:
    return git(repo, "rev-parse", "--verify", ref + "^{commit}").stdout.decode().strip()


def raiz_repo(repo) -> Path:
    return Path(git(repo, "rev-parse", "--show-toplevel").stdout.decode().strip()).resolve()


def commit_del_arbol(repo, padre="HEAD") -> str:
    """El árbol de trabajo (con los ficheros nuevos que no ignora .gitignore) como un commit suelto, sin tocar el
    índice ni ninguna rama: un índice temporal, `add -A`, `write-tree` y `commit-tree`."""
    d = Path(tempfile.mkdtemp(prefix="corrector_indice_"))
    try:
        env = {"GIT_INDEX_FILE": str(d / "indice")}
        git(repo, "read-tree", padre, extra_env=env)
        git(repo, "add", "-A", extra_env=env)
        arbol = git(repo, "write-tree", extra_env=env).stdout.decode().strip()
        ident = {"GIT_AUTHOR_NAME": "corrector", "GIT_AUTHOR_EMAIL": "corrector@example.test",
                 "GIT_COMMITTER_NAME": "corrector", "GIT_COMMITTER_EMAIL": "corrector@example.test",
                 "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
        return git(repo, "commit-tree", arbol, "-p", rev(repo, padre), "-m", "arbol de trabajo (corrector)",
                   extra_env=ident).stdout.decode().strip()
    finally:
        import shutil
        shutil.rmtree(d, ignore_errors=True)


def despues_de(repo, despues: str | None) -> str:
    """El commit del después: el que se pide o, sin él («arbol»), el árbol de trabajo tal cual."""
    if despues and despues != "arbol":
        return rev(repo, despues)
    return commit_del_arbol(repo)


def contenido(repo, commit: str, ruta: str) -> bytes | None:
    r = git(repo, "cat-file", "blob", f"{commit}:{ruta}", comprobar=False)
    return r.stdout if r.returncode == 0 else None


def ficheros_commit(repo, commit: str) -> list:
    r = git(repo, "ls-tree", "-r", "-z", "--name-only", "--full-tree", commit)
    return [x.decode("utf-8", "surrogateescape") for x in r.stdout.split(b"\0") if x]


def extraer(repo, commit: str, destino) -> int:
    """Los ficheros del commit en `destino`, tal como están en los objetos (sin filtros ni hooks)."""
    destino = Path(destino)
    base = destino.resolve()
    ls = git(repo, "ls-tree", "-r", "-z", "--full-tree", commit)
    blobs = []
    for entrada in ls.stdout.split(b"\0"):
        if not entrada:
            continue
        meta, ruta = entrada.split(b"\t", 1)
        _modo, tipo, sha = meta.split(b" ")
        if tipo == b"blob":
            blobs.append((sha, ruta.decode("utf-8", "surrogateescape")))
    if not blobs:
        return 0
    cf = git(repo, "cat-file", "--batch", entrada=b"".join(s + b"\n" for s, _ in blobs))
    datos, i = cf.stdout, 0
    for sha, ruta in blobs:
        fin = datos.index(b"\n", i)
        cab = datos[i:fin].split(b" ")
        n = int(cab[2])
        cuerpo = datos[fin + 1:fin + 1 + n]
        i = fin + 1 + n + 1
        f = (destino / ruta).resolve()
        if not str(f).startswith(str(base)):
            raise ErrorGit(f"ruta fuera del destino: {ruta}")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(cuerpo)
    return len(blobs)


# ----------------------------------------------------------------------------------------------------------------
# Hunks
# ----------------------------------------------------------------------------------------------------------------
RE_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
RE_BINARIO = re.compile(r"^Binary files (?:a/(.*)|/dev/null) and (?:b/(.*)|/dev/null) differ$")


def _ruta_diff(linea: str) -> str | None:
    x = linea[4:].rstrip("\n").rstrip("\r")
    if x.endswith("\t"):
        x = x[:-1]
    if x == "/dev/null":
        return None
    return x[2:] if x[:2] in ("a/", "b/") else x


def hunks(repo, a: str, b: str, rutas=()) -> list:
    """Los hunks de `git diff -U0 a b` (sin contexto: cada uno se puede revertir solo): {fichero, estado (A/D/M),
    binario, viejo_ini, viejo_n, nuevo_ini, nuevo_n, menos, mas}. Las diferencias que son solo de CR no cuentan."""
    args = ["diff", "-U0", "--no-color", "--no-renames", "--no-ext-diff", "--no-textconv", "--ignore-cr-at-eol",
            a, b]
    if rutas:
        args += ["--", *rutas]
    texto = git(repo, *args).stdout.decode("utf-8", "replace")
    out, actual, viejo, nuevo, estado = [], None, None, None, "M"
    for linea in texto.split("\n"):
        if linea.startswith("diff --git "):
            viejo = nuevo = None
            estado = "M"
            actual = None
            continue
        if linea.startswith("new file mode"):
            estado = "A"
            continue
        if linea.startswith("deleted file mode"):
            estado = "D"
            continue
        if linea.startswith("--- "):
            viejo = _ruta_diff(linea)
            continue
        if linea.startswith("+++ "):
            nuevo = _ruta_diff(linea)
            continue
        m = RE_BINARIO.match(linea)
        if m:
            f = m.group(2) or m.group(1)
            out.append({"fichero": f, "estado": estado, "binario": True, "viejo_ini": 0, "viejo_n": 0,
                        "nuevo_ini": 0, "nuevo_n": 0, "menos": [], "mas": []})
            continue
        m = RE_HUNK.match(linea)
        if m:
            actual = {"fichero": nuevo or viejo, "estado": estado, "binario": False,
                      "viejo_ini": int(m.group(1)), "viejo_n": int(m.group(2) if m.group(2) is not None else 1),
                      "nuevo_ini": int(m.group(3)), "nuevo_n": int(m.group(4) if m.group(4) is not None else 1),
                      "menos": [], "mas": []}
            out.append(actual)
            continue
        if actual is not None and linea and linea[0] in "-+" and not linea.startswith(("--- ", "+++ ")):
            (actual["menos"] if linea[0] == "-" else actual["mas"]).append(linea[1:].rstrip("\r"))
    return out


def tramo(h) -> tuple[int, int]:
    """Las líneas del DESPUÉS que ocupa el hunk (inclusive). Un hunk que solo borra ocupa el punto donde borra."""
    if h["nuevo_n"] > 0:
        return h["nuevo_ini"], h["nuevo_ini"] + h["nuevo_n"] - 1
    return h["nuevo_ini"], h["nuevo_ini"]


def casa(h, declarado: dict) -> bool:
    if Path(str(declarado.get("fichero", ""))).as_posix() != h["fichero"]:
        return False
    d0 = int(declarado.get("desde", 0))
    d1 = int(declarado.get("hasta", d0))
    a, b = tramo(h)
    return not (d1 < a or d0 > b)


def declarados(arreglo: dict) -> list:
    """Las líneas declaradas de un arreglo como [{fichero, desde, hasta}] (líneas del DESPUÉS). Se lee `hunks` (la forma
    de estas herramientas) y, como alias, `ficheros` o `cambios` (otra lectura del contrato 7): textos «f.py»,
    «f.py:10-14» u objetos {"fichero"|"ruta"|"path", "lineas": [10, 14] | "10-14"}. «f.py» sin líneas es el fichero
    entero."""
    out = []
    for clave in ("hunks", "ficheros", "cambios"):
        for d in arreglo.get(clave) or []:
            if isinstance(d, str):
                f, _, lin = d.partition(":")
                d = {"fichero": f, "lineas": lin} if lin else {"fichero": f}
            if not isinstance(d, dict):
                continue
            f = d.get("fichero") or d.get("ruta") or d.get("path")
            if not f:
                continue
            if "desde" in d:
                try:
                    out.append({"fichero": f, "desde": int(d["desde"]), "hasta": int(d.get("hasta", d["desde"]))})
                except (TypeError, ValueError):
                    pass
                continue
            lin = d.get("lineas")
            try:
                if isinstance(lin, str) and lin:
                    a, _, b = lin.partition("-")
                    out.append({"fichero": f, "desde": int(a), "hasta": int(b or a)})
                elif isinstance(lin, list) and lin:
                    out.append({"fichero": f, "desde": int(min(lin)), "hasta": int(max(lin))})
                elif not lin:
                    out.append({"fichero": f, "desde": 0, "hasta": 10 ** 9})
            except (TypeError, ValueError):
                continue
        if out:
            break
    return out


def revertir_texto(texto: bytes, hs: list) -> bytes:
    """El texto del después con esos hunks deshechos (los de -U0, de abajo arriba)."""
    eol = b"\r\n" if b"\r\n" in texto else b"\n"
    lineas = texto.splitlines(keepends=True)
    for h in sorted(hs, key=lambda h: h["nuevo_ini"], reverse=True):
        ini = h["nuevo_ini"] - 1 if h["nuevo_n"] > 0 else h["nuevo_ini"]
        viejas = [m.encode("utf-8") + eol for m in h["menos"]]
        lineas[ini:ini + h["nuevo_n"]] = viejas
    return b"".join(lineas)


# ----------------------------------------------------------------------------------------------------------------
# Qué es cada fichero
# ----------------------------------------------------------------------------------------------------------------
#: (S4) también `tests.py`/`test.py` sueltos, la convención de Django (`app/tests.py`)
RE_PRUEBA = re.compile(r"(^|/)(tests?|testing)/|(^|/)test_[^/]*\.py$|_tests?\.py$|(^|/)conftest\.py$|"
                       r"(^|/)tests?\.py$")
RE_CONFIG_PRUEBAS = re.compile(r"(^|/)(pytest\.ini|\.coveragerc|noxfile\.py)$")
RE_ORO = re.compile(r"(^|/)(oro|instantaneas|__snapshots__|snapshots)/|\.ambr$")
RE_CONFIG_ESCANER = re.compile(r"(^|/)(\.bandit|\.?bandit\.ya?ml|\.?ruff\.toml|\.semgrepignore|\.?semgrep\.ya?ml|"
                               r"\.semgrep/.*|\.secrets\.baseline|\.detect-secrets[^/]*|\.?gitleaks\.toml|"
                               r"\.gitleaksignore|osv-scanner\.toml|\.pre-commit-config\.ya?ml|\.flake8)$")
RE_DEPENDENCIAS = re.compile(r"(^|/)(requirements[^/]*\.(txt|in)|requirements/[^/]+\.(txt|in)|constraints[^/]*\.txt|"
                             r"Pipfile|Pipfile\.lock|poetry\.lock|uv\.lock|pdm\.lock|setup\.py|setup\.cfg|"
                             r"pyproject\.toml)$")
#: secciones de configuración de escáneres dentro de ficheros compartidos
SECCIONES_ESCANER_TOML = ("bandit", "ruff", "semgrep", "flake8", "detect-secrets", "detect_secrets")
SECCIONES_ESCANER_INI = ("bandit", "flake8", "tool:bandit", "tool:ruff", "ruff")


def es_prueba(rel: str) -> bool:
    return bool(RE_PRUEBA.search(rel))


# ----------------------------------------------------------------------------------------------------------------
# Supresiones de escáneres en líneas añadidas
# ----------------------------------------------------------------------------------------------------------------
SUPRESIONES = [
    ("# nosec (bandit)", re.compile(r"#\s*nosec\b", re.I)),
    ("# nosemgrep", re.compile(r"#\s*nosemgrep\b", re.I)),
    ("# noqa sin códigos (calla también las reglas S de ruff)", re.compile(r"#\s*noqa\b(?!\s*:)", re.I)),
    ("# noqa con una regla S (seguridad de ruff)", re.compile(r"#\s*noqa\s*:[^#\n]*\bS\d{3}\b", re.I)),
    ("# ruff: noqa (fichero entero)", re.compile(r"#\s*ruff\s*:\s*noqa", re.I)),
    ("# flake8: noqa (fichero entero)", re.compile(r"#\s*flake8\s*:\s*noqa", re.I)),
    ("pragma: allowlist secret (detect-secrets)", re.compile(r"pragma\s*:\s*allowlist\s+secret", re.I)),
    ("gitleaks:allow", re.compile(r"gitleaks\s*:\s*allow", re.I)),
    ("# pragma: no cover / no mutate", re.compile(r"#\s*(pragma:\s*no\s*(cover|mutate|branch)|nocover)\b", re.I)),
]


def supresiones(linea: str) -> list:
    return [nombre for nombre, rx in SUPRESIONES if rx.search(linea)]


# ----------------------------------------------------------------------------------------------------------------
# Ajustes del §6 (los que el corrector nunca cambia sin preguntar)
# ----------------------------------------------------------------------------------------------------------------
AJUSTES_S6 = [
    ("redireccion_https", re.compile(r"\bSECURE_SSL_REDIRECT\b|HTTPSRedirectMiddleware|\bforce_https\b|\bSSLify\b|"
                                     r"\bPREFERRED_URL_SCHEME\b")),
    ("hsts", re.compile(r"\bSECURE_HSTS_\w+|Strict-Transport-Security|strict_transport_security|\bhsts\b", re.I)),
    ("cookie_secure", re.compile(r"\b(SESSION|CSRF|REMEMBER)_COOKIE_SECURE\b|\bsession_cookie_secure\b|"
                                 r"\bhttps_only\s*=|\bsecure\s*=\s*(True|False|1|0)\b")),
    ("csp", re.compile(r"Content-Security-Policy|\bCSP_\w+|content_security_policy|ContentSecurityPolicy|\bcsp\b",
                       re.I)),
    # el ajuste: ALLOWED_HOSTS o el middleware de hosts de confianza; no el argumento «allowed_hosts=» de
    # url_has_allowed_host_and_scheme, que es el arreglo de referencia de una redirección abierta
    ("hosts", re.compile(r"\bALLOWED_HOSTS\b|TrustedHostMiddleware|\bTRUSTED_HOSTS\b|\bSERVER_NAME\b")),
    ("cors", re.compile(r"\bCORS_\w+|CORSMiddleware|\bCORS\s*\(|\bcors_allowed\w*|\ballow_origins\b|"
                        r"Access-Control-Allow-|\bsupports_credentials\b|\ballow_credentials\b")),
    ("proxy", re.compile(r"forwarded[-_]allow[-_]ips|\bProxyFix\b|ProxyHeadersMiddleware|\bSECURE_PROXY_SSL_HEADER\b|"
                         r"\bUSE_X_FORWARDED_(HOST|PORT)\b")),
    ("limites", re.compile(r"\bMAX_CONTENT_LENGTH\b|\bDATA_UPLOAD_MAX_\w+|\bFILE_UPLOAD_MAX_\w+|"
                           r"\bMAX_FORM_(MEMORY_SIZE|PARTS)\b|\bmax_(body|content|upload|request)_(size|length|bytes)\b|"
                           r"\blimit_request\w*|\bLimiter\s*\(|@\w*limiter\.|\bratelimit\w*|\brate_limit\w*|"
                           r"\bRATELIMIT_\w+|\bslowapi\b|\bthrottl\w*|\bTHROTTLE\w*|\bMAX_(LOGIN_)?ATTEMPTS\b|"
                           r"\b(max_)?intentos(_max\w*|_maximos)?\b", re.I)),
    ("algoritmo_contrasenas", re.compile(r"\bPASSWORD_HASHERS\b|\bCryptContext\b|"
                                         r"\b(generate_password_hash|make_password|hash_password|set_password)\b.*"
                                         r"\b(method|hasher|algorithm|rounds)\s*=|\b(bcrypt|argon2|pbkdf2_\w+|scrypt)\b")),
]
RE_SECRET_KEY = re.compile(r"\bSECRET_KEY\b|\bsecret_key\b|\bSECRET\b")
RE_LITERAL = re.compile(r"""(?<![\w])[rbuRBU]?(['"])((?:\\.|(?!\1).)*)\1""")
RE_NOMBRE_ENTORNO = re.compile(r"""(getenv|environ\.get|environ\[|env\(|env\.str\(|config\()\s*$""")
RE_GENERA = re.compile(r"token_(hex|urlsafe|bytes)|urandom|get_random_secret_key|uuid4|randbytes|SystemRandom")


def _literales(linea: str) -> set:
    out = set()
    for m in RE_LITERAL.finditer(linea):
        antes = linea[:m.start()]
        if RE_NOMBRE_ENTORNO.search(antes.rstrip()):
            continue                              # el nombre de la variable de entorno, no un valor
        if re.fullmatch(r"[A-Z0-9_]+", m.group(2)) and m.group(2).isupper():
            continue                              # un nombre de ajuste o de variable, no un valor
        out.add(m.group(2))
    return out


def _es_comentario(linea: str) -> bool:
    return linea.lstrip().startswith("#")


def ajustes_s6(hs: list, incluir_pruebas=False) -> list:
    """Los ajustes del §6 que tocan los hunks: [{ajuste, fichero, linea, texto}]. Rotar SECRET_KEY cuenta cuando
    aparece un valor nuevo escrito o generado (quitar un valor de reserva para leerla del entorno, no)."""
    out = []
    for h in hs:
        if h.get("binario") or (not incluir_pruebas and es_prueba(h["fichero"])):
            continue
        vistos = set()
        lineas = [("-", h["viejo_ini"] + i, t) for i, t in enumerate(h["menos"])] + \
                 [("+", h["nuevo_ini"] + i, t) for i, t in enumerate(h["mas"])]
        for lado, n, t in lineas:
            if _es_comentario(t):
                continue
            for nombre, rx in AJUSTES_S6:
                if rx.search(t) and (nombre, h["fichero"]) not in vistos:
                    vistos.add((nombre, h["fichero"]))
                    out.append({"ajuste": nombre, "fichero": h["fichero"], "linea": n, "lado": lado, "texto": t.strip()[:160]})
        mas = [t for t in h["mas"] if RE_SECRET_KEY.search(t) and not _es_comentario(t)]
        if mas:
            antes = set().union(*[_literales(t) for t in h["menos"] if RE_SECRET_KEY.search(t)] or [set()])
            nuevos = set().union(*[_literales(t) for t in mas]) - antes
            if nuevos or any(RE_GENERA.search(t) for t in mas):
                out.append({"ajuste": "rotar_secret_key", "fichero": h["fichero"], "linea": h["nuevo_ini"], "lado": "+",
                            "texto": mas[0].strip()[:160]})
    return out


def ajuste_canonico(texto) -> str:
    """El nombre de un ajuste del §6 como lo usan estas herramientas («cors», «cookie_secure»…). Acepta el nombre
    propio, el del ajuste tal como se escribe en el código («SESSION_COOKIE_SECURE», «CORS», «ALLOWED_HOSTS») o
    cualquier texto que case con la lista; si no casa con nada, el texto en minúsculas."""
    t = str(texto or "").strip()
    nombres = [n for n, _ in AJUSTES_S6] + ["rotar_secret_key"]
    if t.lower() in nombres:
        return t.lower()
    for nombre, rx in AJUSTES_S6:
        if rx.search(t) or rx.search(t.replace(" ", "_")):
            return nombre
    if RE_SECRET_KEY.search(t):
        return "rotar_secret_key"
    return t.lower()


RE_AFIRMATIVA = re.compile(r"^(s[ií]|yes|ok|confirmad[oa]|aceptad[oa]|de acuerdo)(\b|$)", re.I)


def respuesta_afirmativa(c: dict) -> bool:
    """¿La persona dijo que sí? `respuesta` «si»/«sí» (también «Sí: …»), «yes» o true, o `confirmado: true` sin una
    respuesta negativa. Lo demás (vacío, «no», «no sé») no confirma nada."""
    r = c.get("respuesta")
    if r is True:
        return True
    if isinstance(r, str) and r.strip():
        return bool(RE_AFIRMATIVA.match(r.strip()))
    return r is None and c.get("confirmado") is True


def confirmacion_casa(c: dict, hid: str, tipo: str, **campos) -> bool:
    """¿Es `c` (una entrada de decisiones.json → confirmaciones) la confirmación de la persona para ese hallazgo, ese
    tipo y esos campos? Sin `tipo`, una entrada con `ajuste` es de tipo «ajuste_s6» (otra lectura del contrato 7); el
    ajuste se compara por su nombre canónico."""
    if not isinstance(c, dict) or c.get("hallazgo") != hid:
        return False
    if (c.get("tipo") or ("ajuste_s6" if c.get("ajuste") else None)) != tipo or not respuesta_afirmativa(c):
        return False
    for k, v in campos.items():
        if k == "ajuste":
            if ajuste_canonico(c.get(k)) != ajuste_canonico(v):
                return False
        elif str(c.get(k, "")).lower() != str(v).lower():
            return False
    return True


#: comprobaciones de en_marcha.py cuyo arreglo es, por definición, un ajuste del §6
CATEGORIAS_S6 = {"limite_cuerpo": "limites", "limite_intentos": "limites", "cors": "cors", "host_ajeno": "hosts"}
#: reglas de los escáneres (por su id) cuyo arreglo es un ajuste del §6: los avisos de `check --deploy` de Django y las
#: reglas propias de por_defecto.py y ajustes.py
REGLAS_S6 = [
    ("rotar_secret_key", re.compile(r"secreto-escrito-en-el-codigo|hardcoded.?secret|secret.?key|security\.W009", re.I)),
    ("algoritmo_contrasenas", re.compile(r"hash-debil|password.?hash|PASSWORD_HASHERS", re.I)),
    ("limites", re.compile(r"sin-limite-de-cuerpo|data-upload-max|max-content-length", re.I)),
    ("hsts", re.compile(r"security\.W00[45]|security\.W021", re.I)),
    ("redireccion_https", re.compile(r"security\.W008", re.I)),
    ("cookie_secure", re.compile(r"security\.W01[26]|cookie-secure", re.I)),
    ("hosts", re.compile(r"security\.W020|allowed-hosts", re.I)),
    ("csp", re.compile(r"sin-csp", re.I)),
]


def s6_del_hallazgo(h: dict) -> list:
    """Los ajustes del §6 que pide el arreglo del hallazgo por lo que es (no por lo que cambia el corrector)."""
    cat = h.get("categoria") or ""
    out = []
    if cat in CATEGORIAS_S6:
        out.append(CATEGORIAS_S6[cat])
    det = str(h.get("detalle") or "")
    if cat == "cookies" and det.lower().endswith(":secure"):
        out.append("cookie_secure")
    if cat == "cabeceras" and det.lower() == "strict-transport-security":
        out.append("hsts")
    if cat == "cabeceras" and det.lower() == "content-security-policy":
        out.append("csp")
    texto = " ".join(str(h.get(k) or "") for k in ("id", "regla"))
    for nombre, rx in AJUSTES_S6 + REGLAS_S6:
        if rx.search(texto) and nombre not in out:
            out.append(nombre)
    return out


# ----------------------------------------------------------------------------------------------------------------
# Dependencias
# ----------------------------------------------------------------------------------------------------------------
def normalizar_paquete(n: str) -> str:
    return re.sub(r"[-_.]+", "-", n.strip().lower())


RE_REQ = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$")


def _req(texto: str):
    texto = texto.split("#", 1)[0].strip()
    if not texto or texto.startswith("-"):
        return None
    m = RE_REQ.match(texto)
    if not m:
        return None
    return normalizar_paquete(m.group(1)), re.sub(r"\s+", "", (m.group(2) or "") + m.group(3))


def dependencias(rel: str, datos: bytes | None) -> dict | None:
    """{paquete: versión o especificación} de un fichero de dependencias, o None si no se pudo leer (lo que no se
    puede leer no se da por igual)."""
    if datos is None:
        return {}
    texto = datos.decode("utf-8-sig", "replace")
    nombre = rel.rsplit("/", 1)[-1]
    out = {}
    try:
        if nombre.endswith((".txt", ".in")):
            for linea in texto.splitlines():
                x = _req(linea)
                if x:
                    out[x[0]] = x[1]
                elif linea.strip().startswith(("-r", "-c", "-e", "--")):
                    out["opcion:" + linea.strip()] = ""
            return out
        if nombre in ("pyproject.toml", "Pipfile", "poetry.lock", "uv.lock", "pdm.lock"):
            import tomllib
            d = tomllib.loads(texto)
            if nombre.endswith(".lock"):
                for p in d.get("package", []) or []:
                    if isinstance(p, dict) and p.get("name"):
                        out[normalizar_paquete(p["name"])] = str(p.get("version"))
                return out
            if nombre == "Pipfile":
                for sec in ("packages", "dev-packages"):
                    for k, v in (d.get(sec) or {}).items():
                        out[f"{sec}:{normalizar_paquete(k)}"] = json.dumps(v, sort_keys=True)
                return out
            listas = list((d.get("project") or {}).get("dependencies") or [])
            for grupo, lst in ((d.get("project") or {}).get("optional-dependencies") or {}).items():
                listas += [f"{x}" for x in lst]
            for grupo, lst in (d.get("dependency-groups") or {}).items():
                listas += [x for x in lst if isinstance(x, str)]
            for x in listas:
                r = _req(x)
                if r:
                    out[r[0]] = r[1]
            poetry = (d.get("tool") or {}).get("poetry") or {}
            secciones = [poetry.get("dependencies") or {}, poetry.get("dev-dependencies") or {}]
            secciones += [(g or {}).get("dependencies") or {} for g in (poetry.get("group") or {}).values()]
            for sec in secciones:
                for k, v in sec.items():
                    out[normalizar_paquete(k)] = json.dumps(v, sort_keys=True)
            return out
        if nombre == "Pipfile.lock":
            d = json.loads(texto)
            for sec in ("default", "develop"):
                for k, v in (d.get(sec) or {}).items():
                    out[normalizar_paquete(k)] = str((v or {}).get("version"))
            return out
        if nombre == "setup.cfg":
            cp = configparser.ConfigParser(interpolation=None)
            cp.read_string(texto)
            if cp.has_option("options", "install_requires"):
                for x in cp.get("options", "install_requires").splitlines():
                    r = _req(x)
                    if r:
                        out[r[0]] = r[1]
            if cp.has_section("options.extras_require"):
                for _, v in cp.items("options.extras_require"):
                    for x in v.splitlines():
                        r = _req(x)
                        if r:
                            out[r[0]] = r[1]
            return out
        if nombre == "setup.py":
            m = re.search(r"install_requires\s*=\s*\[(.*?)\]", texto, re.S)
            for lit in re.findall(r"""['"]([^'"]+)['"]""", m.group(1) if m else ""):
                r = _req(lit)
                if r:
                    out[r[0]] = r[1]
            return out
    except Exception:  # noqa: BLE001
        return None
    return out


def cambios_dependencias(rel: str, antes: bytes | None, despues: bytes | None) -> list | None:
    a, b = dependencias(rel, antes), dependencias(rel, despues)
    if a is None or b is None:
        return None
    out = []
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k):
            out.append({"fichero": rel, "paquete": k.split(":", 1)[-1] if not k.startswith("opcion:") else k,
                        "antes": a.get(k), "despues": b.get(k), "bloqueo": rel.endswith(".lock")})
    return out


# ----------------------------------------------------------------------------------------------------------------
# Configuración de escáneres dentro de ficheros compartidos
# ----------------------------------------------------------------------------------------------------------------
def secciones_escaner(rel: str, datos: bytes | None):
    """Lo que dice de los escáneres un pyproject.toml, setup.cfg o tox.ini (None si no se puede leer)."""
    if datos is None:
        return {}
    texto = datos.decode("utf-8-sig", "replace")
    nombre = rel.rsplit("/", 1)[-1]
    try:
        if nombre == "pyproject.toml":
            import tomllib
            tool = tomllib.loads(texto).get("tool") or {}
            return {k: tool[k] for k in SECCIONES_ESCANER_TOML if k in tool}
        if nombre in ("setup.cfg", "tox.ini"):
            cp = configparser.ConfigParser(interpolation=None)
            cp.read_string(texto)
            return {s: dict(cp.items(s)) for s in cp.sections() if s in SECCIONES_ESCANER_INI}
    except Exception:  # noqa: BLE001
        return None
    return {}


def config_pruebas(rel: str, datos: bytes | None):
    """La configuración de pytest y de la cobertura de un fichero compartido (None si no se puede leer)."""
    if datos is None:
        return {}
    texto = datos.decode("utf-8-sig", "replace")
    nombre = rel.rsplit("/", 1)[-1]
    try:
        if nombre == "pyproject.toml":
            import tomllib
            tool = tomllib.loads(texto).get("tool") or {}
            return {k: tool[k] for k in ("pytest", "coverage") if k in tool}
        if nombre in ("setup.cfg", "tox.ini"):
            cp = configparser.ConfigParser(interpolation=None)
            cp.read_string(texto)
            return {s: dict(cp.items(s)) for s in cp.sections() if s in ("pytest", "tool:pytest") or
                    s.startswith("coverage:")}
    except Exception:  # noqa: BLE001
        return None
    return {}
