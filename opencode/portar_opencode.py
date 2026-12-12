"""Porta los agentes de código Python (plugin python-optimizer) de Claude Code a OpenCode (V2, probado con 2.4.3).

Adaptado del generador del proyecto hermano (Python Apps Frontend Manager, MIT, mismo autor).

Uso:
  python opencode/portar_opencode.py --origen . --destino opencode/paquete          (desde la raíz del repositorio)
         [--raiz-skills <ruta donde quedarán las skills en OpenCode>] [--parches <carpeta>]
         [--agentes a,b,...] [--skills a,b,...] [--tolerante] [--comprobar]

  --comprobar   genera en una carpeta temporal y compara con --destino: 0 si son idénticos byte a byte, 1 si no
                (el paquete del repositorio está desfasado respecto a agents/ y skills/).

Qué hace (todo por reglas; no reescribe contenido a mano):
  1. Agentes (<origen>/agents/<id>.md) → <destino>/agents/<id>.md con frontmatter V2: description igual,
     mode: subagent y una lista ordenada de permisos {action, resource, effect} equivalente a `tools:` (lo que no
     está en `tools:` queda denegado; gana la última regla que coincide). El cuerpo se traduce con las mismas
     reglas que las skills.
  2. Skills (<origen>/skills/<id>/) → <destino>/skills/<id>/: se copian enteras (sin __pycache__ ni .pyc). En los
     .md se traducen las referencias propias de Claude Code (rutas de ~/.claude, nombres de herramientas, carpeta
     .claude/ del proyecto). En los .py y .js solo se traducen rutas ~/.claude/skills/… (nunca palabras sueltas).
  3. Parches de secciones sobre lo traducido: <parches>/<skill>.md sobre el SKILL.md de esa skill y
     <parches>/agente-<id>.md sobre el cuerpo de ese agente (lo que en OpenCode es distinto: los ganchos, las rutas
     del plugin, la transcripción).
  4. Informe: <destino>/PORTADO.md y <destino>/portado.json, con cada regla aplicada (fichero y veces), cada
     parche (aplicado o no) y lo que queda sin traducir (fichero:línea y contexto).

La salida es determinista (sin fechas ni rutas de la máquina): el mismo origen da los mismos bytes y la misma huella,
que se imprime al final.

Sale con código 1 si un parche no encuentra su ancla (el origen cambió) y no se pasó --tolerante, si queda algo sin
traducir y no se pasó --tolerante, o si --comprobar encuentra diferencias.
"""
import os
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
PLUGIN = "python-optimizer"
AGENTES = ["preparador-codigo", "red-de-pruebas", "verificador-codigo", "auditor-seguridad", "corrector-seguridad"]
SKILLS = ["preparador-codigo", "red-de-pruebas", "verificador-codigo", "flujo-codigo", "auditor-seguridad",
          "corrector-seguridad"]
SUBCARPETAS_SKILL = "herramientas|plantilla_adaptador|reglas"
TEXTO = {".md", ".txt"}
CODIGO = {".py", ".js", ".json", ".sh"}
OMITIR = {"__pycache__", ".ruff_cache", ".pytest_cache", ".mypy_cache"}

# ---------------------------------------------------------------------------------------------------------------
# Herramientas de Claude Code → OpenCode V2 (nombre de herramienta y acción de permiso)
# ---------------------------------------------------------------------------------------------------------------
HERRAMIENTAS = {
    "Read": "read", "Glob": "glob", "Grep": "grep", "Write": "write", "Edit": "edit", "MultiEdit": "edit",
    "NotebookEdit": "edit", "Bash": "shell", "PowerShell": "shell", "Skill": "skill", "Agent": "subagent",
    "Task": "subagent", "WebFetch": "webfetch", "WebSearch": "websearch", "AskUserQuestion": "question",
    "TodoWrite": "todo",
}
#: acción de permiso de cada herramienta de OpenCode (write/patch → edit)
ACCION = {"read": "read", "glob": "glob", "grep": "grep", "write": "edit", "edit": "edit", "shell": "shell",
          "skill": "skill", "subagent": "subagent", "webfetch": "webfetch", "websearch": "websearch",
          "question": "question", "todo": "todo"}

#: Política por agente que no sale de `tools:`. «resultados»: edit solo en la carpeta de resultados (ver informe).
POLITICA = {
    "preparador-codigo": {"edit": "libre", "commit": False, "secretos": False},
    "red-de-pruebas": {"edit": "libre", "commit": False, "secretos": False},
    # el verificador nunca escribe en el proyecto ni lee secretos (en Claude Code lo impone ordenes_permitidas.py)
    "verificador-codigo": {"edit": "resultados", "commit": False, "secretos": True},
    # el auditor no escribe en el proyecto (solo en <trabajo>/seguridad/) ni lee secretos (fase 2)
    "auditor-seguridad": {"edit": "resultados", "commit": False, "secretos": True, "rutas": ["*/seguridad/*"]},
    # el corrector escribe en su copia (los arreglos y seguridad/arreglos.json), sin commit y sin leer secretos (S3)
    "corrector-seguridad": {"edit": "libre", "commit": False, "secretos": True},
}
#: dónde puede escribir un agente con edit «resultados» (convención de flujo-codigo: <trabajo>/verificacion/, o una
#: carpeta verif* de la temporal)
RUTAS_RESULTADOS = ["*/verificacion/*", "*/Temp/verif*", "/tmp/verif*"]
#: lo que el verificador no lee (la misma lista que ordenes_permitidas.py niega en Read, Grep y Glob)
SECRETOS = ["*.env", "*/.env*", "*.pem", "*.key", "*.p12", "*.pfx", "*/id_*", "*secret*", "*credentials*",
            "*/secretos/*", "*/secrets/*", "*/.ssh/*", "*/.gnupg/*", "*/.aws/*", "*/.git/config"]
#: las órdenes de git que se niegan, con y sin opciones entre «git» y el verbo (git -C <dir> push …)
GIT_VERBO_PATRONES = ["git {verbo}", "git {verbo} *", "git * {verbo}", "git * {verbo} *"]
#: `color:` de Claude Code (un nombre de su lista) → `color:` de OpenCode (hexadecimal). Un nombre que no esté aquí
#: no se inventa: queda como comentario y sale en «sin traducir».
COLORES = {"red": "#dc2626", "blue": "#2563eb", "green": "#16a34a", "yellow": "#ca8a04", "purple": "#7c3aed",
           "orange": "#ea580c", "pink": "#db2777", "cyan": "#0891b2"}


def reglas_texto(raiz_skills):
    """Reglas de traducción de los .md, en orden. Cada una: (id, patrón, sustitución, descripción)."""
    raiz = raiz_skills.rstrip("/") if raiz_skills else None
    destino_skill = (raiz + "/\\1/") if raiz else "../\\1/"
    nombres = "|".join(re.escape(s) for s in SKILLS)
    r = [
        # El plugin de Claude Code no existe en OpenCode: fuera sus notas de nombres
        ("plugin-nombre", rf" \(`{PLUGIN}:[\w-]+` si (?:te instalaron como plugin|vienen de un plugin)\)", "",
         "nota del nombre con prefijo de plugin → fuera"),
        ("plugin-parrafo", r"(?s)\n\*\*Nombres\.\*\* Si los agentes se instalaron como plugin.*?usa solo una de las dos en todo el proceso\.\n",
         "", "párrafo «Nombres» del plugin → fuera"),
        # Rutas fijas de Claude Code
        ("ruta-claude-skills", r"(?:~|\$HOME|%USERPROFILE%|C:[/\\]Users[/\\][^/\\\s`]+)[/\\]\.claude[/\\]skills[/\\]([\w.-]+)[/\\]",
         destino_skill, "~/.claude/skills/<x>/ → carpeta de la skill en OpenCode"),
        ("ruta-claude-agents", r"(?:~|\$HOME)[/\\]\.claude[/\\]agents\b",
         (raiz.rsplit("/", 1)[0] + "/agents") if raiz else "<config de OpenCode>/agents",
         "~/.claude/agents → agents de OpenCode"),
        # Referencias entre skills hermanas: «verificador/herramientas/x.py» (relativas a ~/.claude/skills)
        ("ruta-skill-hermana", rf"(?<![\w/.~-])({nombres})/({SUBCARPETAS_SKILL})/",
         (raiz + "/\\1/\\2/") if raiz else "../\\1/\\2/",
         "<skill>/herramientas/ → ruta de la skill hermana en OpenCode"),
        # Carpeta del proyecto donde se buscan los adaptadores
        ("carpeta-claude-proyecto", r"\ben(\s+)`\.claude/`", r"en\1`.opencode/` (o `.claude/`)",
         "«en `.claude/`» del proyecto → `.opencode/` (o `.claude/`)"),
        ("carpeta-claude-proyecto-2", r"\ba(\s+)`\.claude/`", r"a\1`.opencode/` (o `.claude/`)",
         "«a `.claude/`» del proyecto → `.opencode/` (o `.claude/`)"),
        # Nombres de herramientas
        ("sendmessage", r"`?SendMessage`?", "`subagent` con el `sessionID` del agente",
         "SendMessage → subagent con sessionID"),
        ("run-in-background", r"`?run_in_background(?:: ?true)?`?", "`background: true`",
         "run_in_background → background: true (shell)"),
        ("bash-y-powershell", r"\bBash(?:,| y| o) PowerShell\b", "`shell`", "Bash/PowerShell → shell"),
        ("herramienta-tick", r"`(Read|Glob|Grep|Write|Edit|MultiEdit|Bash|PowerShell|Skill|Agent|Task|WebFetch|WebSearch)`",
         lambda m: f"`{HERRAMIENTAS[m.group(1)]}`", "`Herramienta` entre comillas → nombre de OpenCode"),
        ("herramienta-nombrada", r"\b(herramientas?|tools?) (Read|Glob|Grep|Write|Edit|MultiEdit|Bash|PowerShell|Skill|Agent|Task|WebFetch|WebSearch)\b",
         lambda m: f"{m.group(1)} `{HERRAMIENTAS[m.group(2)]}`", "«herramienta X» → «herramienta x»"),
        ("lista-herramientas", r"\b(?:Read|Glob|Grep|Write|Edit)(?:(?:, | y | o |/)(?:Read|Glob|Grep|Write|Edit))+\b",
         lambda m: re.sub(r"\b(Read|Glob|Grep|Write|Edit)\b", lambda n: f"`{HERRAMIENTAS[n.group(1)]}`", m.group(0)),
         "«Read, Glob y Grep» → «`read`, `glob` y `grep`»"),
        ("write-solo", r"\bWrite solo\b", "`write` solo", "«Write solo» → «`write` solo»"),
        ("bash-suelto", r"(?<!Git )\bBash\b(?! de Git)", "`shell`", "Bash (no Git Bash) → shell"),
        ("powershell-herramienta", r"\bla herramienta PowerShell\b", "la herramienta `shell` (con `powershell -NoProfile -Command`)",
         "herramienta PowerShell → shell"),
        # Producto y sesión
        ("sesion-de-claude", r"la sesión de Claude", "la sesión principal de OpenCode", "sesión de Claude → sesión principal"),
        ("pedir-a-claude", r"se lo pides a Claude", "se lo pides a la sesión principal", "pedir a Claude → sesión principal"),
        ("claude-code", r"\bClaude Code\b", "OpenCode", "Claude Code → OpenCode"),
    ]
    return [(i, re.compile(p), s, d) for i, p, s, d in r]


def reglas_codigo(raiz_skills):
    """En código solo se tocan rutas ~/.claude/skills/… (nunca palabras)."""
    return [x for x in reglas_texto(raiz_skills) if x[0] in ("ruta-claude-skills", "ruta-claude-agents")]


#: Lo que, si queda tras traducir, se informa como «sin traducir» (fichero:línea).
RESTOS = [
    ("mención a Claude", re.compile(r"\bClaude\b")),
    ("ruta .claude", re.compile(r"\.claude\b")),
    ("herramienta de Claude Code", re.compile(r"\b(SendMessage|TaskOutput|TaskStop|TodoWrite|AskUserQuestion|NotebookEdit|MultiEdit|ScheduleWakeup|Monitor)\b")),
    ("PowerShell", re.compile(r"\bPowerShell\b")),
    ("herramienta de Claude Code por su nombre", re.compile(r"(?<![`\w|])(Read|Glob|Grep|Write|Edit)(?![`\w|])")),
    ("Bash suelto", re.compile(r"(?<!Git )\bBash\b")),
    ("segundo plano (revisar a mano si habla de lanzar agentes)", re.compile(r"segundo plano")),
]
RESTOS_CODIGO = [("ruta .claude", re.compile(r"\.claude[/\\]"))]
#: Menciones que se quedan a propósito: lo que las herramientas leen igual en Claude Code y en OpenCode.
SE_QUEDAN = {
    "contenedores_protegidos.txt": "las herramientas leen ~/.claude/contenedores_protegidos.txt con cualquier arnés",
    "o ~/.claude/ganchos": "versiones.py también mira los ganchos de una copia a mano de Claude Code; si no hay, nada",
}


def traducir(texto, reglas, cuenta, fichero):
    for ident, patron, sust, _ in reglas:
        texto, n = patron.subn(sust, texto)
        if n:
            cuenta.setdefault(ident, {}).setdefault(fichero, 0)
            cuenta[ident][fichero] += n
    return texto


def restos(texto, fichero, lista, salida, ignorar=tuple(SE_QUEDAN)):
    for n, linea in enumerate(texto.splitlines(), 1):
        for nombre, patron in lista:
            if patron.search(linea) and not any(i in linea for i in ignorar):
                salida.append({"fichero": fichero, "linea": n, "tipo": nombre, "texto": linea.strip()[:160]})


# ---------------------------------------------------------------------------------------------------------------
# Frontmatter
# ---------------------------------------------------------------------------------------------------------------
def partir_frontmatter(texto):
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n?", texto, re.S)
    if not m:
        return {}, texto
    campos = {}
    for linea in m.group(1).splitlines():
        if ":" in linea and not linea.startswith((" ", "\t", "-")):
            k, v = linea.split(":", 1)
            campos[k.strip()] = v.strip()
    return campos, texto[m.end():]


def yaml_texto(v):
    return json.dumps(v, ensure_ascii=False)          # JSON es YAML válido para cadenas


def permisos_agente(ident, tools):
    """Lista ordenada (gana la última que coincide) equivalente a `tools:` de Claude Code más la política."""
    pol = POLITICA.get(ident, {"edit": "libre", "commit": False})
    acciones = []
    for t in tools:
        oc = HERRAMIENTAS.get(t)
        if oc and ACCION.get(oc) not in acciones:
            acciones.append(ACCION[oc])
    reglas = [("*", "*", "deny", "lo que no está en tools: de Claude Code, denegado")]
    for a in acciones:
        if a == "edit" and pol["edit"] == "resultados":
            continue
        reglas.append((a, "*", "allow", f"de tools: ({', '.join(t for t in tools if ACCION.get(HERRAMIENTAS.get(t, '')) == a)})"))
    if pol.get("secretos"):
        # read, y también grep y glob: un grep sobre una carpeta devuelve líneas de un .env igual que read (en Claude
        # Code el gancho mira la ruta y el patrón de Grep y Glob). Se niega por el mismo patrón, sea cual sea el
        # recurso con el que OpenCode case cada acción (la ruta o el patrón de búsqueda)
        for accion in ("read", "grep", "glob"):
            if accion in acciones:
                for patron in SECRETOS:
                    reglas.append((accion, patron, "deny", "nunca secretos (lo que lee sale hacia el modelo)"))
    if pol["edit"] == "resultados" and "edit" in acciones:
        for ruta in pol.get("rutas", RUTAS_RESULTADOS):
            reglas.append(("edit", ruta, "allow", "Write solo para mediciones, capturas e informe (carpeta de resultados)"))
    # leer y escribir fuera de la carpeta de trabajo: las skills viven en la config de OpenCode y los resultados fuera
    reglas.append(("external_directory", "*", "allow", "las skills y la carpeta de resultados están fuera del proyecto"))
    if "shell" in acciones:
        # también con opciones delante del verbo («git -C <dir> push», «git -c x=y commit»): defensa en profundidad
        for patron in GIT_VERBO_PATRONES:
            reglas.append(("shell", patron.format(verbo="push"), "deny", "nunca push"))
        if not pol["commit"]:
            for patron in GIT_VERBO_PATRONES:
                reglas.append(("shell", patron.format(verbo="commit"), "deny", "sin commit (norma del agente)"))
    for a in ("subagent", "question", "webfetch", "websearch"):
        reglas.append((a, "*", "deny", {"subagent": "los agentes no lanzan agentes (profundidad 1)",
                                         "question": "corre en segundo plano: no hay a quién preguntar",
                                         "webfetch": "nada a servicios externos",
                                         "websearch": "nada a servicios externos"}[a]))
    return reglas


def portar_agente(src, dst, ident, reglas, cuenta, sin_traducir, informe, parches=None):
    texto = src.read_text(encoding="utf-8")
    campos, cuerpo = partir_frontmatter(texto)
    tools = [t.strip() for t in campos.get("tools", "").split(",") if t.strip()]
    desconocidas = [t for t in tools if t not in HERRAMIENTAS]
    perm = permisos_agente(ident, tools)
    lineas = ["---", f"description: {yaml_texto(campos.get('description', ''))}", "mode: subagent"]
    rel = f"agents/{ident}.md"
    color = campos.get("color", "").strip().strip("'\"")
    if color:
        if re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            lineas.append(f"color: {yaml_texto(color.lower())}")
        elif color.lower() in COLORES:
            lineas.append(f"color: {yaml_texto(COLORES[color.lower()])}")
        else:
            lineas.append(f"# color de Claude Code «{color}» sin equivalente en hexadecimal")
            sin_traducir.append({"fichero": rel, "linea": 0, "tipo": "color sin equivalente", "texto": color})
    if campos.get("model") and campos["model"] not in ("inherit",):
        lineas.append(f"# model de Claude Code «{campos['model']}» sin equivalente: hereda el modelo de la sesión")
    if "hooks" in campos:
        lineas.append("# hooks: de Claude Code (los ganchos del frontmatter) sin equivalente: OpenCode no los ejecuta")
    lineas.append("permissions:")
    for a, r, e, motivo in perm:
        lineas += [f"  # {motivo}", f"  - action: {yaml_texto(a)}", f"    resource: {yaml_texto(r)}", f"    effect: {e}"]
    lineas.append("---")
    cuerpo = traducir(cuerpo, reglas, cuenta, rel)
    pendientes = []
    restos(cuerpo, rel, RESTOS, pendientes)
    pf = parches / f"agente-{ident}.md" if parches else None
    if pf and pf.exists():
        res = []
        cuerpo = aplicar_parche(cuerpo, leer_parche(pf), res)
        informe["parches"][f"agente-{ident}"] = res
    for p in pendientes:
        if p["texto"] not in cuerpo:
            p["tipo"] += " — resuelto por el parche"
            informe.setdefault("resueltos_por_parche", []).append(p)
        else:
            sin_traducir.append(p)
    dst.write_text("\n".join(lineas) + "\n" + cuerpo, encoding="utf-8", newline="\n")
    informe["agentes"][ident] = {"tools_claude": tools, "sin_equivalente": desconocidas,
                                 "permisos": [{"action": a, "resource": r, "effect": e, "motivo": m} for a, r, e, m in perm],
                                 "color": COLORES.get(color.lower(), color) if color else None,
                                 "descartado": [k for k in campos if k not in ("name", "description", "tools", "color")]}


# ---------------------------------------------------------------------------------------------------------------
# Parches de secciones
# ---------------------------------------------------------------------------------------------------------------
def leer_parche(f):
    texto = f.read_text(encoding="utf-8")
    bloques = []
    partes = re.split(r"^<!-- parche: ([\w-]+) \"(.*?)\" -->[ \t]*\r?\n", texto, flags=re.M | re.S)
    for i in range(1, len(partes), 3):
        cuerpo = partes[i + 2].rstrip("\n") + "\n"
        bloques.append({"op": partes[i], "ancla": partes[i + 1], "texto": cuerpo})
    return bloques


def aplicar_parche(texto, bloques, resultado):
    for b in bloques:
        op, ancla, cuerpo = b["op"], b["ancla"], b["texto"]
        if op in ("antes-de-titulo", "final-de-seccion", "quitar-seccion"):
            lineas = texto.split("\n")
            pos = [i for i, l in enumerate(lineas) if l.rstrip() == ancla]
        else:
            buscada = ancla.split("|||", 1)[0] if op == "tramo" else ancla
            pos = [m.start() for m in re.finditer(re.escape(buscada), texto)]
        if len(pos) != 1:
            resultado.append({**{k: b[k] for k in ("op", "ancla")}, "aplicado": False,
                              "motivo": f"el ancla aparece {len(pos)} veces (debe ser 1)"})
            continue
        if op == "antes-de-titulo":
            lineas.insert(pos[0], cuerpo.rstrip("\n") + "\n")
            texto = "\n".join(lineas)
        elif op == "final-de-seccion":
            nivel = len(ancla) - len(ancla.lstrip("#"))
            fin = next((i for i in range(pos[0] + 1, len(lineas))
                        if re.match(r"^#{1,%d} " % nivel, lineas[i])), len(lineas))
            lineas.insert(fin, cuerpo.rstrip("\n") + "\n")
            texto = "\n".join(lineas)
        elif op == "quitar-seccion":
            # quita la sección entera (su título y todo hasta el siguiente título del mismo nivel o superior)
            # y pone en su sitio el cuerpo del bloque, si lo trae
            nivel = len(ancla) - len(ancla.lstrip("#"))
            fin = next((i for i in range(pos[0] + 1, len(lineas))
                        if re.match(r"^#{1,%d} " % nivel, lineas[i])), len(lineas))
            nuevo = [cuerpo.rstrip("\n"), ""] if cuerpo.strip() else []
            lineas[pos[0]:fin] = nuevo
            texto = "\n".join(lineas).rstrip("\n") + "\n"
        elif op == "sustituir":
            texto = texto.replace(ancla, cuerpo.rstrip("\n"), 1)
        elif op == "parrafo":
            # del ancla (el comienzo de un párrafo) hasta el final del párrafo (la siguiente línea en blanco)
            i = pos[0]
            fin = texto.find("\n\n", i)
            fin = len(texto) if fin < 0 else fin + 1
            texto = texto[:i] + cuerpo.rstrip("\n") + "\n" + texto[fin:]
        elif op == "tramo":
            # «inicio|||fin»: del inicio hasta el final del fin, los dos literales (el inicio, una sola vez)
            fin_txt = ancla.split("|||", 1)[1]
            i = pos[0]
            j = texto.find(fin_txt, i)
            if j < 0:
                resultado.append({"op": op, "ancla": ancla[:80], "aplicado": False, "motivo": "no aparece el final"})
                continue
            texto = texto[:i] + cuerpo.rstrip("\n") + texto[j + len(fin_txt):]
        elif op == "tras-texto":
            texto = texto.replace(ancla, ancla + cuerpo.rstrip("\n"), 1)
        else:
            resultado.append({"op": op, "ancla": ancla, "aplicado": False, "motivo": "operación desconocida"})
            continue
        resultado.append({"op": op, "ancla": ancla[:80], "aplicado": True})
    return texto


# ---------------------------------------------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------------------------------------------
def _rel(ruta, desde):
    """Ruta relativa con barras /, para no dejar rutas de la máquina en lo generado."""
    try:
        return Path(os.path.relpath(Path(ruta).resolve(), Path(desde).resolve())).as_posix()
    except ValueError:   # otra unidad en Windows
        return Path(ruta).name


def cabecera_skill(ident, raiz_skills, origen_txt):
    raiz = raiz_skills or "la carpeta padre de esta skill"
    return (
        f"\n> **Versión para OpenCode**, generada por `portar_opencode.py` desde `{origen_txt}`. No la edites a mano:\n"
        f"> cambia el origen y vuelve a generar.\n"
        f"> - Rutas: `herramientas/…`, `referencias/…`, `plantilla_adaptador/…` son relativas a la carpeta de esta skill\n"
        f">   (la herramienta `skill` te da su «Base directory»). Las de otras skills están en `{raiz}/<skill>/…`.\n"
        f"> - Herramientas de OpenCode: `read`, `write`, `edit`, `glob`, `grep`, `shell`, `skill`, `subagent`. `shell`\n"
        f">   es Git Bash si la configuración lo fija (`\"shell\"` en opencode.jsonc); si no, en Windows es PowerShell 5.1.\n"
        f"> - `shell` deja de esperar a los 2 minutos: en las herramientas largas (`suite.py`, `red.py`, `mutacion.py`,\n"
        f">   `verificar.py`) pasa `timeout` en milisegundos o `background: true`.\n"
        f"> - OpenCode no ejecuta ganchos de Claude Code: la barrera del verificador (`ordenes_permitidas.py`) no está.\n"
        f">   Sus formas de órdenes siguen valiendo como norma, pero nada las impone.\n"
    )


def insertar_cabecera(texto, cab):
    m = re.match(r"^---\r?\n.*?\r?\n---\r?\n", texto, re.S)
    if not m:
        return cab + "\n" + texto
    return texto[:m.end()] + cab + texto[m.end():]


def portar_skill(src, dst, ident, reglas_md, reglas_cod, parches, raiz_skills, origen_txt, cuenta, sin_traducir,
                 informe):
    copiados, transformados = 0, 0
    for f in sorted(src.rglob("*")):
        if any(p in OMITIR for p in f.parts) or f.suffix == ".pyc" or f.is_dir():
            continue
        rel = f.relative_to(src)
        g = dst / rel
        g.parent.mkdir(parents=True, exist_ok=True)
        clave = f"skills/{ident}/{rel.as_posix()}"
        if f.suffix in TEXTO or f.suffix in CODIGO:
            texto = f.read_text(encoding="utf-8")
            if f.suffix in TEXTO:
                nuevo = traducir(texto, reglas_md, cuenta, clave)
                pendientes = []
                restos(nuevo, clave, RESTOS, pendientes)       # antes de la cabecera y del parche
                if rel.as_posix() == "SKILL.md":
                    nuevo = insertar_cabecera(nuevo, cabecera_skill(ident, raiz_skills, origen_txt))
                    pf = parches / f"{ident}.md" if parches else None
                    if pf and pf.exists():
                        res = []
                        nuevo = aplicar_parche(nuevo, leer_parche(pf), res)
                        informe["parches"][ident] = res
                for p in pendientes:
                    if "(o `.claude/`)" in p["texto"]:
                        continue                                # ya traducido: se nombran las dos carpetas
                    if p["texto"] not in nuevo:
                        p["tipo"] += " — resuelto por el parche"
                        informe.setdefault("resueltos_por_parche", []).append(p)
                        continue
                    sin_traducir.append(p)
            else:
                nuevo = traducir(texto, reglas_cod, cuenta, clave)
                restos(nuevo, clave, RESTOS_CODIGO, sin_traducir)
            if nuevo != texto:
                transformados += 1
            g.write_text(nuevo, encoding="utf-8", newline="")
        else:
            shutil.copy2(f, g)
        copiados += 1
    informe["skills"][ident] = {"ficheros": copiados, "transformados": transformados}


def huella(carpeta):
    h = hashlib.sha256()
    for f in sorted(carpeta.rglob("*")):
        if f.is_file() and not any(p in OMITIR for p in f.parts) and f.suffix != ".pyc":
            h.update(f.relative_to(carpeta).as_posix().encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:12]


def escribir_informe(destino, informe, reglas, sin_traducir):
    descr = {i: d for i, _, _, d in reglas}
    L = ["# Portado a OpenCode", "",
         f"- Origen: `agents/` y `skills/` (huella {informe['huella_origen']})",
         f"- Raíz de skills en OpenCode: `{informe['raiz_skills'] or '(relativa: ../<skill>/)'}`", "",
         "## Agentes", "", "| Agente | tools: de Claude Code | Permisos de OpenCode (en orden; gana la última) |", "|---|---|---|"]
    for a, d in informe["agentes"].items():
        p = "; ".join(f"{x['action']} {x['resource']} → {x['effect']}" for x in d["permisos"])
        L.append(f"| {a} | {', '.join(d['tools_claude'])} | {p} |")
    L += ["", "## Skills", "", "| Skill | Ficheros | Transformados |", "|---|---|---|"]
    for s, d in informe["skills"].items():
        L.append(f"| {s} | {d['ficheros']} | {d['transformados']} |")
    L += ["", "## Reglas aplicadas", "", "| Regla | Qué hace | Veces | Ficheros |", "|---|---|---|---|"]
    for ident, por in informe["reglas"].items():
        L.append(f"| {ident} | {descr.get(ident, '')} | {sum(por.values())} | {', '.join(sorted(por))} |")
    L += ["", "## Parches", ""]
    for s, res in informe["parches"].items():
        for r in res:
            L.append(f"- {s}: `{r['op']}` «{r['ancla'][:70]}» → {'aplicado' if r['aplicado'] else 'NO APLICADO: ' + r['motivo']}")
    res = informe.get("resueltos_por_parche", [])
    if res:
        L += ["", f"## Resueltos por el parche ({len(res)})", ""]
        L += [f"- {p['fichero']}:{p['linea']} ({p['tipo']}): {p['texto']}" for p in res]
    L += ["", "## Lo que se queda a propósito", ""]
    L += [f"- `{k}`: {v}" for k, v in SE_QUEDAN.items()]
    L += ["", "## Lo que no se traduce por diseño", "",
          "- Los .py y .js: solo se cambian rutas `~/.claude/...`; las palabras (`Edit`, `Bash`…) pueden ser datos.",
          "- Las órdenes de las skills escritas para Git Bash (`VAR=x python …`, `netstat -ano | grep`): se quedan;",
          "  la configuración de OpenCode debe fijar `\"shell\"` a Git Bash (en Windows, sin eso, es PowerShell 5.1).",
          "- El modelo de cada agente (`model:` de Claude Code): no se traslada; los agentes heredan el de la sesión.",
          "- La configuración del proveedor (`providers`, `model`, `shell`): es de cada máquina, no del paquete.",
          "- Los permisos no limitan lo que escribe `shell`: un agente con `edit` denegado puede escribir con `echo >`.",
          "- Los ganchos (`ordenes_permitidas.py`, `fin_sin_pruebas.py`): OpenCode no los ejecuta. El verificador queda",
          "  sin su barrera; los permisos de lectura de secretos la imitan para `read`, `grep` y `glob`, no para `shell`.",
          "- Los LEEME y MANUAL para personas: solo se cambia «Claude Code» por «OpenCode».", ""]
    L += ["", f"## Sin traducir ({len(sin_traducir)})", "",
          "Menciones que quedan tras las reglas. No son errores por fuerza (un «Git Bash» o un LEEME para personas),",
          "pero hay que mirarlas.", "", "| Fichero:línea | Tipo | Texto |", "|---|---|---|"]
    for s in sin_traducir:
        L.append(f"| {s['fichero']}:{s['linea']} | {s['tipo']} | {s['texto'].replace('|', '/')} |")
    (destino / "PORTADO.md").write_text("\n".join(L) + "\n", encoding="utf-8", newline="\n")


def main():
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--origen", required=True, type=Path)
    ap.add_argument("--destino", required=True, type=Path)
    ap.add_argument("--raiz-skills", help="ruta absoluta donde quedarán las skills en OpenCode (con / )")
    ap.add_argument("--parches", type=Path, default=AQUI / "parches")
    ap.add_argument("--agentes", default=",".join(AGENTES))
    ap.add_argument("--skills", default=",".join(SKILLS))
    ap.add_argument("--tolerante", action="store_true", help="no fallar si un parche no encuentra su ancla")
    ap.add_argument("--comprobar", action="store_true", help="generar aparte y comparar con --destino")
    a = ap.parse_args()
    origen, destino = a.origen.resolve(), a.destino.resolve()
    if a.comprobar:
        return comprobar(a, origen, destino)
    raiz = a.raiz_skills.replace("\\", "/") if a.raiz_skills else None
    # El origen puede ser la raíz del repositorio (agents/ y skills/ del plugin) y el destino estar dentro de ella,
    # pero nunca encima de lo que se lee.
    leido = [origen / "agents", origen / "skills"]
    if destino == origen or any(destino == l or l in destino.parents or destino in l.parents for l in leido):
        sys.exit("El destino no puede ser el origen ni estar dentro de sus agents/ o skills/.")
    for sub in ("agents", "skills"):
        if (destino / sub).exists():
            shutil.rmtree(destino / sub)                     # solo lo que genera este programa
        (destino / sub).mkdir(parents=True, exist_ok=True)
    reglas_md, reglas_cod = reglas_texto(raiz), reglas_codigo(raiz)
    cuenta, sin_traducir = {}, []
    informe = {"raiz_skills": raiz, "huella_origen": None,
               "agentes": {}, "skills": {}, "parches": {}, "reglas": cuenta, "sin_traducir": sin_traducir,
               "faltan": []}
    h = hashlib.sha256()
    for ident in [x for x in a.agentes.split(",") if x]:
        f = origen / "agents" / f"{ident}.md"
        if not f.exists():
            informe["faltan"].append(str(f))
            continue
        h.update(f.read_bytes())
        portar_agente(f, destino / "agents" / f"{ident}.md", ident, reglas_md, cuenta, sin_traducir, informe, a.parches)
    for ident in [x for x in a.skills.split(",") if x]:
        d = origen / "skills" / ident
        if not d.is_dir():
            informe["faltan"].append(str(d))
            continue
        h.update(huella(d).encode())
        portar_skill(d, destino / "skills" / ident, ident, reglas_md, reglas_cod, a.parches, raiz,
                     f"skills/{ident}", cuenta, sin_traducir, informe)
    informe["huella_origen"] = h.hexdigest()[:12]
    (destino / "portado.json").write_text(json.dumps(informe, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                                          newline="\n")
    escribir_informe(destino, informe, reglas_md, sin_traducir)
    fallidos = [(s, r) for s, res in informe["parches"].items() for r in res if not r["aplicado"]]
    print(f"Agentes: {len(informe['agentes'])} · skills: {len(informe['skills'])} · "
          f"reglas: {sum(sum(v.values()) for v in cuenta.values())} sustituciones · "
          f"parches: {sum(len(r) for r in informe['parches'].values()) - len(fallidos)} aplicados, {len(fallidos)} no · "
          f"sin traducir: {len(sin_traducir)} · faltan: {len(informe['faltan'])}")
    print(f"Informe: {destino / 'PORTADO.md'}")
    print(f"Huella del paquete: {huella(destino)}")
    if informe["faltan"]:
        print("FALTAN:", *informe["faltan"], sep="\n  ")
    codigo = 0
    if fallidos and not a.tolerante:
        for s, r in fallidos:
            print(f"PARCHE NO APLICADO en {s}: {r['op']} «{r['ancla']}»: {r['motivo']}", file=sys.stderr)
        codigo = 1
    if (sin_traducir or informe["faltan"]) and not a.tolerante:
        print(f"Quedan {len(sin_traducir)} menciones sin traducir y faltan {len(informe['faltan'])}: ver PORTADO.md",
              file=sys.stderr)
        codigo = 1
    return codigo


def comprobar(a, origen, destino):
    """Genera en una carpeta temporal con los mismos argumentos y compara byte a byte con el destino."""
    with tempfile.TemporaryDirectory(prefix="portar_") as tmp:
        nuevo = Path(tmp) / destino.name
        orden = [sys.executable, str(Path(__file__).resolve()), "--origen", str(origen), "--destino", str(nuevo),
                 "--parches", str(a.parches), "--agentes", a.agentes, "--skills", a.skills]
        if a.raiz_skills:
            orden += ["--raiz-skills", a.raiz_skills]
        r = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8",
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        if r.returncode != 0:
            print(r.stdout + r.stderr)
            return 1
        def ficheros(d):
            return {f.relative_to(d).as_posix(): f.read_bytes() for f in sorted(d.rglob("*")) if f.is_file()}
        viejo_f, nuevo_f = ficheros(destino), ficheros(nuevo)
        distintos = sorted(k for k in viejo_f.keys() | nuevo_f.keys() if viejo_f.get(k) != nuevo_f.get(k))
        print(f"Huella del paquete del repositorio: {huella(destino)} · generado ahora: {huella(nuevo)}")
        if distintos:
            print(f"DESFASADO: {len(distintos)} ficheros distintos:", *distintos[:20], sep="\n  ")
            return 1
        print("Idéntico: el paquete corresponde al origen.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
