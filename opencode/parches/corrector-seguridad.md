# Parche de secciones de corrector-seguridad (SKILL.md) para OpenCode

Lo aplica portar_opencode.py sobre el SKILL.md ya traducido. Las operaciones están explicadas en `flujo-codigo.md`.
Todo lo que hay antes del primer bloque (este preámbulo) no se aplica.

<!-- parche: final-de-seccion "### 4. Demostrarlo" -->
- **En OpenCode**, `shell` deja de esperar a los 2 minutos: `tres_pasos.py` ejecuta cada prueba de ataque tres veces y, con
  `--suite`, la suite del proyecto dos (unos 3 min con dos hallazgos en una aplicación pequeña, medido el 12-12-2026),
  y su `--autoprueba` unos 6: pásale `timeout` en milisegundos (p. ej. 2400000) o `background: true`.
