# Parche de secciones de verificador-codigo (SKILL.md) para OpenCode

Lo aplica portar_opencode.py sobre el SKILL.md ya traducido. Las operaciones están explicadas en `flujo-codigo.md`.
Todo lo que hay antes del primer bloque (este preámbulo) no se aplica.

<!-- parche: sustituir "## Cómo ejecutas órdenes (gancho PreToolUse, deniega por defecto)" -->
## Cómo ejecutas órdenes (en OpenCode, sin gancho: la norma la cumples tú)

<!-- parche: tramo "El agente lleva el gancho `ordenes_permitidas.py`|||Sigue estas formas aunque no esté. Solo pasan:" -->
En Claude Code el agente lleva el gancho `ordenes_permitidas.py`, que deniega por defecto. **OpenCode no ejecuta
ganchos:** tus permisos solo te niegan escribir con `write`/`edit` fuera de tu carpeta de resultados y leer secretos
con `read`, `grep` y `glob`; con `shell` nada te frena. Sigue estas formas igual y di en el informe «sin barrera
(OpenCode)». Solo valen:

<!-- parche: tramo "  El gancho niega `.env*`|||Si para comprobar algo hace falta un secreto, es" -->
  Tus permisos de `read`, `grep` y `glob` niegan `.env*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_*`, `*secret*`,
  `credentials*`, `.git/config` y las carpetas `secretos/`, `secrets/`, `.ssh/`, `.gnupg/`, `.aws/`; con `shell`
  (`cat`, `head`, `diff`) nada lo impide: no los leas. Si para comprobar algo hace falta un secreto, es

<!-- parche: sustituir "el gancho niega una opción que no esté en su lista;" -->
en OpenCode no hay gancho que niegue las demás opciones: cíñete a su lista;

<!-- parche: quitar-seccion "## El gancho Stop `fin_sin_pruebas.py` es un recordatorio, no una barrera" -->
## Sin ganchos en OpenCode

OpenCode no ejecuta los ganchos de Claude Code: ni la barrera `ordenes_permitidas.py` ni el recordatorio
`fin_sin_pruebas.py`. Lo que impide escribir en el proyecto es que trabajas en copias, tus permisos de `edit` (solo
en la carpeta de resultados) y la validación de las herramientas; `shell` puede escribir en cualquier sitio, así que
no lo uses para eso.
