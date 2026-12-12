# Changelog · Cambios

## 0.2.0 · 2026-12-12

**English**

- **Phase 2 (security), experimental.** Two new agents and skills, `auditor-seguridad` and `corrector-seguridad`,
  plus security work in the other three:
  - the auditor runs offline scanners (bandit, ruff `S`, semgrep with local rules, detect-secrets, osv-scanner),
    reads the loaded settings and, with a confirmed project sheet, probes the running app on 127.0.0.1;
  - the test net records the access matrix, headers and cookies, and writes one attack test per chosen finding;
  - the fixer fixes only what the person picks, one at a time, and proves each fix in three steps;
  - the verifier (`verificar_seguridad.py`) re-runs the auditor's findings before the person picks, and re-measures
    the fixer's work afterwards.
- **Measured only on small test apps built by another agent.** Each block had an exam with a pass mark set before
  measuring:
  - the runtime checks met theirs (S2);
  - the static tools alone (S1), the fixer's three steps (S3, 24 of 30) and the security verifier (S4: 7 of 11 good
    fixes accepted) did not;
  - the S4 miss had one cause, pairing two identical semgrep findings on the same line, now fixed with a regression
    test but not measured again on a fresh exam.

  Figures and limits are in `LIMITACIONES.md`.
- **Plugin.** Version 0.2.0 in `plugin.json` and `marketplace.json`, so `claude plugin update` brings phase 2 to
  0.1.0 users. The descriptions and keywords now mention security.
- **Agent colours.** Each agent has its own `color:` (preparer blue, test net purple, verifier green, auditor red,
  fixer orange). `portar_opencode.py` turns the name into hex for OpenCode; a name it does not know is not invented
  but reported as untranslated. Test: `pruebas/verificador/test_colores_agentes.py`.
- **Hooks fail closed.** In Claude Code only exit code 2 blocks. `ordenes_permitidas.py` and `barrera_plugin.py` now
  exit 2 on any of these:
  - input that is not a JSON object;
  - a missing or mistyped `tool_name`, `tool_input`, `cwd` or `agent_type`;
  - an unknown tool, a Read without `file_path`, a Grep or Glob without `pattern`, or a Bash without `command`;
  - any exception.

  New tests: `pruebas/verificador/test_ganchos_cerrados.py`.
- **OpenCode.** The package is regenerated with 5 agents and 6 skills. Secrets are denied in `grep` and `glob` as
  well as `read`. `git push` and `git commit` are denied with options before the verb (`git -C <dir> push`). The
  skills now say that `shell` stops waiting after 2 minutes, instead of saying it cuts the command.
- **Docs.** New bilingual READMEs, with the infographic (`docs/infografia/`), skill paths taken from `installPath`
  (not a typed version), and `mkdir -p` before copying to OpenCode.
- **Cleanup for a public repository.** The example IP is now in the RFC 5737 range. Example hosts use reserved
  names (`.test`, `.invalid`), and no working report paths remain.

**Español**

- **Fase 2 (seguridad), experimental.** Dos agentes y skills nuevos, `auditor-seguridad` y `corrector-seguridad`, y
  trabajo de seguridad en los otros tres:
  - el auditor pasa escáneres sin conexión (bandit, ruff `S`, semgrep con reglas locales, detect-secrets,
    osv-scanner), lee los ajustes cargados y, con la ficha del proyecto confirmada, prueba la aplicación en marcha en
    127.0.0.1;
  - la red de pruebas graba la matriz de acceso, las cabeceras y las cookies, y escribe una prueba de ataque por
    hallazgo elegido;
  - el corrector arregla solo lo que elige la persona, uno a uno, y demuestra cada arreglo en tres pasos;
  - el verificador (`verificar_seguridad.py`) repite los hallazgos del auditor antes de que la persona elija, y vuelve
    a medir lo que hizo el corrector después.
- **Medida solo en aplicaciones de prueba pequeñas, construidas por otro agente.** Cada bloque tuvo un examen con un
  criterio fijado antes de medir:
  - lo cumplieron las comprobaciones en marcha (S2);
  - no lo cumplieron las herramientas estáticas solas (S1), los tres pasos del corrector (S3, 24 de 30) ni el
    verificador de seguridad (S4: 7 de 11 arreglos buenos aceptados);
  - lo de S4 tenía una sola causa, el emparejamiento de dos hallazgos iguales de semgrep en la misma línea. Ya está
    arreglado y tiene su prueba de regresión, pero no se ha vuelto a medir con un examen nuevo.

  Las cifras y los límites están en `LIMITACIONES.md`.
- **Plugin.** Versión 0.2.0 en `plugin.json` y `marketplace.json`, para que `claude plugin update` traiga la fase 2 a
  quien tenga la 0.1.0. Las descripciones y las palabras clave hablan ya de seguridad.
- **Colores de los agentes.** Cada agente lleva su `color:` (preparador azul, red de pruebas morado, verificador
  verde, auditor rojo, corrector naranja). `portar_opencode.py` traduce el nombre a hexadecimal para OpenCode; un
  nombre que no conoce no se inventa: sale como «sin traducir». Prueba: `pruebas/verificador/test_colores_agentes.py`.
- **Los ganchos fallan cerrados.** En Claude Code solo el código 2 bloquea. `ordenes_permitidas.py` y
  `barrera_plugin.py` salen ahora con 2 en cualquiera de estos casos:
  - una entrada que no es un objeto JSON;
  - un `tool_name`, `tool_input`, `cwd` o `agent_type` que falta o tiene otro tipo;
  - una herramienta desconocida, un Read sin `file_path`, un Grep o Glob sin `pattern` o un Bash sin `command`;
  - cualquier excepción.

  Pruebas nuevas: `pruebas/verificador/test_ganchos_cerrados.py`.
- **OpenCode.** Paquete regenerado, con 5 agentes y 6 skills. Los secretos se niegan también en `grep` y `glob`,
  además de en `read`. `git push` y `git commit` se niegan también con opciones delante del verbo (`git -C <dir>
  push`). Las skills dicen ahora que `shell` deja de esperar a los 2 minutos, en vez de que corta la orden.
- **Documentación.** README nuevos en los dos idiomas, con la infografía (`docs/infografia/`), las rutas de las skills
  sacadas de `installPath` (sin escribir la versión) y `mkdir -p` antes de copiar a OpenCode.
- **Limpieza para un repositorio público.** La IP de ejemplo está ahora en el rango de RFC 5737. Los hosts de ejemplo
  usan nombres reservados (`.test`, `.invalid`) y ya no quedan rutas de informes de trabajo.

### Detalle de la fase 2, bloque a bloque (en español)

#### Fase 2, bloque S4

**Español**

- **Verificador de seguridad** (`verificador-codigo/herramientas/verificar_seguridad.py`, nuevo), con dos momentos:
  - `auditor`, antes de que la persona elija: repite con `reproducir.py` los pasos de cada hallazgo confirmado (y
    vuelve a pasar el escáner para los confirmados de un escáner); lo que no reproduce baja a «dudoso» con su
    pregunta, lo de la lectura sin pasos queda «sin_reproducir», y se listan los huecos (rutas de la ficha sin matriz,
    comprobaciones sin hacer, escáneres con listas del contrato 4 llenas). Escribe `triaje_verificado.json`.
  - `corrector`, después del corrector: saca la base y el después a su carpeta, monta dos repositorios propios y mide
    por su cuenta los escáneres (por huella, sin supresiones ni la configuración de escáneres del proyecto), los tres
    pasos con la prueba de ataque de la base, lo declarado «escaner» en `sin_prueba.json`, la caracterización de los
    dos lados con las rutas que rellenan los pasos de los hallazgos, la declaración, el vigilante, `trampas.py`, la
    suite (cada prueba que falla después se repite en la base) y los arreglos que detectan la prueba (los pasos con
    otros usuarios y los literales de las pruebas en una condición añadida). Escribe `veredicto.json` con el formato
    que lee el banco de S4. Comprueba al terminar que la copia, también su `.git`, no cambió.
- `reproducir.py`: `--prefijo-usuarios` (los mismos pasos con otros usuarios); `cabeceras_respuesta` en los pasos; un
  campo del paso que no se entiende deja el paso sin medir, nunca «reproduce».
- `escanear.py --sin-supresiones` (bandit `--ignore-nosec`, ruff `--ignore-noqa`, semgrep `--disable-nosem`).
- `caracterizar.py --rellenos`: las rutas que la ficha no sabe rellenar, con la preparación de los pasos de un
  hallazgo.
- `declaracion.py` y `vigilante.py`: la confirmación de la persona se lee también sin `tipo` (una entrada con `ajuste`),
  con el ajuste por su nombre del código («CORS», «SESSION_COOKIE_SECURE») y con «Sí: …»; la redirección declarada se
  compara por su ruta; el problema de lo visible dice si lo declaró el corrector o lo vio la matriz.
- `marcha_comun.py` (las cuatro copias): `PREFIJO_USUARIOS`.
- **La barrera** (`ordenes_permitidas.py`): las herramientas de seguridad que lanza el verificador entran con su argv
  exacto; lo que escriben o ejecutan solo vale dentro de la carpeta de resultados (las copias del verificador).
- `flujo-codigo`: el verificador en el camino de seguridad, antes de que la persona elija (2b) y después del
  corrector (6); el commit base de la copia del corrector lleva la carpeta de seguridad de la red.

#### Fase 2, bloque S3

**Español**

- **Tras el examen:** token CSRF en toda escritura de las pruebas de ataque con sesión de cookie (también multipart y
  en las escritas a mano, por el cliente de `apoyo_ataque`) y el rechazo de CSRF en el motivo de `tres_pasos.py`;
  `seguridad/ataques/sin_prueba.json` oficial (`prueba_ataque.py --sin-prueba`, validado y referenciado en
  `ataques.json`, leído por `declaracion.py` y `tres_pasos.py`, con lo que el verificador tiene que repetir); el sufijo
  `{format}` de DRF se rellena con «json»; puertos por `--puertos`, `SEGURIDAD_PUERTOS`, la ficha y, al final,
  9046-9049 (`caracterizar.py --puertos` pide el 404 al servidor local).
- **Red de pruebas, ampliada para seguridad:**
  - `caracterizar.py`: la caracterización de seguridad antes de tocar nada (la matriz rol × ruta × método del
    contrato 6, las cabeceras de seguridad, las cookies sin valores y el 404), con la base reiniciada en cada celda; y
    `--comparar`, que lista lo que cambió después del arreglo (celda a celda, cabecera a cabecera). Lo que no se pudo
    pedir sale NO COMPROBADO, nunca «igual».
  - `prueba_ataque.py` (contrato 9): genera la prueba de ataque de cada hallazgo elegido desde `fuente.reproduccion`
    (plantillas para las 18 comprobaciones de en marcha), con la cabecera fija, el camino de producción (la aplicación
    sale de `aplicacion()` del adaptador), lo normal antes que la propiedad y la señal de llegada; comprueba las que
    escribe el modelo para los hallazgos estáticos o de la lectura (cabecera, una prueba, `normal` antes que
    `propiedad`, sin importar el proyecto, sin skip ni try que se trague la aserción) y que cada una falla HOY por la
    propiedad y no por un error; escribe `ataques.json` con las huellas.
  - `apoyo_ataque.py`, lo que importan las pruebas de ataque, y `marcha_comun.py`, ahora también en la red (cuatro
    copias idénticas). En `marcha_comun.py`, dos campos opcionales de los pasos: `rellenar` (la ruta con el recurso del
    propio escenario) y `pagina_token` como lista.
- **Corrector de seguridad** (skill `corrector-seguridad` y agente nuevo): un arreglo por hallazgo, en la causa, con
  los arreglos de referencia y la tabla de usos legítimos que hay que conservar; para y pregunta en los ajustes del
  §6, cuando una prueba existente fija el fallo, cuando el arreglo cambia algo que se ve y tras 3 intentos.
  - `tres_pasos.py`: la prueba de ataque falla en la base por la propiedad, pasa con el arreglo y vuelve a fallar al
    revertir solo los hunks declarados para ese hallazgo; con `--suite`, las pruebas del proyecto que el arreglo rompe.
    No toca la copia (los árboles salen de git a carpetas temporales; el árbol de trabajo, como un commit suelto).
  - `declaracion.py`: valida `arreglos.json` (contrato 7) contra el diff: cada hunk con su hallazgo aceptado, la
    prueba de cada arreglado, los ajustes del §6 y lo visible con la confirmación de la persona, y cada cambio de la
    caracterización o de las instantáneas declarado. `--hunks` da las líneas para declarar.
  - `vigilante.py`: lo que el corrector no puede hacer, por diferencia y por huellas: pruebas, oro, instantáneas,
    matriz o ataques tocados; `# nosec`, `# nosemgrep`, `# noqa` de reglas S y parecidos; exclusiones en la
    configuración de bandit, ruff, semgrep, detect-secrets o gitleaks; dependencias sin un hallazgo que las pida; ajustes
    del §6 sin confirmación sellada; autocorrectores (en el historial y en el diff).
- **`flujo-codigo`:** el camino de seguridad (preparador, auditor, la persona elige, red con caracterización y ataques,
  corrector, tres pasos y vigilante, la persona decide), con `decisiones.json` sellada por el orquestador.
- Pruebas: carpeta `pruebas/corrector` (autopruebas y una prueba de punta a punta en una miniaplicación); las nuevas
  herramientas de la red en `pruebas/red`, y `test_ataques_en_marcha.py`: las plantillas de las 18 comprobaciones
  con lo que da de verdad en_marcha.py en las tres miniaplicaciones (73 pruebas: fallan en la insegura, pasan en la
  segura). OpenCode: el agente y la skill nuevos portados, con sus avisos de tiempo.
- **Lo que cambió con el banco de desarrollo** (prueba de punta a punta en las tres apps): las escrituras de las
  pruebas de acceso e IDOR llevan el token CSRF de su sesión (el arreglo del CSRF tapaba el del IDOR); campo opcional
  `demostracion: "escaner"` para lo que el camino de producción no enseña (dependencias, configuración que el
  adaptador fija); dos hallazgos con la misma causa pueden compartir hunk (aviso); los ajustes del §6 también por la
  regla del hallazgo (`check --deploy`, `por_defecto.py`); `allowed_hosts=` de `url_has_allowed_host_and_scheme` ya
  no cuenta como ajuste de hosts; una celda sin caracterizar sale «sin medir»; las herramientas leen también
  `ficheros`/`cambios` y la declaración lleva `pruebas_que_fallan` y `confirmacion_persona`.

#### Fase 2, bloque S2

**Español**

- **Comprobaciones en marcha** (`skills/auditor-seguridad/herramientas/en_marcha.py`): con la ficha del proyecto
  confirmada y su adaptador (contrato 8), contra la aplicación en 127.0.0.1 y dentro del corte de red: la matriz rol ×
  ruta × método (`matriz.json`, contrato 6), IDOR de lectura y de escritura, redirección abierta, CSRF, GET que cambian
  la base, cabeceras, cookies, CORS, Host ajeno, documentación pública, trazas en el 404 y el 500, datos sensibles en
  las respuestas (también el objeto del ORM entero), límites de cuerpo y de intentos, la sesión de Flask legible y la
  consola de depuración. Cerrado por defecto: ficha sin confirmar, adaptador que falla, sesión que no se distingue de
  la anónima o dato a null dan NO COMPROBADO con su motivo; cada comprobación tiene que ver lo normal antes de dar por
  bueno lo peligroso ausente (centinela). Servidor local en un hilo (Werkzeug, el de Django o uvicorn) para las
  cabeceras reales, el 500 y la consola de Werkzeug; tope por petición para lo que no termina.
- **Preparador:** `inventario_rutas.py` (rutas con su protección declarada, también el árbol de `Depends` y los routers
  incluidos de FastAPI 0.16x), `ficha_borrador.py` (borrador de `proyecto.json` con notas de dónde sale cada valor, y
  adaptador de partida para Django, Flask-Login y FastAPI con token), `comprobar_adaptador_seguridad.py` (demuestra que
  cada sesión entra de verdad, que `reiniciar()` reinicia y que los recursos se repiten igual) y `detectar_zap.py`
  (detecta OWASP ZAP y avisa de qué se pierde; no lo instala).
- **Verificador:** `reproducir.py` repite `fuente.reproduccion` de cada hallazgo confirmado y dice `reproduce`,
  `no_reproduce`, `no_comprobado` o `sin_reproducir`; la barrera de órdenes lo admite.
- `marcha_comun.py`, idéntico en preparador, auditor y verificador; `juntar.py` acepta `en_marcha`.
- Probado en CTFd (250 rutas y métodos, 753 celdas, 205 s) y en la plantilla de FastAPI con SQLite (78 celdas,
  26 s); sus 16 hallazgos se reproducen. Campo opcional `recursos_sin_dueno` en la ficha (solo rellena rutas).

- **Ronda 1 (tras el banco principal):** límite de cuerpo con señal de tamaño y cuerpo justo por debajo; sesión
  legible con datos personales e internos; IDOR con los roles que tienen la ruta y reconocimiento por comparación con
  A y con un id que no existe; cabeceras en todas las rutas 2xx; un método no público igual que uno permitido no es
  hallazgo; conexiones de Django cerradas en el hilo de trabajo; `acceso.campos` y `acceso.formato` de la ficha;
  conjuntos de semgrep de framework solo con su framework; SSRF por nombre de cliente solo si se importa una
  biblioteca HTTP.
- **Ronda 2 (el borrador de la ficha y del adaptador):** el borrador ya no convierte lo que hace hoy el código en lo
  esperado. Lo que solo exige sesión, lo declarado público, lo que no exige nada y las comprobaciones propias salen
  como `preguntas` ordenadas (primero las rutas más flojas que sus hermanas), con lo de hoy como dato y una propuesta;
  `--aplicar` pasa las respuestas; `en_marcha.py` no corre con preguntas sin contestar. Límites y producción, siempre
  null. El inventario ve los decoradores propios que envuelven `login_required`, varias `permission_classes` y las
  dependencias que envuelven la sesión («rol» con sus argumentos o «desconocida», nunca «login»). Recursos con dueño
  por lo que carga la vista, anidados o por miembros. Adaptador de partida: `RAIZ` relativa, la base redirigida por la
  variable que el proyecto lee (o se para), la fábrica llamada, `crear_usuario` y `crear_recurso` escritos.
  `comprobar_adaptador_seguridad.py` y `en_marcha.py` fallan si algo aparece o cambia en la copia fuera de la carpeta
  temporal. `--salida` dentro de la copia dice dónde escribir.
- **Cierre de S2:** `ficha_borrador.py` rechaza `--salida` dentro de la copia (código 2); una respuesta rechazada
  por `--aplicar` deja la pregunta pendiente, y `en_marcha.py` comprueba por su cuenta que cada pregunta tiene una
  respuesta válida y aplicada.

**English**

- Draft runtime security checks (`en_marcha.py`) with the project sheet and adapter, route inventory with declared
  protection, sheet draft, adapter check, ZAP detection and a reproducer for confirmed findings. Released in 0.2.0.

#### Fase 2, bloque S1

**Español**

- **Auditor de seguridad** (`agents/auditor-seguridad.md`, `skills/auditor-seguridad/`): `escanear.py` (bandit,
  ruff S, semgrep con reglas propias y de terceros, detect-secrets y osv-scanner, sin conexión, con el contrato 4 en
  `escaneo.json` y los hallazgos en el formato fijo), `ajustes.py` (la configuración cargada de Django, Flask y
  FastAPI, dentro del corte de red), `por_defecto.py`, `inventario_riesgo.py` y 10 reglas propias de semgrep con sus
  casos `# ruleid:` / `# ok:`.
- **Preparador:** `descargar_recursos.py` (osv-scanner con su SHA-256, la base OSV de PyPI y las reglas de terceros,
  con origen, commit, SHA-256, licencia y fecha en `recursos.json`) y `linea_base_secretos.py`.
- `requisitos-seguridad.txt`; `corte_red.py` copiado, idéntico, en la cuarta skill; `pruebas/auditor/`.
- **Ronda 1 (tras el banco):** nombres de secreto y de control en español e inglés; controles que fallan abiertos en
  un `except`; secretos escritos con nombre en español; CORS que refleja el `Origin`; XXE con lxml; redirección
  abierta; cookies sin `httponly`; detalle del error en la respuesta; `debug=True` en subaplicaciones montadas;
  `send-file` acepta la ruta resuelta y comprobada; ausencias con `linea: null`; `juntar.py`; `ajustes.py` sale con 3
  si falta una variable de entorno; conjuntos de terceros por defecto: python-lang, django, flask y fastapi.
- **Ronda 2:** tabla única de fuentes, saneadores y sumideros (`comun_seguridad.SUMIDEROS`) con un motor de flujo por
  AST (`flujo.py`) y reglas taint de semgrep generadas desde ella (`generar_reglas.py`); contraseñas con hash débil;
  depuración por todas sus vías; listas de permitidos vacías; proxy de confianza en ficheros de arranque; SameSite=None
  sin Secure; modelos de respuesta con campos sensibles; ausencias de cabeceras y de CSRF con cookies; el detalle de
  una excepción sale sea cual sea su tipo; las etiquetas (CAMPO_, CABECERA_, TIPO_) ya no son secretos.
- **Ronda 3:** resolvedor de valores (`valores.py`) y comprobaciones de configuración sobre él (`config_valores.py`):
  argumentos, valores por defecto, **dict importados, atributos asignados, reservas y clases de configuración con
  herencia; TLS sin verificar, JWT sin verificar o con «none» o algoritmos mezclados, CSRF desactivado (también en DRF);
  flujo entre funciones del mismo fichero (hasta 6 saltos) con alias de importación; familia XML por módulos; listas
  de permitidos y escape previo como saneadores; errores de configuración al cargar → código 3.

**English**

- Draft security auditor (static checks only) and two new preparer tools for offline resources and a secrets
  baseline. Released in 0.2.0.

## 0.1.0 · 2026-12-11

**English**

- **Plugin.** The agents install as a Claude Code plugin (`python-optimizer`), with a marketplace in this repository
  (`python-optimizer-agents`). The folders moved from `claude/` to `agents/`, `skills/` and `ganchos/` at the root.
  As a plugin, names carry the `python-optimizer:` prefix; the agents and `flujo-codigo` say so where they name each
  other. Copying by hand into `~/.claude/` still works, without the prefix.
- **The verifier's barrier with the plugin.** Claude Code ignores `hooks` in the frontmatter of plugin agents, so the
  plugin ships `hooks/hooks.json` with `ganchos/barrera_plugin.py`, which applies `ordenes_permitidas.py` only to the
  verifier's calls. It is **off by default** (`PYTHON_OPTIMIZER_BARRERA=1` in a project's settings switches it on), as
  is the `fin_sin_pruebas.py` reminder (`PYTHON_OPTIMIZER_FIN_SIN_PRUEBAS=1`).
- **OpenCode.** `opencode/paquete/` is the same system for OpenCode V2 (2.4.3), generated by
  `opencode/portar_opencode.py` (adapted from the sibling project) with patches by anchor for what differs: no hooks,
  the plugin paths, the transcript. The output is deterministic and `--comprobar` checks the package matches the
  source. Smoke-tested only.
- Phase 1 as published: preparer, test net (oro/7) and verifier, with the rounds 1 to 6 of independent verification.

**Español**

- **Plugin.** Los agentes se instalan como plugin de Claude Code (`python-optimizer`), con un marketplace en este
  repositorio (`python-optimizer-agents`). Las carpetas pasan de `claude/` a `agents/`, `skills/` y `ganchos/` en la
  raíz. Como plugin, los nombres llevan delante `python-optimizer:`; los agentes y `flujo-codigo` lo dicen donde se
  nombran entre sí. La copia a mano en `~/.claude/` sigue valiendo, sin prefijo.
- **La barrera del verificador con el plugin.** Claude Code ignora `hooks` en el frontmatter de los agentes de un
  plugin, así que el plugin trae `hooks/hooks.json` con `ganchos/barrera_plugin.py`, que aplica
  `ordenes_permitidas.py` solo a las llamadas del verificador. Está **apagado por defecto**
  (`PYTHON_OPTIMIZER_BARRERA=1` en la configuración de un proyecto lo enciende), igual que el recordatorio
  `fin_sin_pruebas.py` (`PYTHON_OPTIMIZER_FIN_SIN_PRUEBAS=1`).
- **OpenCode.** `opencode/paquete/` es el mismo sistema para OpenCode V2 (2.4.3), generado por
  `opencode/portar_opencode.py` (adaptado del proyecto hermano) con parches por anclas para lo que cambia: sin
  ganchos, las rutas del plugin, la transcripción. La salida es determinista y `--comprobar` dice si el paquete
  corresponde al origen. Probado solo en humo.
- La fase 1 tal como se publicó: preparador, red de pruebas (oro/7) y verificador, con las rondas 1 a 6 de
  verificación independiente.
