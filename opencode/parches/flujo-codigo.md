# Parche de secciones de flujo-codigo para OpenCode

Lo aplica portar_opencode.py sobre el SKILL.md de flujo-codigo ya traducido por las reglas. Cada bloque empieza con
una línea `<!-- parche: <operación> "<ancla>" -->` y llega hasta el siguiente bloque. El ancla debe aparecer UNA sola
vez; si no aparece (porque el origen cambió), el generador lo dice y no da el paquete por bueno.

Operaciones:
- `antes-de-titulo "<línea de título exacta>"`: inserta el bloque antes de ese título.
- `final-de-seccion "<línea de título exacta>"`: inserta el bloque al final de esa sección.
- `sustituir "<texto literal>"`: cambia ese texto por el bloque (sin el salto de línea final).
- `tras-texto "<texto literal>"`: inserta el bloque justo después de ese texto.
- `parrafo "<comienzo literal de un párrafo>"`: cambia el párrafo entero (hasta la siguiente línea en blanco).
- `tramo "<inicio>|||<fin>"`: cambia desde el inicio hasta el final del fin, los dos literales.
- `quitar-seccion "<línea de título exacta>"`: quita la sección entera y pone el bloque en su lugar.

Todo lo que hay antes del primer bloque (este preámbulo) no se aplica.

<!-- parche: parrafo "**Rutas.** `<skills>` es la carpeta padre de esta skill" -->
**Rutas.** `<skills>` es la carpeta padre de esta skill (la «Base directory» que te da la herramienta `skill` al
cargarla, sin `flujo-codigo/`): donde se copiaron las skills del paquete de OpenCode, por ejemplo
`~/.config/opencode/skills`. El `requisitos.txt` del venv de las herramientas está en la raíz del repositorio.

<!-- parche: sustituir "Lanza en segundo plano y no dupliques el trabajo de un agente mientras corre." -->
Lanza cada agente con la herramienta `subagent` (`agent`: `preparador-codigo`, `red-de-pruebas` o
`verificador-codigo`; `description`; `prompt`: el encargo completo). En OpenCode el agente siempre trabaja en segundo
plano y la llamada vuelve con un `sessionID`: apúntalo en `<trabajo>/sesiones.md`, porque es lo único que te deja
retomarlo (`subagent` con el mismo `sessionID`) y exportar su transcripción. Su informe llega después como un mensaje
`<background-result kind="subagent">`; no dupliques su trabajo mientras corre.

<!-- parche: sustituir "- su transcripción (`~/.claude/projects/<proyecto>/<sesión>.jsonl`) o un registro de órdenes" -->
- su transcripción (en OpenCode, `opencode session export <sessionID> > <trabajo>/sesion_<agente>.json`) o un registro
  de órdenes

<!-- parche: quitar-seccion "## 7. Los ganchos" -->
## 7. Los ganchos

OpenCode no ejecuta los ganchos de Claude Code.

- **El verificador corre sin su barrera** (`ordenes_permitidas.py`). Sus permisos le niegan escribir fuera de
  `verificacion/` (o una carpeta `verif*` de la temporal) y leer secretos con `read`, `grep` y `glob`, pero `shell`
  puede escribir y leer cualquier cosa: los permisos de OpenCode no frenan lo que hace la consola.
- Díselo a la persona antes del paso 4 y apúntalo en el informe final: «el verificador corrió sin su barrera
  (OpenCode)». Si el verificador tiene que correr con barrera, que lo haga en Claude Code.
- El recordatorio `fin_sin_pruebas.py` tampoco está: comprueba tú que hay pruebas después de la última edición.

<!-- parche: final-de-seccion "### 6. El verificador revisa al corrector" -->
- **En OpenCode**, la transcripción del corrector para `--historial` es la exportación de su sesión
  (`opencode session export <sessionID> > <trabajo>/sesion_corrector.json`); el vigilante busca las órdenes en sus
  campos `command`. `shell` deja de esperar a los 2 minutos: `verificar_seguridad.py` (de 5 a 15 minutos por copia con los
  escáneres, la suite y la caracterización), `tres_pasos.py`, `caracterizar.py --grabar` y el vigilante con una copia
  grande necesitan `timeout` en milisegundos (p. ej. 2400000) o `background: true`.
