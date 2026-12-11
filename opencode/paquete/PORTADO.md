# Portado a OpenCode

- Origen: `agents/` y `skills/` (huella bf884677e166)
- Raíz de skills en OpenCode: `(relativa: ../<skill>/)`

## Agentes

| Agente | tools: de Claude Code | Permisos de OpenCode (en orden; gana la última) |
|---|---|---|
| preparador-codigo | Read, Glob, Grep, Write, Edit, Bash, PowerShell, Skill | * * → deny; read * → allow; glob * → allow; grep * → allow; edit * → allow; shell * → allow; skill * → allow; external_directory * → allow; shell git push * → deny; shell git commit * → deny; subagent * → deny; question * → deny; webfetch * → deny; websearch * → deny |
| red-de-pruebas | Read, Glob, Grep, Write, Edit, Bash, PowerShell, Skill | * * → deny; read * → allow; glob * → allow; grep * → allow; edit * → allow; shell * → allow; skill * → allow; external_directory * → allow; shell git push * → deny; shell git commit * → deny; subagent * → deny; question * → deny; webfetch * → deny; websearch * → deny |
| verificador-codigo | Read, Glob, Grep, Write, Bash, Skill | * * → deny; read * → allow; glob * → allow; grep * → allow; shell * → allow; skill * → allow; read *.env → deny; read */.env* → deny; read *.pem → deny; read *.key → deny; read *.p12 → deny; read *.pfx → deny; read */id_* → deny; read *secret* → deny; read *credentials* → deny; read */secretos/* → deny; read */secrets/* → deny; read */.ssh/* → deny; read */.gnupg/* → deny; read */.aws/* → deny; read */.git/config → deny; edit */verificacion/* → allow; edit */Temp/verif* → allow; edit /tmp/verif* → allow; external_directory * → allow; shell git push * → deny; shell git commit * → deny; subagent * → deny; question * → deny; webfetch * → deny; websearch * → deny |

## Skills

| Skill | Ficheros | Transformados |
|---|---|---|
| preparador-codigo | 22 | 2 |
| red-de-pruebas | 15 | 1 |
| verificador-codigo | 16 | 1 |
| flujo-codigo | 1 | 1 |

## Reglas aplicadas

| Regla | Qué hace | Veces | Ficheros |
|---|---|---|---|
| plugin-nombre | nota del nombre con prefijo de plugin → fuera | 3 | agents/preparador-codigo.md, agents/red-de-pruebas.md, agents/verificador-codigo.md |
| lista-herramientas | «Read, Glob y Grep» → «`read`, `glob` y `grep`» | 6 | agents/verificador-codigo.md, skills/verificador-codigo/SKILL.md |
| write-solo | «Write solo» → «`write` solo» | 1 | agents/verificador-codigo.md |
| claude-code | Claude Code → OpenCode | 3 | skills/flujo-codigo/SKILL.md, skills/preparador-codigo/LEEME.md |
| plugin-parrafo | párrafo «Nombres» del plugin → fuera | 1 | skills/flujo-codigo/SKILL.md |
| ruta-skill-hermana | <skill>/herramientas/ → ruta de la skill hermana en OpenCode | 1 | skills/flujo-codigo/SKILL.md |

## Parches

- agente-verificador-codigo: `tramo` «Cómo ejecutas órdenes (el gancho `ordenes_permitidas.py`|||estas forma» → aplicado
- agente-verificador-codigo: `sustituir` «El gancho los niega en `read`, `grep`, `glob` y en `cat`/`head`/`diff`» → aplicado
- agente-verificador-codigo: `sustituir` «Si el gancho bloquea algo, usa la herramienta que» → aplicado
- preparador-codigo: `tramo` «después la completa, en|||segundo plano.» → aplicado
- verificador-codigo: `sustituir` «## Cómo ejecutas órdenes (gancho PreToolUse, deniega por defecto)» → aplicado
- verificador-codigo: `tramo` «El agente lleva el gancho `ordenes_permitidas.py`|||Sigue estas formas» → aplicado
- verificador-codigo: `tramo` «  El gancho niega `.env*`|||Si para comprobar algo hace falta un secre» → aplicado
- verificador-codigo: `quitar-seccion` «## El gancho Stop `fin_sin_pruebas.py` es un recordatorio, no una barr» → aplicado
- flujo-codigo: `parrafo` «**Rutas.** `<skills>` es la carpeta padre de esta skill» → aplicado
- flujo-codigo: `sustituir` «Lanza en segundo plano y no dupliques el trabajo de un agente mientras» → aplicado
- flujo-codigo: `sustituir` «- su transcripción (`~/.claude/projects/<proyecto>/<sesión>.jsonl`) o » → aplicado
- flujo-codigo: `quitar-seccion` «## 7. Los ganchos» → aplicado

## Resueltos por el parche (7)

- skills/preparador-codigo/SKILL.md:260 (segundo plano (revisar a mano si habla de lanzar agentes) — resuelto por el parche): segundo plano.
- skills/flujo-codigo/SKILL.md:20 (ruta .claude — resuelto por el parche): `flujo-codigo/`): `~/.claude/skills` con la copia a mano; con el plugin, la carpeta `skills/` del plugin
- skills/flujo-codigo/SKILL.md:21 (ruta .claude — resuelto por el parche): (`~/.claude/plugins/cache/python-optimizer-agents/python-optimizer/<versión>/skills`). El `requisitos.txt` del venv de
- skills/flujo-codigo/SKILL.md:93 (segundo plano (revisar a mano si habla de lanzar agentes) — resuelto por el parche): Lanza en segundo plano y no dupliques el trabajo de un agente mientras corre. **Como mucho dos procesos pesados a la
- skills/flujo-codigo/SKILL.md:166 (ruta .claude — resuelto por el parche): - su transcripción (`~/.claude/projects/<proyecto>/<sesión>.jsonl`) o un registro de órdenes: git no guarda
- skills/flujo-codigo/SKILL.md:260 (ruta .claude — resuelto por el parche): agente. Se instala en `~/.claude/ganchos/` (ver el README).
- skills/flujo-codigo/SKILL.md:263 (ruta .claude — resuelto por el parche): `PYTHON_OPTIMIZER_BARRERA=1` en el entorno de la sesión (la clave `env` del `.claude/settings.json` del

## Lo que se queda a propósito

- `contenedores_protegidos.txt`: las herramientas leen ~/.claude/contenedores_protegidos.txt con cualquier arnés
- `o ~/.claude/ganchos`: versiones.py también mira los ganchos de una copia a mano de Claude Code; si no hay, nada

## Lo que no se traduce por diseño

- Los .py y .js: solo se cambian rutas `~/.claude/...`; las palabras (`Edit`, `Bash`…) pueden ser datos.
- Las órdenes de las skills escritas para Git Bash (`VAR=x python …`, `netstat -ano | grep`): se quedan;
  la configuración de OpenCode debe fijar `"shell"` a Git Bash (en Windows, sin eso, es PowerShell 5.1).
- El modelo de cada agente (`model:` de Claude Code): no se traslada; los agentes heredan el de la sesión.
- La configuración del proveedor (`providers`, `model`, `shell`): es de cada máquina, no del paquete.
- Los permisos no limitan lo que escribe `shell`: un agente con `edit` denegado puede escribir con `echo >`.
- Los ganchos (`ordenes_permitidas.py`, `fin_sin_pruebas.py`): OpenCode no los ejecuta. El verificador queda
  sin su barrera; los permisos de lectura de secretos la imitan solo para `read`, no para `shell`.
- Los LEEME y MANUAL para personas: solo se cambia «Claude Code» por «OpenCode».


## Sin traducir (0)

Menciones que quedan tras las reglas. No son errores por fuerza (un «Git Bash» o un LEEME para personas),
pero hay que mirarlas.

| Fichero:línea | Tipo | Texto |
|---|---|---|
