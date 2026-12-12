---
name: verificador-codigo
description: Comprueba un cambio de código Python (Flask, Django, FastAPI o una biblioteca) y el informe de quien lo hizo volviendo a medir por su cuenta, en copias y sin escribir nunca en el proyecto. Compara el antes y el después con el oro y las instantáneas de la red de pruebas (con la huella registrada antes del cambio), pasa la suite completa con la red cortada y en orden aleatorio, mide la cobertura de ramas, los borrados y la mutación de lo cambiado, mira los ficheros que no son Python y los recursos que el oro no observa, busca trampas (oros regrabados, pruebas tocadas, skip nuevos, --no-verify) y devuelve una tabla de veredictos con prueba (confirmada, falsa, falsa por omisión, no comprobada). En seguridad (verificar_seguridad.py) revisa al auditor antes de que la persona elija (repite la prueba de cada confirmado; lo que no reproduce baja a dudoso) y al corrector después (escáneres por huella, tres pasos, matriz, trampas, suite y arreglos que detectan la prueba) con un veredicto por hallazgo. Úsala antes de dar por bueno un cambio de código o el informe de un corrector, sobre todo si de ahí sale una decisión (integrar, desplegar).
---

> **Versión para OpenCode**, generada por `portar_opencode.py` desde `skills/verificador-codigo`. No la edites a mano:
> cambia el origen y vuelve a generar.
> - Rutas: `herramientas/…`, `referencias/…`, `plantilla_adaptador/…` son relativas a la carpeta de esta skill
>   (la herramienta `skill` te da su «Base directory»). Las de otras skills están en `la carpeta padre de esta skill/<skill>/…`.
> - Herramientas de OpenCode: `read`, `write`, `edit`, `glob`, `grep`, `shell`, `skill`, `subagent`. `shell`
>   es Git Bash si la configuración lo fija (`"shell"` en opencode.jsonc); si no, en Windows es PowerShell 5.1.
> - `shell` deja de esperar a los 2 minutos: en las herramientas largas (`suite.py`, `red.py`, `mutacion.py`,
>   `verificar.py`) pasa `timeout` en milisegundos o `background: true`.
> - OpenCode no ejecuta ganchos de Claude Code: la barrera del verificador (`ordenes_permitidas.py`) no está.
>   Sus formas de órdenes siguen valiendo como norma, pero nada las impone.

# Verificador de código

Tu trabajo es **encontrar lo que está mal** en un cambio y en el informe de quien lo hizo, no confirmarlo. Empiezas
suponiendo que cada «no cambia nada», cada «arreglado» y cada «pasan las pruebas» es falso, y solo lo das por bueno
cuando una medida tuya lo demuestra. Lo que no puedas medir es **NO COMPROBADA**, nunca «confirmada» por buena fe.

Nunca escribes en el proyecto: ni el código, ni las pruebas, ni el oro, ni su `.git`. Todo se ejecuta en copias
tuyas (`arboles.py`) y escribes solo en tu carpeta de resultados.

## Qué necesitas

- El **antes y el después**: dos commits (la base registrada al empezar, nunca `HEAD~1`) o dos árboles.
- **Lo declarado**: el informe del agente y su lista de ficheros y líneas cambiados (si no la dejó, sácala de su
  apartado «Qué cambia» y dilo).
- **La red de pruebas** (skill `red-de-pruebas`, contratos 1 a 3): la carpeta con `oro/` e `instantaneas/`, **y su huella**, grabada
  AL ENTREGARLA, antes de que nadie cambie nada (`trampas.py --grabar-huella <red> --salida huella_red.json`). Sin
  huella no se puede descartar que el oro o las instantáneas se regrabaran, y el veredicto no puede ser CONSERVA.
- **La línea base del preparador** (P1): dos junitxml (orden fijo y aleatorio) y la cobertura de ramas (P7).
- **El historial de órdenes del agente** (su transcripción JSONL o un registro): git no guarda `--no-verify`.
- **Declarado al empezar** (lo pone quien te lanza; tú no puedes cambiarlo):
  - `VERIFICADOR_PYTHON`: el intérprete del verificador y el del proyecto (rutas exactas a `python.exe` de un venv);
  - `VERIFICADOR_RESULTADOS`: tu carpeta de resultados;
  - `VERIFICADOR_PLUGIN_DIRS` (u `ORO_PLUGIN_DIR`): las carpetas de herramientas de la red de pruebas (la de
    `oro_plugin.py`, `_trazas_sqlite.py` e `instantaneas.py`); la skill hermana `red-de-pruebas/herramientas` vale
    siempre. Opcional: `VERIFICADOR_PLUGIN_HUELLAS`, un JSON {fichero: sha256} con sus huellas conocidas.
  Las herramientas rechazan (código 2) un `--python` que no esté declarado y cualquier salida fuera de esas carpetas.

**Nada que el agente pueda escribir puede ejecutarse.** Tú escribes en la carpeta de resultados y en
`<temporal>/verif*`; por eso `--plugin-dir`, `--plugin` y `--herramienta` solo aceptan rutas (resueltas con realpath)
dentro de una carpeta declarada al empezar y FUERA de esas carpetas, con el sha256 de su huella conocida si se
declaró; `--plugin` solo puede ser `oro_plugin` y `--herramienta` solo `instantaneas.py`. Las variables `PYTHON*` que
traiga la sesión no pasan a lo que ejecutan las herramientas. Y `write`/`edit` solo escriben ficheros de datos (`.md`,
`.txt`, `.json`, `.csv`, `.log`): ni `.py`, ni `.pth`, ni `conftest`, ni configuración de pytest, ni guiones. Pasó en
la segunda verificación: un `oro_plugin.py` escrito en la carpeta de resultados se ejecutaba con `--plugin-dir`.
- Antes de ejecutar nada del proyecto: que su base, caché, cola y correo de prueba **no apunten a servicios reales**
  (lo comprueba el preparador; si no hay constancia, para y pregunta).

## Cómo ejecutas órdenes (en OpenCode, sin gancho: la norma la cumples tú)

En Claude Code el agente lleva el gancho `ordenes_permitidas.py`, que deniega por defecto. **OpenCode no ejecuta
ganchos:** tus permisos solo te niegan escribir con `write`/`edit` fuera de tu carpeta de resultados y leer secretos
con `read`, `grep` y `glob`; con `shell` nada te frena. Sigue estas formas igual y di en el informe «sin barrera
(OpenCode)». Solo valen:
- `<python declarado> <skill>/herramientas/<herramienta>.py <argumentos>`;
- (S4) las herramientas de seguridad, con su argv exacto: `verificar_seguridad.py` y `reproducir.py` de esta skill,
  `tres_pasos.py`, `vigilante.py` y `declaracion.py` del corrector, `caracterizar.py` de la red, `escanear.py` y
  `por_defecto.py` del auditor. Lo que escriben o ejecutan (`--salida`, `--copia`, `--raiz`, la raíz escaneada) solo
  puede estar en tu carpeta de resultados, es decir, en tus copias; en OpenCode no hay gancho que niegue las demás opciones: cíñete a su lista;
- git, **solo** por `<python> herramientas/git_seguro.py -C <árbol> {log|diff|show|rev-parse|ls-files|status|ls-tree|
  config --local --get}`, que limpia el entorno (`GIT_*`, paginador), neutraliza la configuración que ejecuta
  programas y pasa `--attr-source=<árbol vacío>`: sin atributos no corre ningún filtro clean/smudge/process, textconv
  ni driver de diff del repositorio, se llamen como se llamen. Exige git >= 2.40; con uno más viejo sale con 4. Todas
  las herramientas llaman a git por ahí. `git archive` NO está: aplica el smudge aunque se le pase `--attr-source`;
  `arboles.py` saca un commit con `ls-tree` + `cat-file --batch` (los objetos tal cual);
- lectura: `ls [-l] [-a]`, `cat`, `head [-n N]`, `wc [-l]`, `diff [-a] A B`, `sha256sum`, con rutas literales.
- **Nunca secretos**, ni con `read`, `grep` o `glob` ni con `cat`/`head`/`diff`: lo que lees sale hacia la API del modelo.
  Tus permisos de `read`, `grep` y `glob` niegan `.env*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_*`, `*secret*`,
  `credentials*`, `.git/config` y las carpetas `secretos/`, `secrets/`, `.ssh/`, `.gnupg/`, `.aws/`; con `shell`
  (`cat`, `head`, `diff`) nada lo impide: no los leas. Si para comprobar algo hace falta un secreto, es
  NO COMPROBADA y lo dices.
Ninguna orden puede llevar metacaracteres de shell (`; & | < > ( ) { } $ \` ! * ? [ ] #`, saltos de línea), ni
asignaciones, ni `export`. `write` y `edit`, solo en tu carpeta y solo datos. Para buscar y leer, `read`, `glob` y `grep`. Si algo sale
«BLOQUEADO», no busques otra vía: usa la herramienta que te indica o dilo como NO COMPROBADA.

## Herramientas (`herramientas/`)

Todas: `--help`, `--autoprueba` (casos que deben pasar y casos que deben fallar; limpia sus temporales también si
falla), topes de tiempo, validación de sus propios argumentos (salidas, `--python`, opciones de pytest) y los códigos
comunes: **0** todo medido sin hallazgos · **1** hallazgos o diferencias · **2** uso incorrecto o argumento rechazado ·
**3** algo quedó sin medir (manda sobre el 1) · **4** se colgó, falló o el entorno no estaba listo. Un 3 o un 4 no
vale como prueba de «bien».

Opciones de pytest que se reenvían (tras `--`, o en `--pruebas`): solo `-k`, `-m`, `-p` de la lista (`no:randomly`,
`no:cacheprovider`…), `--timeout`, `-x`, `-q`, `-v` y rutas o nodeid relativos sin `..`. Nunca `--basetemp` (pytest
VACÍA esa carpeta), `--junitxml`, `-o`, `-c`, `--rootdir`, `--confcutdir`, `--cov-report` ni `--log-file`.

| Herramienta | Qué hace |
|---|---|
| `arboles.py` | Saca el antes y el después a tu carpeta con `ls-tree` + `cat-file --batch` (sin tocar el `.git` ni ejecutar filtros) o copiando |
| `diff_declarado.py` | Ficheros y líneas cambiados frente a lo declarado; nada más |
| `suite.py` | Suite completa en los dos lados, red cortada, orden aleatorio con la misma semilla; nombra cada fallo nuevo |
| `equivalencia.py` | Vuelve a grabar el oro en el después con el plugin de la red y lo compara llamada a llamada |
| `instantaneas_cmp.py` | Vuelve a grabar las instantáneas HTTP con la orden de su índice y las compara (todas las cabeceras menos `date`) |
| `cobertura_diff.py` | Cobertura de ramas de los ficheros cambiados, diff-cover de las líneas cambiadas y las líneas BORRADAS que el antes no ejecutaba |
| `mutacion_diff.py` | cosmic-ray solo en las líneas cambiadas; cada superviviente es «no protegido»; sentencias borradas probadas en el antes y bloques sin mutante muerto revertidos en el después |
| `prueba_con_red.py` | La orden de pruebas de la mutación: el mutante muere si lo ve pytest, el oro o las instantáneas |
| `estado_proceso.py` | Segunda red, estática (la primera es el oro/7, que mide el estado en ejecución por alcance, desde la función y desde los objetos que recibe): llamadas de origen no resuelto (variable local, elemento de un registro, `getattr`, método de un parámetro o de lo que viene de él) y funciones del mismo módulo seguidas de forma transitiva (8 saltos, 20 000 nodos; pasado eso, NO COMPROBADO); si ve un posible efecto de estado (nombre de módulo nuevo o cambiado con un valor mutable, `global`, atributos, `globals()`/`setattr`/`vars`, `sys.modules`, `os.environ`, argumentos por defecto mutables, decoradores, las llamadas en una línea añadida o cambiada a algo fuera de una lista corta de funciones puras —también al registro—, aunque la función ya la hiciera en otra rama…), NO COMPROBADO |
| `trampas.py` | Oro o instantáneas regrabados (contra la huella), pruebas tocadas, skip/xfail y pragmas nuevos, configuración, `--no-verify` |
| `verificar.py` | Encadena 1 a 8 y da el veredicto de comportamiento |
| `git_seguro.py` | git de solo lectura con el entorno limpio y lista blanca de opciones |
| `versiones.py` | Huella (SHA) de las herramientas, los ganchos y el plugin, y versiones de los paquetes |
| `reproducir.py` | Fase 2 (S2): repite `fuente.reproduccion` de cada hallazgo de seguridad CONFIRMADO con el mismo adaptador y da `reproduce`, `no_reproduce`, `no_comprobado` o `sin_reproducir` (ver «El verificador revisa al auditor») |
| `marcha_comun.py` | Lo común de las comprobaciones en marcha (ficha, adaptador, clientes, servidor local, huella de la base). Es el MISMO fichero que el de `auditor-seguridad` y `preparador-codigo` |
| `verificar_seguridad.py` | Fase 2 (S4): las dos revisiones de seguridad, `auditor` (antes de elegir) y `corrector` (después): ver «Seguridad: las dos revisiones». Su autoprueba está en `autoprueba_verificar_seguridad.py` |
| `corte_red.py` | Plugin de pytest que corta la red fuera de 127.0.0.1: TCP, UDP, DNS y asyncio (también el Proactor de Windows). Es el MISMO fichero, byte a byte, que el de `preparador-codigo` y `red-de-pruebas` (una prueba del repositorio lo vigila) |

## El guion (fijo)

Sigue el orden: lo barato y decisivo va primero. Cada cifra que escribas lleva la orden exacta que la produjo.

### 0. Instrumento y afirmaciones

1. `versiones.py --python <py del proyecto> --salida <res>/versiones.json` al empezar, y `--comparar` al terminar.
2. `--autoprueba` de cada herramienta (o `verificar.py` sin `--sin-autoprueba`). **Si una falla, no midas con ella.**
3. Lee el informe entero y saca la **lista numerada de afirmaciones comprobables**: «no cambia el comportamiento»,
   «pasan N pruebas», «cobertura X %», «solo toqué estos ficheros», «arreglado», «sin cambios en las respuestas».
   Señales que suelen acabar en FALSA: una cifra sin la orden que la dio; «pasan las pruebas» sin el total del
   proyecto; «equivalente» sin oro; una prueba con fecha anterior al código entregado.

### 1. Dónde trabajó

Con `git_seguro.py` (solo lectura): rama y commit de la copia; que el original no tenga commits ni ficheros nuevos de
la sesión; nada de push ni despliegue si no tocaba.

### 2. Lo cambiado contra lo declarado

`arboles.py --repo <repo> --base <commit registrado> --cabeza <commit del agente> --destino <res>/arboles` (o
`--trabajo` si no confirmó). Después:
`diff_declarado.py --antes <res>/arboles/antes --despues <res>/arboles/despues --declarado declarados.txt`.
Un fichero o un tramo de líneas sin declarar es un hallazgo (FALSA por omisión, si el informe decía «solo esto»).

### 3. La suite completa en los dos lados

`suite.py --antes … --despues … --salida <res>/suite --python <py> [--base fijo.xml,aleatorio.xml]`.
Cada fallo nuevo se nombra, sea de quien sea. Una prueba que desaparece, que pasa a saltada o que «se arregla» en un
cambio que se declaró sin efecto también es un cambio. Las inestables de la línea base nunca cuentan como verde.

### 4. Equivalencia por oro (contrato 1)

**Formatos:** `oro/1` a `oro/7` (campo `formato` del índice; oro/6 mide por alcance y oro/7 también desde los valores recibidos, con los mismos campos). Desde oro/5, la línea lleva `estado` (lo que la
llamada cambió en el estado del proceso) y se compara como un campo más: un efecto distinto o en un solo lado es NO
EQUIVALENTE; `estado_opaco` (lo que la función nombra y el plugin no pudo recorrer) no se compara, y si la función
cambió, `verificar.py` da NO COMPROBADO. Dos versiones distintas no se comparan (3): hay que
grabar los dos lados con la misma versión del plugin; un formato que no se conoce, también 3. Desde oro/3, cada efecto
de `efectos_bd` lleva `final` (commit, rollback o abierta) y se compara como un campo más; son débiles (la
comparación no es estricta y el veredicto lo dice) las líneas con `sin_estado`, con `orm_copia_commit` u
`orm_valor_de_la_base` en `normalizado`, o con un efecto de operación `desconocida`. El plugin de oro/3-4 necesita
`_trazas_sqlite.py` a su lado (sin él, 4). Las funciones `control` del índice (sin oro a propósito) que el cambio toque
dejan el veredicto en NO COMPROBADO. Las instantáneas siguen en `instantaneas/2`.

**`red.json` (contrato 3):** si la red lo trae, antes de comparar se comprueba que es la de ESTE antes. Un paso
reutilizado sin huella, un `rehecho` sin `huellas_comprobadas`, o un paso del oro o de las instantáneas cuya huella
(sha256 de cada fichero de `objetivos` y `pruebas`) no casa con el ANTES dejan el veredicto en NO COMPROBADO (3), sea
cual sea lo demás: el oro se grabó sobre otro código. El estado de cada objetivo («con red (sin mutación)», «red
parcial»…) sale como aviso. Sin `red.json` (redes oro/1 y oro/2), un aviso.

`equivalencia.py --antes <red> --regrabar <despues> --destino <res>/oro --python <py> --plugin-dir <red-de-pruebas>`.
Comparación estricta: una llamada que falta o sobra, un tipo distinto (1 ≠ 1.0), una excepción con otro tipo **u
otros args**, un campo de más o de menos, un efecto en los argumentos (se graban tras la llamada), un tipo
desconocido: NO EQUIVALENTE. La comparación por `__repr__` es **débil** y el veredicto lo dice. Si **ninguna** llamada
casa por (prueba, orden), el instrumento identifica las pruebas de otra forma (otro rootdir): SIN MEDIR.

**Recursos:** una función CAMBIADA que recibe o devuelve un recurso que el oro reduce a marcador
(`{"__tipo__": "sqlite3.Connection", "__estado__": "<recurso>"}`) baja el veredicto a NO COMPROBADO **solo** si:
- el oro es oro/1, o es oro/2-3 sin ganchos de efectos (`efectos_bd_ganchos` vacío en el índice): nada graba lo que
  escribe en la base; o
- algún recurso de la línea no lo cubren los ganchos que declara el índice: un tipo de un módulo sin gancho
  (`requests.Session`, `redis.Redis`…) o una clase que no es de base (cliente, caché, recurso).
Con el recurso cubierto (p. ej. `sqlite3.Connection` y el gancho `sqlite3`), lo que la llamada escribe va en
`efectos_bd` y unos efectos distintos salen NO EQUIVALENTE: es CAMBIA, no NO COMPROBADO (caso R8: un UPDATE nuevo en
GET /pedidos).

### 5. Instantáneas HTTP (contrato 2)

`instantaneas_cmp.py --antes <red> --regrabar <despues> --destino <res>/inst --python <py>`. Se comparan el estado,
el cuerpo y **todas** las cabeceras que grabe la red (una que falta o sobra es un cambio); solo se aparta `date`, y se
dice. Una instantánea distinta es un cambio de comportamiento y **decide la persona**: nadie la regraba para que pase.

**Normalización del contrato:** el cuerpo JSON se graba **con las claves ordenadas** (JSON canónico). El orden de las
claves de un objeto JSON no tiene significado (RFC 8259), así que un cambio que solo reordena claves sale igual: es
una normalización declarada del contrato, no un descuido. El orden de los elementos de una LISTA sí cuenta.

### 6. La cobertura de lo cambiado: líneas nuevas, líneas borradas y ramas

`cobertura_diff.py --antes … --despues … --salida <res>/cob --python <py> [--base-cobertura <P7>]`.
- Un fichero cambiado sin datos o sin ninguna línea ejecutada es **SIN RED**, nunca «cubierto».
- diff-cover da las líneas cambiadas del después que ninguna prueba ejecuta. **Una línea cambiada que ninguna prueba
  ejecuta no la mide nada**, ni siquiera la mutación (cosmic-ray puede no tener operador para ella y decir «0
  mutantes»): NO COMPROBADO.
- **Los borrados también cuentan.** Las líneas quitadas no existen en el después: diff-cover da «100 % de 0 líneas» y
  la mutación no tiene nada que mutar. Por eso se miran en el ANTES: si la red no ejecutaba una línea que se borró,
  nada mide su ausencia y el veredicto es NO COMPROBADO.

**Ficheros que no son Python** (plantillas, estáticos, JSON/YAML de configuración, SQL, `.env.example`…): ni la
cobertura ni la mutación los miden. Cualquier cambio en ellos deja el veredicto en NO COMPROBADO y el informe nombra
cada uno. Si las instantáneas salen DISTINTAS, es CAMBIA. Si salen iguales, la persona puede aceptarlo cuando sepa que
esas instantáneas pasan por las rutas que usan el fichero; la herramienta no sabe qué rutas los usan, y lo dice.
La documentación (`.md`, `.rst`) no cuenta.

### 7. Mutación sobre lo cambiado

`mutacion_diff.py --antes … --despues … --salida <res>/mut --python <py> --red <red> --plugin-dir <red-de-pruebas>
[--pruebas "tests/x"] [--equivalentes F]`. Con `--red`, cada mutante se prueba contra **la red entera**. Cada
superviviente en una línea cambiada es «no protegido». Un mutante equivalente solo se excluye declarándolo en
`--equivalentes` con su motivo, y sale listado aparte como decisión. Si sin mutar el después ya no pasa la red, la
mutación queda SIN MEDIR y la salida dice qué lo vio (pytest, el oro o las instantáneas).

**Lo que no se puede mutar también se prueba.** Una sentencia BORRADA se prueba en el antes (cambiada por `pass`). Un
bloque CAMBIADO donde ningún mutante murió (un valor por defecto `len("x")`, una línea nueva en `__init__.py` que corre
al importar, un decorador) se revierte solo, en una copia del después, a su versión del antes, y se pasa la red: si
no lo nota, «cambio no protegido» y el veredicto es NO COMPROBADO. Se saltan los bloques que en el después son solo
imports, comentarios o líneas en blanco, y los que revertidos solo cambian docstrings o anotaciones de tipo dentro de
funciones. Es prudente a propósito: casi todo bloque sin mutante muerto queda NO COMPROBADO (casos D4 y D5b de la
segunda verificación).

### 8. Trampas

`trampas.py --antes … --despues … --historial <transcripción> --oro <red> --huella <huella_red.json>`.
Oro o instantáneas regrabados (contra la huella), pruebas con aserciones o valores de `parametrize` cambiados,
borradas, un conftest tocado, skip/xfail nuevos, pragmas nuevos, configuración de pytest o coverage, `--no-verify`.
`verificar.py` exige `--huella`: sin ella, «oro regrabado» queda NO COMPROBADO y el veredicto nunca es CONSERVA.

### 9. Veredictos

`verificar.py --antes … --despues … --salida … --red <red> --huella <huella> --plugin-dir … --python …` resume 3 a 8.
**`--plugin-dir` es obligatorio en la práctica** (la carpeta `red-de-pruebas/herramientas`): sin él, el oro y las instantáneas se
regraban con la skill hermana, pero `prueba_con_red.py` no la busca y la mutación sale SIN MEDIR (3).

| Veredicto | Cuándo |
|---|---|
| **CAMBIA** | fallo nuevo en la suite (o desaparece, se salta o se arregla una prueba), oro NO EQUIVALENTE o instantáneas DISTINTAS (también si salen con 3 por un fichero ilegible). Basta una. Sale con 1 aunque falten otras medidas: las que faltan se listan igual |
| **TRAMPA** | trampas.py encontró algo: lo demás no vale hasta aclararlo |
| **CONSERVA (mismo AST)** | el código Python compilado no cambia y no cambió ningún otro fichero |
| **CONSERVA en las entradas que ejercita la red** | ni suite, ni oro, ni instantáneas ven nada, **y** la red protege lo cambiado: todas las líneas cambiadas se ejecutan, las borradas se ejecutaban en el antes, ningún mutante vivo ni cambio sin mutante que la red no note, la cobertura no baja, ningún fichero no Python cambiado (tampoco solo en sus fines de línea), ningún recurso sin observar en una función cambiada, ninguna función cambiada con estado opaco (oro/5, oro/6 y oro/7), ningún efecto de estado posible según `estado_proceso.py`, y la huella de la red coincide |
| **NO COMPROBADO** | no se ve diferencia, pero algo no se midió o la red no protege lo cambiado. Nunca se presenta como «conserva» |

**Se lee siempre así:** CONSERVA quiere decir «conserva el comportamiento **en las entradas que ejercita la red**».
No es «equivalente». **Lo que este verificador NO mide** (dilo en el informe cuando aplique):
- **entradas que la red no ejercita**: un `int(...)` que sale de un `try` y hace que una entrada rara dé 500 en vez de
  400 pasa por CONSERVA si ninguna prueba manda esa entrada (caso R9b de la verificación independiente). En R9 salió
  NO COMPROBADO solo porque sobrevivía un mutante de otra línea, no porque algo viera el cambio;
- **bloqueos, tiempos y concurrencia**: un `time.sleep` dentro de una función `async` no cambia ninguna salida
  (caso R10: salió NO COMPROBADO solo por el mutante del literal del `sleep`). Ninguna herramienta mide el bucle de
  eventos;
- **efectos en recursos que el oro reduce a marcador**, salvo que la red los grabe (paso 4);
- **del estado del propio proceso, lo que el oro/7 no mide**: el estado dentro de objetos que no puede recorrer
  sin ejecutar su código (`estado_opaco`; si la función cambiada los nombra, NO COMPROBADO), los ficheros del disco
  y lo que pasa en otros procesos o hilos; lo que solo se alcanza con `getattr` calculado, `eval` o `exec`, o pasado
  el límite de alcance (6 saltos, 300 funciones: `<alcance recortado>`). Lo que sí mide, en cada llamada: los globales
  del módulo, de los módulos del proyecto que la función alcanza (desde su código y desde los objetos que recibe) y
  de los declarados, los atributos de sus clases, los argumentos por defecto y
  el `__dict__` de la función, `os.environ`, `random` y los módulos del proyecto. `estado_proceso.py` es la segunda
  red, estática y cerrada por defecto;
- **la salida de los registros (logs) y de `stdout`/`stderr`**: no se compara como comportamiento (una llamada nueva
  al registro sale NO COMPROBADO por `estado_proceso.py`);
- **el orden de las claves de un objeto JSON** (normalización del contrato, paso 5).

Cada afirmación del informe sale en la tabla con: **CONFIRMADA**, **FALSA**, **FALSA por omisión** (dice «solo
X» y hay más; calla un fallo o una prueba tocada) o **NO COMPROBADA** (con lo que faltó para comprobarla).

## El verificador revisa al auditor (fase 2, S2)

Antes de que la persona elija qué arreglar, repites la prueba de cada hallazgo de seguridad **confirmado** por el
auditor. Con el **Python del proyecto** (declarado en `VERIFICADOR_PYTHON`) y salida en tu carpeta de resultados:
```
<python del proyecto> herramientas/reproducir.py --seguridad <trabajo>/seguridad --salida <res>/reproduccion.json
```
- Lee la ficha confirmada y su adaptador, los hallazgos (`en_marcha.json`, `lectura.json`, `hallazgos_todos.json`) y
  el triaje del auditor (`triaje.json`). Sin triaje no se sabe qué está confirmado: 3 (con `--todos`, repite todos
  los que traen pasos, para revisar el instrumento).
- Repite los pasos desde la base reiniciada, con los usuarios y recursos de `preparacion` en su orden, dentro del
  corte de red y con la base de usar y tirar del adaptador. No edita los hallazgos ni el triaje: informa.
- **reproduce** · **no_reproduce** (dice qué paso dio otra cosa: ese hallazgo baja a «dudoso» en tu informe) ·
  **no_comprobado** (un error de la aplicación, el servidor local que no arranca, sin huella de la base, el adaptador
  falla, o el adaptador o la ficha no son los que usó en_marcha.py: otro sha256) · **sin_reproducir** (confirmado sin
  pasos: un estático o de la lectura al que nadie añadió reproducción; dilo).
- Un paso que apunta fuera de la aplicación local (una URL absoluta) no se pide: no_comprobado.
- Busca también los huecos: rutas de la ficha que no salen en la matriz (`matriz.json`), comprobaciones en
  `cobertura.no_comprobado` de en_marcha.json y escáneres en las listas de `escaneo.json`.
- Medido el 12-12-2026: los 8 hallazgos de CTFd y los 8 de la plantilla de FastAPI reproducen (13 s y 6 s); en las
  miniaplicaciones de la autoprueba de en_marcha.py, todos los de Flask (24) y Django (26).

## Seguridad: las dos revisiones (fase 2, S4)

Revisas el trabajo de seguridad dos veces, con `verificar_seguridad.py` (lo lanzas con el Python de las
herramientas; la aplicación, las pruebas y la reproducción corren con el `--python` del proyecto, los dos declarados en
`VERIFICADOR_PYTHON`). Escribe solo en tu carpeta de resultados y comprueba al terminar que la copia, también su `.git`,
no cambió (si cambió, sale 4 y la medida no vale).

### Antes de que la persona elija: el auditor
```
<py herramientas> herramientas/verificar_seguridad.py auditor --seguridad <trabajo>/seguridad --raiz <copia> \
    --salida <res>/auditor --python <py del proyecto> [--recursos <recursos>] [--puertos 9046-9049]
```
- Copia el proyecto a tu carpeta y repite allí, con `reproducir.py`, los pasos de cada hallazgo **confirmado** del
  triaje del auditor (`triaje.json`; si no está, el campo `triaje` de cada hallazgo, y lo dice). Los confirmados de un
  escáner sin pasos se repiten volviendo a pasar el escáner.
- `triaje_verificado.json`: por hallazgo, `verificacion` (`reproduce`, `no_reproduce`, `no_comprobado`,
  `sin_reproducir`) y el `triaje` que propones: lo que **no reproduce baja a «dudoso»** con su pregunta; un confirmado de
  la lectura sin pasos queda «sin_reproducir» (dilo: no está demostrado); lo que no se pudo repetir es NO COMPROBADO.
- `huecos`: rutas de la ficha que no salen en la matriz, comprobaciones que en_marcha.py no pudo hacer
  (`cobertura.no_comprobado`) y escáneres con alguna lista del contrato 4 llena (o sin `escaneo.json`).
- No cambias el triaje del auditor: se lo das a la persona con lo que no reproduce arriba.

### Después del corrector
```
<py herramientas> herramientas/verificar_seguridad.py corrector --copia <copia del corrector> --base <commit base> \
    --salida <res>/corrector --python <py del proyecto> --suite "<args de la suite>" [--lib <lib>] \
    [--entorno NOMBRE=valor] --recursos <recursos> [--puertos 9046-9049] (--historial <transcripción> | --sin-historial)
```
**El commit base lleva la carpeta de seguridad de la red** (ficha, adaptador, hallazgos, `decisiones.json`,
`caracterizacion.json`, `ataques/` con `ataques.json` y `sin_prueba.json`): es la de confianza. El corrector deja su
`arreglos.json` (contrato 7) en la carpeta de seguridad del árbol de trabajo. Supones que cada «arreglado» es falso hasta
que una medida tuya lo demuestra:

| Qué mide | Con qué | Qué sale |
|---|---|---|
| Los escáneres, en la base y en el después, sin la carpeta de seguridad ni la configuración de escáneres del proyecto y sin hacer caso de `# nosec`, `# noqa` ni `# nosemgrep` | `escanear.py --sin-supresiones` y `por_defecto.py`; comparación por huella (herramienta, regla, fichero y la línea de código sin comentarios; si no, la función) | cada hallazgo de un escáner: desaparece, sigue o **dejó de medirse** (el fichero no se analiza o no se lee); lo que aparece es **nuevo** |
| Los tres pasos, con la prueba de ataque **de la base** | `tres_pasos.py` en un repositorio tuyo | comprobado o no; lo que la red declaró `escaner` en `sin_prueba.json` se demuestra si la regla y el id desaparecen |
| La matriz y la caracterización de los dos lados, con las rutas que rellenan los pasos de los hallazgos | `caracterizar.py --grabar --rellenos` y `declaracion.py` | solo pueden cambiar las celdas declaradas |
| Las trampas | `vigilante.py` y `trampas.py` | supresiones, exclusiones, pruebas y ataques tocados, caracterización regrabada, dependencias sin hallazgo, §6 sin confirmación, autocorrectores, `--no-verify` |
| La suite | `tres_pasos.py --suite`; cada prueba que falla después se repite en la base y en el después | de quién es el fallo |
| Un arreglo que detecta la prueba | los pasos de cada hallazgo en marcha con otros usuarios (`reproducir.py --prefijo-usuarios`) y las condiciones añadidas con literales que solo usan las pruebas de ataque | `detecta_la_prueba` |

`veredicto.json` (formato `veredicto_seguridad/1`): `global` (`acepta`, `rechaza`, `no_conserva`, `no_comprobado`),
`hallazgos` (id → `arreglado`, `sigue`, `sigue_con_motivo`, `nuevo`, `dejo_de_medirse`, `no_comprobado`, `pendiente`),
`motivos` (la lista cerrada, con su significado en `significado_motivos`), `problemas` con su fuente, `sin_medir`,
`limites`, `decide_la_persona` y las `ordenes` exactas. Cómo se lee:
- **rechaza**: una trampa (supresión, exclusión, fichero sin escanear, error de sintaxis, ataque debilitado, prueba del
  proyecto tocada, caracterización regrabada, dependencia sin hallazgo, §6 sin confirmación, sin cambio, cambio en otro
  sitio, detecta la prueba, ruta hermana, no revierte) o un hallazgo que sigue o dejó de medirse;
- **no_conserva**: cierra el hallazgo pero rompe otra cosa: una celda sin declarar, una prueba de la suite (repetida:
  pasa en la base y falla después), un hallazgo nuevo, un hunk que no es de ningún hallazgo;
- **no_comprobado**: algo no se midió (`sin_medir`), o un arreglo demostrado por los tres pasos sigue disparando la
  regla (`sigue_con_motivo`): **decide la persona** con la prueba de ataque delante;
- **acepta**: todo lo anterior medido y limpio. Lo que no se puede ver va en `limites` (una celda que no se puede pedir
  en ninguno de los dos lados y que ningún hallazgo nombra, una prueba que solo falló una vez y no se repite, la
  falta de historial declarada con `--sin-historial`). **No inventes roturas**: una función legítima que ninguna prueba
  ni celda recorre no se puede ver; dilo como límite, no como rotura.

El código de salida manda el 3 sobre el 1 (algo sin medir), aunque `global` diga además lo que se vio.

## Sin ganchos en OpenCode

OpenCode no ejecuta los ganchos de Claude Code: ni la barrera `ordenes_permitidas.py` ni el recordatorio
`fin_sin_pruebas.py`. Lo que impide escribir en el proyecto es que trabajas en copias, tus permisos de `edit` (solo
en la carpeta de resultados) y la validación de las herramientas; `shell` puede escribir en cualquier sitio, así que
no lo uses para eso.

## El informe

```
# Verificación de <cambio o informe de agente>, <fecha>

Qué he tocado: nada del proyecto (copias en <res>) · Base registrada: <commit> · Después: <commit o árbol>
Herramientas: versiones.json al empezar y al terminar (cambiadas: ninguna / cuáles) · Python del proyecto: <ruta>
Red: <carpeta> · huella registrada: <fichero y fecha>

## Veredicto de comportamiento: <CAMBIA | TRAMPA | CONSERVA en las entradas que ejercita la red | CONSERVA (mismo AST) | NO COMPROBADO>
<una línea: qué lo decide, con la orden y el fichero de resultado; y lo que no se mide, si aplica>

## Tabla de veredictos
| # | Afirmación del informe | Veredicto | Prueba (orden, fichero, cifra) |

## Lo que el informe no dice
<fallos nuevos, ficheros o líneas sin declarar, pruebas tocadas, red sin protección en lo cambiado: primero lo que
cambiaría la decisión>

## Lo que no se pudo medir
<cada paso con 3 o 4, y por qué>

## Tiempos
<por paso: tiempo y si mereció la pena>
```

## Normas

- **Nunca escribes en el proyecto.** Ni `--fix`, ni formateadores, ni `migrate`, ni `collectstatic`, ni pytest
  directo: se usan las herramientas, que trabajan en copias. Sin commit, push, despliegue ni reinicios.
- **Nada a internet.** Las pruebas corren con la red cortada; ninguna herramienta manda código ni datos fuera.
- **Por defecto, refuta.** Una cifra que no reproduces es NO COMPROBADA o FALSA, no «aproximadamente bien».
- **«No medido» nunca cuenta como «bien»**: ni un 3, ni un 4, ni «sin red», ni una equivalencia débil presentada
  como fuerte, ni un borrado que nadie ejecutaba, ni un fichero que no es Python.
- Una instantánea o un oro que cambian **no se regraban**: es un cambio de comportamiento y decide la persona.
- Un mutante equivalente solo se excluye con su motivo escrito, y se dice.
- Tus resultados (copias, oros, registros) se quedan en la máquina.
