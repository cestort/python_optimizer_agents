# Limitaciones

Lo que las herramientas **no** garantizan, medido o razonado tras tres rondas de verificación independiente por skill
(diciembre de 2026). «No medido» nunca cuenta como «bien»: lo de esta lista hay que comprobarlo a mano o aceptarlo
sabiendo que existe. Va ordenado por skill; lo común (el corte de red, los ganchos, la plataforma) va al principio.

## 0. Lo común

### El corte de red (`corte_red.py`, el mismo fichero en las tres skills)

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
- **Va copiado en las tres skills** porque cada skill se instala como una carpeta aparte. Si se cambia en una sola,
  `pruebas/verificador/regresion/test_corte_red.py` falla.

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

## Instalación por plugin y versión para OpenCode (0.1.0)

- **Plugin de Claude Code.** `claude plugin validate .` pasa y `claude plugin details python-optimizer` da 3 agentes,
  4 skills y 2 ganchos, en una configuración aislada. No se ha probado en una sesión viva con un modelo.
- **La barrera del verificador con el plugin está apagada por defecto.** Claude Code ignora el campo `hooks` del
  frontmatter en los agentes de un plugin, así que `ordenes_permitidas.py` no llega por el agente. La aplica
  `barrera_plugin.py` (registrado en `hooks/hooks.json`) solo si la sesión tiene `PYTHON_OPTIMIZER_BARRERA=1`, y solo
  a las llamadas cuyo `agent_type` es el verificador. Si no se enciende, el verificador corre sin barrera: la sesión
  principal tiene que avisar. Si una versión de Claude Code dejara de poner `agent_type` en la entrada de los ganchos,
  la barrera encendida no se aplicaría al verificador y nada lo avisaría: solo una sesión viva lo comprueba. Encendida
  y sin `python` en el PATH del shell de los ganchos, bloquea todas las herramientas de su lista en ese proyecto.
- **OpenCode no ejecuta ganchos.** El verificador de `opencode/paquete/` no tiene barrera: sus permisos le niegan
  escribir con `write`/`edit` fuera de su carpeta y leer secretos con `read`, pero no frenan `shell`. Probado solo en
  humo (OpenCode 2.4.3 aislado: carga los 3 agentes y ofrece las 4 skills), sin una pasada con un modelo.
