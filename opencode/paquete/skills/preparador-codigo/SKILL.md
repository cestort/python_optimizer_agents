---
name: preparador-codigo
description: Deja un proyecto Python (Django, Flask o FastAPI) listo y medido para los agentes que cambian código (red de pruebas, corrector, verificador). Lo reconoce, lo arranca aislado (entorno propio, base de datos de usar y tirar del mismo motor que producción, sin servicios externos), siembra datos inventados, saca las rutas comprobadas y cómo se entra, escribe el adaptador y lo prueba. Antes de correr nada comprueba que la base, la caché, la cola y el correo de prueba no apuntan a servicios reales. Deja la línea base de las pruebas del proyecto (dos pasadas, orden fijo y aleatorio, con la red cortada; lo que cambia es «inestable») y la cobertura de ramas. No modifica el repositorio. Úsala antes de tocar el código de un proyecto que no tiene preparación, o para rehacerla.
---

> **Versión para OpenCode**, generada por `portar_opencode.py` desde `skills/preparador-codigo`. No la edites a mano:
> cambia el origen y vuelve a generar.
> - Rutas: `herramientas/…`, `referencias/…`, `plantilla_adaptador/…` son relativas a la carpeta de esta skill
>   (la herramienta `skill` te da su «Base directory»). Las de otras skills están en `la carpeta padre de esta skill/<skill>/…`.
> - Herramientas de OpenCode: `read`, `write`, `edit`, `glob`, `grep`, `shell`, `skill`, `subagent`. `shell`
>   es Git Bash si la configuración lo fija (`"shell"` en opencode.jsonc); si no, en Windows es PowerShell 5.1.
> - `shell` deja de esperar a los 2 minutos: en las herramientas largas (`suite.py`, `red.py`, `mutacion.py`,
>   `verificar.py`) pasa `timeout` en milisegundos o `background: true`.
> - OpenCode no ejecuta ganchos de Claude Code: la barrera del verificador (`ordenes_permitidas.py`) no está.
>   Sus formas de órdenes siguen valiendo como norma, pero nada las impone.

# Preparador

Tu trabajo es que los otros agentes **empiecen a trabajar sin pelearse con el proyecto y sabiendo de dónde parten**. Al
terminar:
- cualquiera puede arrancar la aplicación aislada con tu adaptador, en su puerto y con su copia, y pedir cada ruta con
  la sesión que le toca;
- sabe con qué orden se corren las pruebas del proyecto, cuánto tardan, **cuáles fallan ya y cuáles son inestables**, y
  qué cobertura de ramas tiene cada fichero;
- y nada de eso ha tocado el repositorio ni lo que ya funciona en la máquina.

Sale del preparador de interfaz (dos preparaciones reales de noviembre de 2026: Django con 240 pantallas y Flask) y de
una tercera, FastAPI, el 01-12-2026. Lo propio de interfaz (capturas, temas, zonas, `networkidle`) ya no está.

## Normas

> **Nunca migres, crees bases ni corras pruebas sin que `comprobar_servicios.py` haya salido 0 con esas mismas
> variables y desde ese mismo directorio.** En la máquina donde se probó, el `.env` de un proyecto descargado apuntaba
> a la base real de la máquina (`localhost:5432`).

- **El repositorio no se toca.** Lo tuyo va en la carpeta de trabajo, fuera de él:
  - ajustes de prueba (un `settings_prueba.py` que hereda del original; en Flask, una clase que hereda de la del
    proyecto; en FastAPI, variables);
  - sembrado, adaptador y documentación.
  - Al terminar, `git status --ignored` del repositorio sale limpio.
  - Lo que el proyecto escribe **dentro de su árbol** (bases, subidas, cachés, `__pycache__`) lo lista `reconocer.py`.
    Llévalo a la carpeta de trabajo, arranca con `PYTHONDONTWRITEBYTECODE=1` y corre las pruebas **en una copia**.
- **Lo que ya funciona en la máquina no se toca.** Bases, contenedores y servicios en marcha no se paran, no se
  reinician y no se usan. Lo tuyo se distingue así:
  - un contenedor de base con nombre propio (`<proyecto>_prueba_db`) o un fichero SQLite tuyo;
  - un puerto propio, comprobado libre antes;
  - un entorno de Python propio.
- **Nada a internet.** Se permite descargar (PyPI, un clon público, un Python con `uv python install`). Nunca se manda
  nada del proyecto fuera.
  - Las URL de modelos de IA, correo, colas y pagos van a un **host `.invalid`** (`http://modelos.invalid`,
    `SMTP_HOST=correo.invalid`). `0.0.0.0:9` solo vale como dirección muerta **en Windows**; en Linux, `0.0.0.0` llega al
    propio equipo.
  - Las colas, en memoria; los planificadores en hilo, apagados.
  - El servidor importa `guardia_red.py` antes que la app y las pruebas corren con `-p corte_red`. Los dos cortan, en
    menos de 1 s, lo que sale de la máquina:
    - TCP (`connect`, `connect_ex`);
    - UDP (`sendto`, `sendmsg`);
    - la resolución de nombres que no sean `localhost` (`getaddrinfo`, `gethostbyname`, `gethostbyaddr`…);
    - asyncio, también el Proactor de Windows (`asyncio.open_connection`, `httpx.AsyncClient`).
  - **Dentro de las pruebas, en el bucle local solo pasan los puertos declarados** (`--desechable`, `--puerto-local`) y
    lo que el propio proceso tiene abierto:
    - un socket TCP que escucha en esa misma dirección, o en 0.0.0.0/:: para 127.0.0.1/::1;
    - un socket UDP enlazado, solo para UDP;
    - se quita al cerrarlo;
    - siguen funcionando un servidor de pruebas en un hilo (`live_server`, uvicorn), `TestClient` y el `socketpair` de
      asyncio. `linea_base.py` y `pruebas_proyecto.py --correr` ponen
    `CORTE_RED_PUERTOS_LOCALES` con ellos. Así, redis-py, httpx o requests hacia el 6379, el 8000 o el 9999 se cortan
    aunque una fixture cambie la URL. La idea es la de `--red-puertos-locales` de la red de pruebas. `corte_red.py` es el mismo fichero en las cuatro skills (preparador-codigo, red-de-pruebas, verificador-codigo y auditor-seguridad): no lo cambies en una sola.
  - **No cortan:**
    - las extensiones en C con sus propios sockets: libpq (psycopg), mysqlclient, grpc, librdkafka. Tampoco hacia un
      puerto local no declarado. Para esas, solo queda `servicios_pytest.py`, que comprueba en cada prueba;
    - en el servidor (`guardia_red`, sin lista de puertos), lo que va a 127.0.0.1;
    - los subprocesos;
    - uvloop.
- **«Local» no es «de usar y tirar».** En una máquina de desarrollo suele haber bases y Redis reales en 127.0.0.1.
  - Cada servicio local que usen las pruebas se **declara** desechable, y si lo publica un contenedor, **siempre con
    su nombre**: `--desechable 127.0.0.1:5470=mi_proyecto_db`. Un nombre «de prueba» ya no basta.
  - Un contenedor **protegido** nunca vale, aunque se declare: los de producción de la máquina, que la persona pone en
    `CONTENEDORES_PROTEGIDOS` (patrones separados por comas) o en `~/.claude/contenedores_protegidos.txt` (uno por
    línea; otra ruta con `CONTENEDORES_PROTEGIDOS_FICHERO`), más los de `--no-desechable`. En el repositorio la lista
    va vacía: **si no hay fichero ni variable, pregunta a la persona por sus contenedores de producción antes de
    empezar.** Tampoco vale uno cuyo nombre no case con la declaración.
  - **Sin docker** (no está o no responde) no se sabe quién publica un puerto: una declaración no vale. Sale 3, o 4 si
    la declaración llevaba `=nombre`.
- **Datos inventados y claramente ficticios.** Si el proyecto trae datos reales, no los uses sin permiso de la persona.
- **Nunca escribas valores secretos reales.** Las contraseñas de prueba las creas tú y son de usar y tirar. Las
  herramientas enmascaran las claves en su salida: usuario y contraseña de las URL, y los parámetros `key`, `token`,
  `secret`, `password`, `api_key` y `dsn`.
- Sin commit ni push.

## Procedimiento

Apunta la hora de inicio y la de cada paso: el informe dice cuánto llevó cada uno.

### 1. Reconocer

`herramientas/reconocer.py <proyecto> --salida reconocimiento.json` da una primera vista, con el fichero de cada dato.
Confírmala leyendo:
- **la pila:**
  - `manage.py` con `FlaskGroup` es Flask, no Django; la herramienta ya lo distingue;
  - en FastAPI: el `FastAPI()`, los routers, `lifespan`, los ajustes de `pydantic-settings`, su `env_file` y Alembic;
- **el Python que pide:** `requires-python` y `.python-version`. `distutils` obliga a ≤ 3.11; `except A, B:` sin
  paréntesis, a ≥ 3.14;
- **cómo se arranca.** Si el arranque del proyecto lleva gevent, recarga o varios trabajadores, no se usa;
- **las pruebas:**
  - la orden y las dependencias `dev`;
  - **los ajustes de pruebas del proyecto** (`ajustes_de_pruebas_del_proyecto`);
  - los avisos de `pruebas.avisos`:
    - P5: `TestClient` sin `with`, `dependency_overrides` sin `clear()`;
    - P2: `--nomigrations`, `MIGRATION_MODULES` o SQLite en los ajustes de prueba;
    - P3: un conftest que **borra** datos;
  - si hay `pytest-randomly` y `pytest-cov`;
- **el motor de producción** (`motor_produccion_probable`): de compose, del `ENGINE` y de las URL por defecto;
- el acceso (contraseña, CSRF en el HTML, sesión en el servidor, OAuth2 con token);
- los servicios externos y **las llamadas salientes**, sobre todo las que se hacen al arrancar;
- **lo que escribe dentro del repositorio**, los hilos en `ready()` y **los secretos publicados**. De estos solo das
  el nombre del fichero: no leas su contenido.

### 2. Entorno y variables (sin tocar todavía ninguna base)

- **Entorno:** propio, con el Python que pide el proyecto.
  - Si no está en la máquina, `uv python install <versión>` con `UV_PYTHON_INSTALL_DIR` en la carpeta de trabajo.
  - `uv` deja además un lanzador en `~/.local/bin`: bórralo.
  - Si otra preparación ya tiene el entorno de la aplicación, puedes hacer un venv **superpuesto**: uno nuevo con un
    `.pth` que apunte al `site-packages` del otro. Instalas tus herramientas en el tuyo sin tocar el suyo.
- **Las dependencias `dev` y la copia:**
  ```
  pruebas_proyecto.py --repo <repo o subcarpeta> --python <venv>/Scripts/python.exe --copia <trabajo>/copia_pruebas \
                      --instalar --salida pruebas_proyecto.json
  ```
  - Instala en ese venv las dependencias dev declaradas.
  - Copia el repositorio con `git archive`. Si `--repo` es una subcarpeta (el `backend/` de un monorepo), copia ese
    subárbol y apunta el commit.
  - **No recojas ni corras todavía:** el conftest puede tocar la base al importarse.
- **Contenedor de base:** de usar y tirar y **del mismo motor que producción** (P2).
  - Postgres o MySQL, en un contenedor propio con un nombre que diga que es de prueba (`<proyecto>_prueba_db`),
    escuchando solo en 127.0.0.1.
  - Créalo vacío; las bases y las migraciones van en el paso 4.
- **Ajustes de prueba fuera del repositorio.** Servicios externos a un host `.invalid`, planificadores apagados, caché
  en memoria y sin límite de peticiones.
  - **Los de las pruebas heredan de los ajustes de pruebas DEL PROYECTO** si los trae (`settings_test.py`,
    `TestingConfig`), no de los del servidor de prueba.
  - Medido en una aplicación Django real (unas 1600 pruebas) el 01-12-2026, con un subconjunto de 144:
    - heredando de los del servidor de interfaz, **50 fallaban por el entorno**: el middleware de la contraseña de la
      app y el manifiesto de estáticos;
    - heredando de `settings_test.py`, pasaron las 144.
  - Tú solo cambias el nombre de la base de pruebas (`DATABASES["default"]["TEST"]["NAME"]` en Django) y lo que tenga
    que apagarse.
  - **`entorno_pruebas.sh` no copia los interruptores del servidor de prueba.** Medido en la misma aplicación: con
    los del servidor de interfaz (interruptores que apagan funciones), 15 pruebas fallaban con un 503. Solo la base,
    la cola en memoria, las claves de usar y tirar y el módulo de ajustes.
  - **FastAPI/pydantic-settings:** lo que lee el proyecto **al importar** va en `entorno.sh` (servidor) y
    `entorno_pruebas.sh` (pruebas, con otra base).
  - Las variables mandan sobre el `.env`. Ojo: con `env_ignore_empty=True` una variable vacía **no** tapa el `.env`.
    Para apagar un servicio, ponle un host `.invalid`, no un valor vacío.
- **El servidor:**
  - **Django:** `runserver --noreload`.
  - **Flask:** `plantilla_adaptador/servidor_flask.py` como `servidor.py`.
  - **FastAPI:** `plantilla_adaptador/servidor_fastapi.py` como `servidor.py`. Es uvicorn sin recarga, con un solo
    proceso y con el lifespan. Pon `APP_ASGI`, p. ej. `app.main:app`.
  - Los tres importan `guardia_red.py` antes que la app.

### 3. Comprobar los servicios (P3): ANTES de crear bases, migrar o correr nada

```
<python del proyecto> herramientas/comprobar_servicios.py --marco django|flask|fastapi \
    [--ajustes settings_prueba | --app paquete:create_app --config Config | --config paquete.config.TestingConfig |
     --ajustes app.core.config:settings] --entorno entorno_pruebas.sh \
    --desechable 127.0.0.1:<puerto>=<contenedor> --motor-produccion postgresql --salida servicios.json
```

- **Dos veces:**
  - con `entorno.sh`, lo que usarán el servidor, el sembrado y las migraciones de su base;
  - con `entorno_pruebas.sh`, lo que usarán las pruebas.
- Se corre **con el Python, el directorio y las variables** de lo que viene después. Algunos ajustes leen un `.env`
  relativo al directorio actual.
- **Qué lee:** los ajustes ya cargados, en profundidad (dicts, listas, modelos de pydantic, objetos), y cualquier valor
  con `://`, también `RedisDsn`, `AmqpDsn` y `AnyUrl`. De cada servicio da el host y el puerto, quién escucha en él y
  qué contenedor lo publica.
- **Bien:** «en memoria», «apagado», «dirección muerta» (un host `.invalid`, o `0.0.0.0:9` en Windows), «desechable»
  (declarado) o «fichero en la carpeta de trabajo».
- **Para (código 1):**
  - un servicio local no declarado;
  - uno «local REAL»: un contenedor protegido, o que no es el declarado;
  - uno externo;
  - un fichero fuera de la carpeta de trabajo;
  - cualquier `*_URL` local en un puerto donde algo escucha;
  - **un motor distinto del de producción**;
  - migraciones apagadas.
- **Código 3:** algo sin leer, p. ej. el motor de producción sin declarar.
- **Si no sale 0, no sigas.** Arregla las variables y repite.
- **Ejemplos reales del 01-12-2026, en la máquina donde se probó:**
  - el `.env` de la plantilla FastAPI y los ajustes por defecto de una aplicación Django real apuntaban la base a
    `localhost:5432`, donde escuchaba la base de producción de la máquina;
  - en esa aplicación Django, además, la cola iba a `localhost:6379`, el Redis de producción.
- **Es el primer filtro.** La comprobación de verdad la repite `servicios_pytest.py` dentro de la sesión de pytest.
  La cargan solos `linea_base.py` y `pruebas_proyecto.py --correr`. Comprueba:
  - al empezar la sesión;
  - tras recoger las pruebas;
  - en un envoltorio de `pytest_runtestloop`, antes de la primera prueba;
  - en **cada prueba** (`pytest_runtest_call`, `tryfirst`), con sus fixtures ya montadas.

  Ve lo que cambian el conftest, los ganchos `trylast` y los envoltorios de la recogida, los plugins de
  `pytest_runtestloop`, las fixtures de sesión y de función y `monkeypatch.setenv`: en esos 9 casos medidos, la sesión
  aborta con 4 antes de que la prueba vea la URL. `docker ps`, `netstat` y `hosts` se miden una vez. Coste medido en la
  suite de FastAPI: **3-4 ms por prueba**.
- **Lo que no ve:** lo que se conecta **dentro** de la propia fixture que cambia la URL, antes de que termine, y lo que
  cambia el cuerpo de la prueba.
  - Si va por el módulo socket (redis-py, httpx, requests, pymysql), lo corta `corte_red` con la lista de puertos.
  - Si va por libpq o mysqlclient, no lo corta nadie. Está en `LIMITACIONES.md`.

### 4. Bases y migraciones (con la URL explícita)

Solo con el paso 3 en 0:
- **Dos bases** en tu contenedor: una para el servidor sembrado y otra para las pruebas. Muchas suites vacían tablas al
  terminar.
- **Migraciones aplicadas a las dos**, poniendo la URL **explícita** en la propia orden, no la del entorno:
  - p. ej. `DATABASE_URL=postgresql://…@127.0.0.1:5470/app_pruebas alembic upgrade head`;
  - o `manage.py migrate --database …` con los ajustes de prueba.
- **Nada de `--nomigrations`.**
- Ahora sí: `pruebas_proyecto.py … --recoger --entorno entorno_pruebas.sh` para contar las pruebas. La recogida va con
  `-p corte_red`. Una recogida que no da pruebas, porque el conftest no importa, es **código 4**, no «0 pruebas».

### 5. Línea base de las pruebas (P1, P2, P7)

```
herramientas/linea_base.py --python <venv>/Scripts/python.exe --copia <trabajo>/copia_pruebas --salida <trabajo>/linea_base \
    --marco … [--ajustes … | --app … | --config …] --entorno entorno_pruebas.sh --desechable 127.0.0.1:<p>=<contenedor> \
    --motor-produccion postgresql --cov <paquete> [--repetir 3] [--puerto-local <p>] [--instalar] [--extra "tests/api"] \
    [--arg=-o "--arg=python_files=tests.py test_*.py"]
```

- **0.** Comprueba que el venv tiene pytest, pytest-randomly y pytest-cov. Con `--instalar`, los instala ahí.
- **1.** `comprobar_servicios.py`. La copia de las pruebas cuenta como carpeta desechable.
- **2. P2 y configuración:**
  - si la configuración de pytest lleva `--nomigrations`, se fuerza `--migrations`;
  - con `--reuse-db`, se añade `--create-db`;
  - pedir `--nomigrations` en `--extra` o `--arg` es uso incorrecto (2);
  - si la configuración trae `-p no:randomly`, la pasada B lo desbloquea con `-p randomly` y lo anota.
- **3. Pasada A, orden fijo:** `-p no:randomly`, con `--cov-branch --cov-report=json`.
- **4. Pasada B, orden aleatorio:** `--randomly-seed=<semilla>`.
  - Las dos van con estos plugins:
    - `-p corte_red`;
    - `-p servicios_pytest`: comprueba al empezar, tras recoger, antes de la primera prueba y en cada prueba. Si algo
      no es de usar y tirar, aborta la sesión y la línea base sale con 4;
    - `-p resultados_pytest`: un resultado por nodeid y los ficheros que no se recogen.
  - Y además: sin caché de pytest, con `--continue-on-collection-errors` y JUnit, con el entorno limpio más
    `--entorno`, y el registro escrito línea a línea.
- **5. Compara prueba a prueba:**
  - lo que cambia de resultado es **«inestable»**: no cuenta como verde;
  - lo que falla en las dos es «falla en la base»;
  - lo que sale en una sola pasada queda «sin comparar»;
  - un fichero que no se pudo recoger es «sin medir» (3).
- **Con dos pasadas lo inestable solo se DETECTA**, y solo si dio la casualidad de cambiar esta vez:
  - una prueba que depende del azar puede salir «pasa en las dos» o «falla en las dos»;
  - el verificador midió una que usa `random` sin semilla: salió verde 4 de 5 veces.
- **Para clasificar, `--repetir N`.** Repite N veces cada sospechosa: las inestables y también las que fallan en las
  dos pasadas. Hasta 20. Cada vez la corre sola, con su módulo en orden fijo y con su módulo barajado:
  - «intermitente»: cambia con el mismo orden y el mismo conjunto;
  - «depende del orden»: cambia al barajar su módulo;
  - «depende de su módulo»: sola da otra cosa, y el orden no la cambia;
  - «depende de otras pruebas de la suite»: sola y con su módulo da siempre lo mismo;
  - «falla siempre»;
  - una repetición que agota `--tope` va a «sin medir» (código 3), y lo que no terminó no se clasifica.
- **Una prueba sin fase `call`** (cortada por el tope o colgada) es «sin terminar», nunca «passed».
- Deja `linea_base.json` y `linea_base.md`, con la orden y las versiones de cada cifra, más `A.xml`, `B.xml`,
  `resultados_*.jsonl`, `cobertura.json`, `servicios_sesion_*.json` y los registros.
- **Django sin configuración de pytest:** sus pruebas suelen estar en `tests.py`. Pásalo con
  `--arg=-o "--arg=python_files=tests.py test_*.py tests_*.py"` y usa `pytest-django`.
- **Suites grandes:** primero un subconjunto (`--extra "<apps>"`) para ver que todo cuadra; después la completa, en
  segundo plano (`shell` con `background: true`).
- Una pasada que agota `--tope` queda sin medir (código 3), no «verde».

### 6. Sembrar

- **Primero, los modelos:**
  - Django: `herramientas/modelos_django.py`;
  - Flask: `herramientas/modelos_flask.py`;
  - FastAPI: los modelos de SQLModel o SQLAlchemy, leídos a mano.
- **`sembrar.py`, repetible:** vacía con `TRUNCATE … RESTART IDENTITY CASCADE` o rehace el fichero SQLite.
  - Usa primero la siembra del proyecto si la trae y es segura (`init_db`, `initial_data.py`). Si no, léela para
    aprender.
  - Que **se niegue a escribir** si la URL de la base no es la del servidor de prueba.
  - Deja `sembrado_ids.json` y `parametros.json`, con el valor de cada parámetro de ruta; con prefijo,
    `"id@/api/v1/items/": "<uuid>"`.
- **Fechas fijas y lejanas** en lo que tome «hoy».
- **Volumen suficiente:** listados con páginas, un usuario sin datos y uno inactivo.

### 7. Rutas y sesiones

- **`sesiones.json`:** los pasos de cada modo; el formato está en `plantilla_adaptador/sesiones.ejemplo.json`.
  - Formularios con CSRF en el HTML: `csrf_campo` y `csrf_html`.
  - **OAuth2 con token:** `{"token": "/api/v1/login/access-token", "campos": {…}, "campo_token": "access_token"}`. Queda
    como `Authorization: Bearer …`.
  - `espera_redireccion` y `comprobar`, para saber que entró.
  - `prefijos` y `sufijos`, para dar a cada ruta su modo.
- **Todas las rutas, sondeadas:**
  - **Django:** `herramientas/rutas_django.py`. Cada GET va en una transacción que se deshace.
  - **Flask:** `herramientas/rutas_flask.py --carpeta <trabajo>`. La SQLite se restaura con la API de backup. Saca
    además las plantillas; para el código no hacen falta.
  - **FastAPI:** `herramientas/rutas_fastapi.py --app app.main:app --carpeta <trabajo> --sondear`.
    - Recorre `app.routes` con los routers incluidos. Desde FastAPI 0.16x son `_IncludedRouter` y una herramienta
      ingenua ve solo las rutas de la documentación.
    - De cada ruta da los métodos, los parámetros, **si pide autenticación** (dependencias de seguridad, también
      anidadas) y el modelo de respuesta.
    - El sondeo va con `with TestClient(app)` (con lifespan), en cada modo de `sesiones.json`, con los valores de
      `parametros.json` y `--override` para `dependency_overrides`, que se vacía al acabar.
    - Un GET que escribe en la base **no se deshace**: usa la base del servidor de prueba y vuelve a sembrar.
- **`rutas.json`:** las rutas que responden a GET, **HTML y JSON**, con variantes por modo (`__anonimo`, `__normal`…).
  - Las que deben dar un error van con su estado en `estados_esperados.json`, p. ej. `{"api__v1__users__anonimo": 401}`.
  - Las rutas de autorización, las que dan 401 o 403 a quien no debe, son las que más interesan a la red de pruebas y
    al auditor.
- **`rutas_excluidas.json`:** lo que no es GET o falla, con el motivo.

### 8. El adaptador

Copia `plantilla_adaptador/adaptador_servidor.py` a la carpeta de trabajo y rellénalo:
- `PREFIJO`, `PUERTO_POR_DEFECTO`, `ARRANQUE`, `CWD_ARRANQUE` y `SONDA`.
  - En FastAPI, `CWD_ARRANQUE` es la carpeta desde la que la app lee sus ficheros relativos (el backend servido), y la
    `SONDA`, una ruta de salud.
- **`BASE_DATOS`**, una base por puerto. Dos servidores (el antes y el después) no comparten datos.
  - SQLite: copia con la API de backup.
  - Postgres en contenedor: `{"tipo": "postgres", "contenedor": …, "plantilla": "<base sembrada>", …}`. Hace
    `CREATE DATABASE p_<puerto> TEMPLATE <sembrada>`.
- **`RUIDO`:** lo que cambia solo entre arranques (fechas ISO, JWT, `?d=`). Las instantáneas HTTP lo normalizan.
- **`ESTADOS_ESPERADOS`** (en `estados_esperados.json`).

El adaptador ofrece:
- `rutas()`;
- `arrancar()` y `parar()`, que cierra el árbol de procesos en Windows;
- `sesion(modo)`, con las cookies o la cabecera;
- **`pedir(ruta_o_nombre, metodo, cuerpo, json_, modo)`**: sin seguir redirecciones y con la sesión del modo.

Lee el puerto, la copia servida y la carpeta de registros de variables: `<PREFIJO>_PUERTO`, `<PREFIJO>_RAIZ` y
`<PREFIJO>_REGISTROS`.

### 9. Comprobar el adaptador

`herramientas/comprobar_adaptador.py --adaptador <a.py> --repetir --salida comprobacion.json`. Va por HTTP, sin
navegador. Cada ruta, con la sesión de su modo:
- **su estado** (200 o el esperado), sin redirigir si no se espera;
- **HTML o JSON**;
- sin página de depuración ni cuerpo vacío;
- con `--repetir`, lo que **cambia solo** entre dos peticiones (descontado el `RUIDO`). Va al `RUIDO` del adaptador o
  a las notas para la red de pruebas;
- variantes iguales a su base (se avisa);
- **el servidor se para y el puerto queda libre.**

Lo que no se pudo pedir por el tope sale «sin comprobar» (código 3), nunca como bien.

### 10. Documentar y entregar

`COMO_ARRANCAR.md` en la carpeta de trabajo:
- cómo se arranca, a mano y con el adaptador (las variables);
- cómo se entra en cada modo, sin secretos reales;
- **lo que hay que saber antes que nada:** qué apuntaría a un servicio real sin las variables;
- **las pruebas:**
  - la orden exacta de la línea base;
  - cuántas pruebas hay y cuánto tardan;
  - **cuántas fallan ya y cuáles son inestables**;
  - la cobertura de ramas;
  - las salidas a la red que se cortaron;
- **fallos del propio proyecto** (no se arreglan: son hallazgos);
- puertos, contenedores, bases y entornos usados;
- cómo se limpia.

Informe final:
```
Proyecto: <ruta> · Carpeta de trabajo: <ruta> · Adaptador: <ruta> · Tiempo: <total y por paso>
Servicios: <código de comprobar_servicios> · lo que habría apuntado a algo real sin las variables
Rutas: <N> en rutas.json (<HTML>, <JSON>), <N> comprobadas; con autenticación <N>; excluidas <N> por motivo
Sesiones: <modos, sufijos y prefijos>
Línea base: <orden exacta> · <N> pruebas · A <resumen> · B <resumen, semilla> · inestables <N> · fallan ya <N> · <min>
Cobertura de ramas: <cubiertas>/<total> (<%>) · los 5 ficheros con menos
Motor: pruebas <motor> · producción <motor> (de dónde sale)
Sin datos: <qué y por qué>
Secretos publicados en el repositorio: <ficheros, sin leerlos> (si los hay, arriba del todo)
Fallos del proyecto: <lista>
Recursos: puerto(s), contenedor y bases, entornos
```

### 11. Limpiar (cuando lo pida la persona)

- Para el servidor y comprueba que el puerto queda libre.
- Borra el contenedor (`docker rm -f <proyecto>_prueba_db`) o las copias por puerto, el entorno y la copia de las
  pruebas.
- **Si creaste una unión de directorio, quítala primero con `cmd /c rmdir <unión>`**, y solo después borra lo demás.
- La carpeta de trabajo se borra **solo** si la persona lo pide: lleva los resultados de los otros agentes.

### 12. Seguridad (fase 2): recursos sin conexión y línea base de secretos

Solo si después va a trabajar el auditor de seguridad (`auditor-seguridad`).

- **Herramientas, en el venv de las herramientas** (nunca en el del proyecto): `pip install -r requisitos-seguridad.txt`
  (bandit, ruff, semgrep CE y detect-secrets, con versiones fijadas). semgrep corre nativo en Windows.
- **Lo que se baja una vez**, a una carpeta local fuera de cualquier proyecto y fuera del repositorio de los agentes:
  ```
  python herramientas/descargar_recursos.py --recursos <carpeta> [--solo osv-scanner,osv-base,semgrep-rules,trailofbits]
  ```
  - el binario de osv-scanner de la release fijada, comprobado contra el SHA-256 publicado y el escrito en la
    herramienta;
  - la base OSV de PyPI, comprobada contra el MD5 que publica el almacén, con la fecha del aviso más reciente;
  - las reglas de semgrep de terceros (`semgrep/semgrep-rules` y `trailofbits/semgrep-rules`, solo `python/`) en el
    commit fijado; las que no compilan con el semgrep instalado se quitan y se anotan;
  - todo queda en `<carpeta>/recursos.json` con origen, versión o commit, SHA-256, licencia y fecha. Las licencias de
    las reglas (Semgrep Rules License y AGPL-3.0) no permiten meterlas en el repositorio: se bajan, no se copian.
  - Después el auditor trabaja sin conexión: si algo falta, sale «fallido» (3); no consulta en línea.
- **Línea base de secretos de la copia:**
  ```
  python herramientas/linea_base_secretos.py --copia <copia> --salida <trabajo>/seguridad/secretos.baseline
  ```
  - detect-secrets con `--all-files`, `--no-verify` y `PYTHONUTF8=1`; por pantalla solo fichero, línea y tipo;
  - la línea base lleva el SHA-1 de cada secreto, como la de detect-secrets: no la pegues en informes;
  - los ficheros que no son UTF-8 los salta detect-secrets sin avisar: salen en «no_leidos» y dan 3.

### 13. Seguridad (fase 2, S2): inventario de rutas, ficha del proyecto, adaptador y ZAP

Solo si después van a correr las comprobaciones en marcha del auditor (`en_marcha.py`). **Tú redactas; la persona
confirma.** Sin `"confirmada": true` en la ficha no hay comprobaciones en marcha: salen NO COMPROBADO, nunca se
inventan.

**El principio del borrador:** nunca convierte lo que hace HOY el código en lo esperado. Si el código es el fallo, el
fallo pasaría a ser lo esperado y `en_marcha.py` lo daría por bueno. Lo que deja la puerta abierta en silencio no sale
del borrador: sale como **pregunta**, con lo que hace hoy el código como dato.

1. **Inventario de rutas con su protección declarada**, con el Python del proyecto, sus variables de prueba y desde su
   directorio de arranque (importa el proyecto dentro del corte de red). **`--salida` va FUERA de la copia**, en tu
   carpeta de trabajo (`<trabajo>/seguridad/rutas.json`, junto a la ficha y el adaptador); dentro de `--raiz` da
   código 2 y el mensaje propone dónde:
   ```
   <python del proyecto> herramientas/inventario_rutas.py --marco flask --app paquete:create_app [--config …] \
       --raiz <copia> --salida <trabajo>/seguridad/rutas.json [--entorno entorno_seguridad.sh] [--ruta <carpeta>]
   (Django: --marco django --ajustes paquete.settings · FastAPI: --marco fastapi --app paquete.main:app o
    paquete.main:crear_app() si es una fábrica)
   ```
   - De cada ruta y método: la ruta en sintaxis de Starlette, la vista, el fichero y la línea, y la protección que se
     ve: Flask-Login y decoradores de Django, mixins de acceso, `permission_classes` de DRF (o su valor por defecto),
     `LoginRequiredMiddleware`, el admin, el árbol de `Depends` de FastAPI con las dependencias del router y de
     `include_router` (FastAPI 0.16x las esconde en `app.routes`: se recorren con `effective_candidates`).
   - **Si hay algo más que la sesión y no se entiende, el resumen nunca es «login»:** un decorador propio que envuelve
     `login_required` (se busca dentro del cierre del de la biblioteca), un `user_passes_test` que mira algo más que
     `is_staff`, `[IsAuthenticated, UnaPropia]` de DRF, una dependencia de FastAPI que envuelve a la de la sesión. Sale
     «rol» con sus argumentos de texto (`proteccion_argumentos`: `requiere_rol("empleado")`, el nombre de un grupo) o
     «desconocida», con lo que sugiere su nombre (`proteccion_parece`). Un envoltorio propio que no mira quién llama
     (valida un formato, cachea) no cuenta; una dependencia que solo abre la sesión de la base, tampoco.
   - Las funciones `before_request` de Flask se listan, pero no cuentan como protección de la ruta.
   - **Si al cargarse la aplicación escribe en la copia** (su base SQLite por defecto, un fichero de claves), sale en
     `escrito_en_proyecto` y da código 3: carga el inventario con `--entorno` apuntando a una carpeta de usar y tirar.
   - Medido en CTFd (253 rutas y métodos) y en la plantilla de FastAPI (27): 13 s y 9 s.
2. **Borrador de la ficha y del adaptador:**
   ```
   python herramientas/ficha_borrador.py --rutas <trabajo>/seguridad/rutas.json --raiz <copia> \
       --salida <trabajo>/seguridad [--ajustes paquete.settings | --app paquete.main:app]
   ```
   (`--app` y `--ajustes`, por defecto los del inventario; `--salida` dentro de la copia da código 2.) `proyecto.json` sale con `"confirmada": false`, con
   `notas` (de dónde sale cada valor) y con **`preguntas`** (campo opcional del contrato 8; `en_marcha.py` lo mira):
   - **`acceso_esperado` solo lleva lo que restringe y se ve claro** (staff o superusuario de la propia biblioteca:
     `staff_member_required`, `IsAdminUser`, un `user_passes_test` que solo mira `is_staff`), con `origen`.
   - **Va a pregunta**, con lo de hoy como dato y una propuesta: lo que solo exige sesión («hoy entra cualquier usuario
     con cuenta; ¿es lo que quieres?»), lo que no exige nada y no se llama como una pública, lo declarado público
     (`AllowAny`, `login_not_required`), las comprobaciones propias (una pregunta por comprobación, con sus argumentos
     como propuesta), los recursos que no se sabe de quién son, la producción y los límites.
   - **Primero, las rutas más flojas que sus hermanas** (prioridad 1): la que solo pide sesión, o nada, entre rutas que
     piden rol; la que deja pasar a más roles que otra de su grupo. Ahí suele estar el fallo.
   - **`limites`, `produccion` y los hosts salen SIEMPRE null:** el valor de hoy (`MAX_CONTENT_LENGTH`,
     `ALLOWED_HOSTS`…) va en la nota y en la pregunta. Copiarlo apagaría la comprobación.
   - `rutas_publicas`: solo las que no exigen nada y se llaman como las públicas de siempre (GET y POST de la portada,
     el acceso, el registro, recuperar la clave, salud, estáticos), con `origen: "nombre"`.
   - **`recursos_con_dueno`**: las rutas con parámetro cuya vista (o lo que llama: un ayudante, una dependencia) carga
     un modelo con un campo al usuario, directo, a través de otros modelos (anidado) o del que el usuario es miembro
     (tabla de unión). Cada uno con su `cadena` hasta el usuario. Una vista que carga varios va a pregunta.
   - **`recursos_sin_dueno`** (campo opcional): los modelos sin dueño que casan con una ruta con parámetro (un reto,
     una página). Solo rellenan los parámetros de la matriz, sin prueba IDOR.
   - **El adaptador de partida**: `RAIZ` relativa a la ficha (o `SEGURIDAD_RAIZ`, que ponen las herramientas con
     `--raiz`); la base del proyecto redirigida a `carpeta` **por la variable que el proyecto lee de verdad** (se
     buscan en su código las lecturas del entorno: la de la base, la clave secreta, los hosts); si no sabe redirigir la
     base, `preparar()` se para con «COMPLETAR» antes de importar nada; la fábrica de la aplicación se llama;
     `crear_usuario` y `crear_recurso` escritos para Django y SQLAlchemy (el modelo de usuario, el campo que compara
     la vista de acceso, cómo guarda la clave el proyecto y las claves ajenas obligatorias). Lo que no sabe lleva
     «COMPLETAR». No pisa una ficha ni un adaptador que ya existan.
   - **En el informe, la lista de preguntas tal cual la imprime** (corta, ordenada, con lo de hoy y la propuesta),
     para que la persona las conteste una a una.
3. **Completar el adaptador** (las seis funciones del contrato 8). Lo que hizo falta en las aplicaciones reales:
   - **ids deterministas** en `crear_recurso` y `crear_usuario` si el proyecto usa `uuid4` (la reproducción repite
     la ruta ya rellena: tras `reiniciar()`, lo mismo tiene que dar lo mismo);
   - **vaciar la caché** en `reiniciar()` si las sesiones o la configuración viven en ella (CTFd);
   - **el motor de pruebas** si producción usa otro (la plantilla de FastAPI: Postgres en producción, SQLite aquí; el
     id del usuario como texto lo acepta Postgres y no SQLite: el adaptador lo emula y lo dice);
   - una URL de base de producción que exija la configuración, apuntada a `127.0.0.1:9` (nada escucha) y nunca a un
     puerto con un servicio real.
4. **Comprobar el adaptador** (con el Python del proyecto, desde su directorio de arranque):
   ```
   <python del proyecto> herramientas/comprobar_adaptador_seguridad.py --seguridad <trabajo>/seguridad --raiz <copia>
   ```
   Ejecuta `preparar`, `aplicacion`, `crear_usuario` y `entrar` para cada rol y **demuestra que cada sesión entra de
   verdad**: pide rutas GET con la sesión y como anónimo y busca una que responda distinto (un `entrar()` que no hace
   nada dejaría a todos como anónimos y daría limpios falsos; un 500 no cuenta como «distinto»). También: `reiniciar()`
   reinicia, `crear_recurso()` rellena todas sus rutas y da lo mismo tras reiniciar, el dueño lee su recurso, el
   acceso de la ficha entra con la clave buena y no con una mala, y **nada aparece ni cambia en la copia fuera de la
   carpeta temporal** (foto del árbol antes, tras `preparar()` y al terminar): si la aplicación crea su base por
   defecto en la copia, el adaptador NO cumple (código 1). Si no sale 0, arréglalo antes de pasárselo a la persona.
5. **La persona contesta las preguntas** una a una, en `respuesta` de cada una: «si» (la propuesta), una lista de
   roles, «publica», «no_se» (queda sin expectativa: se graba, pero no se juzga) o, para producción y límites, un
   objeto con los valores de PRODUCCIÓN. Luego `python herramientas/ficha_borrador.py --aplicar
   <trabajo>/seguridad/proyecto.json` pasa las respuestas a la ficha (un recurso cuyas rutas quedan solo para la
   administración pasa a sin dueño; una respuesta que no se puede aplicar, como «si» sin propuesta o un rol que no
   existe, deja la pregunta pendiente y da código 3). Revisa el resto y pone `"confirmada": true`. **`en_marcha.py`
   no corre si alguna pregunta no tiene una respuesta válida y aplicada** (código 3). **Contestar «si» a todo
   reproduce el código, y con él sus fallos:** la ficha la tiene que leer una persona. Apunta en el informe cuántas preguntas hubo, cuántas se contestaron con la
   propuesta y las correcciones a mano: miden lo bueno que es el borrador.
6. **ZAP** (decisión 1 del §9): `python herramientas/detectar_zap.py [--salida <trabajo>/seguridad/zap.json]`.
   Lo detecta (ZAP_HOME, PATH, carpetas habituales de Windows, Linux y macOS, versión por el nombre del .jar) y, si
   no está, dice qué se pierde (inyección en marcha, rastreo de rutas olvidadas) y cómo instalarlo. **Nunca lo
   instala.** Avísalo al empezar; el auditor lo repite en lo no cubierto. Aunque esté, las herramientas todavía no lo
   lanzan (ver `LIMITACIONES.md`).

## Códigos de salida (todas las herramientas)

| Código | Significa |
|---|---|
| 0 | todo medido, sin hallazgos |
| 1 | hallazgos: rutas que fallan, pruebas inestables o que fallan, un servicio real, otro motor |
| 2 | uso incorrecto |
| 3 | algo quedó sin medir; manda sobre el 1 |
| 4 | algo se colgó, falló o el entorno no estaba listo |

Las herramientas nuevas (`comprobar_servicios.py`, `linea_base.py`, `corte_red.py`, `rutas_fastapi.py`,
`comprobar_adaptador.py`, `descargar_recursos.py`, `linea_base_secretos.py` y, desde S2, `inventario_rutas.py`,
`ficha_borrador.py`, `comprobar_adaptador_seguridad.py` y `detectar_zap.py`) llevan `--autoprueba`. Son casos que deben pasar y casos que deben fallar, sin proyecto: si
la autoprueba no sale 0, sus cifras no valen.

## Trampas conocidas

- **Un servicio en 127.0.0.1 puede ser el de verdad.** En la máquina donde se probó, 5432 y 6379 eran la base y el
  Redis de producción. «Local» no basta: hay que declararlo desechable, con su contenedor, y la lista de contenedores
  protegidos manda sobre la declaración.
  - Lección del 10-11-2026: un `cache.clear()` en unas pruebas vació un Redis real.
- **`env_file` relativo** (pydantic-settings, decouple, dotenv): lo que diga el `.env` del repositorio entra si las
  variables no lo tapan. Comprueba los servicios desde el mismo directorio que las pruebas.
- **`env_ignore_empty=True`:** una variable vacía no tapa el `.env`. Usa un host `.invalid`.
- **`0.0.0.0` no es una dirección muerta en Linux:** allí conectar a `0.0.0.0` llega al propio equipo. En Windows falla
  con WinError 10049, y por eso `0.0.0.0:9` solo cuenta como muerta en Windows. Lo portable es un host `.invalid`.
- **El proyecto puede cambiar los ajustes después de la comprobación previa**: el conftest, un gancho `trylast`, una
  fixture, `monkeypatch`. La comprobación previa no lo ve; `servicios_pytest.py` sí, y en cada prueba. No corras la
  suite sin ese plugin ni sin `CORTE_RED_PUERTOS_LOCALES`.
- **Los orígenes aceptados** son una lista cerrada de siete nombres exactos (`CSRF_TRUSTED_ORIGINS`, `ALLOWED_HOSTS`,
  `CORS_ALLOWED_ORIGINS`…). Solo se listan sin juzgar si el valor es `http(s)://host[:puerto]` sin ruta; lo demás se
  juzga (ver `LIMITACIONES.md`).
- **Una clave «de la app» con `://`** (`FRONTEND_HOST`, `STATIC_URL`, `ADMIN_API_URL`) se juzga como servicio «otros»:
  - si es local y algo escucha en ese puerto, para;
  - si es externa, queda en aviso.

  Apúntalas a un host `.invalid` en los ajustes de prueba (en FastAPI, `FRONTEND_HOST=http://frontend.invalid`).
- **El fichero `hosts` cuenta:** libpq, mysqlclient y los subprocesos lo respetan. Un `db.invalid` que esté en `hosts`
  se juzga por su dirección, no como dirección muerta.
- **Flask: `TESTING=True` no apaga el correo** si el proyecto usa `smtplib` directamente, como CTFd. Solo cuenta
  `MAIL_SUPPRESS_SEND = True` explícito; si no, se juzga el host.
- **Una línea base con muchos fallos de partida** suele ser un problema de ajustes, no del código. Antes de entregarla,
  mira si las pruebas esperan los ajustes de pruebas del proyecto: los 302 al acceso o «Missing staticfiles manifest»
  son la pista.
- **Lo que cambia solo entre dos peticiones** (`comprobar_adaptador.py --repetir`) suele ser un token CSRF o un nonce
  por sesión: en CTFd, 23 de 85 pantallas anónimas. Va al `RUIDO` del adaptador, o la red de pruebas lo tendrá que
  normalizar.
- **Las pruebas que usan la base de los ajustes** (un `engine` del proyecto sin `dependency_overrides`) escriben en la
  base que digan las variables. Dales una base **propia**, distinta de la del servidor sembrado.
- **pytest-randomly, una vez instalado, desordena siempre.** Para el orden fijo, `-p no:randomly`. También resiembra
  `random` en cada prueba. Una prueba que dependa del azar **puede** salir inestable, pero también verde en las dos:
  dos pasadas no lo garantizan. Usa `--repetir N`.
- **libpq (psycopg), mysqlclient y otras extensiones en C conectan por su cuenta.** `corte_red` no ve sus sockets. Por
  eso la base se comprueba **antes** con `comprobar_servicios.py`, y dentro de la sesión con `servicios_pytest.py`.
- **asyncio en Windows** conecta con ConnectEx (Proactor), sin pasar por `socket.connect`. `corte_red` parchea
  `IocpProactor.connect` y `sendto`. Si un proyecto usa uvloop o `_overlapped` directamente, no se corta.
- **`git archive` desde una subcarpeta** filtra además por ella: el subárbol `HEAD:<sub>` hay que archivarlo desde la
  raíz. `pruebas_proyecto.py` ya lo hace y avisa si la copia sale vacía.
- **`--extra` en Windows:** se parte como en un shell POSIX. Un valor con espacios va con `--arg=…`, y uno que empieza
  por `-` con `--arg=-o`.
- **En Windows,** el `python.exe` de un venv es un lanzador: `terminate()` deja el servidor huérfano. Se cierra el
  árbol con `taskkill /T /F`; la plantilla ya lo hace.
- **SQLite en modo WAL:** copia siempre con la API de backup, nunca con `cp`. Una base por puerto.
- **`rm -rf` sobre una unión de directorio la atraviesa** y borra el destino. Quítala con `cmd /c rmdir`.
- **`sed -i` en Git Bash pasa los ficheros de CRLF a LF.** Para ficheros del proyecto o de una copia, usa la
  herramienta de edición.
- **Python escribe `__pycache__`** al importar: `PYTHONDONTWRITEBYTECODE=1`, y `sys.dont_write_bytecode = True` en
  los guiones.
- **Git Bash:** las rutas `/c/…` no las entiende el Python de Windows. Usa `C:/…`.
- **`CREATE DATABASE … TEMPLATE`** exige que nadie esté conectado a la plantilla. No sirvas nada directamente contra la
  base sembrada mientras otros usan el adaptador.
- **El `.env` del repositorio** suele apuntar a la base real. Las variables mandan, pero compruébalo con
  `comprobar_servicios.py`, no a ojo.
