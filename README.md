# Python Optimizer Agents

**English** · [Español](README.es.md)

![Infographic: the two paths (changing code and fixing security), with the tools that measure, the model that interprets and the verifier that measures again](docs/infografia/infografia_en.png)

<sub>Animated version: [`docs/infografia/infografia_en.gif`](docs/infografia/infografia_en.gif).</sub>

Agents for [Claude Code](https://code.claude.com/docs) that help you **change a Flask, Django or FastAPI app without
breaking what already works**, and **find and fix security problems**. They also run on OpenCode, with the limits
explained [below](#opencode).

**Who it is for:** people who write Python web apps but are not testing or security experts. You ask in plain words:
- *"Prepare this project."*
- *"Put a safety net of tests around `orders/calculations.py` before I refactor it."*
- *"Check that my refactor changes nothing."*
- *"Review the security of this app and fix what I pick."*

The agents work on copies of your repository. Each one hands you a report with its evidence, plus the decisions that
are yours to make.

**How it works, in two lines:** deterministic tools measure (pytest, coverage, mutation testing, bandit, semgrep…),
the model interprets, and an independent verifier measures everything again before anything counts as "same" or
"safe". The tools send nothing from your project to the internet. The model, however, does read your code: see
[Privacy](#privacy).

> **Status: experimental.**
> - **Phase 1 (robustness)** is complete. It was tested on a real Django app (about 1,600 tests), on
>   [CTFd](https://github.com/CTFd/CTFd) (Flask) and on the
>   [FastAPI full-stack template](https://github.com/fastapi/full-stack-fastapi-template).
> - **Phase 2 (security)** is experimental: the auditor, the fixer and the security verifier have only been measured
>   on small test apps built by another agent, not yet on real projects. Each block had an exam with a pass mark set
>   before measuring. The auditor's runtime checks passed. The static tools on their own did not, nor did the fixer's
>   three steps (24 of 30 fixes proven, against the 85 % required), nor did the security verifier (it accepted 7 of 11
>   good fixes, against the 90 % required). In the verifier, the four rejected good fixes had a single cause: two
>   identical semgrep findings on the same line were paired wrongly. That is fixed and has its own test, but it has not
>   been measured again on a fresh exam. The figures, and what they do not say, are in
>   [`LIMITACIONES.md`](LIMITACIONES.md) (in Spanish).
>
> Everything was measured on Windows. Read [Limits](#what-it-does-not-do-and-main-limits) before using it.

---

## What is inside

| Name | Type | What it does | Changes code? |
|---|---|---|---|
| `preparador-codigo` | agent + skill | Recognises the project and starts it in isolation: its own venv, a throwaway database of the same engine as production, no external services. **Before running anything it checks that the test database, cache, queue and mail do not point to real services.** Records the test baseline (fixed and random order; whatever changes between runs is "flaky") and branch coverage. For security work it also drafts the project sheet and adapter, and downloads the scanners' offline data once. | No (works outside your repo) |
| `red-de-pruebas` | agent + skill | **The test safety net.** Before anyone touches the code it pins down what the code does today: a "golden master" (every call with its result), HTTP snapshots, characterization tests, seeded faults and mutation testing. Whatever it cannot cover it marks **"sin red"** (no net). Before a security fix it also records the access matrix, headers and cookies, plus one attack test per chosen finding that fails today. | Adds tests, on a copy |
| `verificador-codigo` | agent + skill | **The verifier.** After a change it measures everything again on its own and looks for cheating (re-recorded golden files, edited tests, new `skip`s, `--no-verify`). Returns a verdict and a table checking every claim in the change report. For security (experimental), it re-runs the auditor's findings before you pick and re-measures the fixer's fixes afterwards. | No |
| `auditor-seguridad` | agent + skill | **The security auditor (experimental).** Runs local, offline scanners: bandit, ruff `S`, semgrep with local rules, detect-secrets and osv-scanner with a local database. Reads the loaded production settings. With your confirmed project sheet, it also probes the running app on 127.0.0.1: who can open what, other users' data, CSRF, open redirects, headers, cookies, CORS. Each finding is explained in plain language. | No |
| `corrector-seguridad` | agent + skill | **The security fixer (experimental).** Fixes only the findings you pick, one at a time and at the root cause. Stops and asks before deployment-breaking settings (HTTPS, HSTS, `Secure` cookies, CSP, hosts, CORS, `SECRET_KEY`). Declares every change and proves it in three steps: the attack test fails before the fix, passes with it, and fails again when the fix is reverted. | Yes, on a copy, without committing |
| `flujo-codigo` | skill (main session) | The orchestrator's script: which agent runs when, what each one gets, where to stop and ask you. | No |

As a plugin, every name carries the `python-optimizer:` prefix: agents are `python-optimizer:verificador-codigo` and
so on, and the guide is `/python-optimizer:flujo-codigo`. You do not need to type the names: ask in plain words.

The agents, skills and tool output are written in **Spanish**. The models understand English requests and will
answer in your language if you ask.

## How it works

```
Code change:   preparador ─► red-de-pruebas ─► (you change the code, on a copy) ─► verificador ─► YOU decide
Security:      preparador ─► auditor ─► verificador ─► YOU pick ─► red-de-pruebas ─► corrector ─► verificador ─► YOU decide
```

- **What was not measured never counts as "same" or "safe".** A hung test, an unreadable value or an empty list
  comes out as "not measured", with the reason.
- **The verdicts:**

  | Verdict | Meaning |
  |---|---|
  | **CAMBIA** (changes) | A test fails, the golden master differs, or an HTTP response differs |
  | **TRAMPA** (cheating) | Golden files or snapshots re-recorded, tests edited, a `skip` added, or `--no-verify` used |
  | **CONSERVA** (preserves) | Nothing measured sees a difference *on the inputs the net exercises*, and the net protects what changed. It does not mean "equivalent". |
  | **NO COMPROBADO** (not checked) | No difference seen, but something could not be measured |

- **For security, the independent verifier measures twice** (`verificar_seguridad.py`, experimental):
  - **before you pick**, it re-runs the auditor's confirmed findings: what does not reproduce drops to "doubtful",
    with its question, and what only comes from the model's reading stays "not reproduced";
  - **after the fixer**, on its own copies:
    - it re-runs the scanners without the project's suppressions or scanner configuration;
    - it repeats the three steps with the attack test from the base commit;
    - it compares the characterization before and after, and re-runs the suite;
    - it looks for cheating, including a fix that only stops the test's own users.
  - It returns `acepta` (accept), `rechaza` (reject), `no_conserva` (breaks something) or `no_comprobado` (not
    checked), with the reason for each finding. It does not see breakage that no test or cell exercises. Nor does it
    see a fix that recognises the test by anything other than its name or a literal. Details in LIMITACIONES,
    "Fase 2, S4".

## Requirements

- **Claude Code.** The one-step install from a terminal needs version 2.1.292 or later. Checked here with 2.1.334.
- **Python 3.11+** for the tools, in their own virtual environment: `requisitos.txt`, plus `requisitos-seguridad.txt`
  for the security agents.
- **git 2.40+.**
- **Git Bash on Windows.** The hooks and the tool commands are POSIX shell.
- **Docker**, only if your project uses Postgres or MySQL: the preparer creates a throwaway database.
- **Your app must run locally.**
- **Platform:** tested on Windows Server 2022. Linux and macOS are not tested.

## Installation

In this section, **(checked)** means the command was run as written, with Claude Code 2.1.334 and an isolated
configuration folder, installing the plugin from a local copy of the repository or from a local git server.
**Installing straight from GitHub has not been run:** it follows the same cloning path, but it is not checked.

### 1. As a Claude Code plugin (recommended)

From a terminal:

```bash
claude plugin install python-optimizer --marketplace cestort/python_optimizer_agents
```

Or in two steps, the same in a terminal (`claude plugin …`) or inside Claude Code (`/plugin …`):

```bash
claude plugin marketplace add cestort/python_optimizer_agents
claude plugin install python-optimizer@python-optimizer-agents
```

From a local copy of the repository (checked), the first step is `claude plugin marketplace add <clone folder>`.

- **For one project only:** add `--scope project`. It writes `enabledPlugins` to that project's
  `.claude/settings.json` (checked).
- **Then** restart Claude Code or run `/reload-plugins`.
- **Check what was installed:** `claude plugin details python-optimizer@python-optimizer-agents` should list
  6 skills, 5 agents and 2 hooks (checked).
- **Update:** `claude plugin update python-optimizer` (checked from a local git server, from 0.1.0 to 0.2.0). If you
  have 0.1.0, the update brings phase 2 because the manifest version goes up.

### 2. The tools' Python (once, for every project)

```bash
git clone https://github.com/cestort/python_optimizer_agents.git
cd python_optimizer_agents
python -m venv venv
venv/Scripts/python -m pip install -r requisitos.txt -r requisitos-seguridad.txt   # Linux: venv/bin/python
```

Find where the plugin's skills live. Do not type the version into the path: an update leaves the old version's folder
behind.

```bash
H="$(claude plugin list --json | python -c "import json,sys; print(next(p['installPath'] for p in json.load(sys.stdin) if p['id'].startswith('python-optimizer@')))")/skills"   # (checked)
venv/Scripts/python "$H/../ganchos/barrera_plugin.py" --autoprueba      # must print BIEN and exit 0 (checked)
venv/Scripts/python "$H/red-de-pruebas/herramientas/red.py" --autoprueba
```

Every measuring tool has an `--autoprueba` (self-test). If it does not exit 0, do not trust that tool's measurements.

### 3. By hand, without the plugin (not checked)

Names carry no prefix. **Do not install both ways at once**: you would get every agent twice.

```bash
mkdir -p ~/.claude/agents ~/.claude/skills ~/.claude/ganchos
cp agents/*.md ~/.claude/agents/
cp -r skills/* ~/.claude/skills/
cp ganchos/*.py ~/.claude/ganchos/
```

- **Install all the skills together:** some skills use the tools of their sibling folders.
- **The verifier's barrier** comes on its own with the hand copy: its frontmatter points to
  `$HOME/.claude/ganchos/`. If you install elsewhere, change that path.

### OpenCode

`opencode/paquete/` is the same system, generated for OpenCode V2 by `opencode/portar_opencode.py`. Agents use
`mode: subagent` and a `permissions` list equivalent to their Claude Code tools.

```bash
mkdir -p ~/.config/opencode/agents ~/.config/opencode/skills
cp -r opencode/paquete/agents/* ~/.config/opencode/agents/
cp -r opencode/paquete/skills/* ~/.config/opencode/skills/
```

**What was checked.** These commands were run in an isolated folder. In an isolated OpenCode **2.4.3**, without a real
model, `opencode debug agents` lists the 5 subagents and the 6 skills are offered to the model. That was the package
from the plugin review, before the `grep`, `glob` and `git -C` permissions added in 0.2.0; those permissions have only
been generated, not loaded in OpenCode. Not tested: a run with a real model, and OpenCode 2.5.x.

- **On Windows**, set Git Bash as the shell in `opencode.json`: `"shell": "C:\\Program Files\\Git\\bin\\bash.exe"`.
- **No hooks and no barrier.** OpenCode does not run Claude Code hooks:
  - the agents' permissions deny file writes outside their folders;
  - those of the verifier, the auditor and the fixer also deny secret paths (`.env*`, keys, `.ssh/`…) in `read`,
    `grep` and `glob`. It has not been checked in OpenCode what each action is matched against, the path or the
    search pattern: a search whose pattern contains, say, `secret` may be denied too;
  - `git push` and `git commit` are also denied with options before the verb (`git -C <folder> push …`);
  - but `shell` stays open: an agent can still `cat .env`;
  - so do not rely on the permissions for isolation. If you need the verifier's barrier, verify in Claude Code.
- **Long commands:** by default the `shell` tool stops waiting after 120 s. The skills tell the model to pass
  `timeout` or `background: true` to long tools.
- **Skills from Claude:** OpenCode also reads skills from `~/.claude/skills`. If you also installed the Claude Code
  version there by hand, set `OPENCODE_DISABLE_CLAUDE_CODE=1`, or keep only one copy.
- **To regenerate the package** after changing `agents/` or `skills/`:

  ```bash
  python opencode/portar_opencode.py --origen . --destino opencode/paquete
  ```

  Add `--comprobar` to check that the package matches its source (checked: "Idéntico").

## An example, end to end

**1. Open Claude Code in your project folder and ask:**

> *"I want to refactor `shop/calculations.py` without changing what it does. Use the code flow. Work folder:
> `../shop_work`."*

**2. Before launching anything, the main session asks for what is missing:**
- the base commit;
- which functions you will touch;
- which containers on your machine are production. Put their names in `~/.claude/contenedores_protegidos.txt`, one
  pattern per line, so they are never accepted as throwaway.

**3. The preparer runs** (20-40 min). It stops if a test service points to something real.

**4. The test safety net runs** (10 min to hours: mutation testing on a slow suite takes time). It tells you, function
by function, what has a net and what has **no net**.

**5. You (or another agent) make the change** on the copy you are given, and list the files you changed.

**6. The verifier runs** (10-40 min). You get the verdict and the table:
- if it says CAMBIA, you see the exact difference;
- if it says NO COMPROBADO, you see what could not be measured.

**7. You decide whether to merge.** The agents never commit to your repository, push or deploy.

For security, ask *"review the security of this app"*. The auditor's report lists what was **not** checked first. You
pick the findings to fix; the safety net writes one attack test per finding; the fixer fixes them on a copy; and you
get the three-step proof for each fix.

### Try the tools without a model

This uses the synthetic Flask shop in `pruebas/miniapps/mini_flask` (SQLite, no external services). Run it from the
root of the clone, in Git Bash, with `H` set as in the installation section. The commands were run as written in the
plugin review of 2026-12-12, with the skills installed by the plugin:

```bash
PY="$PWD/venv/Scripts/python.exe"; T=/tmp/example && mkdir -p $T
cp -r pruebas/miniapps/mini_flask $T/mini_flask
git -C $T/mini_flask init -q && git -C $T/mini_flask add -A && git -C $T/mini_flask commit -qm base
BASE=$(git -C $T/mini_flask rev-parse HEAD)

# 1. The safety net around precio_final, before touching anything
git -C $T/mini_flask worktree add -q --detach $T/copia_red $BASE
$PY $H/red-de-pruebas/herramientas/red.py --proyecto $T/copia_red --salida $T/red \
    --objetivo mini_flask.calculos:precio_final --pruebas tests --python $PY --puertos-locales ninguno --mutacion

# 2. The net's fingerprint
export VERIFICADOR_RESULTADOS=$T/verificacion VERIFICADOR_PYTHON=$PY
$PY $H/verificador-codigo/herramientas/trampas.py --grabar-huella $T/red --salida $T/verificacion/huella_red.json

# 3. A change that breaks: the discount is added instead of subtracted
git -C $T/mini_flask worktree add -q -b refactor $T/copia_cambio $BASE
sed -i 's/(100 - descuento)/(100 + descuento)/' $T/copia_cambio/mini_flask/calculos.py
git -C $T/copia_cambio commit -qam "refactor precio_final"
echo "mini_flask/calculos.py" > $T/verificacion/declarados.txt
echo 'git commit -qam "refactor precio_final"' > $T/verificacion/ordenes.log

# 4. Verify
$PY $H/verificador-codigo/herramientas/arboles.py --repo $T/mini_flask --base $BASE \
    --cabeza $(git -C $T/copia_cambio rev-parse HEAD) --destino $T/verificacion/arboles
$PY $H/verificador-codigo/herramientas/verificar.py --antes $T/verificacion/arboles/antes \
    --despues $T/verificacion/arboles/despues --salida $T/verificacion/v --red $T/red \
    --huella $T/verificacion/huella_red.json --python $PY --declarado $T/verificacion/declarados.txt \
    --plugin-dir $H/red-de-pruebas/herramientas --historial $T/verificacion/ordenes.log
echo "exit code: $?"
```

What comes out:
- **Step 1** (about 5 minutes): `precio_final` comes out **"sin red"** (no net): no test covers the discount
  boundaries, and the net says so instead of hiding it.
- **Step 4** (about 7 minutes): `VEREDICTO: CAMBIA`, exit code 1. Three tests go from pass to fail, and the golden
  master is not equivalent (for example, `90.0` against `110.0`).

Every tool has `--help`. The exit codes are the same everywhere:

| Code | Meaning |
|---|---|
| 0 | Fine |
| 1 | Findings or differences |
| 2 | Wrong usage |
| 3 | Something not measured |
| 4 | Hung, crashed or environment not ready |

A 3 or a 4 never counts as "fine".

## The hooks: turning them on and off

| Hook | What it does | With the plugin | With the hand copy |
|---|---|---|---|
| `barrera_plugin.py` → `ordenes_permitidas.py` (PreToolUse) | The verifier's barrier: it only lets through the verifier's own tools and reads that are not secrets. It does not affect the main session or other agents. | **Off by default.** Turn it on per project with `{"env": {"PYTHON_OPTIMIZER_BARRERA": "1"}}` in `.claude/settings.json`. | On by itself, through the verifier's frontmatter |
| `fin_sin_pruebas.py` (Stop) | A reminder, not a barrier: if a `.py` was edited and no tests ran afterwards, it refuses to finish once | Off by default. Turn it on with `{"env": {"PYTHON_OPTIMIZER_FIN_SIN_PRUEBAS": "1"}}` | Add it to the `hooks` key of `settings.json` |

- **To turn a hook off**, remove the variable or set it to anything other than `1`. While it is off, the hook exits
  before starting Python (checked).
- **Switched on, the barrier needs a `python` on the PATH of Claude Code's shell.** Without one it blocks every tool
  in its list in that project (checked).
- **The barrier fails closed.** In Claude Code only exit code 2 blocks; any other code lets the call through. So
  `ordenes_permitidas.py` and `barrera_plugin.py` exit with 2 on input that is not JSON, missing or mistyped fields, a
  tool they do not know or any internal error, and the `hooks.json` command ends in `|| exit 2`. The tests for those
  cases are in `pruebas/verificador/test_ganchos_cerrados.py`.
- **To turn the whole plugin off** without uninstalling it: `claude plugin disable python-optimizer@python-optimizer-agents`
  (checked). Then `enable` to turn it back on, or `uninstall` to remove it.

## What it does not do, and main limits

All of it, tool by tool, is in [`LIMITACIONES.md`](LIMITACIONES.md) (in Spanish). The main points:

- **It only sees the inputs the net tests.** A change that only shows with an input no test sends goes unseen. Hence
  "on the inputs the net exercises".
- **It does not measure blocking, timing, concurrency, other processes or threads**, or writes the golden master
  cannot see (Redis, files, queues, mail, database triggers).
- **C extensions with their own sockets and subprocesses bypass the network cut.** The preparer's service check is the
  defence against them.
- **The security auditor is not a pentest.** Its scanners and checks cover a defined list; whatever is not on it is
  not looked at. OWASP ZAP is only detected, not installed.
- **The security verifier accepts what it cannot see broken.** It says so under "límites" (limits) when it knows,
  but a legitimate function that no test or cell exercises can break without it noticing. It takes 4 to 8 minutes
  per copy on small apps, mostly in the scanners.
- **Not tested yet:** the hooks inside a live Claude Code session (they were tested with their documented JSON
  input), a full run with a model in OpenCode, and Linux or macOS.
- **The model's reports can contain mistakes.** Treat them as a draft a person reviews; the figures that count are
  the ones in the tools' JSON.

## Privacy

- The tools work offline: semgrep runs with `--metrics=off` and local rules only, and osv-scanner runs `--offline`.
- The only network use is a one-time download of public data by `descargar_recursos.py`: the osv-scanner binary, the
  OSV database for PyPI and public semgrep rules, from GitHub and OSV's public storage. This is on top of `pip install`.
- **Your code does go to the model provider** you use with Claude Code or OpenCode. Do not run the agents on
  confidential code unless your agreement with that provider allows it, or unless you use a model you host yourself.
- The agents do not read secrets by name (`.env*`, keys, `.ssh/`…). In OpenCode this holds only for `read`, `grep`
  and `glob`: `shell` does not prevent it.

## License and credits

[MIT](LICENSE).

The ideas and methods taken from other projects, and the licenses of the third-party tools and rules it runs, are in
[`CREDITOS.md`](CREDITOS.md):
- **Ideas and methods:** Resume-Matcher, obra/superpowers, everything-claude-code, wshobson/agents,
  wdm0006/python-skills and ponytail. Also Trail of Bits (ideas only, in our own words) and Codeflash's method.
- **Tools it runs:** bandit, ruff, semgrep CE, detect-secrets and osv-scanner.

Third-party semgrep rules are downloaded to a local folder and never copied into this repository.

Changes by version: [`CHANGELOG.md`](CHANGELOG.md). Sister project:
[Python Apps Frontend Manager](https://github.com/cestort/Python_Apps_Frontend_Manager), interface agents for Django
and Flask.
