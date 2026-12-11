"""Gancho Stop de Claude Code: un RECORDATORIO, no una barrera de seguridad. Si en el turno se editó código Python y
no hay pruebas posteriores (o fallaron), no deja terminar una vez y dice qué falta.

Solo biblioteca estándar. Se instala en settings.json (o en el frontmatter de un agente) así:

  "hooks": {"Stop": [{"hooks": [{"type": "command",
                                 "command": "python \"$HOME/.claude/ganchos/fin_sin_pruebas.py\""}]}]}

Con la instalación por PLUGIN lo registra hooks/hooks.json, apagado salvo con PYTHON_OPTIMIZER_FIN_SIN_PRUEBAS=1.

(Aquí no se añade «|| exit 2»: si el gancho no arranca, lo prudente en un recordatorio es dejar terminar.)

Qué hace, con la entrada JSON que Claude Code le pasa por stdin (transcript_path, cwd, stop_hook_active):
1. Si `stop_hook_active` es true, ya bloqueó una vez en este turno: deja terminar (nunca hay bucle).
2. Lee la transcripción desde el último mensaje ESCRITO POR LA PERSONA. No cuentan como mensaje de la persona los
   avisos que llegan con su rol: `<task-notification>`, `<system-reminder>`, `<artifact-…>`, `<command-…>`,
   `[Request interrupted…`. Así un aviso de una tarea en segundo plano no reinicia el turno ni oculta ediciones.
3. Ediciones de un .py/.pyi dentro de `cwd` (comparando por componentes de la ruta: `proyecto2/` no está dentro de
   `proyecto/`), salvo con FIN_SIN_PRUEBAS_TODO=1:
   - Edit, Write, MultiEdit, NotebookEdit;
   - Bash o PowerShell, trozo a trozo (separados por ; && || | y saltos de línea): `> x.py`, `>> x.py`, `tee x.py`,
     `sed -i … x.py`, `perl -i`, `awk -i inplace`, `cp/mv/install … x.py`, `python -c "…open(…'w'…"`, `patch`,
     `git checkout|restore|apply|reset|stash pop|stash apply|cherry-pick|merge|revert|pull`, `Set-Content`,
     `Out-File`, `Add-Content`, `Copy-Item`/`Move-Item` (también con -Destination), `rsync`, `ln`, `dd of=`.
   La extensión se mira sin distinguir mayúsculas (M.PY cuenta).
4. Ejecuciones de pruebas (por Bash o por PowerShell): solo un trozo cuyo PRIMER programa sea pytest, py.test, tox,
   nox, `make test|tests|check`, `python -m pytest`, `python -m unittest`, `python manage.py test` o las herramientas
   suite.py y verificar.py, también tras `uv run`, `poetry run`, `pipenv run`, `hatch run`, `pdm run` o el `&` de
   PowerShell, en primer plano
   (`run_in_background` no cuenta, ni un resultado «Command running in background») y con su resultado en la
   transcripción. No cuentan `echo pytest`, `pip show pytest`, `--collect-only`, `--version` ni `--help`.
   El resultado cuenta como FALLO si es un error (`is_error`) o dice «N failed», «N errors» o «Exit code N≠0»; si el
   trozo va seguido de una tubería (`pytest | tail`), el código de salida queda tapado y el resultado no se da por
   bueno.
5. Si la última ejecución de pruebas es posterior a la última edición: si pasó, deja terminar; si falló, bloquea una
   vez con «las pruebas fallaron después de tu última edición». Si no hay ninguna posterior (ni un informe en disco
   más nuevo que el .py editado: FIN_SIN_PRUEBAS_INFORMES, por defecto `informe_pruebas*`, `junit*.xml`,
   `.pruebas/*`), bloquea una vez con «no hay pruebas posteriores».
6. Si algo falla al leer, deja terminar: es un recordatorio y un gancho roto no debe atrapar a nadie.

Idea del mecanismo (Stop determinista que bloquea una vez con stop_hook_active): `delivery-gate` de
everything-claude-code (MIT). Lo que comprueba es nuestro.

  fin_sin_pruebas.py --autoprueba     casos simulados (0 si todos salen como deben; 4 si no). Los 29 de la verificación
                                      independiente están en pruebas/regresion/test_gancho_stop.py
"""
from __future__ import annotations

import glob
import json
import os
import re
import shlex
import sys
from pathlib import Path

EDITORES = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
ORDENES = {"Bash", "PowerShell"}
NO_PERSONA = ("<task-notification>", "<system-reminder>", "<artifact-", "<command-", "<local-command",
              "[Request interrupted", "Caveat:")
SEPARADORES = re.compile(r"(\|\||&&|;|\||\n)")
RE_REDIRIGE_PY = re.compile(r"(?:>>?|\btee(?:\s+-a)?|Set-Content\b.*?|Out-File\b.*?|Add-Content\b.*?)\s*[\"']?"
                            r"(?P<fichero>[^\s\"'|;&>]+\.pyi?)\b", re.I)
RE_FALLO = re.compile(r"\b\d+ (failed|errors?)\b|^FAILED\b|Exit code [1-9]|\bERROR\b collecting", re.M)
PS_COPIA = {"copy-item", "move-item", "cpi", "mi", "copy", "move", "cpp"}
GIT_ESCRIBE = {"checkout", "restore", "apply", "reset", "cherry-pick", "merge", "revert", "pull", "am", "switch"}


def _texto(contenido) -> str:
    if isinstance(contenido, str):
        return contenido
    if isinstance(contenido, list):
        return "\n".join(str(c.get("text", "")) for c in contenido if isinstance(c, dict) and c.get("type") == "text")
    return ""


def _texto_usuario(contenido) -> bool:
    """¿Es un mensaje escrito por la persona (y no resultados de herramientas ni avisos del sistema)?"""
    if isinstance(contenido, list) and any(isinstance(c, dict) and c.get("type") == "tool_result" for c in contenido):
        return False
    texto = _texto(contenido).lstrip()
    return bool(texto) and not texto.startswith(NO_PERSONA)


def leer_turno(ruta: str) -> list[dict]:
    lineas = []
    with open(ruta, encoding="utf-8", errors="replace") as f:
        for l in f:
            l = l.strip()
            if not l:
                continue
            try:
                d = json.loads(l)
            except json.JSONDecodeError:
                continue
            if isinstance(d, dict):
                lineas.append(d)
    inicio = 0
    for i, e in enumerate(lineas):
        if e.get("type") == "user" and not e.get("isMeta") and _texto_usuario((e.get("message") or {}).get("content")):
            inicio = i
    return lineas[inicio:]


def _dentro(ruta: str, cwd: str) -> bool:
    try:
        p = Path(ruta)
        if not p.is_absolute():
            return True
        return Path(os.path.realpath(p)).is_relative_to(Path(os.path.realpath(cwd)))
    except (OSError, ValueError):
        return False


def _palabras(trozo: str) -> list[str]:
    try:
        palabras = shlex.split(trozo, posix=True)
    except ValueError:
        palabras = trozo.split()
    while palabras and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", palabras[0]):
        palabras = palabras[1:]
    return palabras


def _nombre(p: str) -> str:
    return re.sub(r"\.exe$", "", p.replace("\\", "/").rsplit("/", 1)[-1], flags=re.I).lower()


LANZADORES = {("uv", "run"), ("poetry", "run"), ("pipenv", "run"), ("hatch", "run"), ("pdm", "run")}


def es_orden_de_pruebas(trozo: str) -> bool:
    w = _palabras(trozo)
    while len(w) >= 2 and (_nombre(w[0]), w[1]) in LANZADORES:      # uv run pytest, poetry run pytest…
        w = w[2:]
        while w and w[0].startswith("-"):                          # uv run --frozen pytest
            w = w[1:]
    if w and _nombre(w[0]) == "&":                                  # PowerShell: & "C:\venv\python.exe" -m pytest
        w = w[1:]
    if not w:
        return False
    if any(a in ("--collect-only", "--co", "--version", "-V", "-h", "--help") for a in w[1:]):
        return False
    p0 = _nombre(w[0])
    if p0 in ("pytest", "py.test", "tox", "nox"):
        return True
    if p0 == "make" and any(a in ("test", "tests", "check") for a in w[1:]):
        return True
    if re.fullmatch(r"python[\d.]*|py", p0):
        resto = w[1:]
        while resto and resto[0] in ("-u", "-B", "-E", "-I", "-O", "-X", "-W", "-3") or (resto and re.fullmatch(
                r"-[uBEIO]+|-X\S+|-W\S+|-3(\.\d+)?", resto[0])):
            resto = resto[2:] if resto[0] in ("-X", "-W") else resto[1:]
        if len(resto) >= 2 and resto[0] == "-m" and resto[1] in ("pytest", "unittest"):
            return True
        if resto and _nombre(resto[0]) in ("suite.py", "verificar.py"):
            return True
        if len(resto) >= 2 and _nombre(resto[0]) == "manage.py" and resto[1] == "test":
            return True
    return False


def ediciones_en(trozo: str, cwd: str, todo: bool) -> list[str]:
    r = []
    for m in RE_REDIRIGE_PY.finditer(trozo):
        r.append(m.group("fichero"))
    w = _palabras(trozo)
    if w:
        p0 = _nombre(w[0])
        args = [a for a in w[1:] if not a.startswith("-")]
        destino = None
        for i, a in enumerate(w[1:], 1):                             # Copy-Item -Destination x.py (cualquier orden)
            if p0 in PS_COPIA and a.lower().rstrip(":") in ("-destination", "-dest", "-d") and i + 1 < len(w):
                destino = w[i + 1]
        if p0 in ({"cp", "mv", "install", "rsync", "ln"} | PS_COPIA) and (destino or (args[-1] if args else "")).lower().endswith((".py", ".pyi")):
            r.append(destino or args[-1])
        elif p0 == "dd" and any(a.lower().startswith("of=") and a.lower().endswith((".py", ".pyi")) for a in w[1:]):
            r += [a[3:] for a in w[1:] if a.lower().startswith("of=")]
        elif p0 == "sed" and any(a.startswith("-i") or a == "--in-place" for a in w[1:]):
            r += [a for a in args if a.lower().endswith((".py", ".pyi"))] or ["(sed -i)"]
        elif p0 == "perl" and any(a.startswith("-i") or re.fullmatch(r"-\w*i\w*", a) for a in w[1:]):
            r += [a for a in args if a.lower().endswith((".py", ".pyi"))] or ["(perl -i)"]
        elif p0 in ("awk", "gawk") and "inplace" in w:
            r += [a for a in args if a.lower().endswith((".py", ".pyi"))] or ["(awk -i inplace)"]
        elif p0 == "patch":
            r.append("(patch)")
        elif re.fullmatch(r"python[\d.]*|py", p0) and "-c" in w:
            codigo = w[w.index("-c") + 1] if w.index("-c") + 1 < len(w) else ""
            if re.search(r"open\([^)]*['\"][wax+]", codigo) or "write_text" in codigo or "write_bytes" in codigo:
                nombres = re.findall(r"['\"]([^'\"]+\.pyi?)['\"]", codigo)
                r += nombres or ["(python -c)"]
        elif p0 == "git":
            subs = [a for a in w[1:] if not a.startswith("-")]
            if subs and (subs[0] in GIT_ESCRIBE or (subs[0] == "stash" and len(subs) > 1 and subs[1] in
                                                    ("pop", "apply"))):
                r.append(f"(git {subs[0]})")
    return [x for x in r if x.startswith("(") or todo or _dentro(x, cwd)]


def analizar(entrada) -> tuple[bool, str]:
    """(bloquear, motivo)"""
    if not isinstance(entrada, dict):
        return False, "entrada que no es un objeto"
    if entrada.get("stop_hook_active"):
        return False, "ya se bloqueó una vez en este turno"
    ruta = entrada.get("transcript_path")
    if not ruta or not os.path.isfile(ruta):
        return False, "sin transcripción"
    cwd = entrada.get("cwd") or os.getcwd()
    todo = os.environ.get("FIN_SIN_PRUEBAS_TODO") == "1"
    turno = leer_turno(ruta)
    usos, resultados = [], {}
    for pos, e in enumerate(turno):
        contenido = (e.get("message") or {}).get("content")
        if not isinstance(contenido, list):
            continue
        for c in contenido:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use":
                usos.append((pos, c))
            elif c.get("type") == "tool_result":
                texto = c.get("content") if isinstance(c.get("content"), str) else _texto(c.get("content"))
                resultados[c.get("tool_use_id")] = (bool(c.get("is_error")), texto or "")
    editados, ultima_edicion, ultima_prueba, estado_prueba = [], -1, -1, None
    for pos, c in usos:
        nombre, datos = c.get("name"), c.get("input") or {}
        if not isinstance(datos, dict):
            continue
        if nombre in EDITORES:
            ruta_f = str(datos.get("file_path") or datos.get("notebook_path") or "")
            if ruta_f.lower().endswith((".py", ".pyi")) and (todo or _dentro(ruta_f, cwd)):
                editados.append(ruta_f)
                ultima_edicion = max(ultima_edicion, pos)
        elif nombre in ORDENES:
            orden = str(datos.get("command", ""))
            partes = SEPARADORES.split(orden)
            for i in range(0, len(partes), 2):
                trozo = partes[i]
                if nombre == "PowerShell":           # en PowerShell «\» separa rutas, no escapa (shlex lo comería)
                    trozo = trozo.replace("\\", "/")
                sigue = partes[i + 1] if i + 1 < len(partes) else ""
                ed = ediciones_en(trozo, cwd, todo)
                if ed:
                    editados += ed
                    ultima_edicion = max(ultima_edicion, pos)
                if es_orden_de_pruebas(trozo):                       # Bash o PowerShell
                    if datos.get("run_in_background") or c.get("id") not in resultados:
                        continue
                    error, texto = resultados[c.get("id")]
                    if "running in background" in texto:
                        continue
                    if pos >= ultima_prueba:
                        ultima_prueba = pos
                        if error or RE_FALLO.search(texto):
                            estado_prueba = "falla"
                        elif sigue == "|":
                            estado_prueba = "tapada"
                        else:
                            estado_prueba = "pasa"
    if not editados:
        return False, "no se editó ningún .py en el turno"
    unicos = sorted(set(editados))
    lista = ", ".join(unicos[:6]) + (f" y {len(unicos) - 6} más" if len(unicos) > 6 else "")
    if ultima_prueba > ultima_edicion:
        if estado_prueba == "pasa":
            return False, "hay una ejecución de pruebas que pasa después de la última edición"
        if estado_prueba == "falla":
            return True, (f"Las pruebas fallaron después de tu última edición ({lista}). Antes de terminar, arréglalas "
                          "o di con claridad qué falla, con la orden exacta y su salida. Este aviso sale una sola vez "
                          "por turno.")
        return True, ("Las pruebas se ejecutaron después de tu última edición, pero con una tubería detrás (`| tail`, "
                      "`| head`…) que tapa su código de salida: no se sabe si pasaron. Ejecútalas sin tubería y di el "
                      "resultado. Este aviso sale una sola vez por turno.")
    mtimes = []
    for f in editados:
        if f.startswith("("):
            continue
        p = Path(f) if Path(f).is_absolute() else Path(cwd) / f
        try:
            mtimes.append(p.stat().st_mtime)
        except OSError:
            pass
    patrones = os.environ.get("FIN_SIN_PRUEBAS_INFORMES", os.pathsep.join(["informe_pruebas*", "junit*.xml",
                                                                          ".pruebas/*"])).split(os.pathsep)
    if mtimes:
        limite = max(mtimes)
        for patron in patrones:
            for f in glob.glob(os.path.join(cwd, patron)):
                try:
                    if os.path.getmtime(f) > limite:
                        return False, f"informe de pruebas posterior: {f}"
                except OSError:
                    pass
    return True, (f"Has editado {len(unicos)} fichero(s) .py en este turno ({lista}) y no hay ninguna ejecución de "
                  "pruebas posterior a la última edición, ni un informe de pruebas más reciente. Antes de dar el "
                  "trabajo por terminado, pasa las pruebas (la suite completa o, si no se puede, la parte afectada) "
                  "y di el resultado con la orden exacta. Si no se pueden pasar, dilo y explica qué queda sin probar: "
                  "«no medido» no cuenta como «bien». Este aviso sale una sola vez por turno.")


# ------------------------------------------------------------------------------------------ autoprueba

def _autoprueba() -> int:
    import shutil
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="verif_gancho_stop_"))
    try:
        proyecto = tmp / "proyecto"
        proyecto.mkdir()
        (proyecto / "m.py").write_text("x = 1\n", encoding="utf-8")
        n = [0]

        def transcripcion(pasos):
            n[0] += 1
            f = tmp / f"t{n[0]}.jsonl"
            lineas = [{"type": "user", "message": {"role": "user", "content": "arregla m.py"}}]
            for i, paso in enumerate(pasos):
                if paso[0] == "USUARIO":
                    lineas.append({"type": "user", "message": {"role": "user", "content": paso[1]}})
                    continue
                herramienta, datos, resultado = paso
                lineas.append({"type": "assistant", "message": {"role": "assistant", "content": [
                    {"type": "tool_use", "id": f"t{i}", "name": herramienta, "input": datos}]}})
                if resultado:
                    lineas.append({"type": "user", "message": {"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": f"t{i}", "is_error": resultado == "error",
                         "content": {"ok": "4 passed", "error": "Exit code 1\n1 failed, 3 passed",
                                     "fondo": "Command running in background with ID: b1"}[resultado]}]}})
            f.write_text("\n".join(json.dumps(x) for x in lineas), encoding="utf-8")
            return str(f)

        py = str(proyecto / "m.py")
        ed = ("Edit", {"file_path": py, "old_string": "1", "new_string": "2"}, "ok")
        pr = ("Bash", {"command": "python -m pytest -q tests/"}, "ok")

        def bloquea(pasos, activo=False):
            return analizar({"transcript_path": transcripcion(pasos), "cwd": str(proyecto),
                             "stop_hook_active": activo})[0]

        casos = [
            ("edita y no prueba → bloquea", lambda: bloquea([ed])),
            ("edita y prueba después → deja", lambda: not bloquea([ed, pr])),
            ("prueba y luego edita → bloquea", lambda: bloquea([pr, ed])),
            ("stop_hook_active → deja (una sola vez)", lambda: not bloquea([ed], activo=True)),
            ("sin ediciones de .py → deja", lambda: not bloquea([("Edit", {"file_path": str(proyecto / "a.md")}, "ok")])),
            ("pytest --collect-only no cuenta → bloquea",
             lambda: bloquea([ed, ("Bash", {"command": "pytest --collect-only -q"}, "ok")])),
            ("prueba sin resultado (no terminó) → bloquea", lambda: bloquea([ed, ("Bash", {"command": "pytest -q"},
                                                                                   None)])),
            ("pruebas que fallan → bloquea con su mensaje",
             lambda: "fallaron" in analizar({"transcript_path": transcripcion([ed, ("Bash", {
                 "command": "pytest -q"}, "error")]), "cwd": str(proyecto)})[1]),
            ("echo pytest no son pruebas → bloquea", lambda: bloquea([ed, ("Bash", {"command": "echo pytest"}, "ok")])),
            ("pytest en segundo plano → bloquea", lambda: bloquea([ed, ("Bash", {
                "command": "pytest -q", "run_in_background": True}, "fondo")])),
            ("task-notification no reinicia el turno → bloquea", lambda: bloquea([ed, (
                "USUARIO", "<task-notification>\n<status>completed</status></task-notification>")])),
            ("edición por cp → bloquea", lambda: bloquea([("Bash", {"command": f"cp /tmp/n.py {py}"}, "ok")])),
            ("edición por git checkout → bloquea", lambda: bloquea([("Bash", {"command": "git checkout -- m.py"},
                                                                     "ok")])),
            ("carpeta hermana con prefijo común → deja", lambda: not bloquea([("Edit", {
                "file_path": str(tmp / "proyecto2" / "m.py")}, "ok")])),
            ("pytest -q; pip --version → deja", lambda: not bloquea([ed, ("Bash", {
                "command": "pytest -q; pip --version"}, "ok")])),
            # arreglos finales (segunda verificación): lanzadores, PowerShell, mayúsculas, Copy-Item
            ("uv run pytest → deja", lambda: not bloquea([ed, ("Bash", {"command": "uv run pytest -q"}, "ok")])),
            ("make test → deja", lambda: not bloquea([ed, ("Bash", {"command": "make test"}, "ok")])),
            ("pytest por PowerShell → deja", lambda: not bloquea([ed, ("PowerShell", {
                "command": "& .\\venv\\Scripts\\python.exe -m pytest -q"}, "ok")])),
            ("Write a M.PY → bloquea", lambda: bloquea([("Write", {"file_path": str(proyecto / "M.PY")}, "ok")])),
            ("Copy-Item -Destination m.py → bloquea", lambda: bloquea([("PowerShell", {
                "command": f"Copy-Item -Destination {py} -Path C:/tmp/n.py"}, "ok")])),
            ("Move-Item a m.py → bloquea", lambda: bloquea([("PowerShell", {"command": f"Move-Item C:/tmp/n.py {py}"},
                                                             "ok")])),
            ("cp -d a b.txt no es edición de .py → deja", lambda: not bloquea([("Bash", {"command": "cp -d a b.txt"},
                                                                                "ok")])),
            ("transcripción inexistente → deja (nunca atrapa)",
             lambda: not analizar({"transcript_path": str(tmp / "no.jsonl"), "cwd": str(proyecto)})[0]),
        ]
        fallos = 0
        for nombre, f in casos:
            try:
                ok = bool(f())
            except Exception as e:  # noqa: BLE001
                ok = False
                nombre += f" ({type(e).__name__}: {e})"
            fallos += not ok
            print(f"  {'OK   ' if ok else 'FALLA'} {nombre}")
        print(f"autoprueba: {len(casos) - fallos} de {len(casos)} casos como se esperaba")
        return 0 if not fallos else 4
    finally:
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
        entrada = json.loads(sys.stdin.read() or "{}")
        bloquear, motivo = analizar(entrada)
    except Exception as e:  # noqa: BLE001 — un recordatorio roto no atrapa a nadie
        print(f"fin_sin_pruebas: no pude analizar el turno ({type(e).__name__}: {e}); dejo terminar", file=sys.stderr)
        return 0
    if bloquear:
        print(motivo, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
