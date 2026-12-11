# Preparador de código (`preparador-codigo`): manual de usuario

El preparador de código es un agente de Claude Code (se llama `preparador-codigo` para no chocar con el `preparador`
de interfaz) que **deja un proyecto Python listo y medido para los agentes que cambian
código**: la red de pruebas, el corrector y el verificador. Sirve para Django, Flask y FastAPI.

Es el primer paso del proceso. Sin él, cada agente tendría que averiguar por su cuenta varias cosas:
- cómo se arranca la aplicación;
- contra qué base corren las pruebas, y si esa base es de verdad;
- qué pruebas fallaban ya antes de tocar nada.

## Qué hace y qué no

**Hace:**
- reconoce el proyecto: marco, Python que pide, base de datos y motor de producción, cómo se entra y cómo están
  hechas sus pruebas;
- lo levanta aislado, con su propio entorno y una base de usar y tirar **del mismo motor que producción**. Los
  servicios de IA, correo y colas quedan apagados, y la red cortada dentro del proceso;
- **antes de correr ninguna prueba, comprueba que la base, la caché, la cola y el correo no apuntan a servicios
  reales.** Un Redis en 127.0.0.1 también puede ser el de verdad;
- deja la **línea base** de las pruebas del proyecto. Las corre dos veces, en orden fijo y en orden aleatorio, con la
  red cortada. Lo que cambia entre las dos pasadas sale como **«inestable»**, no como verde;
- mide la **cobertura de ramas** de todo el proyecto;
- siembra datos inventados, saca todas las rutas (HTML y API) con la sesión que necesita cada una y escribe el
  **adaptador**: el fichero con el que los otros agentes arrancan la aplicación y le hacen peticiones;
- al final, si se lo pides, lo limpia todo.

**No hace:**
- tocar el repositorio del proyecto;
- tocar nada que ya funcione en la máquina;
- mandar nada del proyecto fuera;
- usar datos reales sin tu permiso;
- escribir contraseñas reales: las de prueba las crea él.

## Cómo pedírselo

| Quieres… | Dile algo como… |
|---|---|
| Preparar un proyecto | «Prepara `C:\proyectos\tienda` para los agentes de código, en `C:\trabajo\tienda`» |
| Solo la línea base | «Saca la línea base de las pruebas de la tienda, con la base del contenedor 5470» |
| Comprobar los servicios | «¿Las pruebas de la tienda apuntan a algo real?» |
| Limpiar al terminar | «Limpia la preparación de la tienda» |

## Qué te entrega

En la carpeta de trabajo:

```
adaptador_<proyecto>.py   lo que usan los otros agentes: arrancar(), parar(), pedir(ruta, modo=…)
entorno.sh                variables del servidor de prueba
entorno_pruebas.sh        variables de las pruebas (otra base: muchas pruebas vacían tablas)
servidor.py, guardia/     (Flask, FastAPI) el servidor de prueba y el corte de red
sembrar.py                el sembrado, repetible
servicios.json            la comprobación de servicios (P3)
linea_base/               linea_base.md y .json, A.xml y B.xml (JUnit), cobertura.json (ramas)
rutas.json, estados_esperados.json   las rutas, comprobadas, y las que deben dar un error (401, 403, 404)
sesiones.json             cómo se entra en cada modo (cookies o token)
comprobacion.json         el resultado de pedir cada ruta
COMO_ARRANCAR.md          cómo arrancarlo, cómo se entra, línea base, fallos del proyecto, cómo limpiar
```

Y un informe corto que incluye:
- lo que **habría apuntado a un servicio real** sin las variables de prueba;
- las pruebas **inestables** y las que **ya fallaban**;
- los fallos del propio proyecto;
- si los hay, los **secretos publicados en el repositorio**. De esos solo da el nombre, sin leerlos.

## Cosas que conviene saber

- **Tarda:** una plantilla FastAPI pequeña (27 rutas, 58 pruebas) lleva una hora la primera vez, casi todo en
  entenderla. Una suite de 1600 pruebas Django tarda 5-7 minutos por pasada; una Flask que crea la app en cada
  prueba (CTFd), más de una hora. La línea base son dos pasadas: empieza por un subconjunto.
- **Necesita Docker** para una base Postgres o MySQL de prueba. Con SQLite, no.
- **Las herramientas prueban su instrumento:** cada una tiene `--autoprueba`. Si no sale 0, sus cifras no valen.
- **Códigos de salida:**

  | Código | Significa |
  |---|---|
  | 0 | bien |
  | 1 | hallazgos |
  | 2 | uso incorrecto |
  | 3 | algo sin medir; nunca cuenta como bien |
  | 4 | falló o el entorno no estaba listo |

## Contenido de la carpeta

```
SKILL.md              lo que lee el agente: procedimiento paso a paso y trampas conocidas
LEEME.md              este manual
herramientas/
  reconocer.py            reconocimiento: pila (Django, Flask, FastAPI), Python, arranque, pruebas y sus avisos (P2,
                          P3, P5), motor de producción probable, servicios, llamadas salientes, lo que escribe en su
                          árbol, secretos publicados
  comprobar_servicios.py  NUEVA (P3 y P2): base, caché, cola y correo de los ajustes de prueba ya cargados; para si
                          algo no es local y desechable o el motor no es el de producción
  linea_base.py           NUEVA (P1, P2 y P7): la suite en orden fijo y aleatorio, con la red cortada; inestables,
                          fallos de partida y cobertura de ramas
  corte_red.py            NUEVA: plugin de pytest que corta TCP, UDP, resolución de nombres y asyncio (también el
                          Proactor de Windows) hacia fuera; NO corta 127.0.0.1, subprocesos ni libpq
  servicios_pytest.py     NUEVA: plugin que repite comprobar_servicios dentro de la sesión, con el conftest cargado,
                          y aborta antes de la primera prueba
  resultados_pytest.py    NUEVA: plugin que apunta el resultado de cada prueba por nodeid y lo que no se recoge
  rutas_fastapi.py        NUEVA: las rutas de una app FastAPI (con routers incluidos y autenticación) y su sondeo con
                          TestClient en cada modo
  rutas_django.py         rutas de Django, sondeadas sin ensuciar datos
  rutas_flask.py          rutas de Flask, sondeadas en cada modo (también saca plantillas: para el código, opcional)
  modelos_django.py, modelos_flask.py, flask_comun.py   modelos para escribir el sembrado
  pruebas_proyecto.py     instala las dependencias dev, copia el repositorio (o un subárbol) y cuenta y corre las pruebas
  comprobar_adaptador.py  REHECHA: pide cada ruta por HTTP con su sesión (estado, tipo, depuración, lo que cambia solo,
                          puerto libre al final)
plantilla_adaptador/
  adaptador_servidor.py   adaptador: arranque, base por puerto (SQLite o Postgres con TEMPLATE), sesiones con cookies
                          o token, pedir()
  servidor_flask.py       servidor de prueba de una app Flask
  servidor_fastapi.py     NUEVA: servidor de prueba de una app FastAPI (uvicorn sin recarga, con lifespan)
  guardia_red.py          corta la red dentro del proceso del servidor (el mismo código que corte_red.py)
  conftest_fastapi.ejemplo.py   NUEVA: cómo se preparan bien las pruebas FastAPI (P5): TestClient con with,
                          dependency_overrides con clear() y una transacción por prueba
  sesiones.ejemplo.json   formato de los pasos de sesión (también OAuth2 con token)
```
