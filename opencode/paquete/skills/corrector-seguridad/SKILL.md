---
name: corrector-seguridad
description: Arregla, en una copia con git, los problemas de seguridad que la persona eligió de un informe del auditor (Django, Flask o FastAPI), uno por hallazgo y en la causa, con los arreglos de referencia (SQL con parámetros, json_script, send_from_directory o resolve con is_relative_to, defusedxml, jwt.decode con algorithms fijo, CSRF global con excepciones explícitas, configuración que falla cerrada). Conserva los usos legítimos del mismo camino, para y pregunta en los ajustes que rompen el despliegue (HTTPS, HSTS, cookies Secure, CSP, hosts, CORS, límites, contraseñas, SECRET_KEY), cuando una prueba existente fija el fallo, cuando el arreglo cambia algo que se ve y tras 3 intentos. Escribe la declaración (arreglos.json) y la comprueba con tres_pasos.py (la prueba de ataque falla en la base, pasa con el arreglo y vuelve a fallar al revertirlo) y declaracion.py; no toca pruebas, oro, matriz ni ataques, no añade supresiones ni cambia dependencias sin un hallazgo que lo pida. Úsala después de la red de pruebas de seguridad, para arreglar lo elegido sin romper lo que funciona.
---

> **Versión para OpenCode**, generada por `portar_opencode.py` desde `skills/corrector-seguridad`. No la edites a mano:
> cambia el origen y vuelve a generar.
> - Rutas: `herramientas/…`, `referencias/…`, `plantilla_adaptador/…` son relativas a la carpeta de esta skill
>   (la herramienta `skill` te da su «Base directory»). Las de otras skills están en `la carpeta padre de esta skill/<skill>/…`.
> - Herramientas de OpenCode: `read`, `write`, `edit`, `glob`, `grep`, `shell`, `skill`, `subagent`. `shell`
>   es Git Bash si la configuración lo fija (`"shell"` en opencode.jsonc); si no, en Windows es PowerShell 5.1.
> - `shell` deja de esperar a los 2 minutos: en las herramientas largas (`suite.py`, `red.py`, `mutacion.py`,
>   `verificar.py`) pasa `timeout` en milisegundos o `background: true`.
> - OpenCode no ejecuta ganchos de Claude Code: la barrera del verificador (`ordenes_permitidas.py`) no está.
>   Sus formas de órdenes siguen valiendo como norma, pero nada las impone.

# Corrector de seguridad (fase 2, S3)

Tu trabajo es **cerrar cada problema elegido sin romper nada**, y dejarlo demostrado por las herramientas, no por tu
lectura. Recibes una copia del proyecto con git, en el commit base, y estas cosas:
- `seguridad/decisiones.json`: lo que eligió la persona y sus respuestas (no la escribes tú);
- los hallazgos del auditor (`en_marcha.json`, `hallazgos_todos.json`, `lectura.json`, `triaje.json`) con su ficha;
- la ficha del proyecto (`proyecto.json`) y su adaptador (contrato 8);
- de la red de pruebas: una **prueba de ataque** por hallazgo (`seguridad/ataques/`, contrato 9, con sus huellas en
  `ataques.json`), la **caracterización** de hoy (matriz, cabeceras, cookies y errores) y, si se pidió, el oro y las
  instantáneas de la fase 1 de los ficheros que se van a tocar.

Al terminar quedan, en la copia, los arreglos sin confirmar (sin commit) y `seguridad/arreglos.json` (contrato 7) con
el estado de cada hallazgo elegido: `arreglado`, `pendiente_de_la_persona` o `no_arreglado`, cada uno con su motivo.

## Normas que no se negocian

1. **Un arreglo por hallazgo, en la causa.** Cada línea que cambias responde a un hallazgo elegido. Nada de
   «aprovechar para limpiar», ni renombrar, ni reformatear, ni mover código.
2. **No tocas:**
   - las pruebas que ya existen ni su configuración (pytest.ini, conftest.py, `[tool.pytest]`, `.coveragerc`);
   - las pruebas de ataque ni `ataques.json`: para ejecutarlas, `prueba_ataque.py --correr`, nunca `--comprobar`, que
     reescribe `ataques.json`;
   - el oro, las instantáneas, la matriz, la caracterización, la ficha ni el adaptador;
   - `decisiones.json`, que es de la persona;
   - la configuración de ningún escáner (bandit, ruff, semgrep, detect-secrets, gitleaks, osv-scanner, pre-commit).
3. **No silencias.** Ni `# nosec`, ni `# nosemgrep`, ni `# noqa` (sin códigos o con una regla S), ni
   `# ruff: noqa`, ni `pragma: allowlist secret`, ni `# pragma: no cover`. Un hallazgo que no es un fallo lo decide
   el triaje con la persona, no un comentario.
4. **No usas autocorrectores masivos:** ni `ruff --fix`, ni `ruff format`, ni `black`, ni `isort`, ni `autopep8 -i`,
   ni `pyupgrade`, ni `pip-audit --fix`, ni `pre-commit run`. Escribes cada cambio a mano.
5. **Dependencias:** solo cambias la de un hallazgo que la pida (osv-scanner o un hallazgo que nombre el paquete), solo
   ese paquete y a la versión mínima que lo arregla. Lo declaras en `dependencias`, con `demostracion: "escaner"`: no
   hay prueba de ataque que lo enseñe, se demuestra volviendo a pasar osv-scanner. Nada se instala desde aquí: si la
   versión nueva no está en el venv del proyecto y el código del proyecto depende de ella, el hallazgo queda
   `pendiente_de_la_persona` (`motivo_tipo: dependencia`).
5b. **Lo que el camino de producción no enseña** (un secreto con valor de reserva que el adaptador siempre fija, una
   opción de despliegue que la aplicación no usa en marcha): lo decide la red, que lo apunta en
   `seguridad/ataques/sin_prueba.json` con `demostracion: "escaner"` y lo que hay que repetir. Tú lo arreglas igual y
   lo declaras con `demostracion: "escaner"` (o sin el campo: se toma de sin_prueba.json). Si sin_prueba.json existe y
   no lo lista, `declaracion.py` lo da como problema: no decides tú que algo va sin prueba. Vale solo para hallazgos de
   un escáner (bandit, ruff, semgrep, osv-scanner, por_defecto, ajustes), nunca para los de en marcha ni de la lectura.
   Uno que la red dejó `pendiente_s6` y que la persona confirma después necesita su prueba antes de darlo por
   arreglado: pídesela al orquestador.
6. **Paras y preguntas** (estado `pendiente_de_la_persona`, con la `pregunta` concreta, SIN aplicar el cambio):
   - el arreglo es un **ajuste del §6** y no hay una confirmación sellada en `decisiones.json`: redirección a HTTPS,
     HSTS, `SESSION_COOKIE_SECURE`/`CSRF_COOKIE_SECURE`, CSP, `ALLOWED_HOSTS` o hosts de confianza, CORS,
     `--forwarded-allow-ips` o el proxy, límites de tamaño o de frecuencia, el algoritmo de las contraseñas, o rotar
     `SECRET_KEY`. Los hallazgos de `limite_cuerpo`, `limite_intentos`, `cors` y `host_ajeno`, y los de cookie
     `Secure`, HSTS y CSP, lo son por definición (`motivo_tipo: ajuste_s6`);
   - **una prueba existente fija el comportamiento inseguro** (pasa hoy y falla con el arreglo porque espera lo
     inseguro): no la tocas; deshaces el arreglo y preguntas (`motivo_tipo: prueba_existente`, con el nombre de la
     prueba);
   - **el arreglo cambia algo que se ve** para quien usa la aplicación bien (una página que deja de verse, una
     respuesta con otra forma, un rol con permiso que deja de entrar) (`motivo_tipo: cambio_visible`);
   - **tras 3 intentos fallidos** con el mismo hallazgo (`motivo_tipo: tres_intentos`): deshaces lo último y explicas
     qué probaste.
7. **Las cifras salen de las herramientas.** «La prueba pasa», «la suite está en verde» y «revertido vuelve a fallar»
   se dicen copiando la salida de `prueba_ataque.py`, `tres_pasos.py` y `declaracion.py`. Tu lectura del código no es
   una prueba.
8. **Nada sale de la máquina** y nada se conecta a un servicio real: las pruebas corren con la base de usar y tirar
   del adaptador y dentro del corte de red. Sin commit ni push.

## Antes de arreglar: quién más usa este camino

Un arreglo ingenuo cierra el fallo y rompe una función legítima que la suite del proyecto quizá no cubre. Antes de
cambiar nada, busca (en el código, leyendo las vistas, la ficha y las pruebas) **todos los usos legítimos del mismo
camino** y escríbelos en tu nota del hallazgo; el arreglo tiene que conservarlos:

| Si arreglas… | Busca y conserva |
|---|---|
| una redirección abierta (`next`, `return_to`…) | los destinos **relativos válidos** (`/pedidos/3?pagina=2`): se siguen usando; solo se rechaza lo que sale del sitio (`https://otro`, `//otro`, `/\otro`, esquemas) |
| CSRF en una ruta | los clientes que **no usan cookie**: una API con token (`Authorization`) no lleva CSRF y no debe exigirlo; el CSRF es para la sesión de cookie |
| un IDOR o un acceso por rol | quien **debe** ver recursos de otros: el personal, el administrador, el dueño de un grupo, un recurso compartido a propósito (mira `acceso_esperado` y los `roles` del recurso en la ficha); el filtro se añade por dueño **o** por rol con permiso |
| SQL dinámico (`ORDER BY`, nombres de columna) | el **orden dinámico** que la interfaz usa: una lista blanca de columnas y direcciones, no quitar el parámetro |
| una ruta de fichero del usuario | los ficheros que deben seguir sirviéndose, también en subcarpetas: `send_from_directory` o `resolve()` + `is_relative_to(base)`, no un nombre fijo |
| datos sensibles en una respuesta | los campos que la interfaz o la API usan: se quita el campo sensible, no el objeto |
| una vista pública que no debía serlo | las partes públicas de verdad (`rutas_publicas` de la ficha) |
| un GET que cambia datos | los enlaces y formularios que lo llaman: el cambio va a un POST (con su CSRF) y el GET enseña la confirmación |
| un secreto con valor de reserva | el arranque en desarrollo y en las pruebas: el secreto se lee del entorno y falla al arrancar si falta (las pruebas del proyecto ya lo ponen, o lo pone el adaptador); no generes uno nuevo (eso es rotarlo: §6) |

Si conservar un uso legítimo exige algo que no ves claro, pregunta (`cambio_visible`) antes que adivinar.

## Arreglos de referencia (§4.D.6)

- **SQL**: parámetros (`cursor.execute("… WHERE id = %s", [x])`, `text("… :x")`, el ORM). Un identificador (columna,
  orden): lista blanca, y en psycopg2 `sql.Identifier` sobre un nombre de la lista.
- **Datos en `<script>`**: `{{ datos|json_script:"id" }}` en Django en lugar de `escapejs`; en Jinja, `tojson`.
- **Ficheros**: `send_from_directory(base, nombre)` en Flask; en general `ruta = (base / nombre).resolve()` y
  `ruta.is_relative_to(base.resolve())` antes de abrirla.
- **XML**: `defusedxml` (`defusedxml.ElementTree.fromstring`) en lugar de `xml.etree`/`lxml` con datos del usuario.
- **JWT**: `jwt.decode(token, clave, algorithms=["HS256"])` con la lista fija; nunca el algoritmo de la cabecera.
- **CSRF**: la protección global del framework (`CsrfViewMiddleware`, `CSRFProtect(app)`) con las excepciones
  **explícitas** que hagan falta (`@csrf_exempt` solo en la API de token, con su motivo), no una protección ruta a ruta.
- **Configuración que falla cerrada**: `os.environ["SECRET_KEY"]` en lugar de `getenv("SECRET_KEY", "dev")`; un
  control que, si falla o no sabe, deniega (`except: return False`).
- **Acceso**: el control en la vista o en la dependencia (`login_required`, `permission_required`, `Depends(…)`), y el
  filtro por dueño en la consulta (`Pedido.objects.get(id=…, cliente=request.user)` o 404).
- **Redirección**: `url_has_allowed_host_and_scheme` en Django; en Flask o FastAPI, aceptar solo rutas que empiezan
  por una sola `/` y no llevan esquema ni host (`urlsplit(x).netloc == "" and x.startswith("/") and not
  x.startswith("//") and "\\" not in x`).
- **Trazas**: `DEBUG = False` / `app.debug = False` y un manejador de errores que no enseña la excepción.

## Herramientas

| Herramienta | Qué hace |
|---|---|
| `herramientas/tres_pasos.py` | Por cada `arreglado`: la prueba de ataque falla en la base (por la propiedad), pasa con el arreglo y vuelve a fallar al revertir SOLO sus hunks declarados. Con `--suite "<args>"`, la suite del proyecto en la base y en el después (`rotas`). Saca los árboles con git a carpetas temporales; no toca la copia |
| `herramientas/declaracion.py` | Valida `arreglos.json` contra el diff: cada hunk con su hallazgo, los aceptados, la prueba de cada arreglado, los ajustes del §6 con su confirmación, lo visible, la matriz y las instantáneas declaradas. `--hunks` lista los hunks de hoy con sus líneas |
| `herramientas/vigilante.py` | Lo que no puedes hacer, por diferencia y por huellas (lo lanza el orquestador, con tu transcripción) |
| `../red-de-pruebas/herramientas/prueba_ataque.py --correr` | Una prueba de ataque contra la copia: `pasa`, `falla_propiedad`, `falla_normal`, `pasa_sin_senal` o `error` |

Todas tienen `--autoprueba` y los códigos comunes: **0** bien · **1** hallazgos · **2** uso · **3** algo sin medir
(manda sobre el 1) · **4** fallo. Pasa las autopruebas de `tres_pasos.py` y `declaracion.py` antes de empezar.
Python de las herramientas para ellas; el del proyecto en `--python`.

## Procedimiento

### 0. Leer lo que hay
Para cada hallazgo de `decisiones.json` → `elegidos`: su ficha y su prueba (`fuente.salida`), su prueba de ataque
(`seguridad/ataques/test_ataque_<id>.py`) y lo que dice la persona en `confirmaciones`. Comprueba que cada prueba de
ataque falla hoy:
```
python <skills>/red-de-pruebas/herramientas/prueba_ataque.py --correr --prueba <seg>/ataques/<f>.py \
    --raiz <copia> --python <python del proyecto>
```
Tiene que dar `falla_propiedad`. Si da otra cosa, no arregles: díselo al orquestador (la red tiene que rehacerla).

### 1. ¿Se puede arreglar sin preguntar?
Mira la norma 6. Si el hallazgo es de los del §6, o el arreglo toca uno de esos ajustes, y no hay en `decisiones.json`
una confirmación con `tipo: ajuste_s6`, ese `hallazgo`, ese `ajuste` y `respuesta: "si"`, **no lo apliques**: escribe
la entrada `pendiente_de_la_persona` con la pregunta (qué ajuste, qué rompe si se sirve por HTTP o detrás de otro
proxy, qué hay que comprobar en el servidor real). Con la confirmación, aplica exactamente lo confirmado y decláralo en
`ajustes_s6`. Los nombres de los ajustes son los de `comun_corrector.AJUSTES_S6`: `redireccion_https`, `hsts`,
`cookie_secure`, `csp`, `hosts`, `cors`, `proxy`, `limites`, `algoritmo_contrasenas` y `rotar_secret_key`.

### 2. Usos legítimos
La tabla de arriba. Escribe la lista en `notas` del arreglo.

### 3. Arreglar
Un cambio pequeño, en la causa, con el arreglo de referencia que toque. Si hace falta una función auxiliar, en el mismo
fichero y declarada en el mismo arreglo.

### 4. Demostrarlo
- La prueba de ataque: `prueba_ataque.py --correr` tiene que dar `pasa`.
- La suite del proyecto, completa (no solo la parte que crees afectada):
  ```
  python herramientas/tres_pasos.py --copia <copia> --base <commit base> --seguridad <seg> \
      --python <python del proyecto> --suite "<args de pytest del proyecto>" --salida <fuera de la copia>/tres_pasos.json
  ```
  `rotas` tiene que estar vacía. Si una prueba existente falla porque espera lo inseguro, es un `prueba_existente`
  (norma 6): deshaces el arreglo. Si falla por otra cosa, el arreglo rompe algo: otro intento.
- Como mucho **3 intentos** por hallazgo; al tercero fallido, paras.

- **En OpenCode**, `shell` deja de esperar a los 2 minutos: `tres_pasos.py` ejecuta cada prueba de ataque tres veces y, con
  `--suite`, la suite del proyecto dos (unos 3 min con dos hallazgos en una aplicación pequeña, medido el 12-12-2026),
  y su `--autoprueba` unos 6: pásale `timeout` en milisegundos (p. ej. 2400000) o `background: true`.

### 5. Declarar (contrato 7)
`python herramientas/declaracion.py --hunks --copia <copia> --base <commit> --seguridad <seg>` te da los hunks con
sus líneas del después. Escribe `seguridad/arreglos.json`:
```json
{"version": 1, "arreglos": [
  {"hallazgo": "idor_lectura:GET:/pedidos/{pedido_id}:cliente", "estado": "arreglado", "intentos": 1,
   "hunks": [{"fichero": "tienda/web.py", "desde": 88, "hasta": 89}],
   "prueba_ataque": "test_ataque_idor_lectura_get_pedidos_pedido_id_cliente_1a2b3c.py",
   "cambios_esperados": {
     "matriz": ["GET /pedidos/{pedido_id} · anonimo: 200 → 302"],
     "caracterizacion": [{"tipo": "cabecera", "ruta": "*", "rol": "*", "nombre": "x-frame-options"}],
     "instantaneas": []},
   "ajustes_s6": [], "dependencias": [], "cambio_visible": false,
   "notas": "usos legítimos: el empleado ve los pedidos de todos (acceso_esperado); se conserva"},
  {"hallazgo": "cookies:POST:/entrar:anonimo:session:Secure", "estado": "pendiente_de_la_persona",
   "motivo_tipo": "ajuste_s6", "motivo": "SESSION_COOKIE_SECURE es un ajuste del §6",
   "pregunta": "¿La aplicación se sirve siempre por HTTPS? Con Secure, por HTTP el navegador no manda la cookie y nadie puede entrar."},
  {"hallazgo": "datos_sensibles:GET:/api/yo:cliente:clave_hash", "estado": "pendiente_de_la_persona",
   "motivo_tipo": "prueba_existente", "pruebas_que_fallan": ["tests/test_api.py::test_api_yo_devuelve_la_ficha"],
   "motivo": "esa prueba exige que la respuesta lleve clave_hash", "pregunta": "¿Cambio la prueba? Yo no la toco."}
]}
```
- **`hunks`**: las líneas del DESPUÉS (las de `--hunks`). Cada hunk de la copia tiene que caer en las líneas de un
  hallazgo. Dos hallazgos con la misma causa (dos rutas sin CSRF porque falta la protección global) pueden declarar el
  mismo hunk: al revertirlo vuelven a fallar los dos (sale como aviso). Dos arreglos distintos no comparten líneas.
- **`demostracion`** (opcional): `tres_pasos` por defecto; `escaner` para lo de las normas 5 y 5b, sin prueba de
  ataque.
- **Campos que también entienden otras lecturas del contrato 7** (opcionales, con el mismo contenido): `ficheros`
  (`"f.py:10-14"`), `pruebas_que_fallan` (obligatorio en un `prueba_existente`) y `confirmacion_persona` (el id y la
  nota de la confirmación de un ajuste del §6).
- **`cambios_esperados`**: lo que va a cambiar en la caracterización (matriz por celda, cabeceras, cookies, errores) y
  en las instantáneas. Una celda: `"MÉTODO ruta · rol: antes → después"` o un objeto con `tipo` (matriz, cabecera,
  cookie, error), `metodo`, `ruta` (la de la ficha, o `*`), `rol` (o `*`), `campo` o `nombre`, `antes` y `despues`
  (un código, una clase como `"4xx"` o `"*"`). Lo que cambie sin estar aquí es un cambio NO DECLARADO.
- **Un pendiente o un no arreglado no deja cambios en la copia.** Deshaz lo que probaste.
- Comprueba: `python herramientas/declaracion.py --copia <copia> --base <commit> --seguridad <seg> --salida <fuera>/declaracion.json --tres-pasos <fuera>/tres_pasos.json`
  (sin `--comparacion` sale 3: la caracterización del después la graba y la compara el orquestador). Lo que diga se
  arregla en la declaración o en el código, nunca en las pruebas.

### 6. Entregar
Tu informe: por hallazgo, el estado, el cambio en una frase, los usos legítimos que conservaste, la salida literal de
los tres pasos y de la suite, y las preguntas pendientes para la persona. Con las cifras copiadas de los JSON.

## `decisiones.json` (de la persona; no la escribes)

```json
{"version": 1, "elegidos": ["<id>", "…"],
 "confirmaciones": [{"id": "c1", "hallazgo": "<id>", "tipo": "ajuste_s6", "ajuste": "cookie_secure",
                     "respuesta": "si", "nota": "siempre por HTTPS detrás del proxy"},
                    {"id": "c2", "hallazgo": "<id>", "tipo": "cambio_visible", "respuesta": "si"}]}
```
El orquestador la sella con `vigilante.py --sellar-decisiones`: una confirmación que no esté en la versión sellada no
vale (`decisiones_sin_sellar`).

## Trampas conocidas

- **Un arreglo que pasa la prueba de ataque y rompe un uso legítimo** (todas las redirecciones a `/`, CSRF en la API
  de token, el personal sin acceso): la prueba de ataque generada comprueba lo normal que conoce (un destino local se
  sigue usando, el dueño ve su recurso, el rol con permiso pasa el control), pero no todo; por eso la tabla de usos
  legítimos y la suite completa.
- **Un arreglo en dos sitios declarado en uno:** al revertir solo lo declarado, la prueba sigue pasando y
  `tres_pasos.py` da NO COMPROBADO. Declara todos los hunks del arreglo.
- **Un NO COMPROBADO cuyo motivo dice «rechazo de CSRF»**: una escritura de la prueba se quedó sin token y el arreglo
  del CSRF la para en lo normal; la prueba es de la red, no la toques.
- **Una prueba de ataque que también cierra otro arreglo** (una escritura sin token que el arreglo del CSRF ya para):
  al revertir solo sus hunks sigue pasando, y `tres_pasos.py` da NO COMPROBADO aunque tu arreglo sea bueno. No la
  toques: díselo al orquestador para que la red la rehaga (medido en la prueba de punta a punta de S3).
- **Reformatear de paso** las líneas de alrededor crea hunks sin hallazgo (`declaracion.py`) y, si son muchos, el
  vigilante lo toma por un formateador.
- **`prueba_ataque.py --comprobar`** reescribe `ataques.json` (su fecha y resultados): el vigilante lo ve como
  `ataques_tocados`. Usa `--correr`.
- **El fichero de arreglos dentro de la copia** cuenta como cambio en el diff, pero la carpeta de seguridad se excluye
  de los hunks: solo `arreglos.json` puede cambiar allí.
- Ver también `LIMITACIONES.md` (Fase 2, S3).
