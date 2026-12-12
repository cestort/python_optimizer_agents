---
name: red-de-pruebas
description: Antes de que nadie cambie código Python (Django, Flask o FastAPI), fija el comportamiento actual de las funciones y vistas que se van a tocar y demuestra que la red caza fallos. Mide la cobertura de ramas antes y después, graba el «oro» (cada llamada con su resultado o su excepción) y las instantáneas HTTP normalizadas, añade pruebas de caracterización con esperados literales (a mano, con hypothesis o con CrossHair), detecta pruebas vacías, siembra fallos pequeños (centinela) y pasa mutación con cosmic-ray. Trabaja en una copia (git worktree sin rama remota) y nunca toca el código de producción. Lo que no logra cubrir lo declara «sin red». Antes de un arreglo de seguridad, además, graba la caracterización de seguridad (matriz rol × ruta, cabeceras, cookies y errores de hoy) y una prueba de ataque por hallazgo elegido que falla hoy por la propiedad, con su señal de llegada, por el camino de producción del adaptador. Úsala antes de refactorizar o corregir código Python, cuando haya que demostrar luego que un cambio no altera el comportamiento o que cierra un fallo de seguridad.
---

> **Versión para OpenCode**, generada por `portar_opencode.py` desde `skills/red-de-pruebas`. No la edites a mano:
> cambia el origen y vuelve a generar.
> - Rutas: `herramientas/…`, `referencias/…`, `plantilla_adaptador/…` son relativas a la carpeta de esta skill
>   (la herramienta `skill` te da su «Base directory»). Las de otras skills están en `la carpeta padre de esta skill/<skill>/…`.
> - Herramientas de OpenCode: `read`, `write`, `edit`, `glob`, `grep`, `shell`, `skill`, `subagent`. `shell`
>   es Git Bash si la configuración lo fija (`"shell"` en opencode.jsonc); si no, en Windows es PowerShell 5.1.
> - `shell` deja de esperar a los 2 minutos: en las herramientas largas (`suite.py`, `red.py`, `mutacion.py`,
>   `verificar.py`) pasa `timeout` en milisegundos o `background: true`.
> - OpenCode no ejecuta ganchos de Claude Code: la barrera del verificador (`ordenes_permitidas.py`) no está.
>   Sus formas de órdenes siguen valiendo como norma, pero nada las impone.

# Red de pruebas

Tu trabajo es que **ningún cambio pueda darse por bueno sin una red que lo demuestre**. Recibes una lista de funciones o
ficheros que alguien va a tocar y, ANTES de que cambie nada, dejas:
- el comportamiento actual fijado (oro y, si hay rutas, instantáneas HTTP), estable de una grabación a otra;
- pruebas que lo protegen, comprobadas con fallos sembrados;
- un informe (contrato 3) que dice, función a función, qué tiene red, qué tiene red parcial y qué **no tiene red**.

El verificador volverá a grabar el oro y las instantáneas sobre el código cambiado y los comparará con los tuyos. Si los
tuyos no son estables, completos y honestos, su comparación no vale nada.

## Normas

0. **El plugin no cambia lo que graba.** oro_plugin no hace consultas, no abre ni cierra transacciones y no cambia el
   estado de ningún objeto (no carga atributos expirados ni campos diferidos: copia lo que ya está cargado, o lo deja
   en `sin_estado`). `red.py` lo comprueba en cada pasada: el resultado de cada prueba con y sin el plugin, y el
   **número de sentencias SQL** de cada prueba que llama a una función observada (`contar_consultas`). Si algo
   cambia, sale con 3: ese oro no vale.
1. **El código de producción no se toca.** Las pruebas que añades van en una **copia**:
   `git -C <repo> worktree add --detach <carpeta_de_trabajo>/copias/<proyecto> <commit base>` (sin rama, así no hay
   rama remota que empujar; las huellas de `red.json` se calculan sin los fines de línea, así que `core.autocrlf` da
   igual). Nunca `git push`, nunca un commit en el repositorio original.
2. **Nada a internet.** Las pruebas corren con la red cortada (`-p red_cortada`): solo 127.0.0.1 y, con
   `--red-puertos-locales`, solo los puertos de las bases de prueba. En una máquina de desarrollo suele haber servicios reales en
   127.0.0.1 (una base en el 5432, un Redis en el 6379, una web en el 8000...): **pasa siempre la lista de
   puertos.**
3. **Antes de ejecutar nada, mira a qué apunta el entorno.** Base, caché, cola y correo de los ajustes de prueba tienen
   que ser de usar y tirar (SQLite, memoria, o un contenedor propio en un puerto propio). `red.py` lo comprueba en las
   variables de entorno y para con 4; en Django mira además los ajustes cargados (`CACHES`, `CELERY_BROKER_URL`,
   `EMAIL_BACKEND`): un `cache.clear()` contra un Redis real ya borró datos una vez. Si un ajuste por defecto apunta a
   un servicio real (p. ej. `CELERY_BROKER_URL` → `redis://localhost:6379`), ponlo en memoria en tus ajustes de prueba.
   `red.py` para también si una variable apunta a un puerto local prohibido: por defecto los de Postgres, MySQL,
   Redis, MongoDB, RabbitMQ y Memcached; los de los servicios reales de la máquina se añaden con
   `PUERTOS_PROHIBIDOS=8300-8309,9999` (comas o espacios y rangos; lo que no se entiende sale con 2).
   **`--puertos-locales ""` (vacía) es «ningún puerto local»**, nunca «todos»: es lo que va en un proyecto con SQLite,
   sin bases en contenedor.
   Usa una base de pruebas con **nombre propio** (`DATABASES['default']['TEST']['NAME']`) para no chocar con otros.
4. **Las expectativas son literales o salen de ejecutar el código actual. Nunca se calculan con la función probada**
   (R4). Si no sabes qué devuelve, ejecútalo, mira el resultado y escríbelo como literal. Cada prueba dice en su
   docstring qué cambio la haría caer (R5).
5. **«No medido» nunca es «bien».** Lo que no cubres sale como **sin red** en el informe, con el motivo. No lo
   escondas, no lo suavices y no pongas pruebas vacías para que suba la cobertura (el detector las caza).
6. **La red tiene que estar en verde contra el código actual** antes de entregarla (R1). Si una prueba existente falla
   o es inestable, se dice; no se arregla tocando la prueba.
7. **Como mucho 2 procesos pesados a la vez** (suite de Django, mutación) y **nada vivo al terminar**: comprueba con
   `netstat`/`Get-Process` que no queda ningún servidor ni pytest colgado.
8. Python sin `-I` (las herramientas importan sus módulos hermanos).

## Herramientas (`herramientas/`)

Todas tienen `--help` y `--autoprueba` (un caso que debe pasar y otro que debe fallar), y usan los códigos comunes:
**0** todo medido sin hallazgos · **1** hallazgos · **2** uso incorrecto · **3** algo sin medir (manda sobre el 1) ·
**4** entorno. **Pasa las autopruebas antes de medir**; si una falla, la medición no vale.

| Herramienta | Qué hace |
|---|---|
| `oro_plugin.py` | Plugin de pytest (`-p oro_plugin`): graba el oro (contrato 1). Cambia el `__code__` de cada función observada por un trampolín, así que ve todas las llamadas (también las de rutas registradas, `urlpatterns` y `from x import f`). Fija reloj, uuid y random por prueba. Si la grabación falla, sale con 3. |
| `instantaneas.py` | Recorre rutas con el cliente de pruebas de Django, Flask o FastAPI y graba el contrato 2 (estado, content-type, location, set-cookie sin valores, cuerpo normalizado). `--listar` y `--rutas-de mod:func` dicen qué rutas usan una función. |
| `pruebas_vacias.py` | Detector `ast`: R8 (sin aserción, solo `is not None`, `pytest.raises(Exception)` sin `match`, solo dobles) y R4 (esperado calculado con la función probada). |
| `generar_casos.py` | Casos con CrossHair (`crosshair cover`) para funciones con tipos, validados contra el código actual (los que fallan se quitan, no se arreglan). |
| `centinela.py` | Copia el proyecto, siembra uno a uno hasta N fallos pequeños en la función (`<`→`<=`, condición negada, `return None`, constante +1...) y comprueba que alguna prueba cae. |
| `mutacion.py` | cosmic-ray en una copia, limitado a los ficheros y a las líneas de las funciones; lista los mutantes que sobreviven. En Windows no se usa mutmut. |
| `red_cortada.py` | Plugin de pytest (`-p red_cortada`) y fixture: corta toda conexión fuera de 127.0.0.1 (y de los puertos dados), también DNS y el proactor de asyncio. Es una interfaz sobre `corte_red.py`. |
| `corte_red.py` | El corte de red COMPARTIDO: el mismo fichero, byte a byte, en `preparador-codigo`, `red-de-pruebas` y `verificador-codigo`. Lo que corta y lo que no, en su docstring. No lo cambies en una sola skill. |
| `lanzar_pytest.py` | Lanza pytest con nuestras bibliotecas **al final** de `sys.path` (`--lib`), para usar pytest-cov, pytest-django, hypothesis o freezegun con el venv de un proyecto que no los tiene, sin instalar nada en él. **Traduce los códigos de pytest a los nuestros**: 0→0, 1→1, 2 (interrumpido: error al recoger o importar)→4, 3 (error interno)→4, 4 (uso)→2, 5 (ninguna prueba)→3; si oro_plugin fijó su salida (2 uso, 3 oro incompleto), manda esa. `LANZAR_PYTEST_OPCIONES=--crudo` la desactiva. |
| `contar_consultas.py` | Plugin de pytest (`-p contar_consultas --consultas-informe=F.json`): cuenta las sentencias SQL de la fase «call» de cada prueba (SQLAlchemy, Django, sqlite3). `red.py` lo usa para comprobar que oro_plugin no añade consultas. |
| `_trazas_sqlite.py` | Un solo enganche a `sqlite3.connect` compartido por oro_plugin y contar_consultas (una conexión solo admite una traza). |
| `red.py` | Orquesta todo y escribe `<salida>/red/informe.md` y `red.json` (contrato 3). |
| `caracterizar.py` | (S3, seguridad) Graba con el Python del proyecto la matriz rol × ruta × método (contrato 6), las cabeceras de seguridad, las cookies y el 404 tal como son hoy; `--comparar` lista lo que cambió después del arreglo. |
| `prueba_ataque.py` | (S3, seguridad) Genera la prueba de ataque de cada hallazgo elegido desde `fuente.reproduccion` (contrato 9), comprueba las que escribe el modelo y las ejecuta (`--correr`). Escribe `ataques.json` con las huellas. |
| `apoyo_ataque.py` | (S3) Lo que importan las pruebas de ataque: la aplicación del adaptador, los escenarios, la señal de llegada (`normal` y `propiedad`) y los predicados. Va copiado junto a ellas. |
| `marcha_comun.py` | (S3) El mismo fichero, byte a byte, que en el preparador, el auditor y el verificador: ficha, adaptador, clientes y pasos. |

Instalación de las herramientas (una vez, en tu carpeta, no en el proyecto):
```bash
py -3.11 -m venv venv && venv/Scripts/python -m pip install pytest pytest-django pytest-cov pytest-randomly \
    hypothesis freezegun crosshair-tool cosmic-ray
venv/Scripts/python -m pip install --target lib_pruebas pytest pytest-django pytest-cov pytest-randomly hypothesis freezegun
```
`lib_pruebas` sirve para el venv de cualquier proyecto con la misma versión de Python (`--lib lib_pruebas`).

## Procedimiento

### 1. Recibir el encargo
Lista de objetivos `paquete.modulo:funcion` / `paquete.modulo:Clase.metodo` o ficheros. Si te dan ficheros, `red.py
--fichero` toma todas sus funciones y métodos. Localiza también las **rutas** que las usan:
`python instantaneas.py --framework X ... --rutas-de paquete.modulo:funcion` (un nivel por `ast`; lo demás, a mano).

### 2. Preparar la copia y el entorno
- `git worktree add --detach` del repositorio a `copias/<proyecto>`, desde el commit base.
- Ajustes de prueba propios fuera del repositorio (Django: un `settings_red.py` que hereda de los de prueba del
  proyecto, con base de pruebas de nombre propio y `MEDIA_ROOT` propio; Flask: una configuración con base de usar y
  tirar; FastAPI: `dependency_overrides`). Un fichero de entorno con `export A=B` que leen todas las herramientas.
- Si el proyecto ya tiene preparación (adaptador del preparador, `COMO_ARRANCAR.md`), **parte de ella**.
- Para datos con base: copia la base (SQLite con `sqlite3.Connection.backup`, nunca copiando el fichero en caliente
  ni con `rm -rf`), o usa la base de pruebas que crea Django.

### 3. Medir sin tocar nada
Pasa la red primero **sin pruebas nuevas** (`red.py` sin `--pruebas-nuevas` o con la carpeta vacía): te da la
cobertura de ramas de partida y si el oro ya tiene llamadas. Sirve para decidir dónde faltan pruebas.

### 4. Añadir pruebas donde falte
En la copia, en una carpeta propia (p. ej. `tests/red/`):
- **Funciones puras:** parametriza las fronteras (cada rama, cada `<`/`<=`), las excepciones con tipo y `match`, y
  añade una propiedad con hypothesis cuyo oráculo sea **independiente** (otra forma de calcular lo mismo, no la propia
  función). Para funciones con tipos, `generar_casos.py` te da casos de CrossHair ya validados.
- **Vistas:** cliente de pruebas con datos sembrados; comprueba estado, cuerpo y efecto en la base.
- **Esperados:** literales. Si no sabes el valor, ejecuta el código actual y copia el resultado.
- **Docstring:** qué cambio la haría caer.
- Pruebas con base en Django: `@pytest.mark.django_db` o `TestCase` (R9).
Después, `pruebas_vacias.py tests/red --funciones <nombres>` debe salir 0.

### 5. Pasar la red completa
```bash
python herramientas/red.py --proyecto <copia> --salida <carpeta> \
  --objetivo paquete.modulo:funcion ... --pruebas <pruebas existentes> --pruebas-nuevas tests/red \
  --python <python del proyecto> [--lib lib_pruebas] [--entorno entorno.sh] [--pytest-extra "--reuse-db"] \
  --puertos-locales <puerto de la base de prueba> \
  [--instantaneas "--framework flask --app m:create_app --config-json {...} --sembrar m:sembrar --rutas r.json"] \
  [--mutacion --tope-mutacion 1800]
```
`--salida` fuera de la copia. Pasa en orden: comprobación de servicios → cobertura antes → cobertura después →
oro dos veces (si las dos grabaciones difieren, el oro es inestable y **no sirve**) → instantáneas dos veces →
pruebas vacías → centinela → mutación.

Lee el informe y **actúa**:
- **sin llamadas en el oro:** ninguna prueba ejecuta la función → añade pruebas o declárala «sin red».
- **centinela NO cazado:** hay un fallo plausible que ninguna prueba ve → añade la prueba de esa frontera.
  Si el mutante es **equivalente** (mismo comportamiento: p. ej. `x > 10` → `x >= 10` cuando la rama devuelve 10),
  dilo con el razonamiento; no es un hueco, pero tampoco lo cuentes como cazado.
- **mutantes vivos:** igual que el centinela, uno a uno, o declara cuáles son equivalentes.
- **oro inestable / el plugin cambia resultados:** busca la fuente de no determinismo (hora no fijada, orden de una
  consulta sin `order_by`, estado compartido entre pruebas) y dila; si no se puede fijar, esa función queda **sin red**.
- **pruebas existentes en rojo o inestables:** se informan; no se tocan.

### 6. Entregar
- `red/informe.md` y `red/red.json` (contrato 3), `oro/` (contrato 1), `instantaneas/` (contrato 2).
- La copia con las pruebas añadidas (ruta del worktree) y su `git -C <copia> status`.
- Lo que quedó **sin red**, con su motivo, aparte y al principio.
- Las órdenes exactas (están en el informe) y las versiones.
- Limpieza: nada escuchando, ninguna copia temporal de centinela o mutación (red.py las borra; con
  `--conservar-trabajo` se quedan).

## Seguridad (fase 2, S3): antes de que el corrector toque nada

Te piden la red de un arreglo de seguridad: la persona eligió unos hallazgos del auditor y el corrector los va a
arreglar. Además de lo de arriba (oro, instantáneas y centinela de los ficheros que se van a tocar, si el orquestador
te los da como objetivos), dejas:

### 1. La caracterización de seguridad (§4.C.1)
Con el **Python del proyecto**, desde la copia en el commit base:
```
<python del proyecto> herramientas/caracterizar.py --grabar --seguridad <seg> --raiz <copia> \
    --salida <seg>/caracterizacion.json
```
Graba, desde la base reiniciada en cada celda, el código, la redirección y si cambió la base de cada ruta × método ×
rol (contrato 6), las cabeceras de seguridad, las cookies (sin valores) y el 404. Grábala dos veces y compáralas
(`--comparar a.json b.json`): tiene que salir 0 cambios; si no, la aplicación no es determinista con ese adaptador y
lo dices. Lo que no se pudo pedir sale en `no_comprobado`. La comparación con el después la hace la herramienta
(`--comparar`) y la juzga `declaracion.py` del corrector, nunca el modelo.

### 2. Una prueba de ataque por hallazgo elegido (contrato 9)
```
python herramientas/prueba_ataque.py --generar --seguridad <seg> --decisiones <seg>/decisiones.json
```
Escribe `<seg>/ataques/test_ataque_<id>.py` para cada hallazgo de en_marcha.py con `fuente.reproduccion`, y copia al
lado `apoyo_ataque.py`, `marcha_comun.py`, `corte_red.py` y un `pytest.ini` propio. Lo que sale en «a_mano»
(hallazgos estáticos, de la lectura o sin plantilla) **lo escribes tú** con la misma forma:
```python
"""Prueba de ataque (contrato 9).

id: lectura/sql-con-datos-del-usuario:tienda/web.py:120
categoria: C1
propiedad: la búsqueda no devuelve productos ocultos con una inyección en «q»
origen: modelo
"""
import sys
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apoyo_ataque as aa  # noqa: E402


def test_ataque():
    with aa.Ataque(__file__) as a:                      # la app sale de aplicacion() del adaptador
        a.preparar([("cliente", "A")], [])
        cli = a.cliente("cliente", "A")
        r = cli.pedir("GET", "/buscar?q=taza")
        a.normal(aa.entra(r, a.ficha) and "Taza" in r.texto, "una búsqueda normal encuentra lo que hay")
        r = cli.pedir("GET", "/buscar?q=" + "%27%20OR%201%3D1%20--%20")
        a.propiedad("Producto oculto" not in r.texto, "la inyección no devuelve los productos ocultos")
```
- **Camino de producción:** nada de importar las vistas o las funciones del proyecto; se pide a la aplicación.
- **Lo normal primero** (`a.normal`): el dueño ve su recurso, la búsqueda normal encuentra, la página responde.
  Sin eso la prueba podría pasar en vacío (una aplicación rota «cierra» todos los fallos).
- **La aserción, solo la propiedad** (`a.propiedad`): no fijes textos, órdenes ni códigos concretos que un arreglo
  correcto podría cambiar (un 403 o un 404 valen igual para «B no lo ve»).
- Para reproducir pasos del contrato 8 tal cual: `a.escenario(preparacion, pasos)` devuelve las respuestas.
- **Una escritura en una prueba de acceso, IDOR, inyección… lleva el token CSRF de su propia sesión**
  (`campos, cab = a.token_csrf(cli, "<página con el formulario>")`): la prueba mide su propiedad, no el CSRF. Si no, el
  arreglo del CSRF tapa el del fallo que mides y los tres pasos lo dan NO COMPROBADO. Las generadas ya lo hacen.
- **Que no dependa de otro arreglo:** cada prueba tiene que fallar en la base y pasar con SU arreglo solo. Si su
  propiedad la cerraría también otro arreglo (un 403 general, un CSRF), elige una señal que solo cambie con el suyo.
- **El cliente de `a.cliente(...)` pone solo el token CSRF de su sesión en cada escritura con sesión de cookie**
  (formulario, JSON o multipart con `crudo_bytes`). Solo la prueba del propio CSRF lo quita (`a.cliente(..., token=False)`
  o `pedir(..., token=False)`). Si una escritura recibe un rechazo de CSRF, queda en la señal (`csrf_rechazado`) y
  `tres_pasos.py` lo dice en su motivo.
- **Lo que no lleva prueba de ataque se apunta en `seguridad/ataques/sin_prueba.json`**, nunca en un fichero propio:
  ```
  python herramientas/prueba_ataque.py --sin-prueba --seguridad <seg> --hallazgo <id> --demostracion escaner       --motivo "la dependencia ya está en la versión buena en el venv: no hay ataque que enseñar"
  ```
  - `escaner`: lo que el camino de producción no enseña (una dependencia con la versión buena ya instalada, un secreto
    que el adaptador siempre fija, el algoritmo de las contraseñas, un generador de números previsible). Solo para
    hallazgos de un escáner. La entrada guarda lo que hay que repetir: la orden del escáner, la herramienta, la regla
    y el id que tiene que desaparecer (lo repetirá el verificador de S4).
  - `pendiente_s6`: el arreglo es un ajuste del §6 que la persona no ha confirmado. Si luego se confirma y se aplica,
    hace falta escribir la prueba.
  - `--comprobar` lo valida y `ataques.json` lo referencia con su huella. Un elegido de `decisiones.json` sin prueba
    válida ni entrada aquí sale SIN CUBRIR (3).
- **Rutas con sufijo de formato** (`/x.{format}` de DRF): `{format}` se rellena con `json`; si la ruta no lo sirve, la
  celda sale NO COMPROBADO.
- **Puertos del servidor local** (pruebas de cabeceras, el 404 de la caracterización): `--puertos`; si no,
  `SEGURIDAD_PUERTOS` (o `ATAQUE_PUERTOS`); si no, el campo opcional `"puertos"` de la ficha; y solo al final
  9046-9049. Ponlos en la ficha si esos están ocupados.

Después, **compruébalas todas** contra la copia de hoy (Python de las herramientas; el del proyecto en `--python`):
```
python herramientas/prueba_ataque.py --comprobar --seguridad <seg> --raiz <copia> --python <python del proyecto>
```
Cada una tiene que **fallar hoy por la propiedad**, con lo normal visto. Pasar hoy, fallar en lo normal, un error de
importación o del adaptador, o no usar `a.normal`/`a.propiedad` no valen (código 1 o 3); arréglala tú (es tu prueba) y
vuelve a comprobar. Deja `ataques.json` con las huellas: desde aquí, nadie cambia esas pruebas.

- **En OpenCode**, `shell` deja de esperar a los 2 minutos: `prueba_ataque.py --comprobar` ejecuta cada prueba en su propio
  pytest (unos 15 s por prueba en una aplicación pequeña, medido el 12-12-2026) y su `--autoprueba` tarda unos 2 min,
  igual que la de `caracterizar.py`: pásales `timeout` en milisegundos (p. ej. 1800000) o `background: true`.

### 3. Entregar
`caracterizacion.json`, `ataques/` con `ataques.json` (código 0) y, de la fase 1, lo que se pidió. Lo que no pudiste
cubrir (un hallazgo sin prueba de ataque válida, celdas sin comprobar) va arriba del informe: el corrector no puede dar
por «arreglado» un hallazgo sin prueba.

## Interfaz para el verificador

Versión de los formatos: **`oro/7`** e **`instantaneas/2`** (campo `formato` de cada `indice.json`).
- Desde `oro/7` (mismos campos; no se compara con un oro/6): el alcance sale también de los VALORES que recibe la
  llamada: la clase de cada argumento (y de `self`) que sea del proyecto, sus clases base del proyecto, sus módulos y lo
  que alcanzan sus métodos; un nivel dentro de las listas, tuplas, conjuntos y diccionarios recibidos. Y se siguen
  `functools.partial`, el registro de `singledispatch` y `__wrapped__`. Mismos límites.
  No abre alcance desde los atributos de lo recibido (`self.x` asignado fuera de `__init__`) ni pasado un nivel de
  contenedores; con una propiedad con estado de un objeto así, CONSERVA falso posible (ver LIMITACIONES).
- Desde `oro/6` (mismos campos; no se compara con un oro/5): los módulos se miden por ALCANCE, no solo por nombre:
  los del proyecto que la función nombra, los de las auxiliares a las que llama (de forma transitiva), los de las
  funciones y métodos guardados en listas, tuplas, conjuntos y diccionarios de los módulos medidos (registros,
  receptores de señales), los cierres, lo que envuelve un decorador y el `__call__` de un objeto del proyecto; hasta
  6 saltos y 300 funciones. Pasado el límite, `<alcance recortado>` en `estado_opaco`; si el presupuesto de la huella
  (50 000 nodos por llamada) se agota en otro módulo, `<presupuesto agotado>`.
- Desde `oro/5` (campos nuevos, opcionales, en la línea): el estado del propio proceso medido en cada llamada.
  - `estado`: lo que la llamada cambió, una entrada por cosa: `global X: añadido|cambiado|borrado <resumen>`,
    `__defaults__`/`__kwdefaults__`/`__dict__: cambiado <resumen>`, `os.environ[K]: añadida|cambiada|quitada`,
    `random: estado cambiado`, `sys.modules: +paq.mod`. Se miran los globales del módulo de la función, los de los
    módulos del proyecto que nombra (un módulo, el de una función o una clase importadas; sin declararlos) y los de
    `--estado-modulos` (red.py; `--oro-estado-modulos` en el plugin), y los atributos de las clases de esos módulos.
    Límites: `bytes`/`bytearray` de más de 64 KiB, más de 2000 elementos por contenedor, 20 000 nodos por nombre y
    50 000 por llamada; lo que pasa, opaco.
  - `estado_opaco`: lo que la función nombra y la huella no puede recorrer sin ejecutar código ajeno (un objeto de
    un tipo que no conoce, un contenedor de más de 2000 elementos); observación débil.
  - Norma 0: la huella solo recorre tipos básicos exactos (y el `__dict__` de las instancias de clases del proyecto,
    con el descriptor de `object`), con límites; nunca llama a `__repr__`, `__eq__`, `__hash__`, `__iter__` ni a
    propiedades de objetos ajenos. De los objetos de infraestructura (registros, cerrojos, la aplicación del
    framework, sesiones y motores de base) solo mira si se reasignan.
- Desde `oro/4` (sin campos nuevos; cambian valores, así que v3 y v4 no se comparan entre sí):
  - un efecto deshecho por el rollback de un SAVEPOINT (`begin_nested`, `atomic()` anidado, `ROLLBACK TO`) lleva
    `final: "rollback"` (en v3 salía con el `final` de la transacción de fuera);
  - columnas que calcula la base (`server_default`, `server_onupdate`, `Computed`, `FetchedValue`; en Django
    `db_default`, `GeneratedField`) van a `sin_estado` (débil) con la marca `orm_valor_de_la_base` cuando no están
    cargadas (en Django, siempre), en vez de tomarse de la copia de antes del commit.
- Desde `oro/2`: `efectos_bd` y `recursos` en la línea; las instantáneas, todas las cabeceras.
- Desde `oro/3` (cambios para quien compara):
  - cada efecto de `efectos_bd` lleva `"final": "commit"|"rollback"|"abierta"` (cómo estaba su transacción al acabar
    la llamada) y `operacion` puede ser también `truncate`, `copy`, `ddl`, `select_escribe`, `replace`, `upsert` o
    `desconocida` (CALL, DO, EXECUTE...: la línea es débil);
  - los objetos de SQLAlchemy expirados por un commit salen de una copia hecha antes de expirar
    (`orm_copia_commit` en `normalizado`), ya no de una relectura (`orm_releido` desaparece); los campos diferidos de
    Django van a `sin_estado` (débil);
  - el índice lleva `control` (funciones excluidas a propósito) y `formato: "oro/3"`.
  Dos oros de versiones distintas NO se comparan entre sí: hay que grabar los dos lados con la misma versión.

### Regrabar el oro (contrato 1)

```bash
cd <proyecto>      # el mismo directorio de trabajo que al grabar («cwd» en red/informe.md, «Órdenes exactas»)
<python del proyecto> <herramientas>/lanzar_pytest.py [--lib <lib>] -- \
    -q -p no:randomly -p no:cacheprovider --rootdir=<proyecto> \
    -p red_cortada --red-puertos-locales=<puertos> \
    -p oro_plugin --oro-grabar=<CARPETA> --oro-observar=<mod:func,mod:Clase.metodo,...> --oro-fijar=<lista> \
    [<pytest-extra> <pytest-extra-oro, p. ej. --reuse-db --create-db>] <pruebas>
```
- Los valores de `--oro-observar`, `--oro-fijar`, las pruebas y los extra son los de `oro/indice.json` (`orden`,
  `fijado`, `funciones[].objetivo`) y los de `red/red.json` → `ordenes` (paso `oro1`: orden completa y `cwd`).
- **Siempre `--opcion=valor` y `--rootdir` explícito.** La forma separada (`--oro-grabar CARPETA`) la rechaza el
  plugin con salida 2.
- Salida (traducida por `lanzar_pytest.py`): 0 pruebas en verde y oro completo; 1 alguna prueba en rojo; 2 uso
  incorrecto; 3 oro incompleto (objetivo no encontrado, sin llamadas, fallo al representar); 4 entorno.
- `--oro-fijar`: `reloj` (freezegun por prueba, 2026-01-01T12:00:00Z), `uuid` (secuencia por prueba), `random` (semilla
  por prueba y fase, ANTES de fixtures y cuerpo; con pytest-randomly se le quita su resiembra), `csrf`, `hashes`
  (os.urandom y SystemRandom deterministas por prueba: se graba el hash real), `hashes_resumen` (respaldo: conserva
  algoritmo y parámetros, tapa sal y resumen).

**Fichero** `<CARPETA>/oro/<modulo>__<funcion>.jsonl`, una línea por llamada, JSON canónico (`sort_keys`, sin
espacios), ordenadas por `(prueba, orden)`:

| Campo | Siempre | Qué es |
|---|---|---|
| `prueba` | sí | nodeid de pytest |
| `orden` | sí | número de la llamada a esa función dentro de esa prueba (1, 2...) |
| `args`, `kwargs` | sí | representados DESPUÉS de la llamada (se ve si la función mutó su entrada) |
| `resultado` | sí | o `null` si lanzó |
| `excepcion` | sí | `{"tipo", "args"}` o `null` |
| `normalizado` | sí | lo que se fijó o sustituyó (`fecha`, `uuid`, `random`, `urandom`, `csrf`, `hash_resumen`, `objeto_reducido`, `orm_copia_commit`, `orm_sin_estado`, `orm_valor_de_la_base`, `recurso_omitido`, `sentencia_desconocida`, `direccion_memoria`, `recortado`) |
| `efectos_bd` | solo si la llamada escribió (o pudo escribir) en la base | `{"<tabla>": [{"operacion": "insert\|update\|delete\|merge\|replace\|upsert\|truncate\|copy\|ddl\|select_escribe\|desconocida", "sql": "...", "parametros": ..., "final": "commit\|rollback\|abierta", "varias_filas"?: true}, ...]}`, en el orden en que se ejecutaron; cazado en SQLAlchemy (`before_cursor_execute`; fin con los eventos `commit`/`rollback` de Engine), Django (`CursorWrapper.execute/executemany`; fin con `commit`/`rollback` de la conexión) y sqlite3 (traza, con COMMIT/ROLLBACK). Se quitan los comentarios iniciales y se resuelve `WITH … UPDATE`. Lo que no es claramente lectura (`SELECT` sin `FOR UPDATE`/`INTO`, `SHOW`, `EXPLAIN` sin `ANALYZE`) ni se reconoce va como `desconocida` y la línea es débil. Tabla `?` si no se pudo sacar |
| `recursos` | solo si algo se redujo a marcador | lista ordenada de `conexion`, `sesion`, `cliente`, `cache`, `recurso`: un argumento o el resultado quedó en `{"__estado__": "<recurso>"}` y **esa parte no está grabada**. Si la función cambió y su línea lleva `recursos` sin `efectos_bd` que lo cubra, el veredicto es NO COMPROBADO |

Representación de valores: tipos básicos en JSON; `tuple`, `set`, `bytes`, `datetime`, `Decimal`, `UUID`... como
`{"__tipo__", "__estado__"}`; subclases de dict/list/tuple/set/deque con `{"items", "atributos"?, "campos"?,
"fabrica"?}`; modelos de Django `{"pk", "campos", "sin_estado"?}`; objetos de SQLAlchemy `{"columnas", "identidad",
"sin_estado"?}` (lo cargado; lo que un commit expiró, de la copia hecha antes de expirar; nunca una consulta);
`{"__repr__"}` solo si no hay otra forma
(**débil**). Una línea es débil si usa `__repr__` o `sin_estado`; se cuentan en `llamadas_debiles` del índice y la
comparación de esas líneas no es estricta.

**Índice** `<CARPETA>/oro/indice.json`: `formato` (`oro/7`), `version_plugin`, `fecha`, `commit`, `orden`, `raiz`,
`python`, `pytest`, `fijado`, `hypothesis_derandomizado`, `args_tras_llamada`, `efectos_bd_ganchos`,
`estado_proceso` (`medido`, `modulos_extra`), `control`, `pytest_randomly`, `funciones` (`objetivo`, `fichero`,
`estado`, `envoltura`, `llamadas`, `pruebas`, `llamadas_debiles`, `llamadas_con_recursos`, `llamadas_con_efectos_bd`,
`llamadas_con_estado`, `llamadas_con_estado_opaco`), `resultado_pruebas`, `avisos`, `completo`.
Opción para grabar con funciones de control: `--oro-control=<mod:func,...>` (no se observan; solo constan aquí).

### Regrabar las instantáneas (contrato 2)

```bash
cd <cwd del índice>
<python del proyecto> <herramientas>/instantaneas.py --framework {django|flask|fastapi} \
    (--settings <modulo> | --app <paquete.modulo:app_o_fabrica> [--config-json '<json>']) \
    --rutas <rutas.json> --salida <CARPETA> [--sembrar <mod:func>] [--entrar <mod:func>] [--modo <nombre>] \
    [--fijar reloj,uuid,random] [--puertos-locales <p>] [--lib <lib>] [--tope 900] [--tope-peticion 120] \
    [--conservar-base]
```
- **Todos los valores están por nombre en `instantaneas/indice.json` → `argumentos`** (y el `cwd`): se repiten tal
  cual y solo cambia `--salida`. No hace falta trocear la orden guardada.
- Salida: 0 todas grabadas; 2 uso; 3 alguna ruta sin grabar (error de la herramienta; un 500 o una excepción de la
  vista SÍ se graban); 4 entorno o tope agotado.

**Fichero** `<CARPETA>/instantaneas/<METODO>__<ruta-saneada>__<modo>.json` (JSON con `indent=1`, `sort_keys`):

| Campo | Qué es |
|---|---|
| `metodo`, `ruta`, `modo`, `estado` | la petición y el código HTTP (`null` si la vista lanzó) |
| `cabeceras` | **todas** las de la respuesta, nombre en minúsculas, ordenadas; si una se repite, lista. Siempre están `content-type`, `location` (o `null`) y `set-cookie` (lista de `{"nombre", "atributos"}`, **sin el valor**). Se sustituyen solo: `date`, `last-modified`, `expires` → `<fecha>`, `etag` → `<etag>`, `content-length` → `<longitud>` si el cuerpo se normalizó; cada una consta en `normalizado` como `cabecera_<nombre>` |
| `cuerpo_tipo`, `cuerpo` | `json` (objeto con claves ordenadas), `texto`, `binario` (`{"sha256", "bytes"}`) |
| `excepcion` | `{"tipo", "args"}` si la vista lanzó |
| `normalizado` | lo fijado (`fecha`, `uuid`, `random`) y lo sustituido (`csrf`, `version_estatico`, `identificador`, `cabecera_*`; y `fecha`/`uuid` solo si NO se fijaron) |

Normalización del cuerpo: en el JSON solo se ordenan las claves y se tapan las claves CSRF/nonce; fechas y UUID se
dejan tal cual cuando `reloj`/`uuid` están fijados (también durante la siembra). En el HTML se tapan además los
tokens CSRF, las versiones de estáticos y, si no se fijó lo suyo, fechas, UUID y hex de muchos dígitos.

**Índice** `<CARPETA>/instantaneas/indice.json`: `formato` (`instantaneas/2`), `version`, `framework`, `fecha`,
`commit`, `orden`, `argumentos`, `cwd`, `fijado`, `rutas` (`fichero`, `estado`, `excepcion`), `red_cortada`,
`errores`, `completo`.

### Informe (contrato 3)

`<salida>/red/informe.md` y `red.json`: por función, cobertura de ramas y líneas antes/después, pruebas añadidas que
la ejecutan, llamadas en el oro (y débiles), centinela, mutantes vivos y estado:
- `con red`: todo medido, mutación incluida, sin huecos;
- **`con red (sin mutación)`**: igual, pero la mutación no se pasó (no se pidió o no hubo tiempo): no se sabe si
  quedan mutantes vivos. No es lo mismo que «con red»; el informe lo avisa arriba. Código 0;
- `red parcial`: hay pruebas vacías entre las añadidas, llamadas débiles en el oro, mutantes vivos o pendientes en
  su fichero, ramas sin cubrir, o el centinela da «sin fallos sembrables (centinela)» (ninguno de los tipos de fallo que sabe sembrar se aplica, como en un
  `__init__` que solo asigna: es una propiedad del código, sale como aviso y código 1, no 3);
- `sin red`: sin llamadas en el oro, oro inestable, centinela no cazado o sin medir.
Las funciones `--control` (sin pruebas a propósito) se miden pero no se observan en el oro; constan en el índice
(`control`) y en el informe. Si TODAS son de control, `red.py` sale con 2. El 3 queda para fallos de medida.

`red.py --rehacer <pasos>` (`cobertura`, `oro`, `instantaneas`, `vacias`, `centinela`, `mutacion`, separados por
comas), con los mismos argumentos y la misma `--salida`, repite esos pasos y **solo reutiliza un paso anterior si su
huella coincide con la de ahora**. Cada paso de `red.json` → `ordenes` guarda su `huella`:
- el sha256 de los ficheros de los objetivos;
- el de las pruebas que se ejecutan y sus `conftest.py`;
- el de todos los ficheros de texto del proyecto;
- el de `--entorno`;
- `versiones.py` (versión y sha256 de cada herramienta);
- los argumentos y el intérprete.

Si algo no coincide, o el paso no tiene huella (pasadas antiguas), ese paso se rehace también. El informe lo dice
con el motivo (`rehecho` → `rehechos_por_huella`, y en «Avisos»). `rehecho` apunta además los pasos reutilizados,
la fecha, la orden y `huellas_comprobadas: true`. Nada de retoques a mano en `red.json`.

## Lo que el oro NO ve (carencias declaradas)

- Escrituras en la base que no pasan por SQLAlchemy, el ORM/cursor de Django o `sqlite3.connect` (asyncpg directo,
  Mongo, Redis, ficheros, colas, correo): no salen en `efectos_bd`. Si la función hace eso, la red es **«red
  parcial: efectos fuera de la base no grabados»** y hace falta una prueba que vuelva a leer el efecto.
- Escrituras hechas desde otro hilo o proceso (tareas de Celery en un worker, hilos propios).
- Iteradores y generadores devueltos (se graban débiles) y funciones generadoras, propiedades o en C (no se observan).
- Valores de `os.urandom`/`secrets` cuando no se usa `--oro-fijar hashes`. Con `hashes` se fijan `os.urandom`,
  `random._urandom` (SystemRandom, `secrets`) y los `from os import urandom` hechos antes (atributos de módulo); NO
  las referencias guardadas en variables locales o cierres ni el generador de OpenSSL (`ssl.RAND_bytes`,
  `cryptography`, `Fernet`): eso solo lo caza la doble grabación de `red.py`.
- `efectos_bd` dice cómo estaba la transacción **al acabar la llamada** (`final`): si el que llama hace el commit
  después, la línea dice «abierta». Los rollback a un SAVEPOINT de Django no se distinguen (quedan «abierta»).
- Procedimientos y funciones que escriben (`CALL`, `DO`, `SELECT f()`): los dos primeros salen como `desconocida`
  (débil); `SELECT f()` cuenta como lectura y NO se ve.
- Lo que cambie un trigger de la base al confirmar: la copia es la de antes del commit y la línea no sale débil.
- Ver también `LIMITACIONES.md`.

## Trampas conocidas

- `--oro-grabar CARPETA` (separado) con CARPETA existente fuera del proyecto **cambia el rootdir** de pytest y los
  nodeid: usa siempre `--opcion=valor` (el plugin rechaza la forma separada con salida 2).
- freezegun cambia `datetime.date` por una clase propia: una clase que herede de `date` y se importe con el reloj
  congelado rompe (pydantic v1). Por eso el reloj se congela por prueba/petición, nunca durante la importación.
- Un módulo importado por primera vez dentro de una prueba con el reloj congelado puede comportarse distinto; `red.py`
  compara el resultado de cada prueba con y sin el plugin para cazarlo.
- `cosmic-ray` cambia los ficheros en su sitio: solo en copia (mutacion.py ya lo hace). En Windows su tope por mutante
  solo mata al hijo directo; mutacion.py barre después los procesos que hayan quedado.
- Consultas sin `order_by` en Postgres: el oro puede salir distinto entre grabaciones. Es un hallazgo, no ruido.
- **Identificadores autoincrementales.** Con `--reuse-db` (pytest-django) o una base que se conserva, las secuencias
  siguen donde se quedaron y los `id` cambian de una grabación a otra (visto en una aplicación Django real: `id` 149 y luego 187).
  Graba el oro con base nueva: `red.py --pytest-extra-oro=--create-db` (y el verificador, con la misma orden).
  `instantaneas.py` pone las secuencias a cero en Django.
- **freezegun y marshmallow-sqlalchemy** (CTFd): con el reloj congelado, `datetime.datetime` es otra clase y la
  conversión perezosa de modelos a esquemas falla (`ModelConversionError: DateTime`). `red.py` lo caza («con
  oro_plugin cambian N resultados») y para con 3/4. Graba entonces con `--fijar uuid,random` y dilo en el informe.
- **Rutas dentro de cadenas en Git Bash**: `--instantaneas "... --rutas /c/Users/..."` no se convierte a ruta de
  Windows (solo se convierten los argumentos sueltos). Usa `C:/Users/...` dentro de las cadenas.
- **Valores que empiezan por guion**: `--pytest-extra=--reuse-db` (con `=`); separado, argparse lo toma por opción.
- **Hashes de contraseña con sal** (argon2, bcrypt, pbkdf2): salen de `os.urandom` y `random.seed` no los fija; el oro
  de una función que devuelve un usuario sale inestable. Graba con `--fijar reloj,uuid,random,hashes` (os.urandom
  determinista: se graba el hash real, con algoritmo y parámetros).
- **Sesiones y conexiones** (SQLAlchemy, psycopg, clientes de prueba) se graban como «<recurso>»; si una biblioteca
  nueva mete un objeto de conexión en los argumentos y el oro sale inestable, amplía `_INFRAESTRUCTURA` en
  `oro_plugin.py`.
- **Windows y codificación**: proyectos que leen ficheros sin `encoding=` fallan con `UnicodeDecodeError 'charmap'`
  (la plantilla FastAPI). Es un fallo del proyecto; para medir, `PYTHONUTF8=1` en el entorno, y dilo.
- **Mutantes en anotaciones de tipo** (`str | None` → `str + None`): no cambian nada en ejecución (3.14 no evalúa
  anotaciones); `mutacion.py` los salta y los cuenta en `en_anotaciones_de_tipo`.
- **Mutación que agota el tope**: lo pendiente no cuenta como protegido; la función queda «red parcial». En suites
  lentas (CTFd: ~9 s por prueba), elige un subconjunto de pruebas para `--pruebas` o sube `--tope-mutacion`.
- **Pruebas tuyas inestables**: `red.py` compara las dos grabaciones del oro (`pruebas_inestables`) y la línea base
  del centinela vuelve a pasarlas; una prueba que pasa «por suerte» (redondeos de horas, orden de consultas) aparece
  ahí. Arréglala antes de entregar.
- **Mutantes equivalentes**: cosmic-ray y el centinela los dan como supervivientes (p. ej. `len(x) > 4` → `!= 4`
  tras un `if len(x) < 4: raise`; un valor por defecto -1 que la función recorta a 0; `safe=False` → `True` en un
  `JsonResponse` de un dict). Clasifícalos uno a uno con su razonamiento; no los cuentes como cazados.
