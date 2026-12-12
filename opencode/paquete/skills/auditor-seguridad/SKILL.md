---
name: auditor-seguridad
description: Busca problemas de seguridad en una aplicación Python (Django, Flask o FastAPI) con escáneres locales y sin conexión (bandit, ruff S, semgrep con reglas propias y de terceros descargadas, detect-secrets y osv-scanner con su base local), revisa la configuración ya cargada con los ajustes de producción, los valores inseguros por defecto y lo que necesita un motivo, la prueba con la aplicación en marcha en 127.0.0.1 (matriz de acceso por rol, IDOR, CSRF, redirección abierta, cabeceras, cookies, CORS, Host, trazas, datos sensibles, límites) con la ficha confirmada del proyecto, y dice qué se midió y qué quedó sin medir. Trabaja en una copia y no cambia nada del proyecto. Deja los hallazgos con su prueba literal para el triaje y la ficha en lenguaje llano. Úsala antes de arreglar nada de seguridad, o para saber qué riesgos tiene una aplicación.
---

> **Versión para OpenCode**, generada por `portar_opencode.py` desde `skills/auditor-seguridad`. No la edites a mano:
> cambia el origen y vuelve a generar.
> - Rutas: `herramientas/…`, `referencias/…`, `plantilla_adaptador/…` son relativas a la carpeta de esta skill
>   (la herramienta `skill` te da su «Base directory»). Las de otras skills están en `la carpeta padre de esta skill/<skill>/…`.
> - Herramientas de OpenCode: `read`, `write`, `edit`, `glob`, `grep`, `shell`, `skill`, `subagent`. `shell`
>   es Git Bash si la configuración lo fija (`"shell"` en opencode.jsonc); si no, en Windows es PowerShell 5.1.
> - `shell` deja de esperar a los 2 minutos: en las herramientas largas (`suite.py`, `red.py`, `mutacion.py`,
>   `verificar.py`) pasa `timeout` en milisegundos o `background: true`.
> - OpenCode no ejecuta ganchos de Claude Code: la barrera del verificador (`ordenes_permitidas.py`) no está.
>   Sus formas de órdenes siguen valiendo como norma, pero nada las impone.

# Auditor de seguridad (fase 2, bloques S1 y S2)

Tu trabajo es **encontrar y explicar**, no arreglar. Al terminar, la persona sabe:
- qué problemas tiene su aplicación, con la prueba de cada uno (la salida literal de la herramienta);
- **qué se comprobó y qué no**: un escáner que no corrió, una regla que no compiló o un fichero que se saltó salen
  como NO COMPROBADO, con su motivo;
- y nada del proyecto ha salido de la máquina ni se ha cambiado.

Cubre lo estático (S1: `escanear.py`, `ajustes.py`, `por_defecto.py` e `inventario_riesgo.py`) y lo que se ve con la
aplicación en marcha (S2: `en_marcha.py`, con la ficha del proyecto que redacta el preparador y confirma la persona).
Sin ficha confirmada, todo lo de en marcha sale como NO COMPROBADO en el informe.

## Normas

- **No escribes en el proyecto.** Trabajas sobre una copia (la del preparador o una `git worktree`) y escribes solo en
  `<trabajo>/seguridad/`. Las herramientas se niegan (código 2) si la salida cae dentro de la carpeta escaneada.
- **Nada del proyecto sale a internet.** Las herramientas generan las órdenes; no las escribas a mano:
  - semgrep va siempre con `--metrics=off`, `--disable-version-check`, `SEMGREP_ENABLE_VERSION_CHECK=0`,
    `SEMGREP_SEND_METRICS=off` y reglas de carpetas locales;
  - osv-scanner va con `--offline` y la base descargada;
  - detect-secrets, sin verificación por red;
  - los escáneres corren con un proxy que apunta a un sumidero propio en 127.0.0.1: lo que intente salir por el proxy
    se apunta y ese escáner pasa a «fallidos».
  - **Prohibidos:** `semgrep --config auto`, `p/…` del registro, `semgrep login`, Semgrep Pro, pip-audit, Safety,
    Snyk y CodeQL. Si `escanear.py` falla, el resultado es NO COMPROBADO: no lances semgrep a mano «para tener algo».
- **Importar el proyecto ejecuta su código.** `ajustes.py` lo hace dentro del corte de red de la fase 1
  (`corte_red.py`, el mismo fichero en las cuatro skills). Lo que ese corte no corta está en `LIMITACIONES.md`.
- **No lees secretos.** Ni `.env*`, `*.pem`, `*.key`, `secretos/`, `.ssh/`, ni la línea base de secretos, ni
  `seguridad/crudo/`: lo que lees sale hacia el modelo. De un secreto solo das el fichero, la línea y el tipo; las
  herramientas no escriben su valor en `hallazgos.json`.
- **«No medido» nunca cuenta como «bien».** Un `0 hallazgos` con cualquier lista del contrato 4 no vacía es NO
  COMPROBADO. Las cifras del informe se copian de los JSON de las herramientas, con la orden que las dio.
- **Sin commit ni push.** Nada de `--fix`, formateadores, `pip-audit --fix`, `migrate` ni arreglos: eso es del
  corrector, en otra copia y con la elección de la persona.

## Procedimiento

Apunta la hora de inicio y la de cada paso.

### 0. El instrumento

Con el Python del venv de las herramientas (`requisitos.txt` + `requisitos-seguridad.txt`):
```
python herramientas/escanear.py --autoprueba --recursos <recursos>
python herramientas/ajustes.py --autoprueba
python herramientas/por_defecto.py --autoprueba
python herramientas/inventario_riesgo.py --autoprueba
python herramientas/en_marcha.py --autoprueba          (unos 7 minutos: miniaplicaciones Flask, Django y FastAPI)
```
Si alguna no sale 0, sus cifras no valen: para y dilo. `<recursos>` es la carpeta que dejó
`../preparador-codigo/herramientas/descargar_recursos.py` (o `PYTHON_OPTIMIZER_RECURSOS`). Sin ella no hay osv-scanner
ni reglas de terceros: pídesela al preparador, no la bajes tú a mitad de una auditoría.

### 1. Escanear

```
python herramientas/escanear.py <copia> --salida <trabajo>/seguridad --recursos <recursos> [--config <fichero>]
```
- Deja `escaneo.json` (contrato 4), `hallazgos.json` (lo importante), `descartados.json` (lo que el filtro dejó
  fuera) y `crudo/`.
- Los conjuntos de reglas de terceros salen de `configuracion.json` de esta skill (`conjuntos_terceros`; lista vacía
  = solo las propias). Por defecto, semgrep-rules/python-lang, django, flask y fastapi (lo medido en el banco el
  11-12-2026); python-otros y trailofbits/python siguen descargables y se pueden añadir. Cada hallazgo dice de qué
  conjunto viene (`conjunto_reglas`) y `escaneo.json` da el tiempo de cada escáner y conjunto (`tiempos`).
- **Lee primero `escaneo.json`:** las listas `fallidos`, `saltados`, `parciales`, `sin_cobertura`,
  `demasiado_grandes` y `ficheros_con_error`. Todo lo que haya ahí va al informe como NO COMPROBADO, con el motivo.
- La fecha de la base OSV (`escaneres.osv-scanner.fecha_base`) va en el informe: lo publicado después no está.

- **En OpenCode**, `shell` deja de esperar a los 2 minutos y `escanear.py` tarda más con los conjuntos de terceros (unos 2 min
  en una aplicación pequeña, medido el 11-12-2026): pásale `timeout` en milisegundos (p. ej. 1800000) o
  `background: true`. Lo mismo con su `--autoprueba`.

### 2. La configuración cargada

Con el **Python del proyecto**, desde el directorio donde arranca, y con los **ajustes de producción** (pregúntaselos a
la persona si no los sabes; con los de desarrollo el resultado no vale):
```
<python del proyecto> herramientas/ajustes.py --marco django --ajustes <ajustes de producción> --raiz <copia> \
    --salida <trabajo>/seguridad/ajustes.json [--entorno <entorno.sh>]
<python del proyecto> herramientas/ajustes.py --marco flask --app paquete:create_app [--config …] --raiz … --salida …
<python del proyecto> herramientas/ajustes.py --marco fastapi --app paquete.main:app [--ajustes …:settings] --raiz … --salida …
```
Antes, si el arranque del proyecto toca una base o una caché, `../preparador-codigo/herramientas/comprobar_servicios.py`
con esas mismas variables tiene que haber salido 0.

### 3. Valores por defecto e inventario

```
python herramientas/por_defecto.py <copia> --salida <trabajo>/seguridad/por_defecto.json
python herramientas/inventario_riesgo.py <copia> --salida <trabajo>/seguridad/inventario.json
```
Los cuatro ficheros (`hallazgos.json`, `ajustes.json`, `por_defecto.json` e `inventario.json`) tienen el mismo formato
(`version`, `raiz`, `app`, `hallazgos`). Lo del inventario no es un fallo: es lo que alguien tiene que poder justificar
(cada entrada lleva `necesita_motivo: true`).

### 4. En marcha (S2)

Necesita `<trabajo>/seguridad/proyecto.json` con `"confirmada": true` y su `adaptador_seguridad.py` (contrato 8), del
preparador (`ficha_borrador.py` + `comprobar_adaptador_seguridad.py`) y revisados por la persona. **No la confirmes
tú ni contestes sus preguntas**: si alguna pregunta del borrador no tiene una respuesta válida y aplicada, no corre (código 3). Tampoco corre si el
adaptador o la aplicación escriben en la copia fuera de la carpeta temporal (foto del árbol de `--raiz`: código 3 con
los ficheros). Con el **Python del proyecto**, desde un directorio sin `.env` que apunte a servicios reales:
```
<python del proyecto> herramientas/en_marcha.py --seguridad <trabajo>/seguridad --raiz <copia> [--tope 1800] \
    [--solo acceso_anonimo,csrf,…] [--puertos 9046-9049]
```
- Todo va dentro del corte de red de la fase 1 con la lista de puertos locales vacía: en el bucle local solo pasan los
  sockets que el propio proceso escucha (su servidor local). La base es la de usar y tirar del adaptador.
- Deja `en_marcha.json` (los hallazgos, con `fuente.reproduccion`: los pasos que repite el verificador) y
  `matriz.json` (contrato 6: rol × ruta × método con el código, la redirección, si cambió la base y el juicio).
- **Lee primero `cobertura.no_comprobado`**: cada comprobación que no se pudo hacer, con su motivo (un rol cuya sesión
  no se distingue de la anónima, un dato de la ficha a null, una ruta con parámetros que la ficha no sabe rellenar,
  nadie con permiso entra en la ruta y no se ve lo normal…). Va al informe como NO COMPROBADO. También
  `cobertura.no_aplica` (CSRF con sesión por cabecera, consola en FastAPI…) y `cobertura.roles`.
- ZAP: si no está instalado, sale en `no_comprobado` («zap»): la inyección en marcha y el rastreo de rutas olvidadas
  no se cubren. Repítelo en el informe. Si está, todavía no se lanza (ver `LIMITACIONES.md`).
- Medido el 12-12-2026: CTFd (250 rutas y métodos, 3 roles, 753 celdas, 15 objetos para rellenar rutas) en unos
  4 min; la plantilla de FastAPI (78 celdas) en unos 25 s.

Después, júntalos:
```
python herramientas/juntar.py --seguridad <trabajo>/seguridad [--pedidas escanear,ajustes,por_defecto,inventario,en_marcha]
```
Deja `hallazgos_todos.json` (mismo formato, sin duplicados exactos y sin fundir reglas distintas en la misma línea) y
añade a `escaneo.json` qué herramientas faltaron o dejaron algo sin medir (código 3 si falta alguna de las pedidas).
Sin `--pedidas` se piden las cinco, también `en_marcha`: si no corrió, sale como «falta» (3).

**Ausencias.** Lo que debería estar y falta (un ajuste que el proyecto no escribe, un CSRF global que no hay) sale con
`"linea": null` y `"ausencia": true`, y su `id` termina en `:ausente`. Si una herramienta no sabe la línea de algo que
sí está, pone `"linea": null` con `"linea_desconocida": true` (`id` en `:sin_linea`).

- **En OpenCode**, `shell` deja de esperar a los 2 minutos: `en_marcha.py` tarda unos 4 min en una aplicación de 250 rutas
  (CTFd, medido el 12-12-2026) y su `--autoprueba` unos 7: pásale `timeout` en milisegundos (p. ej. 2400000) o
  `background: true`.

### 5. Triaje y ficha

Para cada hallazgo, con su prueba delante (`fuente.salida` y el código de la copia):
- **Empieza suponiendo «refutado»** y cámbialo solo con una prueba.
- Si quien ataca necesita ya el poder que gana (ser administrador para hacerse administrador), no es un hallazgo.
- Sin un camino real desde quien ataca hasta el fallo, «dudoso», con la pregunta concreta para la persona.
- Dos herramientas que marcan la misma línea con la misma categoría son un solo problema: cítalas juntas. Dos
  categorías en la misma línea son dos problemas.
- **Los hallazgos en marcha traen la prueba de la respuesta:** `fuente.salida` (la petición y lo que respondió) y
  `fuente.reproduccion` (los pasos). Tríalos con eso delante: ¿la ruta es de verdad privada (mira la ficha)? ¿la
  respuesta 2xx es el contenido o una página de error con 200? ¿una cabecera que falta la pone el proxy en producción?
  Lo que la ficha deja en duda es «dudoso» con la pregunta para la persona.
- Un hallazgo estático o de la lectura que se pueda demostrar con peticiones: añade en `triaje.json` su `reproduccion`
  (los mismos campos que en_marcha.py: rol, usuario, metodo, ruta, cabeceras, cuerpo, csrf, codigo, contiene,
  no_contiene) y su `preparacion`. El verificador la repite (`reproducir.py`). **Un confirmado sin reproducción queda
  señalado como «sin reproducir»**: dilo en su ficha.
- La ficha, para alguien que no sabe de seguridad:
  - **qué puede pasar**: «alguien con [lo que tiene] puede [hacer algo] y conseguir [impacto]»;
  - **quién puede hacerlo**: anónimo de internet, usuario con cuenta, alguien de la red interna o con acceso al
    servidor;
  - **prioridad** P1, P2 o P3, con su porqué en una línea;
  - **la prueba**: el fragmento literal;
  - **el arreglo propuesto** y **qué podría romper**. HTTPS, HSTS, cookies `Secure`, CSP, `ALLOWED_HOSTS`, CORS,
    límites, el algoritmo de contraseñas y rotar `SECRET_KEY` los decide la persona (diseño, §6).
- Escribe el triaje en `<trabajo>/seguridad/triaje.json` (`{id: {triaje, prioridad, pregunta o paso, ficha}}`) sin
  tocar los JSON de las herramientas, y el informe en `<trabajo>/seguridad/informe.md`.
- **Lo que encuentres leyendo y ninguna herramienta dio** también es un hallazgo, pero se distingue:
  - va en `<trabajo>/seguridad/lectura.json`, con el mismo formato;
  - lleva `"herramienta": "lectura"`, `"origen": "lectura_del_modelo"` e `id` `lectura/<regla>:<fichero>:<línea>`;
  - en `fuente.salida` va el fragmento literal del código;
  - señálalo donde se fabrica el valor peligroso y, si es otro sitio, cita también dónde se usa.
  En el banco de S1, la lectura aportó 19 de los 46 fallos confirmados. El informe da por separado cuántos confirmados
  vienen de las herramientas y cuántos solo de la lectura.

## Informe

```
Proyecto: <copia> · Herramientas: <versiones de escaneo.json> · Base OSV del <fecha_base> · Tiempo: <total y por paso>
NO COMPROBADO (arriba del todo): <cada entrada de las seis listas, con su motivo>
Hallazgos: <N> confirmados (P1 <n>, P2 <n>, P3 <n>) · <N> dudosos (con su pregunta) · <N> refutados (con el paso)
Por cada confirmado: la ficha
Inventario que necesita motivo: <lista corta>
Conjuntos de terceros: <cuáles corrieron, con commit y licencia; cuántos hallazgos aportó cada uno>
En marcha: <rutas y métodos, celdas, roles y si cada sesión entra> · hallazgos por comprobación (de en_marcha.json)
Matriz de acceso: <celdas «hallazgo», «bien», «sin_expectativa» y «no_comprobado»> (matriz.json)
Reproducción: <cuántos confirmados traen pasos; los que quedan «sin reproducir»>
Lo no cubierto: ZAP (<instalado o no: inyección en marcha y rastreo de rutas>) y lo de cobertura.no_comprobado
```

## Códigos de salida (todas las herramientas)

| Código | Significa |
|---|---|
| 0 | todo medido, sin hallazgos |
| 1 | hallazgos (sin triar) |
| 2 | uso incorrecto |
| 3 | algo quedó sin medir; manda sobre el 1 |
| 4 | la herramienta falló o el proyecto no carga |

## Trampas conocidas (medidas el 11-12-2026 con las versiones de `requisitos-seguridad.txt`)

- **osv-scanner 2.7.1 sin su base** sale con 127 pero escribe igualmente un JSON con los paquetes y 0 avisos. Quien
  solo lea el JSON lo da por limpio. `escanear.py` lo trata como «fallido».
- **osv-scanner con `requests>=2.0`** da el paquete como versión 2.0 (la cota inferior). `escanear.py` lo pasa a
  «saltados»: sin versión fija no se sabe qué hay instalado.
- **osv-scanner sin `--offline`** resuelve dependencias transitivas consultando deps.dev con los nombres de los
  paquetes. Por eso va siempre con `--offline`.
- **La base de osv-scanner 2.7.1** se busca en `<caché>/osv-scalibr/PyPI/all.zip`, no en `osv-scanner/`.
- **semgrep salta `tests/` en silencio** con su `.semgrepignore` por defecto: va con `--x-ignore-semgrepignore-files`
  (opción interna; si desaparece en otra versión, semgrep falla y sale «fallido»).
- **semgrep salta en silencio los ficheros de más de 1 MB**: va con `--max-target-bytes 20000000`, y lo que pase de
  ahí sale en `demasiado_grandes`.
- **semgrep analiza a medias un `.py` con error de sintaxis y no lo dice en el JSON**: `escanear.py` lo mide con `ast`
  y lo apunta en `ficheros_con_error`.
- **El SARIF de semgrep no pone el nivel en el resultado**, solo en la regla: leer solo `result.level` da «warning» a
  todo. Se lee resultado → regla → valor por defecto.
- **semgrep reescribe su fichero de ajustes** (`~/.semgrep/settings.yml`) al arrancar y, en Windows, `--test` choca
  consigo mismo. Las herramientas le dan una carpeta propia.
- **detect-secrets en Windows abre los ficheros en cp1252** y salta en silencio los que no decodifican; además, sin
  `--no-verify` comprueba algunos secretos contra su proveedor por red. Va con `PYTHONUTF8=1` y sin verificación.
- **bandit pone el valor del secreto en `issue_text`**: `escanear.py` lo tapa en `hallazgos.json` y en el crudo, y
  quita los fragmentos de código del SARIF.
- **Un ajuste que el proyecto no escribe** (vale el valor por defecto del framework) sale como ausencia: `linea`
  null y `ausencia` true, en el fichero de ajustes o de la aplicación.
- **Una forma suelta no es una familia.** Las reglas de flujo (rutas de fichero, shell, redirección, SSRF, SQL,
  eval, plantillas, deserialización, HTML sin escapar, algoritmo de JWT) salen de una tabla única de fuentes,
  saneadores y sumideros (`comun_seguridad.SUMIDEROS`). La lee `flujo.py` (en `por_defecto.py`) y de ella genera
  `generar_reglas.py` las reglas taint de semgrep. Para añadir un sumidero se toca la tabla, se regeneran las reglas
  (`python herramientas/generar_reglas.py`) y se añade un caso; `generar_reglas.py --comprobar` dice si están al día.
- **Seguir el valor, no la forma** (`valores.py`, `config_valores.py`): `requests.get(url, **OPCIONES)` con
  `verify: False` en otro módulo, `sesion.verify = False`, `def crear(depurar=True): FastAPI(debug=depurar)` o la
  clase de configuración que se carga con `from_object` (con herencia) cuentan igual que el literal en la llamada.
- **Seguir el dato a otras funciones del mismo fichero** (hasta 6 saltos): un helper que abre la ruta, una función que
  devuelve `request.args["next"]`, un método de una instancia del módulo, `serializer.validated_data`. Lo que pasa del
  tope sale en `no_seguidos` (3). Entre ficheros no se sigue.
- **El módulo entero, no la función famosa:** la tabla dice, por familia, qué módulos cubre (lxml.etree y
  lxml.objectify, xml.dom, xml.sax; jwt y jose.jwt; requests, httpx, urllib, aiohttp, urllib3, http.client…) y la
  autoprueba exige un caso de cada uno.
- **Una lista de permitidos revisa el dato** (`if x in PERMITIDOS`, `PERMITIDOS.get(x)`) y **escapar antes de marcar
  como seguro es lo correcto** (`mark_safe(format_html(…))`, `Markup(Markup.escape(x))`): no salen. bandit y ruff los
  marcan igual; eso lo resuelve el triaje.
- **Una etiqueta no es un secreto:** `CAMPO_CONTRASENA = "password"`, `CABECERA_TOKEN = "X-Api-Token"` y
  `TIPO_TOKEN = "bearer"` no salen (segmentos de etiqueta en el nombre; palabras, cabeceras y esquemas en el valor).
- **El detalle de una excepción en la respuesta es un hallazgo sea cual sea el tipo** (un `sqlite3.Error` que devuelve
  la sentencia es el caso peligroso); la herramienta solo baja a P3 los tipos de validación de la entrada.
- **Los nombres de secreto y de control no son solo ingleses:** bandit, ruff y detect-secrets no ven `CLAVE_API` ni
  `EXIGIR_AUTENTICACION`. Las listas de `comun_seguridad.py` cubren español e inglés y las usan `por_defecto.py`,
  `ajustes.py` y las reglas propias.
- **Si importar los ajustes falla porque falta una variable de entorno**, `ajustes.py` sale con 3 y dice cuál: pásala
  con `--entorno`, con un valor de prueba. No es un fallo de la herramienta.
- **`debug=True` en una subaplicación montada** (`app.mount`, DispatcherMiddleware) no se ve mirando solo la
  aplicación principal: `ajustes.py` recorre lo montado y `por_defecto.py` busca `FastAPI(debug=True)` en todo el código.
- **Una sesión que no entra de verdad da limpios falsos.** en_marcha.py comprueba que cada rol se distingue del
  anónimo antes de juzgar sus celdas; si no, todas sus celdas salen NO COMPROBADO. Un 500 no cuenta como «distinto».
- **Una respuesta vacía, un 5xx o un 400 de validación no son «protegido».** Antes de dar por bueno que algo peligroso
  no está, en_marcha.py tiene que ver lo normal: alguien con permiso pasa el control de acceso (entra, o lo tratan
  distinto sin pararlo en el acceso), el dueño lee su recurso, la petición con token pasa, el origen permitido recibe
  permiso, la clave buena entra. Sin eso, NO COMPROBADO.
- **El anónimo se juzga por `rutas_publicas`** aunque la ruta no esté en `acceso_esperado`: lo que no es público y
  responde 2xx a un anónimo es candidato a hallazgo. Los roles con cuenta sin patrón salen `sin_expectativa`.
- **Una página con un campo de contraseña no es siempre la de acceso** (crear un usuario, la configuración del correo):
  solo cuenta como «pide credenciales» si su formulario envía al acceso.
- **Un rechazo no es un límite.** `limite_cuerpo` solo da «bien» con una señal de tamaño (413, un mensaje de tamaño, o
  un cambio que aparece por encima del límite y no justo por debajo); un 4xx igual que el del cuerpo pequeño con otro
  mensaje es «se acepta».
- **La cookie de Flask legible no es solo secretos:** correos, teléfonos, documentos, direcciones y notas internas
  también salen (`sesion_legible`, con los nombres de los campos en `nota`); el triaje decide.
- **Las cabeceras se miran en todas las rutas**, no solo en la portada: una ruta exenta de X-Frame-Options sale sola.
- **El IDOR se prueba con el rol que tiene la ruta**, no con el primero de la lista, y lo que ve B se compara con lo
  que ve A y con un id que no existe.
