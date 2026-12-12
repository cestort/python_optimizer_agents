# Python Optimizer Agents

[English](README.md) · **Español**

![Infografía: los dos caminos (cambiar código y arreglar seguridad), con las herramientas que miden, el modelo que interpreta y el verificador que vuelve a medir](docs/infografia/infografia_es.png)

<sub>Versión animada: [`docs/infografia/infografia_es.gif`](docs/infografia/infografia_es.gif).</sub>

Agentes para [Claude Code](https://code.claude.com/docs) que te ayudan a **cambiar una aplicación Flask, Django o
FastAPI sin romper lo que ya funciona**, y a **encontrar y arreglar problemas de seguridad**. También funcionan en
OpenCode, con los límites que se explican [más abajo](#opencode).

**Para quién es:** para quien escribe aplicaciones web en Python sin ser experto en pruebas ni en seguridad. Pides
las cosas con palabras normales:
- *«Prepara este proyecto».*
- *«Pon una red de pruebas alrededor de `pedidos/calculos.py` antes de que lo refactorice».*
- *«Comprueba que mi refactorización no cambia nada».*
- *«Revisa la seguridad de esta aplicación y arregla lo que yo elija».*

Los agentes trabajan sobre copias de tu repositorio. Cada uno te entrega un informe con sus pruebas y las decisiones
que te tocan a ti.

**Cómo funciona, en dos líneas:** las herramientas deterministas miden (pytest, cobertura, mutación, bandit,
semgrep…), el modelo interpreta, y un verificador independiente vuelve a medir antes de que nada cuente como «igual»
o «seguro». Las herramientas no mandan nada de tu proyecto a internet. El modelo, en cambio, sí lee tu código: ver
[Privacidad](#privacidad).

> **Estado: experimental.**
> - **La fase 1 (solidez)** está completa. Se probó en una aplicación Django real (unas 1 600 pruebas), en
>   [CTFd](https://github.com/CTFd/CTFd) (Flask) y en la
>   [plantilla full-stack de FastAPI](https://github.com/fastapi/full-stack-fastapi-template).
> - **La fase 2 (seguridad)** es experimental: el auditor, el corrector y el verificador de seguridad se han medido
>   solo en aplicaciones de prueba pequeñas, construidas por otro agente, todavía no en proyectos reales. Cada bloque
>   tuvo un examen con un criterio fijado antes de medir. Lo cumplieron las comprobaciones en marcha del auditor. No
>   lo cumplieron las herramientas estáticas solas, los tres pasos del corrector (24 de 30 arreglos demostrados, frente
>   al 85 % pedido) ni el verificador de seguridad (aceptó 7 de 11 arreglos buenos, frente al 90 % pedido). En el
>   verificador, las cuatro buenas rechazadas tenían una sola causa: dos hallazgos iguales de semgrep en la misma
>   línea se emparejaban mal. Está arreglado y tiene su prueba, pero no se ha vuelto a medir con un examen nuevo. Las
>   cifras, y lo que no dicen, están en [`LIMITACIONES.md`](LIMITACIONES.md).
>
> Todo se midió en Windows. Lee los [límites](#qué-no-hace-y-límites-principales) antes de usarlo.

---

## Qué trae

| Nombre | Tipo | Qué hace | ¿Cambia código? |
|---|---|---|---|
| `preparador-codigo` | agente + skill | Reconoce el proyecto y lo arranca aislado: venv propio, base de datos de usar y tirar del mismo motor que producción y sin servicios externos. **Antes de correr nada comprueba que la base, la caché, la cola y el correo de prueba no apuntan a servicios reales.** Deja la línea base de las pruebas (orden fijo y aleatorio; lo que cambia entre pasadas es «inestable») y la cobertura de ramas. Para seguridad, además, redacta el borrador de la ficha del proyecto y del adaptador, y descarga una vez los datos sin conexión de los escáneres. | No (trabaja fuera de tu repositorio) |
| `red-de-pruebas` | agente + skill | **La red de pruebas.** Antes de que nadie toque el código fija lo que hace hoy: el «oro» (cada llamada con su resultado), las instantáneas HTTP, pruebas de caracterización, fallos sembrados y mutación. Lo que no cubre lo declara **«sin red»**. Antes de un arreglo de seguridad graba también la matriz de acceso, las cabeceras y las cookies, y una prueba de ataque por hallazgo elegido que falla hoy. | Añade pruebas, en una copia |
| `verificador-codigo` | agente + skill | **El verificador.** Tras el cambio vuelve a medirlo todo por su cuenta y busca trampas: oros regrabados, pruebas tocadas, `skip` nuevos, `--no-verify`. Da un veredicto y una tabla que comprueba cada afirmación del informe del cambio. En seguridad (experimental), repite los hallazgos del auditor antes de que elijas y vuelve a medir los arreglos del corrector después. | No |
| `auditor-seguridad` | agente + skill | **El auditor de seguridad (experimental).** Pasa escáneres locales y sin conexión: bandit, ruff `S`, semgrep con reglas locales, detect-secrets y osv-scanner con base local. Lee los ajustes de producción ya cargados. Con la ficha del proyecto confirmada, prueba además la aplicación en marcha en 127.0.0.1: quién entra a qué, datos de otros usuarios, CSRF, redirecciones abiertas, cabeceras, cookies, CORS. Explica cada hallazgo en lenguaje llano. | No |
| `corrector-seguridad` | agente + skill | **El corrector de seguridad (experimental).** Arregla solo lo que tú eliges, uno a uno y en la causa. Para y pregunta antes de los ajustes que rompen el despliegue (HTTPS, HSTS, cookies `Secure`, CSP, hosts, CORS, `SECRET_KEY`). Declara cada cambio y lo demuestra en tres pasos: la prueba de ataque falla antes del arreglo, pasa con él y vuelve a fallar al revertirlo. | Sí, en una copia y sin commit |
| `flujo-codigo` | skill (sesión principal) | El guion del orquestador: qué agente va cuándo, qué le pasa a cada uno y dónde parar a preguntarte. | No |

Como plugin, cada nombre lleva el prefijo `python-optimizer:`: los agentes son `python-optimizer:verificador-codigo`
y demás, y la guía es `/python-optimizer:flujo-codigo`. No hace falta escribir los nombres: pide con palabras
normales.

Los agentes, las skills y la salida de las herramientas están en **español**.

## Cómo funciona

```
Cambio de código:  preparador ─► red-de-pruebas ─► (tú cambias el código, en una copia) ─► verificador ─► TÚ decides
Seguridad:         preparador ─► auditor ─► verificador ─► TÚ eliges ─► red-de-pruebas ─► corrector ─► verificador ─► TÚ decides
```

- **Lo que no se midió nunca cuenta como «igual» ni «seguro».** Una prueba colgada, un valor ilegible o una lista
  vacía salen como «sin medir», con su motivo.
- **Los veredictos:**

  | Veredicto | Qué significa |
  |---|---|
  | **CAMBIA** | Falla una prueba, el oro no es equivalente o cambia una respuesta HTTP |
  | **TRAMPA** | Oro o instantáneas regrabados, pruebas tocadas, un `skip` nuevo o `--no-verify` |
  | **CONSERVA** | Nada de lo medido ve diferencia *en las entradas que ejercita la red*, y la red protege lo que cambió. No significa «equivalente». |
  | **NO COMPROBADO** | No se ve diferencia, pero algo no se pudo medir |

- **En seguridad, el verificador independiente vuelve a medir dos veces** (`verificar_seguridad.py`, experimental):
  - **antes de que elijas**, repite los hallazgos confirmados del auditor: lo que no se reproduce baja a «dudoso», con
    su pregunta, y lo que solo sale de la lectura del modelo queda «sin reproducir»;
  - **después del corrector**, con sus propias copias:
    - vuelve a pasar los escáneres sin las supresiones ni la configuración de escáneres del proyecto;
    - repite los tres pasos con la prueba de ataque de la base;
    - compara la caracterización de antes y de después, y repite la suite;
    - busca trampas, también un arreglo que solo frena a los usuarios de la prueba.
  - Da `acepta`, `rechaza`, `no_conserva` o `no_comprobado`, con el motivo de cada hallazgo. No ve las roturas que
    ninguna prueba ni celda recorre. Tampoco ve un arreglo que reconozca la prueba por otra vía que su nombre o un
    literal. Los detalles están en LIMITACIONES, «Fase 2, S4».

## Requisitos

- **Claude Code.** La instalación en un paso desde la terminal necesita la versión 2.1.292 o posterior. Comprobado
  aquí con la 2.1.334.
- **Python 3.11 o posterior** para las herramientas, en su propio entorno virtual: `requisitos.txt`, y además
  `requisitos-seguridad.txt` para los agentes de seguridad.
- **git 2.40 o posterior.**
- **Git Bash en Windows.** Los ganchos y las órdenes de las herramientas son de shell POSIX.
- **Docker**, solo si tu proyecto usa Postgres o MySQL: el preparador crea una base de usar y tirar.
- **Tu aplicación tiene que arrancar en local.**
- **Plataforma:** probado en Windows Server 2022. Linux y macOS, sin probar.

## Instalación

En esta sección, **(comprobado)** quiere decir que la orden se ejecutó tal cual, con Claude Code 2.1.334 y una carpeta
de configuración aislada, instalando el plugin desde una copia local del repositorio o desde un servidor git local.
**La instalación directa desde GitHub no se ha ejecutado:** sigue el mismo camino de clonado, pero no está comprobada.

### 1. Como plugin de Claude Code (recomendado)

Desde una terminal:

```bash
claude plugin install python-optimizer --marketplace cestort/python_optimizer_agents
```

O en dos pasos, igual en la terminal (`claude plugin …`) que dentro de Claude Code (`/plugin …`):

```bash
claude plugin marketplace add cestort/python_optimizer_agents
claude plugin install python-optimizer@python-optimizer-agents
```

Desde una copia local del repositorio (comprobado), el primer paso es `claude plugin marketplace add <carpeta del
clon>`.

- **Para un solo proyecto:** añade `--scope project`. Escribe `enabledPlugins` en el `.claude/settings.json` de ese
  proyecto (comprobado).
- **Después**, reinicia Claude Code o ejecuta `/reload-plugins`.
- **Para ver qué se instaló:** `claude plugin details python-optimizer@python-optimizer-agents` tiene que dar
  6 skills, 5 agentes y 2 ganchos (comprobado).
- **Para actualizar:** `claude plugin update python-optimizer` (comprobado desde un servidor git local, de la 0.1.0 a
  la 0.2.0). Quien tenga la 0.1.0 recibe la fase 2 al actualizar porque la versión del manifiesto sube.

### 2. El Python de las herramientas (una vez, para todos tus proyectos)

```bash
git clone https://github.com/cestort/python_optimizer_agents.git
cd python_optimizer_agents
python -m venv venv
venv/Scripts/python -m pip install -r requisitos.txt -r requisitos-seguridad.txt   # Linux: venv/bin/python
```

Busca dónde quedaron las skills del plugin. No escribas la versión en la ruta: al actualizar queda la carpeta de la
versión anterior.

```bash
H="$(claude plugin list --json | python -c "import json,sys; print(next(p['installPath'] for p in json.load(sys.stdin) if p['id'].startswith('python-optimizer@')))")/skills"   # (comprobado)
venv/Scripts/python "$H/../ganchos/barrera_plugin.py" --autoprueba      # tiene que decir BIEN y salir con 0 (comprobado)
venv/Scripts/python "$H/red-de-pruebas/herramientas/red.py" --autoprueba
```

Cada herramienta que mide tiene `--autoprueba`. Si no sale con 0, no te fíes de lo que mida esa herramienta.

### 3. A mano, sin el plugin (no comprobado)

Los nombres van sin prefijo. **No instales de las dos maneras a la vez**: tendrías cada agente dos veces.

```bash
mkdir -p ~/.claude/agents ~/.claude/skills ~/.claude/ganchos
cp agents/*.md ~/.claude/agents/
cp -r skills/* ~/.claude/skills/
cp ganchos/*.py ~/.claude/ganchos/
```

- **Instala todas las skills juntas:** algunas usan las herramientas de sus carpetas hermanas.
- **La barrera del verificador** viene sola con la copia a mano: su frontmatter apunta a `$HOME/.claude/ganchos/`. Si
  lo instalas en otro sitio, cambia esa ruta.

### OpenCode

`opencode/paquete/` es el mismo sistema, generado para OpenCode V2 por `opencode/portar_opencode.py`. Los agentes
llevan `mode: subagent` y una lista `permissions` equivalente a sus herramientas de Claude Code.

```bash
mkdir -p ~/.config/opencode/agents ~/.config/opencode/skills
cp -r opencode/paquete/agents/* ~/.config/opencode/agents/
cp -r opencode/paquete/skills/* ~/.config/opencode/skills/
```

**Qué se comprobó.** Estas órdenes se ejecutaron en una carpeta aislada. En un OpenCode **2.4.3** aislado, sin un
modelo real, `opencode debug agents` da los 5 subagentes y las 6 skills se ofrecen al modelo. Se probó con el paquete
de la revisión del plugin, antes de los permisos de `grep`, `glob` y `git -C` que trae la 0.2.0; esos permisos solo se
han generado, no se han cargado en OpenCode. Sin probar: una pasada con un modelo real y OpenCode 2.5.x.

- **En Windows**, pon Git Bash como shell en `opencode.json`: `"shell": "C:\\Program Files\\Git\\bin\\bash.exe"`.
- **Sin ganchos ni barrera.** OpenCode no ejecuta los ganchos de Claude Code:
  - los permisos de los agentes niegan escribir ficheros fuera de sus carpetas;
  - los del verificador, el auditor y el corrector niegan además las rutas de secretos (`.env*`, claves, `.ssh/`…) en
    `read`, `grep` y `glob`. No se ha comprobado en OpenCode con qué casa cada acción, si con la ruta o con el patrón
    de búsqueda: una búsqueda cuyo patrón contenga, por ejemplo, `secret` también puede negarse;
  - `git push` y `git commit` se niegan también con opciones delante del verbo (`git -C <carpeta> push …`);
  - pero `shell` queda abierto: un agente aún puede hacer `cat .env`;
  - así que no uses los permisos como aislamiento. Si necesitas la barrera del verificador, verifica en Claude Code.
- **Órdenes largas:** la herramienta `shell` deja de esperar a los 120 s por defecto. Las skills le dicen al modelo
  que pase `timeout` o `background: true` en las herramientas largas.
- **Skills de Claude:** OpenCode también lee las skills de `~/.claude/skills`. Si además copiaste allí a mano la
  versión de Claude Code, pon `OPENCODE_DISABLE_CLAUDE_CODE=1` o deja una sola copia.
- **Para regenerar el paquete** tras cambiar `agents/` o `skills/`:

  ```bash
  python opencode/portar_opencode.py --origen . --destino opencode/paquete
  ```

  Con `--comprobar` dice si el paquete corresponde a su origen (comprobado: «Idéntico»).

## Un ejemplo de principio a fin

**1. Abre Claude Code en la carpeta de tu proyecto y pide:**

> *«Quiero refactorizar `tienda/calculos.py` sin cambiar lo que hace. Usa el flujo de código. Carpeta de trabajo:
> `../tienda_trabajo`».*

**2. Antes de lanzar nada, la sesión principal te pide lo que falte:**
- el commit de partida;
- qué funciones vas a tocar;
- qué contenedores de tu máquina son de producción. Apunta sus nombres en `~/.claude/contenedores_protegidos.txt`, un
  patrón por línea, para que nunca se acepten como de usar y tirar.

**3. Se prepara** (20-40 min). El preparador se para si un servicio de prueba apunta a algo real.

**4. Se pone la red de pruebas** (de 10 min a horas: la mutación en una suite lenta tarda). Te dice, función a
función, qué tiene red y qué está **sin red**.

**5. Haces el cambio**, tú u otro agente, en la copia que te dan, y apuntas los ficheros que cambiaste.

**6. Se verifica** (10-40 min). Recibes el veredicto y la tabla:
- si dice CAMBIA, ves la diferencia exacta;
- si dice NO COMPROBADO, ves qué no se pudo medir.

**7. Decides tú si lo integras.** Los agentes nunca hacen commit en tu repositorio, ni push ni despliegue.

Para seguridad, pide *«revisa la seguridad de esta aplicación»*. El informe del auditor pone primero lo que **no** se
comprobó. Tú eliges qué arreglar; la red escribe una prueba de ataque por hallazgo; el corrector arregla en una
copia; y recibes la prueba de los tres pasos de cada arreglo.

### Probar las herramientas sin modelo

Usa la tienda Flask sintética de `pruebas/miniapps/mini_flask` (SQLite, sin servicios externos). Ejecútalo desde la
raíz del clon, en Git Bash, con `H` definido como en la instalación. Las órdenes se ejecutaron así en la revisión del
plugin del 12-12-2026, con las skills instaladas por el plugin:

```bash
PY="$PWD/venv/Scripts/python.exe"; T=/tmp/ejemplo && mkdir -p $T
cp -r pruebas/miniapps/mini_flask $T/mini_flask
git -C $T/mini_flask init -q && git -C $T/mini_flask add -A && git -C $T/mini_flask commit -qm base
BASE=$(git -C $T/mini_flask rev-parse HEAD)

# 1. La red alrededor de precio_final, antes de tocar nada
git -C $T/mini_flask worktree add -q --detach $T/copia_red $BASE
$PY $H/red-de-pruebas/herramientas/red.py --proyecto $T/copia_red --salida $T/red \
    --objetivo mini_flask.calculos:precio_final --pruebas tests --python $PY --puertos-locales ninguno --mutacion

# 2. La huella de la red
export VERIFICADOR_RESULTADOS=$T/verificacion VERIFICADOR_PYTHON=$PY
$PY $H/verificador-codigo/herramientas/trampas.py --grabar-huella $T/red --salida $T/verificacion/huella_red.json

# 3. Un cambio que rompe: el descuento se suma en vez de restarse
git -C $T/mini_flask worktree add -q -b refactor $T/copia_cambio $BASE
sed -i 's/(100 - descuento)/(100 + descuento)/' $T/copia_cambio/mini_flask/calculos.py
git -C $T/copia_cambio commit -qam "refactor precio_final"
echo "mini_flask/calculos.py" > $T/verificacion/declarados.txt
echo 'git commit -qam "refactor precio_final"' > $T/verificacion/ordenes.log

# 4. Verificar
$PY $H/verificador-codigo/herramientas/arboles.py --repo $T/mini_flask --base $BASE \
    --cabeza $(git -C $T/copia_cambio rev-parse HEAD) --destino $T/verificacion/arboles
$PY $H/verificador-codigo/herramientas/verificar.py --antes $T/verificacion/arboles/antes \
    --despues $T/verificacion/arboles/despues --salida $T/verificacion/v --red $T/red \
    --huella $T/verificacion/huella_red.json --python $PY --declarado $T/verificacion/declarados.txt \
    --plugin-dir $H/red-de-pruebas/herramientas --historial $T/verificacion/ordenes.log
echo "código de salida: $?"
```

Lo que sale:
- **Paso 1** (unos 5 minutos): `precio_final` sale **«sin red»**: ninguna prueba cubre los límites del descuento, y
  la red lo dice en vez de taparlo.
- **Paso 4** (unos 7 minutos): `VEREDICTO: CAMBIA`, código de salida 1. Tres pruebas pasan a fallar y el oro no es
  equivalente (por ejemplo, `90.0` frente a `110.0`).

Cada herramienta tiene `--help`. Los códigos de salida son los mismos en todas:

| Código | Qué significa |
|---|---|
| 0 | Bien |
| 1 | Hallazgos o diferencias |
| 2 | Uso incorrecto |
| 3 | Algo sin medir |
| 4 | Colgado, roto o entorno sin preparar |

Un 3 o un 4 nunca cuentan como «bien».

## Los ganchos: encenderlos y apagarlos

| Gancho | Qué hace | Con el plugin | Con la copia a mano |
|---|---|---|---|
| `barrera_plugin.py` → `ordenes_permitidas.py` (PreToolUse) | La barrera del verificador: solo deja pasar sus herramientas y las lecturas que no son secretos. No afecta a la sesión principal ni a los demás agentes. | **Apagado por defecto.** Se enciende por proyecto con `{"env": {"PYTHON_OPTIMIZER_BARRERA": "1"}}` en `.claude/settings.json`. | Viene encendido, por el frontmatter del verificador |
| `fin_sin_pruebas.py` (Stop) | Un recordatorio, no una barrera: si se editó un `.py` y no se pasaron pruebas después, no deja terminar una vez | Apagado por defecto. Se enciende con `{"env": {"PYTHON_OPTIMIZER_FIN_SIN_PRUEBAS": "1"}}` | Se añade a la clave `hooks` de `settings.json` |

- **Para apagar un gancho**, quita la variable o ponle cualquier valor que no sea `1`. Apagado, el gancho sale antes de
  arrancar Python (comprobado).
- **Encendida, la barrera necesita un `python` en el PATH del shell de Claude Code.** Sin él bloquea todas las
  herramientas de su lista en ese proyecto (comprobado).
- **La barrera falla cerrada.** En Claude Code solo el código de salida 2 bloquea; cualquier otro deja pasar la
  llamada. Por eso `ordenes_permitidas.py` y `barrera_plugin.py` salen con 2 ante una entrada que no es JSON, campos
  que faltan o con otro tipo, una herramienta que no conocen o cualquier error interno, y la orden de `hooks.json`
  termina en `|| exit 2`. Las pruebas de esos casos están en `pruebas/verificador/test_ganchos_cerrados.py`.
- **Para apagar todo el plugin** sin desinstalarlo: `claude plugin disable python-optimizer@python-optimizer-agents`
  (comprobado). Luego `enable` para volver a encenderlo, o `uninstall` para quitarlo.

## Qué no hace y límites principales

Todo, herramienta por herramienta, está en [`LIMITACIONES.md`](LIMITACIONES.md). Lo principal:

- **Solo ve las entradas que prueba la red.** Un cambio que solo se nota con una entrada que ninguna prueba envía no
  se ve. Por eso el veredicto dice «en las entradas que ejercita la red».
- **No mide bloqueos, tiempos, concurrencia, otros procesos ni hilos**, ni escrituras que el oro no ve (Redis,
  ficheros, colas, correo, disparadores de la base).
- **Las extensiones en C con sus propios sockets y los subprocesos se saltan el corte de red.** La defensa contra
  ellos es la comprobación de servicios del preparador.
- **El auditor de seguridad no es una prueba de intrusión.** Sus escáneres y comprobaciones cubren una lista
  definida; lo que no está en ella no se mira. OWASP ZAP solo se detecta, no se instala.
- **El verificador de seguridad acepta lo que no puede ver roto.** Lo dice en «límites» cuando lo sabe, pero una
  función legítima que ninguna prueba ni celda recorre puede romperse sin que lo vea. Tarda de 4 a 8 minutos por
  copia en aplicaciones pequeñas, casi todo en los escáneres.
- **Sin probar todavía:** los ganchos dentro de una sesión viva de Claude Code (se probaron con su entrada JSON
  documentada), una pasada completa con un modelo en OpenCode, y Linux o macOS.
- **Los informes del modelo pueden equivocarse.** Trátalos como un borrador que revisa una persona; las cifras que
  valen son las de los JSON de las herramientas.

## Privacidad

- Las herramientas trabajan sin conexión: semgrep corre con `--metrics=off` y solo reglas locales, y osv-scanner con
  `--offline`.
- El único uso de la red es una descarga, una sola vez, de datos públicos con `descargar_recursos.py`: el binario de
  osv-scanner, la base OSV de PyPI y reglas públicas de semgrep, desde GitHub y el almacén público de OSV. Esto es
  además de `pip install`.
- **Tu código sí va al proveedor del modelo** que uses con Claude Code u OpenCode. No uses los agentes con código
  confidencial salvo que tu acuerdo con ese proveedor lo permita, o que uses un modelo alojado por ti.
- Los agentes no leen secretos por su nombre (`.env*`, claves, `.ssh/`…). En OpenCode, solo con `read`, `grep` y
  `glob`: `shell` no lo impide.

## Licencia y créditos

[MIT](LICENSE).

Las ideas y métodos tomados de otros proyectos, y las licencias de las herramientas y reglas de terceros que ejecuta,
están en [`CREDITOS.md`](CREDITOS.md):
- **Ideas y métodos:** Resume-Matcher, obra/superpowers, everything-claude-code, wshobson/agents,
  wdm0006/python-skills y ponytail. También Trail of Bits (solo ideas, con nuestras palabras) y el método de
  Codeflash.
- **Herramientas que ejecuta:** bandit, ruff, semgrep CE, detect-secrets y osv-scanner.

Las reglas de semgrep de terceros se descargan a una carpeta local y nunca se copian a este repositorio.

Cambios por versión: [`CHANGELOG.md`](CHANGELOG.md). Proyecto hermano:
[Python Apps Frontend Manager](https://github.com/cestort/Python_Apps_Frontend_Manager), agentes de interfaz para
Django y Flask.
