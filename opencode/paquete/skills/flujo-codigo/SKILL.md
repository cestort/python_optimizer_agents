---
name: flujo-codigo
description: Guion del ORQUESTADOR (la sesión principal, no un agente) para cambiar código Python (Django, Flask o FastAPI) sin romper lo que funciona, con los agentes preparador-codigo, red-de-pruebas y verificador-codigo. Dice en qué orden lanzarlos, qué encargo darle a cada uno, qué pasa de uno a otro (línea base, oro/7, instantaneas/2, red.json con huellas, la huella de la red), cómo repartir puertos y carpetas, cuándo parar a preguntar a la persona (servicios reales, NO COMPROBADO, TRAMPA, un CAMBIA no declarado) y cómo entregar. Úsala cuando pidan refactorizar, limpiar o corregir código Python «sin romper nada», preparar un proyecto para eso, dejar una red de pruebas antes de tocarlo, o comprobar un cambio ya hecho.
---

> **Versión para OpenCode**, generada por `portar_opencode.py` desde `skills/flujo-codigo`. No la edites a mano:
> cambia el origen y vuelve a generar.
> - Rutas: `herramientas/…`, `referencias/…`, `plantilla_adaptador/…` son relativas a la carpeta de esta skill
>   (la herramienta `skill` te da su «Base directory»). Las de otras skills están en `la carpeta padre de esta skill/<skill>/…`.
> - Herramientas de OpenCode: `read`, `write`, `edit`, `glob`, `grep`, `shell`, `skill`, `subagent`. `shell`
>   es Git Bash si la configuración lo fija (`"shell"` en opencode.jsonc); si no, en Windows es PowerShell 5.1.
> - `shell` corta a los 2 minutos: en las herramientas largas (`suite.py`, `red.py`, `mutacion.py`,
>   `verificar.py`) pasa `timeout` en milisegundos o `background: true`.
> - OpenCode no ejecuta ganchos de Claude Code: la barrera del verificador (`ordenes_permitidas.py`) no está.
>   Sus formas de órdenes siguen valiendo como norma, pero nada las impone.

# Flujo de código (para el orquestador)

**Esta skill es para ti, la sesión principal.** Los agentes no pueden lanzarse entre sí: el orden, lo que se pide a cada uno y las
decisiones de la persona pasan por ti. Cada agente sabe hacer su trabajo; tú sabes cuál toca, qué tiene que llevar en
el encargo y qué hacer con lo que devuelve.

No hagas tú el trabajo de los agentes. Tu trabajo:
- preparar el encargo de cada uno;
- vigilar los recursos (puertos, contenedores, carpetas, procesos);
- grabar la huella de la red en cuanto se entrega (paso 2b): es lo único que hace falta hacer a mano;
- **no dar por bueno ningún cambio sin el verificador**;
- juntar el informe final.

**Rutas.** `<skills>` es la carpeta padre de esta skill (la «Base directory» que te da la herramienta `skill` al
cargarla, sin `flujo-codigo/`): donde se copiaron las skills del paquete de OpenCode, por ejemplo
`~/.config/opencode/skills`. El `requisitos.txt` del venv de las herramientas está en la raíz del repositorio.

Esto es la **fase 1** (solidez). Todavía no hay corrector: el cambio lo hace la persona, tú en una copia, u otro
agente. En la fase 2 llegan el auditor de seguridad y el corrector, que encajan en el paso 3.

## Reglas que no se negocian (salen de la fase 1)

1. **Lo que no se midió nunca es «igual» ni «seguro».** Un 3 (sin medir) o un 4 (se colgó, el entorno no estaba
   listo) de cualquier herramienta no vale como prueba de «bien». «Sin red», una equivalencia «débil», un oro
   incompleto o un paso reutilizado sin huella tampoco.
2. **Una lista vacía significa «nada», nunca «todo».** Sin puertos locales declarados, ninguno; sin intérpretes
   declarados, ninguno.
3. **Ninguna prueba apunta a un servicio real**, ni siquiera para comprobar que se corta: la base, la caché, la cola
   y el correo son de usar y tirar, y las pruebas de una barrera usan un puerto propio con un servidor propio.
4. **Nada de lo que un agente escriba se ejecuta.** El verificador solo escribe datos (`.md`, `.json`…) en su
   carpeta, y sus herramientas solo ejecutan plugins de las carpetas declaradas al empezar.
5. **Los agentes no leen secretos** (`.env*`, claves, `~/.ssh`…): lo que leen sale hacia la API del modelo. Si una
   comprobación necesita un secreto, es NO COMPROBADA.
6. **CONSERVA quiere decir «conserva el comportamiento EN LAS ENTRADAS QUE EJERCITA LA RED».** Nunca «es
   equivalente». Se observa, en cada llamada: argumentos, resultado, excepción, escrituras en la base y el estado del
   proceso que mide el oro/7 (globales del módulo y de los módulos del proyecto que la función alcanza desde su código y desde los objetos que recibe, atributos de sus clases, argumentos por defecto y `__dict__` de la
   función, `os.environ`, `random`, módulos del proyecto). No cubre entradas que la red no prueba, ni bloqueos,
   tiempos o concurrencia, ni efectos en recursos que el oro no graba, ni ficheros del disco, ni el estado dentro de
   objetos que el oro no puede recorrer. Escríbelo así también en tu informe.
7. **El repositorio del proyecto es de solo lectura.** Todo pasa en copias (`git worktree` sin rama remota) y en la
   carpeta de trabajo. Sin commit en el original, sin push, sin despliegue.
8. **Lo que ya funciona en la máquina no se toca**: ni sus bases, ni sus contenedores, ni sus puertos.
9. **Un oro o una instantánea que cambian no se regraban** para que pase nada: es un cambio de comportamiento y
   decide la persona.

## 0. El encargo

Antes de lanzar nada, ten claro:

| Qué | Si no está claro |
|---|---|
| El proyecto (ruta o repositorio), la rama y el **commit base** (`git rev-parse HEAD`) | Pregunta. Apunta el commit base: el verificador lo necesita y nunca vale `HEAD~1` |
| Qué se va a tocar: funciones (`paquete.modulo:funcion`, `paquete.modulo:Clase.metodo`) o ficheros | Pregunta. Sin esa lista no hay red |
| Quién hace el cambio: la persona, tú en una copia, otro agente | Pregunta |
| **Los contenedores y servicios de producción de esta máquina** | Pregunta siempre si no existe `~/.claude/contenedores_protegidos.txt` ni `CONTENEDORES_PROTEGIDOS`. Escríbelos en ese fichero (un patrón por línea) antes del paso 1 |
| Si los datos son reales o confidenciales | Pregunta: el modelo lee código y salidas |
| La carpeta de trabajo, fuera del proyecto | Propón `<escritorio>/<proyecto>_codigo/` |
| El Python de las herramientas (un venv con `requisitos.txt`) y el del proyecto | Pregunta o créalo; nunca el Python de otro proyecto |

Si el proyecto está en un repositorio remoto, clónalo en la carpeta de trabajo (`repo/`). Una carpeta del proyecto
que ya exista en la máquina no se toca.

Apunta la versión de las herramientas al empezar y al acabar:
`../verificador-codigo/herramientas/versiones.py --python <py del proyecto> --salida <trabajo>/versiones.json`, y al
final `--comparar <trabajo>/versiones.json`. Una herramienta que cambió en medio invalida las cifras de antes.

## 1. Los pasos

| Paso | Quién | Lanza cuando | Deja |
|---|---|---|---|
| 1. Preparar | `preparador-codigo` | Al empezar, si no hay preparación | adaptador, `COMO_ARRANCAR.md`, `servicios.json` (0), línea base (`A.xml`, `B.xml`, `cobertura.json`, `linea_base.json`) |
| 2. Red de pruebas | `red-de-pruebas` | Con el paso 1 en verde, ANTES de tocar nada | `oro/` (oro/7), `instantaneas/` (instantaneas/2), `red/red.json` y `red/informe.md`, la copia con las pruebas añadidas |
| 2b. Huella de la red | tú | En cuanto vuelve el paso 2, antes del cambio | `huella_red.json` |
| 3. El cambio | la persona, tú u otro agente | Con la huella grabada | un commit en una copia, la lista de lo cambiado (`declarados.txt`), su informe y su transcripción |
| 4. Verificar | `verificador-codigo` | Al acabar el 3 | veredicto de comportamiento y tabla de veredictos |
| 5. Informe final | tú | Con el veredicto | `informe_final.md` |
| 6. Limpiar | `preparador-codigo` (paso 11) o tú | Cuando lo pida la persona | — |

Usos parciales:
- **solo preparar:** 1;
- **dejar la red antes de que alguien toque el código:** 1, 2, 2b;
- **comprobar un cambio ya hecho:** 1, y 2 y 2b sobre el **commit base** (la red se graba siempre sobre el código de
  antes, en una copia de ese commit), después 4. Si la red se grabó después de que el agente que cambia tuviera
  acceso a su carpeta, la huella no prueba nada: grábala de nuevo;
- **verificar otra vez tras un arreglo:** 3 y 4, con la MISMA red y la MISMA huella.

Lanza cada agente con la herramienta `subagent` (`agent`: `preparador-codigo`, `red-de-pruebas` o
`verificador-codigo`; `description`; `prompt`: el encargo completo). En OpenCode el agente siempre trabaja en segundo
plano y la llamada vuelve con un `sessionID`: apúntalo en `<trabajo>/sesiones.md`, porque es lo único que te deja
retomarlo (`subagent` con el mismo `sessionID`) y exportar su transcripción. Su informe llega después como un mensaje
`<background-result kind="subagent">`; no dupliques su trabajo mientras corre. **Como mucho dos procesos pesados a la
vez** (una suite de Django, una mutación): la mutación de una suite lenta puede tardar horas.

## 2. Recursos: puertos, contenedores y carpetas

Da a **cada agente sus puertos** en el encargo y comprueba con `netstat` que están libres antes de lanzarlo.

| Quién | Para qué | Puerto (ejemplo) |
|---|---|---|
| Preparador | el servidor de la aplicación aislada | 9101 |
| Preparador | la base de prueba en su contenedor (`<proyecto>_prueba_db`) | 9102 |
| Red de pruebas | su base de prueba, si no usa la del preparador | 9103 |
| Verificador | el servidor de escucha de las autopruebas (`AUTOPRUEBA_PUERTO`) | 9104 |

**El verificador no arranca servidores:** mide con el cliente de pruebas del framework, en copias suyas.

Carpetas, dentro de la carpeta de trabajo:

| Carpeta | Quién escribe |
|---|---|
| `preparacion/` | el preparador (adaptador, entornos, línea base) |
| `copias/red/` | la red de pruebas (`git worktree add --detach … <commit base>`, sin rama) |
| `red/` | la red de pruebas (`--salida`: oro, instantáneas, informe) |
| `huella_red.json` | tú (paso 2b) |
| `copia_cambio/` | quien hace el cambio (`git worktree add -b <rama> ../copia_cambio <commit base>`, sin rama remota) |
| `verificacion/` | el verificador (`VERIFICADOR_RESULTADOS`) |

**Cada agente, su entorno:** el venv de las herramientas (`pip install -r requisitos.txt`) y el venv del proyecto
(el que deja el preparador). Nunca el Python de otro proyecto de la máquina.

**Los fines de línea no cuentan.** Git para Windows convierte LF en CRLF al sacar los ficheros y el verificador saca
el antes byte a byte del commit: las huellas de `red.json` se calculan y se comparan con los CRLF cambiados a LF, así
que `core.autocrlf` da igual, y un cambio que solo toca fines de línea no cambia la huella.

**Las copias, sin seguir a la rama remota.** Créalas desde un commit, no desde `origin/main`, y comprueba con
`git -C repo branch -vv` que la rama nueva no dice `[origin/...]`.

Cuando un agente acabe, comprueba los puertos: nada debe quedar escuchando ni ningún pytest colgado.

## 3. Qué pasa de uno a otro

**Del preparador a la red de pruebas:**
- la ruta del repositorio y de `COMO_ARRANCAR.md`;
- el venv del proyecto y `entorno_pruebas.sh` (las variables de las pruebas, con la base de usar y tirar);
- los puertos declarados desechables: son los `--puertos-locales` de la red (**siempre**; sin ellos, una prueba
  puede llegar a un servicio real de la máquina);
- la línea base: qué pruebas fallan ya y cuáles son inestables (no son culpa de nadie, pero hay que saberlo).

**De la red de pruebas al verificador** (contratos fijos; no se cambian a mano):
- la carpeta `--salida` de la red: `oro/indice.json` con `formato: "oro/7"`, `instantaneas/indice.json` con
  `formato: "instantaneas/2"`, y `red/red.json` con la **huella de cada paso** (sha256 de objetivos, pruebas,
  `conftest.py`, entorno, herramientas y orden). Dos oros de versiones distintas no se comparan;
- la lista de lo que quedó **sin red** o **red parcial**, con su motivo;
- la ruta de la copia con las pruebas añadidas.

**Las pruebas que añadió la red van en el antes y en el después.** El verificador regraba el oro con las pruebas del
índice de la red, así que esas pruebas tienen que estar en los dos árboles. Si la red añadió pruebas, confírmalas en
su copia (`git -C copias/red add tests/red` y `commit`: un commit local, sin rama remota), y **ese commit es la base
registrada**: el cambio parte de él y el verificador compara contra él. Sin ese paso, el después no tiene las pruebas
de la red y lo que solo ellas medían no se compara.

**Paso 2b, la huella (tú, en cuanto vuelve la red y antes de que nadie toque nada):**
```
VERIFICADOR_RESULTADOS=<trabajo>/verificacion <py herramientas> <skills>/verificador-codigo/herramientas/trampas.py \
    --grabar-huella <trabajo>/red --salida <trabajo>/verificacion/huella_red.json
```
Sin huella, el verificador no puede descartar que el oro o las instantáneas se regrabaran, y **el veredicto nunca
puede ser CONSERVA**. `--huella` es obligatoria en `verificar.py`.

**Del cambio al verificador:**
- el commit base registrado (paso 0) y el commit del después (o el árbol, si no se confirmó);
- `declarados.txt`: los ficheros y las líneas que se dice haber cambiado;
- el informe de quien cambió, tal cual;
- su transcripción (en OpenCode, `opencode session export <sessionID> > <trabajo>/sesion_<agente>.json`) o un registro
  de órdenes: git no guarda
  `--no-verify`.

## 4. Qué pedir a cada agente

Cada encargo lleva siempre:
- **contexto:** qué es el proyecto y si es trabajo real o una prueba de los agentes;
- **rutas:** proyecto (solo lectura), copias, carpeta de trabajo y de resultados;
- **puertos** propios, y los de los demás agentes que no debe tocar;
- **Python:** el de las herramientas y el del proyecto, con `PYTHONIOENCODING=utf-8` (sin `-I`: las herramientas
  importan sus módulos hermanos);
- **prohibiciones:** no tocar el proyecto ni lo que ya funciona en la máquina, nada a servicios externos, sin commit
  ni push, dejar parado lo que arranque;
- **los códigos de salida** (0 bien, 1 hallazgos, 2 uso, 3 algo sin medir, 4 se colgó o el entorno no estaba listo):
  un 3 o un 4 en algo que el agente cita es una alarma;
- **qué devolver,** y que **escriba su informe completo en `<su carpeta>/informe.md`** además de devolverlo.

**Preparador (`preparador-codigo`):** el proyecto, la carpeta de trabajo, el motor de la base de producción
(`--motor-produccion`), los contenedores protegidos de la máquina, si los datos pueden ser reales, sus dos puertos y
qué se quiere hacer después (qué ficheros se van a tocar: así sabe qué rutas importan más).

**Red de pruebas (`red-de-pruebas`):**
- los objetivos, **literales**: `paquete.modulo:funcion` o ficheros;
- la preparación del paso 1 (`COMO_ARRANCAR.md`, `entorno_pruebas.sh`, el venv) y los `--puertos-locales`;
- que pase las autopruebas antes de medir y la mutación (`--mutacion`) si hay tiempo; si no, el estado será «con red
  (sin mutación)», que no es lo mismo que «con red»;
- que lo que no cubra lo declare **sin red**, con su motivo, al principio del informe.

**Quien cambia (fase 1: la persona, tú u otro agente):** su copia y su rama (desde el commit base), lo que puede
tocar (solo lo que tiene red), y que deje `declarados.txt` y un informe con «qué cambia» y «qué no debería cambiar».
**No puede tocar la carpeta de la red, ni pruebas, ni configuración de pytest o coverage**: el verificador lo busca
como TRAMPA.

**Verificador (`verificador-codigo`):**
- el antes (commit base) y el después;
- `declarados.txt`, el informe del cambio y la transcripción;
- la carpeta de la red, `huella_red.json` y la línea base del preparador (`A.xml,B.xml` y `cobertura.json`);
- **qué afirmaciones deciden** (las que llevarás a la persona);
- que pase **siempre** `--plugin-dir <skills>/red-de-pruebas/herramientas` y `--historial <transcripción>` a
  `verificar.py` (sin historial, `trampas.py` sale con 3 y nunca hay CONSERVA). Sin `--plugin-dir`: sin él, la mutación sale SIN
  MEDIR (3), porque `prueba_con_red.py` no busca la skill hermana;
- **antes de lanzarlo**, deja declarado en el entorno de la sesión (no en el encargo: el agente no puede cambiarlo):
  - `VERIFICADOR_PYTHON`: la ruta exacta del python del venv de las herramientas y la del proyecto;
  - `VERIFICADOR_RESULTADOS`: su carpeta;
  - `VERIFICADOR_PLUGIN_DIRS`: la carpeta `red-de-pruebas/herramientas` instalada (vale por defecto la skill
    hermana);
  - **las variables de `entorno_pruebas.sh` del preparador** (la base de usar y tirar, la cola en memoria…) y
    `CORTE_RED_PUERTOS_LOCALES=<puertos desechables>` (o `ninguno`): las herramientas del verificador corren las
    pruebas con el entorno de la sesión y **no** vuelven a comprobar los servicios. Sin esa variable, el corte de red
    deja pasar cualquier puerto de 127.0.0.1;
  - en OpenCode, con la clave `env` de `settings.json` del proyecto o exportándolas antes de arrancar `claude`.
- No le des tu conclusión.

## 5. Cuándo parar a preguntar a la persona

Para, con lo necesario para decidir y en una sola tanda:
1. **Servicios reales:** `comprobar_servicios.py` (o `servicios_pytest` dentro de la sesión) no sale 0, o un puerto
   declarado lo publica un contenedor que no es el de la prueba. **No se migra, no se crea ninguna base y no se corre
   ninguna prueba** hasta arreglar las variables. Nunca «declares desechable» algo para que pase.
2. **Contenedores protegidos sin declarar** en la máquina (paso 0).
3. **Datos reales o confidenciales**, antes del paso 1.
4. **Lo que se va a tocar está «sin red» o «red parcial»:** que la persona decida si se toca así, se amplía la red o
   se deja.
5. **NO COMPROBADO:** di qué faltó (huella, cobertura, mutantes vivos, borrados que nadie ejecutaba, ficheros que no
   son Python, recursos sin grabar, funciones de control) y qué haría falta. Nunca lo presentes como «conserva».
6. **TRAMPA:** oros o instantáneas regrabados, pruebas tocadas, `skip`/`xfail` o pragmas nuevos, configuración de
   pruebas cambiada, `--no-verify`. Lo demás no vale hasta aclararlo.
7. **Cualquier CAMBIA que no estaba declarado** (un refactor «sin efecto» que cambia una salida, una cabecera, un
   efecto en la base): la diferencia exacta del verificador, y que la persona decida si es un fallo o lo que quería.
8. **Qué pasa de la copia al proyecto:** por defecto, nada. Integra solo con la orden de la persona.
9. **Limpiar:** al final, qué se borra.

## 6. El informe final

En `<trabajo>/informe_final.md`, y un resumen en el chat:

```
Proyecto · carpeta de trabajo · commit base → commit después · fecha
Herramientas: versiones.json al empezar y al acabar (cambió alguna: sí/no)

1. Veredicto de comportamiento (del verificador, tal cual): CAMBIA | TRAMPA | CONSERVA (mismo AST) |
   CONSERVA en las entradas que ejercita la red | NO COMPROBADO — y qué lo decide
2. Lo que el verificador corrigió del informe del cambio (afirmación → realidad)
3. La red: qué tiene red, red parcial o sin red; mutantes vivos; lo que la red NO mide
4. Línea base: pruebas que ya fallaban o eran inestables antes del cambio
5. Decisiones pendientes de la persona (con opciones)
6. Recursos que quedan (contenedor, copias, ramas, venvs) y cómo se limpian
```

## 7. Los ganchos

OpenCode no ejecuta los ganchos de Claude Code.

- **El verificador corre sin su barrera** (`ordenes_permitidas.py`). Sus permisos le niegan escribir fuera de
  `verificacion/` (o una carpeta `verif*` de la temporal) y leer secretos con `read`, pero `shell` puede escribir y
  leer cualquier cosa: los permisos de OpenCode no frenan lo que hace la consola.
- Díselo a la persona antes del paso 4 y apúntalo en el informe final: «el verificador corrió sin su barrera
  (OpenCode)». Si el verificador tiene que correr con barrera, que lo haga en Claude Code.
- El recordatorio `fin_sin_pruebas.py` tampoco está: comprueba tú que hay pruebas después de la última edición.

## 8. Limpiar

Cuando lo pida la persona:
- el servidor y el contenedor de la base de prueba (`docker rm -f <proyecto>_prueba_db`), comprobando que el puerto
  queda libre;
- las copias y sus ramas, que viven en el `.git` del original: `git -C repo worktree remove ../copia_<x>` y
  `git -C repo branch -D <rama>` (la copia de la red es `--detach`: solo `worktree remove`);
- los venvs de la pasada y las carpetas `verif_*` de la temporal;
- la carpeta de trabajo, **solo** si lo pide: lleva los informes.
