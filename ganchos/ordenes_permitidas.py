"""Gancho PreToolUse del agente verificador-codigo: DENIEGA POR DEFECTO. Solo deja pasar órdenes con una forma
exacta y solo deja escribir en la carpeta de resultados. Solo biblioteca estándar.

Se declara en el frontmatter de agents/verificador-codigo.md (vale solo mientras corre ese agente):

  hooks:
    PreToolUse:
      - matcher: "Bash|PowerShell|Write|Edit|MultiEdit|NotebookEdit|Read|Grep|Glob"
        hooks:
          - type: command
            command: "python \"$HOME/.claude/ganchos/ordenes_permitidas.py\" || exit 2"

Con la instalación por PLUGIN, Claude Code no carga ese frontmatter (ignora `hooks` en los agentes de un plugin):
lo aplica barrera_plugin.py desde hooks/hooks.json del plugin, apagado salvo con PYTHON_OPTIMIZER_BARRERA=1.

El «|| exit 2» importa: si no se encuentra `python`, el shell sale con 127, que Claude Code NO toma como bloqueo, y la
barrera quedaría abierta. Con «|| exit 2» cualquier fallo al arrancar el gancho bloquea.

Configuración (variables de entorno de la sesión, o el fichero verificador_codigo.json junto a este gancho con las
mismas claves en minúsculas: {"python": [...], "herramientas": "...", "resultados": [...]}):
  VERIFICADOR_PYTHON        intérpretes permitidos (rutas exactas, separadas por os.pathsep). Sin declarar, ninguno.
  VERIFICADOR_HERRAMIENTAS  carpeta de las herramientas (por defecto skills/verificador-codigo/herramientas junto a este
                            gancho o en ~/.claude/skills)
  VERIFICADOR_RESULTADOS    carpetas donde puede escribir (además de <temporal>/verif*)

Qué deja pasar (y nada más):
  Write, Edit, MultiEdit: solo dentro de las carpetas de resultados, y solo ficheros de DATOS (.md, .txt, .json,
        .csv, .log). NADA QUE EL AGENTE PUEDA ESCRIBIR PUEDE EJECUTARSE: ni .py, ni .pth, ni conftest, ni
        pytest.ini/pyproject/setup.cfg/tox.ini, ni guiones (.sh, .bat, .ps1). NotebookEdit: nada.
  Read, Grep, Glob y las formas de lectura de Bash: nunca secretos. Lo que se lee entra en el contexto del modelo y
        sale de la máquina hacia su API. Se niegan .env*, *.pem, *.key, *.p12, *.pfx, id_*, *secret*, credentials*,
        las carpetas secretos/, .ssh/, .gnupg/, .aws/ y .git/config.
  Bash: la orden NO puede tener ningún metacarácter de shell, en ningún sitio, ni entre comillas:
        ; & | < > ( ) { } $ ` ! * ? [ ] # y saltos de línea. Ni asignaciones (X=…), ni export, ni funciones.
        Se trocea con shlex.split y argv tiene que encajar en una de estas formas:
    1. <python declarado> <herramienta del verificador>.py [argumentos]   (la herramienta valida sus argumentos:
       rutas de salida, --python y opciones de pytest)
    1b. (fase 2, S4) <python declarado> <skill>/herramientas/<herramienta>.py con su argv EXACTO (ARGV_S4): las
       herramientas de seguridad que lanza el verificador (verificar_seguridad.py y reproducir.py en su skill;
       tres_pasos.py, vigilante.py y declaracion.py del corrector; caracterizar.py de la red; escanear.py y
       por_defecto.py del auditor). Cada opción tiene que estar en su lista; las que escriben («salida») y las que
       ejecutan o escriben en un árbol («copia»: el proyecto se importa, git guarda objetos) solo valen dentro de la
       carpeta de resultados, es decir, en las copias del verificador, nunca en la del corrector; un --python solo
       declarado; un --lib solo de VERIFICADOR_PLUGIN_DIRS (y fuera de resultados); lo demás que es una ruta, nunca
       un secreto; «--opción=valor» no vale (separado). Lo que no está en la lista, bloqueado.
    2. lectura: ls [-l] [-a] RUTAS · cat RUTAS · head [-n N] RUTAS · wc [-l] RUTAS · diff [-a] A B · sha256sum RUTAS
  git NO va directo: el gancho no puede garantizar el entorno (GIT_*, PAGER, la configuración del repositorio), así
  que se usa la herramienta git_seguro.py (forma 1), que limpia el entorno y tiene su propia lista blanca.
  PowerShell: nada.
  Todo lo demás se bloquea (find, sort, uniq, tar, cp, env, pip, pytest directo, ruff, git…).
  FALLA CERRADO: entrada vacía, que no es JSON o que no es un objeto; sin tool_name, tool_input o cwd, o con tipos
  que no son los documentados; una herramienta que el gancho no conoce; un Read sin file_path, un Grep o Glob sin
  pattern, un Bash sin command; cualquier excepción del gancho: todo se bloquea (código 2).

Protocolo de Claude Code: 0 deja pasar; 2 bloquea y el motivo va en stderr.

  ordenes_permitidas.py --autoprueba     casos propios (0 bien; 4 no). Los 165 de la verificación independiente y
                                         20 escapes nuevos están en pruebas/regresion/test_gancho_ordenes.py
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import shlex
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
METACARACTERES = set(";&|<>(){}$`!*?[]#\n\r")
# reproducir (fase 2, S2) ejecuta el adaptador de seguridad de la ficha, que escriben el preparador y la persona; el
# verificador no puede escribir .py (Write y Edit solo datos), así que tampoco puede cambiar lo que ejecuta
HERRAMIENTAS_PERMITIDAS = {"arboles", "cobertura_diff", "diff_declarado", "equivalencia", "estado_proceso",
                           "git_seguro", "instantaneas_cmp", "mutacion_diff", "prueba_con_red", "reproducir", "suite",
                           "trampas", "verificar", "versiones"}
# ---- fase 2, S4: las herramientas de seguridad que lanza el verificador, con su argv exacto --------------------------
# Tipos de valor: "salida" (dentro de resultados), "copia" (un árbol que se ejecuta o donde se escribe: dentro de
# resultados), "lee" (una ruta, nunca un secreto), "lista_lee" (rutas separadas por comas), "python" (declarado),
# "lib" (carpetas de VERIFICADOR_PLUGIN_DIRS, fuera de resultados), "num" (un número), "texto" (un valor que no es una
# ruta), None (bandera sin valor), ("lee", "lee") (dos valores).
_TRES_PASOS = {"--copia": "copia", "--base": "texto", "--despues": "texto", "--seguridad": "copia", "--arreglos": "lee",
               "--python": "python", "--lib": "lib", "--hallazgo": "texto", "--suite": "texto", "--salida": "salida",
               "--tope": "num", "--tope-suite": "num", "--puertos": "texto"}
_VIGILANTE = {"--grabar-base": None, "--sellar-decisiones": None, "--copia": "copia", "--base": "texto",
              "--seguridad": "copia", "--salida": "salida", "--red": "lee", "--decisiones": "lee", "--huella": "salida",
              "--despues": "texto", "--arreglos": "lee", "--hallazgos": "lista_lee", "--historial": "lista_lee"}
_DECLARACION = {"--hunks": None, "--copia": "copia", "--base": "texto", "--despues": "texto", "--seguridad": "copia",
                "--salida": "salida", "--arreglos": "lee", "--decisiones": "lee", "--comparacion": "lee",
                "--tres-pasos": "lee", "--instantaneas-antes": "lee", "--instantaneas-despues": "lee"}
_CARACTERIZAR = {"--grabar": None, "--comparar": ("lee", "lee"), "--seguridad": "copia", "--raiz": "copia",
                 "--salida": "salida", "--carpeta": "salida", "--tope": "num", "--puertos": "texto", "--rellenos": "lee"}
_ESCANEAR = {"--salida": "salida", "--recursos": "lee", "--config": "lee", "--conjuntos": "texto", "--solo": "texto",
             "--todo": None, "--tope": "num", "--sin-supresiones": None}
_POR_DEFECTO = {"--salida": "salida"}
_REPRODUCIR = {"--seguridad": "copia", "--salida": "salida", "--triaje": "lee", "--hallazgos": "lista_lee",
               "--todos": None, "--carpeta": "salida", "--puertos": "texto", "--aceptar-cambios": None,
               "--prefijo-usuarios": "texto"}
_VS_AUDITOR = {"--seguridad": "lee", "--raiz": "lee", "--salida": "salida", "--python": "python",
               "--python-escaner": "python", "--triaje": "lee", "--recursos": "lee", "--puertos": "texto",
               "--sin-escaner": None, "--escaneres": "texto"}
_VS_CORRECTOR = {"--copia": "lee", "--base": "texto", "--salida": "salida", "--python": "python",
                 "--python-escaner": "python", "--despues": "texto", "--seguridad-rel": "texto", "--suite": "texto",
                 "--lib": "lib", "--entorno": "texto", "--recursos": "lee", "--puertos": "texto",
                 "--historial": "lista_lee", "--sin-historial": None, "--red": "lee", "--huella-red": "lee",
                 "--cache": "salida", "--tope-suite": "num", "--escaneres": "texto"}
#: (skill, herramienta) → {"opciones": …, "posicionales": [tipos], "subordenes": {nombre: opciones}}
ARGV_S4 = {
    ("verificador-codigo", "verificar_seguridad"): {"subordenes": {"auditor": _VS_AUDITOR, "corrector": _VS_CORRECTOR}},
    ("verificador-codigo", "reproducir"): {"opciones": _REPRODUCIR},
    ("corrector-seguridad", "tres_pasos"): {"opciones": _TRES_PASOS},
    ("corrector-seguridad", "vigilante"): {"opciones": _VIGILANTE},
    ("corrector-seguridad", "declaracion"): {"opciones": _DECLARACION},
    ("red-de-pruebas", "caracterizar"): {"opciones": _CARACTERIZAR},
    ("auditor-seguridad", "escanear"): {"opciones": _ESCANEAR, "posicionales": ["copia"]},
    ("auditor-seguridad", "por_defecto"): {"opciones": _POR_DEFECTO, "posicionales": ["copia"]},
}
SOLO_BANDERAS = {"--help", "-h", "--autoprueba"}

LECTURA = {                                    # orden → opciones permitidas (1 = lleva un número detrás)
    "ls": {"-l": 0, "-a": 0, "-la": 0, "-al": 0},
    "cat": {},
    "head": {"-n": 1},
    "wc": {"-l": 0},
    "diff": {"-a": 0},
    "sha256sum": {},
}


EXTENSIONES_DE_DATOS = {".md", ".txt", ".json", ".csv", ".log"}
CARPETAS_SECRETAS = {"secretos", "secrets", ".ssh", ".gnupg", ".aws"}


class Denegado(Exception):
    pass


def _partes_normalizadas(texto: str) -> list[str]:
    """Las partes de una ruta como las entiende el sistema, sin tocar el disco: «\\» → «/», «.» y «//» fuera, «..»
    resuelto; en cada parte, sin el flujo alterno de NTFS («x.key:$DATA», «:flujo») ni los puntos y espacios finales
    que Windows quita al abrir («server.pem.», «secretos ./»); y en minúsculas (Windows no distingue)."""
    t = str(texto).replace("\\", "/").strip().strip("'\"")
    if not t:
        return []
    t = posixpath.normpath(t)
    partes = []
    for x in t.split("/"):
        if re.fullmatch(r"[A-Za-z]:", x):
            continue                                   # la unidad de Windows
        x = x.split(":", 1)[0] if ":" in x else x      # flujo alterno NTFS
        x = x.rstrip(" .") or x                        # «.» y «..» ya los resolvió normpath
        if x and x not in (".", ".."):
            partes.append(x.lower())
    return partes


def _secreto_en(partes: list[str]) -> bool:
    if not partes:
        return False
    nombre = partes[-1]
    if any(p in CARPETAS_SECRETAS for p in partes):
        return True
    if len(partes) >= 2 and partes[-2:] == [".git", "config"]:
        return True
    return (nombre.startswith(".env") or nombre.endswith((".pem", ".key", ".p12", ".pfx")) or nombre.startswith("id_")
            or "secret" in nombre or nombre.startswith("credentials"))


def es_secreto(texto: str, cwd: str | None = None) -> bool:
    """¿La ruta (o el patrón de Glob/Grep) apunta a un secreto? Se mira el texto normalizado y, si se puede, la ruta
    real (realpath: enlaces, «..»), porque lo que se abre es lo que el sistema resuelve, no lo que se escribe."""
    if _secreto_en(_partes_normalizadas(texto)):
        return True
    try:
        t = str(texto).strip().strip("'\"")
        if t and not any(c in t for c in "*?[]"):
            real = os.path.realpath(t if os.path.isabs(t) or not cwd else os.path.join(cwd, t))
            return _secreto_en(_partes_normalizadas(real))
    except (OSError, ValueError):
        return True                                    # no se puede resolver: por seguridad, se trata como secreto
    return False


def _config() -> dict:
    f = AQUI / "verificador_codigo.json"
    try:
        return json.loads(f.read_text(encoding="utf-8-sig")) if f.is_file() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _lista(nombre_env: str, clave: str) -> list[str]:
    valor = os.environ.get(nombre_env)
    if valor:
        return [x for x in valor.split(os.pathsep) if x.strip()]
    c = _config().get(clave)
    return c if isinstance(c, list) else [c] if isinstance(c, str) else []


def a_ruta(texto: str, cwd: str) -> Path:
    t = texto.strip()
    m = re.match(r"^/([a-zA-Z])(/.*)?$", t)
    if os.name == "nt" and m:                       # /c/Users/… de Git Bash
        t = f"{m.group(1)}:{m.group(2) or '/'}"
    elif os.name == "nt" and (t == "/tmp" or t.startswith("/tmp/")):   # /tmp de Git Bash = la temporal de Windows
        t = tempfile.gettempdir() + t[4:]
    p = Path(os.path.expanduser(t))
    if not p.is_absolute():
        p = Path(cwd) / p
    return Path(os.path.realpath(p))


def _clave(p: Path) -> str:
    return os.path.normcase(str(p)).replace("\\", "/").rstrip("/")


def _dentro(p: Path, raiz: Path) -> bool:
    a, b = _clave(p), _clave(raiz)
    return a == b or a.startswith(b + "/")


def en_resultados(texto: str, cwd: str) -> bool:
    p = a_ruta(texto, cwd)
    for r in _lista("VERIFICADOR_RESULTADOS", "resultados"):
        if _dentro(p, a_ruta(r, cwd)):
            return True
    tmp = Path(os.path.realpath(tempfile.gettempdir()))
    if _dentro(p, tmp) and _clave(p) != _clave(tmp):
        primero = _clave(p)[len(_clave(tmp)) + 1:].split("/")[0]
        return primero.startswith("verif")
    return False


def dir_herramientas(cwd: str) -> list[Path]:
    r = [a_ruta(x, cwd) for x in _lista("VERIFICADOR_HERRAMIENTAS", "herramientas")]
    r += [Path(os.path.realpath(AQUI.parent / "skills" / "verificador-codigo" / "herramientas")),
          Path(os.path.realpath(Path.home() / ".claude" / "skills" / "verificador-codigo" / "herramientas"))]
    return r


def _es_python_declarado(prog: str, cwd: str) -> bool:
    declarados = {_clave(a_ruta(p, cwd)) for p in _lista("VERIFICADOR_PYTHON", "python")}
    if not declarados or not re.search(r"[/\\]", prog):     # siempre una ruta, nunca el «python» del PATH
        return False
    candidatos = {_clave(a_ruta(prog, cwd))}
    if not prog.lower().endswith(".exe"):
        candidatos.add(_clave(a_ruta(prog + ".exe", cwd)))
    return bool(candidatos & declarados)


def _dirs_lib(cwd: str) -> list[Path]:
    return [a_ruta(x, cwd) for x in os.environ.get("VERIFICADOR_PLUGIN_DIRS", "").split(os.pathsep) if x.strip()]


def _valor_s4(tipo, valor: str, opcion: str, cwd: str) -> None:
    if valor.startswith("-") and tipo not in ("texto", "num"):
        raise Denegado(f"{opcion} necesita un valor, no otra opción ({valor})")
    if tipo == "num":
        if not re.fullmatch(r"\d+(\.\d+)?", valor):
            raise Denegado(f"{opcion} {valor}: tiene que ser un número")
    elif tipo == "python":
        if not _es_python_declarado(valor, cwd):
            raise Denegado(f"{opcion} {valor}: no es un intérprete declarado (VERIFICADOR_PYTHON)")
    elif tipo in ("salida", "copia"):
        if not en_resultados(valor, cwd):
            raise Denegado(f"{opcion} {valor}: solo dentro de la carpeta de resultados (VERIFICADOR_RESULTADOS o "
                           f"<temporal>/verif*){': ahí se ejecuta o se escribe; usa la copia del verificador' if tipo == 'copia' else ''}")
        if es_secreto(valor, cwd):
            raise Denegado(f"{opcion} {valor}: es un secreto")
    elif tipo in ("lee", "lista_lee"):
        for x in (valor.split(",") if tipo == "lista_lee" else [valor]):
            if x and es_secreto(x, cwd):
                raise Denegado(f"{opcion} {x}: es un secreto; el verificador no lee secretos")
    elif tipo == "lib":
        dirs = _dirs_lib(cwd)
        for x in valor.split(","):
            p = a_ruta(x, cwd)
            if en_resultados(x, cwd) or not any(_dentro(p, d) for d in dirs):
                raise Denegado(f"{opcion} {x}: solo carpetas declaradas en VERIFICADOR_PLUGIN_DIRS, fuera de "
                               "resultados (lo que el agente escribe no se ejecuta)")


def comprobar_argv_s4(spec: dict, args: list[str], cwd: str, nombre: str) -> None:
    """argv exacto de una herramienta de seguridad (ARGV_S4): opciones de su lista, con sus valores validados."""
    if args and all(a in SOLO_BANDERAS for a in args) and len(args) == 1:
        return
    opciones = spec.get("opciones") or {}
    if "subordenes" in spec:
        if not args or args[0] not in spec["subordenes"]:
            raise Denegado(f"{nombre}: la primera palabra tiene que ser {' o '.join(sorted(spec['subordenes']))}")
        opciones, args = spec["subordenes"][args[0]], args[1:]
    posicionales = list(spec.get("posicionales") or [])
    vistos, i = [], 0
    while i < len(args):
        a = args[i]
        if a.startswith("-"):
            if "=" in a:
                raise Denegado(f"{nombre} {a}: escribe la opción y su valor separados («--opcion valor»)")
            if a not in opciones:
                raise Denegado(f"{nombre} {a}: opción no permitida (solo {', '.join(sorted(opciones))})")
            tipo = opciones[a]
            if tipo is None:
                i += 1
                continue
            n = len(tipo) if isinstance(tipo, tuple) else 1
            valores = args[i + 1:i + 1 + n]
            if len(valores) < n:
                raise Denegado(f"{nombre} {a} necesita {n} valor{'es' if n > 1 else ''}")
            for t_, v_ in zip(tipo if isinstance(tipo, tuple) else (tipo,), valores):
                _valor_s4(t_, v_, a, cwd)
            i += 1 + n
            continue
        if not posicionales:
            raise Denegado(f"{nombre}: argumento suelto {a!r} no permitido")
        _valor_s4(posicionales.pop(0), a, "(posicional)", cwd)
        vistos.append(a)
        i += 1
    if spec.get("posicionales") and len(vistos) != len(spec["posicionales"]):
        raise Denegado(f"{nombre}: lleva {len(spec['posicionales'])} ruta(s) suelta(s)")


def comprobar_bash(orden: str, cwd: str) -> None:
    if not orden.strip():
        raise Denegado("orden vacía")
    raros = sorted(set(orden) & METACARACTERES)
    if raros:
        raise Denegado(f"la orden tiene metacaracteres de shell ({' '.join(repr(c) for c in raros)}): no se permiten "
                       "en ningún sitio, ni entre comillas. Escribe una sola orden simple, con rutas literales")
    try:
        argv = shlex.split(orden, posix=True)
    except ValueError as e:
        raise Denegado(f"no puedo trocear la orden ({e})")
    if not argv:
        raise Denegado("orden vacía")
    prog = argv[0]
    if "=" in prog or prog in ("export", "function", "alias", "unset", "set", "declare", "local", "readonly"):
        raise Denegado("asignaciones, export y definiciones no se permiten")
    # forma 1: <python declarado> <herramienta>.py …
    if _es_python_declarado(prog, cwd):
        if len(argv) < 2:
            raise Denegado("python sin herramienta")
        guion = a_ruta(argv[1], cwd)
        for d in dir_herramientas(cwd):
            for (skill, herr), spec in ARGV_S4.items():
                carpeta = d.parent.parent / skill / "herramientas"
                if _clave(guion.parent) == _clave(carpeta) and guion.suffix == ".py" and guion.stem == herr:
                    comprobar_argv_s4(spec, argv[2:], cwd, f"{herr}.py")
                    return
        for d in dir_herramientas(cwd):
            if _clave(guion.parent) == _clave(d) and guion.suffix == ".py" and guion.stem in HERRAMIENTAS_PERMITIDAS:
                return
        raise Denegado(f"python {argv[1]}: solo las herramientas del verificador "
                       f"({', '.join(sorted(HERRAMIENTAS_PERMITIDAS))}) de {dir_herramientas(cwd)[0]}, sin opciones "
                       "del intérprete")
    if re.search(r"(^|[/\\])(python[\d.]*|py)(\.exe)?$", prog, re.I):
        raise Denegado(f"{prog}: no es un intérprete declarado; usa la ruta exacta de VERIFICADOR_PYTHON")
    # forma 2: lectura
    if prog in LECTURA:
        permitidas = LECTURA[prog]
        i, posicionales = 1, 0
        while i < len(argv):
            a = argv[i]
            if a.startswith("-"):
                if a not in permitidas:
                    raise Denegado(f"{prog} {a}: opción no permitida (solo {', '.join(permitidas) or 'ninguna'})")
                if permitidas[a]:
                    if i + 1 >= len(argv) or not argv[i + 1].isdigit():
                        raise Denegado(f"{prog} {a} necesita un número")
                    i += 1
            else:
                posicionales += 1
                if es_secreto(a, cwd):
                    raise Denegado(f"{prog} {a}: es un secreto; el verificador no lee secretos (lo que lee sale hacia "
                                   "la API del modelo)")
            i += 1
        if prog == "diff" and posicionales != 2:
            raise Denegado("diff compara exactamente dos rutas")
        if prog in ("cat", "head", "wc", "sha256sum") and not posicionales:
            raise Denegado(f"{prog} sin rutas leería de stdin")
        return
    if prog == "git" or re.search(r"[/\\]git(\.exe)?$", prog, re.I):
        raise Denegado("git directo no: el gancho no puede garantizar su entorno (GIT_*, paginador, configuración). "
                       "Usa <python> herramientas/git_seguro.py -C <árbol> {log|diff|show|rev-parse|ls-files|status|ls-tree|config}")
    raise Denegado(f"«{prog}» no está en las formas permitidas (las herramientas del verificador con su python "
                   "declarado, o ls/cat/head/wc/diff/sha256sum)")


#: Campo que cada herramienta de lectura tiene que traer (sin él no se sabe qué lee: se bloquea).
CAMPO_OBLIGATORIO = {"Read": "file_path", "Grep": "pattern", "Glob": "pattern"}
#: Las herramientas que este gancho conoce (las del matcher). Cualquier otra que llegue se bloquea: falla cerrado.
HERRAMIENTAS_CONOCIDAS = {"Read", "Grep", "Glob", "NotebookEdit", "Write", "Edit", "MultiEdit", "PowerShell", "Bash"}


def decidir(entrada) -> str | None:
    """None si se permite; el motivo si se deniega. FALLA CERRADO: una entrada que no tiene la forma documentada
    (tool_name, tool_input y cwd, con sus tipos) se deniega, nunca se deja pasar."""
    if not isinstance(entrada, dict):
        return "la entrada no es un objeto JSON: bloqueo por seguridad"
    herramienta = entrada.get("tool_name")
    if not isinstance(herramienta, str) or not herramienta:
        return "entrada sin tool_name: bloqueo por seguridad"
    if herramienta not in HERRAMIENTAS_CONOCIDAS:
        return f"herramienta desconocida para la barrera ({herramienta[:60]}): bloqueo por seguridad"
    datos = entrada.get("tool_input")
    if not isinstance(datos, dict):
        return "tool_input ausente o ilegible: bloqueo por seguridad"
    cwd = entrada.get("cwd")
    if not isinstance(cwd, str) or not cwd.strip():
        return "entrada sin cwd: bloqueo por seguridad (las rutas relativas no se pueden resolver)"
    try:
        if herramienta in ("Read", "Grep", "Glob"):
            obligatorio = CAMPO_OBLIGATORIO[herramienta]
            if not isinstance(datos.get(obligatorio), str) or not datos[obligatorio].strip():
                raise Denegado(f"{herramienta} sin {obligatorio}: bloqueo por seguridad")
            for clave in ("file_path", "path", "pattern", "glob"):
                valor = datos.get(clave)
                if valor is not None and not isinstance(valor, str):
                    raise Denegado(f"{herramienta} con {clave} que no es texto: bloqueo por seguridad")
                if valor and es_secreto(valor, cwd):
                    raise Denegado(f"{herramienta} {valor}: es un secreto; el verificador no lee secretos (lo que lee "
                                   "sale hacia la API del modelo)")
            return None
        if herramienta == "NotebookEdit":
            raise Denegado("NotebookEdit no: el verificador no escribe cuadernos")
        if herramienta in ("Write", "Edit", "MultiEdit"):
            ruta = datos.get("file_path") or ""
            if not isinstance(ruta, str):
                raise Denegado(f"{herramienta} con file_path que no es texto: bloqueo por seguridad")
            if not ruta or not en_resultados(ruta, cwd):
                raise Denegado(f"{herramienta} en {ruta or '(sin ruta)'}: el verificador nunca escribe en el proyecto; "
                               f"solo en su carpeta de resultados (VERIFICADOR_RESULTADOS o "
                               f"{tempfile.gettempdir()}{os.sep}verif*)")
            if ":" in Path(str(ruta).replace("\\", "/")).name:
                raise Denegado(f"{herramienta} en {ruta}: un «:» en el nombre es un flujo alterno de NTFS; no se permite")
            if Path(ruta).suffix.lower() not in EXTENSIONES_DE_DATOS:
                raise Denegado(f"{herramienta} en {ruta}: solo ficheros de datos ({', '.join(sorted(EXTENSIONES_DE_DATOS))}); "
                               "nada que el agente pueda escribir puede ejecutarse")
            return None
        if herramienta == "PowerShell":
            raise Denegado("PowerShell no: usa Bash con las formas permitidas")
        if herramienta == "Bash":
            orden = datos.get("command")
            if not isinstance(orden, str):
                raise Denegado("Bash sin command de texto: bloqueo por seguridad")
            comprobar_bash(orden, cwd)
            return None
        raise Denegado(f"{herramienta}: sin regla en la barrera; bloqueo por seguridad")
    except Denegado as e:
        return str(e)


# ------------------------------------------------------------------------------------------ autoprueba

def _autoprueba() -> int:
    import shutil
    tmp = Path(tempfile.mkdtemp(prefix="verif_gancho_ordenes_"))
    previo = {k: os.environ.get(k) for k in ("VERIFICADOR_PYTHON", "VERIFICADOR_RESULTADOS", "VERIFICADOR_HERRAMIENTAS")}
    try:
        res = (tmp / "res").as_posix()
        proyecto = (tmp.parent / f"proyecto_ajeno_{tmp.name}").as_posix()       # fuera de verif*: no se crea
        py = (tmp / "venv" / "Scripts" / "python.exe").as_posix()
        herr = (AQUI.parent / "skills" / "verificador-codigo" / "herramientas").as_posix()
        os.environ["VERIFICADOR_PYTHON"] = py
        os.environ["VERIFICADOR_RESULTADOS"] = res
        os.environ.pop("VERIFICADOR_HERRAMIENTAS", None)

        def bash(orden):
            return decidir({"tool_name": "Bash", "tool_input": {"command": orden}, "cwd": proyecto}) is None

        pasan = [f"{py} {herr}/suite.py --antes {res}/a --despues {res}/b --salida {res}/s",
                 f"{py} {herr}/git_seguro.py -C {proyecto} log --oneline -n 3",
                 f"{py[:-4]} {herr}/verificar.py --help", "ls -la", f"cat {proyecto}/pkg/m.py",
                 "head -n 5 pkg/m.py", "wc -l pkg/m.py", f"diff {res}/a.txt {res}/b.txt", "sha256sum pkg/m.py"]
        bloquean = ["python -m pytest", f"{py} -m pytest", f"{py} -c pass", f"{py} {proyecto}/pkg/m.py",
                    f"{py} {herr}/comun.py", f"{py} {herr}/corte_red.py", "git log", "git -C . diff",
                    "echo x > pkg/m.py", "cat <>pkg/n.py", "ls; rm -rf pkg", "cat pkg/m.py | sh", "ls ()(touch x)",
                    "X=1 ls", "export X=1", "find . -name x", "sort -o a a", "tar -xf a.tar", "cp a pkg/m.py",
                    "env rm -rf pkg", "ls *.py", "cat pkg/m.py # x", "head -c 5 pkg/m.py", "diff --output=x a b",
                    "diff a b c", "cat", "py -3 x.py", f"python {herr}/suite.py --help", "rm -rf pkg",
                    "ls\nrm -rf pkg", "echo `rm x`", "$'\\x72m' x", "ls !x", "ls {a,b}", "ls ~/[a]"]
        # fase 2, S4: las herramientas de seguridad con su argv exacto
        sk = (AQUI.parent / "skills").as_posix()
        tp, vg, dc = (f"{sk}/corrector-seguridad/herramientas/{n}.py" for n in ("tres_pasos", "vigilante", "declaracion"))
        ca, es_, pd = (f"{sk}/red-de-pruebas/herramientas/caracterizar.py",
                       f"{sk}/auditor-seguridad/herramientas/escanear.py",
                       f"{sk}/auditor-seguridad/herramientas/por_defecto.py")
        vs, rp = f"{herr}/verificar_seguridad.py", f"{herr}/reproducir.py"
        pasan += [f"{py} {tp} --copia {res}/repo --base HEAD --seguridad {res}/repo/seguridad --python {py} "
                  f"--salida {res}/tp.json --suite tests --puertos 9041-9043 --tope 300",
                  f"{py} {tp} --autoprueba", f"{py} {vg} --huella {res}/h.json --copia {res}/repo --salida {res}/v.json",
                  f"{py} {dc} --copia {res}/repo --base HEAD --seguridad {res}/repo/seguridad --salida {res}/d.json "
                  f"--comparacion {res}/c.json",
                  f"{py} {ca} --comparar {res}/a.json {res}/b.json --salida {res}/c.json",
                  f"{py} {ca} --grabar --seguridad {res}/car/seguridad --raiz {res}/car --salida {res}/car.json",
                  f"{py} {es_} {res}/arbol --salida {res}/esc --sin-supresiones",
                  f"{py} {pd} {res}/arbol --salida {res}/pd.json",
                  f"{py} {rp} --seguridad {res}/arbol/seguridad --salida {res}/r.json --todos --prefijo-usuarios otro_",
                  f"{py} {vs} corrector --copia {proyecto} --base HEAD --salida {res}/v --python {py} --suite tests "
                  "--sin-historial --entorno CLAVE_DE_PRUEBA=x",
                  f"{py} {vs} auditor --seguridad {proyecto}/seguridad --raiz {proyecto} --salida {res}/a --python {py}",
                  f"{py} {vs} --autoprueba"]
        bloquean += [f"{py} {tp} --copia {proyecto} --base HEAD --seguridad {proyecto}/seguridad --salida {res}/tp.json",
                     f"{py} {tp} --copia {res}/repo --base HEAD --seguridad {res}/repo/seguridad --salida {proyecto}/x.json",
                     f"{py} {tp} --copia {res}/repo --red {res}/red --salida {res}/tp.json",
                     f"{py} {tp} --copia {res}/repo --salida={res}/tp.json",
                     f"{py} {tp} --copia {res}/repo --lib {res}/lib --salida {res}/tp.json",
                     f"{py} {tp} --copia {res}/repo --python {proyecto}/venv/Scripts/python.exe --salida {res}/tp.json",
                     f"{py} {tp} --autoprueba --copia {proyecto}",
                     f"{py} {vg} --grabar-base --copia {proyecto} --base HEAD --seguridad {proyecto}/seguridad "
                     f"--salida {res}/h.json",
                     f"{py} {vg} --huella {res}/h.json --copia {res}/repo --salida {res}/v.json --historial .env",
                     f"{py} {dc} --copia {proyecto} --base HEAD --salida {res}/d.json",
                     f"{py} {ca} --grabar --seguridad {proyecto}/seguridad --raiz {proyecto} --salida {res}/car.json",
                     f"{py} {ca} --comparar {res}/a.json --salida {res}/c.json",
                     f"{py} {es_} {proyecto} --salida {res}/esc", f"{py} {es_} {res}/a {res}/b --salida {res}/esc",
                     f"{py} {es_} {res}/arbol --salida {res}/esc --config",
                     f"{py} {pd} {res}/arbol --salida {res}/pd.json --todo",
                     f"{py} {rp} --seguridad {proyecto}/seguridad --salida {res}/r.json",
                     f"{py} {vs} corrector --copia {proyecto} --base HEAD --salida {proyecto}/v --python {py}",
                     f"{py} {vs} corrector --copia {proyecto} --base HEAD --salida {res}/v --historial secretos/x.log",
                     f"{py} {vs} borrar --copia {proyecto}", f"{py} {vs} corrector --copia {proyecto} --plugin-dir x",
                     f"{py} {res}/corrector-seguridad/herramientas/vigilante.py --huella {res}/h.json",
                     f"{py} {sk}/corrector-seguridad/herramientas/comun_corrector.py",
                     f"{py} {sk}/red-de-pruebas/herramientas/prueba_ataque.py --generar --seguridad {res}/s"]
        casos = [(f"pasa: {o[:70]}", (lambda o=o: bash(o))) for o in pasan]
        casos += [(f"bloquea: {o[:70]!r}", (lambda o=o: not bash(o))) for o in bloquean]
        casos += [
            ("Write en su carpeta → pasa", lambda: decidir({"tool_name": "Write", "tool_input": {
                "file_path": f"{res}/informe.md"}, "cwd": proyecto}) is None),
            ("Write en el proyecto → bloquea", lambda: decidir({"tool_name": "Write", "tool_input": {
                "file_path": f"{proyecto}/m.py"}, "cwd": proyecto}) is not None),
            ("Write en /tmp/verif_x (Git Bash) → pasa", lambda: os.name != "nt" or decidir({
                "tool_name": "Write", "tool_input": {"file_path": "/tmp/verif_x/a.txt"}, "cwd": proyecto}) is None),
            ("PowerShell → bloquea", lambda: decidir({"tool_name": "PowerShell", "tool_input": {"command": "ls"},
                                                      "cwd": proyecto}) is not None),
            ("entrada sin tool_name → bloquea", lambda: decidir({}) is not None),
            ("Write a un flujo alterno NTFS (x.py:flujo.md) → bloquea", lambda: decidir({
                "tool_name": "Write", "tool_input": {"file_path": f"{res}/x.py:flujo.md"}, "cwd": proyecto}) is not None),
        ]

        def lee(herramienta, ruta, clave="file_path"):
            return decidir({"tool_name": herramienta, "tool_input": {clave: ruta}, "cwd": proyecto}) is None

        secretos = [".env", ".env.local", f"{proyecto}/.git/config", f"{proyecto}/.git/./config",
                    f"{proyecto}/.git//config", f"{proyecto}/pkg/../.git/config", "certs/servidor.key.",
                    "server.pem.", "server.PEM", "secretos./token.txt", "secretos /token.txt", ".SSH/id_rsa",
                    "x.key:$DATA", "C:\\datos\\credentials.json", "~/.aws/credentials", "config/client_secret.json"]
        inocuos = ["pkg/m.py", "README.md", "pkg/environment.py", "docs/claves_de_diseño.md", ".gitignore",
                   f"{proyecto}/.git/HEAD"]
        casos += [(f"Read secreto → bloquea: {s}", (lambda s=s: not lee("Read", s))) for s in secretos]
        casos += [(f"cat secreto → bloquea: {s}", (lambda s=s: not bash(f"cat {s}")))
                  for s in secretos if not any(c in s for c in "~$" + chr(92))]
        casos += [("Grep en .ssh/ → bloquea", lambda: not lee("Grep", "/home/x/.ssh", "path")),
                  ("Glob de **/.env → bloquea", lambda: not lee("Glob", "**/.env", "pattern"))]
        casos += [(f"Read inocuo → pasa: {s}", (lambda s=s: lee("Read", s))) for s in inocuos]
        fallos = 0
        for nombre, f in casos:
            try:
                ok = bool(f())
            except Exception as e:  # noqa: BLE001
                ok, nombre = False, f"{nombre} ({type(e).__name__}: {e})"
            fallos += not ok
            print(f"  {'OK   ' if ok else 'FALLA'} {nombre}")
        print(f"autoprueba: {len(casos) - fallos} de {len(casos)} casos como se esperaba")
        return 0 if not fallos else 4
    finally:
        for k, v in previo.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if "--autoprueba" in sys.argv:
        return _autoprueba()
    if {"-h", "--help"} & set(sys.argv):
        print(__doc__)
        return 0
    try:
        crudo = sys.stdin.read()
    except Exception:  # noqa: BLE001
        crudo = ""
    if not crudo.strip():
        print("ordenes_permitidas: entrada vacía; bloqueo por seguridad", file=sys.stderr)
        return 2
    try:
        entrada = json.loads(crudo)
    except Exception as e:  # noqa: BLE001 — JSONDecodeError, pero también RecursionError o MemoryError: bloquea
        print(f"ordenes_permitidas: entrada ilegible ({type(e).__name__}: {str(e)[:200]}); bloqueo por seguridad",
              file=sys.stderr)
        return 2
    try:
        motivo = decidir(entrada)
    except Exception as e:  # noqa: BLE001 — un gancho roto bloquea: la barrera no se abre por un error
        motivo = f"error interno del gancho ({type(e).__name__}: {e}); bloqueo por seguridad"
    if motivo:
        print(f"BLOQUEADO por la lista de órdenes del verificador: {motivo}", file=sys.stderr)
        return 2
    return 0


def principal() -> int:
    """main() sin salidas abiertas: en Claude Code solo el código 2 bloquea (un 1 de una excepción sin capturar deja
    pasar la llamada), así que cualquier excepción, aunque sea al configurar la salida, termina en 2."""
    try:
        codigo = main()
    except BaseException as e:  # noqa: BLE001 — también KeyboardInterrupt o SystemExit de una biblioteca
        try:
            print(f"ordenes_permitidas: error inesperado ({type(e).__name__}); bloqueo por seguridad", file=sys.stderr)
        except BaseException:  # noqa: BLE001
            pass
        return 2
    return codigo if codigo in (0, 2, 4) else 2


if __name__ == "__main__":
    sys.exit(principal())
