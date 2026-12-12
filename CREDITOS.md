# Créditos

Todo el código de este repositorio está escrito para este proyecto y se publica con licencia [MIT](LICENSE). De otros
repositorios se tomaron **ideas o métodos**, rehechos con nuestras palabras y nuestro código, salvo donde se dice
«adaptado» (y entonces el origen es MIT o nuestro). Ninguna herramienta copia texto ni código de un repositorio con
otra licencia.

## Lo que se tomó, por skill

### Común a las tres skills: el corte de red (`corte_red.py`)

| Origen | Licencia | Qué se tomó |
|---|---|---|
| [srbhr/Resume-Matcher](https://github.com/srbhr/Resume-Matcher), `apps/backend/tests/conftest.py:105-147` (fixture `deny_external_network`) | Apache-2.0 | **La idea** de cortar la red dentro del proceso de pruebas parcheando `socket.socket.connect`, y la excepción de `socketpair()` en Windows (la usa el bucle de asyncio). Nuestra versión se pone al importar el plugin (antes que `conftest.py`), corta además UDP, la resolución de nombres y el Proactor de asyncio en Windows, y en el bucle local deja pasar solo los puertos declarados. No se copió código. |
| Resume-Matcher, `tests/evals/README.md:27-30` | Apache-2.0 | Las pruebas «anti-teatro»: cada comprobador demuestra que falla con una entrada mala. De ahí que cada herramienta tenga una `--autoprueba` con casos que deben pasar y casos que deben fallar, y la idea del centinela. |

### `preparador-codigo`

| Origen | Licencia | Qué se tomó |
|---|---|---|
| El preparador del sistema de agentes de interfaz, del mismo autor ([cestort/Python_Apps_Frontend_Manager](https://github.com/cestort/Python_Apps_Frontend_Manager)) | MIT | **Adaptado**: el punto de partida del procedimiento, `reconocer.py`, `pruebas_proyecto.py`, `rutas_django.py`, `rutas_flask.py`, `modelos_*.py`, `flask_comun.py`, la plantilla del adaptador, `servidor_flask.py` y `guardia_red.py`. |
| [affaan-m/everything-claude-code](https://github.com/affaan-m/everything-claude-code) | MIT | Como **contraejemplo**: su verificador de Django migra contra la base configurada y vacía la caché sin mirar a dónde apuntan. De ahí la comprobación de servicios antes de correr nada (`comprobar_servicios.py`, `servicios_pytest.py`). También, de su skill de pruebas de Python, la idea de `TestClient` dentro de `with`. Ni texto ni código. |
| [wshobson/agents](https://github.com/wshobson/agents) (`fastapi-templates`) | MIT | **Ideas** con nuestras palabras: `dependency_overrides` con `clear()`, `LifespanManager` con `ASGITransport` y `TestClient` dentro de `with` (plantilla `conftest_fastapi.ejemplo.py` y avisos de `reconocer.py`). |
| [codeflash-ai/codeflash](https://github.com/codeflash-ai/codeflash) | BSL 1.1 | **Solo el método**, sin código ni servicio: medir la cobertura antes de tocar nada (`linea_base.py`). |

### `red-de-pruebas`

| Origen | Licencia | Qué se tomó |
|---|---|---|
| [codeflash-ai/codeflash](https://github.com/codeflash-ai/codeflash) | BSL 1.1 | **Solo el método**, sin código ni servicio: grabar por llamada `(args, kwargs, resultado)` tras la llamada o la excepción; fijar reloj, `uuid` y `random`; validar las pruebas generadas contra el código actual y quitar las que fallan; `crosshair cover --example_output_format=pytest`. Corregido: las excepciones se graban con tipo **y** `args`, y una llamada que falta cuenta (cada línea lleva `orden`). Está en `oro_plugin.py` y `generar_casos.py`. |
| [obra/superpowers](https://github.com/obra/superpowers) | MIT | Ideas, no texto: rojo-verde-rojo como prueba de que una prueba vale (el centinela siembra el fallo y exige que caiga alguna prueba); expectativas literales, nunca calculadas con el código probado; cada prueba dice qué cambio la haría caer. |
| [wshobson/agents](https://github.com/wshobson/agents) y [affaan-m/everything-claude-code](https://github.com/affaan-m/everything-claude-code) | MIT | Las señales de prueba vacía (`assert x is not None` como única aserción, `pytest.raises(Exception)`, solo `assert_called*`). Implementación propia con `ast` (`pruebas_vacias.py`). |
| [wdm0006/python-skills](https://github.com/wdm0006/python-skills) y [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) | MIT | «Planta el fallo una vez y mira que salta» y la inyección de fallos para evaluar las pruebas: la idea del centinela (`centinela.py`). De ponytail, además, comprobar el instrumento antes de medir. |

### `verificador-codigo` y los ganchos

| Origen | Licencia | Qué se tomó |
|---|---|---|
| El verificador del sistema de agentes de interfaz, del mismo autor ([cestort/Python_Apps_Frontend_Manager](https://github.com/cestort/Python_Apps_Frontend_Manager)) | MIT | **Adaptados** `diff_declarado.py` y `versiones.py` (se añaden líneas declaradas, modo git, huella de ganchos y plugin, versiones de paquetes), y la estructura del `SKILL.md`: guion fijo, tabla de veredictos, «por defecto, refuta». |
| [trailofbits/skills](https://github.com/trailofbits/skills) | CC-BY-SA 4.0 | **Solo ideas, con nuestras palabras** (ni una frase copiada, para no heredar su licencia): el verificador que empieza suponiendo falsa cada afirmación; «un dato que falta no es prueba de nada»; comportamiento no afectado = salida idéntica; repetir en la base un fallo que aparece tras el cambio para atribuirlo; medir el propio instrumento con casos sembrados; la prueba de tres brazos (falla antes, pasa después, vuelve a fallar si se revierte), aplicada a cada bloque cambiado sin mutante muerto. |
| [codeflash-ai/codeflash](https://github.com/codeflash-ai/codeflash) | BSL 1.1 | **Solo el método**: comparar llamada a llamada; resultados vacíos = no equivalente; tipo desconocido = no equivalente; todo agotado = no equivalente. Corregido donde dejaba pasar cambios: aquí una llamada que falta es una diferencia y una excepción se compara por tipo y `args`. Ni una línea de su código; su servicio no se usa (`equivalencia.py`). |
| [affaan-m/everything-claude-code](https://github.com/affaan-m/everything-claude-code) | MIT | El mecanismo del gancho Stop determinista que bloquea una sola vez con `stop_hook_active` (su `delivery-gate`), y sus estados «NOT PERFORMED» como antecedente de NO COMPROBADA. Lo que comprueba `fin_sin_pruebas.py` es nuestro. |
| [obra/superpowers](https://github.com/obra/superpowers) | MIT | «Falsa por omisión»; verificación fresca antes de afirmar; la suite completa antes de «hecho»; «arregla el código, no la prueba» como origen de la detección de pruebas tocadas (`trampas.py`). |
| [wshobson/agents](https://github.com/wshobson/agents) | MIT | La idea de bloquear `--no-verify`; aquí se detecta en el historial, porque git no lo guarda (`trampas.py`). |

### `flujo-codigo`

Sigue la estructura de la skill `flujo-interfaz` del sistema de agentes de interfaz del mismo autor (MIT).

## Estudiados y previstos para las fases siguientes

De estos repositorios, también MIT, la fase 1 no tomó nada para estos fines. Estaban en el plan de las fases 2 y 3
(seguridad y mantenibilidad). En la 0.2.0, la fase 2 ya usa ideas de wdm0006/python-skills (están citadas en S1 y
S3); los demás siguen previstos y se citarán donde se use lo que se tome:

| Origen | Licencia | Para qué está previsto |
|---|---|---|
| [l-mb/python-refactoring-skills](https://github.com/l-mb/python-refactoring-skills) | MIT | La orquestación de herramientas de seguridad y mantenibilidad, con sus cuatro órdenes corregidas. |
| [Jeffallan/claude-skills](https://github.com/Jeffallan/claude-skills) (flask-expert) | MIT | Las comprobaciones de Flask y la prueba de N+1 que cuenta SQL. |
| [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) | MIT | La priorización de hallazgos (caso concreto, tres niveles, tope de 20). |
| [wdm0006/python-skills](https://github.com/wdm0006/python-skills) | MIT | El guion que sale con error si un escáner no corrió y el escenario con fallos sembrados. |

## Herramientas de terceros que se ejecutan

No se copian: se instalan desde PyPI (`requisitos.txt`) o ya están en el proyecto que se prepara.

| Herramienta | Licencia |
|---|---|
| pytest, pytest-cov, pytest-randomly | MIT |
| coverage.py | Apache-2.0 |
| pytest-django | BSD-3-Clause |
| hypothesis | MPL-2.0 |
| freezegun | Apache-2.0 |
| CrossHair (`crosshair-tool`) | MIT |
| cosmic-ray | MIT |
| diff-cover | Apache-2.0 |
| uvicorn | BSD-3-Clause |

Solo para las autopruebas y las miniaplicaciones de `pruebas/` (también en `requisitos.txt`; para medir tu proyecto
se usan los de su venv):

| Paquete | Licencia |
|---|---|
| Django | BSD-3-Clause |
| Flask | BSD-3-Clause |
| FastAPI | MIT |
| httpx | BSD-3-Clause |
| SQLAlchemy | MIT |
| pydantic-settings | MIT |

## Fase 2, S1: lo que usa el auditor de seguridad

Ideas tomadas (con nuestras palabras; nada de su texto ni de su código):
- **Trail of Bits, `trailofbits/skills` (CC-BY-SA 4.0):** las listas de lo que no se midió de su `scans.json`
  (`failed`, `skipped`, `partial`, `coveredNothing`, `oversized`), que aquí son el contrato 4; `--metrics=off` en
  órdenes generadas por el guion; el filtro «solo importante» por categoría, confianza e impacto; leer la severidad de
  SARIF del resultado, luego de la regla y luego del valor por defecto; los valores inseguros por defecto
  («insecure-defaults»: el secreto con valor de reserva, el control que falla abierto) y empezar el triaje en
  «refutado».
- **wdm0006, `python-skills` (MIT):** un escáner que no corrió no es un resultado limpio; las pruebas con contraste
  seguro.

Herramientas que se ejecutan (se instalan con `requisitos-seguridad.txt` o las descarga `descargar_recursos.py`; no se
copian al repositorio):

| Herramienta | Licencia |
|---|---|
| bandit | Apache-2.0 |
| ruff | MIT |
| semgrep CE (motor) | LGPL-2.1 |
| detect-secrets | Apache-2.0 |
| osv-scanner (binario de las releases de google/osv-scanner) | Apache-2.0 |
| flask-cors, Flask-WTF (solo para las autopruebas de `ajustes.py`) | MIT, BSD-3-Clause |

Datos y reglas que se descargan a una carpeta local (nunca al repositorio):

| Qué | Licencia |
|---|---|
| Base OSV de PyPI (`osv-vulnerabilities.storage.googleapis.com/PyPI/all.zip`) | la de cada aviso (PyPA y GitHub: CC-BY-4.0) |
| `semgrep/semgrep-rules`, árbol `python/` | Semgrep Rules License v1.0 (uso interno; no se redistribuye) |
| `trailofbits/semgrep-rules`, árbol `python/` | AGPL-3.0 (se ejecuta desde la carpeta descargada; no se copia) |

Las reglas propias de `skills/auditor-seguridad/reglas/` son nuestras (MIT, como el resto del repositorio).

Las comprobaciones en marcha (fase 2, S2) son nuestras. Para listar las rutas de FastAPI 0.16x se leen estructuras
internas de FastAPI (MIT): `_IncludedRouter.effective_candidates()`; no se copia su código. La idea de no dar por
limpio lo que no se midió («an absent measurement is never a clean verdict») es de Trail of Bits, como en S1.

## Fase 2, S3: la red ampliada y el corrector

Ideas tomadas (con nuestras palabras; nada de su texto ni de su código):
- **Trail of Bits, `trailofbits/skills` (CC-BY-SA 4.0):**
  - de `patching-bugs` (prove-patch), los tres brazos: la prueba falla en la base, pasa con el arreglo y vuelve a
    fallar al revertirlo, y que un hueco nunca se cuenta como aprobado. Aquí se revierten solo los hunks declarados de
    cada hallazgo (`tres_pasos.py`);
  - de `post-patch-validation`, que la prueba del ataque demuestre que llegó a la aserción (aquí, la señal de
    `a.normal` y `a.propiedad`), que un error de importación no pase por la vulnerabilidad, que la prueba vea lo normal
    además del ataque y que el parche no se edite durante la validación (las huellas de `ataques.json`);
  - de `vulnerability-triage-brocards`, «que el remedio no sea peor que la enfermedad»: la tabla de usos legítimos
    que el arreglo tiene que conservar;
  - de `differential-review`, desconfiar de un cambio que toca la validación y deja las pruebas igual.
- **obra/superpowers (MIT):** la comprobación rojo-verde-rojo revirtiendo el arreglo, el bucle de arreglos con tope (aquí
  3 intentos y luego se pregunta), «no te fíes del informe» del que implementa (el orquestador vuelve a medir cada cosa
  por su cuenta) y que cada afirmación lleve la prueba que la sostiene (las cifras salen de las herramientas).
- **wdm0006, `python-skills` (MIT):** la prueba centinela que exige ver lo normal y no ver lo peligroso (no pasa en
  vacío) y probar el camino de producción, no la función suelta.

El código de `caracterizar.py`, `prueba_ataque.py`, `apoyo_ataque.py`, `tres_pasos.py`, `declaracion.py`,
`vigilante.py` y `comun_corrector.py` es nuestro (MIT).

## Fase 2, S4: el verificador de seguridad

Ideas, con nuestras palabras y nuestro código (MIT):
- **Trail of Bits** (ideas ya citadas en S1): «unavailable data is never evidence of risk» y «an absent measurement is
  never a clean verdict»: aquí, un fichero que deja de escanearse nunca es «arreglado» y un «0 hallazgos» sin
  cobertura es NO COMPROBADO.
- **obra/superpowers (MIT)** (ya citado en S3): «no te fíes del informe» del que implementa; el verificador repite cada
  medida por su cuenta y supone falso cada «arreglado».
- La comparación por huella de los hallazgos (regla, fichero y la línea sin comentarios, o la función que la contiene)
  sigue la idea de las huellas de SARIF (`partialFingerprints`), sin usar su formato.

Las herramientas que lanza son las del propio paquete (escanear.py con bandit, ruff, semgrep, detect-secrets y
osv-scanner, ya citados; tres_pasos.py, vigilante.py, declaracion.py, caracterizar.py, reproducir.py y trampas.py). El
código de `verificar_seguridad.py` y de `autoprueba_verificar_seguridad.py` es nuestro (MIT).

## La infografía

`docs/infografia/` (el HTML, el capturador y los PNG y GIF que enseñan los README) es nuestra (MIT). Se captura en
local con Chrome sin ventana y ffmpeg, que no se distribuyen.

## Banco de pruebas

| Proyecto | Licencia | Uso |
|---|---|---|
| [CTFd/CTFd](https://github.com/CTFd/CTFd) | Apache-2.0 | Aplicación Flask real (752 pruebas) con la que se midieron las herramientas. No está en este repositorio. |
| [fastapi/full-stack-fastapi-template](https://github.com/fastapi/full-stack-fastapi-template) | MIT | Aplicación FastAPI real, con Postgres en un contenedor de usar y tirar. No está en este repositorio. |
| Una aplicación Django real, privada (unas 1600 pruebas) | — | Se usó para medir; no está en este repositorio ni se cita. |
| `pruebas/miniapps/mini_{flask,django,fastapi}` | MIT (nuestras) | Miniaplicaciones sintéticas, iguales en los tres marcos, que usan las pruebas de este repositorio. |

Los casos de regresión de `pruebas/` salen de las verificaciones independientes de cada skill durante la fase 1: son
nuestros.
