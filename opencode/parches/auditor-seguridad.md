# Parche de secciones de auditor-seguridad (SKILL.md) para OpenCode

Lo aplica portar_opencode.py sobre el SKILL.md ya traducido. Las operaciones están explicadas en `flujo-codigo.md`.
Todo lo que hay antes del primer bloque (este preámbulo) no se aplica.

<!-- parche: final-de-seccion "### 1. Escanear" -->
- **En OpenCode**, `shell` deja de esperar a los 2 minutos y `escanear.py` tarda más con los conjuntos de terceros (unos 2 min
  en una aplicación pequeña, medido el 11-12-2026): pásale `timeout` en milisegundos (p. ej. 1800000) o
  `background: true`. Lo mismo con su `--autoprueba`.

<!-- parche: final-de-seccion "### 4. En marcha (S2)" -->
- **En OpenCode**, `shell` deja de esperar a los 2 minutos: `en_marcha.py` tarda unos 4 min en una aplicación de 250 rutas
  (CTFd, medido el 12-12-2026) y su `--autoprueba` unos 7: pásale `timeout` en milisegundos (p. ej. 2400000) o
  `background: true`.
