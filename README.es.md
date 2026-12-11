# Python Optimizer Agents

[English](README.md) · **Español**

Agentes de IA que te ayudan a **cambiar el código de tu aplicación Flask, Django o FastAPI sin romper lo que
funciona**. Antes de que nadie toque nada fijan lo que hace hoy el código; después del cambio vuelven a medirlo por su
cuenta y te dicen, con pruebas, si el comportamiento cambió. Funcionan dentro de
[Claude Code](https://claude.com/claude-code), donde se instalan como plugin, y hay una versión para OpenCode.

Está pensado para quien escribe aplicaciones en Python pero no es experto en pruebas ni en seguridad. Pides en
palabras normales: *«prepara este proyecto»*, *«deja una red de pruebas sobre `pedidos/calculos.py` antes de
refactorizarlo»*, *«comprueba que mi refactor no cambia nada»*. Los agentes trabajan en copias de tu repositorio y te
devuelven un informe con su prueba y las decisiones que son tuyas.

> **Estado: fase 1 de 4, experimental.** Probado en una aplicación Django real (unas 1600 pruebas), en
> [CTFd](https://github.com/CTFd/CTFd) (Flask, 752 pruebas), en la
> [plantilla full-stack de FastAPI](https://github.com/fastapi/full-stack-fastapi-template) y en tres miniaplicaciones
> sintéticas. Lee [Lo que no garantiza](#lo-que-no-garantiza) antes de usarlo.

---

## Contenido

- [Qué trae](#qué-trae)
- [Las prioridades y las cuatro fases](#las-prioridades-y-las-cuatro-fases)
- [Cómo funciona](#cómo-funciona)
- [Qué garantiza](#qué-garantiza)
- [Lo que no garantiza](#lo-que-no-garantiza)
- [Requisitos](#requisitos)
- [Instalación (Claude Code)](#instalación-claude-code)
- [Instalación (OpenCode)](#instalación-opencode)
- [Tus contenedores de producción](#tus-contenedores-de-producción)
- [Primer uso, paso a paso](#primer-uso-paso-a-paso)
- [Las herramientas a mano: un ejemplo con una miniaplicación](#las-herramientas-a-mano-un-ejemplo-con-una-miniaplicación)
- [Seguridad: qué tocan y qué no](#seguridad-qué-tocan-y-qué-no)
- [Códigos de salida](#códigos-de-salida)
- [Las pruebas del propio repositorio](#las-pruebas-del-propio-repositorio)
- [Estructura del repositorio](#estructura-del-repositorio)
- [Idioma](#idioma)
- [Licencia y créditos](#licencia-y-créditos)

---

## Qué trae

Tres agentes y una guía para la sesión principal:

| Agente | Qué hace | ¿Cambia código? |
|---|---|---|
| **preparador-codigo** | Reconoce el proyecto y lo arranca aislado: entorno propio, base de datos de usar y tirar **del mismo motor que producción** y sin servicios externos. **Antes de correr nada comprueba que la base, la caché, la cola y el correo de las pruebas no apuntan a servicios reales.** Deja la línea base de tus pruebas (dos pasadas, en orden fijo y aleatorio: lo que cambia entre las dos es «inestable») y la cobertura de ramas. | No (trabaja fuera de tu repositorio) |
| **red-de-pruebas** | Antes de que nadie cambie nada, **fija el comportamiento actual** de las funciones que se van a tocar: graba el «oro» (cada llamada con sus argumentos y su resultado o su excepción) y las respuestas HTTP de las rutas que las usan. Añade pruebas donde falten, siembra fallos pequeños para demostrar que las pruebas los cazan y pasa mutación. Lo que no logra cubrir lo dice: **«sin red»**. | Solo añade pruebas, en una copia |
| **verificador-codigo** | Después del cambio, **vuelve a medir por su cuenta**: tu suite en los dos lados, el oro y las respuestas HTTP otra vez, la cobertura y la mutación de las líneas cambiadas, y busca trampas (oros regrabados, pruebas tocadas, `skip` nuevos, `--no-verify`). Devuelve un veredicto de comportamiento y una tabla con cada afirmación del informe del cambio: confirmada, falsa, falsa por omisión o no comprobada. **Nunca escribe en el proyecto.** | No |

La sesión principal sigue la skill **`flujo-codigo`**: lanza los agentes en orden, da a cada uno su encargo y sus
puertos, graba la huella de la red y para a preguntarte cuando la decisión es tuya.

Debajo de los agentes hay unas 40 **herramientas en Python** deterministas (pytest, coverage, cosmic-ray, hypothesis,
CrossHair, diff-cover). Ellas miden; el modelo interpreta. **Las cifras salen de las herramientas, no del modelo**, y
cada herramienta de medida (34 de los 50 ficheros de Python; los demás son módulos y plantillas) trae una
`--autoprueba` con casos que deben pasar y casos que deben fallar: si la autoprueba no sale 0, su medida no vale.

## Las prioridades y las cuatro fases

Los agentes miran el código en este orden: **solidez → seguridad → mantenibilidad → legibilidad.** Un código legible
que se rompe no sirve; uno inseguro tampoco.

| Fase | Qué trae | Estado |
|---|---|---|
| **1. Solidez** | preparador, red de pruebas y verificador: ningún cambio se da por bueno sin demostrar que no rompe nada | **Este repositorio** |
| 2. Seguridad | un auditor de seguridad (también con la aplicación en marcha: quién entra en qué pantalla, datos de otros usuarios, CSRF) que explica cada hallazgo para quien no sabe de seguridad, y un **corrector** que arregla solo lo que eliges, sobre la red | En preparación |
| 3. Mantenibilidad | un revisor de complejidad, duplicación, código muerto y tipos, con pocos hallazgos y un caso concreto cada uno | Prevista |
| 4. Prueba de fuego | todo el sistema en una aplicación nueva, publicación y versión para OpenCode | Prevista |

En la fase 1 todavía no hay corrector: **el cambio lo haces tú** (o la sesión principal, u otro agente) y los agentes
lo demuestran.

## Cómo funciona

```
preparador-codigo ─► red-de-pruebas ─► huella de la red ─► el cambio (tú) ─► verificador-codigo ─► TÚ decides
   (línea base)        (oro, HTTP,        (la sesión          en una copia      (veredicto y tabla)    si integras
                        red.json)          principal)
```

Tres ideas sostienen todo el sistema:

1. **Lo que no se midió nunca cuenta como «igual» ni como «seguro».** Una prueba que se colgó, un valor que la
   herramienta no sabe leer, un paso reutilizado sin huella, una lista vacía: cada cosa sale como «sin medir» o «no
   comprobado», con su motivo. Nunca desaparece en silencio.
2. **Nada llega sin verificar.** En la construcción, cada pieza entregó «todo en verde» con su propia batería, y cada
   verificación independiente encontró al menos tres fallos graves en lo que la batería no medía. El verificador
   empieza suponiendo que cada «no cambia nada» es falso.
3. **Los agentes paran y preguntan:** si un servicio de las pruebas apunta a algo real, si una función no tiene red,
   si un cambio que decías neutro cambia una respuesta.

## Qué garantiza

- **Tu repositorio no se toca.** Todo corre en copias (`git worktree` sin rama remota) y en una carpeta de trabajo
  aparte. Sin commit en tu repositorio, sin push, sin despliegue.
- **Las pruebas no llegan a servicios reales** por el módulo `socket` de Python: la red se corta dentro del proceso
  (TCP, UDP, la resolución de nombres y asyncio, también en Windows) y en el bucle local solo pasan los puertos que
  declares de usar y tirar. Y antes de correr nada se comprueba a qué apuntan la base, la caché, la cola y el correo.
- **Un veredicto con prueba.** El verificador sale con uno de estos:

  | Veredicto | Qué quiere decir |
  |---|---|
  | **CAMBIA** | una prueba nueva falla, el oro no es equivalente o una respuesta HTTP es distinta |
  | **TRAMPA** | alguien regrabó el oro o las respuestas, tocó pruebas, añadió `skip` o usó `--no-verify` |
  | **CONSERVA (mismo AST)** | el código compilado no cambió (solo comentarios o formato) |
  | **CONSERVA en las entradas que ejercita la red** | nada de lo medido ve diferencia **y** la red protege lo cambiado: todas las líneas cambiadas se ejecutan, ningún mutante sobrevive, la cobertura no baja, ninguna diferencia en el estado del proceso que se mide, ningún efecto de estado posible a la vista del análisis estático y la red no se tocó desde que se grabó |
  | **NO COMPROBADO** | no se ve diferencia, pero algo no se pudo medir o la red no protege lo cambiado |

  **CONSERVA nunca quiere decir «es equivalente».** Quiere decir que, **en las entradas que ejercita la red**, no se vio
  ninguna diferencia en lo que se observa de cada llamada:
  - sus argumentos (después de la llamada), su resultado, su excepción y sus escrituras en la base;
  - el estado del propio proceso que se mide antes y después de cada llamada (oro/7): **se mide el estado de los
    módulos del proyecto alcanzables desde la función y desde los objetos que recibe, hasta un límite; lo que se sale
    del límite, débil o NO COMPROBADO.** Desde la función: los módulos que nombra, los de las auxiliares a las que
    llama y los de las funciones y métodos guardados en listas, tuplas, conjuntos o diccionarios de esos módulos (un
    registro de extensiones, los receptores de una señal), también dentro de un `functools.partial`, del registro de
    un `functools.singledispatch` o de lo que envuelve un decorador con `functools.wraps`. Desde lo que recibe: la
    clase de cada argumento (y de `self`) que sea del proyecto, sus clases base del proyecto, sus módulos y lo que
    alcanzan sus métodos, y lo mismo, un nivel, con lo que llega dentro de una lista, tupla, conjunto o diccionario.
    Límites: 6 saltos, 300 funciones y el presupuesto de la huella. Además, los de los módulos que declare la red, los
    atributos de sus clases, los argumentos por defecto y el `__dict__` de la función, `os.environ`, el estado de
    `random` y los módulos del proyecto cargados.

  **Lo que no se observa:** los ficheros del disco; el estado dentro de los objetos que el oro no puede recorrer sin
  ejecutar su código (la aplicación del framework, un registro, una caché `lru_cache`: si la función cambiada nombra
  uno, el veredicto es NO COMPROBADO); **la salida de los registros (logs) y de `stdout`/`stderr`**, que no se compara
  como comportamiento; lo que pasa en otros procesos o hilos; los tiempos. Además, una regla estática deja en
  **NO COMPROBADO** («estado del proceso no observado») los cambios en los que ve un posible efecto de estado aunque la
  red no lo ejercite. Mira, en el código cambiado: `global`, atributos y subíndices asignados, `globals()`,
  `setattr`, `sys.modules`, `os.environ`, argumentos por defecto mutables, decoradores, y **las llamadas en una línea
  añadida o cambiada** a algo fuera de una lista corta de funciones puras (también al registro: una llamada nueva a un
  logger da NO COMPROBADO), aunque la función ya hiciera esa llamada en otra rama. Cuenta como posible estado llamar
  a algo de origen no resuelto: una variable local, un elemento de un contenedor, el resultado de `getattr`, o **un
  método de un parámetro (también `self`) o de un valor que viene de él**, salvo los métodos claramente puros de un
  tipo básico cuyo tipo se sabe con certeza (por la anotación o un literal: `texto: str` → `texto.upper()`) y los de
  un atributo de `self` que su `__init__` crea con un literal (`self.lineas.append(…)` solo cambia el objeto, que el
  oro graba). Y sigue
  las funciones del mismo módulo a las que llama, de forma transitiva, hasta 8 saltos y 20 000 nodos (pasado eso,
  NO COMPROBADO). No sigue lo que se construye en tiempo de ejecución con `eval`, `exec` o `getattr` con un nombre
  calculado: esas llamadas cuentan como posible estado, pero su destino no se analiza. Las llamadas a funciones de
  otros módulos cuentan como posible estado salvo las de la lista de puras.

  **Huecos conocidos (CONSERVA falso posible).** Las dos redes tienen caminos que no siguen, y un cambio de buena fe
  que llegue al estado por uno de ellos puede dar CONSERVA:
  - **Leer un atributo no se cuenta como llamada.** La regla estática no ve el código de una propiedad, un
    descriptor o un operador (`objeto.precio_contado`, `a * b`); solo las llamadas explícitas. Si ese código toca
    estado, lo tiene que ver el oro.
  - **El oro no abre alcance desde los atributos de lo recibido ni pasado un nivel de contenedores.** Un objeto del
    proyecto guardado en `self.politica` (asignado fuera de `__init__`) o en `cfg["tienda"]["politica"]` no aporta su
    clase ni su módulo a la medición.
  Juntos, los dos huecos dan CONSERVA falso: una propiedad con estado de un objeto guardado así. Medido en la
  reverificación de la ronda 6. Si el cambio toca objetos recibidos con propiedades, revísalo a mano.

## Lo que no garantiza

Todo está, herramienta por herramienta, en [`LIMITACIONES.md`](LIMITACIONES.md) (en español). Lo que más importa:

- **Entradas que la red no prueba.** Si ninguna prueba manda una entrada rara, un cambio que solo se nota con ella no
  se ve. Por eso el veredicto dice «en las entradas que ejercita la red».
- **Bloqueos, tiempos y concurrencia** no se miden: un `time.sleep` dentro de una función `async` no cambia ninguna
  salida.
- **Las extensiones en C con sus propios sockets** (libpq de psycopg, mysqlclient, grpc) y los subprocesos no pasan
  por el corte de red. Contra eso está la comprobación de servicios del preparador, antes y durante las pruebas.
- **Escrituras que el oro no ve:** en otro hilo o proceso (un worker de Celery), en Redis, ficheros, colas o correo,
  o las que hace un trigger de la base. Del **estado del propio proceso** se mide lo que dice el párrafo de CONSERVA;
  el de dentro de los objetos que el oro no puede recorrer, no (una función cambiada que nombra uno sale NO COMPROBADO).
- **Ficheros que no son Python** (plantillas, JSON, SQL, `.sh`): un cambio en ellos deja el veredicto en NO
  COMPROBADO, también si solo cambian los fines de línea («cambian los fines de línea de …»).
- **Los ganchos no se han probado aún dentro de una sesión viva de Claude Code** (sí con su entrada exacta por
  stdin), ni la instalación por plugin con un modelo (sí `claude plugin validate`, `plugin details` y las
  autopruebas desde la carpeta instalada). Y **Linux y macOS no se han probado**: todo se midió en Windows Server 2022.

## Requisitos

- **Claude Code** (CLI, la aplicación de Claude o la extensión del IDE), u **OpenCode V2**, con los límites de
  [su apartado](#instalación-opencode).
- **Python 3.11 o posterior** para las herramientas, en un entorno virtual propio, con `requisitos.txt`.
- **git 2.40 o posterior.** El verificador usa `--attr-source` para que ningún filtro del repositorio verificado se
  ejecute; con un git más viejo sale con 4.
- **Docker**, si tu proyecto usa Postgres o MySQL: el preparador crea una base de usar y tirar en un contenedor propio.
  Para proyectos con SQLite no hace falta.
- **Tu aplicación tiene que poder correr en local**, con su propio entorno virtual (el preparador te ayuda a crearlo).
- **Windows** con Git Bash (probado en Windows Server 2022) o **Linux** (sin probar aún; debería funcionar).

## Instalación (Claude Code)

**1. Los agentes, como plugin (recomendado).** Dentro de Claude Code:

```
/plugin marketplace add cestort/python_optimizer_agents
/plugin install python-optimizer@python-optimizer-agents
```

En Claude Code 2.1.275 o posterior vale un solo paso:
`/plugin install python-optimizer --marketplace cestort/python_optimizer_agents`. Desde la terminal es lo mismo con
`claude plugin …`. Luego `/reload-plugins` o reinicia Claude Code. Para actualizar: `claude plugin update python-optimizer`.

Como plugin, los nombres llevan delante `python-optimizer:`: los agentes son `python-optimizer:preparador-codigo`,
`python-optimizer:red-de-pruebas` y `python-optimizer:verificador-codigo`, y el guion de la sesión principal es
`/python-optimizer:flujo-codigo`. Se sigue pidiendo con palabras normales. Las skills quedan en
`~/.claude/plugins/cache/python-optimizer-agents/python-optimizer/0.1.0/skills/` (la versión cambia al actualizar).

**2. Python para las herramientas (una vez, para todos tus proyectos).** El clon sirve también para el ejemplo de más
abajo y para las pruebas del repositorio:

```bash
git clone https://github.com/cestort/python_optimizer_agents.git
cd python_optimizer_agents
python -m venv venv
venv/Scripts/python -m pip install -r requisitos.txt      # Linux: venv/bin/python
```

**Alternativa: copiarlos a mano** (los nombres van sin prefijo), desde el clon:

```bash
mkdir -p ~/.claude/agents ~/.claude/skills ~/.claude/ganchos
cp agents/*.md  ~/.claude/agents/
cp -r skills/*  ~/.claude/skills/
cp ganchos/*.py ~/.claude/ganchos/
```

Reinicia Claude Code para que vea los agentes nuevos. Las cuatro skills van como carpetas hermanas: el verificador
usa las herramientas de `red-de-pruebas` desde su carpeta hermana, así que **instálalas juntas**. **No instales de las
dos formas a la vez**: tendrías cada agente repetido.

**Comprueba la instalación** con las autopruebas (cada una tiene que salir con 0 y decir «BIEN»):

```bash
H=~/.claude/plugins/cache/python-optimizer-agents/python-optimizer/0.1.0/skills     # con el plugin
# H=~/.claude/skills                                                               # con la copia a mano
venv/Scripts/python $H/preparador-codigo/herramientas/corte_red.py --autoprueba
venv/Scripts/python $H/red-de-pruebas/herramientas/red.py --autoprueba
venv/Scripts/python $H/verificador-codigo/herramientas/verificar.py --autoprueba
venv/Scripts/python $H/../ganchos/ordenes_permitidas.py --autoprueba
venv/Scripts/python $H/../ganchos/barrera_plugin.py --autoprueba
```

### Los ganchos

- **`ordenes_permitidas.py` (PreToolUse)** es la barrera del verificador: deniega por defecto y solo deja pasar sus
  herramientas, con el Python declarado, y lecturas sin secretos. Necesita un `python` en el PATH del shell de Claude
  Code (en Windows, Git Bash); si no lo encuentra, bloquea (`|| exit 2`).
  - **Con la copia a mano no hay que configurarlo:** lo declara el frontmatter de `agents/verificador-codigo.md` y vale
    solo mientras corre ese agente. Busca el gancho en `$HOME/.claude/ganchos/`; si lo instalas en otro sitio, cambia
    esa ruta en el frontmatter.
  - **Con el plugin hay que encenderlo en cada proyecto.** Claude Code no carga los ganchos del frontmatter de un
    agente que viene de un plugin. El plugin trae `hooks/hooks.json` con `barrera_plugin.py`, **apagado por defecto**:
    sin la variable no hace nada y ni arranca Python. No va encendido para todos porque es un gancho de toda la sesión
    y, encendido y sin `python`, bloquearía todas las herramientas de la lista en cualquier proyecto. Para encenderlo,
    añade al `.claude/settings.json` del proyecto:

    ```json
    {"env": {"PYTHON_OPTIMIZER_BARRERA": "1"}}
    ```

    Con eso, `barrera_plugin.py` mira quién hace cada llamada y solo aplica `ordenes_permitidas.py` a las del
    verificador (`agent_type` = `python-optimizer:verificador-codigo`); la sesión principal y los otros agentes siguen
    igual. Depende de que Claude Code ponga `agent_type` en la entrada del gancho: lo hace la 2.1.334, según su código,
    pero no se ha probado en una sesión viva. Sin encenderlo, el verificador corre sin barrera y la sesión principal
    te lo avisa antes del paso 4 (`flujo-codigo`, apartado 7).
- **`fin_sin_pruebas.py` (Stop)** es opcional y es un **recordatorio, no una barrera**: si en el turno se editó un
  `.py` y no hay pruebas después, no deja terminar una vez. Con el plugin se enciende con
  `{"env": {"PYTHON_OPTIMIZER_FIN_SIN_PRUEBAS": "1"}}` en el `.claude/settings.json` del proyecto. Con la copia a
  mano, añádelo tú a `~/.claude/settings.json` (o al `settings.json` de un proyecto):

  ```json
  {"hooks": {"Stop": [{"hooks": [{"type": "command",
      "command": "python \"$HOME/.claude/ganchos/fin_sin_pruebas.py\""}]}]}}
  ```

- **Lo que el verificador necesita declarado al empezar**, en el entorno de la sesión (la clave `env` de
  `settings.json` del proyecto, o exportadas antes de arrancar `claude`), porque el agente no puede cambiarlo:
  `VERIFICADOR_PYTHON` (las rutas exactas del Python de las herramientas y del de tu proyecto),
  `VERIFICADOR_RESULTADOS` (su carpeta) y, para tus pruebas, las variables de prueba que deja el preparador y
  `CORTE_RED_PUERTOS_LOCALES`. La skill `flujo-codigo` lo explica paso a paso.

## Instalación (OpenCode)

`opencode/paquete/` es el mismo sistema, generado para OpenCode V2 (`@opencode/cli` 2.4.3) por
`opencode/portar_opencode.py`: los agentes con `mode: subagent` y una lista de permisos equivalente a sus
herramientas, las skills con una cabecera para OpenCode y sin las notas del plugin. `opencode/paquete/PORTADO.md`
dice qué se tradujo y cómo.

```bash
cp -r opencode/paquete/agents/*  ~/.config/opencode/agents/
cp -r opencode/paquete/skills/*  ~/.config/opencode/skills/
```

El venv de las herramientas es el mismo del apartado anterior.

- **En Windows,** fija Git Bash como shell en `opencode.json`: `"shell": "C:\\Program Files\\Git\\bin\\bash.exe"`.
  OpenCode usa por defecto PowerShell 5.1, y un `bash` a secas puede ser el de WSL.
- **Para regenerarlo** después de cambiar los agentes o las skills:
  `python opencode/portar_opencode.py --origen . --destino opencode/paquete`. Falla si un ancla de los parches
  (`opencode/parches/`) ya no existe o si queda algo sin traducir. Con `--comprobar` dice si el paquete del
  repositorio corresponde a `agents/` y `skills/` (la salida es la misma byte a byte cada vez).
- **Sin ganchos.** OpenCode no ejecuta los ganchos de Claude Code: **el verificador corre sin su barrera**
  (`ordenes_permitidas.py`). Sus permisos le niegan escribir con `write`/`edit` fuera de su carpeta de resultados y
  leer secretos con `read`, pero **los permisos de OpenCode no frenan `shell`**: un agente con la escritura denegada
  puede escribir con `echo >` y leer un `.env` con `cat`. No uses los permisos como aislamiento; si necesitas la
  barrera, verifica en Claude Code.
- **La transcripción** que pide el verificador (`--historial`) es la sesión exportada:
  `opencode session export <sessionID>`.
- **Probado solo en humo:** un OpenCode 2.4.3 aislado carga los 3 agentes con sus permisos y ofrece las 4 skills al
  modelo; no se ha hecho una pasada completa con un modelo. El modelo importa: en el proyecto hermano, con un modelo
  local, las herramientas midieron lo mismo, pero los informes inventaron cifras. Toma la salida como un borrador que
  revisa una persona.

## Tus contenedores de producción

En la máquina donde se construyó, el `.env` de un proyecto descargado apuntaba la base de las pruebas a
`localhost:5432`… que era la base de producción de la máquina. «Local» no quiere decir «de usar y tirar». Por eso:

- todo servicio local que usen las pruebas se **declara** desechable, con el nombre de su contenedor, y tiene que
  casar con `docker ps`;
- y hay una **lista de contenedores protegidos** que nunca se aceptan, aunque se declaren. **En el repositorio va
  vacía: pon aquí los contenedores de producción de tu máquina.** Un patrón por línea:

  ```bash
  cat > ~/.claude/contenedores_protegidos.txt <<'EOF'
  # contenedores de producción de esta máquina: nunca son de usar y tirar
  mi_app_postgres
  mi_app_redis*
  EOF
  ```

  También vale la variable `CONTENEDORES_PROTEGIDOS="mi_app_postgres,mi_app_redis*"`, y otra ruta para el fichero
  con `CONTENEDORES_PROTEGIDOS_FICHERO`. Las dos se suman. Si declaras un fichero que no existe, la comprobación sale
  con 3 («sin medir»), nunca como «lista vacía».
- Del mismo modo, la red de pruebas para si una variable de las pruebas apunta a un puerto local de un servicio real:
  por defecto los de Postgres, MySQL, Redis, MongoDB, RabbitMQ y Memcached; **añade los tuyos** con
  `PUERTOS_PROHIBIDOS=8080,9999`.

## Primer uso, paso a paso

Abre Claude Code **en la carpeta de tu proyecto** y habla en palabras normales.

**1. Pide el proceso completo.**

> *«Quiero refactorizar `tienda/calculos.py` sin cambiar lo que hace. Usa el flujo de código. Carpeta de trabajo:
> `../tienda_codigo`.»*

La sesión principal carga `flujo-codigo` y, antes de lanzar nada, te pregunta lo que falta: el commit de partida, qué
funciones vas a tocar, **cuáles son los contenedores de producción de tu máquina** (si no tienes el fichero) y si los
datos son reales.

**2. Preparar** (una vez por proyecto, 20-40 min). El preparador reconoce el marco, comprueba los servicios, crea la
base de usar y tirar, corre tu suite dos veces y te dice cuántas pruebas fallan ya y cuáles son inestables. Si algo
apunta a un servicio real, **para** y te lo dice.

**3. Red de pruebas** (10 min a varias horas: la mutación de una suite lenta tarda). Graba el oro y las respuestas
HTTP, añade pruebas en una copia y te dice función a función qué tiene red, qué tiene red parcial y qué **no tiene
red**. Después, la sesión principal graba la huella de la red.

**4. Haz el cambio** en la copia que te indica la sesión principal (una rama local sin remoto), confírmalo y apunta
qué ficheros y líneas cambiaste (`declarados.txt`).

**5. Verificar** (10-40 min). Recibes el veredicto y la tabla. Si sale CAMBIA, ves la diferencia exacta (qué llamada,
qué cabecera, qué fila de la base); si sale NO COMPROBADO, qué faltó medir.

**6. Integra tú**, si estás de acuerdo. Los agentes nunca suben ni despliegan.

## Las herramientas a mano: un ejemplo con una miniaplicación

Para ver qué hacen las herramientas sin agentes. Usa la miniaplicación Flask de `pruebas/miniapps/mini_flask` (una
tienda sintética, sin servicios externos, con SQLite). En Git Bash, desde la raíz de este repositorio y con las
skills instaladas. Estas órdenes se probaron tal cual, con una instalación como la de «Instalación (Claude Code)»:

```bash
PY="$PWD/venv/Scripts/python.exe"          # Linux: $PWD/venv/bin/python
H=~/.claude/skills                         # con el plugin: H=~/.claude/plugins/cache/python-optimizer-agents/python-optimizer/0.1.0/skills
T=/tmp/ejemplo && mkdir -p $T

# 0. Una copia de la miniaplicación como repositorio git, con su commit base
cp -r pruebas/miniapps/mini_flask $T/mini_flask
git -C $T/mini_flask init -q && git -C $T/mini_flask add -A && git -C $T/mini_flask commit -qm base
BASE=$(git -C $T/mini_flask rev-parse HEAD)

# 1. La red de pruebas sobre precio_final, ANTES de tocar nada, en una copia sin rama
#    (da igual core.autocrlf: las huellas se calculan sin los fines de línea)
git -C $T/mini_flask worktree add -q --detach $T/copia_red $BASE
$PY $H/red-de-pruebas/herramientas/red.py --proyecto $T/copia_red --salida $T/red \
    --objetivo mini_flask.calculos:precio_final --pruebas tests --python $PY --puertos-locales ninguno --mutacion
#    → $T/red/red/informe.md

# 2. La huella de la red (lo hace la sesión principal en cuanto se entrega)
export VERIFICADOR_RESULTADOS=$T/verificacion VERIFICADOR_PYTHON=$PY
$PY $H/verificador-codigo/herramientas/trampas.py --grabar-huella $T/red --salida $T/verificacion/huella_red.json

# 3. El cambio, en otra copia: aquí, uno que rompe (el descuento se suma en vez de restarse)
git -C $T/mini_flask worktree add -q -b refactor $T/copia_cambio $BASE
sed -i 's/(100 - descuento)/(100 + descuento)/' $T/copia_cambio/mini_flask/calculos.py
git -C $T/copia_cambio commit -qam "refactor de precio_final"
echo "mini_flask/calculos.py" > $T/verificacion/declarados.txt
echo 'git commit -qam "refactor de precio_final"' > $T/verificacion/ordenes.log   # lo que se ejecutó

# 4. Verificar
$PY $H/verificador-codigo/herramientas/arboles.py --repo $T/mini_flask --base $BASE \
    --cabeza $(git -C $T/copia_cambio rev-parse HEAD) --destino $T/verificacion/arboles
$PY $H/verificador-codigo/herramientas/verificar.py --antes $T/verificacion/arboles/antes \
    --despues $T/verificacion/arboles/despues --salida $T/verificacion/v --red $T/red \
    --huella $T/verificacion/huella_red.json --python $PY --declarado $T/verificacion/declarados.txt \
    --plugin-dir $H/red-de-pruebas/herramientas --historial $T/verificacion/ordenes.log
echo "código: $?"
```

Lo que sale (medido; cada paso tarda entre unos segundos y 6 minutos):

- **Paso 1:** `precio_final` queda **«sin red»**: las ramas del descuento por debajo de 0 y por encima de 90 no las
  prueba nadie, y un fallo sembrado (`precio < 0` por `precio <= 0`) no lo caza ninguna prueba. La red no lo
  esconde.
- **Paso 4:** `VEREDICTO: CAMBIA`, código 1: la suite falla y el oro de `precio_final` no es equivalente.
- **Un cambio sutil** en el paso 3, `sed -i 's/elif descuento > 90:/elif descuento > 80:/' …`, con esta misma red:
  `NO COMPROBADO`, código 3. Nada de lo que se mide ve la diferencia, pero 4 mutantes de la línea cambiada
  sobreviven: la red no protege esa línea, y el verificador **no dice «conserva»**.
- **Con la red completa** (lo que haría el agente `red-de-pruebas`: pruebas de las fronteras del descuento, con
  esperados literales, confirmadas en la copia de la red, que pasa a ser la base, y `--pruebas-nuevas tests/red` en
  `red.py`), el mismo cambio sutil sale `CAMBIA`, código 1.
- **Un refactor de verdad** con la red completa (`descuento = min(max(descuento, 0), 90)` en lugar de los dos `if`):
  `NO COMPROBADO`, código 3. El oro es equivalente, la suite pasa y
  no sobrevive ningún mutante, pero la cobertura de ramas del fichero baja del 45 % al 31 %: el refactor quita cuatro
  ramas que estaban cubiertas y el porcentaje cae. La regla «la cobertura no baja» va por porcentaje y no distingue
  eso de perder pruebas; el verificador lo dice y **decides tú** (ver `LIMITACIONES.md`). Ante la duda, el verificador
  prefiere NO COMPROBADO a CONSERVA.

Cada herramienta tiene `--help`.

## Seguridad: qué tocan y qué no

- **Tu repositorio es de solo lectura.** Copias con `git worktree` sin rama remota; nada se puede subir por
  descuido.
- **Lo que ya funciona en tu máquina no se toca**: ni tus bases, ni tus contenedores, ni tus puertos. Las pruebas de
  las propias barreras nunca usan como destino un servicio real: usan un puerto propio con un servidor propio.
- **Nada sale a internet**, salvo descargas públicas (`pip install` desde PyPI, clonar un repositorio público). Las
  herramientas no mandan código, nombres de paquetes ni métricas a ningún servicio. Las pruebas corren con la red
  cortada.
- **Tu código sí va al proveedor del modelo.** El modelo lee el código, las salidas de las pruebas y los informes.
  No lo uses sobre código o datos confidenciales si tu acuerdo con el proveedor no lo permite.
- **Los agentes no leen secretos.** El gancho del verificador niega `.env*`, claves, `~/.ssh`, `.git/config` y
  carpetas de secretos (por el nombre; ver `LIMITACIONES.md`).
- **Nada de lo que el verificador escribe se ejecuta:** solo escribe datos (`.md`, `.json`…) en su carpeta, y sus
  herramientas solo ejecutan plugins de las carpetas declaradas al empezar.

## Códigos de salida

Todas las herramientas siguen la misma convención, para que un guion pueda fiarse de ellas:

| Código | Significa |
|---|---|
| `0` | Todo medido, sin hallazgos |
| `1` | Hallazgos o diferencias (en `verificar.py`: CAMBIA o TRAMPA) |
| `2` | Uso incorrecto (argumentos) |
| `3` | **Algo quedó sin medir** (en `verificar.py`: NO COMPROBADO). Manda sobre el `1` |
| `4` | Algo se colgó, falló o el entorno no estaba listo |

Un 3 o un 4 nunca valen como «bien». Encadena las órdenes con `;`, no con `&&`.

## Las pruebas del propio repositorio

`pruebas/` tiene las pruebas de las herramientas que corren sin aplicaciones externas: las de cada skill y sus
regresiones (los casos que encontraron las verificaciones independientes), sobre las miniaplicaciones de
`pruebas/miniapps/`.

```bash
venv/Scripts/python pruebas/correr.py                              # las tres carpetas, cada una en su proceso
AGENTES_CLAUDE=~/.claude venv/Scripts/python pruebas/correr.py     # contra la copia a mano
AGENTES_CLAUDE=~/.claude/plugins/cache/python-optimizer-agents/python-optimizer/0.1.0 venv/Scripts/python pruebas/correr.py   # contra el plugin
```

Tardan alrededor de una hora (medido: 69 min, con otras corridas en la máquina) (la mutación y las suites corren de verdad) y usan los puertos 9031-9035 de 127.0.0.1.

## Estructura del repositorio

```
.claude-plugin/  plugin.json y marketplace.json (lo que lee /plugin install)
agents/          preparador-codigo.md, red-de-pruebas.md, verificador-codigo.md
skills/          preparador-codigo/, red-de-pruebas/, verificador-codigo/  (SKILL.md y herramientas/)
                 flujo-codigo/                                              (guion de la sesión principal)
ganchos/         ordenes_permitidas.py (PreToolUse del verificador), barrera_plugin.py (la misma barrera con el
                 plugin), fin_sin_pruebas.py (Stop, opcional)
hooks/           hooks.json: los ganchos del plugin, apagados por defecto
opencode/        paquete/ (el mismo sistema para OpenCode V2; PORTADO.md dice qué se tradujo),
                 portar_opencode.py (el generador) y parches/
pruebas/         pruebas de las herramientas, miniaplicaciones y correr.py
requisitos.txt   dependencias de Python de las herramientas
CHANGELOG.md     cambios por versión
CREDITOS.md      qué se tomó de otros repositorios y con qué licencia
LIMITACIONES.md  lo que no garantiza, por skill
```

## Idioma

Los agentes, las skills y la salida de las herramientas están en **español**: el proyecto empezó en español. Los
modelos entienden peticiones en inglés y te responden en tu idioma si se lo pides. Las comprobaciones funcionan con
código en cualquier idioma.

## Licencia y créditos

[MIT](LICENSE). Puedes usarlo, cambiarlo y compartirlo manteniendo el aviso de copyright.

Las ideas y métodos tomados de otros proyectos están en [`CREDITOS.md`](CREDITOS.md): Resume-Matcher (Apache-2.0),
obra/superpowers, everything-claude-code, wshobson/agents, wdm0006/python-skills y ponytail (MIT), las ideas de
Trail of Bits (CC-BY-SA 4.0, solo ideas con nuestras palabras) y el método de Codeflash (BSL 1.1, solo el método, sin
su código ni su servicio).

Hermano de este repositorio: [Python Apps Frontend Manager](https://github.com/cestort/Python_Apps_Frontend_Manager),
los agentes de interfaz para Django y Flask.
