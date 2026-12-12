# Parche de secciones de red-de-pruebas (SKILL.md) para OpenCode

Lo aplica portar_opencode.py sobre el SKILL.md ya traducido. Las operaciones están explicadas en `flujo-codigo.md`.
Todo lo que hay antes del primer bloque (este preámbulo) no se aplica.

<!-- parche: final-de-seccion "### 2. Una prueba de ataque por hallazgo elegido (contrato 9)" -->
- **En OpenCode**, `shell` deja de esperar a los 2 minutos: `prueba_ataque.py --comprobar` ejecuta cada prueba en su propio
  pytest (unos 15 s por prueba en una aplicación pequeña, medido el 12-12-2026) y su `--autoprueba` tarda unos 2 min,
  igual que la de `caracterizar.py`: pásales `timeout` en milisegundos (p. ej. 1800000) o `background: true`.
