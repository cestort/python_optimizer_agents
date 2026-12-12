# Parche del agente verificador-codigo para OpenCode

Lo aplica portar_opencode.py sobre el cuerpo del agente ya traducido. Las operaciones están explicadas en
`flujo-codigo.md`. Todo lo que hay antes del primer bloque (este preámbulo) no se aplica.

<!-- parche: tramo "Cómo ejecutas órdenes (el gancho `ordenes_permitidas.py`|||estas formas valen igual sin él):" -->
Cómo ejecutas órdenes (en OpenCode no hay gancho que lo imponga: estas formas son la norma y las cumples tú):

<!-- parche: sustituir "El gancho los niega en `read`, `grep`, `glob` y en `cat`/`head`/`diff`." -->
Tus permisos de `read`, `grep` y `glob` los niegan; con `shell` (`cat`, `head`, `diff`) nada lo impide: no los leas.

<!-- parche: sustituir "Si el gancho bloquea algo, usa la herramienta que" -->
Si un permiso bloquea algo, usa la herramienta que
