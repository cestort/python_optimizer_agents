"""oro_plugin: plugin de pytest que graba el «oro» (maestro dorado) de las funciones observadas.

Contrato 1 (red-de-pruebas/SKILL.md, «Interfaz para el verificador»). Para cada función observada, cada llamada hecha durante las pruebas se guarda en
`<CARPETA>/oro/<modulo>__<funcion>.jsonl`, una línea por llamada:

    {"prueba": "tests/test_x.py::test_y", "orden": 3, "args": <repr>, "kwargs": <repr>,
     "resultado": <repr> | null, "excepcion": {"tipo": "ValueError", "args": <repr>} | null,
     "normalizado": ["fecha", "uuid"]}

y `<CARPETA>/oro/indice.json` con el formato, la fecha, el commit, la orden, las funciones y sus llamadas.

Uso (con esta carpeta en PYTHONPATH):

    python -m pytest -p oro_plugin --oro-grabar=CARPETA \
        --oro-observar="paquete.modulo:funcion,paquete.modulo:Clase.metodo" \
        --oro-fijar=reloj,uuid,random [--oro-estado-modulos=paquete.config,paquete.cache]

    Usa --oro-grabar=CARPETA (con «=»). Separado (`--oro-grabar CARPETA`), si CARPETA existe y está fuera del
    proyecto, pytest la cuenta al calcular el rootdir y los nodeid cambian («p/tests/x.py::t» en vez de
    «tests/x.py::t»): el oro dejaría de ser comparable. El plugin lo detecta, avisa y sale con 3.

    python oro_plugin.py --autoprueba        # comprueba el instrumento (pasa / falla / idéntico dos veces)
    python oro_plugin.py --help

Cómo observa sin cambiar el comportamiento (método de Codeflash, escrito aquí desde cero):
- No sustituye referencias. Cambia el `__code__` de la propia función por un trampolín que llama a una copia
  intacta de la función original. Así se ve cada llamada venga de donde venga: `from x import f`, las rutas de
  Flask y FastAPI, las `urlpatterns` de Django, decoradores que guardaron la referencia...
- El resultado y la excepción vuelven tal cual (la misma instancia; la excepción se relanza con `raise`).
- `args` y `kwargs` se representan DESPUÉS de la llamada, para captar si la función mutó la entrada.
- Si la grabación falla, avisa y el proceso sale con 3 (nunca 0). Si las pruebas fallan, el 1 de pytest no se toca
  salvo que además falle la grabación (el 3 manda sobre el 1).

Normalización (`--oro-fijar`):
- reloj: freezegun congela el reloj al empezar cada prueba en 2026-01-01T12:00:00Z (sin avanzar);
  asyncio sigue con su reloj real. Marca «fecha».
- uuid: uuid1/uuid4 dan una secuencia determinista por prueba (derivada del nodeid). Marca «uuid».
- random: `random.seed` con una semilla derivada del nodeid en cada fase de la prueba (y numpy si está), ANTES de
  las fixtures y del cuerpo (tryfirst). Con pytest-randomly se le quita su resiembra (sigue barajando el orden).
  Marca «random».
- csrf: sustituye los tokens CSRF de Django que aparezcan en textos por «<csrf>». Marca «csrf».
- hashes: os.urandom y SystemRandom (secrets) deterministas por prueba: las sales salen iguales y se graba el
  hash REAL (algoritmo, parámetros, sal y resumen). Marca «urandom».
- hashes_resumen: respaldo; conserva algoritmo y parámetros y sustituye sal y resumen. Marca «hash_resumen».
- Siempre: sesiones de base, conexiones y clientes de prueba se dejan en un marcador «<recurso>»
  («recurso_omitido»); los modelos de Django ({"pk","campos"}) y SQLAlchemy ({"columnas","identidad"}, releídos de
  la copia que se hace justo antes de que un commit los expire: «orm_copia_commit»; sin copia, «sin_estado» y débil; el
  plugin NUNCA consulta la base ni cambia el estado de un objeto), las
  peticiones y las respuestas se reducen a lo observable («objeto_reducido»). Las subclases de dict/list/tuple/set/
  deque se graban con contenido y tipo.
- Siempre: lo que la llamada escribe en la base (SQLAlchemy, Django, sqlite3) va en «efectos_bd» (por tabla); si un argumento o el resultado quedó en un marcador de recurso, la línea lleva «recursos».
- Siempre (oro/5): el estado del propio proceso, medido en cada llamada (antes y después): los globales del módulo de
  la función y de los módulos de --oro-estado-modulos, los atributos de sus clases, `__defaults__`, `__kwdefaults__`
  y `__dict__` de la función, `os.environ`, el estado de `random` y los módulos del proyecto en `sys.modules`. Lo
  que cambia va en «estado»; lo que la función nombra y no se puede recorrer sin ejecutar código ajeno, en
  «estado_opaco» (observación débil). Ver «Estado del proceso (oro/5)» más abajo.
- Al grabar, si hypothesis está instalada, se carga un perfil `derandomize=True, database=None` (se declara).

Códigos: 0 pruebas en verde y oro completo; 1 pruebas en rojo (oro completo); 2 uso incorrecto (opción mal
escrita, falta --oro-observar, o una opción separada de su valor: `--oro-grabar CARPETA` en vez de
`--oro-grabar=CARPETA`); 3 algo quedó sin grabar (objetivo no encontrado, función sin llamadas, fallo al
representar, xdist...); 4 fallo del entorno (pytest no pudo arrancar el plugin).
"""
from __future__ import annotations

import builtins
import collections
import datetime as _dt
import decimal
import enum
import fractions
import functools
import hashlib
import inspect
import itertools
import json
import math
import os
import pathlib
import random
import re
import subprocess
import sys
import threading
import types
import uuid as _uuid_mod

VERSION = "7.0.0"
FORMATO = "oro/7"
# Lo lee lanzar_pytest.py para no confundir nuestro 3 («sin medir») o 2 («uso incorrecto») con los de pytest.
SALIDA_PROPIA = None
INSTANTE_FIJO = "2026-01-01T12:00:00+00:00"
MAX_PROFUNDIDAD = 8
MAX_ELEMENTOS = 5000
MAX_LLAMADAS_POR_FUNCION = 200_000

_RE_DIRECCION = re.compile(r" at 0x[0-9A-Fa-f]+")
_RE_CSRF_INPUT = re.compile(r'(name=["\']csrfmiddlewaretoken["\']\s+value=["\'])([A-Za-z0-9]{32,128})(["\'])')
_RE_CSRF_INPUT2 = re.compile(r'(value=["\'])([A-Za-z0-9]{32,128})(["\']\s+name=["\']csrfmiddlewaretoken["\'])')
_RE_CSRF_COOKIE = re.compile(r"(csrftoken=)([A-Za-z0-9]{32,128})")
# Hashes de contraseña (solo con --oro-fijar hashes_resumen, el respaldo de «hashes»): se CONSERVAN el algoritmo y los
# parámetros (iteraciones, coste, memoria...) y se sustituyen solo la sal y el resumen. Así un cambio de algoritmo o
# de iteraciones se sigue viendo; el de la contraseña hasheada no (por eso «hashes», que fija os.urandom y graba el
# hash real, es la opción buena cuando la biblioteca saca la sal de os.urandom).
_RE_HASHES = [
    # $argon2id$v=19$m=65536,t=3,p=4$<sal>$<resumen>
    (re.compile(r"(\$argon2(?:id|i|d)\$v=\d+\$[^$\s\"']+\$)[^$\s\"']+\$[^$\s\"']+"), r"<sal>$<resumen>"),
    # $2b$12$<22 de sal><31 de resumen>
    (re.compile(r"(\$2[aby]\$\d{2}\$)[./A-Za-z0-9]{53}"), r"<sal+resumen>"),
    # Django: pbkdf2_sha256$<iter>$<sal>$<resumen>
    (re.compile(r"((?:pbkdf2_sha256|pbkdf2_sha1)\$\d+\$)[^$\s\"']+\$[^$\s\"']+"), r"<sal>$<resumen>"),
    # Django: argon2$argon2id$v=19$m=...,t=..,p=..$<sal>$<resumen>
    (re.compile(r"(argon2\$argon2(?:id|i|d)\$v=\d+\$[^$\s\"']+\$)[^$\s\"']+\$[^$\s\"']+"), r"<sal>$<resumen>"),
    # Django: bcrypt_sha256$$2b$12$...
    (re.compile(r"(bcrypt(?:_sha256)?\$\$2[aby]\$\d{2}\$)[./A-Za-z0-9]{53}"), r"<sal+resumen>"),
    # Django: scrypt$<sal>$<n>$<r>$<p>$<resumen>
    (re.compile(r"(scrypt\$)[^$\s\"']+(\$\d+\$\d+\$\d+\$)[^$\s\"']+"), r"<sal><resumen>"),
]
# objetos de infraestructura (sesiones de base, conexiones, clientes): no son comportamiento, se dejan en un marcador
_INFRAESTRUCTURA = ("sqlalchemy.orm.session.", "sqlalchemy.engine.base.", "sqlalchemy.pool.", "psycopg.", "psycopg2.",
                    "django.db.backends.", "redis.", "requests.sessions.", "httpx.", "starlette.testclient.",
                    "flask.testing.", "werkzeug.test.", "django.test.client.", "sqlmodel.orm.session.")

CO_GENERATOR = inspect.CO_GENERATOR
CO_ASYNC_GENERATOR = inspect.CO_ASYNC_GENERATOR
CO_COROUTINE = inspect.CO_COROUTINE


# ----------------------------------------------------------------------------------------------------------------
# Representación canónica (JSON) de valores
# ----------------------------------------------------------------------------------------------------------------

def _nombre_tipo(obj) -> str:
    t = type(obj)
    return f"{t.__module__}.{t.__qualname__}"


class Representador:
    """Convierte un valor en JSON canónico. Recuerda qué se normalizó y si hubo representación débil."""

    def __init__(self, normalizar_csrf: bool = False, normalizar_hashes: bool = False):
        self.normalizar_csrf = normalizar_csrf
        self.normalizar_hashes = normalizar_hashes
        self.marcas: set[str] = set()
        self.debil = False
        self.recursos: set[str] = set()   # tipos de recurso reducidos a marcador (conexion, sesion, cliente...)

    # -- textos --
    def _texto(self, s: str) -> str:
        if self.normalizar_hashes:
            nuevo = s
            for patron, sustituto in _RE_HASHES:
                nuevo = patron.sub(sustituto, nuevo)
            if nuevo != s:
                self.marcas.add("hash_resumen")
            s = nuevo
        if self.normalizar_csrf:
            nuevo = _RE_CSRF_INPUT.sub(r"\1<csrf>\3", s)
            nuevo = _RE_CSRF_INPUT2.sub(r"\1<csrf>\3", nuevo)
            nuevo = _RE_CSRF_COOKIE.sub(r"\1<csrf>", nuevo)
            if nuevo != s:
                self.marcas.add("csrf")
            return nuevo
        return s

    def _repr_debil(self, obj) -> dict:
        self.debil = True
        try:
            texto = repr(obj)
        except Exception as exc:  # noqa: BLE001
            texto = f"<repr falló: {type(exc).__name__}>"
        if _RE_DIRECCION.search(texto):
            texto = _RE_DIRECCION.sub(" at 0x…", texto)
            self.marcas.add("direccion_memoria")
        return {"__repr__": self._texto(texto)}

    def valor(self, obj, profundidad: int = 0, pila: tuple = ()):  # noqa: C901 (despachador)
        if obj is None or isinstance(obj, bool):
            return obj
        if isinstance(obj, int) and type(obj) is int:
            return obj
        if isinstance(obj, float) and type(obj) is float:
            if math.isnan(obj) or math.isinf(obj):
                return {"__tipo__": "builtins.float", "__estado__": repr(obj)}
            return obj
        if isinstance(obj, str) and type(obj) is str:
            return self._texto(obj)
        if profundidad > MAX_PROFUNDIDAD:
            return self._repr_debil(obj)
        if id(obj) in pila:
            self.debil = True
            return {"__ciclo__": _nombre_tipo(obj)}
        pila = pila + (id(obj),)
        sig = profundidad + 1
        t = type(obj)

        if t is list:
            return [self.valor(x, sig, pila) for x in self._recortar(obj)]
        if t is tuple:
            return {"__tipo__": "builtins.tuple", "__estado__": [self.valor(x, sig, pila) for x in self._recortar(obj)]}
        if t is dict:
            if all(type(k) is str for k in obj):
                return {self._texto(k): self.valor(v, sig, pila) for k, v in obj.items()}
            pares = [[self.valor(k, sig, pila), self.valor(v, sig, pila)] for k, v in obj.items()]
            pares.sort(key=lambda p: json.dumps(p[0], sort_keys=True, ensure_ascii=False))
            return {"__tipo__": "builtins.dict", "__estado__": pares}
        if t in (set, frozenset):
            elems = [self.valor(x, sig, pila) for x in obj]
            elems.sort(key=lambda e: json.dumps(e, sort_keys=True, ensure_ascii=False))
            return {"__tipo__": f"builtins.{t.__name__}", "__estado__": elems}
        if t in (bytes, bytearray):
            return {"__tipo__": f"builtins.{t.__name__}", "__estado__": bytes(obj).hex()}
        contenedor = self._subclase_contenedor(obj, sig, pila)
        if contenedor is not None:
            return contenedor
        if isinstance(obj, (int, float, str)):  # subclases (p. ej. enum con valor) que no son enum
            if not isinstance(obj, enum.Enum):
                return {"__tipo__": _nombre_tipo(obj), "__estado__": self.valor(_base_simple(obj), sig, pila)}
        if isinstance(obj, enum.Enum):
            return {"__tipo__": _nombre_tipo(obj), "__estado__": self.valor(obj.value, sig, pila)}
        if isinstance(obj, (_dt.datetime, _dt.date, _dt.time)):
            return {"__tipo__": _nombre_tipo(obj), "__estado__": obj.isoformat()}
        if isinstance(obj, _dt.timedelta):
            return {"__tipo__": "datetime.timedelta", "__estado__": obj.total_seconds()}
        if isinstance(obj, decimal.Decimal):
            return {"__tipo__": "decimal.Decimal", "__estado__": str(obj)}
        if isinstance(obj, fractions.Fraction):
            return {"__tipo__": "fractions.Fraction", "__estado__": f"{obj.numerator}/{obj.denominator}"}
        if isinstance(obj, complex):
            return {"__tipo__": "builtins.complex", "__estado__": [obj.real, obj.imag]}
        if isinstance(obj, _uuid_mod.UUID):
            return {"__tipo__": "uuid.UUID", "__estado__": str(obj)}
        if isinstance(obj, pathlib.PurePath):
            return {"__tipo__": _nombre_tipo(obj), "__estado__": obj.as_posix()}
        if isinstance(obj, BaseException):
            return {"__tipo__": _nombre_tipo(obj), "__estado__": {"args": self.valor(obj.args, sig, pila)}}
        if isinstance(obj, (types.FunctionType, types.BuiltinFunctionType, types.MethodType, type)):
            nombre = getattr(obj, "__qualname__", getattr(obj, "__name__", "?"))
            return {"__tipo__": _nombre_tipo(obj), "__estado__": f"{getattr(obj, '__module__', '?')}.{nombre}"}
        if isinstance(obj, (types.GeneratorType, types.CoroutineType, types.AsyncGeneratorType)):
            return self._repr_debil(obj)

        reducido = self._reducir_conocido(obj, sig, pila)
        if reducido is not None:
            return reducido

        estado = _estado_objeto(obj)
        if estado is not None:
            return {"__tipo__": _nombre_tipo(obj), "__estado__": self.valor(estado, sig, pila)}
        return self._repr_debil(obj)

    def _sqlalchemy(self, obj, sig, pila):
        """Objeto del ORM de SQLAlchemy: las columnas mapeadas, SIN consultas ni cambios de estado (el plugin no
        puede alterar lo que graba). Se toman de `inspect(obj).dict` (lo cargado); las que un commit() dejó
        expiradas se toman de la COPIA que hizo el oyente after_flush_postexec/before_commit justo antes de expirar
        («orm_copia_commit»). Lo que no esté en ninguno de los dos va a «sin_estado» y la línea es débil."""
        self.marcas.add("objeto_reducido")
        try:
            from sqlalchemy import inspect as sa_inspect

            estado = sa_inspect(obj)
            claves = [p.key for p in estado.mapper.column_attrs]
        except Exception:  # noqa: BLE001
            return self._repr_debil(obj)
        copia = COPIAS_ORM.get(obj) if COPIAS_ORM is not None else None
        # N9: columnas que rellena o cambia la BASE al confirmar (server_default, server_onupdate, Computed,
        # FetchedValue): la copia de antes del commit no sirve para ellas; si no están cargadas, «sin_estado»
        de_la_base = set()
        for prop in estado.mapper.column_attrs:
            for col in getattr(prop, "columns", []):
                if getattr(col, "server_default", None) is not None or getattr(col, "server_onupdate", None) is not None \
                        or getattr(col, "computed", None) is not None:
                    de_la_base.add(prop.key)
        columnas, sin_estado = {}, []
        for k in claves:
            if k in estado.dict:
                columnas[k] = self.valor(estado.dict[k], sig, pila)
            elif k in de_la_base:
                sin_estado.append(k)
                self.marcas.add("orm_valor_de_la_base")
            elif copia is not None and k in copia:
                columnas[k] = self.valor(copia[k], sig, pila)
                self.marcas.add("orm_copia_commit")
            else:
                sin_estado.append(k)
        resultado = {"columnas": columnas}
        identidad = estado.identity
        if identidad is not None:
            resultado["identidad"] = self.valor(list(identidad), sig, pila)
        if sin_estado:
            self.debil = True
            self.marcas.add("orm_sin_estado")
            resultado["sin_estado"] = sorted(sin_estado)
        return {"__tipo__": _nombre_tipo(obj), "__estado__": resultado}

    def _subclase_contenedor(self, obj, sig, pila):
        """Subclases de dict, list, tuple, set y deque (Counter, OrderedDict, defaultdict, namedtuple, las del
        proyecto): contenido Y tipo, recursivo, más los atributos propios de la instancia. Nunca un {} en silencio."""
        if not isinstance(obj, (dict, list, tuple, set, frozenset, collections.deque)):
            return None
        nombre = _nombre_tipo(obj)
        atributos = _estado_objeto(obj) or {}
        extra = {}
        if atributos:
            extra["atributos"] = self.valor(atributos, sig, pila)
        try:
            if isinstance(obj, dict):
                if isinstance(obj, collections.OrderedDict):
                    # en un OrderedDict el orden forma parte de la igualdad: se conserva
                    items = [[self.valor(k, sig, pila), self.valor(v, sig, pila)] for k, v in obj.items()]
                else:
                    items = [[self.valor(k, sig, pila), self.valor(v, sig, pila)] for k, v in obj.items()]
                    items.sort(key=lambda p: json.dumps(p[0], sort_keys=True, ensure_ascii=False))
                if isinstance(obj, collections.defaultdict):
                    extra["fabrica"] = self.valor(obj.default_factory, sig, pila)
                return {"__tipo__": nombre, "__estado__": {"items": items, **extra}}
            if isinstance(obj, tuple) and hasattr(type(obj), "_fields"):
                campos = {c: self.valor(getattr(obj, c), sig, pila) for c in type(obj)._fields}
                return {"__tipo__": nombre, "__estado__": {"campos": campos, **extra}}
            if isinstance(obj, (list, tuple, collections.deque)):
                items = [self.valor(x, sig, pila) for x in self._recortar(list(obj))]
                if isinstance(obj, collections.deque) and obj.maxlen is not None:
                    extra["maxlen"] = obj.maxlen
                return {"__tipo__": nombre, "__estado__": {"items": items, **extra}}
            if isinstance(obj, (set, frozenset)):
                elems = [self.valor(x, sig, pila) for x in obj]
                elems.sort(key=lambda e: json.dumps(e, sort_keys=True, ensure_ascii=False))
                return {"__tipo__": nombre, "__estado__": {"items": elems, **extra}}
        except Exception:  # noqa: BLE001 (un __iter__ o un items() roto: débil, nunca vacío)
            return self._repr_debil(obj)
        return None

    def _recortar(self, seq):
        if len(seq) > MAX_ELEMENTOS:
            self.debil = True
            self.marcas.add("recortado")
            return list(seq)[:MAX_ELEMENTOS]
        return seq

    # -- tipos de los frameworks: se reducen a lo observable y estable --
    def _reducir_conocido(self, obj, sig, pila):
        mro = {f"{c.__module__}.{c.__qualname__}" for c in type(obj).__mro__}
        # infraestructura (sesiones de base, conexiones, clientes)
        nombre = _nombre_tipo(obj)
        if nombre.startswith(_INFRAESTRUCTURA):
            self.marcas.add("recurso_omitido")
            self.recursos.add(_clase_de_recurso(nombre))
            return {"__tipo__": nombre, "__estado__": "<recurso>"}
        # Django
        if "django.db.models.base.Model" in mro:
            # como model_to_dict, pero con las columnas concretas por su attname (las FK como *_id) y la pk, SOLO
            # de obj.__dict__: un campo diferido NO se lee (sería una consulta de más); va a «sin_estado», débil.
            campos, sin_estado = {}, []
            for f in obj._meta.concrete_fields:
                # N9: db_default y GeneratedField los calcula la base: lo que haya en __dict__ puede ser la
                # expresión o un valor viejo; van a «sin_estado» (débil)
                if type(f).__name__ == "GeneratedField" or \
                        getattr(f, "db_default", None) not in (None, getattr(__import__("django.db.models.fields",
                                                                                         fromlist=["NOT_PROVIDED"]),
                                                                              "NOT_PROVIDED", None)):
                    sin_estado.append(f.attname)
                    self.marcas.add("orm_valor_de_la_base")
                    continue
                if f.attname in obj.__dict__:
                    campos[f.attname] = self.valor(obj.__dict__[f.attname], sig, pila)
                else:
                    sin_estado.append(f.attname)
            self.marcas.add("objeto_reducido")
            estado = {"pk": self.valor(obj.__dict__.get(obj._meta.pk.attname), sig, pila), "campos": campos}
            if sin_estado:
                self.debil = True
                self.marcas.add("orm_sin_estado")
                estado["sin_estado"] = sorted(sin_estado)
            return {"__tipo__": _nombre_tipo(obj), "__estado__": estado}
        if "django.db.models.query.QuerySet" in mro:
            self.marcas.add("objeto_reducido")
            cache = getattr(obj, "_result_cache", None)
            if cache is not None:
                return {"__tipo__": _nombre_tipo(obj), "__estado__": {"evaluado": self.valor(list(cache), sig, pila)}}
            try:
                sql = str(obj.query)
            except Exception:  # noqa: BLE001
                sql = "<sql no disponible>"
            return {"__tipo__": _nombre_tipo(obj), "__estado__": {"sin_evaluar_sql": sql}}
        if "django.http.request.HttpRequest" in mro:
            self.marcas.add("objeto_reducido")
            return {"__tipo__": _nombre_tipo(obj), "__estado__": {
                "metodo": obj.method, "ruta": obj.path,
                "GET": self.valor({k: obj.GET.getlist(k) for k in obj.GET}, sig, pila),
                "POST": self.valor({k: obj.POST.getlist(k) for k in obj.POST}, sig, pila)
                if obj.method == "POST" and getattr(obj, "_post", None) is not None else None,
            }}
        if "django.http.response.HttpResponseBase" in mro:
            self.marcas.add("objeto_reducido")
            cuerpo = None
            if not getattr(obj, "streaming", False):
                try:
                    cuerpo = self._texto(obj.content.decode("utf-8", "replace"))
                except Exception:  # noqa: BLE001
                    cuerpo = None
            return {"__tipo__": _nombre_tipo(obj), "__estado__": {
                "estado": obj.status_code,
                "content-type": obj.get("Content-Type"), "location": obj.get("Location"),
                "cuerpo": cuerpo,
            }}
        if "django.utils.functional.LazyObject" in mro:
            envuelto = obj.__dict__.get("_wrapped")
            if envuelto is None or type(envuelto).__name__ == "object":
                return {"__tipo__": _nombre_tipo(obj), "__estado__": "<sin evaluar>"}
            return self.valor(envuelto, sig, pila)
        # Flask / Werkzeug
        if "werkzeug.wrappers.response.Response" in mro or "werkzeug.sansio.response.Response" in mro:
            self.marcas.add("objeto_reducido")
            cuerpo = None
            if not getattr(obj, "is_streamed", False):
                try:
                    cuerpo = self._texto(obj.get_data(as_text=True))
                except Exception:  # noqa: BLE001
                    cuerpo = None
            return {"__tipo__": _nombre_tipo(obj), "__estado__": {
                "estado": obj.status_code, "content-type": obj.headers.get("Content-Type"),
                "location": obj.headers.get("Location"), "cuerpo": cuerpo}}
        if "werkzeug.sansio.request.Request" in mro:
            self.marcas.add("objeto_reducido")
            return {"__tipo__": _nombre_tipo(obj), "__estado__": {
                "metodo": obj.method, "ruta": obj.path, "args": self.valor(obj.args.to_dict(flat=False), sig, pila)}}
        # Starlette / FastAPI
        if "starlette.responses.Response" in mro:
            self.marcas.add("objeto_reducido")
            cuerpo = getattr(obj, "body", None)
            return {"__tipo__": _nombre_tipo(obj), "__estado__": {
                "estado": obj.status_code, "content-type": obj.headers.get("content-type"),
                "location": obj.headers.get("location"),
                "cuerpo": self._texto(cuerpo.decode("utf-8", "replace")) if isinstance(cuerpo, (bytes, bytearray))
                else None}}
        if "starlette.requests.HTTPConnection" in mro:
            self.marcas.add("objeto_reducido")
            return {"__tipo__": _nombre_tipo(obj), "__estado__": {
                "metodo": obj.scope.get("method"), "ruta": obj.scope.get("path"),
                "consulta": obj.scope.get("query_string", b"").decode("latin-1")}}
        # SQLAlchemy: filas de resultado y objetos del ORM (sin cargar atributos perezosos: solo lo ya cargado)
        if any(n.startswith("sqlalchemy.engine.row.") and n.endswith("Row") for n in mro):
            self.marcas.add("objeto_reducido")
            try:
                campos = list(obj._fields)
            except Exception:  # noqa: BLE001
                campos = None
            return {"__tipo__": _nombre_tipo(obj), "__estado__": {
                "campos": campos, "valores": self.valor(list(obj), sig, pila)}}
        d = getattr(obj, "__dict__", None)
        if isinstance(d, dict) and "_sa_instance_state" in d:
            return self._sqlalchemy(obj, sig, pila)
        # pydantic
        if hasattr(type(obj), "model_dump") and hasattr(type(obj), "model_fields"):
            try:
                return {"__tipo__": _nombre_tipo(obj), "__estado__": self.valor(obj.model_dump(), sig, pila)}
            except Exception:  # noqa: BLE001
                return None
        # sqlite3.Row y similares: tupla con nombres
        if _nombre_tipo(obj) == "sqlite3.Row":
            return {"__tipo__": "sqlite3.Row", "__estado__": self.valor(dict(obj), sig, pila)}
        if _nombre_tipo(obj) in ("sqlite3.Connection", "sqlite3.Cursor"):
            self.marcas.add("recurso_omitido")
            self.recursos.add("conexion")
            return {"__tipo__": _nombre_tipo(obj), "__estado__": "<recurso>"}
        return None


class _CopiasORM:
    """Copia del estado de los objetos de SQLAlchemy justo antes de que un commit los expire (la llena EfectosBase).
    Por id del objeto con una referencia débil para comprobar que es el mismo: muchos modelos (SQLModel) no son
    hashables y no valen como clave de un WeakKeyDictionary."""

    def __init__(self):
        import weakref

        self._ref = weakref.ref
        self._datos: dict = {}

    def __setitem__(self, obj, copia):
        try:
            ref = self._ref(obj)
        except TypeError:
            return
        self._datos[id(obj)] = (ref, copia)
        if len(self._datos) > 20000:  # limpieza de referencias muertas
            self._datos = {k: v for k, v in self._datos.items() if v[0]() is not None}

    def get(self, obj):
        par = self._datos.get(id(obj))
        if par is None or par[0]() is not obj:
            return None
        return par[1]


COPIAS_ORM = None


def _clase_de_recurso(nombre: str) -> str:
    n = nombre.lower()
    if "session" in n:
        return "sesion"
    if "client" in n or "requests." in n or "httpx." in n or "werkzeug.test" in n:
        return "cliente"
    if "connection" in n or "cursor" in n or "pool" in n or "engine" in n or "backends" in n or "psycopg" in n:
        return "conexion"
    if n.startswith("redis."):
        return "cache"
    return "recurso"


def _base_simple(obj):
    for base in (bool, int, float, str):
        if isinstance(obj, base):
            return base(obj)
    return obj


def _estado_objeto(obj):
    """__dict__ o __slots__ del objeto (sin propiedades: no se ejecuta código del objeto)."""
    estado = None
    d = getattr(obj, "__dict__", None)
    if isinstance(d, dict):
        estado = dict(d)
    slots = []
    for c in type(obj).__mro__:
        s = c.__dict__.get("__slots__", ())
        if isinstance(s, str):
            s = (s,)
        slots.extend(x for x in s if x not in ("__dict__", "__weakref__"))
    if slots:
        estado = estado or {}
        for nombre in slots:
            try:
                estado[nombre] = object.__getattribute__(obj, nombre)
            except AttributeError:
                pass
    return estado


def canonico(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


# ----------------------------------------------------------------------------------------------------------------
# Estado del proceso (oro/5): lo que cambia en cada llamada fuera de sus argumentos, su resultado y la base
# ----------------------------------------------------------------------------------------------------------------
#
# Antes y después de cada llamada se toma una huella de: los globales del módulo de la función (y de los módulos que
# se declaren con --oro-estado-modulos), los atributos de las clases definidas en esos módulos, `__defaults__`,
# `__kwdefaults__` y `__dict__` de la función, `os.environ`, el estado de `random` y los módulos del proyecto en
# `sys.modules`. Lo que cambia va a la línea en «estado» (nombre, tipo de cambio y un resumen del valor nuevo).
#
# Norma 0 (observar sin cambiar nada): la huella solo recorre tipos básicos EXACTOS (no subclases), con límites de
# profundidad y de tamaño, y nunca llama a __repr__, __eq__, __hash__, __iter__, __getattr__ ni propiedades de objetos
# ajenos: usa type(), id() y los descriptores de los tipos de Python (el __dict__ de una instancia se lee con el
# descriptor de `object`, no con getattr). Lo que no puede recorrer (un objeto de un tipo que no conoce, un contenedor
# que pasa los límites) es «opaco»: si la función lo nombra en su código, la línea lleva «estado_opaco» (observación
# débil) y el verificador no da CONSERVA si esa función cambia. De los objetos de infraestructura (registros,
# cerrojos, la aplicación del framework, sesiones y motores de base) solo se mira si se reasignan.

ESTADO_PROFUNDIDAD = 6
ESTADO_ELEMENTOS = 2000            # por contenedor
ESTADO_NODOS = 20000               # por nombre de módulo
ESTADO_BYTES = 65536               # bytes y bytearray: por encima, opaco (no se copian ni se comparan enteros)
ESTADO_NODOS_LLAMADA = 50000       # presupuesto de toda la huella de una llamada (unos 40 ms): lo que pasa, opaco
ALCANCE_PROFUNDIDAD = 6            # oro/6: saltos desde la función medida (función → auxiliar → registrada…)
ALCANCE_FUNCIONES = 300            # funciones del proyecto que se siguen por llamada; más, «<alcance recortado>»
ALCANCE_ELEMENTOS = 2000           # elementos de un contenedor que se miran buscando funciones
RECORTADO = "<alcance recortado>"
AGOTADO = "<presupuesto agotado>"
_TD = type.__dict__
_INMUTABLES_ID = ("typing.", "__future__.", "types.", "builtins.NoneType", "builtins.ellipsis",
                  "builtins.NotImplementedType", "builtins.staticmethod", "builtins.classmethod", "builtins.property",
                  "functools.partial", "builtins.method", "builtins.builtin_function_or_method",
                  "builtins.method_descriptor", "builtins.wrapper_descriptor", "builtins.getset_descriptor",
                  "builtins.member_descriptor", "builtins.code", "builtins.cell")
_INFRA_ESTADO = _INFRAESTRUCTURA + ("logging.", "threading.", "_thread.", "django.conf.", "django.db.",
                                    "django.urls.", "django.template.", "werkzeug.local.", "flask.app.",
                                    "flask.blueprints.", "flask.ctx.", "fastapi.applications.", "fastapi.routing.",
                                    "starlette.applications.", "starlette.routing.", "sqlalchemy.", "jinja2.",
                                    "fastapi.params.", "pydantic.fields.")
_RUTAS_AJENAS = ("site-packages", "dist-packages", f"{os.sep}venv{os.sep}", f"{os.sep}.venv{os.sep}",
                 f"{os.sep}.tox{os.sep}")


class _Recortado(Exception):
    pass


def _nombre_de_tipo_seguro(t) -> str:
    """módulo.nombre de un tipo sin pasar por su metaclase (los descriptores de `type`)."""
    try:
        return f"{_TD['__module__'].__get__(t, type)}.{_TD['__qualname__'].__get__(t, type)}"
    except Exception:  # noqa: BLE001
        return "?"


def _mro(t) -> tuple:
    try:
        return _TD["__mro__"].__get__(t, type)
    except Exception:  # noqa: BLE001
        return (t,)


def _dict_de_clase(c) -> dict:
    """Una copia (dict de verdad) del __dict__ de una clase: el de type es un mappingproxy sobre un dict de C."""
    try:
        mp = _TD["__dict__"].__get__(c, type)
        if type(mp) is types.MappingProxyType:
            return dict(types.MappingProxyType.items(mp))
        return dict(dict.items(mp)) if type(mp) is dict else {}
    except Exception:  # noqa: BLE001
        return {}


def _dict_de_instancia(x):
    """El __dict__ de una instancia con el descriptor de C (nunca una propiedad __dict__ del proyecto) o None."""
    for c in _mro(type(x)):
        d = _dict_de_clase(c)
        if "__dict__" in d:
            desc = d["__dict__"]
            if type(desc) is types.GetSetDescriptorType:
                try:
                    r = desc.__get__(x, type(x))
                except Exception:  # noqa: BLE001
                    return None
                return r if type(r) is dict else None
            return None
    return None


def _slots_de_instancia(x) -> list:
    r = []
    for c in _mro(type(x)):
        for k, v in list(dict.items(_dict_de_clase(c))):
            if type(v) is types.MemberDescriptorType:
                try:
                    r.append((k, v.__get__(x, type(x))))
                except AttributeError:
                    r.append((k, None))
                except Exception:  # noqa: BLE001
                    pass
    return r


def _buscar(d: dict, clave: str):
    """d[clave] sin pasar por el __eq__ de claves ajenas."""
    for k, v in dict.items(d):
        if type(k) is str and k == clave:
            return v
    return None


def _modulo_dict(m):
    try:
        return types.ModuleType.__dict__["__dict__"].__get__(m, type(m))
    except Exception:  # noqa: BLE001
        return None


_ESCALARES = {id(int), id(str), id(float), id(bool), id(bytes), id(type(None))}
_SECUENCIAS = {id(list): "l", id(tuple): "t", id(collections.deque): "q"}
_DICTS = {id(dict): "ddi", id(collections.OrderedDict): "dOr", id(collections.defaultdict): "dde",
          id(collections.Counter): "dCo"}
_CONJUNTOS = {id(set): "S", id(frozenset): "S"}
_FECHAS = {id(_dt.datetime), id(_dt.date), id(_dt.time)}
_PATRON = type(re.compile(""))


def _hay(mro: tuple, c) -> bool:
    """¿Está la clase c en el mro? Por identidad (`in` llamaría al __eq__ de una metaclase ajena)."""
    for m in mro:
        if m is c:
            return True
    return False


def _escalares(it) -> bool:
    return _ESCALARES.issuperset(map(id, map(type, it)))


_LISTA_O_TUPLA = {id(list), id(tuple)}
_TUPLA_IDS = {id(tuple)}


def _de_secuencias_escalares(elementos) -> bool:
    """¿Todos los elementos son listas o tuplas EXACTAS de escalares exactos? (sin código ajeno: tipos por identidad)"""
    return (_LISTA_O_TUPLA.issuperset(map(id, map(type, elementos)))
            and _ESCALARES.issuperset(map(id, map(type, itertools.chain.from_iterable(elementos)))))


def _sin_funciones(elementos) -> bool:
    """¿Seguro que no hay funciones dentro? Solo escalares exactos, o listas y tuplas exactas de escalares (una pasada
    de C; los tipos por identidad, sin llamar a nada)."""
    return _escalares(elementos) or _de_secuencias_escalares(elementos)


def _sec2(elementos) -> tuple:
    """La huella de una secuencia de listas o tuplas de escalares: contenido, tipo de cada una y tipos de dentro."""
    return (tuple(map(type, elementos)), tuple(map(tuple, elementos)), tuple(map(len, elementos)),
            tuple(map(type, itertools.chain.from_iterable(elementos))))


class Huella:
    """Huella de un valor para comparar antes y después de una llamada. Son tuplas de str, int, bytes, tuplas y los
    tipos escalares de Python (su igualdad no llama a código ajeno). La identidad va envuelta en («#», id). Un
    contenedor de escalares exactos se copia de una vez (con sus tipos: 1, True y 1.0 no son iguales)."""

    def __init__(self, proyecto: set, presupuesto: list | None = None):
        self.proyecto = proyecto
        self.nodos = 0
        self.opaco = False
        self.presupuesto = presupuesto if presupuesto is not None else [ESTADO_NODOS_LLAMADA]

    def _opaco(self, x, t):
        self.opaco = True
        return ("opaco", _nombre_de_tipo_seguro(t), ("#", id(x)))

    def _modulo_de(self, t):
        try:
            m = _TD["__module__"].__get__(t, type)
        except Exception:  # noqa: BLE001
            return None
        return m if type(m) is str else None

    def valor(self, x, prof: int = 0, arriba: bool = False):  # noqa: C901 (despachador)
        self.nodos += 1
        self.presupuesto[0] -= 1
        if self.nodos > ESTADO_NODOS or self.presupuesto[0] < 0:
            raise _Recortado
        t = type(x)
        it = id(t)
        if it in _ESCALARES:
            if t is float:
                return ("f", float.hex(x))
            if t is bool:
                return ("b", int(x))
            if t is bytes and bytes.__len__(x) > ESTADO_BYTES:
                return self._opaco(x, t)
            return ("v", x) if x is not None else ("n",)
        if t is bytearray:
            if bytearray.__len__(x) > ESTADO_BYTES:
                return self._opaco(x, t)
            return ("Y", bytes(x))
        if prof > ESTADO_PROFUNDIDAD:
            return self._opaco(x, t)
        sig = prof + 1
        tag = _SECUENCIAS.get(it)
        if tag is not None:
            if len(x) > ESTADO_ELEMENTOS:
                return self._opaco(x, t)
            if _escalares(x):
                self.nodos += len(x)
                self.presupuesto[0] -= len(x)
                return (tag + "*", tuple(x), tuple(map(type, x)))
            if _de_secuencias_escalares(x):
                n = len(x) + sum(map(len, x))
                self.nodos += n
                self.presupuesto[0] -= n
                if self.nodos > ESTADO_NODOS or self.presupuesto[0] < 0:
                    raise _Recortado
                return (tag + "**",) + _sec2(x)
            return (tag, tuple(self.valor(e, sig) for e in x))
        tag = _DICTS.get(it)
        if tag is not None:
            if len(x) > ESTADO_ELEMENTOS:
                return self._opaco(x, t)
            extra = (self.valor(x.default_factory, sig),) if t is collections.defaultdict else ()
            claves, valores = tuple(dict.keys(x)), tuple(dict.values(x))
            if _escalares(claves) and _escalares(valores):
                self.nodos += 2 * len(claves)
                self.presupuesto[0] -= 2 * len(claves)
                return (tag + "*", claves, valores, tuple(map(type, claves)), tuple(map(type, valores))) + extra
            if _escalares(claves) and _de_secuencias_escalares(valores):
                n = len(claves) + len(valores) + sum(map(len, valores))
                self.nodos += n
                self.presupuesto[0] -= n
                if self.nodos > ESTADO_NODOS or self.presupuesto[0] < 0:
                    raise _Recortado
                return (tag + "**", claves, tuple(map(type, claves))) + _sec2(valores) + extra
            # en el orden de inserción: dentro del proceso es estable, y un orden distinto es un estado distinto
            return (tag, tuple((self.valor(k, sig), self.valor(v, sig)) for k, v in dict.items(x))) + extra
        if it in _CONJUNTOS:
            if len(x) > ESTADO_ELEMENTOS:
                return self._opaco(x, t)
            if _escalares(x):
                self.nodos += len(x)
                self.presupuesto[0] -= len(x)
                return ("S*", frozenset(x), frozenset(map(type, x)))
            if _TUPLA_IDS.issuperset(map(id, map(type, x))) and _ESCALARES.issuperset(
                    map(id, map(type, itertools.chain.from_iterable(x)))):
                n = len(x) + sum(map(len, x))
                self.nodos += n
                self.presupuesto[0] -= n
                if self.nodos > ESTADO_NODOS or self.presupuesto[0] < 0:
                    raise _Recortado
                # tuplas de escalares exactos: su hash y su igualdad son los de Python (nunca código ajeno)
                return ("S**", frozenset(x), frozenset(map(type, itertools.chain.from_iterable(x))))
            # orden de iteración: estable mientras no cambie; el resumen los ordena (ver _canonico)
            return ("S", tuple(self.valor(e, sig) for e in x))
        # inmutables conocidos (tipo exacto de la biblioteca estándar): su valor
        if it in _FECHAS:
            return ("dt", t.__name__, t.isoformat(x))
        if t is _dt.timedelta:
            return ("td", x.days, x.seconds, x.microseconds)
        if t is decimal.Decimal:
            return ("dec", decimal.Decimal.__str__(x))
        if t is fractions.Fraction:
            return ("fr", self.valor(x.numerator, sig), self.valor(x.denominator, sig))
        if t is complex:
            return ("c", float.hex(x.real), float.hex(x.imag))
        if t is range:
            return ("r", x.start, x.stop, x.step)
        if t is _uuid_mod.UUID:
            return ("uuid", _uuid_mod.UUID.__str__(x))
        if t is _PATRON:
            p = x.pattern
            return ("re", p if type(p) is str or type(p) is bytes else "?", x.flags)
        if t is types.FunctionType:
            try:
                q = types.FunctionType.__dict__["__qualname__"].__get__(x, t)
            except Exception:  # noqa: BLE001
                q = "?"
            return ("fn", q, ("#", id(x)))
        nombre_t = _nombre_de_tipo_seguro(t)
        mro = _mro(t)
        if _hay(mro, type):                                               # una clase
            mod = self._modulo_de(x)
            if arriba and mod is not None and mod in self.proyecto:
                # clase del proyecto: sus atributos propios (no los métodos), en orden de definición
                attrs = []
                for k, v in list(dict.items(_dict_de_clase(x))):
                    if type(k) is str and not (k.startswith("__") and k.endswith("__")):
                        attrs.append((k, self.valor(v, sig)))
                return ("cls", _nombre_de_tipo_seguro(x), ("#", id(x)), tuple(attrs))
            return ("ref", _nombre_de_tipo_seguro(x), ("#", id(x)))
        if _hay(mro, types.ModuleType):
            md = _modulo_dict(x)
            n = _buscar(md, "__name__") if type(md) is dict else None
            return ("mod", n if type(n) is str else "?", ("#", id(x)))
        if _hay(mro, enum.Enum):
            d = _dict_de_instancia(x)
            n = _buscar(d, "_name_") if d is not None else None
            return ("enum", nombre_t, n if type(n) is str else "?", ("#", id(x)))
        if (_hay(mro, pathlib.PurePosixPath) or _hay(mro, pathlib.PureWindowsPath)) and self._modulo_de(t) == "pathlib":
            return ("path", pathlib.PurePath.__str__(x))
        if nombre_t.startswith(_INMUTABLES_ID):
            return ("inm", nombre_t, ("#", id(x)))
        if nombre_t.startswith(_INFRA_ESTADO):
            return ("infra", nombre_t, ("#", id(x)))
        # subclase de un contenedor básico (del proyecto o ajena): el contenido con los métodos de C de la base (no
        # con los de la subclase) y su __dict__
        base = next((b for b in (dict, list, tuple, set, frozenset, collections.deque) if _hay(mro, b)), None)
        if base is not None:
            if base.__len__(x) > ESTADO_ELEMENTOS:
                return self._opaco(x, t)
            if base is dict:
                contenido = tuple((self.valor(k, sig), self.valor(v, sig)) for k, v in dict.items(x))
            else:
                contenido = tuple(self.valor(e, sig) for e in base.__iter__(x))
            d = _dict_de_instancia(x)
            return ("sub" + ("S" if base is set or base is frozenset else ""), nombre_t, ("#", id(x)), contenido,
                    self.valor(d, sig) if d else ("n",))
        # instancia de una clase del proyecto: su __dict__ y sus __slots__
        mod = self._modulo_de(t)
        if mod is not None and mod in self.proyecto:
            d = _dict_de_instancia(x)
            slots = _slots_de_instancia(x)
            if d is None and not slots:
                return self._opaco(x, t)
            contenido = []
            if d is not None:
                contenido.append(self.valor(d, sig))
            if slots:
                contenido.append(tuple((k, self.valor(v, sig)) for k, v in slots))
            return ("o", nombre_t, ("#", id(x)), tuple(contenido))
        return self._opaco(x, t)


def _canonico(tok):
    """La huella sin identidades y con los conjuntos ordenados: lo que se resume (igual en dos procesos)."""
    if type(tok) is tuple:
        if len(tok) == 2 and tok[0] == "#" and type(tok[1]) is int:
            return "#"
        if tok and tok[0] == "S*":
            return ("S*", tuple(sorted(repr(e) + repr(type(e)) for e in tok[1])))
        if tok and tok[0] == "S**":
            return ("S**", tuple(sorted(repr(e) for e in tok[1])), tuple(sorted(x.__name__ for x in tok[2])))
        if tok and tok[0] == "S":
            return ("S", tuple(sorted(repr(_canonico(e)) for e in tok[1])))
        if tok and tok[0] == "subS":
            return tok[:3] + (tuple(sorted(repr(_canonico(e)) for e in tok[3])),) + (_canonico(tok[4]),)
        return tuple(_canonico(x) for x in tok)
    if type(tok) is type:
        return tok.__name__                     # solo los tipos escalares de Python llegan aquí
    return tok


def _resumen(tok) -> str:
    return hashlib.sha256(repr(_canonico(tok)).encode("utf-8", "surrogatepass")).hexdigest()[:12]


def _nombres_del_codigo(codigo) -> set:
    """Los nombres que usa una función (también en sus funciones anidadas y comprensiones)."""
    r = set(codigo.co_names) | set(codigo.co_varnames) | set(codigo.co_freevars)
    for c in codigo.co_consts:
        if type(c) is types.CodeType:
            r |= _nombres_del_codigo(c)
    return r


class FotoEstado:
    """Antes y después de una llamada: qué cambió en el estado del proceso y qué no se pudo ver."""

    def __init__(self, grabadora: "Grabadora"):
        self.g = grabadora
        self._mods = (None, frozenset())

    def _modulo(self, gl: dict, prefijo: str, proyecto: set, r: dict, opacos: set, presupuesto: list) -> None:
        for _ in range(3):
            try:
                items = list(dict.items(gl))
                break
            except RuntimeError:                       # otro hilo cambió el módulo mientras se leía
                continue
        else:
            opacos.add(prefijo + "*")
            return
        for k, v in items:
            if type(k) is not str or (k.startswith("__") and k.endswith("__")) or k.startswith("__oro"):
                continue
            h = Huella(proyecto, presupuesto)
            try:
                tok = h.valor(v, 0, arriba=True)
            except _Recortado:
                tok, h.opaco = ("recortado", _nombre_de_tipo_seguro(type(v)), ("#", id(v))), True
                if presupuesto[0] < 0 and prefijo:
                    opacos.add(AGOTADO)              # en otro módulo: no se sabe si la función lo toca
            except Exception:  # noqa: BLE001 (la huella nunca rompe la llamada)
                tok, h.opaco = ("error", ("#", id(v))), True
            r[prefijo + k] = tok
            if h.opaco:
                opacos.add(prefijo + k)

    def alcanzados(self, obs: "Observada", proyecto: set, semillas=()) -> tuple[list, set, bool]:
        """oro/6: los módulos DEL PROYECTO que la función medida ALCANZA, no solo los que nombra. Se siguen, sin
        ejecutar código ajeno ni importar nada (dict.items, descriptores de tipos de Python, tipos por identidad):
        - lo que nombra su código (módulos, funciones, clases, contenedores) en su módulo;
        - en cada función del proyecto alcanzada, lo que nombra su código en SU módulo (auxiliares del mismo módulo,
          funciones de otro), sus cierres y su decorador (una función envuelta);
        - las funciones y métodos ligados guardados en listas, tuplas, conjuntos y diccionarios nombrados (registros
          de extensiones, receptores de señales), y el __call__ de un objeto de una clase del proyecto;
        - en un módulo o una clase del proyecto, los nombres que usa el código que llega a ellos.
        oro/7: además, desde los VALORES que recibe la llamada (semillas: sus argumentos, también self): la clase de
        cada uno que sea del proyecto y su MRO dentro del proyecto, el módulo de esas clases y lo que alcanzan todos
        sus métodos; un nivel dentro de las listas, tuplas, conjuntos y diccionarios recibidos. Y functools.partial
        (.func), los registros de singledispatch (.registry) y __wrapped__.
        Devuelve (módulos [(nombre, dict)], nombres de todo el código alcanzado, recortado). Con más de
        ALCANCE_PROFUNDIDAD saltos o más de ALCANCE_FUNCIONES funciones, recortado = True."""
        fn_t = types.FunctionType
        g_desc = fn_t.__dict__["__globals__"]
        c_desc = fn_t.__dict__["__code__"]
        cl_desc = fn_t.__dict__["__closure__"]
        celda = types.CellType.__dict__["cell_contents"]
        metodo_func = types.MethodType.__dict__["__func__"]
        dict_f = fn_t.__dict__["__dict__"]
        parcial_func = functools.partial.__dict__["func"]
        mods, vistos_mod = [], set()
        funciones, nombres_todos = set(), set(obs.nombres)
        recortado = [False]
        cola = [(obs.nombres, obs.copia.__globals__, 0)]

        def modulo_de(gl):
            nombre = _buscar(gl, "__name__") if type(gl) is dict else None
            if type(nombre) is str and nombre in proyecto and id(gl) not in vistos_mod:
                vistos_mod.add(id(gl))
                mods.append((nombre, gl))
            return type(nombre) is str and nombre in proyecto

        def envueltas(f, prof):
            """Lo que guarda la función en su __dict__: __wrapped__ (functools.wraps) y el registro de singledispatch."""
            try:
                fd = dict_f.__get__(f, fn_t)
            except Exception:  # noqa: BLE001
                return
            if type(fd) is not dict:
                return
            for clave in ("__wrapped__", "registry"):
                x = _buscar(fd, clave)
                if type(x) is types.MappingProxyType:
                    for e in types.MappingProxyType.values(x):
                        valor(e, set(), prof + 1)
                elif x is not None:
                    valor(x, set(), prof + 1)

        def funcion(f, prof):
            if id(f) in funciones:
                return
            if len(funciones) >= ALCANCE_FUNCIONES or prof > ALCANCE_PROFUNDIDAD:
                recortado[0] = True
                return
            gl = g_desc.__get__(f, fn_t)
            if not modulo_de(gl):
                funciones.add(id(f))
                envueltas(f, prof)                       # singledispatch, wraps: la envoltura es ajena, lo de dentro no
                return                                   # ajena al proyecto: no se sigue
            funciones.add(id(f))
            try:
                codigo = c_desc.__get__(f, fn_t)
                nombres = _nombres_del_codigo(codigo) if type(codigo) is types.CodeType else set()
            except Exception:  # noqa: BLE001
                recortado[0] = True
                return
            nombres_todos.update(nombres)
            cola.append((nombres, gl, prof + 1))
            envueltas(f, prof)
            for c in cl_desc.__get__(f, fn_t) or ():
                try:
                    valor(celda.__get__(c, types.CellType), nombres, prof + 1)
                except ValueError:                       # celda vacía
                    pass

        def valor(v, nombres, prof):
            t_ = type(v)
            if t_ is fn_t:
                funcion(v, prof)
            elif t_ is types.MethodType:
                f = metodo_func.__get__(v, t_)
                if type(f) is fn_t:
                    funcion(f, prof)
            elif t_ is staticmethod or t_ is classmethod:
                f = t_.__dict__["__func__"].__get__(v, t_)
                if type(f) is fn_t:
                    funcion(f, prof)
            elif t_ is functools.partial:
                valor(parcial_func.__get__(v, t_), nombres, prof + 1)
            elif t_ is property:
                for parte in ("fget", "fset", "fdel"):
                    f = property.__dict__[parte].__get__(v, t_)
                    if type(f) is fn_t:
                        funcion(f, prof + 1)
            elif t_ is list or t_ is tuple or t_ is set or t_ is frozenset:
                if _sin_funciones(v):
                    return                               # solo escalares o secuencias de escalares: nada que seguir
                n = 0
                for e in v:
                    n += 1
                    if n > ALCANCE_ELEMENTOS:
                        recortado[0] = True
                        break
                    valor(e, nombres, prof + 1)
            elif t_ is dict:
                if _sin_funciones(tuple(dict.values(v))):
                    return
                n = 0
                for e in dict.values(v):
                    n += 1
                    if n > ALCANCE_ELEMENTOS:
                        recortado[0] = True
                        break
                    valor(e, nombres, prof + 1)
            else:
                mro = _mro(t_)
                if _hay(mro, types.ModuleType):
                    md = _modulo_dict(v)
                    if type(md) is dict and modulo_de(md):
                        cola.append((nombres, md, prof + 1))
                elif _hay(mro, type):
                    try:
                        m = _TD["__module__"].__get__(v, type)
                    except Exception:  # noqa: BLE001
                        m = None
                    if type(m) is str and m in proyecto:
                        mod = sys.modules.get(m)
                        md = _modulo_dict(mod) if mod is not None else None
                        if type(md) is dict:
                            modulo_de(md)
                        cola.append((nombres, _dict_de_clase(v), prof + 1))
                else:
                    m = None
                    try:
                        m = _TD["__module__"].__get__(t_, type)
                    except Exception:  # noqa: BLE001
                        pass
                    if type(m) is str and m in proyecto:  # un objeto invocable del proyecto: su __call__
                        llamar = _dict_de_clase(t_).get("__call__")
                        if type(llamar) is fn_t:
                            funcion(llamar, prof + 1)

        def clase_del_proyecto(c):
            try:
                m = _TD["__module__"].__get__(c, type)
            except Exception:  # noqa: BLE001
                return None
            return m if type(m) is str and m in proyecto else None

        def semilla(v, nivel):
            """Un valor recibido: si es (o es una instancia de) una clase del proyecto, sus clases del proyecto en el
            MRO, sus módulos y todos sus métodos; un nivel dentro de un contenedor básico; funciones, tal cual."""
            t_ = type(v)
            if t_ is list or t_ is tuple or t_ is set or t_ is frozenset or t_ is dict:
                if nivel > 0:
                    return
                n = 0
                for e in (dict.values(v) if t_ is dict else v):
                    n += 1
                    if n > ALCANCE_ELEMENTOS:
                        recortado[0] = True
                        break
                    semilla(e, 1)
                return
            if t_ is fn_t or t_ is types.MethodType or t_ is functools.partial:
                valor(v, set(), 1)
                return
            mro = _mro(t_)
            clases = _mro(v) if _hay(mro, type) else mro       # una clase recibida (cls) o una instancia
            for c in clases:
                m = clase_del_proyecto(c)
                if m is None:
                    continue
                mod = sys.modules.get(m)
                md = _modulo_dict(mod) if mod is not None else None
                if type(md) is dict:
                    modulo_de(md)
                for x in list(dict.values(_dict_de_clase(c))):
                    valor(x, set(), 1)

        for v in semillas:
            try:
                semilla(v, 0)
            except Exception:  # noqa: BLE001 (el alcance nunca rompe la llamada)
                recortado[0] = True

        while cola:
            nombres, gl, prof = cola.pop()
            if prof > ALCANCE_PROFUNDIDAD:
                recortado[0] = True
                continue
            try:
                items = list(dict.items(gl))
            except (RuntimeError, TypeError):
                recortado[0] = True
                continue
            for k, v in items:
                if type(k) is str and k in nombres:
                    valor(v, nombres, prof)
        return mods, nombres_todos, recortado[0]

    def tomar(self, obs: "Observada", semillas=()) -> dict:
        proyecto = self.g.modulos_proyecto()
        glob, opacos = {}, set()
        presupuesto = [ESTADO_NODOS_LLAMADA]
        self._modulo(obs.copia.__globals__, "", proyecto, glob, opacos, presupuesto)
        hechos = {id(obs.copia.__globals__)}
        try:
            alcanzados, nombres_alcance, recortado = self.alcanzados(obs, proyecto, semillas)
        except Exception:  # noqa: BLE001 (el alcance nunca rompe la llamada)
            alcanzados, nombres_alcance, recortado = [], set(obs.nombres), True
        if recortado:
            opacos.add(RECORTADO)
        for nombre, gl in list(self.g.modulos_estado()) + alcanzados:
            if id(gl) not in hechos:
                hechos.add(id(gl))
                self._modulo(gl, nombre + ".", proyecto, glob, opacos, presupuesto)
        fun = {}
        for etiqueta, valor in (("__defaults__", obs.copia.__defaults__), ("__kwdefaults__", obs.copia.__kwdefaults__),
                                ("__dict__", {k: v for k, v in dict.items(obs.funcion.__dict__)
                                              if not (type(k) is str and k in ("__signature__", "__wrapped__"))})):
            h = Huella(proyecto)                  # la función tiene su propio presupuesto
            try:
                fun[etiqueta] = h.valor(valor, 1)
            except Exception:  # noqa: BLE001
                fun[etiqueta], h.opaco = ("error",), True
            if h.opaco:
                opacos.add(etiqueta)
        entorno = getattr(os.environ, "_data", None)
        n = len(sys.modules)
        if self._mods[0] != n:                    # se vuelve a leer solo si cambia el número de módulos
            self._mods = (n, frozenset(sys.modules))
        return {"g": glob, "f": fun, "opacos": opacos, "nombres": nombres_alcance, "semillas": semillas,
                "env": dict(entorno) if type(entorno) is dict else dict(os.environ),
                "random": random.getstate(), "mods": self._mods[1]}

    def antes(self, obs: "Observada", args=(), kwargs=None):
        try:
            # oro/7: los valores que recibe la llamada también abren alcance (sus clases del proyecto y sus módulos)
            semillas = tuple(args) + (tuple(dict.values(kwargs)) if type(kwargs) is dict else ())
            return self.tomar(obs, semillas)
        except Exception as exc:  # noqa: BLE001 (la huella nunca rompe la llamada: se marca opaca)
            self.g.aviso_estado(f"{obs.objetivo}: no se pudo tomar la huella del estado: {type(exc).__name__}: {exc}")
            return None

    def despues(self, obs: "Observada", foto):
        if foto is None:
            return [], ["<sin huella del estado>"]
        try:
            return self.cambios(obs, foto, self.tomar(obs, foto.get("semillas", ())))
        except Exception as exc:  # noqa: BLE001
            self.g.aviso_estado(f"{obs.objetivo}: no se pudo comparar la huella del estado: {type(exc).__name__}: {exc}")
            return [], ["<sin huella del estado>"]

    def cambios(self, obs: "Observada", a: dict, b: dict) -> tuple[list, list]:
        r = []
        for zona, prefijo in (("g", "global "), ("f", "")):
            for k in sorted(set(a[zona]) | set(b[zona])):
                ta, tb = a[zona].get(k), b[zona].get(k)
                if ta != tb:
                    tipo = "añadido" if ta is None else ("borrado" if tb is None else "cambiado")
                    r.append(f"{prefijo}{k}: {tipo}" + (f" {_resumen(tb)}" if tb is not None else ""))
        for k in sorted(set(a["env"]) | set(b["env"]), key=repr):
            va, vb = a["env"].get(k), b["env"].get(k)
            if va != vb:
                nombre = k.decode("utf-8", "replace") if type(k) is bytes else str(k)
                tipo = "añadida" if va is None else ("quitada" if vb is None else "cambiada")
                r.append(f"os.environ[{nombre}]: {tipo}" + (f" {_resumen(('v', vb))}" if vb is not None else ""))
        if a["random"] != b["random"]:
            r.append("random: estado cambiado")
        if a["mods"] != b["mods"]:
            tops = self.g.raices_proyecto()
            for n in sorted(b["mods"] - a["mods"]):
                if n.split(".")[0] in tops:
                    r.append(f"sys.modules: +{n}")
            for n in sorted(a["mods"] - b["mods"]):
                if n.split(".")[0] in tops:
                    r.append(f"sys.modules: -{n}")
        nombres = obs.nombres | a.get("nombres", set()) | b.get("nombres", set())
        opacos = sorted(n for n in (a["opacos"] | b["opacos"])
                        if n in ("__defaults__", "__kwdefaults__", "__dict__", RECORTADO, AGOTADO)
                        or n.endswith("*")
                        or n.rsplit(".", 1)[-1] in nombres)
        return r, opacos


# ----------------------------------------------------------------------------------------------------------------
# Trampolín: cambiar el __code__ de la función por uno que llama a la copia y graba
# ----------------------------------------------------------------------------------------------------------------

_contador_trampolines = [0]


def _fabricar_codigo(original: types.FunctionType, nombre_llamada: str, asincrona: bool) -> types.CodeType:
    libres = list(original.__code__.co_freevars)
    nunca = nombre_llamada + "_nunca"
    params = ", ".join(libres)
    toca = f"        if {nunca}: ({params},)\n" if libres else ""
    cabecera = "async def" if asincrona else "def"
    espera = "await " if asincrona else ""
    fuente = (
        f"def __oro_fabrica({params}):\n"
        f"    {cabecera} __oro_trampolin(*__oro_a, **__oro_k):\n"
        f"{toca}"
        f"        return {espera}{nombre_llamada}(__oro_a, __oro_k)\n"
        f"    return __oro_trampolin\n"
    )
    espacio: dict = {}
    exec(compile(fuente, "<oro_plugin>", "exec"), espacio)  # noqa: S102 (código generado aquí, sin entrada externa)
    tramp = espacio["__oro_fabrica"](*([None] * len(libres)))
    codigo = tramp.__code__
    if codigo.co_freevars != original.__code__.co_freevars:
        raise RuntimeError(f"variables libres distintas: {codigo.co_freevars} != {original.__code__.co_freevars}")
    reemplazos = {"co_name": original.__code__.co_name}
    if hasattr(codigo, "co_qualname"):
        reemplazos["co_qualname"] = original.__code__.co_qualname
    return codigo.replace(**reemplazos)


class Observada:
    """Una función observada: su objeto, la copia intacta y lo necesario para restaurarla."""

    def __init__(self, objetivo: str, funcion: types.FunctionType, envoltura: str):
        self.objetivo = objetivo
        self.funcion = funcion
        self.envoltura = envoltura
        self.codigo_original = funcion.__code__
        self.defaults = funcion.__defaults__
        self.kwdefaults = funcion.__kwdefaults__
        self.tenia_signature = "__signature__" in funcion.__dict__
        self.signature_previa = funcion.__dict__.get("__signature__")
        copia = types.FunctionType(funcion.__code__, funcion.__globals__, funcion.__name__,
                                   funcion.__defaults__, funcion.__closure__)
        copia.__kwdefaults__ = funcion.__kwdefaults__
        copia.__qualname__ = funcion.__qualname__
        copia.__module__ = funcion.__module__
        copia.__doc__ = funcion.__doc__
        copia.__dict__.update({k: v for k, v in funcion.__dict__.items() if k != "__signature__"})
        try:
            copia.__annotations__ = dict(funcion.__annotations__)
        except Exception:  # noqa: BLE001
            pass
        self.copia = copia
        self.nombres = _nombres_del_codigo(funcion.__code__)
        self.nombre_llamada = ""
        self.instalada = False

    def instalar(self, grabadora: "Grabadora") -> None:
        _contador_trampolines[0] += 1
        n = _contador_trampolines[0]
        self.nombre_llamada = f"__oro_llamada_{os.getpid()}_{n}"
        asincrona = bool(self.codigo_original.co_flags & CO_COROUTINE)
        copia = self.copia
        objetivo = self.objetivo

        efectos = grabadora.efectos
        estado = grabadora.estado_proceso
        obs = self

        if asincrona:
            async def llamada(args, kwargs):
                foto = estado.antes(obs, args, kwargs)
                marca = efectos.abrir()
                try:
                    resultado = await copia(*args, **kwargs)
                except BaseException as exc:
                    cambio = estado.despues(obs, foto)
                    grabadora.registrar(objetivo, args, kwargs, None, exc, efectos.cerrar(marca), cambio)
                    raise
                cambio = estado.despues(obs, foto)
                grabadora.registrar(objetivo, args, kwargs, resultado, None, efectos.cerrar(marca), cambio)
                return resultado
        else:
            def llamada(args, kwargs):
                foto = estado.antes(obs, args, kwargs)
                marca = efectos.abrir()
                try:
                    resultado = copia(*args, **kwargs)
                except BaseException as exc:
                    cambio = estado.despues(obs, foto)
                    grabadora.registrar(objetivo, args, kwargs, None, exc, efectos.cerrar(marca), cambio)
                    raise
                cambio = estado.despues(obs, foto)
                grabadora.registrar(objetivo, args, kwargs, resultado, None, efectos.cerrar(marca), cambio)
                return resultado

        setattr(builtins, self.nombre_llamada, llamada)
        setattr(builtins, self.nombre_llamada + "_nunca", False)
        try:
            firma = inspect.signature(copia)
        except (TypeError, ValueError):
            firma = None
        codigo = _fabricar_codigo(self.funcion, self.nombre_llamada, asincrona)
        self.funcion.__code__ = codigo
        self.funcion.__defaults__ = None
        self.funcion.__kwdefaults__ = None
        if firma is not None:
            self.funcion.__signature__ = firma
        self.instalada = True

    def restaurar(self) -> None:
        if not self.instalada:
            return
        self.funcion.__code__ = self.codigo_original
        self.funcion.__defaults__ = self.defaults
        self.funcion.__kwdefaults__ = self.kwdefaults
        if self.tenia_signature:
            self.funcion.__signature__ = self.signature_previa
        else:
            self.funcion.__dict__.pop("__signature__", None)
        for nombre in (self.nombre_llamada, self.nombre_llamada + "_nunca"):
            if hasattr(builtins, nombre):
                delattr(builtins, nombre)
        self.instalada = False


def resolver_objetivo(objetivo: str):
    """'paquete.modulo:funcion' o 'paquete.modulo:Clase.metodo' -> (función python, envoltura, motivo_error)."""
    import importlib

    if ":" not in objetivo:
        return None, None, "falta ':' (formato paquete.modulo:funcion)"
    modulo_nombre, ruta = objetivo.split(":", 1)
    try:
        modulo = importlib.import_module(modulo_nombre)
    except Exception as exc:  # noqa: BLE001
        return None, None, f"no se pudo importar {modulo_nombre}: {type(exc).__name__}: {exc}"
    partes = ruta.split(".")
    contenedor = modulo
    for p in partes[:-1]:
        contenedor = getattr(contenedor, p, None)
        if contenedor is None:
            return None, None, f"no existe {p} en {modulo_nombre}"
    nombre = partes[-1]
    if isinstance(contenedor, type):
        bruto = inspect.getattr_static(contenedor, nombre, None)
    else:
        bruto = getattr(contenedor, nombre, None)
    if bruto is None:
        return None, None, f"no existe {ruta} en {modulo_nombre}"
    envoltura = "directa"
    if isinstance(bruto, (staticmethod, classmethod)):
        envoltura = type(bruto).__name__
        bruto = bruto.__func__
    if isinstance(bruto, property):
        return None, None, "es una propiedad (no se observa)"
    funcion = bruto
    # decoradores con functools.wraps: si la función tiene variables libres de un decorador, se sigue __wrapped__
    vistos = 0
    while not isinstance(funcion, types.FunctionType) and hasattr(funcion, "__wrapped__") and vistos < 10:
        funcion = funcion.__wrapped__
        envoltura = "interior (__wrapped__)"
        vistos += 1
    if not isinstance(funcion, types.FunctionType):
        return None, None, f"no es una función de Python ({type(funcion).__name__})"
    flags = funcion.__code__.co_flags
    if flags & (CO_GENERATOR | CO_ASYNC_GENERATOR):
        return None, None, "es un generador (no se observa en esta versión)"
    return funcion, envoltura, None


# ----------------------------------------------------------------------------------------------------------------
# Fijado: reloj, uuid, random
# ----------------------------------------------------------------------------------------------------------------

class Fijador:
    """Fija el reloj, uuid y random por prueba. Se usa también desde instantaneas.py."""

    VALIDOS = ("reloj", "uuid", "random", "csrf", "hashes", "hashes_resumen")

    def __init__(self, que: list[str]):
        self.que = list(que)
        self._congelador = None
        self._uuid_obs: list = []
        self._clave = "sin-prueba"
        self._n_uuid = 0
        self._n_urandom = 0
        self._urandom_original = None
        self.errores: list[str] = []

    def marcas(self) -> list[str]:
        nombres = {"reloj": "fecha", "uuid": "uuid", "random": "random", "hashes": "urandom"}
        return [nombres[q] for q in self.que if q in nombres]

    def preparar(self) -> None:
        if "uuid" in self.que:
            fijador = self

            def uuid4_fijo():
                fijador._n_uuid += 1
                h = hashlib.sha256(f"{fijador._clave}#{fijador._n_uuid}".encode()).digest()[:16]
                return _uuid_mod.UUID(bytes=h, version=4)

            def uuid1_fijo(node=None, clock_seq=None):
                fijador._n_uuid += 1
                h = hashlib.sha256(f"{fijador._clave}#1#{fijador._n_uuid}".encode()).digest()[:16]
                return _uuid_mod.UUID(bytes=h, version=1)

            for nombre, sustituto in (("uuid4", uuid4_fijo), ("uuid1", uuid1_fijo)):
                original = getattr(_uuid_mod, nombre)
                # mismo truco que con las funciones observadas: se cambia el __code__ para alcanzar
                # también los `from uuid import uuid4` ya importados.
                guardado = (original, original.__code__, original.__defaults__, original.__kwdefaults__)
                nombre_global = f"__oro_{nombre}_{os.getpid()}"
                setattr(builtins, nombre_global, sustituto)
                fuente = f"def {nombre}(*a, **k):\n    return {nombre_global}(*a, **k)\n"
                espacio: dict = {}
                exec(compile(fuente, "<oro_plugin>", "exec"), espacio)  # noqa: S102
                original.__code__ = espacio[nombre].__code__
                original.__defaults__ = None
                original.__kwdefaults__ = None
                self._uuid_obs.append((guardado, nombre_global))
        if "hashes" in self.que:
            # os.urandom determinista por prueba: las sales de argon2, bcrypt o pbkdf2 de Django, secrets y
            # SystemRandom salen iguales en cada grabación y se graba el hash REAL (algoritmo, parámetros, sal y
            # resumen). Se cambian os.urandom y random._urandom (el que usan SystemRandom y secrets).
            fijador = self

            def urandom_fijo(n):
                fijador._n_urandom += 1
                salida = b""
                bloque = 0
                while len(salida) < n:
                    salida += hashlib.sha256(f"{fijador._clave}#u#{fijador._n_urandom}#{bloque}".encode()).digest()
                    bloque += 1
                return salida[:n]

            original = os.urandom
            self._urandom_original = (original, getattr(random, "_urandom", None))
            os.urandom = urandom_fijo
            if hasattr(random, "_urandom"):
                random._urandom = urandom_fijo
            # N4: también los `from os import urandom` hechos antes (atributos de módulo que apuntan al original).
            # No alcanza a variables locales, cierres ni al generador de OpenSSL (ssl, cryptography).
            self._urandom_modulos = []
            for nombre_mod, mod in list(sys.modules.items()):
                if mod is None or mod is os or mod is random:
                    continue
                try:
                    atributos = vars(mod)
                except TypeError:
                    continue
                for nombre_attr, valor in list(atributos.items()):
                    if valor is original:
                        try:
                            setattr(mod, nombre_attr, urandom_fijo)
                            self._urandom_modulos.append((mod, nombre_attr))
                        except Exception:  # noqa: BLE001
                            pass
        if "reloj" in self.que:
            try:
                import freezegun  # noqa: F401
            except ImportError:
                self.errores.append("reloj: freezegun no está instalado; el reloj NO se fijó")

    def empezar(self, clave: str) -> None:
        self._clave = clave
        self._n_uuid = 0
        self._n_urandom = 0
        if "random" in self.que:
            self.sembrar(clave)
        if "reloj" in self.que and not self.errores:
            import freezegun

            kwargs = {"tick": False}
            if "real_asyncio" in inspect.signature(freezegun.freeze_time).parameters:
                kwargs["real_asyncio"] = True
            self._congelador = freezegun.freeze_time(INSTANTE_FIJO, **kwargs)
            self._congelador.start()

    def sembrar(self, clave: str) -> None:
        semilla = int(hashlib.sha256(clave.encode()).hexdigest()[:8], 16)
        random.seed(semilla)
        np = sys.modules.get("numpy")
        if np is not None:
            try:
                np.random.seed(semilla)
            except Exception:  # noqa: BLE001
                pass

    def terminar(self) -> None:
        if self._congelador is not None:
            try:
                self._congelador.stop()
            finally:
                self._congelador = None

    def deshacer(self) -> None:
        self.terminar()
        if self._urandom_original is not None:
            os.urandom = self._urandom_original[0]
            if self._urandom_original[1] is not None:
                random._urandom = self._urandom_original[1]
            for mod, nombre_attr in getattr(self, "_urandom_modulos", []):
                try:
                    setattr(mod, nombre_attr, self._urandom_original[0])
                except Exception:  # noqa: BLE001
                    pass
            self._urandom_modulos = []
            self._urandom_original = None
        for (original, codigo, defaults, kwdefaults), nombre_global in self._uuid_obs:
            original.__code__ = codigo
            original.__defaults__ = defaults
            original.__kwdefaults__ = kwdefaults
            if hasattr(builtins, nombre_global):
                delattr(builtins, nombre_global)
        self._uuid_obs = []


# ----------------------------------------------------------------------------------------------------------------
# Efectos en la base: lo que la función escribe (INSERT, UPDATE, DELETE) mientras está en marcha
# ----------------------------------------------------------------------------------------------------------------

_RE_COMENTARIOS = re.compile(r"\A(?:\s+|/\*.*?\*/|--[^\n]*(?:\n|\Z))+", re.S)
_ESCRITURA = {"INSERT": "insert", "UPDATE": "update", "DELETE": "delete", "MERGE": "merge", "REPLACE": "replace",
              "UPSERT": "upsert", "TRUNCATE": "truncate"}
_DDL = {"CREATE", "ALTER", "DROP", "RENAME", "COMMENT", "GRANT", "REVOKE", "VACUUM", "REINDEX", "CLUSTER"}
_CONTROL = {"BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE", "START", "END", "SET", "RESET", "DEALLOCATE",
            "PREPARE", "LISTEN", "UNLISTEN", "DISCARD"}
_LECTURA = {"SELECT", "SHOW", "VALUES", "TABLE", "DESCRIBE", "DESC", "FETCH", "DECLARE", "CLOSE", "MOVE"}


def _palabras_nivel_cero(sql: str):
    """Palabras fuera de paréntesis, comillas y comentarios, en mayúsculas y en orden."""
    palabras, prof, i, n = [], 0, 0, len(sql)
    while i < n:
        c = sql[i]
        if c in "'\"`":
            fin = sql.find(c, i + 1)
            i = n if fin < 0 else fin + 1
            continue
        if sql.startswith("/*", i):
            fin = sql.find("*/", i + 2)
            i = n if fin < 0 else fin + 2
            continue
        if sql.startswith("--", i):
            fin = sql.find("\n", i)
            i = n if fin < 0 else fin + 1
            continue
        if c == "(":
            prof += 1
        elif c == ")":
            prof = max(0, prof - 1)
        elif c.isalpha() or c == "_":
            j = i
            while j < n and (sql[j].isalnum() or sql[j] in "_."):
                j += 1
            if prof == 0:
                palabras.append(sql[i:j].upper())
            i = j
            continue
        i += 1
    return palabras


def clasificar_sentencia(sql: str):
    """-> (tipo, operacion): tipo es «escritura», «lectura», «control» (transacción, sesión) o «desconocida».
    Quita los comentarios iniciales; resuelve WITH ... (INSERT|UPDATE|DELETE|MERGE) mirando la sentencia principal
    fuera de paréntesis; SELECT con FOR UPDATE o INTO, COPY ... FROM, DDL y TRUNCATE escriben; CALL, DO, EXECUTE
    y lo que no se reconozca es «desconocida» (no se sabe si escribe: la línea será débil)."""
    texto = _RE_COMENTARIOS.sub("", sql or "")
    palabras = _palabras_nivel_cero(texto)
    if not palabras:
        return "control", "vacia"
    primera = palabras[0]
    if primera == "WITH":
        principal = next((p for p in palabras[1:] if p in _ESCRITURA or p == "SELECT"), None)
        if principal in _ESCRITURA:
            return "escritura", _ESCRITURA[principal]
        primera = principal or "WITH"
    if primera in _ESCRITURA:
        return "escritura", _ESCRITURA[primera]
    if primera == "COPY":
        return ("escritura", "copy") if "FROM" in palabras else ("lectura", "copy")
    if primera in _DDL:
        return "escritura", "ddl"
    if primera == "SELECT":
        if "INTO" in palabras or ("FOR" in palabras and "UPDATE" in palabras[palabras.index("FOR"):]):
            return "escritura", "select_escribe"
        return "lectura", "select"
    if primera == "EXPLAIN":
        return ("desconocida", "explain_analyze") if "ANALYZE" in palabras else ("lectura", "explain")
    if primera == "PRAGMA":
        return ("desconocida", "pragma") if "=" in texto else ("lectura", "pragma")
    if primera in _LECTURA:
        return "lectura", primera.lower()
    if primera in _CONTROL:
        return "control", primera.lower()
    return "desconocida", primera.lower()


def _nombre_punto(sql: str):
    """Nombre del savepoint en SAVEPOINT x / ROLLBACK TO [SAVEPOINT] x / RELEASE [SAVEPOINT] x (sin comillas)."""
    m = re.search(r"(?:SAVEPOINT|TO|RELEASE)\s+(?:SAVEPOINT\s+)?[`\"\[]?([\w.]+)[`\"\]]?\s*;?\s*$",
                  _RE_COMENTARIOS.sub("", sql or "").strip(), re.I)
    return m.group(1) if m else None


def tabla_de(sql: str):
    texto = _RE_COMENTARIOS.sub("", sql or "")
    for patron in (r"\b(?:INSERT|REPLACE|UPSERT)\s+(?:OR\s+\w+\s+)?INTO\s+[`\"\[]?([\w.]+)",
                   r"\bUPDATE\s+(?:OR\s+\w+\s+)?[`\"\[]?([\w.]+)", r"\bDELETE\s+FROM\s+[`\"\[]?([\w.]+)",
                   r"\bMERGE\s+INTO\s+[`\"\[]?([\w.]+)", r"\bTRUNCATE\s+(?:TABLE\s+)?[`\"\[]?([\w.]+)",
                   r"\bCOPY\s+[`\"\[]?([\w.]+)", r"\b(?:CREATE|ALTER|DROP)\s+\w+\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?"
                                                 r"[`\"\[]?([\w.]+)"):
        m = re.search(patron, texto, re.I)
        if m:
            return m.group(1)
    return "?"


def tabla_y_operacion(sql: str):
    """Compatibilidad: (tabla, operación) de una sentencia."""
    return tabla_de(sql), clasificar_sentencia(sql)[1]


class EfectosBase:
    """Apunta cada sentencia que escribe en la base mientras hay una llamada observada en marcha (pila por hilo;
    una llamada anidada también cuenta para la de fuera). Se engancha a:
    - SQLAlchemy: evento before_cursor_execute de Engine (ORM y core);
    - Django: CursorWrapper.execute/executemany (ORM, update(), bulk y SQL a mano);
    - sqlite3 de serie: sqlite3.connect -> set_trace_callback.
    No ve escrituras hechas desde otro hilo o proceso sin llamada observada en su pila, ni las de clientes que no
    pasan por esos tres caminos (asyncpg directo, Mongo, Redis...): el índice dice qué ganchos había."""

    def __init__(self, grabadora):
        self.g = grabadora
        self.local = threading.local()
        self.ganchos = []
        self._deshacer = []
        self.pendientes = {}   # clave de conexión -> efectos aún sin commit/rollback (se cierran con su «final»)
        self.puntos = {}       # clave de conexión -> savepoints abiertos

    def terminar_transaccion(self, clave, final):
        for efecto in self.pendientes.pop(clave, []):
            if efecto.get("final") is None:
                efecto["final"] = final
        self.puntos.pop(clave, None)

    # Savepoints (N8): pila por conexión de (nombre, cuántos efectos pendientes había al abrirlo). Un ROLLBACK TO
    # deja en «rollback» los efectos apuntados desde ese savepoint; un RELEASE solo lo cierra (sus efectos siguen
    # pendientes de la transacción de fuera).
    def abrir_punto(self, clave, nombre):
        self.puntos.setdefault(clave, []).append((nombre, len(self.pendientes.get(clave, []))))

    def deshacer_punto(self, clave, nombre):
        pila = self.puntos.get(clave, [])
        for i in range(len(pila) - 1, -1, -1):
            if pila[i][0] == nombre or nombre is None:
                desde = pila[i][1]
                pendientes = self.pendientes.get(clave, [])
                for efecto in pendientes[desde:]:
                    if efecto.get("final") is None:
                        efecto["final"] = "rollback"
                del pendientes[desde:]
                del pila[i + 1:]   # los savepoints de dentro desaparecen; el deshecho sigue abierto (ROLLBACK TO)
                return

    def cerrar_punto(self, clave, nombre):
        pila = self.puntos.get(clave, [])
        for i in range(len(pila) - 1, -1, -1):
            if pila[i][0] == nombre or nombre is None:
                del pila[i:]
                return

    def _pila(self):
        pila = getattr(self.local, "pila", None)
        if pila is None:
            pila = self.local.pila = []
        return pila

    def abrir(self):
        lista = []
        self._pila().append(lista)
        return lista

    def cerrar(self, lista):
        pila = self._pila()
        for i in range(len(pila) - 1, -1, -1):
            if pila[i] is lista:
                del pila[i]
                break
        return lista

    def apuntar(self, sql, parametros, muchos=False, clave=None):
        try:
            texto = sql if isinstance(sql, str) else str(sql)
        except Exception:  # noqa: BLE001
            return
        tipo, operacion = clasificar_sentencia(texto)
        if tipo == "control":
            # fin de transacción y savepoints vistos en las propias sentencias (sqlite3 de serie, Django y los
            # SAVEPOINT / ROLLBACK TO / RELEASE que SQLAlchemy emite como SQL; su commit y rollback van por eventos)
            palabras = _palabras_nivel_cero(_RE_COMENTARIOS.sub("", texto))
            if clave and clave[0] == "sa" and operacion in ("commit", "end", "rollback") and "TO" not in palabras:
                return
            nombre = _nombre_punto(texto)
            if operacion in ("commit", "end"):
                self.terminar_transaccion(clave, "commit")
            elif operacion == "rollback" and "TO" in palabras:
                self.deshacer_punto(clave, nombre)
            elif operacion == "rollback":
                self.terminar_transaccion(clave, "rollback")
            elif operacion == "savepoint":
                self.abrir_punto(clave, nombre)
            elif operacion == "release":
                self.cerrar_punto(clave, nombre)
            return
        if tipo == "lectura":
            return
        pila = self._pila()
        if not pila or getattr(self.g._dentro, "activo", False):
            return
        rep = self.g.representador()
        try:
            if muchos and parametros is not None and not isinstance(parametros, (dict, str)):
                parametros = list(parametros)
            params = rep.valor(parametros)
        except Exception:  # noqa: BLE001
            params = {"__repr__": "<parámetros no representables>"}
            rep.debil = True
        if tipo == "desconocida":
            # no se sabe si escribe (CALL, DO, EXECUTE...): se graba y la línea es débil
            rep.debil = True
            rep.marcas.add("sentencia_desconocida")
        efecto = {"tabla": tabla_de(texto), "operacion": operacion if tipo == "escritura" else "desconocida",
                  "sql": " ".join(texto.split()), "parametros": params, "final": None}
        if muchos:
            efecto["varias_filas"] = True
        self.pendientes.setdefault(clave, []).append(efecto)
        for lista in pila:
            lista.append((efecto, set(rep.marcas), rep.debil))

    def instalar(self):
        try:
            from sqlalchemy import event
            from sqlalchemy.engine import Engine

            def clave_sa(conn):
                try:
                    return ("sa", id(conn.connection.dbapi_connection))
                except Exception:  # noqa: BLE001
                    return ("sa", id(conn))

            def antes(conn, cursor, statement, parameters, context, executemany):
                self.apuntar(statement, parameters, executemany, clave_sa(conn))

            def al_commit(conn):
                self.terminar_transaccion(clave_sa(conn), "commit")

            def al_rollback(conn):
                self.terminar_transaccion(clave_sa(conn), "rollback")

            # los savepoints (begin_nested) se siguen por las sentencias SAVEPOINT / ROLLBACK TO / RELEASE que
            # SQLAlchemy ejecuta (el evento «savepoint» llega sin nombre)
            for nombre, f in (("before_cursor_execute", antes), ("commit", al_commit), ("rollback", al_rollback)):
                event.listen(Engine, nombre, f)
                self._deshacer.append(lambda n=nombre, f=f: event.remove(Engine, n, f))
            self.ganchos.append("sqlalchemy")
            # N1: copia del estado de los objetos justo antes de que el commit los expire, sin consultas
            import weakref

            from sqlalchemy import inspect as sa_inspect
            from sqlalchemy.orm import Session

            global COPIAS_ORM
            COPIAS_ORM = _CopiasORM()

            def copiar(sesion, *a):
                try:
                    for o in list(sesion.identity_map.values()):
                        d = sa_inspect(o).dict
                        COPIAS_ORM[o] = {k: v for k, v in d.items() if not k.startswith("_sa_")}
                except Exception:  # noqa: BLE001
                    pass

            for nombre in ("after_flush_postexec", "before_commit"):
                event.listen(Session, nombre, copiar)
                self._deshacer.append(lambda n=nombre: event.remove(Session, n, copiar))
        except Exception:  # noqa: BLE001 (no está instalado)
            pass
        try:
            if "django" in sys.modules:
                from django.db.backends import utils as du

                original_ex, original_many = du.CursorWrapper.execute, du.CursorWrapper.executemany
                efectos = self

                from django.db.backends.base.base import BaseDatabaseWrapper as BDW

                original_commit, original_rollback = BDW.commit, BDW.rollback

                def execute(cur, sql, params=None):
                    efectos.apuntar(sql, params, clave=("dj", id(cur.db)))
                    return original_ex(cur, sql, params)

                def executemany(cur, sql, param_list):
                    efectos.apuntar(sql, param_list, True, clave=("dj", id(cur.db)))
                    return original_many(cur, sql, param_list)

                def commit(db):
                    r = original_commit(db)
                    efectos.terminar_transaccion(("dj", id(db)), "commit")
                    return r

                def rollback(db):
                    r = original_rollback(db)
                    efectos.terminar_transaccion(("dj", id(db)), "rollback")
                    return r

                du.CursorWrapper.execute = execute
                du.CursorWrapper.executemany = executemany
                BDW.commit = commit
                BDW.rollback = rollback

                def deshacer_django():
                    du.CursorWrapper.execute = original_ex
                    du.CursorWrapper.executemany = original_many
                    BDW.commit = original_commit
                    BDW.rollback = original_rollback

                self._deshacer.append(deshacer_django)
                self.ganchos.append("django")
        except Exception:  # noqa: BLE001
            pass
        try:
            # sqlite3 de serie: enganche compartido con contar_consultas (una conexión solo admite una traza)
            import _trazas_sqlite

            def traza(id_conexion, sentencia):
                self.apuntar(sentencia, None, clave=("sqlite3", id_conexion))

            _trazas_sqlite.suscribir(traza)
            self._deshacer.append(lambda: _trazas_sqlite.desuscribir(traza))
            self.ganchos.append("sqlite3")
        except Exception:  # noqa: BLE001
            pass

    # Al cerrar la llamada observada, los efectos sin commit ni rollback quedan como «abierta» EN ESA LÍNEA
    # (el dict vivo sigue pendiente: si luego hay commit, lo verá la llamada de fuera que siga abierta).
    @staticmethod
    def resolver(efecto):
        e = {k: v for k, v in efecto.items() if k != "tabla"}
        if e.get("final") is None:
            e["final"] = "abierta"
        return e

    def desinstalar(self):
        for f in reversed(self._deshacer):
            try:
                f()
            except Exception:  # noqa: BLE001
                pass
        self._deshacer = []


# ----------------------------------------------------------------------------------------------------------------
# Grabadora
# ----------------------------------------------------------------------------------------------------------------

class Grabadora:
    def __init__(self, carpeta: str, objetivos: list[str], fijar: list[str]):
        self.carpeta = carpeta
        self.objetivos = objetivos
        self.fijador = Fijador(fijar)
        self.observadas: dict[str, Observada] = {}
        self.estado: dict[str, str] = {o: "pendiente" for o in objetivos}
        self.llamadas: dict[str, list] = {o: [] for o in objetivos}
        self.debiles: dict[str, int] = {o: 0 for o in objetivos}
        self.contadores: dict[tuple, int] = {}
        self.prueba_actual = "<fuera de prueba>"
        self.avisos: list[str] = []
        self.fallos = 0
        self.cerrojo = threading.RLock()
        self._dentro = threading.local()
        self.fecha_real = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
        self.hypothesis = None
        self.efectos = EfectosBase(self)
        self.randomly = None
        self.control = []
        self.raiz: str | None = None
        self.nombres_estado: list[str] = []          # --oro-estado-modulos
        self._estado_mods: list = []
        self._proyecto = (None, set(), set())
        self.estado_proceso = FotoEstado(self)
        self._avisos_estado: set[str] = set()

    def aviso_estado(self, texto: str) -> None:
        if texto not in self._avisos_estado and len(self._avisos_estado) < 50:
            self._avisos_estado.add(texto)
            self.avisar(texto)

    def modulos_proyecto(self) -> set:
        """Módulos cargados cuyo fichero está bajo la raíz del proyecto (fuera de venv y site-packages), más los de
        las funciones observadas. Se recalcula solo cuando cambia sys.modules."""
        n = len(sys.modules)
        if self._proyecto[0] != n:
            nombres = {o.copia.__module__ for o in self.observadas.values()} | set(self.nombres_estado)
            raiz = os.path.normcase(os.path.abspath(self.raiz)) if self.raiz else None
            if raiz:
                for nombre, m in list(sys.modules.items()):
                    if m is None or types.ModuleType not in _mro(type(m)):
                        continue
                    md = _modulo_dict(m)
                    f = _buscar(md, "__file__") if type(md) is dict else None
                    if type(f) is not str:
                        continue
                    fn = os.path.normcase(os.path.abspath(f))
                    if fn.startswith(raiz + os.sep) and not any(x in fn for x in _RUTAS_AJENAS):
                        nombres.add(nombre)
            self._proyecto = (n, nombres, {x.split(".")[0] for x in nombres if type(x) is str})
        return self._proyecto[1]

    def raices_proyecto(self) -> set:
        self.modulos_proyecto()
        return self._proyecto[2]

    def modulos_estado(self) -> list:
        return self._estado_mods

    def representador(self):
        return Representador(normalizar_csrf="csrf" in self.fijador.que,
                             normalizar_hashes="hashes_resumen" in self.fijador.que)

    def avisar(self, texto: str) -> None:
        self.avisos.append(texto)
        sys.stderr.write(f"[oro_plugin] AVISO: {texto}\n")

    def instalar(self) -> None:
        self.efectos.instalar()
        import importlib

        for nombre in self.nombres_estado:
            try:
                m = sys.modules.get(nombre) or importlib.import_module(nombre)
                self._estado_mods.append((nombre, _modulo_dict(m)))
            except Exception as exc:  # noqa: BLE001
                self.avisar(f"--oro-estado-modulos: no se pudo cargar {nombre}: {type(exc).__name__}: {exc}")
                self.fallos += 1
        for objetivo in self.objetivos:
            funcion, envoltura, error = resolver_objetivo(objetivo)
            if error:
                self.estado[objetivo] = f"no observada: {error}"
                self.avisar(f"{objetivo}: {error}")
                continue
            if any(o.funcion is funcion for o in self.observadas.values()):
                self.estado[objetivo] = "no observada: es la misma función que otro objetivo"
                self.avisar(f"{objetivo}: repetido")
                continue
            try:
                obs = Observada(objetivo, funcion, envoltura)
                obs.instalar(self)
            except Exception as exc:  # noqa: BLE001
                self.estado[objetivo] = f"no observada: {type(exc).__name__}: {exc}"
                self.avisar(f"{objetivo}: no se pudo instalar el trampolín: {exc}")
                continue
            self.observadas[objetivo] = obs
            self.estado[objetivo] = "observada"

    def restaurar(self) -> None:
        for obs in self.observadas.values():
            try:
                obs.restaurar()
            except Exception as exc:  # noqa: BLE001
                self.avisar(f"{obs.objetivo}: no se pudo restaurar: {exc}")
                self.fallos += 1
        self.efectos.desinstalar()
        self.fijador.deshacer()

    def registrar(self, objetivo, args, kwargs, resultado, excepcion, efectos=None, estado=None) -> None:
        if getattr(self._dentro, "activo", False):
            return  # llamada hecha mientras se representa otra (p. ej. __repr__ que llama a la función)
        self._dentro.activo = True
        try:
            if isinstance(excepcion, KeyboardInterrupt):
                return
            rep = self.representador()
            try:
                linea = {
                    "args": rep.valor(list(args)),
                    "kwargs": rep.valor(dict(kwargs)),
                    "resultado": rep.valor(resultado) if excepcion is None else None,
                    "excepcion": None if excepcion is None else {
                        "tipo": _nombre_tipo(excepcion) if type(excepcion).__module__ not in ("builtins",)
                        else type(excepcion).__name__,
                        "args": rep.valor(list(excepcion.args)),
                    },
                }
                if efectos:
                    # contrato 1 (oro/2): lo que la llamada escribió en la base, por tabla y en orden. Cada fila
                    # insertada, actualizada o borrada es una entrada con su operación, el SQL y los parámetros.
                    por_tabla: dict = {}
                    for e, marcas, debil in efectos:
                        # copia en este momento: «final» es como estaba la transacción al acabar la llamada
                        por_tabla.setdefault(e["tabla"], []).append(EfectosBase.resolver(e))
                        rep.marcas |= marcas
                        rep.debil = rep.debil or debil
                    linea["efectos_bd"] = por_tabla
                if rep.recursos:
                    # algún argumento o resultado quedó en un marcador de recurso: esa parte no está grabada
                    linea["recursos"] = sorted(rep.recursos)
                if estado:
                    # oro/5: lo que la llamada cambió en el estado del proceso y lo que no se pudo ver
                    cambios, opacos = estado
                    if cambios:
                        linea["estado"] = list(cambios)
                    if opacos:
                        linea["estado_opaco"] = list(opacos)
                texto_prueba = canonico(linea)  # comprueba que es JSON válido
                del texto_prueba
            except Exception as exc:  # noqa: BLE001
                with self.cerrojo:
                    self.fallos += 1
                self.avisar(f"{objetivo}: no se pudo representar una llamada: {type(exc).__name__}: {exc}")
                return
            with self.cerrojo:
                clave = (objetivo, self.prueba_actual)
                orden = self.contadores.get(clave, 0) + 1
                self.contadores[clave] = orden
                if len(self.llamadas[objetivo]) >= MAX_LLAMADAS_POR_FUNCION:
                    if self.estado[objetivo] == "observada":
                        self.estado[objetivo] = "recortada"
                        self.avisar(f"{objetivo}: más de {MAX_LLAMADAS_POR_FUNCION} llamadas; se dejó de grabar")
                    return
                linea["prueba"] = self.prueba_actual
                linea["orden"] = orden
                linea["normalizado"] = sorted(set(self.fijador.marcas()) | rep.marcas)
                self.llamadas[objetivo].append(linea)
                if rep.debil:
                    self.debiles[objetivo] += 1
        finally:
            self._dentro.activo = False

    def fichero_de(self, objetivo: str) -> str:
        modulo, ruta = objetivo.split(":", 1)
        nombre = f"{modulo}__{ruta}.jsonl"
        return re.sub(r"[^A-Za-z0-9_.\-]", "_", nombre)

    def escribir(self, orden: str, raiz: str, resultado_pruebas: dict) -> int:
        """Escribe los .jsonl y el índice. Devuelve cuántos problemas impiden dar el oro por completo."""
        carpeta_oro = os.path.join(self.carpeta, "oro")
        os.makedirs(carpeta_oro, exist_ok=True)
        problemas = self.fallos + len(self.fijador.errores)
        funciones = []
        for objetivo in self.objetivos:
            lineas = sorted(self.llamadas.get(objetivo, []), key=lambda l: (l["prueba"], l["orden"]))
            fichero = self.fichero_de(objetivo)
            estado = self.estado.get(objetivo, "pendiente")
            if estado == "observada" and not lineas:
                estado = "sin llamadas"
            if estado != "observada":
                problemas += 1
            if estado.startswith("no observada"):
                fichero_escrito = None
            else:
                with open(os.path.join(carpeta_oro, fichero), "w", encoding="utf-8", newline="\n") as f:
                    for linea in lineas:
                        f.write(canonico(linea) + "\n")
                fichero_escrito = fichero
            funciones.append({
                "objetivo": objetivo,
                "fichero": fichero_escrito,
                "estado": estado,
                "envoltura": self.observadas[objetivo].envoltura if objetivo in self.observadas else None,
                "llamadas": len(lineas),
                "pruebas": len({l["prueba"] for l in lineas}),
                "llamadas_debiles": self.debiles.get(objetivo, 0),
                "llamadas_con_recursos": sum(1 for l in lineas if l.get("recursos")),
                "llamadas_con_efectos_bd": sum(1 for l in lineas if l.get("efectos_bd")),
                "llamadas_con_estado": sum(1 for l in lineas if l.get("estado")),
                "llamadas_con_estado_opaco": sum(1 for l in lineas if l.get("estado_opaco")),
            })
        indice = {
            "formato": FORMATO,
            "version_plugin": VERSION,
            "fecha": self.fecha_real,
            "commit": _commit(raiz),
            "orden": orden,
            "raiz": raiz,
            "python": sys.version.split()[0],
            "pytest": _version("pytest"),
            "fijado": self.fijador.que,
            "hypothesis_derandomizado": self.hypothesis,
            "args_tras_llamada": True,
            "efectos_bd_ganchos": self.efectos.ganchos,
            "estado_proceso": {"medido": ["globales del módulo", "atributos de sus clases", "__defaults__",
                                          "__kwdefaults__", "__dict__ de la función", "os.environ", "random",
                                          "sys.modules del proyecto"],
                               "modulos_extra": list(self.nombres_estado)},
            "control": self.control,
            "pytest_randomly": self.randomly,
            "funciones": funciones,
            "resultado_pruebas": resultado_pruebas,
            "avisos": self.avisos + self.fijador.errores,
            "completo": problemas == 0,
        }
        with open(os.path.join(carpeta_oro, "indice.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(indice, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        return problemas


def _version(paquete: str) -> str | None:
    try:
        from importlib.metadata import version

        return version(paquete)
    except Exception:  # noqa: BLE001
        return None


def _commit(raiz: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", raiz, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=20)
        if r.returncode == 0:
            sucio = subprocess.run(["git", "-C", raiz, "status", "--porcelain", "--untracked-files=no"],
                                   capture_output=True, text=True, timeout=60)
            return r.stdout.strip() + ("+cambios" if sucio.stdout.strip() else "")
    except Exception:  # noqa: BLE001
        pass
    return None


# ----------------------------------------------------------------------------------------------------------------
# Ganchos de pytest
# ----------------------------------------------------------------------------------------------------------------

_CLAVE = "_oro_grabadora"


def pytest_addoption(parser):
    g = parser.getgroup("oro", "maestro dorado (red de pruebas)")
    g.addoption("--oro-grabar", dest="oro_grabar", default=None, metavar="CARPETA",
                help="carpeta donde se escribe oro/ (contrato 1)")
    g.addoption("--oro-observar", dest="oro_observar", default="", metavar="OBJETIVOS",
                help="'paquete.modulo:funcion,paquete.modulo:Clase.metodo'")
    g.addoption("--oro-control", dest="oro_control", default="", metavar="OBJETIVOS",
                help="funciones de control (sin pruebas a propósito) que NO se observan; solo se listan en el índice")
    g.addoption("--oro-fijar", dest="oro_fijar", default="", metavar="LISTA",
                help="reloj,uuid,random[,csrf]: lo que se fija o se sustituye por marcadores")
    g.addoption("--oro-estado-modulos", dest="oro_estado_modulos", default="", metavar="MODULOS",
                help="módulos del proyecto (además del de cada función) cuyos globales se miran en cada llamada")


def pytest_configure(config):
    carpeta = config.getoption("oro_grabar", None)
    if not carpeta:
        return
    objetivos = [o.strip() for o in (config.getoption("oro_observar") or "").split(",") if o.strip()]
    fijar = [f.strip() for f in (config.getoption("oro_fijar") or "").split(",") if f.strip()]
    malos = [f for f in fijar if f not in Fijador.VALIDOS]
    separados = [a for a in config.invocation_params.args if a in ("--oro-grabar", "--oro-observar", "--oro-fijar")]
    separados += [a for a in config.invocation_params.args if a in ("--oro-control", "--oro-estado-modulos")]
    if not objetivos or malos or separados:
        if separados:
            msg = (f"{', '.join(separados)} separado de su valor: usa la forma {separados[0]}=VALOR. Separado, si el "
                   f"valor es una ruta existente, pytest la usa para calcular el rootdir y los nodeid cambian "
                   f"(«p/tests/x.py::t» en vez de «tests/x.py::t»): el oro dejaría de ser comparable")
        elif not objetivos:
            msg = "falta --oro-observar=paquete.modulo:funcion[,...]"
        else:
            msg = f"--oro-fijar no admite {malos}; valores: {', '.join(Fijador.VALIDOS)}"
        global SALIDA_PROPIA
        SALIDA_PROPIA = 2
        __import__("pytest").exit(f"oro_plugin: uso incorrecto: {msg}", returncode=2)
    grab = Grabadora(os.path.abspath(carpeta), objetivos, fijar)
    grab.control = sorted(o.strip() for o in (config.getoption("oro_control") or "").split(",") if o.strip())
    grab.raiz = str(config.rootpath)
    grab.nombres_estado = [m.strip() for m in (config.getoption("oro_estado_modulos") or "").split(",") if m.strip()]
    setattr(config, _CLAVE, grab)
    numproc = getattr(config.option, "numprocesses", None)
    if numproc:
        grab.avisar("pytest-xdist activo: el oro no se graba en paralelo; quita -n")
        grab.fallos += 1
    try:
        from hypothesis import settings as hsettings

        hsettings.register_profile("oro_plugin", derandomize=True, database=None)
        hsettings.load_profile("oro_plugin")
        grab.hypothesis = True
    except Exception:  # noqa: BLE001
        grab.hypothesis = False
    if config.pluginmanager.hasplugin("randomly"):
        # pytest-randomly vuelve a sembrar random en cada fase con SU semilla (la de --randomly-seed): eso haría
        # que el oro de lo que usa random dependiera de la semilla. Se le quita la resiembra (sigue barajando el
        # orden) y la hace el plugin, con una semilla que sale del nodeid de la prueba y de la fase.
        if hasattr(config.option, "randomly_reset_seed"):
            config.option.randomly_reset_seed = False
            grab.randomly = "orden aleatorio; resiembra de pytest-randomly desactivada (la hace oro_plugin)"
        # el oro se ordena por (prueba, orden): no depende del orden, pero el estado compartido sí
        grab.avisar("pytest-randomly activo: el orden de las pruebas cambia; si comparten estado (base, caché), "
                    "el oro puede cambiar. Para grabar el de referencia usa -p no:randomly")


def _grab(config) -> Grabadora | None:
    return getattr(config, _CLAVE, None)


def pytest_collection_finish(session):
    grab = _grab(session.config)
    if grab is None:
        return
    try:
        grab.fijador.preparar()
    except Exception as exc:  # noqa: BLE001
        grab.fijador.errores.append(f"no se pudo preparar el fijado: {exc}")
    grab.instalar()


def pytest_runtest_protocol(item, nextitem):
    grab = _grab(item.config)
    if grab is not None:
        grab.prueba_actual = item.nodeid
        try:
            grab.fijador.empezar(item.nodeid)
        except Exception as exc:  # noqa: BLE001
            grab.fijador.errores.append(f"{item.nodeid}: no se pudo fijar: {exc}")
    return None


def _resembrar(item, fase):
    grab = _grab(item.config)
    if grab is not None and "random" in grab.fijador.que:
        grab.fijador.sembrar(f"{item.nodeid}::{fase}")


try:
    import pytest as _pytest

    # tryfirst: la resiembra tiene que ir ANTES de las fixtures (setup), del cuerpo de la prueba (call) y del
    # desmontaje; con trylast, la de «call» se ejecutaba después del cuerpo y mandaba la semilla de otra fase.
    @_pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(item):
        _resembrar(item, "setup")

    @_pytest.hookimpl(tryfirst=True)
    def pytest_runtest_call(item):
        _resembrar(item, "call")

    @_pytest.hookimpl(tryfirst=True)
    def pytest_runtest_teardown(item, nextitem):
        _resembrar(item, "teardown")

    @_pytest.hookimpl(hookwrapper=True, trylast=True)
    def pytest_runtest_makereport(item, call):
        resultado = yield
        grab = _grab(item.config)
        if grab is not None and call.when == "teardown":
            grab.fijador.terminar()
            grab.prueba_actual = "<fuera de prueba>"
        rep = resultado.get_result()
        if grab is not None:
            cuenta = item.config.__dict__.setdefault("_oro_cuenta", {})
            if rep.when == "call" or rep.outcome != "passed":
                clave = "skipped" if rep.skipped else ("passed" if rep.passed else "failed")
                if rep.when != "call" and rep.outcome == "failed":
                    clave = "error"
                cuenta[clave] = cuenta.get(clave, 0) + 1
except ImportError:  # se importa sin pytest (p. ej. desde instantaneas.py)
    pass


def pytest_sessionfinish(session, exitstatus):
    grab = _grab(session.config)
    if grab is None:
        return
    grab.restaurar()
    params = session.config.invocation_params
    orden = "python -m pytest " + " ".join(_citar(a) for a in params.args)
    cuenta = dict(session.config.__dict__.get("_oro_cuenta", {}))
    cuenta["exitstatus_pytest"] = int(exitstatus)
    try:
        problemas = grab.escribir(orden, str(session.config.rootpath), cuenta)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[oro_plugin] ERROR: no se pudo escribir el oro: {exc}\n")
        problemas = 1
    if problemas:
        sys.stderr.write(f"[oro_plugin] el oro NO está completo ({problemas} problema(s)); salida 3\n")
        session.exitstatus = 3
        global SALIDA_PROPIA
        SALIDA_PROPIA = 3
    setattr(session.config, "_oro_problemas", problemas)


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    grab = _grab(config)
    if grab is None:
        return
    tr = terminalreporter
    tr.section("oro_plugin")
    for objetivo in grab.objetivos:
        tr.write_line(f"{objetivo}: {grab.estado.get(objetivo)} · {len(grab.llamadas.get(objetivo, []))} llamadas"
                      f" · {grab.debiles.get(objetivo, 0)} débiles")
    for aviso in grab.avisos + grab.fijador.errores:
        tr.write_line(f"AVISO: {aviso}")
    tr.write_line(f"oro en {os.path.join(grab.carpeta, 'oro')}")


def _citar(arg: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_./:=,\\-]+", arg):
        return arg
    return '"' + arg.replace('"', '\\"') + '"'


# ----------------------------------------------------------------------------------------------------------------
# Autoprueba
# ----------------------------------------------------------------------------------------------------------------

_MODULO_AUTOPRUEBA = '''
import os, random, uuid
from datetime import datetime, timezone

import registro_oro

_VISTOS = []


def con_global(x):
    _VISTOS.append(x)
    return x


def con_defecto(x, _v=[]):
    _v.append(x)
    return x


def con_entorno(x):
    os.environ["ORO_AUTOPRUEBA_ENTORNO"] = str(x)
    return x


def con_otro_modulo(x):
    registro_oro.apuntar(x)
    return x


_REGISTRADAS = registro_oro.REGISTRADAS


def _recorrer(x):
    for f in _REGISTRADAS:
        f(x)
    return x


def con_alcance(x):
    return _recorrer(x)


def con_argumento(x, auditor):
    return auditor.auditar(x)


def suma_limitada(a, b, tope=10):
    if a + b > tope:
        return tope
    return a + b


def divide(a, b):
    return a / b


class Cuenta:
    def __init__(self):
        self.saldo = 0

    def ingresar(self, x):
        if x <= 0:
            raise ValueError("cantidad no positiva", x)
        self.saldo += x
        return self.saldo


def con_azar():
    return {"id": str(uuid.uuid4()), "hora": datetime.now(timezone.utc).isoformat(), "n": random.randint(1, 10**9)}


async def doble_async(x):
    return 2 * x


def contador(texto):
    import collections
    return collections.Counter(texto)
'''

_REGISTRO_AUTOPRUEBA = '''
VISTOS = []
CUENTA = {"n": 0}


def apuntar(x):
    VISTOS.append(x)


def contar(x):
    CUENTA["n"] += 1


REGISTRADAS = [contar]
AUDITADOS = []


class Auditor:
    def auditar(self, x):
        AUDITADOS.append(x)
        return x
'''

_PRUEBAS_AUTOPRUEBA = '''
import asyncio
import pytest
from modulo_oro import suma_limitada, divide, Cuenta, con_azar, doble_async, contador
from modulo_oro import con_global, con_defecto, con_entorno, con_otro_modulo, con_alcance, con_argumento
import registro_oro


def test_estado():
    assert con_global(1) == 1 and con_defecto(2) == 2 and con_entorno(3) == 3 and con_otro_modulo(4) == 4
    assert con_alcance(5) == 5
    assert con_argumento(6, registro_oro.Auditor()) == 6
from modulo_oro import suma_limitada as alias


def test_suma():
    assert suma_limitada(2, 3) == 5
    assert alias(8, 8) == 10


def test_divide_cero():
    with pytest.raises(ZeroDivisionError):
        divide(1, 0)


def test_cuenta():
    c = Cuenta()
    assert c.ingresar(5) == 5
    with pytest.raises(ValueError):
        c.ingresar(-1)


def test_azar():
    d = con_azar()
    assert len(d["id"]) == 36


def test_async():
    assert asyncio.run(doble_async(4)) == 8


def test_contador():
    assert contador("aab")["a"] == 2


def test_que_falla():
    assert suma_limitada(1, 1) == 3
'''


def autoprueba() -> int:
    import shutil
    import tempfile

    sys.stdout.write("autoprueba de oro_plugin\n")
    raiz = tempfile.mkdtemp(prefix="oro_autoprueba_")
    fallos = []
    try:
        with open(os.path.join(raiz, "modulo_oro.py"), "w", encoding="utf-8") as f:
            f.write(_MODULO_AUTOPRUEBA)
        with open(os.path.join(raiz, "test_oro_auto.py"), "w", encoding="utf-8") as f:
            f.write(_PRUEBAS_AUTOPRUEBA)
        with open(os.path.join(raiz, "registro_oro.py"), "w", encoding="utf-8") as f:
            f.write(_REGISTRO_AUTOPRUEBA)
        aqui = os.path.dirname(os.path.abspath(__file__))
        entorno = dict(os.environ)
        entorno["PYTHONPATH"] = os.pathsep.join([aqui, raiz, entorno.get("PYTHONPATH", "")])
        entorno["PYTHONIOENCODING"] = "utf-8"
        entorno.pop("ORO_AUTOPRUEBA_ENTORNO", None)
        objetivos = ("modulo_oro:suma_limitada,modulo_oro:divide,modulo_oro:Cuenta.ingresar,"
                     "modulo_oro:con_azar,modulo_oro:doble_async,modulo_oro:contador,modulo_oro:con_global,"
                     "modulo_oro:con_defecto,modulo_oro:con_entorno,modulo_oro:con_otro_modulo,"
                     "modulo_oro:con_alcance,modulo_oro:con_argumento")

        def correr(carpeta, extra=(), seleccion=("-k", "not que_falla")):
            orden = [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider",
                     "-p", "oro_plugin", "--oro-grabar=" + carpeta, "--oro-observar=" + objetivos,
                     "--oro-fijar=reloj,uuid,random", *seleccion, *extra, "test_oro_auto.py"]
            if "randomly" in extra:
                orden[5:7] = []
            return subprocess.run(orden, cwd=raiz, env=entorno, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=300)

        # 1) caso que debe pasar: dos grabaciones idénticas, salida 0
        a = correr(os.path.join(raiz, "g1"))
        b = correr(os.path.join(raiz, "g2"))
        if a.returncode != 0 or b.returncode != 0:
            fallos.append(f"grabación limpia: salida {a.returncode}/{b.returncode}\n{a.stdout[-2000:]}{a.stderr[-2000:]}")
        else:
            for nombre in sorted(os.listdir(os.path.join(raiz, "g1", "oro"))):
                if nombre == "indice.json":
                    continue
                with open(os.path.join(raiz, "g1", "oro", nombre), encoding="utf-8") as f1, \
                        open(os.path.join(raiz, "g2", "oro", nombre), encoding="utf-8") as f2:
                    if f1.read() != f2.read():
                        fallos.append(f"{nombre}: las dos grabaciones difieren")
            with open(os.path.join(raiz, "g1", "oro", "modulo_oro__divide.jsonl"), encoding="utf-8") as f:
                linea = json.loads(f.readline())
            if linea["excepcion"] != {"tipo": "ZeroDivisionError", "args": ["division by zero"]}:
                fallos.append(f"excepción mal grabada: {linea['excepcion']}")
            with open(os.path.join(raiz, "g1", "oro", "modulo_oro__suma_limitada.jsonl"), encoding="utf-8") as f:
                lineas = [json.loads(x) for x in f]
            if [l["resultado"] for l in lineas] != [5, 10] or [l["orden"] for l in lineas] != [1, 2]:
                fallos.append(f"suma_limitada: llamadas mal grabadas (el alias debe contar): {lineas}")
            with open(os.path.join(raiz, "g1", "oro", "modulo_oro__con_azar.jsonl"), encoding="utf-8") as f:
                azar = json.loads(f.readline())
            if not azar["resultado"]["hora"].startswith("2026-01-01T12:00:00") or \
                    sorted(azar["normalizado"]) != ["fecha", "random", "uuid"]:
                fallos.append(f"normalización: {azar}")
            with open(os.path.join(raiz, "g1", "oro", "modulo_oro__contador.jsonl"), encoding="utf-8") as f:
                cont = json.loads(f.readline())["resultado"]
            if cont != {"__tipo__": "collections.Counter", "__estado__": {"items": [["a", 2], ["b", 1]]}}:
                fallos.append(f"Counter sin su contenido: {cont}")
            # con pytest-randomly y otras semillas, el oro (también el de random) tiene que salir igual
            for semilla in ("3", "8", "987"):
                gs = os.path.join(raiz, "gs" + semilla)
                rs = correr(gs, extra=("-p", "randomly", f"--randomly-seed={semilla}"))
                if rs.returncode != 0:
                    fallos.append(f"semilla {semilla}: salida {rs.returncode}")
                    continue
                for nombre in sorted(os.listdir(os.path.join(raiz, "g1", "oro"))):
                    if nombre != "indice.json" and open(os.path.join(raiz, "g1", "oro", nombre), encoding="utf-8").read()                             != open(os.path.join(gs, "oro", nombre), encoding="utf-8").read():
                        fallos.append(f"semilla {semilla}: {nombre} distinto")
            with open(os.path.join(raiz, "g1", "oro", "modulo_oro__doble_async.jsonl"), encoding="utf-8") as f:
                if json.loads(f.readline())["resultado"] != 8:
                    fallos.append("función asíncrona mal grabada")
            # oro/5: cada cambio de estado del proceso queda en «estado» (global, argumentos por defecto, os.environ,
            # random y otro módulo del proyecto que la función nombra); una función sin efectos, sin «estado»
            for funcion, esperado in (("con_global", "global _VISTOS: cambiado"),
                                      ("con_defecto", "__defaults__: cambiado"),
                                      ("con_entorno", "os.environ[ORO_AUTOPRUEBA_ENTORNO]: añadida"),
                                      ("con_azar", "random: estado cambiado"),
                                      ("con_otro_modulo", "global registro_oro.VISTOS: cambiado"),
                                      # oro/6, por alcance: con_alcance no nombra registro_oro; llega por _recorrer,
                                      # que recorre funciones registradas en ese módulo
                                      ("con_alcance", "global registro_oro.CUENTA: cambiado"),
                                      # oro/7, por los valores recibidos: con_argumento no nombra registro_oro; llega
                                      # por la clase del objeto que recibe (Auditor)
                                      ("con_argumento", "global registro_oro.AUDITADOS: cambiado"),
                                      ("suma_limitada", None)):
                with open(os.path.join(raiz, "g1", "oro", f"modulo_oro__{funcion}.jsonl"), encoding="utf-8") as f:
                    estado = [e for linea in f for e in json.loads(linea).get("estado", [])]
                if esperado is None and estado:
                    fallos.append(f"oro/5: {funcion} no toca estado y graba {estado}")
                elif esperado is not None and not any(e.startswith(esperado) for e in estado):
                    fallos.append(f"oro/5: {funcion}: no se grabó «{esperado}…» en «estado» ({estado})")
        # 2) caso que debe fallar: objetivo que no existe -> 3, aunque las pruebas pasen
        orden = [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider",
                 "-p", "oro_plugin", "--oro-grabar=" + os.path.join(raiz, "g3"),
                 "--oro-observar=modulo_oro:no_existe,modulo_oro:divide", "-k", "suma", "test_oro_auto.py"]
        c = subprocess.run(orden, cwd=raiz, env=entorno, capture_output=True, text=True, timeout=300)
        if c.returncode != 3:
            fallos.append(f"objetivo inexistente + función sin llamadas debía salir 3 y salió {c.returncode}")
        # 2b) forma separada (--oro-grabar CARPETA) -> 2, uso incorrecto (cambiaría los nodeid)
        fuera = tempfile.mkdtemp(prefix="oro_fuera_")
        try:
            orden = [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider",
                     "-p", "oro_plugin", "--oro-grabar", fuera, "--oro-observar=modulo_oro:divide",
                     "-k", "divide", "test_oro_auto.py"]
            e = subprocess.run(orden, cwd=raiz, env=entorno, capture_output=True, text=True, timeout=300)
            if e.returncode != 2:
                fallos.append(f"--oro-grabar separado debía salir 2 y salió {e.returncode}")
            orden_malo = [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider",
                          "-p", "oro_plugin", "--oro-grabar=" + fuera, "--oro-observar=modulo_oro:divide",
                          "--oro-fijar=malo", "test_oro_auto.py"]
            e2 = subprocess.run(orden_malo, cwd=raiz, env=entorno, capture_output=True, text=True, timeout=300)
            if e2.returncode != 2:
                fallos.append(f"--oro-fijar=malo debía salir 2 y salió {e2.returncode}")
        finally:
            shutil.rmtree(fuera, ignore_errors=True)
        # 3) las pruebas en rojo siguen en rojo (el plugin no cambia el resultado): 1
        d = correr(os.path.join(raiz, "g4"), seleccion=("-k", "que_falla or suma or divide or cuenta or azar "
                                                              "or async or contador or estado"))
        if d.returncode != 1:
            fallos.append(f"con una prueba en rojo debía salir 1 y salió {d.returncode}")
        # 4) restauración: tras la sesión, la función vuelve a su código
        sys.path.insert(0, raiz)
        try:
            import importlib

            mod = importlib.import_module("modulo_oro")
            grab = Grabadora(os.path.join(raiz, "g5"), ["modulo_oro:suma_limitada"], [])
            original = mod.suma_limitada.__code__
            grab.instalar()
            r = mod.suma_limitada(1, 2, tope=2)
            grab.restaurar()
            if r != 2 or mod.suma_limitada.__code__ is not original or len(grab.llamadas["modulo_oro:suma_limitada"]) != 1:
                fallos.append("instalar/restaurar en proceso no funciona")
        finally:
            sys.path.remove(raiz)
    except subprocess.TimeoutExpired:
        sys.stdout.write("autoprueba: tiempo agotado\n")
        return 4
    finally:
        shutil.rmtree(raiz, ignore_errors=True)
    for f in fallos:
        sys.stdout.write(f"FALLO: {f}\n")
    sys.stdout.write("autoprueba: " + ("BIEN\n" if not fallos else f"{len(fallos)} fallo(s)\n"))
    return 0 if not fallos else 1


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        sys.stdout.write(__doc__ + "\n")
        return 0
    if argv[0] == "--autoprueba":
        return autoprueba()
    if argv[0] == "--version":
        sys.stdout.write(VERSION + "\n")
        return 0
    sys.stderr.write("uso: oro_plugin.py --autoprueba | --help  (como plugin: pytest -p oro_plugin ...)\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
