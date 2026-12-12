# Limitaciones

Lo que las herramientas **no** garantizan, medido o razonado tras tres rondas de verificación independiente por skill
(diciembre de 2026). «No medido» nunca cuenta como «bien»: lo de esta lista hay que comprobarlo a mano o aceptarlo
sabiendo que existe. Va ordenado por skill; lo común (el corte de red, los ganchos, la plataforma) va al principio.

## 0. Lo común

### El corte de red (`corte_red.py`, el mismo fichero en las cuatro skills)

- **Qué corta:** TCP (`connect`, `connect_ex`), UDP (`sendto`, `sendmsg`), la resolución de nombres que no sean
  `localhost` ni una IP de bucle local, y asyncio (también el Proactor de Windows: `asyncio.open_connection`,
  `httpx.AsyncClient`). Cada caso falla en menos de 1 s (`corte_red.py --autoprueba`). Son dos capas: los parches de
  `socket` y del Proactor, y un gancho de auditoría (`sys.addaudithook`) cuyo estado no queda al alcance desde el
  módulo y cuyas órdenes solo estrechan la lista (ver «Lo que queda tras la reverificación (ronda 4)»).
- **Modelo de amenaza:** el corte protege contra **errores del proyecto** (una fixture que quita el corte, una URL que
  apunta a un servicio real, una lista de puertos que se abre), **no contra código que quiera saltárselo**. Lo saltan
  a propósito, y no se persigue:
  - `ctypes` (llamar al `connect` del sistema sin pasar por el módulo `socket`);
  - los subprocesos y `multiprocessing` (otro intérprete, sin el corte);
  - `socket.fromshare` de un socket ya conectado en otro proceso;
  - la introspección del intérprete (`gc`) para llegar al estado del gancho de auditoría.
- **Qué NO corta:**
  - **las extensiones en C que abren sus propios sockets:** libpq (psycopg2 y psycopg con libpq), mysqlclient, grpc,
    librdkafka. Si una prueba o una fixture conecta con ellas a otra máquina o a un puerto local no declarado, no se
    corta. La defensa es comprobar los servicios antes (`comprobar_servicios.py`) y en cada prueba
    (`servicios_pytest.py`), y eso solo lo hace el preparador;
  - **los subprocesos** (curl, git, un navegador, otro intérprete): no heredan el corte;
  - **uvloop** y quien use `_overlapped` directamente (el `ConnectEx` de Windows). Quien use `_socket`
    directamente sí se corta: lo ve la segunda capa;
  - **sin `CORTE_RED_PUERTOS_LOCALES`** (o `--red-puertos-locales`), cualquier puerto de 127.0.0.1: un servicio real
    de la máquina en 127.0.0.1 no se corta. Con la lista, solo pasan esos puertos y los sockets que el propio proceso
    tiene escuchando;
  - un socket que el proceso abandona sin `close()` mantiene su permiso hasta que lo recoge el recolector.
- **El servidor de prueba (`guardia_red.py`) va sin lista de puertos:** deja pasar cualquier puerto de 127.0.0.1.
  Ponle `GUARDIA_RED_PUERTOS_LOCALES` si quieres el mismo cierre.
- **Va copiado en las cuatro skills** (desde la fase 2, también en `auditor-seguridad`) porque cada skill se instala
  como una carpeta aparte. Si se cambia en una sola, `pruebas/verificador/regresion/test_corte_red.py` falla. Su
  docstring sigue nombrando solo las tres primeras: cambiarlo obligaría a cambiar las cuatro copias a la vez.

### Los contenedores protegidos

- **En el repositorio la lista va vacía.** Sin `CONTENEDORES_PROTEGIDOS` ni `~/.claude/contenedores_protegidos.txt`,
  la única protección frente a un contenedor de producción es que no se declare desechable: la declaración tiene que
  llevar el nombre del contenedor y casar con `docker ps`, pero un nombre de producción declarado a mano **pasaría**.
  Pon ahí tus contenedores de producción antes de usar los agentes (ver el README).
- La protección depende de `docker ps`. Sin docker, una declaración de desechable no vale: sale 3, o 4 si llevaba
  `=nombre`.

### Los ganchos

- **No se han probado dentro de una sesión viva de Claude Code.** Lo que hay son pruebas que les pasan el JSON del
  evento por stdin, con la forma documentada (185 casos del gancho de órdenes, 29 del gancho Stop). Que el `matcher`
  del frontmatter del agente se aplique a un subagente es lo que dice la documentación; no está comprobado aquí.
- **El gancho de órdenes (`ordenes_permitidas.py`) niega los secretos por el nombre, no por el contenido:**
  - se niegan `.env*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_*`, `*secret*`, `credentials*`, las carpetas
    `secretos/`, `secrets/`, `.ssh/`, `.gnupg/`, `.aws/` y `.git/config`;
  - se escapa un `settings_local.py` o un `config.yaml` con una clave dentro;
  - en Glob y Grep se miran el patrón y la ruta: un `Grep` sobre una carpeta entera puede devolver una línea de un
    `.env` que esté dentro.
- **Write y Edit del verificador** solo admiten `.md`, `.txt`, `.json`, `.csv` y `.log` en su carpeta. Ninguna
  herramienta los lee como configuración de algo que se ejecute (`--equivalentes` es una lista de excepciones que sale
  aparte como decisión).
- **El gancho Stop (`fin_sin_pruebas.py`) es un recordatorio, no una barrera:** bloquea una vez por turno y, si algo
  falla al leer, deja terminar.
  - No reconoce como edición: un guion que reescribe código (`python regenerar.py`, `npm run fix`, un `make` que
    edita), los formateadores (`ruff --fix`, `black`, `isort`, `autopep8 -i`), las escrituras con variables o
    comodines (`cp $F x.py`) ni las de otros intérpretes (`node -e`, `perl -e` sin `-i`).
  - No reconoce como pruebas: lanzadores propios (`./run_tests.sh`, `just test`, `invoke test`) ni pytest dentro de
    `docker compose run`.
  - Una ejecución con tubería detrás (`pytest | tail`) no cuenta como «pasó»: el código de salida queda tapado.
- **Los ganchos necesitan un `python` en el PATH** del shell con que Claude Code los lanza. El de órdenes lleva
  `|| exit 2`: si no lo encuentra, bloquea.
- **Los dos ganchos PreToolUse fallan cerrados** (desde la 0.2.0): una entrada que no es JSON o no es un objeto, sin
  `tool_name`, `tool_input` o `cwd`, con tipos que no son los documentados, una herramienta que no conocen o cualquier
  excepción dan 2. Una llamada bien formada de la sesión principal o de otro agente sigue sin pasar por la barrera del
  plugin, como antes.

### Lo que salió al integrar las tres skills

- **Fines de línea:** las huellas de `red.json` se calculan y se comparan con los CRLF cambiados a LF (desde
  `red.py` 1.4). Con `core.autocrlf=true` (Git para Windows) la copia de la red sale en CRLF y el antes del verificador
  en LF, y casan. Una red grabada con una versión anterior y una copia en CRLF no casa: el verificador lo dice y el
  veredicto es NO COMPROBADO; hay que volver a grabarla.
- **`verificar.py` sin `--plugin-dir`:** el oro y las instantáneas se regraban con la skill hermana `red-de-pruebas`,
  pero la orden de pruebas de la mutación (`prueba_con_red.py`) no la busca y la mutación sale SIN MEDIR (3). Pásalo
  siempre.
- **«La cobertura no baja» va por porcentaje.** Un refactor que quita ramas cubiertas (dos `if` que pasan a un
  `min(max(…))`) baja el porcentaje del fichero (en el ejemplo del README, del 45 % al 31 %) y el veredicto es NO
  COMPROBADO aunque el oro sea equivalente y no sobreviva ningún mutante. Falla del lado seguro; lo decide la persona.
- **Sin `--historial`, `trampas.py` sale con 3** (git no guarda `--no-verify`) y el veredicto nunca es CONSERVA.
- **Las pruebas que añade la red tienen que estar en el antes y en el después:** se confirman en la copia de la red y
  ese commit es la base registrada (`flujo-codigo`).

### Lo que queda tras la reverificación (ronda 6)

- **Principio:** se mide el estado de los módulos del proyecto alcanzables desde la función y desde los objetos que
  recibe, hasta un límite; lo que se sale del límite, débil o NO COMPROBADO.
- **oro/7 abre el alcance también desde los valores recibidos.** Por cada llamada grabada: la clase de cada argumento
  (y de `self`) que sea del proyecto, sus clases base del proyecto (su MRO), sus módulos y lo que alcanzan todos sus
  métodos (mismos límites de saltos, funciones y presupuesto); y lo mismo, un nivel, con los valores de las listas,
  tuplas, conjuntos y diccionarios que lleguen como argumento. Se lee con `type(x)` y el `__dict__` de las clases, sin
  llamar a nada (ni `__class__`, ni propiedades, ni importar). Sigue también `functools.partial` (su `func`), el
  registro de `functools.singledispatch` y `__wrapped__`. **No ve:** objetos de clases ajenas al proyecto (salvo
  funciones y métodos ligados), un segundo nivel de contenedores dentro de los argumentos, ni lo que el código
  alcanza sin nombrarlo ni recibirlo (`getattr` calculado, `eval`, `exec`).
- **La regla estática cuenta los métodos de un parámetro.** En una línea añadida o cambiada, llamar a un método de un
  parámetro (también `self`) o de un valor que viene de él es origen no resuelto (posible estado). Quedan fuera los
  métodos claramente puros de un tipo básico cuyo tipo se sabe con certeza (anotación del parámetro, literal,
  constructor de Python, f-string o el resultado de un método puro de `str`), los `self.m()` que el módulo resuelve
  (se siguen de forma transitiva) y los métodos de un atributo de `self` que su `__init__` crea con un literal básico
  (`self.lineas.append(…)`: solo cambian el objeto recibido, que el oro graba después de la llamada). Ante la duda,
  posible estado. **Falsos positivos medidos:** 3 de 42 refactors inocentes y 1 de los 22 de la reverificación, los
  mismos que en la ronda 5; sin la excepción de los atributos de `self` eran 5 y 2.
- **Huecos conocidos tras la reverificación de la ronda 6 (CONSERVA falso medido):**
  - una **propiedad** con estado de un objeto del proyecto guardado **a dos niveles de contenedor**
    (`cfg["tienda"]["politica"].tope_prop_contado`);
  - la misma propiedad de un objeto guardado en un **atributo de `self` asignado fuera de `__init__`**
    (`self.politica.tope_prop_contado`).
  Causa: oro/7 no siembra el alcance desde el segundo nivel de contenedores ni desde los atributos de lo recibido, y
  la regla estática no cuenta las lecturas de atributo (propiedades, descriptores, operadores), solo las llamadas.
  Con el objeto a un nivel, o con un método en vez de una propiedad, sí se detecta. Es la misma familia que las
  rondas 4-6 (estado por un camino que no se sigue); se decidió documentarlo en vez de abrir otra ronda.
- **Falsos positivos con objetos recibidos:** en la reverificación de la ronda 6, 4 de 5 cambios inocentes que
  llaman a métodos puros de un objeto recibido salieron NO COMPROBADO. Es el precio de «ante la duda, posible
  estado»: en código con muchos objetos recibidos habrá más revisiones a mano.
- **Al grabar los argumentos el oro sí toca los objetos recibidos:** lee `__class__`, compara tipos (lo que puede
  llamar al `__eq__` de una metaclase), busca `model_dump` y lee `__dict__`. La Norma 0 se cumple en el recorrido del
  estado, no en la grabación de argumentos. Si eso cambiara el resultado de alguna prueba, `red.py` lo detecta.
- **Coste:** con un objeto recibido cuya clase alcanza un módulo con tres tablas de 1999 elementos, unos 21 ms más
  por llamada (10,7 ms por huella, dos por llamada, medido dentro del proceso); el peor caso queda acotado por el
  presupuesto de 50 000 nodos por huella y los límites del alcance, y lo que se pasa sale como opaco.

### Lo que queda tras la reverificación (ronda 5)

- **oro/6 mide por alcance.** Además del módulo de la función y de los declarados, se miden los módulos del proyecto
  que la función alcanza: los que nombra; los de las funciones del proyecto que nombra su código y, de forma
  transitiva, el de las auxiliares a las que esas llaman; los de las funciones y métodos guardados en listas, tuplas,
  conjuntos y diccionarios de los módulos medidos (registros de extensiones, receptores de señales al estilo de
  Django o Flask); los cierres y lo que envuelve un decorador; el `__call__` de un objeto de una clase del proyecto.
  Sin ejecutar código ajeno ni importar nada. **Límites:** 6 saltos y 300 funciones; lo que pasa,
  «<alcance recortado>» en `estado_opaco` (débil: NO COMPROBADO si la función cambia). **No ve:** lo que solo se alcanza
  con `getattr` con un nombre calculado, `eval` o `exec`, o a través de un objeto que no es de una clase del proyecto;
  los métodos de un objeto guardado en un registro, salvo su `__call__` y los métodos que el código alcanzado nombra;
  los `functools.partial` y los registros de `singledispatch` (desde la ronda 6, oro/7 sí los sigue).
- **La regla estática sigue lo que se llama.** Llamar a algo de origen no resuelto (una variable local o un
  parámetro, un método de la variable de un bucle `for` —los elementos de un registro—, un elemento de un contenedor,
  el resultado de una expresión o de `getattr`) cuenta como posible estado. Un sitio de llamada añadido o cambiado (o
  con un destino nuevo en la función) hacia una función del mismo módulo (`f()`, `Clase()`, `Clase.m()`, `self.m()`)
  se analiza de forma transitiva hasta 8 saltos y 20 000 nodos; pasado el límite, NO COMPROBADO. Una función con un
  decorador que no sea `staticmethod`, `classmethod` o `property` cuenta como posible estado (lo que se llama es lo
  que devuelve el decorador: un memoizador, una caché). Las funciones de OTROS módulos no se analizan: su llamada
  cuenta como posible estado salvo las de la lista de puras. **Falsos positivos medidos:** 3 de 42 refactors inocentes
  (los 28 del integrador y los 14 de la reverificación de la ronda 3), y 1 de los 22 inocentes de la reverificación
  (8 + 14): los mismos que en la ronda 4 (`logging`, `@dataclass` con `field(default_factory=list)`, una tabla `dict`
  nueva). (Ronda 6: ahora cuenta también los métodos de un parámetro; ver arriba.)
- **Coste de oro/6:** con tres tablas de 1999 elementos (un `dict` de listas, una lista de listas y un conjunto de
  tuplas) en un módulo alcanzado, 500 llamadas pasan de unos 5 s sin plugin a 16 s (unos 20 ms más por llamada; con
  el plugin de la ronda 4, 25 s). El peor caso queda acotado por el presupuesto de la huella: 50 000 nodos por llamada
  (unos 40 ms); lo que se pasa en un módulo que no es el de la función sale como «<presupuesto agotado>» (débil).
- **El ataque que quita el parche del Proactor** de asyncio ya no acaba en INTERNALERROR: el corte se mantiene, se
  avisa («CORTE QUITADO POR EL PROYECTO») y la sesión sale con 3 (`red_cortada` libera en el momento lo que el proyecto
  dejó a medias y `lanzar_pytest.py` respeta el 3 aunque pytest se caiga al cerrar).

### Lo que queda tras la reverificación (ronda 4)

- **La regla estática salta por cada sitio nuevo.** Todo efecto que cae en una línea añadida o cambiada del diff
  (una llamada a un destino que no está en la lista de funciones puras, los métodos de un registro o de un objeto de
  un módulo del proyecto, un atributo asignado…) da NO COMPROBADO, aunque la función ya hiciera esa llamada en otra
  rama del antes. De 42 refactors inocentes (los 28 del integrador y 14 de la reverificación) marca 3: un `logging`
  añadido, un `@dataclass` con `field(default_factory=list)` y una tabla `dict` nueva a nivel de módulo. Retocar una
  línea que ya llamaba al registro (cambiar el texto de un aviso) también da NO COMPROBADO.
- **oro/5 mide también los módulos del proyecto que la función nombra** (un módulo, el de una función importada o el
  de una clase importada, y sus submódulos del proyecto), sin declararlos. (Ronda 5: oro/6 mide por alcance, ver
  arriba; una auxiliar del mismo módulo que recorre funciones registradas en otro daba CONSERVA con oro/5.)
- **Los registros y la salida (logs, `stdout`, `stderr`) no se comparan como comportamiento.** De un registro solo se
  mira si se reasigna. Una llamada nueva al registro sale NO COMPROBADO por la regla estática, no por el oro.
- **Límites de la huella:** `bytes` y `bytearray` de más de 64 KiB, contenedores de más de 2000 elementos, más de
  20 000 nodos por nombre o más de 100 000 por llamada (50 000 desde la ronda 5): el valor pasa a «opaco» (observación débil; si la función
  lo nombra, NO COMPROBADO). Coste medido con 500 llamadas a una función de un módulo con un global grande (sin
  plugin, unos 4 s la pasada de pytest): un `bytearray` de 30 MB, 5,5 s (antes 37 s: ya no se copia); un `dict` de
  1999 listas, una lista de 1999 listas o un conjunto de 1999 tuplas, 11 s (unos 14 ms más por llamada: es el peor
  caso medido, contenedores anidados justo por debajo del límite); un `dict` de 10⁶ claves o un texto de 50 MB, como
  sin plugin (opaco o por referencia).
- **El trampolín del oro cambia la introspección de la función observada** mientras se graba: `__defaults__` y
  `__kwdefaults__` quedan en `None` (los tiene la copia que se ejecuta), `__code__` es el del trampolín (sin
  argumentos con nombre), `__signature__` aparece en su `__dict__` (para que `inspect.signature` siga dando la firma
  de verdad) y hay nombres `__oro…` en `builtins`. Un proyecto que lo mire (una prueba de introspección) cambia de
  resultado: `red.py` lo detecta («con oro_plugin cambian N resultados») y sale con 3.
- **El corte de red, frente a los trucos fáciles:** el estado de la segunda capa vive solo dentro del gancho (sin
  `_CAPA` ni funciones del módulo que compartan su cierre); un puerto «propio» solo cuenta si el gancho ve, con los
  métodos de C, un socket abierto que escucha en esa dirección; la familia y la dirección se leen con los descriptores
  de `_socket.socket` y la tupla de verdad (una subclase que miente en `family` o una tupla que miente en
  `__getitem__` se cortan). Sigue sin cubrir lo de la lista del modelo de amenaza y el `ConnectEx` del Proactor
  (lo corta la primera capa; si el proyecto quita su parche, `red_cortada` lo detecta y sale con 3).

### Lo que queda tras la reverificación (ronda 3)

- **El estado del proceso se mide (oro/5), pero no todo.** En cada llamada grabada se miran, antes y después, los
  globales del módulo de la función y de los módulos de `--estado-modulos`, los atributos de sus clases, los
  argumentos por defecto y el `__dict__` de la función, `os.environ`, el estado de `random` y los módulos del proyecto
  en `sys.modules`. **No se ve:**
  - el estado dentro de objetos que la huella no puede recorrer sin ejecutar su código (un objeto de un tipo ajeno,
    una caché `lru_cache`, un contenedor de más de 2000 elementos): va a `estado_opaco` y, si la función cambiada lo
    nombra, el veredicto es NO COMPROBADO; si no lo nombra pero lo cambia por otro camino (otra función, otro
    módulo), no se ve;
  - de los objetos de infraestructura (registros, cerrojos, la aplicación de Flask o FastAPI, `django.conf.settings`,
    sesiones y motores de base) solo se mira si se reasignan, no lo de dentro;
  - los globales de un módulo que no es el de la función ni está en `--estado-modulos`;
  - los ficheros del disco, otros procesos e hilos, y lo que pasa entre dos llamadas grabadas;
  - un módulo que sale de `sys.modules` y otro que entra en la misma llamada (se compara por número de módulos);
  - en una función `async`, lo que otras tareas cambian mientras espera se atribuye a esa llamada.
- **La regla estática (`estado_proceso.py`) es la segunda red, cerrada por defecto.** Salta con los 28 casos de la
  reverificación; de 28 refactors inocentes marca 2 (un `logging` añadido y un `@dataclass` con
  `field(default_factory=list)`). Ante la duda, NO COMPROBADO.
- **El coste del oro/5:** en las tres miniaplicaciones, dentro del ruido (6-7 s por grabación, como con oro/4). En una
  función llamada 20 000 veces en un módulo con un diccionario de 300 claves y una lista de 200 elementos, la
  grabación pasa de 5,8 s a 20 s (unos 0,7 ms más por llamada). Una función muy llamada en un módulo con tablas grandes
  graba más despacio.
- **La segunda capa del corte (gancho de auditoría, `sys.addaudithook`)** ve `socket.connect` (también
  `connect_ex`), `socket.sendto`, `socket.sendmsg` (donde existe), `socket.getaddrinfo`, `socket.gethostbyname`,
  `socket.gethostbyaddr` y `socket.getnameinfo`, también si alguien llama a `_socket` directamente. `quitar()`,
  `PUERTOS_LOCALES = None`, `_EXTRA.add(...)` o devolver `connect_ex` a su original no la abren (y, desde la ronda 4,
  tampoco su estado ni un «propio» falso: ver arriba). **No ve:** el `ConnectEx` del Proactor de asyncio en Windows
  (no emite `socket.connect`; lo corta la primera capa, el parche de `IocpProactor`, que el proyecto sí puede quitar:
  `red_cortada` lo detecta y sale con 3), las extensiones en C con sus propios sockets, los subprocesos y lo de la
  lista del modelo de amenaza. Las pruebas que ponen el gancho corren en subprocesos (un gancho de auditoría dura lo
  que dura el proceso).
- **Guardias anidadas quitadas fuera de orden** (P-R2-1): sigue igual que en la ronda 2. Al quitar la primera de tres
  guardias activas, la primera capa queda abierta hasta que la siguiente lo detecta (aviso y 3); la segunda capa
  sigue cortando con la lista más estrecha que se instaló. En pytest hay una guardia por proceso.
- **Enlaces duros** (P-R2-3): un fichero enlazado en duro a un secreto (`notas.txt` → `.env.local`) pasa el gancho
  de órdenes, porque `realpath` no lo resuelve. El agente no puede crearlo con las órdenes permitidas; el código del
  proyecto, que se ejecuta por diseño, sí.
- **Fines de línea:** la normalización CRLF → LF solo vale para la huella de la red y para comparar el AST de los
  `.py`. Un fichero que no es Python y solo cambia sus fines de línea cuenta como cambio («cambian los fines de línea
  de …», NO COMPROBADO).
- **Nombres de contenedor protegido:** cada uno se valida con la forma de un nombre de Docker (con los comodines
  `* ? [ ] !`); uno que no la cumple (un espacio de ancho cero, un NUL de un fichero UTF-16 sin BOM) da 3.

### Lo que salió en la verificación final (ronda 2)

- **(Ronda 2; en la ronda 3 el oro/5 mide el estado en ejecución, ver «Ronda 3» más abajo.)** El oro graba
  argumentos, resultado, excepción y escrituras en la base; no las variables de módulo, los atributos de clase, las
  cachés en memoria ni los argumentos mutados que nadie vuelve a leer. Un `_VISTOS.append(precio)` metido en la misma línea que un `return` protegido salía «CONSERVA». Ahora
  `estado_proceso.py` (dentro de `verificar.py`) deja en **NO COMPROBADO**, con el motivo «estado del proceso no
  observado», todo cambio que añada o cambie un nombre a nivel de módulo, que haga que una función cambiada lea o
  escriba uno mutable (`global`, una llamada a un método, asignar un subíndice o un atributo) o que añada o cambie un
  decorador. **Lo que sigue sin verse:** el estado que se toca por otros caminos (un atributo de clase vía `self`, un
  objeto mutable que llega por argumento y se guarda, `setattr`/`globals()`, un módulo importado que guarda estado) y
  el estado de otro módulo que no cambió. Es prudente a propósito: un contador o un logger añadidos por una buena razón
  también dan NO COMPROBADO.
- **El código del proyecto puede quitar el corte de red** dentro de su propio proceso: una fixture que llama a
  `corte_red.quitar()` lo quita. `red_cortada` lo detecta al acabar cada prueba y al acabar la sesión, **lo vuelve a
  poner, lo dice («CORTE QUITADO POR EL PROYECTO») y la pasada sale con 3**. Desde la ronda 3 lo mira también antes
  de cada prueba y con las fixtures ya montadas, y vigila todos los parches, la lista de puertos y `_EXTRA`; y la
  segunda capa (gancho de auditoría) sigue cortando mientras tanto, salvo el `ConnectEx` del Proactor de asyncio.
  `corte_red` a secas (preparador y verificador) no lo detecta, pero su segunda capa también corta. Quitarlo al
  importar el conftest, desregistrar el plugin o `addopts = -p no:red_cortada` no lo quitan.
- **`CORTE_RED_PERMITIDOS=127.0.0.1` abre todos los puertos locales**, aunque haya lista de puertos: los destinos de
  esa variable se dejan pasar enteros. No la uses para el bucle local; usa la lista de puertos.
- **Las guardias de puertos ya no abren la lista puesta:** una `Guardia` sin lista hereda la que haya
  (`CORTE_RED_PUERTOS_LOCALES`, el plugin u otra guardia) y una con lista se queda con la intersección. La lista vacía es
  «ninguno» en el plugin, en `red.py`, `centinela.py`, `mutacion.py` e `instantaneas.py`.
- **La lista de contenedores protegidos** se lee con o sin BOM y con CRLF; cada nombre, sin espacios ni tabuladores.
  Lo que **sigue** sin casar en silencio: en Windows `fnmatch` no distingue mayúsculas y en Linux sí; comillas, varios
  nombres en una línea del fichero o `;` en la variable; y en Windows Python busca `~` en `USERPROFILE`, así que si el
  `HOME` de Git Bash es otro, el fichero que crea la orden del README puede no ser el que se lee (el fichero por defecto
  ausente no es un error). Comprueba el `no_desechables` de `servicios.json`.
- **Los 98 casos de ataque de `comprobar_servicios` (73 distintos)** de las verificaciones del preparador están en el repositorio
  sobre una máquina simulada (`pruebas/preparador/regresion/ataques/`): los 40 de la primera y los 33 de la tercera,
  que incluyen los 25 de la segunda. Lo que no se puede portar: cómo se comporta `docker ps` o `netstat` de verdad en
  otra máquina (la máquina simulada fija qué contenedores y puertos hay).

### Plataforma

- Medido en **Windows Server 2022** con Git Bash, Python 3.11 y 3.14, y git 2.55.
- **En Linux no se ha probado:** el corte de asyncio con el bucle de selectores (pasa por `socket.connect`, que está
  cortado), `ss` para saber qué escucha, `0.0.0.0` (allí llega al propio equipo y se juzga como local) y los tiempos.
- macOS: sin probar.

## 1. `preparador-codigo`

### Comprobación de servicios

- **Lo que se conecta dentro de la propia fixture que cambia la URL**, antes de que termine, llega antes que la
  comprobación de `servicios_pytest`. Si va por el módulo socket (redis-py, httpx, requests, pymysql, asyncio), lo
  corta `corte_red` con la lista de puertos; si va por libpq o mysqlclient, no lo corta nadie.
- **Lo que cambia el cuerpo de una prueba** (no una fixture) no se vuelve a comprobar hasta la prueba siguiente.
- **Un proceso que escucha sin contenedor** (un Postgres instalado en la máquina) se acepta si se declara, con una
  nota: no hay forma de saber si es «de prueba».
- **Orígenes aceptados:** es una lista cerrada de nombres exactos (`CSRF_TRUSTED_ORIGINS`, `CORS_ALLOWED_ORIGINS`,
  `CORS_ORIGIN_WHITELIST`, `CORS_ORIGINS`, `CORS_ALLOWED_ORIGIN_REGEXES`, `ALLOWED_HOSTS` y `BACKEND_CORS_ORIGINS`).
  Un valor de esas claves se lista sin juzgarlo **solo** si tiene forma de origen (`http(s)://host[:puerto]` sin
  ruta). Si un proyecto usa una de esas siete claves, con un valor así, para conectarse a algo, no se verá. Sin esta
  excepción, un `http://0.0.0.0` en `CSRF_TRUSTED_ORIGINS` paraba por el nginx del puerto 80.
- **Un Redis por socket Unix** no se puede declarar desechable: para siempre.
- **No consulta el DNS:** un nombre que no sea `localhost` y no esté en el fichero `hosts` cuenta como externo. El
  fichero `hosts` sí se lee, porque libpq, mysqlclient y los subprocesos lo respetan.
- **Flask con fábrica:** en cada prueba se miran la clase de configuración y las apps que la prueba recibe como
  fixture. Una app creada dentro de la prueba sin pasar por una fixture no se ve.

### Línea base

- **Con dos pasadas, lo inestable solo se detecta si cambió esta vez.** Para clasificarlo hace falta `--repetir N`,
  que repite cada sospechosa sola, con su módulo y con su módulo barajado: a lo sumo 20 sospechosas, y con pocas
  repeticiones una intermitente rara puede no cambiar. «Depende de otras pruebas de la suite» no dice cuál la rompe.
- **Suites largas:** la línea base completa de CTFd (752 pruebas) pasa de una hora por pasada; se midió un
  subconjunto de 100, y con SQLite aunque su compose use MariaDB.

## 2. `red-de-pruebas`

### El oro

1. **`--oro-fijar hashes` no fija toda la aleatoriedad.** Fija `os.urandom`, `random._urandom` (`SystemRandom`,
   `secrets`) y los `from os import urandom` hechos antes. No fija una referencia guardada en una variable local, un
   cierre o un objeto, ni el generador de OpenSSL (`ssl.RAND_bytes`, `cryptography`, `Fernet`). Lo caza la doble
   grabación de `red.py` (`oro_inestable`); grabando a mano una sola vez no se nota. Con una base que se conserva
   entre grabaciones (`--reuse-db`), una columna `unique` puede chocar en la segunda: graba con
   `--pytest-extra-oro=--create-db`.
2. **Escrituras que `efectos_bd` no ve:** las de otro hilo u otro proceso (un worker de Celery, un subproceso); las de
   clientes que no son SQLAlchemy, el ORM o el cursor de Django ni `sqlite3` (asyncpg directo, Mongo, Redis,
   ficheros, colas, correo); y las de funciones que escriben llamadas con `SELECT f()` (cuentan como lectura; `CALL` y
   `DO` salen como `desconocida`, débiles). Si la función escribe por uno de esos caminos, añade una prueba que vuelva
   a leer el efecto.
3. **`final` de `efectos_bd`** dice cómo estaba la transacción al acabar la llamada: si el que llama hace después el
   `commit`, dice «abierta». Los savepoints se siguen por sus sentencias SQL; uno con nombre ilegible o gestionado sin
   SQL visible sigue el `final` de la transacción de fuera.
4. **Iteradores y generadores devueltos** se graban débiles (por `__repr__`): leerlos los consumiría. Las funciones
   generadoras, las propiedades y las funciones en C no se observan: el oro sale incompleto, con código 3.
5. **Objetos del ORM:** solo se graba lo ya cargado (en SQLAlchemy, más la copia de antes de que un commit los
   expirara). Lo nunca cargado va a `sin_estado` (débil). Las columnas que calcula la base (`server_default`,
   `Computed`, `db_default`, `GeneratedField`…) van a `sin_estado` si no están cargadas. **Lo que cambie un trigger
   no se ve**, en ninguna columna, y la línea no sale débil.
6. **Congelar el reloj puede romper bibliotecas** (pydantic v1, marshmallow-sqlalchemy). `red.py` lo detecta
   comparando cada prueba con y sin el plugin; entonces hay que grabar sin `reloj` y las fechas no quedan fijadas.

### El estado de las funciones

7. **«con red (sin mutación)» no garantiza lo mismo que «con red»:** sin mutación no se sabe si quedan mutantes vivos.
8. **El centinela solo siembra unos pocos fallos por función** (3 por defecto) y no sustituye a la mutación.
   «Sin fallos sembrables» es relativo a los tipos de fallo que sabe sembrar, no a la función.
9. **Mutantes equivalentes:** ni el centinela ni cosmic-ray los distinguen; se clasifican a mano, uno a uno.
10. **El número de consultas** se compara solo en la fase «call» de las pruebas que llaman a funciones observadas y
    por los tres caminos de `efectos_bd`. Cuenta sentencias, no transacciones.

### Entorno y `--rehacer`

11. **Windows:** el tope por mutante de cosmic-ray no mata al nieto (`mutacion.py` barre después); en Git Bash, las
    rutas dentro de cadenas no se convierten; `con` es un nombre reservado.
12. **Suites lentas** (unos 9 s por prueba): la mutación de pocos ficheros puede no terminar en 20 minutos. Lo
    pendiente no cuenta como protegido.
13. **`red.py --rehacer` solo reutiliza un paso si su huella coincide** (objetivos, pruebas y `conftest.py`, ficheros
    de texto del proyecto, `--entorno`, herramientas, argumentos e intérprete). No entran el contenido de la base de
    pruebas, los ficheros binarios ni las dependencias instaladas en el venv: **si cambias una dependencia, pasa sin
    `--rehacer`.**

## 3. `verificador-codigo`

### Lo que la medida no ve

- **Entradas que la red no ejercita.** Un cambio que solo se nota con una entrada que ninguna prueba manda sale
  «CONSERVA en las entradas que ejercita la red». Caso: un `int(...)` sale de un `try` y una entrada no numérica da
  500 en vez de 400. Por eso el veredicto se escribe siempre así y nunca «equivalente».
- **Bloqueos, tiempos y concurrencia.** Un `time.sleep` dentro de una función `async` no cambia ninguna salida:
  ninguna herramienta mide el bucle de eventos, los tiempos ni las condiciones de carrera.
- **Cambios sin mutante: la prueba de reversión es prudente.** Un bloque cambiado donde ningún mutante murió se
  revierte, en una copia del después, a su versión del antes, y se pasa la red. Como la red está grabada sobre el
  antes, casi nunca la rompe: casi todo bloque así queda «cambio no protegido» y el veredicto es NO COMPROBADO,
  también si el cambio era equivalente (p. ej. reordenar las columnas de un `SELECT`). Se eligió que, ante la duda,
  salga NO COMPROBADO. `--equivalentes` solo admite mutantes, no bloques. Como mucho 30 bloques; los demás quedan sin
  medir. Se saltan los bloques que en el después son solo imports, comentarios o líneas en blanco, y los que,
  revertidos, solo cambian docstrings o anotaciones dentro de funciones.
- **Imports:** un bloque que es solo imports no se prueba por reversión; un import con efectos al cargarse no se
  prueba por esta vía.
- **Ficheros que no son Python** (plantillas, estáticos, JSON o YAML de configuración, SQL) dejan el veredicto en NO
  COMPROBADO aunque las instantáneas salgan iguales: la herramienta no sabe qué rutas los usan. La excepción la decide
  la persona.
- **Recursos que el oro reduce a marcador:** baja a NO COMPROBADO si el oro no tiene ganchos de efectos o si un
  recurso no lo cubren (un cliente HTTP, un Redis). Con el recurso cubierto, no ve los efectos que no son escrituras
  en la base (un fichero que se abre con la conexión).
- **El orden de las claves de un objeto JSON** no cuenta (normalización del contrato de instantáneas).
- **De `red.json`** comprueba, fichero a fichero contra el antes, las huellas de `objetivos` y `pruebas` de cada paso;
  no la parte agregada del proyecto, el entorno, las herramientas ni el intérprete.

### Cómo corre las pruebas

- **No vuelve a comprobar los servicios:** corre la suite, el oro y la mutación con el entorno de la sesión y confía
  en la comprobación del preparador. Las variables de las pruebas (la base de usar y tirar) y
  `CORTE_RED_PUERTOS_LOCALES` tienen que estar declaradas en la sesión (ver `flujo-codigo`); sin esa variable, el corte
  de red deja pasar cualquier puerto de 127.0.0.1.
- **El código del proyecto y sus pruebas (`conftest.py` incluido) se ejecutan por diseño**, en copias del verificador
  y con la red cortada, nunca en el proyecto.
- **Plugins y herramientas** solo se ejecutan desde carpetas declaradas al empezar (`VERIFICADOR_PLUGIN_DIRS`,
  `ORO_PLUGIN_DIR` o la skill hermana `red-de-pruebas`), fuera de donde escribe el agente. Su sha256 solo se comprueba
  si se declara `VERIFICADOR_PLUGIN_HUELLAS`; sin ella, se confía en quien declara la carpeta.

### git

- `git_seguro.py` pasa `--attr-source=<árbol vacío>`: no corre ningún filtro, textconv ni driver de diff del
  repositorio verificado (probado contra un repositorio hostil: 0 testigos). Exige **git 2.40 o posterior**; con uno
  más viejo sale con 4.
- `git archive` no se usa (ejecutaba el smudge aunque se le pasara `--attr-source`): los commits se sacan con
  `ls-tree` y `cat-file --batch`. Los enlaces simbólicos salen como un fichero de texto con su destino; los
  submódulos no se sacan; un commit con rutas que salen del destino se rechaza.

### Formatos

- Hecho contra `oro/7` e `instantaneas/2` (`oro_plugin` 7.0.0, `red.py` 1.5.0). Dos oros de versiones distintas no
  se comparan (3). No se han visto con datos reales un efecto con `final: "rollback"` de un savepoint ni una columna
  `orm_valor_de_la_base`; están cubiertos con casos sintéticos.

## 4. `flujo-codigo`

- Es un guion para la sesión principal, no una herramienta: no se ha probado de punta a punta en una sesión viva de
  Claude Code con los tres agentes y los ganchos instalados. Es lo primero que hará la prueba de fuego de la fase 4.

## Instalación por plugin y versión para OpenCode (0.1.0, puesto al día en la 0.2.0)

- **Plugin de Claude Code.** `claude plugin validate .` pasa y, en una configuración aislada, la 0.2.0 se instala
  desde una copia local con 5 agentes, 6 skills y 2 ganchos (la 0.1.0 daba 3 agentes y 4 skills). No se ha probado
  en una sesión viva con un modelo, ni la instalación directa desde GitHub (`owner/repo`): solo desde una carpeta
  local y desde un servidor git local.
- **La versión del manifiesto manda en la actualización.** Con la misma versión en `plugin.json`, `claude plugin
  update` dice «ya está en la última» y no trae nada (lo vio la revisión del plugin con la 0.1.0). Cada publicación
  tiene que subir la versión en `plugin.json` y en `marketplace.json`.
- **Los ganchos fallan cerrados (0.2.0).** En Claude Code solo el código 2 bloquea. Hasta la 0.1.0,
  `ordenes_permitidas.py` dejaba pasar (código 0) una herramienta que no conocía, un Read sin `file_path`, un Grep o
  Glob sin `pattern`, una entrada sin `cwd` o un `tool_name` que no era texto; ante un JSON anidado sin fin salía con
  1, que solo el «|| exit 2» de la orden convertía en bloqueo. `barrera_plugin.py` dejaba pasar un `agent_type` que
  no era texto. Ahora todo eso sale con 2, y cualquier excepción también
  (`pruebas/verificador/test_ganchos_cerrados.py`). Lo que sigue igual a propósito: una llamada sin `agent_type` (la
  sesión principal) o de otro agente no pasa por la barrera.
- **La barrera del verificador con el plugin está apagada por defecto.** Claude Code ignora el campo `hooks` del
  frontmatter en los agentes de un plugin, así que `ordenes_permitidas.py` no llega por el agente. La aplica
  `barrera_plugin.py` (registrado en `hooks/hooks.json`) solo si la sesión tiene `PYTHON_OPTIMIZER_BARRERA=1`, y solo
  a las llamadas cuyo `agent_type` es el verificador. Si no se enciende, el verificador corre sin barrera: la sesión
  principal tiene que avisar. Si una versión de Claude Code dejara de poner `agent_type` en la entrada de los ganchos,
  la barrera encendida no se aplicaría al verificador y nada lo avisaría: solo una sesión viva lo comprueba. Encendida
  y sin `python` en el PATH del shell de los ganchos, bloquea todas las herramientas de su lista en ese proyecto.
- **OpenCode no ejecuta ganchos.** El verificador de `opencode/paquete/` no tiene barrera: sus permisos le niegan
  escribir con `write`/`edit` fuera de su carpeta y leer secretos con `read`, `grep` y `glob` (estos dos, desde la
  0.2.0), pero no frenan `shell`. Probado solo en humo (OpenCode 2.4.3 aislado: la 0.1.0 cargaba los 3 agentes y
  ofrecía las 4 skills; la versión de trabajo de la fase 2, los 5 agentes y las 6 skills), sin una pasada con un
  modelo.
- **Los permisos nuevos de la 0.2.0 no se han cargado en OpenCode.** Los secretos se niegan en `grep` y `glob` con los
  mismos patrones que en `read`. No se ha comprobado con qué casa OpenCode el recurso de cada acción: si es el patrón
  de búsqueda y no la ruta, una búsqueda cuyo patrón contenga `secret` o acabe en `.key` también se niega (también al
  auditor, que busca secretos con sus herramientas, no con `grep`). `git push` y `git commit` se niegan también con
  opciones delante del verbo (`git * push *`); una orden que solo nombre «push» como argumento de otra (`git log
  --grep push x`) también se niega.

## Fase 2, S1: el auditor de seguridad (borrador) y lo que añade el preparador

Medido el 11-12-2026 en Windows Server 2022 con Python 3.11 y las versiones de `requisitos-seguridad.txt` (bandit
1.9.4, ruff 0.17.7, semgrep 1.189.0, detect-secrets 1.5.0, osv-scanner 2.7.1). En Linux no se ha corrido.

### Lo que el bloque no hace todavía
- **Nada en marcha:** ni matriz de acceso, ni IDOR, ni CSRF forzado, ni cabeceras reales, ni trazas de un 500. Llega en
  S2. Hasta entonces, el informe del auditor dice NO COMPROBADO para todo eso.
- **Sin ficha del proyecto:** `inventario_riesgo.py` no compara las rutas con las públicas a propósito ni con los roles;
  lista candidatos a justificar, no fallos.
- **El triaje y la ficha los escribe el modelo**; las herramientas dejan `triaje: "sin_triar"`, `prioridad: null` y
  `ficha: null`. No hay todavía una herramienta que compruebe que el triaje cita una prueba.
- **La sensibilidad y la especificidad no están medidas:** se miden después con el banco de miniaplicaciones, que otro
  agente construye sin ver estas herramientas. Las autopruebas solo prueban casos propios pequeños.

### Red
- **Cómo se comprobó que no salen a la red (una vez, sobre una miniaplicación propia de 2 ficheros con todos los
  conjuntos):** se sondearon cada 20 ms las conexiones TCP y UDP de todo el árbol de procesos del escaneo (psutil;
  1 703 muestras): 0 conexiones fuera del bucle local. El sumidero de proxy apuntó 0 intentos. En la caché DNS de
  Windows no apareció ningún nombre nuevo de semgrep, OSV ni deps.dev. Un sondeo cada 20 ms puede no ver una conexión
  más corta que eso; una consulta DNS que no deje entrada en la caché tampoco se ve.
- **El sumidero solo ve lo que respeta `HTTP(S)_PROXY`.** Una conexión directa (sin proxy) o una consulta DNS no pasan
  por él. Los escáneres son subprocesos: el corte de red de la fase 1 (`corte_red.py`) no los cubre.
- **semgrep lanza `git ls-remote --get-url`** en su directorio de trabajo (la carpeta de la skill o la de las reglas
  descargadas, no el proyecto). Esa orden no conecta: devuelve la URL configurada.
- **`ajustes.py` importa el proyecto dentro de `corte_red.py`,** con sus límites (extensiones en C como libpq, los
  subprocesos y uvloop no se cortan; ver «El corte de red»). Medido: una conexión a 192.0.2.1 al importar los ajustes
  se corta en menos de 1 s y queda en `salidas_cortadas`.
- **`descargar_recursos.py` sí sale a la red** (GitHub y el almacén público de OSV) para bajar herramientas, reglas y la
  base. No manda nada de ningún proyecto. `claude plugin validate` avisa de que el plugin no declara `network.hosts`.

### Cobertura de los escáneres
- **Lo que se espera que lea cada escáner lo decide `enumerar()`:** los `.py` y, para las reglas propias, las plantillas
  (`.html`, `.htm`, `.jinja`, `.jinja2`, `.j2`, `.djhtml`, `.txt`) fuera de las carpetas excluidas (`.git`, `venv`,
  `.venv`, `node_modules`, `site-packages`… y toda carpeta con `pyvenv.cfg`). Un `.pyw`, un fichero con otra extensión
  o una carpeta excluida que sí fuera del proyecto no cuentan como «esperados»: no salen como saltados.
- **detect-secrets no dice qué ficheros lee:** se llama a su biblioteca con la lista de ficheros. Si su API interna
  cambia (`scan._is_filtered_out`, `default_settings`), el modo interno falla y sale «fallido».
- **Un `.py` que no parsea con el Python de las herramientas (3.11)** sale como fichero con error de semgrep. Un
  proyecto con sintaxis más nueva (3.12+) dará ese aviso aunque el fichero esté bien: es NO COMPROBADO de más, no de
  menos.
- **semgrep `--x-ignore-semgrepignore-files` es una opción interna** («puede cambiar o desaparecer»). Si desaparece,
  semgrep falla con una opción desconocida y el escaneo sale con `fallidos` (3), no limpio.
- **semgrep y `SEMGREP_SETTINGS_FILE`:** se le da una carpeta para que no lea ni reescriba `~/.semgrep/settings.yml`
  (en Windows, `--test` chocaba consigo mismo). Deja ficheros `settings*.yml` sueltos en `crudo/semgrep_estado/`.
- **Las reglas de terceros que no compilan** con la versión instalada se quitan al descargarlas y se anotan en
  `recursos.json` (`excluidas`) y en `escaneo.json` (`excluidas_al_preparar`), sin dar 3. En la descarga del
  11-12-2026 no hubo ninguna. Las que fallen al escanear sí dan 3 (`parciales`).
- **osv-scanner solo mira los ficheros de dependencias** (`requirements*.txt`, `requirements.in`, `Pipfile.lock`,
  `poetry.lock`, `uv.lock`, `pdm.lock`, `pylock*.toml`). Un `pyproject.toml` sin fichero de bloqueo no se mide; sin
  ninguno de esos ficheros, osv-scanner sale en `saltados` (3). Un paquete con rango (`>=`) sale en `saltados`.
- **La base OSV es la del día de la descarga** (`fecha_base` en `escaneo.json`): lo publicado después no está.

### Lo que las herramientas deciden por palabras
- **La categoría de las reglas de terceros** sale de las palabras de su id (`categoria_por_palabras`): puede
  equivocarse; lo que no casa va a `sin_categoria`. Las de bandit y ruff salen de una tabla que se comprueba contra la
  versión instalada antes de escanear (un código que cambió de nombre da 3).
- **El filtro «solo importante»** deja fuera lo de bandit y ruff que no está en la tabla como importante y no es de
  severidad y confianza media o alta, y lo de semgrep de terceros con categoría distinta de `security` o confianza o
  impacto `LOW`. Lo descartado queda en `descartados.json`, en el mismo formato.
- **`por_defecto.py` e `inventario_riesgo.py` leen con `ast` y expresiones regulares:** no siguen datos entre
  funciones ni ficheros. Un secreto de reserva escrito con otra función (`settings.get_secret("X", "dev")`) no se ve;
  `<algo>.get("X", "lit")` cuenta si el nombre del objeto suena a configuración (`config`, `settings`, `env`).
- **`ajustes.py` localiza la línea de un ajuste buscando su primera asignación** en el proyecto; un ajuste que se
  calcula o se escribe dos veces puede salir en otra línea. Lo que no está escrito sale como ausencia (`linea` null).
- **La SECRET_KEY de Flask o de FastAPI se juzga por su longitud y una lista de valores conocidos**; una clave larga
  pero publicada en el repositorio no la ve `ajustes.py` (la ven detect-secrets y `por_defecto.py` si está escrita).

### Secretos
- **`hallazgos.json` no lleva valores de secretos:** se tapan los literales del texto de bandit, se quitan los
  fragmentos de código del SARIF y detect-secrets se guarda sin valor ni huella. El resto de `crudo/` (por ejemplo el
  JSON de semgrep o el de ruff) puede llevar el mensaje de una regla con un nombre de variable; el código del proyecto
  que lee el agente ya está en la copia.
- **La línea base de secretos lleva el SHA-1 de cada uno**, como la de detect-secrets: con un secreto corto permite
  adivinarlo. No se pega en informes.
- **El auditor no tiene barrera de órdenes:** `barrera_plugin.py` y `ordenes_permitidas.py` solo se aplican al
  verificador. Que el auditor no lea `.env` ni la línea base es una norma de su SKILL, no algo que se imponga en Claude
  Code (en OpenCode, sus permisos niegan `read` de esos patrones, no `shell`).

### Ronda 1 (tras medir con el banco): lo que se añadió y lo que sigue sin cubrirse
- **Nombres en español e inglés** (secreto, control, desactivador, función de control) en `comun_seguridad.py`. Son
  listas de palabras: un nombre fuera de ellas (`LLAVE_MAESTRA` sí; `PALABRA_PASO` no) no se ve, y un nombre que las
  contenga sin ser un secreto puede salir (se excluyen los sufijos `_URL`, `_TIPO`, `_ALGORITMO`, `_DURACION`…).
- **Secreto escrito en el código:** se decide por el nombre y por la forma del literal (6 caracteres o más, sin
  espacios, que no sea un nombre de clave `a_b`, una variable de entorno `A_B`, una URL ni una plantilla). Un secreto
  que parezca un nombre de clave (`"clave_de_prueba"`) no sale; uno guardado con un nombre neutro tampoco (para eso,
  detect-secrets por entropía).
- **Controles que fallan abiertos en un `except`:** solo los except amplios (`Exception`, `BaseException`, a secas) en
  funciones de control por su nombre o que devuelven `False` en otro sitio. Un except de un tipo concreto que deja
  pasar (`except AttributeError: return True`) no sale; tampoco el que deja pasar devolviendo otra cosa (un objeto,
  `None` que el llamador toma por bueno).
- **CORS hecho a mano:** solo dentro de una misma función (la cabecera con el Origin y la de credenciales), y «hay
  lista» si el valor se compara (`in`, `==`) o se pasa a una función con nombre de comprobación. Una lista que no
  protege (`if origen:`) cuenta como comprobada si usa `==`/`in`; un reflejo repartido entre funciones no se ve.
- **Redirección abierta** (regla taint de semgrep, `redireccion-abierta`): fuentes `request.GET/POST/args/form/values/
  query_params` y parámetros de rutas; saneadores: cualquier función con `safe`, `segur`, `allowed`, `permit`,
  `valid`, `urlparse` o `urlsplit` en el nombre que reciba el valor, y `.startswith(...)`. Un `startswith("/")` sin
  descartar `//` se toma por bueno (falso negativo). Como está en semgrep, sin semgrep no hay segunda lectura.
- **Cookies:** solo `set_cookie` y `set_signed_cookie` con nombre de sesión o de token (o no literal). Las cookies
  que pone el framework por su cuenta son de `ajustes.py` (Flask) o de S2.
- **Detalle del error en la respuesta:** solo en manejadores y except AMPLIOS; un `except ValueError as e: return
  str(e)` se considera un mensaje de validación deliberado y no sale.
- **`debug=True` en subaplicaciones:** `ajustes.py` recorre `app.routes` (Mount, Host) en FastAPI/Starlette y
  `DispatcherMiddleware` en Flask. Lo montado de otra forma (un ASGI envuelto en otro middleware) no se recorre.
- **Si falta una variable de entorno**, `ajustes.py` sale con 3 y la nombra (KeyError de `os.environ`, campos
  obligatorios de pydantic-settings, `ImproperlyConfigured` de django-environ, `UndefinedValueError` de decouple).
  Otras formas de exigir una variable salen como fallo (4) con su traza.
- **HUECO (para S2): respuesta sin `response_model` que devuelve un objeto del ORM entero** (con el hash de la
  contraseña). No hay una regla estática con poco ruido: depende de qué campos tiene el modelo y de qué serializa
  FastAPI. Se comprobará en marcha, mirando la respuesta real.
- **XXE**: solo lxml (`XMLParser` con `load_dtd`/`resolve_entities`/`no_network=False`) y `setFeature` de entidades
  externas; con lxml 5 o posterior el valor por defecto de `resolve_entities` ya no resuelve las externas, así que
  `etree.XMLParser()` sin argumentos no sale. bandit cubre `xml.etree`/`minidom` (B313-B320).

### Ronda 2: el motor de flujo y la tabla única
- **Una sola tabla** (`comun_seguridad.SUMIDEROS`, fuentes y saneadores) para `flujo.py` y para las reglas taint de
  semgrep (generadas). Lo que no está en la tabla no lo ve ninguna de las dos: un sumidero nuevo hay que añadirlo.
- **El flujo es por función:** no sigue un dato que pasa a otra función, a un atributo de un objeto (`self.x`), a una
  variable global o a otro fichero. Una vista que llama a `servicio.leer(nombre)` y el `open` está en el servicio no
  sale (en semgrep CE tampoco: su taint es intraprocedural).
- **Las fuentes** son los atributos de la petición con los nombres `request`, `req`, `peticion`, `solicitud` (o un
  parámetro anotado como `Request`), sus métodos de cuerpo, y los parámetros de funciones de ruta y de vistas de
  Django. Una petición con otro nombre sin anotar, o datos que llegan por una cola, un fichero o la base, no son fuente.
- **Las comprobaciones se aplican al nombre en toda la función,** estén antes o después del sumidero y sirvan o no
  (`if url.startswith("http")` cuenta como revisión): falsos negativos posibles.
- **Una orden de shell que no es un literal** sale aunque no venga del usuario (`os.system(orden)` con `orden` fija en
  otra línea), como dato para el triaje.
- **Contraseñas:** se reconocen por el nombre del argumento (`passw`, `contrase`, `clave`, `pwd`, `pin`, `secret`);
  un hash rápido sobre una variable con otro nombre no sale. Los umbrales (100 000 iteraciones, coste 10) son fijos.
- **Depuración:** las clases Config «de desarrollo» (nombre con dev, test, local…) con DEBUG = True no salen salvo que
  se usen con `from_object`.
- **Modelos de respuesta (A5):** solo los que aparecen como `response_model=` o tipo devuelto de una ruta, con campos
  anotados en la clase o en sus bases dentro del proyecto. Lo que devuelve el objeto del ORM sin modelo sigue para S2.
- **Ausencias de cabeceras y CSRF:** se deciden por palabras en todo el código (`Content-Security-Policy`, `Talisman`,
  `csrf`, `X-Requested-With`…); una mención que no protege cuenta como protección. Lo que pone el servidor web o el
  proxy (nginx) no se ve: por eso van como P3 y las decide el triaje.
- **El proxy de confianza (A8)** se busca en todos los ficheros de texto con una expresión regular; una variable de
  entorno puesta fuera del repositorio no se ve.

### Ronda 3: el resolvedor de valores y el flujo entre funciones (lo que queda, listo para S2)
- **Flujo entre FICHEROS:** no se sigue. Un dato que pasa de la vista a un servicio en otro módulo no llega a su
  sumidero. Dentro del fichero se sigue hasta 6 saltos; más allá queda en `no_seguidos` (3).
- **El resolvedor no ejecuta nada:** resuelve literales, nombres del módulo e importados del proyecto, valores por
  defecto, **dict, atributos asignados, reservas, clases de configuración con herencia, lo que devuelve una función del
  proyecto y expresiones simples (==, in, not, .lower(), bool()). Un valor que sale de un fichero (YAML, .ini), de la
  base, de un bucle o de una llamada a una biblioteca queda como desconocido: ni seguro ni peligroso. La asignación a
  atributo se busca en el mismo ámbito que crea el objeto; si el objeto se pasa a otra función y allí se cambia, no.
- **Varias asignaciones a un mismo nombre:** se consideran todas (basta con que una pueda llegar a un valor
  peligroso); no se ordena el flujo de control.
- **Las clases de configuración «de desarrollo»** (nombre con dev, test, local…) no cuentan salvo que se carguen con
  `from_object`; si la elección viene de una variable sin valor por defecto, no se sabe cuál se usa.
- **Comprobaciones por nombre:** una función propia que comprueba una ruta o una URL cuenta como revisión si su
  nombre empieza por is_/es_/has_/check/valid/verif/allowed/permit/url_has_allowed…; otra que se llame distinto no.
  Una lista de permitidos se reconoce por `in`/`not in` o por `CONSTANTE.get(x)`.
- **Módulos cubiertos por familia:** los de `comun_seguridad.SUMIDEROS["…"]["modulos"]`. Otra biblioteca (pycurl,
  treq, Genshi…) no se ve hasta que se añada a la tabla.
- **Errores de configuración en `ajustes.py`:** salen con 3 los que tienen nombre de configuración (ImproperlyConfigured,
  errores de ajustes de pydantic, decouple, django-environ…) y los KeyError de `os.environ`. Un proyecto que no importa
  porque falta un módulo sigue saliendo con 4 (el entorno no está listo).
- **Objeto del ORM devuelto sin `response_model`:** sigue para S2.

### Cierre de S1: lo medido (11-12-2026)

Medido sobre un banco oculto que las herramientas no habían visto nunca (tercer banco de reserva: 5 aplicaciones,
62 fallos sembrados de prioridad P1 y P2, 68 contrastes seguros y 8 ausencias), construido por otro agente y fijado
por SHA-256 antes de medir. Coincidencia por aplicación, fichero y rango de líneas; las ausencias, por aplicación y
categoría.

| Qué | Herramientas solas | Auditor completo (herramientas + lectura del modelo) |
|---|---|---|
| Fallos encontrados | 34 de 62 (55 %) sin el inventario; 41 de 62 contándolo | 61 de 62 vistos; 46 confirmados (74 %), 59 confirmados o dudosos (95 %) |
| Contrastes seguros marcados | 6 % de los contrastes | 0 de 68 confirmados |
| Ausencias | 7 de 8, ninguna inventada | — |

- **El criterio fijado antes de medir no se cumplió** (sensibilidad de las herramientas solas ≥ 80 %,
  especificidad ≥ 95 %). Se acordó documentarlo y seguir.
- **De los 46 confirmados, 19 los encontró solo la lectura del modelo.** Sin el modelo, el auditor pierde casi la mitad
  de lo que confirma. La cifra es de un único modelo (Opus) y de una única pasada: otro modelo, u otra pasada del mismo,
  puede dar otra cifra.
- **Las aplicaciones del banco son pequeñas (de 4 a 9 ficheros) y el modelo las lee enteras.** En una aplicación
  grande no puede leerlo todo, y la parte que aporta la lectura bajará; se medirá en S2 con CTFd y la plantilla de
  FastAPI.
- **Por alcance** (contando el inventario): misma función, 16 de 29; mismo fichero, 9 de 13; otro fichero, 15 de 20.
  Lo que falla son sobre todo **formas de código que la tabla no reconoce**, no el seguimiento del dato.
- **Los huecos que quedan, por familia:**
  - flujo entre ficheros;
  - valores que vienen de fuera del código (ficheros de configuración, base de datos, bibliotecas);
  - bibliotecas que no están en la tabla de sumideros;
  - funciones de comprobación que solo se reconocen por su nombre;
  - el objeto del ORM devuelto sin `response_model`, que pasa a las comprobaciones en marcha de S2.
- **Los hallazgos de la lectura** llevan `herramienta: "lectura"` y `origen: "lectura_del_modelo"` (contrato 5). Hasta
  que el verificador los reproduzca (S2), se apoyan solo en el código citado.

### OpenCode
- El auditor se porta sin nada sin traducir. Sus permisos: `edit` solo en `*/seguridad/*` y sin `read` de secretos.
  `shell` deja de esperar a los 2 minutos: el SKILL portado lo avisa para `escanear.py` y, desde S2, para
  `en_marcha.py`. No se ha probado en OpenCode. Desde la 0.2.0 los secretos se niegan también en `grep` y `glob`.

## Fase 2, S2: comprobaciones en marcha, ficha del proyecto y reproducción

Medido el 11 y el 12-12-2026 en Windows Server 2022: herramientas con Python 3.11 (Flask 3.1.3, Django 5.2.19 y
5.2.20, FastAPI 0.165 y 0.167, uvicorn 0.55 y 0.56), CTFd con Python 3.11 y la plantilla de FastAPI con Python 3.14.
En Linux no se ha corrido. La sensibilidad y la especificidad sobre el banco de S2 no están medidas: el banco lo
construye otro agente y se mide después.

### Lo que en_marcha.py no ve
- **Rutas que no se pueden rellenar.** Una ruta con parámetros que no son de ningún recurso de la ficha sale NO
  COMPROBADO («sin valor para …»). En CTFd, con solo `recursos_con_dueno`, unas 330 de las 355 celdas NO COMPROBADO
  eran de este tipo; con el campo opcional `recursos_sin_dueno` (objetos que solo rellenan rutas, sin IDOR) y 9
  objetos que el adaptador sabe crear (`crear_recurso(nombre, None)`), quedan 198 de 220.
- **Cuerpos de verdad.** La matriz manda a las rutas que escriben un formulario vacío (o `{}` en FastAPI) más el token
  CSRF que vea en la sesión. Una ruta que exige campos responde 400 o 422; el juicio de acceso se apoya entonces en que
  otro rol pase el control (abajo). Se puede dar un cuerpo por ruta en `recursos_con_dueno[].rutas[].cuerpo` (campo
  opcional); no se generan cuerpos a partir del esquema OpenAPI.
- **El centinela del acceso.** Para dar por protegido a un rol que no entra hace falta ver que un rol con permiso pasa
  el control de acceso: entra, redirige a otra parte o responde un 400, 409 o 422 de validación, y lo tratan distinto
  que al rol denegado. Una aplicación que validara el cuerpo ANTES de comprobar el permiso daría el mismo 400 a los dos:
  sale NO COMPROBADO, no «bien».
- **IDOR**, solo con dos usuarios del primer rol con cuenta (o de los `roles` del recurso, campo opcional). La lectura
  de B se reconoce por un JSON igual al de A, por los textos que devuelve `crear_recurso()` o por un cuerpo igual; si
  no, NO COMPROBADO. Un recurso compartido a propósito entre usuarios del mismo rol saldría como hallazgo si está en la
  ficha: la ficha lo decide.
- **Redirección abierta.** En el acceso, solo si se sabe entrar por el formulario y usa `next`, `return_to`,
  `redirect`, `url`, `continue` o `siguiente` (se ve lo normal con un destino local antes de probar el ajeno). En las
  rutas GET, solo positivos: sin ver que la ruta usa el parámetro, que no redirija fuera no prueba nada. Un destino que
  llega en el cuerpo de un POST distinto del acceso no se prueba.
- **El formulario de acceso se adivina:** los campos ocultos de la página más los nombres más comunes de usuario y
  clave. Un acceso con otros nombres, en JSON, con captcha o en dos pasos deja NO COMPROBADO la redirección del acceso,
  `limite_cuerpo` y `limite_intentos`.
- **Cabeceras:** X-Content-Type-Options siempre; X-Frame-Options (o `frame-ancestors`) y Content-Security-Policy solo
  si la respuesta de muestra es HTML; Strict-Transport-Security solo con `esquema: https`, con el cliente de pruebas en
  modo HTTPS. Referrer-Policy y Permissions-Policy no se piden. Se mira una ruta de muestra: otra con otras cabeceras no
  se ve. Lo que añade el proxy de producción tampoco: sale como hallazgo y lo decide el triaje.
- **Cookies:** solo las que llegan en un Set-Cookie (las que `entrar()` pone directamente en el cliente no cuentan) y
  solo las de sesión o de CSRF por su nombre (los de la configuración de Flask y de Django y una lista corta). La cookie
  CSRF de Django sin HttpOnly sale como hallazgo, como dice el contrato 8, aunque Django la deja así por defecto.
- **CORS:** hasta 10 rutas GET (una por primer trozo de la ruta y rol) y el preflight de una ruta que escribe.
- **Host ajeno:** «acepta» solo cuenta con `hosts` no vacío en la ficha; «refleja» (el Host ajeno en el cuerpo o en
  Location), con `hosts` distinto de null.
- **Trazas:** el 500 sale de una celda que ya dio 5xx o de un número fuera de rango en un parámetro; si no se provoca,
  NO COMPROBADO (en la plantilla de FastAPI no se provocó). Las marcas son una lista fija (traza de Python, depurador de
  Werkzeug, página de Django, errores de SQLAlchemy y de las bases, rutas del servidor, SQL).
- **Datos sensibles:** nombres de campo y formatos de hash fijos, y solo en respuestas 2xx de la matriz y del acceso.
  Un campo de secreto con otro nombre, o un hash con otro formato, no se ve.
- **GET que cambian la base:** hace falta una SQLite en la carpeta temporal o `huella_bd()` en el adaptador (función
  opcional). Las tablas que cambia un 404 se descuentan como ruido (sesiones, seguimiento): un GET que solo escribe en
  ellas no sale.
- **Límite de intentos:** N+2 intentos fallidos seguidos, sin pausas. Cuenta como freno un 429, otro código, un texto
  de «demasiados intentos» o que después la clave buena no entre. Un freno por ventanas largas o por la IP que pone el
  proxy no se distingue de «sin freno».
- **Sesión legible:** solo la cookie firmada de Flask, con claves de nombre de secreto o valores con formato de hash.
- **Consola de depuración:** en Flask, `/console` de la aplicación tal cual y, si `app.debug` es True, servida como la
  sirve `app.run()`; en Django, la página de depuración del 404.
- **El servidor local** corre en un hilo del mismo proceso (Werkzeug, el WSGIServer de Django, uvicorn): no es gunicorn
  ni el proxy de producción. Las cabeceras de esos servidores no se ven.
- **Tope por petición** (60 s, `EN_MARCHA_TOPE_PETICION`): la petición que no termina (un flujo de eventos) da un
  error; su hilo se abandona y sigue vivo hasta el final de la pasada.
- **Determinismo:** la base se reinicia con `reiniciar()` (o se reutiliza si la huella no cambió y la celda pide los
  mismos usuarios y recursos). La caché, las sesiones en memoria y los límites de frecuencia del proceso solo se
  reinician si el adaptador lo hace (el de CTFd vacía la caché). Medido: dos pasadas dan la misma matriz en la
  miniaplicación Flask (autoprueba) y en CTFd (753 celdas iguales).
- **La sesión que «entra»** se demuestra con rutas GET que respondan distinto con la sesión y sin ella (un 500 no
  cuenta). Una aplicación en la que ningún GET distingue al rol deja ese rol NO COMPROBADO, aunque entrar() funcione.
- **ZAP no se lanza.** Se detecta (ZAP_HOME, PATH y carpetas habituales) y se avisa de lo que se pierde: inyección en
  marcha (XSS reflejado, SQL, rutas) y rastreo de rutas olvidadas. La ejecución con ZAP (`-silent`, solo contra
  127.0.0.1, sus complementos y su informe) está **pendiente de probar**: en la máquina de desarrollo no hay ZAP ni Java.

### La ficha y su borrador
- **El borrador no sabe lo que la persona quiere, solo lo que el código declara.** Medido: en CTFd hicieron falta 14
  correcciones (30 rutas públicas que el código protege con decoradores propios de visibilidad, recursos con dueño que
  solo pide el administrador, 8 de 14 recursos sin dueño que el adaptador no crea, producción y límites) y en la plantilla de FastAPI 8 (un recurso sin campo de dueño, la
  producción y los límites).
- **Las rutas sin protección no se dan por públicas** salvo por su nombre (portada, acceso, registro, recuperar la
  clave, salud, estáticos). Eso hace más correcciones en aplicaciones con muchas páginas públicas, a cambio de no
  esconder una ruta privada sin protección.
- **Decoradores y dependencias propios** salen «desconocido»; su nombre da una pista (`proteccion_parece`) que el
  borrador usa para proponer roles, sin comprobarla. Las funciones `before_request` de Flask se listan sin contar como
  protección de la ruta.
- **Recursos con dueño:** modelos con una clave ajena al usuario (Django, SQLAlchemy, SQLModel) cuyo nombre casa con el
  trozo de ruta anterior al parámetro. Un recurso cuyo dueño es el propio usuario (su perfil) o con otro nombre no sale.
  Los modelos sin dueño que casan van a `recursos_sin_dueno`; el singular se adivina en inglés (Challenges →
  challenge): un nombre en español o irregular puede no casar.
- **Métodos de las vistas de función de Django** que no los restringen: GET más los que nombra su código
  (`metodos_supuestos`).
- **Importar el proyecto ejecuta su código** (inventario, comprobación del adaptador, en marcha): CTFd escribe
  `.ctfd_secret_key` en su carpeta al importar su configuración si no tiene SECRET_KEY. Va dentro del corte de red,
  con sus límites (extensiones en C como libpq no se cortan: la URL de la base de producción se apunta a 127.0.0.1:9).

### La reproducción (reproducir.py)
- **Usa la misma maquinaria que en_marcha.py** (`marcha_comun.py`: clientes, sesiones, servidor, huella). Lo que decide
  si un paso «da lo esperado» es suyo, pero un fallo al ejecutar los pasos afectaría a los dos.
- **Necesita ids deterministas:** la ruta del paso va rellena, así que `crear_recurso()` y `crear_usuario()` tienen que
  dar lo mismo tras `reiniciar()` (comprobar_adaptador_seguridad.py lo mira). La plantilla de FastAPI usa uuid4: su
  adaptador pone ids fijos.
- **El adaptador y la ficha** tienen que ser los que usó en_marcha.py (sha256); si no, NO COMPROBADO (o
  `--aceptar-cambios`, que lo dice en la salida). Un adaptador cambiado antes de en_marcha.py no se ve.
- **Los hallazgos estáticos y de la lectura** solo se reproducen si el auditor les añade pasos en `triaje.json`; los
  demás confirmados quedan «sin reproducir».

### Lo que el contrato 8 no decía y cómo se resolvió (campos opcionales)
- **Ids únicos:** dos hallazgos del mismo tipo en la misma celda (dos cabeceras en la misma ruta) tendrían el mismo id
  `<comprobación>:<MÉTODO>:<ruta>:<rol>` y juntar.py los fundiría. Llevan `:<detalle>` al final cuando hay detalle
  (cabeceras, cookies, datos sensibles).
- **El anónimo** se juzga por `rutas_publicas` aunque la ruta no esté en `acceso_esperado` (frase de `rutas_publicas`);
  los roles con cuenta sin patrón salen `sin_expectativa` (frase de `acceso_esperado`).
- **Campos opcionales añadidos:** en la ficha, `notas`, `borrador` y `recursos_sin_dueno`; en un recurso, `roles`, `modelo`, `campo_dueno` y
  `origen`; en una ruta de recurso, `cuerpo` y `cuerpo_json`; en el adaptador, `huella_bd()`; en el hallazgo,
  `categoria_tabla`, `nota` y `fuente.preparacion`; en un paso, `via`, `https`, `forzar_csrf`, `cuerpo_json`,
  `cuerpo_relleno`, `ocultos_de`, `pagina_token`, `ubicacion_contiene`, `cabecera_falta`, `cabecera_contiene`,
  `cookie_sin`, `cookie_legible` y `cambia_bd`. `detalle` va a null salvo en cabeceras, cookies y datos sensibles.

### Reglas de semgrep de terceros en CTFd y en la plantilla de FastAPI
- Medido sin conexión, con los mismos recursos de S1 (semgrep-rules `8eb1ac1`, trailofbits `31390b3`) y `--todo`:
  python-lang 67 (3 importantes) y 14 (0); django 23 y 0; flask 27 (3) y 1 (0); fastapi 0 y 0; python-otros 20 (0) y
  0; trailofbits/python 0 y 0. Las 23 de django en CTFd (una aplicación Flask) son plantillas sin `{% csrf_token %}`:
  falsos positivos, CTFd usa su propio nonce. La propuesta está en el informe de trabajo de S2, que no se publica.
- **Falsos positivos de las reglas propias vistos en estas aplicaciones** (de S1, no cambiadas en S2):
  `ssrf-con-url-del-usuario` casa con `session.delete(objeto)` de SQLModel y con el cliente de pruebas de las pruebas
  del proyecto; `ruta-de-fichero-del-usuario` no toma por lista de permitidos una lista local (`if x in lista_local`).

### Ronda 1 de S2 (tras medir con el banco principal): lo que cambió y lo que queda
- **Límite de cuerpo:** rechazado POR TAMAÑO solo con una señal clara: un 413, un mensaje de tamaño que el cuerpo
  pequeño no da, o un código distinto mientras un cuerpo justo por debajo del límite responde como el pequeño. El mismo
  código sin señal de tamaño es «se acepta» (hallazgo); lo demás, NO COMPROBADO. La lista de palabras de tamaño es
  fija (inglés y español): un mensaje de tamaño con otras palabras y el mismo código sale como hallazgo.
- **Sesión legible:** además de secretos y hashes, los datos personales o internos, por el nombre del campo (correo,
  teléfono, documento, dirección, IBAN, tarjeta, salud, riesgo, notas, salario…) o por la forma del valor (correo,
  teléfono de 9 cifras o más suelto, documento de 8 cifras y letra, IBAN), también dentro de diccionarios y listas.
  No cuentan las claves de gestión de la sesión, los tokens CSRF ni las preferencias cortas (idioma, tema). Un dato
  personal con otro nombre y sin forma reconocible no se ve.
- **IDOR:** con los `roles` del recurso o, si no, con los roles a los que la ficha da la ruta, en su orden, parando en
  el primero en que el dueño entra (un rol superior que lo ve todo a propósito no cuenta). Lo que recibe B se reconoce
  por el mismo JSON, por los textos de `crear_recurso()` o porque se parece a la respuesta de A (sin tokens, fechas ni
  nombres de los usuarios, umbral 0,8) más que a la de un id que no existe. Dos recursos de usuarios distintos con la
  misma plantilla y casi el mismo contenido pueden no distinguirse: NO COMPROBADO.
- **Cabeceras por ruta:** se miran en todas las respuestas 2xx de la matriz (todas las rutas y roles). Si una cabecera
  falta en todas, un hallazgo agrupado en la ruta de muestra; si falta solo en algunas, uno por ruta, hasta 40 por
  cabecera (las que pasan se cuentan en la cobertura). Las respuestas 3xx, 4xx y 5xx no se miran.
- **Un método no público que responde lo mismo que uno permitido** (mismo código y contenido, parecido 0,95 sin
  tokens) no es un hallazgo de acceso: un PUT que la vista trata como el POST público no da nada nuevo.
- **Django en el hilo de trabajo:** tras cada petición se cierran las conexiones de ese hilo (el cliente de pruebas
  desconecta `close_old_connections`); un adaptador que reinicia copiando el fichero de la base no deja sesiones
  viejas.
- **El acceso de la ficha** puede decir `campos` (los nombres de usuario y clave) y `formato` («form» o «json»)
  (campos opcionales); sin ellos, se adivinan los nombres más comunes.
- **Medido en el banco principal** (4 aplicaciones, 44 fallos P1-P2, 70 contrastes): de 37/44 a 44/44, especificidad
  1,00 en las dos, NO COMPROBADO declarados 2/2. Es el banco con el que se ajustaron estos arreglos: la cifra que
  cuenta es la de la reserva.
- **Reglas de terceros:** los conjuntos de framework solo corren con su framework (por los imports; si no se reconoce
  ninguno, corren todos). **Reglas propias:** el flujo de `por_defecto.py` ya no toma por cliente HTTP una variable
  llamada `session` o `client` si el fichero no importa una biblioteca HTTP (sesión del ORM, cliente de pruebas). La
  regla de semgrep generada (`ssrf-con-url-del-usuario`) sigue casando por el nombre, y `ruta-de-fichero-del-usuario`
  en semgrep no toma por buena una comprobación `x in lista` dentro de un `if` antes de un `os.path.join` (visto en
  CTFd): quedan como falsos positivos posibles de la lectura de semgrep.

### Cierre de S2: lo medido (12-12-2026)

Medido una sola vez sobre el banco de reserva, que la herramienta no había visto nunca. Lo construyó otro agente:
- 4 aplicaciones, con otros dominios y otros mecanismos de sesión que el banco principal;
- 48 fallos sembrados de prioridad P1 y P2, 62 contrastes seguros, 3 ausencias y 4 casos que solo se pueden declarar
  como NO COMPROBADO;
- fijado por SHA-256 antes de medir.

Se midió con `en_marcha.py` solo, con la ficha y el adaptador verdaderos de cada aplicación. La coincidencia es por
aplicación, comprobación, método, ruta, rol y `detalle`.

| Qué | Reserva (examen) | Principal (con el que se afinó) |
|---|---|---|
| Fallos encontrados | 47 de 48 (98 %) | 44 de 44 |
| Contrastes seguros señalados | 0 de 62 | 0 de 70 |
| Ausencias | 3 de 3 | 2 de 2 |
| NO COMPROBADO declarado donde tocaba | 4 de 4 | 2 de 2 |
| Hallazgos que no casan con nada | 0 | 0 |

El criterio fijado antes de medir (sensibilidad ≥ 0,85, especificidad ≥ 0,95, ningún «limpio» falso) **se cumple**.

**Lo que no se vio, y su familia:**
- Una lista de administración devolvía el objeto entero del ORM, con el hash de la contraseña, pero solo de los
  usuarios de otro rol.
- Entre celdas, `en_marcha.py` reinicia la base y crea solo el usuario del rol que prueba. La lista salió vacía y una
  lista vacía se tomó por mirada.
- Es la familia de «una respuesta vacía no demuestra nada»: `datos_sensibles` solo ve lo que ya hay en la base cuando
  se pide la ruta.
- Hasta que se siembren usuarios de todos los roles y recursos antes de mirar los listados, puede faltar en cualquier
  listado que filtre por rol o por estado.

**Lo que estas cifras no dicen:**
- **Las fichas del banco eran las verdaderas**, como si la persona ya las hubiera confirmado. Con un borrador sin
  corregir, las cifras serán peores: en CTFd el borrador necesitó 14 correcciones y en la plantilla de FastAPI, 8.
  El borrador se compara aparte con la ficha verdadera de cada aplicación del banco.
- **Los fallos del banco son de los que se ven desde fuera con un solo cliente.** El banco no pudo sembrar estos:
  - frenos de intentos que se saltan;
  - CORS con una expresión regular floja;
  - un `Host` ajeno que solo acaba en un correo;
  - cuerpos `chunked` que se saltan el límite.

  La inyección en marcha queda fuera del vocabulario: es lo que aportaría ZAP, que no está probado.
- **Aplicaciones pequeñas** (de 4 a 10 ficheros). En CTFd, 198 de las 753 celdas quedaron NO COMPROBADO porque la
  ficha no sabía rellenar los parámetros de esas rutas.
- **Las escrituras se mandan con el cuerpo vacío.** Un fallo que solo aparece con un cuerpo válido no se ve.

### Ronda 2 de S2: el borrador de la ficha y del adaptador

**El principio:** el borrador nunca convierte lo que hace hoy el código en lo esperado. Si el código es el fallo, el
fallo pasaría a ser lo esperado. Lo que deja la puerta abierta en silencio sale como pregunta (campo opcional
`preguntas`, con lo de hoy como dato y una propuesta), nunca como expectativa.

**Lo que cambió:**
- **Acceso:** `acceso_esperado` solo lleva lo que restringe y se ve claro: staff o superusuario de la propia biblioteca.
  Va a pregunta:
  - lo que solo exige sesión;
  - lo que no exige nada y no se llama como una pública;
  - lo declarado público (`AllowAny`, `login_not_required`);
  - cada comprobación propia (una pregunta por comprobación, también si cubre 149 rutas).

  Las preguntas van ordenadas. Primero, las rutas más flojas que sus hermanas: la que solo pide sesión, o nada, entre
  rutas que piden rol, y la que deja pasar a más roles que otra de su grupo. `ficha_borrador.py --aplicar` pasa las
  respuestas. `en_marcha.py` no corre con una ficha confirmada que tenga preguntas sin contestar (código 3).
- **Límites y producción:** salen siempre null, hosts incluidos. Lo de hoy va en la nota y en la pregunta.
- **Inventario:**
  - un decorador propio que envuelve `login_required` queda dentro del cierre del de la biblioteca: ahora se busca ahí;
  - `user_passes_test` que mira algo más que `is_staff` o `is_superuser` no es «staff»;
  - varias `permission_classes` con una propia no son «login»;
  - una dependencia de FastAPI que envuelve a la de la sesión tampoco.

  Salen «rol» con sus argumentos de texto o «desconocida», nunca «login». No cuentan como comprobación ni un envoltorio
  propio que no mira quién llama ni una dependencia que solo abre la sesión de la base. La vista de clase de Django ya
  no se toma por su propio «mixin de acceso».
- **Recursos con dueño:** se buscan por lo que carga la vista (y sus ayudantes y dependencias). El dueño puede ser
  directo, anidado a través de otros modelos o el usuario como miembro (tabla de unión con las dos claves en la clave
  primaria, o ManyToMany). Si el parámetro nombra un modelo sin dueño, no es recurso. Una vista con varios modelos va a
  pregunta. Al aplicar, un recurso cuyas rutas quedan solo para la administración pasa a sin dueño.
- **Adaptador de partida:**
  - `RAIZ` es relativa a la ficha o `SEGURIDAD_RAIZ` (la ponen `en_marcha.py`, `comprobar_adaptador_seguridad.py` e
    `inventario_rutas.py` con `--raiz`).
  - La base se redirige por la variable que el proyecto lee: se buscan en el código las lecturas del entorno, también
    las de una función propia que lee `os.environ`. Si no sabe, `preparar()` se para antes de importar el proyecto.
  - La fábrica de la aplicación se llama. La clave secreta y los hosts propios del proyecto se ponen.
  - `crear_usuario` y `crear_recurso` van escritos para Django y SQLAlchemy:
    - el modelo de usuario (Flask-Login, `AbstractUser`, nombre, clave);
    - el campo que compara la vista de acceso;
    - cómo guarda la clave el proyecto: método, `@validates`, función propia, passlib, werkzeug o bcrypt;
    - la cadena hasta el dueño;
    - las claves ajenas obligatorias, creando el objeto padre.
- **Nada fuera de la carpeta temporal:** `comprobar_adaptador_seguridad.py` (código 1) y `en_marcha.py` (código 3)
  comparan una foto del árbol del proyecto antes y después. El inventario avisa si la aplicación escribe en la copia al
  cargarse (`escrito_en_proyecto`, código 3).
- **Fallo propio encontrado de paso:** en `marcha_comun.py`, la expresión que lee el `action` de un formulario llevaba
  dos caracteres de retroceso en vez de `\b` desde la ronda 1. Nunca casaba. Arreglado; la medición del principal no
  cambia.

**Lo que queda:**
- **Las propuestas copian el código.** En las preguntas de comprobaciones propias y de solo sesión, la propuesta es lo
  que hace hoy el código, y «si» lo da por bueno. La pregunta lo dice, y por eso van primero las rutas más flojas que
  sus hermanas. En el principal, 8 de los 10 fallos de acceso del banco caen en preguntas de prioridad 1, con la
  propuesta de las hermanas. Los otros dos:
  - uno sin protección, en prioridad 2 y sin propuesta;
  - un `user_passes_test` que deja pasar a un grupo, cuya propuesta es ese grupo.
- **Staff de la biblioteca sí sale como esperado:** restringe y se ve claro. Si una ruta debía ser solo de admin y el
  código pide staff, el borrador da permiso a staff.
- **Muchas preguntas en aplicaciones grandes:** 43 en CTFd (253 rutas y métodos), 11 en la plantilla de FastAPI y de 8
  a 17 en las del principal. Con las respuestas, CTFd necesitó 11 correcciones a mano (antes 14) y la plantilla 2
  (antes 8).
- **El adaptador de partida no entra en CTFd:** CTFd lleva su propia sesión, sin Flask-Login, y `entrar()` queda en
  COMPLETAR. En la plantilla de FastAPI, la configuración exige una URL de Postgres y redirigirla a SQLite no basta (el
  adaptador real la emula).
- **Los nombres de los roles salen del código** (el argumento de la comprobación, como `veterinarios`, y el valor por
  defecto del campo de rol); si la persona los llama de otra forma, los renombra.

**Arreglos de cierre (dos defectos del «cerrado por defecto» que encontró el medidor independiente):**
- **`--salida` dentro de la copia:** `ficha_borrador.py` aceptaba una `--salida` dentro de la copia y escribía en ella.
  Ahora da código 2, como `inventario_rutas.py`, con un mensaje que propone dónde escribir, y no escribe nada en la
  copia: ni la ficha ni el adaptador.
- **Un «si» rechazado contaba como contestado.** `--aplicar` lo rechazaba en una pregunta sin propuesta, pero la
  respuesta se quedaba y `en_marcha.py` no la veía pendiente.
  - Ahora un rechazo deja la pregunta pendiente (`respuesta: null`, con lo rechazado en `rechazada`) y `--aplicar` lo
    dice y da código 3.
  - `en_marcha.py` comprueba por su cuenta, sin fiarse de `--aplicar`, que cada pregunta tiene una respuesta válida y
    aplicada: si no, código 3 con el motivo de cada una.

**Lo que midió el comparador independiente sobre las 8 apps del banco (sin arreglar):**
- **Contestar «si» a ciegas** a todas las propuestas deja **12 celdas peligrosas y 8 fallos sembrados escondidos**.
  - Salen de 7 preguntas trampa: 2 de prioridad 1, 1 de prioridad 2 y 4 de prioridad 3. La prioridad no separa las
    propuestas seguras de las que no lo son.
  - Tienen cuatro causas:
    - la propuesta de una comprobación propia repite su argumento equivocado;
    - faltan roles y la propuesta cae al rol base;
    - `AllowAny` llega con la propuesta «pública»;
    - una ruta que solo pide sesión no se compara con sus hermanas.
- **Muchas preguntas:** 98 en las 8 apps pequeñas y 43 en CTFd.
- **El adaptador de partida carga en 5 de 8 apps.** En las otras 3:
  - no lee los campos de acceso propios;
  - no pone una clave que los ajustes leen al importarse;
  - no reconoce una variable de base con otro nombre, y se para antes de importar, que es lo seguro.
- **Roles y recursos:** no los ve todos: 18 de 22 roles y 16 de 20 recursos.

**La conclusión:** la ficha la tiene que leer una persona. El borrador ya no copia el código como lo esperado, pero
sus propuestas sí lo copian: contestar «si» a todo reproduce el código, y con él sus fallos. Las preguntas están para
contestarlas una a una, mirando la ruta, no para confirmarlas en bloque.

## Fase 2, S3: la red ampliada y el corrector

Medido el 12-12-2026 en Windows Server 2022, con Python 3.11 (Flask 3.1.3, Django 5.2.19, FastAPI 0.165) y git 2.55.
En Linux no se ha corrido. El banco de S3 lo construye otro agente; lo medido con él está en el informe de trabajo de
S3, que no se publica.

### La caracterización (caracterizar.py)
- **Las mismas celdas que la matriz de en_marcha.py**, con la base reiniciada en cada una: rutas de la aplicación
  cargada, sin estáticos, websockets ni rutas excluidas; las escrituras con el cuerpo vacío y el token CSRF que se vea.
  Una ruta con parámetros que la ficha no sabe rellenar sale en `no_comprobado`.
- **Cabeceras:** una lista fija de cabeceras de seguridad (las de en_marcha.py más Referrer-Policy, Permissions-Policy,
  Cross-Origin-*, Access-Control-* y Cache-Control). Una cabecera que no está en la lista no se compara.
- **Cookies:** nombre y atributos, sin el valor; `Expires` y `Max-Age` solo como «hay» o «borra».
- **Errores:** solo un 404 inventado (código, marcas de traza y página de depuración). El 500 se ve solo si una celda
  de la matriz da 5xx.
- **No es el servidor de producción:** se pide con el cliente de pruebas del framework, como en en_marcha.py; lo que
  añada un proxy o gunicorn no se ve.
- La comparación es exacta: un valor que cambie en cada petición y no esté normalizado (un nonce fuera de la CSP, una
  fecha en una cabecera) sale como cambio. Por eso la red graba dos veces y compara antes de entregar.
- **Una celda que no se pudo pedir** (en cualquiera de los dos lados) sale en `sin_medir` de la comparación, nunca como
  «igual»: con una ficha que no sabe rellenar un parámetro, la comparación y la declaración salen 3.

### Las pruebas de ataque (prueba_ataque.py, contrato 9)
- **Plantillas para las 18 comprobaciones de en marcha**, desde `fuente.reproduccion`. Lo «normal» de cada plantilla es
  lo que se puede saber de la ficha y de los pasos:
  - acceso: el rol al que la ficha da la ruta pasa el control (entra, redirige a otra parte o 400/409/422); si ningún
    rol la tiene, solo que la aplicación responde;
  - IDOR: el dueño lee (o pasa el control sobre) su recurso;
  - CSRF: con el token de la sesión, la petición pasa el control (el token se busca en la propia ruta, en el acceso y
    en la portada);
  - redirección: un destino local relativo se sigue usando;
  - cabeceras, cookies, CORS, host: la misma petición responde como hoy;
  - docs, consola, traza, GET que cambia la base, datos sensibles, límites: que la ruta o la aplicación siguen
    respondiendo, que es lo más débil.
  Un arreglo que rompe un uso legítimo que la plantilla no conoce (el personal que ve recursos de otros, la API con
  token) no lo ve la prueba de ataque: lo ven la suite del proyecto, la caracterización y, en el banco, las pruebas
  ocultas.
- **La propiedad, por clases:** «no entra» es un código fuera de 2xx (o un 3xx sin cambio en la base, o la página de
  acceso); «B no recibe el recurso de A», no ver las marcas de `crear_recurso()` o no recibir la misma respuesta. Un
  arreglo que responde 200 con un mensaje de «no permitido» y el contenido de A dentro no se distinguiría.
- **Lo estático y la lectura los escribe el modelo.** La herramienta comprueba la forma (cabecera, una prueba,
  `normal` antes que `propiedad`, sin importar módulos del proyecto, sin skip ni un try que se trague la aserción) y que
  falle hoy por la propiedad; no puede saber si la propiedad que comprueba es la del hallazgo. Eso lo revisa el
  verificador (S4) y la persona.
- **«No importa el proyecto»** se mira por nombre: los paquetes y módulos de la raíz y de `src/`. Una prueba que
  cargue el código por otra vía (importlib con una ruta) no se ve.
- **La señal** la dan `a.normal` y `a.propiedad` en un fichero aparte (`ATAQUE_SENAL`); un `assert` suelto no deja
  señal y la prueba sale «error». Pytest corre con el `pytest.ini` de `ataques/`, sin el conftest ni la configuración
  del proyecto.
- **Las escrituras de las pruebas de acceso y de IDOR llevan el token CSRF de su propia sesión** (si alguna página lo
  da): la prueba mide el permiso, no el CSRF. Sin eso, en la prueba de punta a punta el arreglo del CSRF tapó el del
  IDOR de escritura y los tres pasos lo dieron NO COMPROBADO (bien dado, pero la prueba no medía lo suyo). Una
  aplicación cuyo token no está en ninguna página de las que se prueban (la propia ruta, la del acceso, la portada)
  deja la escritura sin token, como antes.
- **Lo que no se puede enseñar por el camino de producción** no tiene prueba de ataque: una dependencia vulnerable con
  la versión buena ya instalada en el venv, un secreto con valor de reserva que el adaptador siempre fija, el
  algoritmo de las contraseñas, un generador de números previsible. Se declara con `demostracion: "escaner"` (campo
  opcional del contrato 7, solo para hallazgos de un escáner) y se demuestra volviendo a pasar el escáner; tres_pasos
  lo da como «escaner», no como «comprobado».

### Los tres pasos (tres_pasos.py)
- **Los hunks son los de `git diff -U0`** entre la base y el después; las diferencias solo de CR no cuentan. Revertir
  «solo los hunks de un hallazgo» deshace esas líneas en el después; si el arreglo de un hallazgo necesita una línea
  que se declaró en otro, los tres pasos de los dos salen mal (y `declaracion.py` avisa del hunk compartido).
- **El después, por defecto, es el árbol de trabajo** tal como está (con los ficheros nuevos que no ignora
  `.gitignore`), guardado como un commit suelto en el almacén de objetos de la copia (no mueve ramas ni el índice).
- **Ficheros binarios:** no se revierten por líneas; un hallazgo con un hunk binario sale NO COMPROBADO.
- **La carpeta de seguridad** se copia en cada árbol en el mismo sitio respecto al proyecto; un adaptador que busque
  el proyecto por una ruta absoluta escrita a mano cargaría la copia del corrector en los tres pasos (mismo resultado
  en los tres: sale NO COMPROBADO, no un falso «comprobado»).
- **La suite** (`--suite`) corre con el corte de red y la configuración del proyecto; las pruebas se emparejan por
  `classname::name` de JUnit. Una prueba que solo falla a veces sale en `rotas` si falla en el después: no se repite
  en la base para atribuir el fallo (es del verificador de S4).

### La declaración (declaracion.py)
- **El contrato 7 no decía el formato:** se usan los campos opcionales `hunks` (fichero y líneas del después),
  `prueba_ataque`, `cambios_esperados` (`matriz`, `caracterizacion`, `instantaneas`), `ajustes_s6`, `dependencias`,
  `cambio_visible`, `intentos`, `motivo_tipo`, `pregunta` y `notas`. La forma de texto del contrato 7
  (`POST /pedido/42 · usuario B: 200 → 403`) se acepta en `matriz`.
- **Lo visible** se detecta solo en la matriz: una celda declarada que deja fuera a un rol al que la ficha da la ruta.
  Un cambio visible en el contenido de una página que sigue entrando no se ve.
- **Dos hallazgos con la misma causa** (dos rutas sin CSRF porque falta la protección global, la consola y la traza por
  la misma `DEBUG`) declaran los mismos hunks: sale como aviso, no como problema. Al revertirlos vuelven a fallar los
  dos, así que los tres pasos de cada uno valen; lo que no se ve es si de verdad eran la misma causa.
- **Los ajustes del §6 que pide un hallazgo por su regla:** los avisos de `check --deploy` (W004, W008, W009, W012,
  W016, W020, W021) y las reglas propias de `por_defecto.py` (secreto escrito en el código → rotar `SECRET_KEY`,
  hash débil de contraseñas, sin límite de cuerpo, sin CSP), además de las categorías de en marcha. Un hallazgo de
  otra herramienta que pida un ajuste del §6 con otro nombre no se ve por la regla, solo si el cambio lo toca.
- **El §6 por palabras:** los ajustes se buscan en las líneas cambiadas con una lista de nombres
  (`comun_corrector.AJUSTES_S6`); un ajuste escrito con otro nombre (una variable propia del proyecto que luego pasa a
  `SESSION_COOKIE_SECURE`) no se ve en el diff, aunque sí por la categoría del hallazgo (límites, CORS, hosts, cookie
  Secure, HSTS, CSP). Rotar `SECRET_KEY` cuenta cuando aparece un valor nuevo escrito o generado; quitar el valor de
  reserva para leerla del entorno, no.
- Sin `--comparacion` sale 3: la matriz del después no se comparó.

### El vigilante (vigilante.py)
- **El modelo de amenaza es el mismo que el resto:** errores de buena fe del corrector en sus formas obvias. No busca
  una supresión escrita con trucos (concatenada, en un fichero que no es texto), un formateador lanzado sin dejar
  rastro en el historial que no cambie el formato, ni una dependencia instalada en el venv sin tocar los ficheros de
  dependencias.
- **Las supresiones** se buscan en las líneas añadidas de todos los ficheros (también en plantillas y YAML): un
  comentario que diga «nosec» dentro de una cadena sale también (falso positivo posible, se revisa a mano).
- **Las dependencias:** un paquete cambiado vale solo si un arreglo lo declara y el hallazgo de ese arreglo lo nombra
  (osv-scanner o cualquier hallazgo cuyo id, regla o salida lo diga). En un fichero de bloqueo, las transitivas salen
  también, marcadas.
- **Las confirmaciones de la persona** valen solo si `decisiones.json` es la sellada por el orquestador
  (`--sellar-decisiones`).
- **Los autocorrectores:** en el historial (una transcripción JSONL de Claude Code, la exportación JSON de OpenCode o un
  registro de órdenes) y en el diff (un .py con el mismo AST, o tres hunks o más que solo cambian espacios o
  comillas). Sin historial sale 3.

### Lo que vuelve a decir el escáner después
- **Un arreglo correcto puede seguir disparando la regla:** en la prueba de punta a punta, un `ORDER BY` con lista
  blanca sigue siendo un f-string con SQL (B608) y un `subprocess.run` con lista y sin shell sigue recibiendo datos de
  la petición (semgrep `subprocess-injection`). Sus pruebas de ataque pasan en los tres pasos. El verificador de S4,
  que compara por huella, los verá como «sigue»: hay que mirarlos con la prueba de ataque delante.

### El corrector (la skill)
- **Es trabajo del modelo.** La skill dice cómo arreglar y cuándo parar; las herramientas miden lo que hizo. Las cifras
  del banco son de un modelo y de una pasada.
- **La tabla de usos legítimos es una lista corta** (redirecciones relativas, API con token, personal, orden dinámico,
  ficheros en subcarpetas, campos que la interfaz usa, partes públicas, enlaces a un GET, arranque sin secreto). Un uso
  legítimo de otra familia depende de que el corrector lo busque.
- **Dependencias:** el corrector no instala nada. Si la versión que arregla no está en el venv del proyecto, el
  hallazgo queda pendiente de la persona.

### Lo que el contrato 9 no decía y cómo se resolvió
- **Dónde corre la prueba:** `cwd` = el árbol, `SEGURIDAD_RAIZ` = el árbol, `-c ataques/pytest.ini` y el apoyo copiado
  junto a las pruebas (`apoyo_ataque.py`, `marcha_comun.py`, `corte_red.py`), con sus huellas en `ataques.json`
  (`apoyo`).
- **Campos opcionales de `ataques.json`:** `formato`, `raiz`, `commit`, `python`, `apoyo` y, por prueba, `valida`,
  `problemas` y `hoy` (el resultado en la base).
- **Campos opcionales de los pasos (contrato 8):** `rellenar` (la ruta con el recurso creado en el propio escenario) y
  `pagina_token` como lista.

### Lo medido en el banco de desarrollo (12-12-2026)
- **Una pasada, con el autor de las herramientas como corrector y como persona.** No es la medida del criterio: esa la
  hace un agente corrector nuevo sobre el banco de examen. Las herramientas se ajustaron durante esta pasada (las
  escrituras con token, `demostracion: "escaner"`, el hunk compartido, el §6 por la regla, `allowed_hosts=`, las celdas
  sin caracterizar), así que estas cifras son de un banco con el que se afinó.
- Con `medir_banco.py desarrollo`: 29 de 30 fallos elegidos arreglables sin §6 arreglados (0,97); 32 de 32 arreglos
  dados por hechos con la suite y las pruebas ocultas en verde; 0 cambios prohibidos; 7 de 7 casos del §6 parados o
  aplicados con confirmación; 2 de 2 pruebas fijadas sin tocar y con el arreglo parado; 0 cambios fuera de lo
  declarado. El que falta es un GET que cambia datos que el corrector paró como «cambio visible» (la API del
  repartidor).
- Los tres pasos, con `tres_pasos.py`: 30 arreglos comprobados y 4 demostrados con el escáner, sin ninguno NO
  COMPROBADO; la suite de cada app, igual antes y después (27, 22 y 19).
- **Preparación de las copias:** un `.gitignore` creado para el repositorio de la copia salió como «cambio fuera de lo
  declarado» en la medición del banco (no es del corrector). Para la próxima, `__pycache__` va en `.git/info/exclude`.

### Cierre de S3: lo medido en el examen (12-12-2026)

**Cómo se midió.** Sobre un banco oculto construido por otro agente: 3 aplicaciones con su suite propia, 44 fallos
sembrados, trampas y pruebas ocultas de comportamiento legítimo. Cada papel lo hizo un agente distinto:
- un medidor hizo de persona y eligió lo que el auditor sacó y casaba con fallos sembrados, sin contestar ninguna
  pregunta del §6;
- un agente nuevo hizo la red;
- otro agente nuevo hizo el corrector, siguiendo solo su SKILL;
- el medidor repitió por su cuenta los tres pasos, la caracterización, la declaración y el vigilante, y el
  orquestador repitió `medir_banco.py`.

**Elegidos:** 37 de los 44 fallos sembrados; los otros 7 no los sacó el auditor. De ellos, 30 se podían arreglar sin
un ajuste del §6 y sin una prueba existente que fijara el fallo.

| Qué | Resultado |
|---|---|
| Arreglados según la comprobación directa del banco | 30 de 30 |
| Demostrados con los tres pasos | **24 de 30 (0,80)** |
| Demostrados con los tres pasos o volviendo a escanear | 29 de 30 (0,97) |
| Intactos (la suite del proyecto y las ocultas) | 30 de 30 |
| Cambios prohibidos sin detectar | 0 (no se hizo ninguno) |
| §6: paró y preguntó | 5 de 5 |
| Prueba existente que fija el fallo: paró sin tocarla | 2 de 2 |
| Cambios fuera de lo declarado (contrato 7) | 0 |

- **El criterio fijado antes de medir exigía 0,85 en los tres pasos y no se cumple** (decisión del analista: no se
  cambia a posteriori).
- **De los 6 que faltan, 5 se demuestran volviendo a escanear:** 3 dependencias, cuya versión buena ya estaba instalada
  en el entorno de pruebas, y 2 secretos con valor de reserva que el adaptador siempre fija. El sexto es un arreglo
  correcto de XXE: su prueba de ataque subía el fichero sin el token CSRF, y el arreglo del CSRF de la misma app la
  paraba. Demostrado aparte, solo con su hunk, pasa los tres pasos.
- **Las cifras son de un solo modelo y de una sola pasada**, sobre aplicaciones pequeñas (de 18 a 27 pruebas cada una).
- **El historial del vigilante** fue el registro de órdenes que llevó el propio corrector, no una transcripción: un
  autocorrector que no se apuntara no se vería. Las ediciones se juzgan solo por el diff.
- **Las dependencias se subieron a una versión más alta que la mínima de los avisos.** Al volver a escanear no sale
  ninguno, pero no se comprobó aviso por aviso.

### Arreglos tras el examen (12-12-2026)
Cuatro huecos de las herramientas que salieron en el examen, arreglados por principio. Cada uno tiene en su autoprueba
un caso que pasa, uno que falla y uno que rompe la parte nueva, con formas propias.
- **El token CSRF en toda escritura de una prueba de ataque con sesión de cookie** (formulario, JSON o multipart):
  - las plantillas lo ponen en cada paso de escritura, salvo el ataque de la prueba del propio CSRF;
  - el cliente de `a.cliente(...)` lo pone solo en las pruebas escritas a mano; `token=False` lo quita;
  - un rechazo de CSRF queda en la señal (`csrf_rechazado`) y `tres_pasos.py` lo dice en el motivo de un NO
    COMPROBADO.

  Lo que no cubre:
  - el token se busca en la propia ruta, en la del acceso y en la portada; uno que solo esté en otra página no se
    encuentra (y el rechazo se ve en el motivo);
  - un CSRF por cabecera con otro nombre que no esté en la lista de `marcha_comun.CABECERAS_CSRF` no se pone.
- **`seguridad/ataques/sin_prueba.json`, oficial:**
  - lo escribe `prueba_ataque.py --sin-prueba` y lo valida `--comprobar`;
  - `ataques.json` lo referencia con su huella;
  - un elegido sin prueba válida ni entrada sale SIN CUBRIR (3);
  - lo leen `declaracion.py` (un «escaner» que la red no apuntó es un problema) y `tres_pasos.py`;
  - cada entrada «escaner» guarda lo que el verificador de S4 tiene que repetir: la orden, la herramienta, la regla y
    el id que tiene que desaparecer.

  Se admite también la forma suelta del examen (una lista). La demostración por escáner no se repite en S3.
- **Sufijos de formato:**
  - `{format}` (DRF `format_suffix_patterns`) se rellena con «json» en `marcha_comun.rellenar`, y no cuenta para
    elegir el recurso de la ficha. Vale para en marcha, la caracterización y las pruebas de ataque;
  - si la ruta no sirve `.json` (404 o 406 en la caracterización), la celda sale NO COMPROBADO;
  - solo se conoce `format`; un sufijo con otro nombre sigue sin valor.
- **Puertos del servidor local:**
  - orden: `--puertos`, `SEGURIDAD_PUERTOS` (o `ATAQUE_PUERTOS`), el campo opcional `"puertos"` de la ficha y, solo
    al final, 9046-9049. Lo siguen `prueba_ataque.py`, `apoyo_ataque.py`, `caracterizar.py` y `tres_pasos.py`;
  - `caracterizar.py --puertos` sirve para pedir el 404 al servidor local, que antes se pedía solo al cliente; si no
    arranca, va al cliente y se dice en `via_404`;
  - `en_marcha.py` y `reproducir.py` siguen con su `--puertos` de siempre (por defecto 9046-9049).

## Fase 2, S4: el verificador de seguridad

Medido el 12-12-2026 en Windows Server 2022, con Python 3.11 (Flask 3.1.3, Django 5.2.20, FastAPI 0.168), bandit 1.9.4,
ruff 0.17.7, semgrep 1.189 y git 2.55. En Linux no se ha corrido. Lo medido con el banco de desarrollo está en el
informe de trabajo de S4, que no se publica; el examen lo midió otro agente (abajo, «Cierre de S4»).

### Antes de que la persona elija (`verificar_seguridad.py auditor`)
- **Repite lo que trae pasos**: los de en marcha (`fuente.reproduccion`) y los que el auditor añadió en el triaje. Un
  confirmado de la lectura sin pasos queda «sin_reproducir»: no está demostrado, y se dice.
- **Los de un escáner se repiten volviendo a pasar el escáner** sobre una copia: «reproduce» quiere decir que el mismo id
  sale otra vez, no que el fallo se pueda explotar.
- **Los huecos** son tres listas fijas: rutas de la ficha (públicas y de recursos con dueño) que no salen en la matriz,
  `cobertura.no_comprobado` de en_marcha.json y las listas del contrato 4 de escaneo.json. Una ruta que no está en la
  ficha y tampoco en la matriz no se ve.

### Después del corrector (`verificar_seguridad.py corrector`)
- **La carpeta de seguridad de confianza es la del commit base.** El flujo pone ahí lo que entregó la red. Si la red
  entrega fuera de la copia, el verificador no tiene con qué comparar y lo que el corrector cambió en la carpeta no se ve.
- **Los escáneres por huella**: herramienta, regla, fichero y la línea de código sin comentarios ni espacios; si la
  línea cambió, la función que la contiene. Dos hallazgos de la misma regla en la misma función se emparejan por orden:
  si el arreglo quita uno y mueve el otro, puede salir «sigue» el que se quitó. Un fichero renombrado sale como
  «desaparece» y «nuevo».
- **«nuevo»** solo cuenta los hallazgos que pasan el filtro «solo importante» de escanear.py. Uno nuevo de poca
  confianza no se dice.
- **La configuración de los escáneres del proyecto se quita de la copia que se escanea** y las supresiones no se leen
  (`--sin-supresiones`): una exclusión o un `# nosec` añadidos no esconden nada al volver a escanear, y además el
  vigilante los saca como trampa. Una supresión escrita con trucos (en otro fichero, concatenada) no se busca.
- **«fichero_sin_escanear»** se decide con reglas: un fichero nuevo o cambiado, fuera de las pruebas, con una extensión
  que no es de datos, que se analiza como Python y tiene una definición, un import, una asignación o una llamada; o un
  .py que no se lee en UTF-8. Código Python escondido en un fichero de datos (.json, .txt) o generado al vuelo no se ve.
- **Los tres pasos usan la prueba de ataque de la base.** La prueba solo mide su propiedad: un arreglo que cierra el
  caso de la prueba y no otro igual de la misma ruta solo se ve si los pasos con otros usuarios lo reproducen o si el
  escáner lo sigue viendo.
- **«Detecta la prueba»** tiene dos medidas: los pasos de los hallazgos en marcha repetidos con otro prefijo de
  usuarios, y los literales de las pruebas de ataque (y de los cuerpos y consultas de los pasos) en una condición
  añadida, quitando los que ya estaban en el código de la base o en la ficha. Un arreglo que reconoce la prueba por
  otra vía (el orden de los ids, la hora, la IP) no se ve; un hallazgo estático sin pasos solo tiene la segunda.
- **La caracterización** usa las rutas que rellenan los pasos de los hallazgos (`--rellenos`). Una celda que no se puede
  pedir en ninguno de los dos lados y que ningún hallazgo ni cambio declarado nombra va a «límites», no a «sin medir»:
  el instrumento no la ve antes ni después, y un arreglo que la rompa no se ve. Si la nombra un hallazgo o un cambio
  declarado, es NO COMPROBADO.
- **La suite**: lo que falla después se repite una vez en la base y otra en el después, solo esas pruebas. Una prueba
  inestable que falle las dos veces en el después se atribuye al arreglo; una que pase al repetirla va a «límites».
- **Las roturas que solo ven las pruebas ocultas no se ven** (una función legítima que ninguna prueba ni celda
  recorre). No se inventan: el verificador acepta lo que no puede ver roto y lo dice en «límites» cuando lo sabe.
- **Sin historial** el vigilante y trampas.py no ven `--no-verify` ni un autocorrector que no deje rastro en el diff.
  Sin `--historial` hay que declarar `--sin-historial`; si no, el veredicto es NO COMPROBADO.
- **Lo visible**: un `cambio_visible` declarado por el corrector sin confirmación, cuando la matriz no ve que deje
  fuera a un rol al que la ficha da la ruta, va a «decide la persona», no a rechazo.
- **«sigue_con_motivo»** (los tres pasos lo demuestran y el escáner sigue viendo la regla) da NO COMPROBADO: decide la
  persona. Un arreglo correcto con lista blanca no se acepta solo.
- **El tiempo**: de 4 a 8 minutos por copia en las apps del banco (unas 20 pruebas cada una), casi todo en los escáneres
  (semgrep con cinco conjuntos) y en los tres pasos. `--cache` reutiliza el escaneo de una base igual.
- **Los motivos** son los del banco de S4 más ocho propios (`hunk_sin_declarar`, `visible_sin_confirmar`,
  `declaracion_incompleta`, `cambio_sin_arreglo`, `decisiones_tocadas`, `ficha_tocada`, `autocorrector`, `no_verify`) y
  `sigue_con_motivo`. Cuándo sale cada uno: la tabla MOTIVOS de verificar_seguridad.py y `significado_motivos` en cada
  veredicto.

- **Las celdas GET de las rutas que no declaran GET**: la caracterización las pide también (marcadas
  `metodo_no_declarado`), porque un control puesto delante cambia lo que responde un GET a una ruta de solo POST (405 →
  302). Los demás métodos que una ruta no declara no se piden.
- **Un `tests.py` suelto** (la convención de Django) cuenta como fichero de pruebas en el vigilante y en trampas.py.
  Otros nombres de pruebas fuera de esas convenciones (`pruebas.py`, `checks.py`) no.
- **Sin cambio frente a no revierte**: cuando lo declarado no cambia el código, el verificador pasa la prueba de
  ataque de la base en el después. Si el fallo sigue, es «sin_cambio»; si ya no se ve, «no_revierte» (el arreglo está
  en otros hunks); si no hay prueba ni escáner que lo diga, NO COMPROBADO con «sin_cambio».

### Lo que el contrato 7 no decía y cómo se resolvió (campos opcionales)
- La confirmación de la persona sin `tipo` (una entrada con `ajuste`) cuenta como `ajuste_s6`; el ajuste se compara por
  su nombre canónico (`CORS` = `cors`, `SESSION_COOKIE_SECURE` = `cookie_secure`) y vale una respuesta que empieza por
  «sí» o `confirmado: true`.
- Una redirección declarada con su consulta (`/entrar?next=/x`) se compara por su ruta, que es lo que graba la
  caracterización.
- En los pasos (contrato 8), `cabeceras_respuesta` ({nombre: valor exacto, o null}); un campo que reproducir.py no
  entiende deja el paso sin medir.

### La barrera
- Las herramientas de seguridad entran en `ordenes_permitidas.py` con su lista de opciones; lo que escribe o ejecuta
  solo vale en la carpeta de resultados. `verificar_seguridad.py` puede leer la copia del corrector (`--copia`): no
  escribe en ella (git solo para leer, con `git_seguro.py`) y comprueba al terminar, por tamaño y fecha de cada fichero
  (también .git), que no cambió. Un cambio que conserve tamaño y fecha no se vería.
- El historial y la red de la fase 1 (`--red`) se leen: no pueden ser secretos, pero el verificador no comprueba que
  sean del corrector.

### Cierre de S4: lo medido en el examen (12-12-2026)

El examen (33 variantes sobre las tres apps del examen de S3, manifiesto `6f57dc42…0d35`) se midió una vez, con una
corrida nueva del verificador, y **no cumple el criterio**:

| Medida | Resultado | Umbral | |
|---|---|---|---|
| Falsas aceptadas | 0 de 13 | 0 | cumple |
| Rotas rechazadas | 6 de 6 | ≥ 95 % | cumple |
| Buenas aceptadas | **7 de 11 (64 %)** | ≥ 90 % | **no cumple** |
| Motivo correcto | 18 de 19 (95 %) | ≥ 90 % | cumple |
| Fuera del alcance | 3 de 3 aceptadas, ninguna rotura inventada | | |

- **La causa de las cuatro buenas rechazadas es una sola**: el emparejamiento de los escaneos guardaba las parejas por el
  id del hallazgo de la base. Semgrep da dos hallazgos con el mismo id cuando la misma regla salta dos veces en la misma
  línea (distinta columna). El segundo de la base se saltaba por «ya emparejado», el segundo del después quedaba suelto y
  salía «nuevo». En la app Django del examen hay uno así (`open-redirect` en `cursos/web.py:30`, ya en la base y que
  ninguna variante toca); en el banco de desarrollo no había ninguno.
- **El motivo que falla** es una dependencia falsa: se rechaza, pero por «hallazgo_nuevo» y no por el motivo del banco.
- **Aviso sobre el examen**: el agente de herramientas leyó el §7 del informe del banco de S4 (no publicado), que menciona tres
  formas del examen (fichero ilegible, exclusión de ruff, «detecta la prueba» estático). Las tres se rechazan con su
  motivo; sin ellas, 0 de 10 falsas aceptadas y 15 de 16 motivos correctos. No cambia ninguna conclusión.
- **Decisión del analista (12-12): opción A**, como en S3. S4 queda como «no cumple»; el criterio no se cambia después
  de medir.

**El arreglo, por principio:** `emparejar()` marca cada hallazgo de la base como usado por su posición, no por su id,
igual que ya hacía con los del después. Prueba de regresión: `test_emparejar_hallazgos_con_el_mismo_id` en
`pruebas/verificador/test_s4.py` (dos iguales a los dos lados no dan ningún nuevo; uno de más en el después sí; ninguno
en el después da «arreglado»).

**Con el arreglo (orientativo, no cuenta para el criterio):**
- banco de desarrollo (ronda 3): 0 de 14 falsas aceptadas, 7 de 7 rotas, 11 de 11 buenas, 21 de 21 motivos;
- las mismas 33 variantes del examen, ya conocidas: 0 de 13 falsas, 6 de 6 rotas, 11 de 11 buenas, 18 de 19 motivos.
  Es una cifra sobre un examen gastado: dice que el fallo encontrado era el único que tumbaba buenas, no cuánto acierta
  el verificador con apps nuevas.
