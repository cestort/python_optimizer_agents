"""Descarga UNA VEZ lo que el auditor de seguridad usa después sin conexión: el binario de osv-scanner, la base OSV de
PyPI y las reglas de semgrep de terceros. Lo deja en una carpeta local (--recursos o PYTHON_OPTIMIZER_RECURSOS), fuera
de cualquier proyecto y fuera del repositorio de los agentes, y anota cada cosa en <recursos>/recursos.json: origen,
versión o commit, SHA-256, licencia y fecha.

Solo DESCARGA material público (GitHub y el almacén público de OSV). No manda nada de ningún proyecto: ni código, ni
nombres de paquetes, ni métricas. Después, escanear.py trabaja sin conexión con lo que hay aquí; si algo falta, el
escáner que lo necesita sale como «fallido» (código 3), nunca consulta en línea.

  python descargar_recursos.py --recursos <carpeta> [--solo osv-scanner,osv-base,semgrep-rules,trailofbits]
                               [--ultima] [--semgrep <ejecutable>] [--tope 300]
  python descargar_recursos.py --autoprueba
  python descargar_recursos.py --help

Qué baja y cómo lo comprueba:
  osv-scanner     el binario de la release fijada (OSV_VERSION) para esta plataforma. Se comprueba su SHA-256 contra el
                  fichero osv-scanner_SHA256SUMS publicado en la misma release y, para la versión fijada, también
                  contra el valor escrito en este fichero (OSV_SHA256). Si no casa, no se deja nada (código 4).
  osv-base        <recursos>/osv/osv-scalibr/PyPI/all.zip, la base que osv-scanner 2.7 lee con
                  OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY=<recursos>/osv (medido: la 2.7.1 la busca en «osv-scalibr/»). Se comprueba el MD5 que publica el almacén
                  (cabecera x-goog-hash) y se anota la fecha del aviso más reciente («fecha_base»).
  semgrep-rules   el árbol python/ de semgrep/semgrep-rules en el commit fijado (o el último con --ultima).
  trailofbits     el árbol python/ de trailofbits/semgrep-rules, igual.
                  De los dos solo se extraen los .yaml/.yml de python/ y el LICENSE; nada de enlaces ni rutas que
                  salgan de la carpeta. Cada conjunto se carga con semgrep (sin conexión) y los ficheros de reglas que
                  no compilan con la versión instalada se quitan y se anotan en «excluidas», con el error.

Conjuntos (los elige la lista «conjuntos_terceros» de la configuración del auditor; lista vacía = ninguno):
  semgrep-rules/python-lang, semgrep-rules/django, semgrep-rules/flask, semgrep-rules/fastapi,
  semgrep-rules/python-otros (el resto de python/: jwt, requests, sqlalchemy…), trailofbits/python.

Licencias: osv-scanner es Apache-2.0; los avisos de la base OSV de PyPI tienen la licencia de su fuente (PyPA y
GitHub: CC-BY-4.0, ver cada aviso); semgrep-rules usa la «Semgrep Rules License v1.0» (uso interno, sin redistribuir);
trailofbits/semgrep-rules es AGPL-3.0. Por eso se descargan a una carpeta propia y NUNCA se copian al repositorio.

Códigos: 0 todo bajado y comprobado · 2 uso incorrecto · 3 bajado, pero algo sin comprobar (no se pudo cargar un
conjunto con semgrep) · 4 una descarga falló o un SHA-256/MD5 no casa (no se deja el fichero).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
VERSION = "0.2.0-s1"

OSV_VERSION = "v2.7.1"
#: SHA-256 de los binarios de la release fijada, copiados de la release pública (google/osv-scanner, 09-11-2026)
OSV_SHA256 = {
    "v2.7.1": {
        "windows_amd64.exe": "7121dcf420aefbbf89a7f0050c4d3094e079ff93afd334dfc96f16b02ec85800",
        "windows_arm64.exe": "5f3998b55c9268f8468502bbcb60645038fd5b145ee5e685e6ae2a32e923afc7",
        "linux_amd64": "fb7dab19a8bd9bbe5c3189f09d4b7ee1820c9553a23bac202648a56efd2f6ee8",
        "linux_arm64": "983d22fbad9724514e3fcc6acc83b5fa64c5ffa6b0d9f510028f22c1b223ff81",
        "darwin_amd64": "b8420d5485ba792626315f1bf9a5a2046e971d38eea75bf9090c38852dbc3b1b",
        "darwin_arm64": "b22c02877a811c8f78956e8643efa554932b7378f590d13f8e97d4e9448a29f3",
    },
}
#: commits fijados de los repositorios de reglas (los de la preparación del 11-12-2026); --ultima toma el último
COMMITS = {
    "semgrep-rules": "8eb1ac1eaf0926a8b0434a68552f74edcda40db4",
    "trailofbits": "31390b3a99c04c81522d1b37c8d1900aa2dd4094",
}
REPOS = {"semgrep-rules": "semgrep/semgrep-rules", "trailofbits": "trailofbits/semgrep-rules"}
FUENTES = {
    "osv_binario": "https://github.com/google/osv-scanner/releases/download/{version}/osv-scanner_{plataforma}",
    "osv_sumas": "https://github.com/google/osv-scanner/releases/download/{version}/osv-scanner_SHA256SUMS",
    "osv_base": "https://osv-vulnerabilities.storage.googleapis.com/PyPI/all.zip",
    "tarball": "https://codeload.github.com/{repo}/tar.gz/{commit}",
    "commit": "https://api.github.com/repos/{repo}/commits/{ref}",
}
#: conjunto → (fuente, carpetas dentro de la fuente). «python-otros» se completa al extraer (el resto de python/)
CONJUNTOS = {
    "semgrep-rules/python-lang": ("semgrep-rules", ["python/lang"]),
    "semgrep-rules/django": ("semgrep-rules", ["python/django"]),
    "semgrep-rules/flask": ("semgrep-rules", ["python/flask"]),
    "semgrep-rules/fastapi": ("semgrep-rules", ["python/fastapi"]),
    "semgrep-rules/python-otros": ("semgrep-rules", None),
    "trailofbits/python": ("trailofbits", ["python"]),
}
TODO = ["osv-scanner", "osv-base", "semgrep-rules", "trailofbits"]
AGENTE_HTTP = "python-optimizer-descargas"


class FalloDescarga(Exception):
    pass


def ahora() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def plataforma_osv() -> str:
    maquina = platform.machine().lower()
    arq = "arm64" if maquina in ("arm64", "aarch64") else "amd64"
    if sys.platform.startswith("win"):
        return f"windows_{arq}.exe"
    if sys.platform == "darwin":
        return f"darwin_{arq}"
    return f"linux_{arq}"


def sha256_de(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def bajar(url: str, destino: Path, tope: float) -> dict:
    """Baja a un fichero temporal al lado de destino y lo renombra solo si terminó. Devuelve cabeceras y huellas."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.name + ".parcial")
    pet = urllib.request.Request(url, headers={"User-Agent": AGENTE_HTTP})
    sha, md5 = hashlib.sha256(), hashlib.md5()  # noqa: S324 — el MD5 solo se compara con el que publica el almacén
    try:
        with urllib.request.urlopen(pet, timeout=tope) as r, open(tmp, "wb") as f:  # noqa: S310 — URL fija https
            cabeceras = {k.lower(): v for k, v in r.headers.items()}
            hashes = r.headers.get_all("x-goog-hash") or []
            for bloque in iter(lambda: r.read(1 << 20), b""):
                f.write(bloque)
                sha.update(bloque)
                md5.update(bloque)
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise FalloDescarga(f"{url}: {type(e).__name__}: {e}") from e
    os.replace(tmp, destino)
    return {"sha256": sha.hexdigest(), "md5_b64": base64.b64encode(md5.digest()).decode(), "cabeceras": cabeceras,
            "x_goog_hash": hashes}


def leer_json(url: str, tope: float) -> dict:
    pet = urllib.request.Request(url, headers={"User-Agent": AGENTE_HTTP, "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(pet, timeout=tope) as r:  # noqa: S310
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        raise FalloDescarga(f"{url}: {type(e).__name__}: {e}") from e


# ----------------------------------------------------------------------------------------------------------------
# osv-scanner y su base
# ----------------------------------------------------------------------------------------------------------------
def osv_scanner(recursos: Path, version: str, plat: str, fuentes: dict, fijados: dict, tope: float) -> dict:
    nombre = f"osv-scanner_{plat}"
    carpeta = recursos / "osv-scanner"
    with tempfile.TemporaryDirectory(prefix="osv_") as tmp:
        sumas = Path(tmp) / "SHA256SUMS"
        bajar(fuentes["osv_sumas"].format(version=version), sumas, tope)
        publicado = None
        for linea in sumas.read_text(encoding="utf-8-sig").splitlines():
            partes = linea.split()
            if len(partes) == 2 and partes[1].lstrip("*") == nombre:
                publicado = partes[0].lower()
        if not publicado:
            raise FalloDescarga(f"osv-scanner_SHA256SUMS de {version} no trae {nombre}")
        binario = Path(tmp) / nombre
        r = bajar(fuentes["osv_binario"].format(version=version, plataforma=plat), binario, tope)
        if r["sha256"] != publicado:
            raise FalloDescarga(f"{nombre}: SHA-256 {r['sha256']} distinto del publicado {publicado}")
        esperado = fijados.get(version, {}).get(plat)
        if version in fijados and esperado != r["sha256"]:
            raise FalloDescarga(f"{nombre}: SHA-256 {r['sha256']} distinto del fijado en este fichero ({esperado})")
        carpeta.mkdir(parents=True, exist_ok=True)
        final = carpeta / nombre
        shutil.move(str(binario), str(final))
    if not plat.startswith("windows"):
        final.chmod(0o755)
    return {"origen": fuentes["osv_binario"].format(version=version, plataforma=plat), "version": version,
            "sha256": r["sha256"], "sha256_publicado": publicado,
            "sha256_fijado": esperado if version in fijados else None,
            "licencia": "Apache-2.0", "fecha_descarga": ahora(), "ruta": f"osv-scanner/{nombre}"}


def fecha_base_osv(zip_ruta: Path) -> tuple[str | None, int]:
    """La fecha del aviso más reciente («modified») y cuántos avisos trae la base."""
    mas_reciente, n = None, 0
    with zipfile.ZipFile(zip_ruta) as z:
        for nombre in z.namelist():
            if not nombre.endswith(".json"):
                continue
            n += 1
            try:
                m = json.loads(z.read(nombre).decode("utf-8")).get("modified")
            except (ValueError, UnicodeDecodeError):
                continue
            if isinstance(m, str) and (mas_reciente is None or m > mas_reciente):
                mas_reciente = m
    return mas_reciente, n


def osv_base(recursos: Path, fuentes: dict, tope: float) -> dict:
    destino = recursos / "osv" / "osv-scalibr" / "PyPI" / "all.zip"
    with tempfile.TemporaryDirectory(prefix="osvbase_") as tmp:
        tmpzip = Path(tmp) / "all.zip"
        r = bajar(fuentes["osv_base"], tmpzip, tope)
        md5_pub = None
        for h in r["x_goog_hash"]:
            for parte in h.split(","):
                parte = parte.strip()
                if parte.startswith("md5="):
                    md5_pub = parte[4:]
        if md5_pub is None:
            raise FalloDescarga("la base OSV llegó sin x-goog-hash md5: no se puede comprobar")
        if md5_pub != r["md5_b64"]:
            raise FalloDescarga(f"base OSV: MD5 {r['md5_b64']} distinto del publicado {md5_pub}")
        fecha, n = fecha_base_osv(tmpzip)
        if n == 0:
            raise FalloDescarga("la base OSV no trae ningún aviso")
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmpzip), str(destino))
    return {"origen": fuentes["osv_base"], "sha256": r["sha256"], "md5_publicado": md5_pub,
            "licencia": "la de cada aviso (PyPA y GitHub: CC-BY-4.0)", "fecha_descarga": ahora(),
            "last_modified": r["cabeceras"].get("last-modified"), "fecha_base": fecha, "avisos": n,
            "ruta": "osv/osv-scalibr/PyPI/all.zip", "variable": "OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY=<recursos>/osv"}


# ----------------------------------------------------------------------------------------------------------------
# Reglas de semgrep de terceros
# ----------------------------------------------------------------------------------------------------------------
def licencia_de(texto: str) -> str:
    if "GNU AFFERO GENERAL PUBLIC LICENSE" in texto:
        return "AGPL-3.0"
    if "Semgrep Rules License" in texto:
        m = re.search(r"Semgrep Rules License\s*v?(\d+(?:\.\d+)*)", texto)
        return f"Semgrep Rules License v{m.group(1)}" if m else "Semgrep Rules License"
    if "MIT License" in texto or "Permission is hereby granted, free of charge" in texto:
        return "MIT"
    if "Apache License" in texto:
        return "Apache-2.0"
    return "desconocida (ver LICENSE)"


def extraer_reglas(tarball: Path, destino: Path) -> dict:
    """Solo python/**/*.yaml|yml y LICENSE del primer nivel. Nada de enlaces, rutas absolutas ni «..»."""
    rechazados, extraidos, licencia = [], 0, None
    with tarfile.open(tarball, "r:gz") as t:
        for m in t.getmembers():
            partes = PurePosixPath(m.name).parts
            if len(partes) < 2:
                continue
            rel = PurePosixPath(*partes[1:])                     # sin la carpeta «repo-commit/»
            if m.name.startswith(("/", "\\")) or ".." in partes or ":" in m.name:
                rechazados.append({"miembro": m.name, "motivo": "ruta que sale de la carpeta"})
                continue
            es_licencia = str(rel) == "LICENSE"
            es_regla = rel.parts[0] == "python" and rel.suffix in (".yaml", ".yml")
            if not (es_licencia or es_regla):
                continue
            if not m.isfile():
                rechazados.append({"miembro": m.name, "motivo": "no es un fichero normal (enlace o dispositivo)"})
                continue
            datos = t.extractfile(m).read()
            final = destino / Path(*rel.parts)
            final.parent.mkdir(parents=True, exist_ok=True)
            final.write_bytes(datos)
            if es_licencia:
                licencia = datos.decode("utf-8", "replace")
            else:
                extraidos += 1
    return {"extraidos": extraidos, "rechazados": rechazados, "licencia": licencia}


def buscar_semgrep(explicito: str | None) -> str | None:
    if explicito:
        return explicito if Path(explicito).exists() or shutil.which(explicito) else None
    junto = Path(sys.executable).parent / ("semgrep.exe" if os.name == "nt" else "semgrep")
    if junto.exists():
        return str(junto)
    return shutil.which("semgrep")


def entorno_semgrep(estado: Path) -> dict:
    """Sin métricas, sin comprobar versión y con su estado (ajustes, registro) en una carpeta propia."""
    # SEMGREP_SETTINGS_FILE apunta a una CARPETA: semgrep 1.189 reescribe su fichero de ajustes al arrancar cada hilo
    # y en Windows la lectura choca con ese os.replace (PermissionError sin capturar en --test). Con una carpeta no lo
    # lee nunca y el guardado falla por su lado, capturado (deja settings*.yml sueltos aquí, que se borran).
    (estado / "ajustes").mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, SEMGREP_ENABLE_VERSION_CHECK="0", SEMGREP_SEND_METRICS="off",
               SEMGREP_SETTINGS_FILE=str(estado / "ajustes"), SEMGREP_LOG_FILE=str(estado / "semgrep.log"),
               SEMGREP_VERSION_CACHE_PATH=str(estado / "version_cache"), PYTHONIOENCODING="utf-8")
    return env


def errores_de_carga(semgrep: str, raiz: Path, rutas: list[str], tope: float) -> tuple[list[dict] | None, str]:
    """Carga los ficheros de reglas con semgrep contra un fichero vacío. Devuelve los errores de reglas (con su id) o
    None si semgrep no dio JSON (no se pudo comprobar)."""
    with tempfile.TemporaryDirectory(prefix="carga_reglas_") as tmp:
        vacio = Path(tmp) / "vacio.py"
        vacio.write_text("\n", encoding="utf-8")
        orden = [semgrep, "scan", "--metrics=off", "--disable-version-check", "--json", "--quiet",
                 "--x-ignore-semgrepignore-files", "--no-git-ignore"]
        for r in rutas:
            orden += ["--config", r]
        orden.append(str(vacio))
        try:
            p = subprocess.run(orden, cwd=str(raiz), capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=tope, env=entorno_semgrep(Path(tmp) / "estado"))
        except (OSError, subprocess.TimeoutExpired) as e:
            return None, f"{type(e).__name__}: {e}"
        try:
            d = json.loads(p.stdout)
        except ValueError:
            return None, f"semgrep salió con {p.returncode} sin JSON: {p.stderr.strip()[-400:]}"
        return [e for e in d.get("errors", []) if e.get("rule_id") or "rule" in str(e.get("type", "")).lower()], ""


def fichero_de_regla(raiz: Path, rule_id: str) -> Path | None:
    """semgrep llama a cada regla <carpeta.con.puntos>.<id>, con la carpeta relativa al directorio actual (medido
    con semgrep 1.189: «python.django.rota» para python/django/mala.yaml con «id: rota»). Se busca la carpeta más
    larga que exista y, dentro, el fichero que declara ese id."""
    partes = rule_id.split(".")
    for k in range(len(partes) - 1, -1, -1):
        carpeta = raiz.joinpath(*partes[:k]) if k else raiz
        ident = ".".join(partes[k:])
        if not carpeta.is_dir():
            continue
        patron = re.compile(r"^\s*-?\s*id:\s*['\"]?" + re.escape(ident) + r"['\"]?\s*$", re.M)
        for f in sorted(list(carpeta.glob("*.yaml")) + list(carpeta.glob("*.yml"))):
            if patron.search(f.read_text(encoding="utf-8-sig", errors="replace")):
                return f
    return None


def depurar_conjunto(semgrep: str | None, raiz: Path, rutas: list[str], tope: float) -> dict:
    """Quita los ficheros de reglas que no compilan con este semgrep. Hasta 5 vueltas (un error puede tapar otro)."""
    if semgrep is None:
        return {"comprobado": False, "motivo": "no hay semgrep para cargar las reglas", "excluidas": []}
    excluidas = []
    for _ in range(5):
        errores, motivo = errores_de_carga(semgrep, raiz, rutas, tope)
        if errores is None:
            return {"comprobado": False, "motivo": motivo, "excluidas": excluidas}
        if not errores:
            return {"comprobado": True, "excluidas": excluidas}
        quitado = False
        for e in errores:
            f = fichero_de_regla(raiz, str(e.get("rule_id") or ""))
            if f is not None and f.exists():
                excluidas.append({"fichero": f.relative_to(raiz).as_posix(), "regla": e.get("rule_id"),
                                  "error": str(e.get("message", ""))[:300]})
                f.unlink()
                quitado = True
        if not quitado:
            return {"comprobado": False, "excluidas": excluidas,
                    "motivo": "semgrep da errores de reglas que no se pueden atribuir a un fichero: "
                              + "; ".join(str(e.get("message", ""))[:160] for e in errores[:3])}
    return {"comprobado": False, "excluidas": excluidas, "motivo": "siguen saliendo errores tras 5 vueltas"}


def reglas_terceros(recursos: Path, fuente: str, commit: str | None, fuentes: dict, tope: float,
                    semgrep: str | None) -> tuple[dict, dict]:
    repo = REPOS[fuente]
    ref = commit or "HEAD"
    info_commit = leer_json(fuentes["commit"].format(repo=repo, ref=ref), tope)
    sha = info_commit.get("sha")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise FalloDescarga(f"{repo}: el commit {ref} no tiene un sha válido")
    if commit and sha != commit:
        raise FalloDescarga(f"{repo}: se pidió {commit} y GitHub da {sha}")
    fecha_commit = ((info_commit.get("commit") or {}).get("committer") or {}).get("date")
    destino = recursos / "semgrep" / fuente
    with tempfile.TemporaryDirectory(prefix="reglas_") as tmp:
        tar = Path(tmp) / "reglas.tar.gz"
        r = bajar(fuentes["tarball"].format(repo=repo, commit=sha), tar, tope)
        nuevo = Path(tmp) / "nuevo"
        ext = extraer_reglas(tar, nuevo)
        if ext["extraidos"] == 0:
            raise FalloDescarga(f"{repo}@{sha}: el archivo no trae reglas en python/")
        if ext["licencia"] is None:
            raise FalloDescarga(f"{repo}@{sha}: el archivo no trae LICENSE; no se usa sin saber su licencia")
        conjuntos = {}
        for nombre, (f_, carpetas) in CONJUNTOS.items():
            if f_ != fuente:
                continue
            if carpetas is None:                         # python-otros: el resto de python/
                ocupadas = {c for n2, (f2, cs) in CONJUNTOS.items() if f2 == fuente and cs for c in cs}
                carpetas = sorted(f"python/{d.name}" for d in (nuevo / "python").iterdir()
                                  if d.is_dir() and f"python/{d.name}" not in ocupadas)
            carpetas = [c for c in carpetas if (nuevo / c).is_dir()]
            if not carpetas:
                conjuntos[nombre] = {"fuente": fuente, "rutas": [], "reglas": 0, "existe": False, "comprobado": False,
                                     "motivo": "no existe en este commit", "excluidas": []}
                continue
            dep = depurar_conjunto(semgrep, nuevo, carpetas, tope)
            n = sum(1 for c in carpetas for f in (nuevo / c).rglob("*") if f.suffix in (".yaml", ".yml"))
            conjuntos[nombre] = {"fuente": fuente, "rutas": carpetas, "reglas": n, **dep}
        if destino.exists():
            shutil.rmtree(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(nuevo), str(destino))
    licencia_txt = (destino / "LICENSE").read_bytes()
    return ({"origen": f"https://github.com/{repo}", "commit": sha, "fecha_commit": fecha_commit,
             "sha256": r["sha256"], "sha256_de": "el .tar.gz del commit (codeload.github.com)",
             "licencia": licencia_de(licencia_txt.decode("utf-8", "replace")),
             "licencia_sha256": hashlib.sha256(licencia_txt).hexdigest(), "fecha_descarga": ahora(),
             "ruta": f"semgrep/{fuente}", "rechazados_al_extraer": ext["rechazados"]}, conjuntos)


# ----------------------------------------------------------------------------------------------------------------
def leer_recursos(recursos: Path) -> dict:
    f = recursos / "recursos.json"
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8-sig"))
        except ValueError:
            pass
    return {"version": 1, "recursos": {}, "conjuntos": {}}


def escribir_recursos(recursos: Path, datos: dict) -> None:
    tmp = recursos / "recursos.json.parcial"
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, recursos / "recursos.json")


def descargar(recursos: Path, que: list[str], ultima: bool, semgrep: str | None, tope: float,
              fuentes: dict = FUENTES, fijados: dict = OSV_SHA256, version_osv: str = OSV_VERSION,
              plat: str | None = None, commits: dict = COMMITS) -> tuple[int, dict]:
    recursos.mkdir(parents=True, exist_ok=True)
    datos = leer_recursos(recursos)
    datos["herramienta"] = f"descargar_recursos.py {VERSION}"
    fallos, sin_comprobar = [], []
    for q in que:
        try:
            if q == "osv-scanner":
                datos["recursos"]["osv-scanner"] = osv_scanner(recursos, version_osv, plat or plataforma_osv(),
                                                               fuentes, fijados, tope)
            elif q == "osv-base":
                datos["recursos"]["osv-base-pypi"] = osv_base(recursos, fuentes, tope)
            else:
                info, conjuntos = reglas_terceros(recursos, q, None if ultima else commits[q], fuentes, tope, semgrep)
                datos["recursos"][q] = info
                for k in [k for k, v in datos.get("conjuntos", {}).items() if v.get("fuente") == q]:
                    del datos["conjuntos"][k]
                datos.setdefault("conjuntos", {}).update(conjuntos)
                sin_comprobar += [k for k, v in conjuntos.items() if not v.get("comprobado") and v.get("existe", True)]
        except FalloDescarga as e:
            fallos.append(str(e))
        escribir_recursos(recursos, datos)
    datos["_fallos"], datos["_sin_comprobar"] = fallos, sin_comprobar
    return (4 if fallos else 3 if sin_comprobar else 0), datos


def imprimir(datos: dict, codigo: int) -> None:
    for k, v in datos.get("recursos", {}).items():
        extra = v.get("version") or v.get("commit") or v.get("fecha_base") or ""
        print(f"  {k}: {extra} · sha256 {v.get('sha256', '')[:16]}… · {v.get('licencia')} · {v.get('ruta')}")
    for k, v in sorted(datos.get("conjuntos", {}).items()):
        estado = "cargado" if v.get("comprobado") else f"SIN COMPROBAR ({v.get('motivo')})"
        print(f"  conjunto {k}: {v.get('reglas')} ficheros de reglas, {len(v.get('excluidas', []))} excluidos · {estado}")
    for f in datos.get("_fallos", []):
        print(f"FALLO: {f}")
    print({0: "Código 0: todo bajado y comprobado.", 3: "Código 3: bajado, pero algún conjunto sin comprobar.",
           4: "Código 4: alguna descarga falló o no casó su huella (no se dejó ese fichero)."}[codigo])


# ----------------------------------------------------------------------------------------------------------------
# Autoprueba: un servidor propio en 127.0.0.1 (puertos 9041-9049) que hace de GitHub y del almacén de OSV
# ----------------------------------------------------------------------------------------------------------------
def _tar(miembros: list[tuple[str, bytes | None, str]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for nombre, datos, tipo in miembros:
            ti = tarfile.TarInfo(nombre)
            if tipo == "enlace":
                ti.type, ti.linkname = tarfile.SYMTYPE, "../../fuera"
                t.addfile(ti)
            else:
                ti.size = len(datos)
                t.addfile(ti, io.BytesIO(datos))
    return buf.getvalue()


def _servidor(ficheros: dict):
    import http.server
    import threading

    class Manejador(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            d = ficheros.get(self.path)
            if d is None:
                self.send_response(404)
                self.end_headers()
                return
            cuerpo, cab = d
            self.send_response(200)
            for k, v in cab:
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, *a):
            pass

    for puerto in range(9041, 9050):
        try:
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", puerto), Manejador)
            break
        except OSError:
            continue
    else:
        raise RuntimeError("los puertos 9041-9049 están ocupados")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, puerto


def _autoprueba() -> int:
    fallos = []
    semgrep = buscar_semgrep(None)
    binario = b"binario-de-prueba\n"
    sha_bin = hashlib.sha256(binario).hexdigest()
    plat = "windows_amd64.exe"
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z:
        z.writestr("PYSEC-0000-1.json", json.dumps({"id": "PYSEC-0000-1", "modified": "2026-01-02T00:00:00Z"}))
        z.writestr("PYSEC-0000-2.json", json.dumps({"id": "PYSEC-0000-2", "modified": "2026-03-04T00:00:00Z"}))
    base = zbuf.getvalue()
    md5_b64 = base64.b64encode(hashlib.md5(base).digest()).decode()  # noqa: S324
    commit = "0" * 39 + "1"
    buena = (b"rules:\n- id: llamada-shell\n  languages: [python]\n  severity: WARNING\n  message: m\n"
             b"  pattern: subprocess.call(..., shell=True)\n")
    mala = b"rules:\n- id: rota\n  languages: [python]\n  severity: WARNING\n  message: m\n  pattern: f(\n"
    raiz = f"semgrep-rules-{commit}/"
    tarball = _tar([(raiz + "LICENSE", b"Semgrep Rules License v1.0\ntexto\n", "f"),
                    (raiz + "python/django/buena.yaml", buena, "f"),
                    (raiz + "python/django/mala.yaml", mala, "f"),
                    (raiz + "python/django/buena.py", b"import subprocess\n", "f"),
                    (raiz + "python/jwt/otra.yaml", buena.replace(b"llamada-shell", b"otra"), "f"),
                    (raiz + "python/../../fuera.yaml", buena, "f"),
                    (raiz + "python/flask/enlace.yaml", None, "enlace"),
                    (raiz + "README.md", b"no se extrae\n", "f")])
    tarball_sin_licencia = _tar([(raiz + "python/django/buena.yaml", buena, "f")])
    rutas = {
        "/osv/v9.9.9/osv-scanner_windows_amd64.exe": (binario, []),
        "/osv/v9.9.9/osv-scanner_SHA256SUMS": (f"{sha_bin}  osv-scanner_{plat}\n".encode(), []),
        "/osv/v8.8.8/osv-scanner_windows_amd64.exe": (binario, []),
        "/osv/v8.8.8/osv-scanner_SHA256SUMS": (f"{'f' * 64}  osv-scanner_{plat}\n".encode(), []),
        "/base/bien/all.zip": (base, [("x-goog-hash", "crc32c=AAAAAA=="), ("x-goog-hash", f"md5={md5_b64}"),
                                      ("Last-Modified", "Thu, 05 Mar 2026 00:00:00 GMT")]),
        "/base/mal/all.zip": (base, [("x-goog-hash", "md5=AAAAAAAAAAAAAAAAAAAAAA==")]),
        f"/api/semgrep/semgrep-rules/commits/{commit}": (json.dumps(
            {"sha": commit, "commit": {"committer": {"date": "2026-12-05T00:00:00Z"}}}).encode(), []),
        f"/tar/semgrep/semgrep-rules/{commit}": (tarball, []),
        f"/api/trailofbits/semgrep-rules/commits/{commit}": (json.dumps({"sha": commit}).encode(), []),
        f"/tar/trailofbits/semgrep-rules/{commit}": (tarball_sin_licencia, []),
    }
    srv, puerto = _servidor(rutas)
    u = f"http://127.0.0.1:{puerto}"

    def fuentes(base_ruta="bien"):
        return {"osv_binario": u + "/osv/{version}/osv-scanner_{plataforma}",
                "osv_sumas": u + "/osv/{version}/osv-scanner_SHA256SUMS",
                "osv_base": u + f"/base/{base_ruta}/all.zip",
                "tarball": u + "/tar/{repo}/{commit}", "commit": u + "/api/{repo}/commits/{ref}"}

    def caso(nombre, esperado, ok, **k):
        with tempfile.TemporaryDirectory(prefix="autoprueba_recursos_") as tmp:
            rec = Path(tmp) / "recursos"
            try:
                codigo, datos = descargar(rec, tope=30, ultima=False, plat=plat, **k)
            except Exception as e:  # noqa: BLE001
                fallos.append(f"{nombre}: excepción {type(e).__name__}: {e}")
                return
            motivos = {k: v.get("motivo") for k, v in datos.get("conjuntos", {}).items() if not v.get("comprobado")}
            detalle = (ok(rec, datos) if codigo == esperado else
                       f"código {codigo}, se esperaba {esperado}: {datos.get('_fallos')} {motivos}")
            if detalle:
                fallos.append(f"{nombre}: {detalle}")
            else:
                print(f"  ✓ {nombre}")

    def ok_osv(rec, d):
        f = rec / "osv-scanner" / f"osv-scanner_{plat}"
        if not f.exists() or d["recursos"]["osv-scanner"]["sha256"] != sha_bin:
            return "no dejó el binario o no anotó su SHA-256"
        return None

    def nada_bajado(rec, d):
        if (rec / "osv-scanner").exists() and any((rec / "osv-scanner").iterdir()):
            return "dejó un binario que no casa"
        if (rec / "osv").exists() and any((rec / "osv").rglob("*.zip")):
            return "dejó una base que no casa"
        return None

    try:
        caso("osv-scanner: SHA-256 publicado y fijado casan", 0, ok_osv, que=["osv-scanner"], semgrep=semgrep,
             fuentes=fuentes(), fijados={"v9.9.9": {plat: sha_bin}}, version_osv="v9.9.9")
        caso("osv-scanner: el SHA256SUMS publicado no casa → 4, sin binario", 4, nada_bajado, que=["osv-scanner"],
             semgrep=semgrep, fuentes=fuentes(), fijados={}, version_osv="v8.8.8")
        caso("osv-scanner: casa con lo publicado pero NO con lo fijado aquí → 4", 4, nada_bajado,
             que=["osv-scanner"], semgrep=semgrep, fuentes=fuentes(), fijados={"v9.9.9": {plat: "0" * 64}},
             version_osv="v9.9.9")

        def ok_base(rec, d):
            b = d["recursos"]["osv-base-pypi"]
            if not (rec / "osv" / "osv-scalibr" / "PyPI" / "all.zip").exists():
                return "no dejó all.zip donde lo busca osv-scanner"
            if b["fecha_base"] != "2026-03-04T00:00:00Z" or b["avisos"] != 2:
                return f"fecha_base/avisos mal: {b['fecha_base']} {b['avisos']}"
            return None
        caso("base OSV: MD5 publicado casa; fecha del aviso más reciente", 0, ok_base, que=["osv-base"],
             semgrep=semgrep, fuentes=fuentes("bien"))
        caso("base OSV: MD5 publicado no casa → 4, sin base", 4, nada_bajado, que=["osv-base"], semgrep=semgrep,
             fuentes=fuentes("mal"))

        def ok_reglas(rec, d):
            r = d["recursos"].get("semgrep-rules", {})
            c = d["conjuntos"].get("semgrep-rules/django", {})
            o = d["conjuntos"].get("semgrep-rules/python-otros", {})
            sr = rec / "semgrep" / "semgrep-rules"
            if r.get("commit") != commit or r.get("licencia") != "Semgrep Rules License v1.0" or not r.get("sha256"):
                return f"commit/licencia/sha256 mal anotados: {r}"
            if not (sr / "python" / "django" / "buena.yaml").exists() or (sr / "python" / "django" / "buena.py").exists():
                return "extrajo mal: falta la regla buena o sobra el .py de prueba"
            if (sr / "python" / "django" / "mala.yaml").exists() or [x["fichero"] for x in c.get("excluidas", [])] != ["python/django/mala.yaml"]:
                return f"la regla que no compila no se quitó o no se anotó: {c.get('excluidas')}"
            if any(rec.parent.rglob("fuera.yaml")) or (sr / "python" / "flask" / "enlace.yaml").exists():
                return "extrajo un miembro que sale de la carpeta o un enlace"
            if len(r.get("rechazados_al_extraer", [])) != 2:
                return f"no anotó los dos miembros rechazados: {r.get('rechazados_al_extraer')}"
            if o.get("rutas") != ["python/jwt"] or not o.get("comprobado"):
                return f"python-otros mal: {o}"
            if (sr / "README.md").exists():
                return "extrajo algo que no es una regla"
            texto = (rec / "recursos.json").read_text(encoding="utf-8")
            if str(rec) in texto or str(rec).replace("\\", "/") in texto or str(Path.home()) in texto:
                return "recursos.json lleva rutas de la máquina"
            return None
        if semgrep is None:
            fallos.append("reglas: no hay semgrep junto a este Python ni en el PATH; no se puede comprobar la carga")
        else:
            caso("reglas: commit, SHA-256, licencia; la que no compila sale y se anota; nada fuera ni enlaces", 0,
                 ok_reglas, que=["semgrep-rules"], semgrep=semgrep, fuentes=fuentes(),
                 commits={"semgrep-rules": commit})
        caso("reglas: sin LICENSE no se usan → 4", 4, lambda rec, d: None if not (rec / "semgrep" / "trailofbits").exists()
             else "dejó reglas sin licencia", que=["trailofbits"], semgrep=semgrep, fuentes=fuentes(),
             commits={"trailofbits": commit})
        caso("reglas: commit pedido distinto del que da el servidor → 4", 4, lambda rec, d: None,
             que=["semgrep-rules"], semgrep=semgrep, fuentes=fuentes(), commits={"semgrep-rules": "1" * 40})
        caso("reglas: sin semgrep para cargarlas → 3 (sin comprobar, nunca «bien»)", 3,
             lambda rec, d: None if not d["conjuntos"]["semgrep-rules/django"]["comprobado"] else "lo dio por comprobado",
             que=["semgrep-rules"], semgrep=None, fuentes=fuentes(), commits={"semgrep-rules": commit})
        caso("lista vacía = nada que bajar", 0, lambda rec, d: None if not d["recursos"] else "bajó algo",
             que=[], semgrep=semgrep, fuentes=fuentes())
    finally:
        srv.shutdown()
        srv.server_close()
    for f in fallos:
        print(f"  ✗ {f}")
    print("autoprueba de descargar_recursos.py:", "BIEN" if not fallos else f"MAL ({len(fallos)} fallos)")
    return 0 if not fallos else 4


def main(argv: list[str] | None = None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--recursos")
    ap.add_argument("--solo", help="lista separada por comas de " + ",".join(TODO) + " (vacía = nada)")
    ap.add_argument("--ultima", action="store_true", help="el último commit de los repositorios de reglas")
    ap.add_argument("--semgrep")
    ap.add_argument("--tope", type=float, default=300)
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return _autoprueba()
    recursos = a.recursos or os.environ.get("PYTHON_OPTIMIZER_RECURSOS")
    if not recursos:
        print("falta --recursos (o PYTHON_OPTIMIZER_RECURSOS): la carpeta local donde dejar lo descargado",
              file=sys.stderr)
        return 2
    que = TODO if a.solo is None else [x.strip() for x in a.solo.split(",") if x.strip()]
    malos = [x for x in que if x not in TODO]
    if malos:
        print(f"--solo: desconocidos {malos} (valen {TODO})", file=sys.stderr)
        return 2
    semgrep = buscar_semgrep(a.semgrep)
    codigo, datos = descargar(Path(recursos).resolve(), que, a.ultima, semgrep, a.tope)
    imprimir(datos, codigo)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
