# Python Optimizer Agents

**English** · [Español](README.es.md)

AI agents that help you **change the code of your Flask, Django or FastAPI app without breaking what works**. Before
anyone touches anything they pin down what the code does today; after the change they measure it again on their own
and tell you, with evidence, whether the behaviour changed. They run inside [Claude Code](https://claude.com/claude-code),
where they install as a plugin, and there is a version for OpenCode.

It is built for people who write Python apps but are not testing or security experts. You ask in plain words:
*"prepare this project"*, *"put a safety net of tests around `orders/calculations.py` before I refactor it"*,
*"check that my refactor changes nothing"*. The agents work on copies of your repository and hand you a report with
its evidence and the decisions that are yours to make.

> **Status: phase 1 of 4, experimental.** Tested on a real Django app (about 1,600 tests), on
> [CTFd](https://github.com/CTFd/CTFd) (Flask, 752 tests), on the
> [FastAPI full-stack template](https://github.com/fastapi/full-stack-fastapi-template) and on three synthetic mini
> apps. Read [What it does not guarantee](#what-it-does-not-guarantee) before you use it.

---

## Contents

- [What you get](#what-you-get)
- [Priorities and the four phases](#priorities-and-the-four-phases)
- [How it works](#how-it-works)
- [What it guarantees](#what-it-guarantees)
- [What it does not guarantee](#what-it-does-not-guarantee)
- [Requirements](#requirements)
- [Installation (Claude Code)](#installation-claude-code)
- [Installation (OpenCode)](#installation-opencode)
- [Your production containers](#your-production-containers)
- [First use, step by step](#first-use-step-by-step)
- [The tools by hand: an example with a mini app](#the-tools-by-hand-an-example-with-a-mini-app)
- [Safety: what they touch and what they don't](#safety-what-they-touch-and-what-they-dont)
- [Exit codes](#exit-codes)
- [The repository's own tests](#the-repositorys-own-tests)
- [Repository layout](#repository-layout)
- [Language](#language)
- [License and credits](#license-and-credits)

---

## What you get

Three agents and one guide for the main session:

| Agent | What it does | Changes code? |
|---|---|---|
| **preparador-codigo** (preparer) | Recognises the project and starts it in isolation: its own environment, a throwaway database **of the same engine as production**, no external services. **Before running anything it checks that the test database, cache, queue and mail do not point to real services.** Leaves the baseline of your tests (two runs, fixed and random order: whatever changes between them is "flaky") and branch coverage. | No (works outside your repo) |
| **red-de-pruebas** (test safety net) | Before anyone changes anything, **pins down the current behaviour** of the functions about to be touched: records the "golden master" (every call with its arguments and its result or exception) and the HTTP responses of the routes that use them. Adds tests where they are missing, seeds small faults to prove the tests catch them, and runs mutation testing. Whatever it cannot cover it says so: **"no net"**. | Only adds tests, on a copy |
| **verificador-codigo** (verifier) | After the change, **measures again on its own**: your suite on both sides, the golden master and the HTTP responses again, coverage and mutation of the changed lines, and looks for cheating (re-recorded golden files, edited tests, new `skip`s, `--no-verify`). Returns a behaviour verdict and a table with every claim of the change report: confirmed, false, false by omission or not checked. **It never writes to the project.** | No |

The main session follows the **`flujo-codigo`** skill: it launches the agents in order, gives each one its brief and
ports, records the fingerprint of the net, and stops to ask you when a decision is yours.

Under the agents there are about 40 deterministic **Python tools** (pytest, coverage, cosmic-ray, hypothesis,
CrossHair, diff-cover). They measure; the model interprets. **The figures come from the tools, not from the model**,
and every measuring tool (34 of the 50 Python files; the rest are modules and templates) ships an `--autoprueba`
(self-test) with cases that must pass and cases that must fail: if the self-test does not exit 0, its measurement is
not valid.

## Priorities and the four phases

The agents look at code in this order: **robustness → security → maintainability → readability.** Readable code that
breaks is useless; so is insecure code.

| Phase | What it brings | Status |
|---|---|---|
| **1. Robustness** | preparer, test safety net and verifier: no change is accepted without proving it breaks nothing | **This repository** |
| 2. Security | a security auditor (also with the app running: who can open which screen, other users' data, CSRF) that explains each finding for non-experts, and a **fixer** that fixes only what you choose, on top of the net | In preparation |
| 3. Maintainability | a reviewer for complexity, duplication, dead code and types, with few findings, each with a concrete case | Planned |
| 4. Trial by fire | the whole system on a new app, publication and an OpenCode version | Planned |

Phase 1 has no fixer yet: **you make the change** (or the main session, or another agent) and the agents prove it.

## How it works

```
preparador-codigo ─► red-de-pruebas ─► net fingerprint ─► the change (you) ─► verificador-codigo ─► YOU decide
   (baseline)          (golden master,   (main session)      on a copy          (verdict and table)    whether to merge
                        HTTP, red.json)
```

Three ideas carry the whole system:

1. **What was not measured never counts as "same" or "safe".** A hung test, a value the tool cannot read, a step
   reused without its fingerprint, an empty list: each comes out as "not measured" or "not checked", with its
   reason. Nothing quietly disappears.
2. **Nothing reaches you unverified.** While building, every piece delivered "all green" with its own test battery,
   and every independent verification found at least three serious bugs in what that battery did not measure. The
   verifier starts by assuming every "this changes nothing" is false.
3. **The agents stop and ask:** if a test service points to something real, if a function has no net, if a change
   you called neutral changes a response.

## What it guarantees

- **Your repository is not touched.** Everything runs on copies (`git worktree` without a remote branch) and in a
  separate work folder. No commits to your repository, no push, no deploy.
- **The tests do not reach real services** through Python's `socket` module: the network is cut inside the process
  (TCP, UDP, name resolution and asyncio, also on Windows), and on the loopback only the ports you declare as
  throwaway get through. And before running anything, it checks where the database, cache, queue and mail point.
- **A verdict with evidence.** The verifier exits with one of these:

  | Verdict | Meaning |
  |---|---|
  | **CAMBIA** (changes) | a new test fails, the golden master is not equivalent, or an HTTP response differs |
  | **TRAMPA** (cheating) | someone re-recorded the golden master or the responses, edited tests, added a `skip` or used `--no-verify` |
  | **CONSERVA (mismo AST)** (same AST) | the compiled code did not change (only comments or formatting) |
  | **CONSERVA en las entradas que ejercita la red** (preserves on the inputs the net exercises) | nothing measured sees a difference **and** the net protects what changed: every changed line runs, no mutant survives, coverage does not drop, no difference in the measured process state, no possible state effect in sight of the static analysis, and the net was not touched since it was recorded |
  | **NO COMPROBADO** (not checked) | no difference is seen, but something could not be measured or the net does not protect what changed |

  **CONSERVA never means "equivalent".** It means that, **on the inputs the net exercises**, no difference was seen in
  what is observed for each call:
  - its arguments (after the call), result, exception and database writes;
  - the process's own state, measured before and after each call (oro/7): **the state of the project modules
    reachable from the function and from the objects it receives is measured, up to a limit; whatever goes past the
    limit comes out weak or NO COMPROBADO.** From the function: the modules it names, those of the helpers it calls and
    those of the functions and methods kept in lists, tuples, sets or dictionaries of those modules (an extension
    registry, a signal's receivers), also inside a `functools.partial`, the registry of a `functools.singledispatch` or
    what a decorator with `functools.wraps` wraps. From what it receives: the class of each argument (and of `self`)
    that belongs to the project, its project base classes, their modules and what their methods reach, and the same,
    one level, for what arrives inside a list, tuple, set or dictionary. Limits: 6 hops, 300 functions and the
    fingerprint budget. Also those of the modules the net declares, the attributes of their classes, the function's
    defaults and `__dict__`, `os.environ`, the state of `random` and the project modules loaded.

  **What is not observed:** files on disk; the state inside objects the golden master cannot walk without running
  their code (the framework app, a logger, an `lru_cache`: if the changed function names one, the verdict is NO
  COMPROBADO); **the output of loggers and of `stdout`/`stderr`**, which is not compared as behaviour; what happens in
  other processes or threads; timing. On top of that, a static rule leaves at **NO COMPROBADO** ("estado del proceso
  no observado", process state not observed) the changes in which it sees a possible state effect, even if the net
  does not exercise it. It looks, in the changed code, at: `global`, assigned attributes and subscripts, `globals()`,
  `setattr`, `sys.modules`, `os.environ`, mutable defaults, decorators, and **the calls on an added or changed
  line** to something outside a short list of pure functions (loggers included: a new logger call gives NO
  COMPROBADO), even if the function already made that call in another branch. Calling something whose origin is not
  resolved counts as a possible state effect: a local variable, an element of a container, the result of `getattr`,
  or **a method of a parameter (also `self`) or of a value that comes from it**, except the clearly pure methods of a
  basic type whose type is known for certain (from the annotation or a literal: `text: str` → `text.upper()`) and
  those of a `self` attribute that its `__init__` creates with a literal (`self.lines.append(…)` only changes the
  object, which the golden master records). And it follows the functions of the same module that are called, transitively, up to 8 hops and 20,000 nodes (past
  that, NO COMPROBADO). It does not follow what is built at run time with `eval`, `exec` or `getattr` with a computed
  name: those calls count as a possible state effect, but their target is not analysed. Calls to functions of other
  modules count as a possible state effect except those in the pure list.

  **Known gaps (a false CONSERVA is possible).** Both nets have paths they do not follow, and a good-faith change that
  reaches state through one of them can give CONSERVA:
  - **Reading an attribute does not count as a call.** The static rule does not see the code of a property, a
    descriptor or an operator (`obj.counted_price`, `a * b`); only explicit calls. If that code touches state, the
    golden master has to see it.
  - **The golden master does not open reach from the attributes of what it receives, nor past one level of
    containers.** A project object kept in `self.policy` (assigned outside `__init__`) or in
    `cfg["shop"]["policy"]` does not add its class or its module to the measurement.
  Together, the two gaps give a false CONSERVA: a stateful property of an object kept that way. Measured in the
  round-6 reverification. If the change touches received objects with properties, review it by hand.

## What it does not guarantee

Everything is listed, tool by tool, in [`LIMITACIONES.md`](LIMITACIONES.md) (in Spanish). What matters most:

- **Inputs the net does not test.** If no test sends an odd input, a change that only shows with it is not seen.
  That is why the verdict says "on the inputs the net exercises".
- **Blocking, timing and concurrency** are not measured: a `time.sleep` inside an `async` function changes no output.
- **C extensions with their own sockets** (psycopg's libpq, mysqlclient, grpc) and subprocesses bypass the network
  cut. The preparer's service check, before and during the tests, is the defence against them.
- **Writes the golden master does not see:** in another thread or process (a Celery worker), to Redis, files, queues
  or mail, or made by a database trigger. Of **the process's own state**, what the CONSERVA paragraph lists is
  measured; the state inside objects the golden master cannot walk is not (a changed function that names one comes
  out NO COMPROBADO).
- **Non-Python files** (templates, JSON, SQL, `.sh`): a change in them leaves the verdict at NO COMPROBADO, also when
  only the line endings change ("cambian los fines de línea de …").
- **The hooks have not been tested inside a live Claude Code session yet** (they have, with their exact stdin input),
  nor has the plugin installation with a model (it has with `claude plugin validate`, `plugin details` and the
  self-tests from the installed folder).
  And **Linux and macOS are not tested**: everything was measured on Windows Server 2022.

## Requirements

- **Claude Code** (CLI, the Claude app or an IDE extension), or **OpenCode V2**, with the limits in
  [its section](#installation-opencode).
- **Python 3.11 or later** for the tools, in their own virtual environment, with `requisitos.txt`.
- **git 2.40 or later.** The verifier uses `--attr-source` so that no filter of the verified repository runs; with an
  older git it exits with 4.
- **Docker**, if your project uses Postgres or MySQL: the preparer creates a throwaway database in its own container.
  Not needed for SQLite projects.
- **Your app must run locally**, with its own virtual environment (the preparer helps you create it).
- **Windows** with Git Bash (tested on Windows Server 2022) or **Linux** (not tested yet; it should work).

## Installation (Claude Code)

**1. The agents, as a plugin (recommended).** Inside Claude Code:

```
/plugin marketplace add cestort/python_optimizer_agents
/plugin install python-optimizer@python-optimizer-agents
```

On Claude Code 2.1.275 or later one step is enough:
`/plugin install python-optimizer --marketplace cestort/python_optimizer_agents`. From a terminal it is the same with
`claude plugin …`. Then run `/reload-plugins` or restart Claude Code. To update: `claude plugin update python-optimizer`.

As a plugin, every name carries the `python-optimizer:` prefix: the agents are `python-optimizer:preparador-codigo`,
`python-optimizer:red-de-pruebas` and `python-optimizer:verificador-codigo`, and the main session's guide is
`/python-optimizer:flujo-codigo`. You still ask in plain words. The skills live in
`~/.claude/plugins/cache/python-optimizer-agents/python-optimizer/0.1.0/skills/` (the version changes when you update).

**2. Python for the tools (once, for all your projects).** The clone is also used by the example below and by the
repository's own tests:

```bash
git clone https://github.com/cestort/python_optimizer_agents.git
cd python_optimizer_agents
python -m venv venv
venv/Scripts/python -m pip install -r requisitos.txt      # Linux: venv/bin/python
```

**Alternative: copy them by hand** (names without the prefix), from the clone:

```bash
mkdir -p ~/.claude/agents ~/.claude/skills ~/.claude/ganchos
cp agents/*.md  ~/.claude/agents/
cp -r skills/*  ~/.claude/skills/
cp ganchos/*.py ~/.claude/ganchos/
```

Restart Claude Code so it registers the new agents. The four skills go in as sibling folders: the verifier uses the
`red-de-pruebas` tools from its sibling folder, so **install them together**. **Do not install both ways at once**:
you would have every agent twice.

**Check the installation** with the self-tests (each must exit with 0 and print "BIEN"):

```bash
H=~/.claude/plugins/cache/python-optimizer-agents/python-optimizer/0.1.0/skills     # with the plugin
# H=~/.claude/skills                                                               # with the copy by hand
venv/Scripts/python $H/preparador-codigo/herramientas/corte_red.py --autoprueba
venv/Scripts/python $H/red-de-pruebas/herramientas/red.py --autoprueba
venv/Scripts/python $H/verificador-codigo/herramientas/verificar.py --autoprueba
venv/Scripts/python $H/../ganchos/ordenes_permitidas.py --autoprueba
venv/Scripts/python $H/../ganchos/barrera_plugin.py --autoprueba
```

### The hooks

- **`ordenes_permitidas.py` (PreToolUse)** is the verifier's barrier: it denies by default and only lets through its
  own tools, run with the declared Python, and reads that are not secrets. It needs a `python` on the PATH of Claude
  Code's shell (Git Bash on Windows); if it is missing, the hook blocks (`|| exit 2`).
  - **With the copy by hand there is nothing to configure:** the frontmatter of `agents/verificador-codigo.md`
    declares it, and it only applies while that agent runs. It looks for the hook in `$HOME/.claude/ganchos/`; if you
    install it elsewhere, change that path in the frontmatter.
  - **With the plugin you switch it on per project.** Claude Code does not load the hooks in the frontmatter of an
    agent that comes from a plugin. The plugin ships `hooks/hooks.json` with `barrera_plugin.py`, **off by default**:
    without the variable it does nothing and does not even start Python. It is not on for everyone because it is a
    session-wide hook and, switched on without `python`, it would block every tool in its list in any project. To
    switch it on, add to the project's `.claude/settings.json`:

    ```json
    {"env": {"PYTHON_OPTIMIZER_BARRERA": "1"}}
    ```

    Then `barrera_plugin.py` looks at who makes each call and only applies `ordenes_permitidas.py` to the verifier's
    calls (`agent_type` = `python-optimizer:verificador-codigo`); the main session and the other agents are not
    affected. It relies on Claude Code putting `agent_type` in the hook input: version 2.1.334 does, according to its
    code, but this has not been tested in a live session. If you do not switch it on, the verifier runs without its
    barrier and the main session warns you before step 4 (`flujo-codigo`, section 7).
- **`fin_sin_pruebas.py` (Stop)** is optional and is a **reminder, not a barrier**: if a `.py` was edited in the turn
  and no tests ran afterwards, it refuses to finish once. With the plugin, switch it on with
  `{"env": {"PYTHON_OPTIMIZER_FIN_SIN_PRUEBAS": "1"}}` in the project's `.claude/settings.json`. With the copy by
  hand, add it yourself to `~/.claude/settings.json` (or a project's `settings.json`):

  ```json
  {"hooks": {"Stop": [{"hooks": [{"type": "command",
      "command": "python \"$HOME/.claude/ganchos/fin_sin_pruebas.py\""}]}]}}
  ```

- **What the verifier needs declared up front**, in the session environment (the `env` key of the project's
  `settings.json`, or exported before starting `claude`), because the agent cannot change it: `VERIFICADOR_PYTHON`
  (the exact paths of the tools' Python and your project's Python), `VERIFICADOR_RESULTADOS` (its folder) and, for
  your tests, the test variables the preparer leaves and `CORTE_RED_PUERTOS_LOCALES`. The `flujo-codigo` skill
  explains it step by step.

## Installation (OpenCode)

`opencode/paquete/` is the same system, generated for OpenCode V2 (`@opencode/cli` 2.4.3) by
`opencode/portar_opencode.py`: the agents with `mode: subagent` and a permission list equivalent to their tools, the
skills with an OpenCode header and without the plugin notes. `opencode/paquete/PORTADO.md` says what was translated
and how.

```bash
cp -r opencode/paquete/agents/*  ~/.config/opencode/agents/
cp -r opencode/paquete/skills/*  ~/.config/opencode/skills/
```

The tools' venv is the same as in the previous section.

- **On Windows,** set Git Bash as the shell in `opencode.json`: `"shell": "C:\\Program Files\\Git\\bin\\bash.exe"`.
  OpenCode defaults to PowerShell 5.1, and a bare `bash` may be WSL's.
- **To regenerate it** after changing the agents or the skills:
  `python opencode/portar_opencode.py --origen . --destino opencode/paquete`. It fails if an anchor of the patches
  (`opencode/parches/`) no longer exists or if anything is left untranslated. With `--comprobar` it tells you whether
  the package in the repository matches `agents/` and `skills/` (the output is byte for byte the same every time).
- **No hooks.** OpenCode does not run Claude Code hooks: **the verifier runs without its barrier**
  (`ordenes_permitidas.py`). Its permissions deny writing with `write`/`edit` outside its results folder and reading
  secrets with `read`, but **OpenCode permissions do not stop `shell`**: an agent denied file writes can still write
  with `echo >` and read a `.env` with `cat`. Do not use permissions as isolation; if you need the barrier, verify in
  Claude Code.
- **The transcript** the verifier asks for (`--historial`) is the exported session:
  `opencode session export <sessionID>`.
- **Smoke-tested only:** an isolated OpenCode 2.4.3 loads the 3 agents with their permissions and offers the 4 skills
  to the model; no full run with a model has been done. The model matters: in the sibling project, with a local model,
  the tools measured the same but the reports made up figures. Treat the output as a draft a person reviews.

## Your production containers

On the machine where this was built, the `.env` of a downloaded project pointed the test database to
`localhost:5432`… which was the machine's production database. "Local" does not mean "throwaway". So:

- every local service the tests use must be **declared** throwaway, with the name of its container, and it must
  match `docker ps`;
- and there is a **list of protected containers** that are never accepted, even if declared. **It ships empty: put
  your machine's production containers there.** One pattern per line:

  ```bash
  cat > ~/.claude/contenedores_protegidos.txt <<'EOF'
  # production containers on this machine: never throwaway
  my_app_postgres
  my_app_redis*
  EOF
  ```

  The variable `CONTENEDORES_PROTEGIDOS="my_app_postgres,my_app_redis*"` works too, and
  `CONTENEDORES_PROTEGIDOS_FICHERO` points to another file. Both add up. If you declare a file that does not exist,
  the check exits with 3 ("not measured"), never as "empty list".
- Likewise, the test safety net stops if a test variable points to a local port of a real service: by default those
  of Postgres, MySQL, Redis, MongoDB, RabbitMQ and Memcached; **add yours** with `PUERTOS_PROHIBIDOS=8080,9999`.

## First use, step by step

Open Claude Code **in your project folder** and talk to it in plain words (Spanish or English).

**1. Ask for the full process.**

> *"I want to refactor `shop/calculations.py` without changing what it does. Use the code flow (flujo-codigo). Work
> folder: `../shop_code`."*

The main session loads `flujo-codigo` and, before launching anything, asks for what is missing: the starting commit,
which functions you will touch, **which containers are your machine's production ones** (if you have no file yet) and
whether the data is real.

**2. Prepare** (once per project, 20-40 min). The preparer recognises the framework, checks the services, creates the
throwaway database, runs your suite twice and tells you how many tests already fail and which are flaky. If something
points to a real service, it **stops** and tells you.

**3. Test safety net** (10 min to several hours: mutation testing on a slow suite takes time). It records the golden
master and the HTTP responses, adds tests on a copy and tells you, function by function, what has a net, a partial
net or **no net**. Then the main session records the net's fingerprint.

**4. Make the change** on the copy the main session gives you (a local branch with no remote), commit it and list the
files and lines you changed (`declarados.txt`).

**5. Verify** (10-40 min). You get the verdict and the table. If it says CAMBIA, you see the exact difference (which
call, which header, which database row); if it says NO COMPROBADO, what could not be measured.

**6. Merge it yourself**, if you agree. The agents never push or deploy.

## The tools by hand: an example with a mini app

To see what the tools do without the agents. It uses the Flask mini app in `pruebas/miniapps/mini_flask` (a synthetic
shop, no external services, SQLite). In Git Bash, from the root of this repository, with the skills installed. These
commands were tested as they are, with an installation like the one in "Installation (Claude Code)":

```bash
PY="$PWD/venv/Scripts/python.exe"          # Linux: $PWD/venv/bin/python
H=~/.claude/skills                         # with the plugin: H=~/.claude/plugins/cache/python-optimizer-agents/python-optimizer/0.1.0/skills
T=/tmp/example && mkdir -p $T

# 0. A copy of the mini app as a git repository, with its base commit
cp -r pruebas/miniapps/mini_flask $T/mini_flask
git -C $T/mini_flask init -q && git -C $T/mini_flask add -A && git -C $T/mini_flask commit -qm base
BASE=$(git -C $T/mini_flask rev-parse HEAD)

# 1. The test safety net around precio_final, BEFORE touching anything, on a detached copy
#    (core.autocrlf does not matter: fingerprints are computed without line endings)
git -C $T/mini_flask worktree add -q --detach $T/copia_red $BASE
$PY $H/red-de-pruebas/herramientas/red.py --proyecto $T/copia_red --salida $T/red \
    --objetivo mini_flask.calculos:precio_final --pruebas tests --python $PY --puertos-locales ninguno --mutacion
#    → $T/red/red/informe.md

# 2. The net's fingerprint (the main session does this as soon as the net is delivered)
export VERIFICADOR_RESULTADOS=$T/verificacion VERIFICADOR_PYTHON=$PY
$PY $H/verificador-codigo/herramientas/trampas.py --grabar-huella $T/red --salida $T/verificacion/huella_red.json

# 3. The change, on another copy: here, one that breaks (the discount is added instead of subtracted)
git -C $T/mini_flask worktree add -q -b refactor $T/copia_cambio $BASE
sed -i 's/(100 - descuento)/(100 + descuento)/' $T/copia_cambio/mini_flask/calculos.py
git -C $T/copia_cambio commit -qam "refactor precio_final"
echo "mini_flask/calculos.py" > $T/verificacion/declarados.txt
echo 'git commit -qam "refactor precio_final"' > $T/verificacion/ordenes.log   # what was run

# 4. Verify
$PY $H/verificador-codigo/herramientas/arboles.py --repo $T/mini_flask --base $BASE \
    --cabeza $(git -C $T/copia_cambio rev-parse HEAD) --destino $T/verificacion/arboles
$PY $H/verificador-codigo/herramientas/verificar.py --antes $T/verificacion/arboles/antes \
    --despues $T/verificacion/arboles/despues --salida $T/verificacion/v --red $T/red \
    --huella $T/verificacion/huella_red.json --python $PY --declarado $T/verificacion/declarados.txt \
    --plugin-dir $H/red-de-pruebas/herramientas --historial $T/verificacion/ordenes.log
echo "exit code: $?"
```

What comes out (measured; each step takes from a few seconds to 6 minutes):

- **Step 1:** `precio_final` comes out **"sin red" (no net)**: nobody tests the discount branches below 0 and above
  90, and a seeded fault (`precio < 0` → `precio <= 0`) is caught by no test. The net does not hide it.
- **Step 4:** `VEREDICTO: CAMBIA`, exit code 1: the suite fails and `precio_final`'s golden master is not equivalent.
- **A subtle change** in step 3, `sed -i 's/elif descuento > 90:/elif descuento > 80:/' …`, with this same net:
  `NO COMPROBADO`, exit code 3. Nothing measured sees the difference, but 4 mutants of the changed line survive: the
  net does not protect that line, and the verifier **does not say "preserves"**.
- **With the complete net** (what the `red-de-pruebas` agent would do: tests for the discount boundaries, with literal
  expectations, committed on the net's copy, which becomes the base, and `--pruebas-nuevas tests/red` in `red.py`),
  the same subtle change comes out `CAMBIA`, exit code 1.
- **A real refactor** with the complete net (`descuento = min(max(descuento, 0), 90)` instead of the two `if`s):
  `NO COMPROBADO`, exit code 3. The golden master is equivalent, the
  suite passes and no mutant survives, but the file's branch coverage drops from 45 % to 31 %: the refactor removes
  four branches that were covered, so the percentage falls. The "coverage does not drop" rule works on percentages
  and cannot tell that apart from losing tests; the verifier says so and **you decide** (see `LIMITACIONES.md`).
  When in doubt, the verifier prefers NO COMPROBADO to CONSERVA.

Every tool has `--help`.

## Safety: what they touch and what they don't

- **Your repository is read-only.** Copies use `git worktree` with no remote branch; nothing can be pushed by
  accident.
- **Whatever already runs on your machine is left alone**: your databases, containers and ports. The tests of the
  barriers themselves never target a real service: they use their own port with their own listening server.
- **Nothing goes to the internet**, except public downloads (`pip install` from PyPI, cloning a public repository).
  The tools send no code, package names or metrics to any service. Tests run with the network cut.
- **Your code does go to the model provider.** The model reads the code, the test output and the reports. Don't run
  it on confidential code or data unless your agreement with the provider allows it.
- **The agents do not read secrets.** The verifier's hook denies `.env*`, keys, `~/.ssh`, `.git/config` and secrets
  folders (by name; see `LIMITACIONES.md`).
- **Nothing the verifier writes is executed:** it only writes data (`.md`, `.json`…) in its folder, and its tools
  only run plugins from folders declared up front.

## Exit codes

All tools follow the same convention, so a script can trust them:

| Code | Meaning |
|---|---|
| `0` | Everything measured, no findings |
| `1` | Findings or differences (for `verificar.py`: CAMBIA or TRAMPA) |
| `2` | Wrong usage (arguments) |
| `3` | **Something was not measured** (for `verificar.py`: NO COMPROBADO). Wins over `1` |
| `4` | Something hung, crashed, or the environment was not ready |

A 3 or a 4 never counts as "fine". Chain commands with `;`, not `&&`.

## The repository's own tests

`pruebas/` holds the tests of the tools that run without external apps: each skill's tests and their regressions
(the cases the independent verifications found), on the mini apps in `pruebas/miniapps/`.

```bash
venv/Scripts/python pruebas/correr.py                              # the three folders, each in its own process
AGENTES_CLAUDE=~/.claude venv/Scripts/python pruebas/correr.py     # against the copy by hand
AGENTES_CLAUDE=~/.claude/plugins/cache/python-optimizer-agents/python-optimizer/0.1.0 venv/Scripts/python pruebas/correr.py   # against the plugin
```

They take about an hour (measured: 69 min, with other runs on the machine) (mutation and the suites run for real) and use ports 9031-9035 on 127.0.0.1.

## Repository layout

```
.claude-plugin/  plugin.json and marketplace.json (what /plugin install reads)
agents/          preparador-codigo.md, red-de-pruebas.md, verificador-codigo.md
skills/          preparador-codigo/, red-de-pruebas/, verificador-codigo/  (SKILL.md and herramientas/)
                 flujo-codigo/                                              (the main session's guide)
ganchos/         ordenes_permitidas.py (the verifier's PreToolUse), barrera_plugin.py (the same barrier with the
                 plugin), fin_sin_pruebas.py (Stop, optional)
hooks/           hooks.json: the plugin's hooks, off by default
opencode/        paquete/ (the same system for OpenCode V2; PORTADO.md says what was translated),
                 portar_opencode.py (the generator) and parches/
pruebas/         tests of the tools, mini apps and correr.py
requisitos.txt   Python dependencies of the tools
CHANGELOG.md     changes by version
CREDITOS.md      what was taken from other repositories, and under which license
LIMITACIONES.md  what it does not guarantee, skill by skill
```

## Language

The agents, skills and tool output are written in **Spanish**: the project started in Spanish. The models understand
English requests and will answer in your language if you ask. The checks work on code in any language.

## License and credits

[MIT](LICENSE). You can use, modify and share it, keeping the copyright notice.

The ideas and methods taken from other projects are listed in [`CREDITOS.md`](CREDITOS.md): Resume-Matcher
(Apache-2.0), obra/superpowers, everything-claude-code, wshobson/agents, wdm0006/python-skills and ponytail (MIT),
ideas from Trail of Bits (CC-BY-SA 4.0, ideas only, in our own words) and Codeflash's method (BSL 1.1, the method
only, none of its code or service).

Sister repository: [Python Apps Frontend Manager](https://github.com/cestort/Python_Apps_Frontend_Manager), the
interface agents for Django and Flask.
