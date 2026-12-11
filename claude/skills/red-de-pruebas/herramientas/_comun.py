"""Piezas comunes de las herramientas de la red de pruebas (solo biblioteca estándar).

- códigos de salida comunes;
- leer un fichero de entorno (`export A=B` como los entorno.sh del banco);
- lanzar pytest con un tope de tiempo y cerrar el árbol de procesos al agotarlo (Windows y Linux, sin fork);
- copiar un proyecto a una carpeta aparte, sin .git, venv ni cachés;
- localizar una función o un método en el código fuente con `ast`.
"""
from __future__ import annotations

import ast
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

AQUI = os.path.dirname(os.path.abspath(__file__))

BIEN, HALLAZGOS, USO, SIN_MEDIR, ENTORNO = 0, 1, 2, 3, 4

EXCLUIR_COPIA = {".git", "venv", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache",
                 ".ruff_cache", "htmlcov", ".tox", ".nox", ".hypothesis", ".coverage"}
# Carpetas de datos que se saltan SOLO si no son paquetes de Python (CTFd tiene un paquete CTFd/utils/uploads).
EXCLUIR_SI_DATOS = {"media", "staticfiles", "logs", ".data", "uploads", "env"}


def utf8() -> None:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass


# ----------------------------------------------------------------------------------------------------------------
# Entorno
# ----------------------------------------------------------------------------------------------------------------

def _expandir(valor: str, entorno: dict) -> str:
    def sustituir(m):
        nombre, defecto = m.group(1), m.group(3)
        if nombre in entorno and entorno[nombre] != "":
            return entorno[nombre]
        return defecto if defecto is not None else ""

    valor = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(:-([^}]*))?\}", sustituir, valor)
    return re.sub(r"\$([A-Za-z_][A-Za-z0-9_]*)", lambda m: entorno.get(m.group(1), ""), valor)


def leer_entorno(ruta: str, base: dict | None = None) -> dict:
    """Lee las líneas `export A=B C=D` de un fichero tipo bash. Devuelve SOLO las variables exportadas."""
    entorno = dict(base if base is not None else os.environ)
    exportadas: dict = {}
    with open(ruta, encoding="utf-8-sig") as f:
        for linea in f:
            linea = linea.strip()
            if not linea.startswith("export "):
                continue
            try:
                trozos = shlex.split(linea[len("export "):], comments=True, posix=True)
            except ValueError:
                continue
            for t in trozos:
                if "=" not in t:
                    continue
                k, v = t.split("=", 1)
                v = _expandir(v, entorno)
                entorno[k] = v
                exportadas[k] = v
    return exportadas


# ----------------------------------------------------------------------------------------------------------------
# Procesos
# ----------------------------------------------------------------------------------------------------------------

def matar_arbol(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, 9)
        except Exception:  # noqa: BLE001
            proc.kill()


def ejecutar(orden: list[str], cwd: str, entorno: dict, tope: float, salida: str | None = None,
             progreso: str = "") -> tuple[int | None, str, float]:
    """Ejecuta con tope. Devuelve (código o None si se agotó el tiempo, salida combinada, segundos)."""
    inicio = time.monotonic()
    kwargs = {}
    if os.name != "nt":
        kwargs["start_new_session"] = True
    else:
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    if progreso:
        sys.stderr.write(f"[{time.strftime('%H:%M:%S')}] {progreso}\n")
    fichero = open(salida, "w", encoding="utf-8", errors="replace") if salida else None
    try:
        proc = subprocess.Popen(orden, cwd=cwd, env=entorno, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", **kwargs)
        try:
            texto, _ = proc.communicate(timeout=tope)
            codigo = proc.returncode
        except subprocess.TimeoutExpired:
            matar_arbol(proc)
            texto, _ = proc.communicate()
            codigo = None
        if fichero:
            fichero.write(texto or "")
        return codigo, texto or "", time.monotonic() - inicio
    finally:
        if fichero:
            fichero.close()


def orden_pytest(python: str, args: list[str], libs: list[str] | None = None) -> list[str]:
    """Orden para lanzar pytest con lanzar_pytest.py (herramientas y libs AL FINAL de sys.path)."""
    orden = [python, os.path.join(AQUI, "lanzar_pytest.py")]
    for lib in libs or []:
        orden += ["--lib", lib]
    return orden + ["--"] + list(args)


def entorno_pytest(base: dict, extra: dict | None = None) -> dict:
    e = dict(base)
    if extra:
        e.update(extra)
    e["PYTHONIOENCODING"] = "utf-8"
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    return e


# ----------------------------------------------------------------------------------------------------------------
# Copias
# ----------------------------------------------------------------------------------------------------------------

def copiar_proyecto(origen: str, destino: str, excluir: set[str] | None = None) -> str:
    """Copia `origen` en `destino` sin .git, venv, cachés ni medios. `destino` no debe existir."""
    excluir = EXCLUIR_COPIA | (excluir or set())
    origen = os.path.abspath(origen)
    destino = os.path.abspath(destino)
    if os.path.commonpath([origen, destino]) == origen:
        raise ValueError("la copia no puede ir dentro del proyecto")

    def ignorar(directorio, nombres):
        fuera = set()
        for n in nombres:
            if n in excluir or n.endswith((".pyc", ".pyo")):
                fuera.add(n)
            elif n in EXCLUIR_SI_DATOS and not os.path.exists(os.path.join(directorio, n, "__init__.py")):
                fuera.add(n)
        return fuera

    shutil.copytree(origen, destino, ignore=ignorar, symlinks=True)
    return destino


def borrar_copia(ruta: str, raiz_permitida: str) -> None:
    """Borra una copia solo si está dentro de `raiz_permitida` (nunca otra cosa)."""
    ruta = os.path.abspath(ruta)
    raiz = os.path.abspath(raiz_permitida)
    if ruta != raiz and os.path.commonpath([ruta, raiz]) == raiz and os.path.isdir(ruta):
        shutil.rmtree(ruta, ignore_errors=True)


# ----------------------------------------------------------------------------------------------------------------
# Localizar funciones
# ----------------------------------------------------------------------------------------------------------------

def fichero_de_modulo(raiz: str, modulo: str) -> str | None:
    base = os.path.join(raiz, *modulo.split("."))
    for candidato in (base + ".py", os.path.join(base, "__init__.py")):
        if os.path.isfile(candidato):
            return candidato
    return None


def buscar_definicion(arbol: ast.Module, ruta: str):
    """'funcion' o 'Clase.metodo' -> nodo FunctionDef/AsyncFunctionDef o None."""
    cuerpo = arbol.body
    partes = ruta.split(".")
    nodo = None
    for i, parte in enumerate(partes):
        nodo = None
        for n in cuerpo:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == parte:
                nodo = n
        if nodo is None:
            return None
        if i < len(partes) - 1:
            if not isinstance(nodo, ast.ClassDef):
                return None
            cuerpo = nodo.body
    return nodo if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef)) else None


def separar_objetivo(objetivo: str) -> tuple[str, str]:
    if ":" not in objetivo:
        raise ValueError(f"objetivo sin ':' (paquete.modulo:funcion): {objetivo}")
    modulo, ruta = objetivo.split(":", 1)
    return modulo, ruta


def version_de(paquete: str, python: str | None = None) -> str | None:
    if python is None:
        try:
            from importlib.metadata import version

            return version(paquete)
        except Exception:  # noqa: BLE001
            return None
    try:
        r = subprocess.run([python, "-c", f"from importlib.metadata import version; print(version('{paquete}'))"],
                           capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return None
    return r.stdout.strip() or None
