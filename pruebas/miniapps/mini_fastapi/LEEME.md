# mini_fastapi: miniaplicación del banco de la red de pruebas

Aplicación sintética y **estable** para probar las herramientas de la fase 1 (red de pruebas y verificador). No
cambies su código en este repositorio: para cambios de prueba, haz una copia (`git worktree add --detach`). En el banco
original era un repositorio git local; el commit de referencia era el primero («banco: mini_fastapi estable»).

## Qué hay

- `mini_fastapi/principal.py` (`app`; la base llega por la dependencia `obtener_db`, que las pruebas cambian con `app.dependency_overrides`; `crear_pedido` es `async`).
- `mini_fastapi/calculos.py`: funciones puras, iguales en las tres miniaplicaciones:
  - `precio_final(precio, descuento)`: con pruebas (dos casos; las ramas de descuento <0 y >90 sin probar);
  - `categoria_edad(edad)`: con pruebas solo de «adulto» (menor, mayor y la excepción sin probar);
  - `normalizar_codigo(texto)`, `resumen(valores)` y `Carrito.anadir/total`: **sin pruebas**.
- `mini_fastapi/azar.py`: lo no determinista: `nuevo_id()` (uuid4), `sello()` (datetime.now), `sorteo(n)` (random,
  **sin pruebas**) y `ticket(total)` (las tres cosas).
- Rutas: `mini_fastapi.principal:salud`, `precio`, `edad`, `lista_pedidos`, `crear_pedido` (async), `sorteo`, `pagina`. `/precio` y `/pedidos` tienen pruebas; `/edad`, `/sorteo`, `/pagina` y `/salud` no.
  `/pedidos` (GET y POST) usa la base SQLite.
- `mini_fastapi/sembrado.py`: tres pedidos fijos para las instantáneas (`sembrar`).
- `rutas_instantaneas.json`: 11 peticiones (fronteras de `/precio` y `/edad`, GET y POST de `/pedidos`, sorteo y
  la página HTML con fecha, uuid y, en Django, token CSRF).

## Cómo se usa

Con el venv de las herramientas (`requisitos.txt` en la raíz del repositorio), desde esta carpeta:

```bash
H=../../../claude/skills/red-de-pruebas/herramientas     # o ~/.claude/skills/red-de-pruebas/herramientas
PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider -p no:randomly
PYTHONPATH=$H python -m pytest -q -p no:cacheprovider -p no:randomly -p oro_plugin --oro-grabar=/tmp/oro --oro-observar=mini_fastapi.calculos:precio_final
python $H/instantaneas.py --framework fastapi --app mini_fastapi.principal:app --sembrar mini_fastapi.sembrado:sembrar --rutas rutas_instantaneas.json --salida /tmp/inst
```

Nada sale de la máquina: no hay servicios externos; la base es SQLite (fichero temporal en las pruebas).
Usa siempre `-p no:cacheprovider` y `PYTHONDONTWRITEBYTECODE=1` para no dejar cachés en el repositorio.
