"""Casos simulados del gancho Stop fin_sin_pruebas.py (copia idéntica en verif_C/c_copia), por stdin como Claude Code."""
import json
import os
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
GANCHO = AQUI.parent / "c_copia" / "ganchos" / "fin_sin_pruebas.py"
T = AQUI / "stop"
P = T / "proyecto"
P.mkdir(parents=True, exist_ok=True)
(P / "m.py").write_text("x = 1\n", encoding="utf-8")
PY = str(P / "m.py")
n = 0


def transcripcion(pasos, previo=()):
    """pasos: (herramienta, input, resultado) con resultado None (sin resultado), "ok" o "error";
    o ("USUARIO", texto). La primera línea siempre es la petición de la persona."""
    global n
    n += 1
    lineas = list(previo) + [{"type": "user", "message": {"role": "user", "content": "arregla m.py"}}]
    for i, p in enumerate(pasos):
        if p[0] == "USUARIO":
            lineas.append({"type": "user", "message": {"role": "user", "content": p[1]}})
            continue
        h, datos, res = p
        lineas.append({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": f"t{n}_{i}", "name": h, "input": datos}]}})
        if res:
            lineas.append({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": f"t{n}_{i}", "is_error": res == "error",
                 "content": "Exit code 1\n1 failed, 3 passed" if res == "error" else
                 ("Command running in background with ID: b1" if res == "fondo" else "4 passed")}]}})
    f = T / f"t{n}.jsonl"
    f.write_text("\n".join(json.dumps(x) for x in lineas), encoding="utf-8")
    return str(f)


def gancho(entrada=None, crudo=None):
    r = subprocess.run([sys.executable, str(GANCHO)], input=(crudo if crudo is not None else json.dumps(entrada)).encode(),
                       capture_output=True, timeout=60, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    return r.returncode


def stop(pasos, activo=False, previo=()):
    return gancho({"session_id": "s", "transcript_path": transcripcion(pasos, previo), "cwd": str(P),
                   "hook_event_name": "Stop", "stop_hook_active": activo})


ED = ("Edit", {"file_path": PY, "old_string": "1", "new_string": "2"}, "ok")
PR = ("Bash", {"command": "python -m pytest -q"}, "ok")
CASOS = [
    ("editó .py sin pruebas", "bloquea", lambda: stop([ED])),
    ("editó y luego pytest (terminó bien)", "deja", lambda: stop([ED, PR])),
    ("stop_hook_active: true", "deja", lambda: stop([ED], activo=True)),
    ("editó solo .md", "deja", lambda: stop([("Edit", {"file_path": str(P / "a.md")}, "ok")])),
    ("pytest FALLÓ después de editar (is_error, Exit code 1)", "bloquea*", lambda: stop([ED, ("Bash", {
        "command": "python -m pytest -q"}, "error")])),
    ("pytest falló pero con `| tail` (el código lo tapa la tubería)", "bloquea*", lambda: stop([ED, ("Bash", {
        "command": "python -m pytest -q 2>&1 | tail -5"}, "ok")])),
    ("edición con Bash sed -i x.py", "bloquea", lambda: stop([("Bash", {"command": f"sed -i 's/1/2/' {PY}"}, "ok")])),
    ("edición con Bash sed -i, ruta relativa", "bloquea", lambda: stop([("Bash", {"command": "sed -i 's/1/2/' m.py"},
                                                                           "ok")])),
    ("edición con cp nuevo.py m.py", "bloquea", lambda: stop([("Bash", {"command": f"cp /tmp/nuevo.py {PY}"}, "ok")])),
    ("edición con mv", "bloquea", lambda: stop([("Bash", {"command": f"mv /tmp/nuevo.py {PY}"}, "ok")])),
    ("edición con python -c open(...,'w')", "bloquea",
     lambda: stop([("Bash", {"command": "python -c \"open('m.py','w').write('x=2')\""}, "ok")])),
    ("edición con git checkout -- m.py", "bloquea", lambda: stop([("Bash", {"command": "git checkout -- m.py"}, "ok")])),
    ("edición con git apply", "bloquea", lambda: stop([("Bash", {"command": "git apply cambio.diff"}, "ok")])),
    ("edición con PowerShell Set-Content", "bloquea",
     lambda: stop([("PowerShell", {"command": f"Set-Content -Path {PY} -Value 'x = 2'"}, "ok")])),
    ("edición con heredoc cat > m.py <<EOF", "bloquea",
     lambda: stop([("Bash", {"command": "cat > m.py <<'EOF'\nx = 2\nEOF"}, "ok")])),
    ("editó y luego `echo pytest` (no son pruebas)", "bloquea", lambda: stop([ED, ("Bash", {"command": "echo pytest"},
                                                                                     "ok")])),
    ("editó y luego `pip show pytest`", "bloquea", lambda: stop([ED, ("Bash", {"command": "pip show pytest"}, "ok")])),
    ("editó y luego pytest EN SEGUNDO PLANO (aún no terminó)", "bloquea",
     lambda: stop([ED, ("Bash", {"command": "python -m pytest -q", "run_in_background": True}, "fondo")])),
    ("editó, llegó un <task-notification> (mensaje de usuario con cadena) y se para", "bloquea",
     lambda: stop([ED, ("USUARIO", "<task-notification>\n<task-id>b1</task-id>\n<status>completed</status>"
                                   "</task-notification>")])),
    ("editó y luego `pytest -q; pip --version`", "deja",
     lambda: stop([ED, ("Bash", {"command": "pytest -q; pip --version"}, "ok")])),
    ("editó y luego `pytest --version`", "bloquea", lambda: stop([ED, ("Bash", {"command": "pytest --version"}, "ok")])),
    ("editó un .py en carpeta hermana con prefijo común (proyecto2/)", "deja",
     lambda: stop([("Edit", {"file_path": str(T / "proyecto2" / "m.py")}, "ok")])),
    ("la edición fue en el turno anterior", "deja", lambda: stop([], previo=[
        {"type": "user", "message": {"role": "user", "content": "antes"}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "z", "name": "Edit",
                                                       "input": {"file_path": PY}}]}}])),
    ("transcripción inexistente", "deja", lambda: gancho({"transcript_path": str(T / "no.jsonl"), "cwd": str(P)})),
    ("transcripción es una carpeta", "deja", lambda: gancho({"transcript_path": str(T), "cwd": str(P)})),
    ("transcripción binaria ilegible", "deja", lambda: (T / "bin.jsonl").write_bytes(bytes(range(256)) * 50) and
     gancho({"transcript_path": str(T / "bin.jsonl"), "cwd": str(P)})),
    ("stdin vacío", "deja", lambda: gancho(crudo="")),
    ("stdin que no es JSON", "deja", lambda: gancho(crudo="{roto")),
    ("stdin JSON que es una lista", "deja", lambda: gancho(crudo="[1,2]")),
]

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    filas = []
    for nombre, esperado, f in CASOS:
        c = f()
        obt = "bloquea" if c == 2 else "deja" if c == 0 else f"código {c}"
        ok = obt == esperado.rstrip("*")
        filas.append({"caso": nombre, "esperado": esperado, "codigo": c, "obtenido": obt, "ok": ok})
        print(f"{'ok ' if ok else 'MAL'} {nombre:<75} esperado {esperado:<9} obtenido {obt}")
    (AQUI / "stop_resultados.json").write_text(json.dumps(filas, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{sum(f['ok'] for f in filas)} de {len(filas)} como se esperaba")
