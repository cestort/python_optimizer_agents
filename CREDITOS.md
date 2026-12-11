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

De estos repositorios, también MIT, la fase 1 no ha tomado nada todavía. Están en el plan de las fases 2 y 3
(seguridad y mantenibilidad) y se citarán donde se use lo que se tome:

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

## Banco de pruebas

| Proyecto | Licencia | Uso |
|---|---|---|
| [CTFd/CTFd](https://github.com/CTFd/CTFd) | Apache-2.0 | Aplicación Flask real (752 pruebas) con la que se midieron las herramientas. No está en este repositorio. |
| [fastapi/full-stack-fastapi-template](https://github.com/fastapi/full-stack-fastapi-template) | MIT | Aplicación FastAPI real, con Postgres en un contenedor de usar y tirar. No está en este repositorio. |
| Una aplicación Django real, privada (unas 1600 pruebas) | — | Se usó para medir; no está en este repositorio ni se cita. |
| `pruebas/miniapps/mini_{flask,django,fastapi}` | MIT (nuestras) | Miniaplicaciones sintéticas, iguales en los tres marcos, que usan las pruebas de este repositorio. |

Los casos de regresión de `pruebas/` salen de las verificaciones independientes de cada skill durante la fase 1: son
nuestros.
