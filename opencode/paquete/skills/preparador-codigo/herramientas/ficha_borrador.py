"""Borrador de la ficha del proyecto (`seguridad/proyecto.json`, contrato 8) y de su adaptador
(`adaptador_seguridad.py`) a partir del inventario de rutas (inventario_rutas.py) y del código (fase 2, S2; §4.A.3).

  python ficha_borrador.py --rutas <trabajo>/seguridad/rutas.json --raiz <copia> --salida <trabajo>/seguridad [--forzar]
  python ficha_borrador.py --aplicar <trabajo>/seguridad/proyecto.json      (pasa las respuestas a la ficha)
  python ficha_borrador.py --autoprueba

EL PRINCIPIO: el borrador nunca convierte lo que hace HOY el código en lo esperado. Si el código es el fallo, el fallo
pasaría a ser lo esperado y en_marcha.py lo daría por bueno. Lo que deja la puerta abierta en silencio no sale del
borrador: sale como PREGUNTA, con lo que hace hoy el código como dato.

La ficha sale SIEMPRE con "confirmada": false. Qué propone y de dónde:
  - acceso_esperado: SOLO lo que restringe y se ve claro (una comprobación de staff o de superusuario de la propia
    biblioteca: staff_member_required, IsAdminUser, user_passes_test que solo mira is_staff o is_superuser). Cada
    entrada lleva «origen» (campo opcional: en_marcha.py no lo lee).
  - preguntas (campo opcional; lista ordenada, de la más probable de esconder un fallo a la menos): lo que solo exige
    sesión («hoy entra cualquier usuario con cuenta; ¿es lo que quieres?»), lo que no exige nada y no se llama como
    una pública, lo declarado público (AllowAny, login_not_required), las comprobaciones propias que no se entienden
    (con sus argumentos como propuesta), las rutas más flojas que sus hermanas (primero), los recursos que no se sabe
    de quién son, los límites y la producción. Cada una lleva «propuesta» y «respuesta»: null. La persona las contesta
    una a una y `--aplicar` pasa las respuestas a la ficha. en_marcha.py no corre con una ficha confirmada que tenga
    preguntas sin contestar (código 3).
  - rutas_publicas: SOLO las que no exigen nada y se llaman como las públicas de siempre (portada, acceso, registro,
    recuperar la clave, salud, estáticos), con «origen»: "nombre".
  - roles: anonimo; el rol base (el valor por defecto del campo de rol del modelo de usuario, o «usuario»); los que
    nombran las comprobaciones (sus argumentos: `requiere_rol("empleado")`, el nombre de un grupo); staff y admin si
    hay comprobaciones de staff, de superusuario o un campo de administrador.
  - recursos_con_dueno: las rutas con parámetro cuya vista (o lo que llama: funciones propias, dependencias) carga un
    modelo con un campo al usuario, directo o a través de otros modelos (anidado), o del que el usuario es miembro
    (tabla de unión). Es una expectativa que restringe (otro usuario no debe verlo): sale propuesta; lo que no se
    sabe (varios modelos, una vista que no se lee) va a pregunta.
  - limites y produccion: SIEMPRE null. El valor de hoy (MAX_CONTENT_LENGTH, ALLOWED_HOSTS…) va en la nota y en la
    pregunta como dato: copiarlo apagaría la comprobación.
  - rutas_excluidas: las de cerrar la sesión. acceso: la ruta POST con nombre de acceso y sus campos, si se leen.
El adaptador de partida: RAIZ relativa a la ficha (o la variable SEGURIDAD_RAIZ que ponen las herramientas con
--raiz); la base del proyecto redirigida a `carpeta` por la variable que el proyecto lee de verdad (se buscan en el
código las lecturas del entorno y se reconocen las de base, clave secreta y hosts); si no se sabe redirigir la base,
preparar() se para con «COMPLETAR» ANTES de importar la aplicación (nunca la base del proyecto); la fábrica de la
aplicación se llama; crear_usuario y crear_recurso escritos para Django y SQLAlchemy cuando se reconocen el modelo de
usuario y cómo se guarda la clave; lo demás lleva «COMPLETAR» y lanza NotImplementedError.

No escribe encima de una ficha que ya existe (código 2, salvo --forzar) ni de un adaptador que ya existe (escribe
adaptador_seguridad.borrador.py al lado).

Códigos: 0 borrador escrito · 2 uso incorrecto · 3 borrador escrito con preguntas o huecos (siempre, en la práctica)
· 4 fallo.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
VERSION = "0.2.0-s2"

RE_PUBLICA = re.compile(r"^/$|(^|/)(login|signin|sign-in|sign_in|acceso|entrar|iniciar|logout|salir|signout|register|"
                        r"registro|signup|sign-up|alta|reset|recuper|forgot|olvid|password-recovery|recover|confirm|"
                        r"verif|activate|health|healthz|salud|ping|status|static|favicon|robots|access-token|token|"
                        r"oauth|callback|setup)(/|$|[-_.{])", re.I)
RE_SALIR = re.compile(r"(^|/)(logout|salir|signout|sign-out|cerrar[-_]sesion|desconectar)(/|$)", re.I)
RE_ACCESO = re.compile(r"(^|/)(login|signin|sign-in|acceso|entrar|iniciar[-_]sesion|access-token|token|session)/?$", re.I)
RE_DUENO = re.compile(r"^(user|usuario|owner|dueno|dueño|author|autor|creator|creador|created_by|creado_por|profile|"
                      r"perfil|account|cuenta|member|miembro|propietario|cliente)(_id)?$", re.I)
RE_ROL_CAMPO = re.compile(r"^(role|rol|roles|type|tipo|perfil_acceso|nivel)$", re.I)
RE_ADMIN_CAMPO = re.compile(r"^(es_admin|is_admin|admin|is_superuser|superusuario|es_superusuario|es_administrador)$",
                            re.I)
RE_USUARIO_MODELO = re.compile(r"^(custom|app|base)?(user|usuario|account|cuenta)s?$", re.I)
RE_CAMPO_CLAVE = re.compile(r"(password|passwd|clave|contrasena|contraseña|pass_hash|hash_clave)", re.I)
NOMBRES_CAMPO_USUARIO = ("usuario", "username", "nombre_usuario", "login", "alias", "email", "correo", "nombre", "name")
SEGMENTOS_GENERICOS = re.compile(r"^(api|v\d+|rest|json|ajax|app)$", re.I)
EXCLUIR_DIRS = {".git", "venv", ".venv", "node_modules", "site-packages", "__pycache__", "tests", "test", "migrations"}
USUARIO = "USUARIO"                       # destino de una clave ajena al modelo de usuario


def nota(notas, campo, de, mirar):
    notas.setdefault(campo, []).append({"de": de, "mirar": mirar})


def singular(seg: str) -> str:
    s = seg.lower().replace("-", "_")
    if s.endswith("ies") and len(s) > 4:
        return s[:-3] + "y"
    if s.endswith(("sses", "xes", "ches", "shes", "zes")):
        return s[:-2]
    if s.endswith("s") and not s.endswith("ss") and len(s) > 3:
        return s[:-1]
    return s


def casa_nombre(segmento: str, modelo: str) -> bool:
    """¿El trozo de ruta nombra al modelo? pedidos/Pedido, direcciones/Direccion, luces/Luz, challenges/Challenges."""
    s = segmento.lower().replace("-", "_")
    formas = {s, singular(s)}
    if s.endswith("es") and len(s) > 4:
        formas.add(s[:-2])
    if s.endswith("ces") and len(s) > 4:
        formas.add(s[:-3] + "z")
    m = modelo.lower()
    planas = {f.replace("_", "") for f in formas}
    return m in formas or m.replace("_", "") in planas or singular(m) in formas


def ficheros_proyecto(raiz: Path):
    for f in sorted(raiz.rglob("*.py")):
        partes = f.relative_to(raiz).parts
        if set(partes) & EXCLUIR_DIRS or any((raiz.joinpath(*partes[:i]) / "pyvenv.cfg").exists()
                                            for i in range(1, len(partes))):
            continue
        try:
            yield f.relative_to(raiz).as_posix(), ast.parse(f.read_bytes())
        except (SyntaxError, ValueError, OSError):
            continue


def snake(nombre: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", nombre).lower()


# ----------------------------------------------------------------------------------------------------------------
# El código del proyecto, leído con ast (sin importar nada)
# ----------------------------------------------------------------------------------------------------------------
class Codigo:
    """Los modelos (con sus claves ajenas), las funciones y clases por nombre, y las lecturas del entorno."""

    def __init__(self, raiz: Path, cfg: dict | None = None):
        self.raiz = raiz
        self.cfg = cfg or {}
        self.arboles = dict(ficheros_proyecto(raiz))
        self.funciones, self.clases = {}, {}           # funciones de primer nivel (no métodos) y clases
        for rel, arbol in self.arboles.items():
            for n in arbol.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.funciones.setdefault(n.name, []).append((rel, n))
            for n in ast.walk(arbol):
                if isinstance(n, ast.ClassDef):
                    self.clases.setdefault(n.name, []).append((rel, n))
        self.modelos = self._modelos()
        self.usuario = self._modelo_usuario()
        self.duenos = self._duenos()

    # -- modelos ---------------------------------------------------------------------------------------------------
    def _modelos(self) -> dict:
        modelos, uniones = {}, []
        for rel, arbol in self.arboles.items():
            for n in ast.walk(arbol):              # Table("x", meta, Column(ForeignKey("a.id")), …): tabla de unión
                if isinstance(n, ast.Call) and _nombre_llamada(n).endswith("Table"):
                    destinos = re.findall(r"ForeignKey\(\s*['\"]([\w.]+)\.\w+['\"]", ast.unparse(n))
                    if len(destinos) >= 2:
                        uniones.append({"tablas": destinos, "fichero": rel})
            for clase in [n for n in ast.walk(arbol) if isinstance(n, ast.ClassDef)]:
                bases = " ".join(ast.unparse(b) for b in clase.bases)
                es_modelo = re.search(r"(Model|Base|SQLModel|db\.Model|Document)\b", bases) or any(
                    isinstance(k, ast.keyword) and k.arg == "table" for k in clase.keywords)
                if not es_modelo or re.search(r"(Form|Serializer|Schema|BaseModel|Settings|Admin)\b", bases):
                    continue
                m = {"modelo": clase.name, "fichero": rel, "linea": clase.lineno, "tabla": None, "campos": [], "bases": bases,
                     "metodos": [], "validados": [], "django": "models." in bases or "models.Model" in bases}
                for n in clase.body:
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        m["metodos"].append(n.name)
                        for d in n.decorator_list:
                            if isinstance(d, ast.Call) and _nombre_llamada(d).endswith("validates"):
                                m["validados"] += [a.value for a in d.args if isinstance(a, ast.Constant)]
                        continue
                    objetivo, valor, anot = None, None, ""
                    if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                        objetivo, valor = n.targets[0].id, n.value
                    elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
                        objetivo, valor, anot = n.target.id, n.value, ast.unparse(n.annotation)
                    if objetivo is None:
                        continue
                    if objetivo == "__tablename__" and isinstance(valor, ast.Constant):
                        m["tabla"] = valor.value
                        continue
                    texto = ast.unparse(valor) if valor is not None else ""
                    m["campos"].append(_campo(objetivo, valor, texto, anot))
                if not m["tabla"]:
                    m["tabla"] = snake(clase.name)
                if m["django"] or any(c["fk"] or c["tipo"] for c in m["campos"]):
                    modelos[clase.name] = m
        self.uniones = uniones
        return modelos

    def _modelo_usuario(self) -> str | None:
        auth = str(self.cfg.get("AUTH_USER_MODEL") or "")
        if auth and auth != "auth.User":
            nombre = auth.split(".")[-1]
            if nombre in self.modelos:
                return nombre
        # el modelo con que se entra: el de Flask-Login (UserMixin) o el de Django (AbstractUser…), el que se llama
        # como un usuario, el que guarda una clave y un nombre
        def puntos(m):
            nombres = {c["campo"] for c in m["campos"]}
            return (3 * bool(re.search(r"(UserMixin|AbstractUser|AbstractBaseUser|BaseUser)", m["bases"]))
                    + 2 * bool(RE_USUARIO_MODELO.match(m["modelo"]))
                    + 2 * any(RE_CAMPO_CLAVE.search(c) for c in nombres)
                    + bool(nombres & set(NOMBRES_CAMPO_USUARIO)))
        candidatos = sorted((m for m in self.modelos.values() if puntos(m) >= 3), key=lambda m: -puntos(m))
        return candidatos[0]["modelo"] if candidatos else None

    def destino(self, fk: str | None) -> str | None:
        """El modelo al que apunta una clave ajena (USUARIO si es el usuario)."""
        if not fk:
            return None
        if re.search(r"(AUTH_USER_MODEL|get_user_model|^auth\.User$|^User$)", fk):
            return USUARIO if not self.usuario or self.modelos[self.usuario]["django"] else self.usuario
        if fk.startswith("tabla:"):
            tabla = fk[6:]
            for m in self.modelos.values():
                if m["tabla"] == tabla:
                    return USUARIO if m["modelo"] == self.usuario else m["modelo"]
            return USUARIO if re.fullmatch(r"(users?|usuarios?|accounts?|cuentas?)", tabla, re.I) else None
        nombre = fk.split(".")[-1]
        if nombre == self.usuario:
            return USUARIO
        return nombre if nombre in self.modelos else None

    def _duenos(self) -> dict:
        """{modelo: [pasos desde él hasta el usuario]}. Un paso: {modelo, campo, hacia} (clave ajena) o {modelo,
        union, campo_objeto, campo_usuario} (el usuario es miembro: tabla de unión con las dos claves en la clave
        primaria, o ManyToMany al usuario)."""
        d = {}
        for m in self.modelos.values():
            if m["modelo"] == self.usuario:
                continue
            for c in m["campos"]:
                if c["fk"] and self.destino(c["fk"]) == USUARIO:
                    d.setdefault(m["modelo"], [{"modelo": m["modelo"], "campo": c["campo"], "hacia": USUARIO,
                                                "tipo": "directo"}])
                if c.get("m2m") and self.destino(c["m2m"]) == USUARIO and m["modelo"] not in d:
                    d[m["modelo"]] = [{"modelo": m["modelo"], "m2m": c["campo"], "tipo": "miembros"}]
        for j in self.modelos.values():                 # tablas de unión: el usuario es miembro del objeto
            al_usuario = [c for c in j["campos"] if c["fk"] and self.destino(c["fk"]) == USUARIO]
            a_otro = [c for c in j["campos"] if c["fk"] and self.destino(c["fk"]) not in (None, USUARIO)]
            if al_usuario and a_otro and all(c["pk"] for c in al_usuario + a_otro):
                for c in a_otro:
                    obj = self.destino(c["fk"])
                    if obj not in d:
                        d[obj] = [{"modelo": obj, "union": j["modelo"], "campo_objeto": c["campo"],
                                   "campo_usuario": al_usuario[0]["campo"], "tipo": "miembros"}]
        for _ in range(4):                               # anidados: una clave ajena a un modelo con dueño
            for m in self.modelos.values():
                if m["modelo"] in d or m["modelo"] == self.usuario:
                    continue
                for c in m["campos"]:
                    t = self.destino(c["fk"])
                    if t in d and t != m["modelo"]:
                        d[m["modelo"]] = [{"modelo": m["modelo"], "campo": c["campo"], "hacia": t, "tipo": "anidado"}] + d[t]
                        break
        return d

    def modulo(self, modelo: str) -> str | None:
        m = self.modelos.get(modelo)
        if not m:
            return None
        return m["fichero"][:-3].replace("/", ".").removesuffix(".__init__")

    # -- las vistas ----------------------------------------------------------------------------------------------
    def nodo_vista(self, fila: dict):
        """El nodo ast de la vista de una ruta (la función, o el método de la vista de clase), o None."""
        vista = fila.get("vista") or ""
        rel = (fila.get("fichero") or "").replace("\\", "/")
        if rel not in self.arboles or ":" not in vista:
            return None
        partes = vista.split(":", 1)[1].split(".<locals>.")[-1].split(".")
        arbol = self.arboles[rel]
        candidatos = [n for n in ast.walk(arbol) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                      and n.name == partes[0]]
        if not candidatos:
            return None
        nodo = min(candidatos, key=lambda n: abs(n.lineno - int(fila.get("linea") or n.lineno)))
        if isinstance(nodo, ast.ClassDef):
            metodo = [n for n in nodo.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                      and n.name == (partes[1] if len(partes) > 1 else fila.get("metodo", "").lower())]
            if metodo:
                return ast.Module(body=metodo + [n for n in nodo.body if isinstance(n, ast.Assign)], type_ignores=[])
        return nodo

    def nombres_usados(self, nodo, tope=40) -> set:
        """Los nombres que usa la vista y lo que llama del proyecto (funciones propias, dependencias de FastAPI),
        hasta 40 funciones: así se ve el modelo que carga un ayudante como `_pedido_propio(id)`."""
        vistos, pila, nombres = set(), [nodo], set()
        while pila and len(vistos) < tope:
            n = pila.pop()
            if id(n) in vistos:
                continue
            vistos.add(id(n))
            for x in ast.walk(n):
                nombre = x.id if isinstance(x, ast.Name) else x.attr if isinstance(x, ast.Attribute) else \
                    x.value if isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value.isidentifier() else None
                if not nombre:
                    continue
                nombres.add(nombre)
                for _, f in self.funciones.get(nombre, [])[:3]:
                    if id(f) not in vistos:
                        pila.append(f)
        return nombres

    # -- el entorno ----------------------------------------------------------------------------------------------
    def lecturas_entorno(self) -> list:
        """Las variables de entorno que lee el proyecto: [{nombre, clave, defecto, obligatoria, fichero, linea}].
        `clave` es el ajuste al que va (SECRET_KEY=…, NAME de DATABASES…). Se reconocen os.environ.get/getenv,
        os.environ[…], env(…)/config(…) y las funciones propias que leen os.environ (un `_obligatoria("X")`)."""
        lectoras = {nombre for nombre, defs in self.funciones.items()
                    if any("environ" in ast.unparse(f) or "getenv" in ast.unparse(f) for _, f in defs[:3])}
        out = []
        for rel, arbol in self.arboles.items():
            padres = {}
            for p in ast.walk(arbol):
                for h in ast.iter_child_nodes(p):
                    padres[id(h)] = p
            for n in ast.walk(arbol):
                nombre, defecto, obligatoria = None, None, False
                if isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Constant) and \
                        isinstance(n.args[0].value, str):
                    func = ast.unparse(n.func)
                    ultimo = func.split(".")[-1]
                    if ("environ" in func and ultimo == "get") or ultimo in ("getenv", "env", "config") or \
                            ultimo in lectoras or re.match(r"env\.(str|int|bool|list|url|db)$", func):
                        nombre = n.args[0].value
                        if len(n.args) > 1 and isinstance(n.args[1], ast.Constant):
                            defecto = n.args[1].value
                        for k in n.keywords:
                            if k.arg == "default" and isinstance(k.value, ast.Constant):
                                defecto = k.value.value
                        obligatoria = defecto is None and (ultimo in lectoras or ultimo in ("env", "config"))
                elif isinstance(n, ast.Subscript) and "environ" in ast.unparse(n.value) and \
                        isinstance(n.slice, ast.Constant) and isinstance(n.slice.value, str) and \
                        not isinstance(padres.get(id(n)), ast.Assign):
                    nombre, obligatoria = n.slice.value, True
                if not nombre or not re.fullmatch(r"[A-Z][A-Z0-9_]{1,60}", nombre):
                    continue
                out.append({"nombre": nombre, "clave": _clave_destino(n, padres), "defecto": defecto,
                            "obligatoria": obligatoria, "fichero": rel, "linea": n.lineno})
        for rel, arbol in self.arboles.items():           # pydantic BaseSettings: cada campo es una variable
            for c in [x for x in ast.walk(arbol) if isinstance(x, ast.ClassDef)]:
                if any("BaseSettings" in ast.unparse(b) for b in c.bases):
                    for n in c.body:
                        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
                            out.append({"nombre": n.target.id, "clave": n.target.id, "fichero": rel, "linea": n.lineno,
                                        "defecto": n.value.value if isinstance(n.value, ast.Constant) else None,
                                        "obligatoria": n.value is None, "pydantic": True})
        unicos = {}
        for v in out:
            unicos.setdefault(v["nombre"], v)
        return list(unicos.values())

    def usa(self, patron: str) -> bool:
        rx = re.compile(patron)
        return any(rx.search(ast.unparse(a)) for a in self.arboles.values())


def _nombre_llamada(n: ast.Call) -> str:
    try:
        return ast.unparse(n.func)
    except Exception:  # noqa: BLE001
        return ""


def _campo(objetivo, valor, texto, anot) -> dict:
    c = {"campo": objetivo, "fk": None, "m2m": None, "pk": "primary_key=True" in texto, "defecto": None, "tipo": None,
         "unico": "unique=True" in texto,
         "nulo": "nullable=True" in texto or "null=True" in texto or "Optional" in anot or "None" in anot}
    m = re.search(r"(?:ForeignKey\(\s*|foreign_key\s*=\s*)['\"]([\w]+)\.\w+['\"]", texto)   # ForeignKey("t.id"), SQLModel
    if m:
        c["fk"] = "tabla:" + m.group(1)
    elif re.search(r"\b(ForeignKey|OneToOneField)\(", texto):                 # Django: ForeignKey(Modelo / "app.Modelo")
        m = re.search(r"(?:ForeignKey|OneToOneField)\(\s*([^,)]+)", texto)
        c["fk"] = m.group(1).strip().strip("'\"") if m else None
    m = re.search(r"ManyToManyField\(\s*([^,)]+)", texto)
    if m:
        c["m2m"] = m.group(1).strip().strip("'\"")
    m = re.search(r"\b(?:models|db|sa|sqlalchemy)?\.?(Char|Text|Integer|Boolean|Float|Decimal|Date|DateTime|Email|"
                  r"String|Column|mapped_column|Field)\w*\(", texto)
    if m or isinstance(valor, ast.Call):
        c["tipo"] = m.group(1) if m else _nombre_llamada(valor).split(".")[-1]
    if isinstance(valor, ast.Call):
        for k in valor.keywords:
            if k.arg == "default" and isinstance(k.value, ast.Constant):
                c["defecto"] = k.value.value
    if not c["tipo"] and anot:
        c["tipo"] = anot
    c["texto"] = ("bool" if re.search(r"\b(Boolean|bool)\b", texto + anot) else "texto"
                  if re.search(r"\b(Char|Text|String|str|Email)", texto + anot) else None)
    return c


def _clave_destino(n, padres) -> str | None:
    """El ajuste al que va una lectura del entorno: el argumento con nombre (SECRET_KEY=…), la variable asignada o la
    clave del diccionario (DATABASES = {"default": {"NAME": …}}). Si se pasa a una llamada (`configurar(...)`), su
    nombre."""
    hijo, p = n, padres.get(id(n))
    for _ in range(6):
        if p is None:
            return None
        if isinstance(p, ast.keyword):
            return p.arg
        if isinstance(p, (ast.Assign, ast.AnnAssign)):
            t = p.targets[0] if isinstance(p, ast.Assign) else p.target
            return ast.unparse(t).split(".")[-1].strip("'\"[]")
        if isinstance(p, ast.Dict):
            for k, v in zip(p.keys, p.values):
                if v is hijo and isinstance(k, ast.Constant):
                    return str(k.value)
        if isinstance(p, ast.Call) and hijo in p.args:
            return _nombre_llamada(p).split(".")[-1]
        hijo, p = p, padres.get(id(p))
    return None


RE_VAR_BD = re.compile(r"(DATABASE|(^|_)DB($|_)|(^|_)BD($|_)|SQLALCHEMY|SQLITE|POSTGRES|MYSQL|MARIADB|BASE_?DE_?DATOS)",
                       re.I)
RE_VAR_SECRETO = re.compile(r"(SECRET|SECRETO|(^|_)KEY$|SIGNING|SALT|CLAVE_SECRETA)", re.I)
RE_VAR_HOSTS = re.compile(r"(HOSTS$|ALLOWED_HOSTS?|TRUSTED_HOSTS?|SERVER_NAME|DOMINIOS$|DOMAINS$)", re.I)
#: las rutas del propio usuario (/me, /yo): no se comparan con sus hermanas de administración
RE_PROPIA = re.compile(r"(^|/)(me|yo|self|mi|mis|mio|current|actual)(/|$)", re.I)


def clasificar_variables(variables: list) -> dict:
    """Las variables de la base (URL, fichero o por piezas), de la clave secreta, de los hosts y las obligatorias
    que no se reconocen. Sirve para el adaptador: redirigir la base a `carpeta` por la variable que el proyecto LEE."""
    out = {"bd_url": [], "bd_fichero": [], "bd_piezas": [], "secreto": [], "hosts": [], "otras_obligatorias": []}
    for v in variables:
        texto = f"{v['nombre']} {v.get('clave') or ''}"
        defecto = str(v.get("defecto") or "")
        if RE_VAR_BD.search(texto) or re.match(r"(sqlite|postgres|mysql|mariadb)\w*:", defecto):
            if re.search(r"(URL|URI|DSN)$", v["nombre"], re.I) or "://" in defecto or \
                    (v.get("clave") or "").upper() in ("SQLALCHEMY_DATABASE_URI", "DATABASE_URL"):
                out["bd_url"].append(v)
            elif re.search(r"(NAME|PATH|FILE|FICHERO|RUTA|^\w*_BD|^\w*_DB)$", v["nombre"], re.I) or \
                    re.search(r"\.(sqlite3?|db)$", defecto) or (v.get("clave") or "") == "NAME":
                out["bd_fichero"].append(v)
            elif re.search(r"(HOST|SERVER|PORT|USER|PASSWORD|PASS|SCHEME)$", v["nombre"], re.I):
                out["bd_piezas"].append(v)
            else:
                out["bd_url"].append(v)
        elif RE_VAR_SECRETO.search(texto) and not re.search(r"(API|TOKEN_URL|PUBLIC)", v["nombre"]):
            out["secreto"].append(v)
        elif RE_VAR_HOSTS.search(texto):
            out["hosts"].append(v)
        elif v.get("obligatoria"):
            out["otras_obligatorias"].append(v)
    return out


# ----------------------------------------------------------------------------------------------------------------
# La ficha
# ----------------------------------------------------------------------------------------------------------------
def prefijo(ruta: str) -> str:
    """El primer trozo con sentido de la ruta (sin api, v1…): las hermanas de una ruta."""
    for s in ruta.strip("/").split("/"):
        if s and not s.startswith("{") and not SEGMENTOS_GENERICOS.match(s):
            return s
    return "/"


def nombres_proteccion(fila: dict, solo_raras=False) -> list:
    out = []
    for p in fila.get("proteccion", []):
        if p["tipo"] in ("otro", "antes_de_peticion", "esquema_seguridad"):
            continue
        if p["tipo"] == "dependencia" and not (p.get("seguridad_debajo") or p.get("lee_peticion")):
            continue
        if solo_raras and p["tipo"] not in ("desconocido", "prueba", "dependencia", "permiso"):
            continue
        args = p.get("argumentos")
        out.append(p["nombre"] + (f"({', '.join(repr(a) for a in args)})" if args else ""))
    return list(dict.fromkeys(out))


def lee_admin(fila: dict) -> bool:
    return any(re.match(r"(is_superuser|is_admin|es_admin|admin)$", x) for p in fila.get("proteccion", [])
               for x in p.get("lee", []))


def roles_del_proyecto(rutas: list, codigo: Codigo, marco: str, notas: dict) -> tuple[list, str]:
    base, roles, por = "usuario", [], []
    if codigo.usuario:
        for c in codigo.modelos[codigo.usuario]["campos"]:
            if RE_ROL_CAMPO.match(c["campo"]) and isinstance(c.get("defecto"), str) and c["defecto"]:
                base = c["defecto"]
                por.append(f"«{base}»: valor por defecto de {codigo.usuario}.{c['campo']}")
                break
    for r in rutas:
        for a in r.get("proteccion_argumentos") or []:
            if re.fullmatch(r"[\w .-]{1,40}", a) and a not in roles and a != base:
                roles.append(a)
                por.append(f"«{a}»: argumento de {', '.join(nombres_proteccion(r, True))[:80]}")
    staff = any(r["proteccion_resumen"] == "staff" for r in rutas) or (
        marco == "django" and any(r["ruta"].startswith("/admin") for r in rutas)) or any(
        "is_staff" in p.get("lee", []) for r in rutas for p in r.get("proteccion", []))
    admin = "admin" in roles or any(r["proteccion_resumen"] == "rol" and not r.get("proteccion_argumentos")
                                    for r in rutas) or \
        any(r.get("proteccion_parece") == "rol" for r in rutas) or any(lee_admin(r) for r in rutas) or (
        codigo.usuario and any(RE_ADMIN_CAMPO.match(c["campo"]) for c in codigo.modelos[codigo.usuario]["campos"]))
    roles = [x for x in roles if x != "admin"]
    out = ["anonimo", base] + roles + (["staff"] if staff and "staff" not in roles else []) + (["admin"] if admin else [])
    if staff:
        por.append("«staff»: comprobaciones de is_staff o el admin de Django")
    if admin:
        por.append("«admin»: comprobaciones de superusuario o de administrador, o un campo de administrador")
    nota(notas, "roles", "; ".join(por) or "propuesta: anonimo y usuario", "¿son todos? Cada rol tiene que poder "
         "crearlo crear_usuario(); un rol que nombra una comprobación (un grupo) se llama aquí como en el código")
    return list(dict.fromkeys(out)), base


def expectativa_clara(fila: dict, roles: list) -> list | None:
    """Los roles esperados SOLO si la ruta restringe y se ve claro: una comprobación de staff o de superusuario de la
    propia biblioteca. Lo que solo exige sesión, lo que tiene algo propio y lo declarado público van a pregunta: hoy
    el código lo permite, y eso no dice que deba permitirlo."""
    res = fila["proteccion_resumen"]
    propias = [p for p in fila.get("proteccion", []) if p["tipo"] in ("desconocido", "prueba", "dependencia")
               and (p["tipo"] != "dependencia" or p.get("seguridad_debajo") or p.get("lee_peticion"))]
    if propias and res != "login":
        return None
    if res == "staff":
        return [x for x in ("staff", "admin") if x in roles] or None
    if res == "rol" and not fila.get("proteccion_argumentos"):
        return ["admin"] if "admin" in roles else None
    return None


def esperados_produccion(cfg: dict) -> tuple[dict, dict]:
    """produccion y limites ESPERADOS: siempre null. Lo que dice hoy la configuración (MAX_CONTENT_LENGTH,
    ALLOWED_HOSTS…) es un dato para la persona, nunca lo esperado: copiarlo apagaría la comprobación."""
    return ({"esquema": None, "detras_de_proxy": None, "hosts": None, "origenes_cors": None},
            {"cuerpo_max_bytes": None, "intentos_acceso": None})


def propuesta_propia(fila: dict, roles: list) -> list | None:
    """Lo que se PROPONE (en una pregunta, nunca como esperado) para una comprobación propia: sus argumentos que son
    roles (y admin si la comprobación deja pasar al superusuario), admin si su nombre lo sugiere, todos con cuenta si
    debajo hay sesión."""
    args = [a for a in fila.get("proteccion_argumentos") or [] if a in roles]
    if args:
        return args + (["admin"] if "admin" in roles and lee_admin(fila) and "admin" not in args else [])
    if fila.get("proteccion_parece") == "rol" and "admin" in roles:
        return ["admin"]
    if any(p["tipo"] in ("login", "esquema_seguridad") or p.get("seguridad_directa")
           for p in fila.get("proteccion", [])) or fila.get("proteccion_parece") == "login":
        return list(roles[1:])
    return None


def redactar(inv: dict, raiz: Path) -> tuple[dict, list]:
    notas = {}
    marco = inv.get("marco")
    cfg = inv.get("configuracion") or {}
    rutas = [r for r in inv.get("rutas", []) if r.get("tipo", "vista") == "vista"]
    codigo = Codigo(raiz, cfg)
    roles, base = roles_del_proyecto(rutas, codigo, marco, notas)
    con_cuenta = roles[1:]
    preguntas = []

    # excluidas
    excluidas = [{"metodo": "*", "ruta": r["ruta"], "motivo": "cierra la sesión"} for r in rutas if RE_SALIR.search(r["ruta"])]
    excluidas = [dict(t) for t in sorted({tuple(sorted(e.items())) for e in excluidas})]
    nota(notas, "rutas_excluidas", "las de cerrar la sesión", "añade lo que no se deba lanzar nunca (borra todo, manda "
         "correos, llama a servicios de pago…)")

    # acceso por rutas: claras, públicas por nombre y preguntas
    publicas, esperado = [], []
    fuerte = {"staff", "rol", "permiso", "desconocida"}
    por_prefijo = {}
    for r in rutas:
        por_prefijo.setdefault(prefijo(r["ruta"]), []).append(r)
    pendientes = []                                 # (prioridad, clave de grupo, fila, hoy, propuesta)
    for r in rutas:
        res, ruta, metodo = r["proteccion_resumen"], r["ruta"], r["metodo"]
        if RE_SALIR.search(ruta):
            continue
        claros = expectativa_clara(r, roles)
        if claros:
            esperado.append({"metodo": metodo, "ruta": ruta, "roles": claros,
                             "origen": "código: " + ", ".join(nombres_proteccion(r))[:120]})
            continue
        if res in ("ninguna", "publica_declarada") and RE_PUBLICA.search(ruta) and metodo in ("GET", "POST", "HEAD"):
            publicas.append({"metodo": metodo, "ruta": ruta, "origen": "nombre"})
            continue
        hermanas = [h for h in por_prefijo[prefijo(ruta)] if h["proteccion_resumen"] in fuerte and h is not r]
        nombres = ", ".join(nombres_proteccion(r)) or "nada"
        if res == "ninguna":
            hoy, tema = "no pide nada: hoy entra cualquiera, también sin cuenta", "acceso_anonimo"
            antes = sorted({p["nombre"] for p in r.get("proteccion", []) if p["tipo"] == "antes_de_peticion" and
                            not re.match(r"^([A-Za-z]:|/)", p.get("origen") or "/") and
                            "site-packages" not in (p.get("origen") or "")})   # solo los del proyecto
            if antes:
                hoy += f" (salvo lo que hagan los before_request: {', '.join(antes)[:120]})"
            propuesta, prioridad = None, 2
        elif res == "publica_declarada":
            hoy, tema = f"el código la declara pública ({nombres}): hoy entra cualquiera", "acceso_anonimo"
            propuesta, prioridad = {"publica": True}, 2
        elif res == "login":
            hoy, tema = f"solo pide la sesión ({nombres}): hoy entra cualquier usuario con cuenta", "acceso_rol"
            propuesta, prioridad = {"roles": list(con_cuenta)}, 4
        else:
            prop = propuesta_propia(r, roles)
            hoy = f"pide {', '.join(nombres_proteccion(r, True)) or nombres}: una comprobación propia que no entiendo"
            tema, propuesta, prioridad = "acceso_rol", ({"roles": prop} if prop else None), 3
        if RE_PROPIA.search(ruta):
            hermanas = []
        if hermanas and res in ("ninguna", "login", "publica_declarada"):
            pide = sorted({", ".join(nombres_proteccion(h)) for h in hermanas})
            hoy += f". OJO: las demás rutas de /{prefijo(ruta)}/ piden {'; '.join(pide)[:160]}"
            fuertes = [expectativa_clara(h, roles) or propuesta_propia(h, roles) for h in hermanas]
            fuertes = [f for f in fuertes if f]
            if fuertes:
                propuesta = {"roles": sorted(set(fuertes[0]).intersection(*map(set, fuertes)) or fuertes[0],
                                             key=roles.index)}
            prioridad = 1
        elif res == "rol" and r.get("proteccion_argumentos"):
            # una hermana con la misma clase de comprobación deja pasar a MENOS roles: esta puede ser la que se pasa
            mios = set(r["proteccion_argumentos"])
            mas_estrictas = [h for h in hermanas if h.get("proteccion_argumentos") and
                             set(h["proteccion_argumentos"]) < mios]
            if mas_estrictas:
                estricta = min(mas_estrictas, key=lambda h: len(h["proteccion_argumentos"]))
                de_mas = sorted(mios - set(estricta["proteccion_argumentos"]))
                hoy += (f". OJO: {estricta['ruta']}, de las mismas /{prefijo(ruta)}/, pide "
                        f"{', '.join(nombres_proteccion(estricta, True))}; esta deja pasar también a {', '.join(de_mas)}")
                propuesta = {"roles": [x for x in estricta["proteccion_argumentos"] if x in roles] + (
                    ["admin"] if "admin" in roles and lee_admin(estricta) and "admin" not in
                    estricta["proteccion_argumentos"] else [])} if any(x in roles for x in estricta["proteccion_argumentos"]) else propuesta
                prioridad = 1
        # una comprobación propia se pregunta UNA vez para todas las rutas que la llevan (la persona dice qué hace);
        # lo demás, por grupo de rutas hermanas
        # leer y escribir por separado: la misma comprobación puede dejar leer a todos y escribir solo a algunos
        lado = "lectura" if metodo in ("GET", "HEAD") else "escritura"
        clave = (prioridad, tema, hoy, json.dumps(propuesta, sort_keys=True),
                 f"*:{lado}" if prioridad == 3 else prefijo(ruta))
        pendientes.append((clave, {"metodo": metodo, "ruta": ruta}))
    grupos = {}
    for clave, ruta in pendientes:
        grupos.setdefault(clave, []).append(ruta)
    for (prioridad, tema, hoy, propuesta, pref), rs in grupos.items():
        propuesta = json.loads(propuesta)
        if tema == "acceso_anonimo":
            texto = "¿Es pública a propósito (sin cuenta)? Si no, ¿qué roles pueden usarla?"
        elif prioridad == 1:
            texto = "¿Qué roles pueden usarla? La propuesta es lo que piden sus hermanas."
        else:
            texto = ("¿Es lo que quieres? ¿Qué roles pueden usarla? OJO: la propuesta es lo que hace HOY el código; «si» "
                     "lo da por bueno tal cual")
        preguntas.append({"prioridad": prioridad, "tema": tema, "rutas": rs, "hoy": hoy, "pregunta": texto,
                          "propuesta": propuesta,
                          "como_contestar": "«si» (la propuesta) · una lista de roles · «publica» · «no_se» (queda sin "
                                            "expectativa: se graba, pero no se juzga)",
                          "respuesta": None})
    nota(notas, "acceso_esperado", "solo lo que restringe y se ve claro (staff o superusuario de la biblioteca); lo "
         "demás está en «preguntas» con lo que hace hoy el código", "contesta las preguntas una a una; no copies lo "
         "que hace el código si no es lo que quieres")
    nota(notas, "rutas_publicas", "rutas sin protección con nombre de pública (portada, acceso, registro, salud, "
         "estáticos)", "quita las que no deban ser públicas; las demás sin protección están en «preguntas»")
    metodos_ruta = {}
    for r in rutas:
        metodos_ruta.setdefault(r["ruta"], set()).add(r["metodo"])
    esperado = agrupar(esperado, metodos_ruta)

    # recursos con dueño (y sin dueño)
    recursos, dudas = recursos_con_dueno(rutas, codigo, excluidas)
    if recursos:
        nota(notas, "recursos_con_dueno", "rutas con parámetro cuya vista carga un modelo con dueño (directo, anidado o "
             "por miembros): " + ", ".join(f"{x['modelo']} ({x['dueno']})" for x in recursos)[:600],
             "¿de verdad cada objeto es de un usuario y otro no debe verlo? Quita los compartidos; que crear_recurso() "
             "sepa crearlo")
    else:
        nota(notas, "recursos_con_dueno", "no encontré rutas con parámetro que carguen un modelo con dueño",
             "si hay objetos de un usuario (pedidos, notas…), añádelos: sin ellos no hay prueba de IDOR")
    for d in dudas:
        preguntas.append(d)
    sin_dueno = recursos_sin_dueno(rutas, codigo, {x["nombre"] for x in recursos})
    if sin_dueno:
        nota(notas, "recursos_sin_dueno", "modelos sin dueño que casan con rutas con parámetro: " +
             ", ".join(x["modelo"] for x in sin_dueno)[:400], "campo opcional: solo rellenan los parámetros de la "
             "matriz (sin IDOR); que crear_recurso(nombre, None) sepa crearlos, o quítalos")

    # producción y límites: SIEMPRE null; lo de hoy, como dato
    prod, limites = esperados_produccion(cfg)
    hoy_prod = {}
    if cfg.get("SESSION_COOKIE_SECURE") or cfg.get("PREFERRED_URL_SCHEME") == "https" or cfg.get("SECURE_SSL_REDIRECT"):
        hoy_prod["esquema"] = "cookies Secure o redirección a HTTPS en la configuración"
    if cfg.get("SECURE_PROXY_SSL_HEADER") or any("Proxy" in m.get("nombre", "") for m in cfg.get("middleware", []) or []):
        hoy_prod["detras_de_proxy"] = "SECURE_PROXY_SSL_HEADER o un middleware de proxy"
    hosts = cfg.get("ALLOWED_HOSTS") or cfg.get("TRUSTED_HOSTS") or ([cfg["SERVER_NAME"]] if cfg.get("SERVER_NAME") else None)
    for m in cfg.get("middleware", []) or []:
        if m.get("nombre") == "TrustedHostMiddleware" and m.get("opciones", {}).get("allowed_hosts"):
            hosts = m["opciones"]["allowed_hosts"]
    if hosts:
        hoy_prod["hosts"] = list(hosts)
    origenes = cfg.get("CORS_ALLOWED_ORIGINS")
    for m in cfg.get("middleware", []) or []:
        if m.get("nombre") == "CORSMiddleware":
            origenes = m.get("opciones", {}).get("allow_origins", origenes)
    if origenes is not None:
        hoy_prod["origenes_cors"] = list(origenes)
    for k in prod:
        nota(notas, f"produccion.{k}", "null siempre: " + (f"hoy la aplicación (con las variables con que se cargó el "
             f"inventario) dice {hoy_prod[k]!r}" if k in hoy_prod else "la configuración no lo dice"),
             "pon lo de PRODUCCIÓN (no lo de la copia ni lo que hace hoy el código); sin dato, su comprobación sale "
             "NO COMPROBADO")
    preguntas.append({"prioridad": 6, "tema": "produccion", "campo": "produccion", "hoy": hoy_prod,
                      "pregunta": "¿Cómo se sirve en producción? Esquema (https/http), ¿detrás de un proxy?, los nombres "
                                  "con que se sirve (hosts) y los orígenes que pueden llamarla con credenciales (CORS; "
                                  "lista vacía = ninguno)",
                      "propuesta": None, "como_contestar": "un objeto con esquema, detras_de_proxy, hosts y "
                      "origenes_cors (null lo que no sepas) · «no_se»", "respuesta": None})
    hoy_lim = {}
    tam = cfg.get("MAX_CONTENT_LENGTH") or cfg.get("DATA_UPLOAD_MAX_MEMORY_SIZE")
    if isinstance(tam, int) and tam > 0:
        hoy_lim["cuerpo_max_bytes"] = tam
    nota(notas, "limites.cuerpo_max_bytes", "null siempre: " + (f"hoy la aplicación admite {tam} bytes "
         "(MAX_CONTENT_LENGTH / DATA_UPLOAD_MAX_MEMORY_SIZE)" if "cuerpo_max_bytes" in hoy_lim else
         "la aplicación no pone límite"), "¿cuánto DEBE admitir? Copiar el valor de hoy apagaría la comprobación")
    nota(notas, "limites.intentos_acceso", "no se puede saber leyendo el código", "¿cuántos intentos de acceso fallidos "
         "seguidos admites antes de frenar (p. ej. 10)? Sin dato, limite_intentos sale NO COMPROBADO")
    preguntas.append({"prioridad": 6, "tema": "limites", "campo": "limites", "hoy": hoy_lim,
                      "pregunta": "¿Cuánto debe admitir como mucho un cuerpo (bytes) y cuántos accesos fallidos "
                                  "seguidos antes de frenar?",
                      "propuesta": None, "como_contestar": "un objeto con cuerpo_max_bytes e intentos_acceso (null lo "
                      "que no sepas) · «no_se»", "respuesta": None})

    # acceso
    acceso = None
    for r in sorted(rutas, key=lambda r: (r["metodo"] != "POST", len(r["ruta"]))):
        if r["metodo"] == "POST" and RE_ACCESO.search(r["ruta"]):
            acceso = {"metodo": "POST", "ruta": r["ruta"]}
            campos = campos_acceso(r, codigo, marco)
            if campos:
                acceso.update(campos)
            break
    nota(notas, "acceso", ("la primera ruta POST con nombre de acceso" + (" y los campos que lee su vista"
                                                                          if acceso and acceso.get("campos") else ""))
         if acceso else "no encontré la ruta de acceso", "¿es por donde se entra con usuario y clave?")

    preguntas.sort(key=lambda p: (p["prioridad"], (p.get("rutas") or [{"ruta": "~"}])[0]["ruta"]))
    for i, p in enumerate(preguntas, 1):
        p["id"] = f"P{i:02d}"
        p.pop("_orden", None)
    preguntas = [{"id": p.pop("id"), **p} for p in preguntas]
    ficha = {"version": 1, "confirmada": False, "framework": marco, "adaptador": "adaptador_seguridad.py",
             "roles": roles, "rutas_publicas": publicas, "acceso_esperado": esperado, "recursos_con_dueno": recursos,
             "rutas_excluidas": excluidas, "recursos_sin_dueno": sin_dueno, "produccion": prod, "limites": limites,
             "acceso": acceso, "preguntas": preguntas,
             "borrador": {"herramienta": f"ficha_borrador.py {VERSION}", "rutas": inv.get("_ruta"),
                          "aviso": "BORRADOR: contesta las preguntas (y --aplicar), revísalo entero y pon "
                                   "«confirmada»: true solo cuando sea lo que esperas"},
             "notas": notas}
    huecos = [k for k, v in {**{f"produccion.{k}": v for k, v in prod.items()},
                              **{f"limites.{k}": v for k, v in limites.items()}, "acceso": acceso}.items() if v is None]
    return ficha, huecos


def campos_acceso(fila: dict, codigo: Codigo, marco: str) -> dict:
    """Los campos del formulario de acceso que lee su vista (request.form…/request.POST…): usuario y clave."""
    nodo = codigo.nodo_vista(fila)
    if nodo is None:
        if marco == "django" and "LoginView" in (fila.get("vista") or ""):
            return {"formato": "form", "campos": {"usuario": "username", "clave": "password"}}
        return {}
    textos = []
    for x in ast.walk(nodo):
        if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr in ("get", "getlist") and \
                re.search(r"(form|POST|json|data|args)$", ast.unparse(x.func.value)) and x.args and \
                isinstance(x.args[0], ast.Constant) and isinstance(x.args[0].value, str):
            textos.append(x.args[0].value)
        elif isinstance(x, ast.Subscript) and re.search(r"(form|POST|json)$", ast.unparse(x.value)) and \
                isinstance(x.slice, ast.Constant) and isinstance(x.slice.value, str):
            textos.append(x.slice.value)
    if any("OAuth2PasswordRequestForm" in ast.unparse(x) for x in ast.walk(nodo) if isinstance(x, ast.arg)):
        return {"formato": "form", "campos": {"usuario": "username", "clave": "password"}}
    usuario = next((t for t in textos if re.search(r"(usuario|username|user|email|correo|login|nombre|alias)", t, re.I)
                    and not RE_CAMPO_CLAVE.search(t)), None)
    clave = next((t for t in textos if RE_CAMPO_CLAVE.search(t) or re.search(r"(^pass|pin$)", t, re.I)), None)
    if usuario and clave:
        fmt = "json" if any(re.search(r"json", ast.unparse(x)) for x in ast.walk(nodo) if isinstance(x, ast.Attribute)
                            and x.attr in ("json", "get_json")) else "form"
        return {"formato": fmt, "campos": {"usuario": usuario, "clave": clave}}
    return {}


def recursos_con_dueno(rutas: list, codigo: Codigo, excluidas: list) -> tuple[list, list]:
    """Las rutas con parámetro cuya vista (o lo que llama) carga un modelo con dueño. Si la ruta nombra uno de ellos
    (el trozo antes del último parámetro), ese; si no, el único que carga; si carga varios o no se lee la vista,
    pregunta."""
    por_modelo, dudas, sin_leer, varios = {}, [], [], []
    duenos = codigo.duenos
    for r in rutas:
        if not r.get("parametros") or RE_SALIR.search(r["ruta"]):
            continue
        segs = r["ruta"].strip("/").split("/")
        ultimo = max(i for i, s in enumerate(segs) if s.startswith("{"))
        antes = segs[ultimo - 1] if ultimo > 0 else ""
        nodo = codigo.nodo_vista(r)
        # lo que la vista nombra ella misma (y sus dependencias) manda; lo que traen las funciones que llama, solo si
        # es un único modelo con dueño (una vista que llama a medio proyecto trae de todo)
        directos = {x.id if isinstance(x, ast.Name) else x.attr for x in ast.walk(nodo)
                    if isinstance(x, (ast.Name, ast.Attribute))} & set(duenos) if nodo is not None else set()
        todos = codigo.nombres_usados(nodo) & set(duenos) if nodo is not None else set()
        cargados = directos or todos
        param = re.sub(r"(_?id|_?pk|_?uuid|_?slug|_?num)$", "", segs[ultimo].strip("{}").split(":")[0], flags=re.I)
        nombrado = [m for m in codigo.modelos if param and casa_nombre(param, m)]
        if codigo.usuario and ((antes and casa_nombre(antes, codigo.usuario)) or codigo.usuario in nombrado):
            continue                                    # la ruta es del propio usuario (un perfil): no es «su recurso»
        if nombrado and not any(m in duenos for m in nombrado):
            continue                                    # el parámetro nombra un modelo SIN dueño (un producto, una sala)
        por_nombre = [m for m in nombrado if m in duenos] or [m for m in duenos if antes and casa_nombre(antes, m)]
        if por_nombre and (nodo is None or cargados):
            elegido = por_nombre[0]
        elif len(cargados) == 1:
            elegido = next(iter(cargados))
        elif len(cargados) > 1:
            varios.append(({"metodo": r["metodo"], "ruta": r["ruta"]}, sorted(cargados)))
            continue
        else:
            if nodo is None and r["proteccion_resumen"] not in ("ninguna", "publica_declarada"):
                sin_leer.append({"metodo": r["metodo"], "ruta": r["ruta"]})
            continue
        por_modelo.setdefault(elegido, []).append({"metodo": r["metodo"], "ruta": r["ruta"]})
    if varios:
        modelos = sorted({m for _, ms in varios for m in ms})
        dudas.append({"prioridad": 5, "tema": "recurso", "rutas": [x for x, _ in varios][:30],
                      "hoy": f"cada vista carga varios modelos con dueño ({', '.join(modelos)[:200]}): no sé de cuál es "
                             "el parámetro", "pregunta": "¿Alguna de estas rutas es de un objeto de un usuario que otro no "
                                                         "debe ver? ¿De qué modelo?",
                      "propuesta": None, "como_contestar": "el nombre del modelo (todas esas rutas) · un recurso "
                      "{nombre, rutas} · «no»", "respuesta": None})
    if sin_leer:
        dudas.append({"prioridad": 5, "tema": "recurso", "rutas": sin_leer[:30],
                      "hoy": "rutas con parámetro cuya vista no pude leer (no está en el proyecto o se construye de otra "
                             "forma): no sé qué objeto cargan",
                      "pregunta": "¿Alguna carga un objeto de un usuario que otro no debe ver?", "propuesta": None,
                      "como_contestar": "un recurso {nombre, rutas} · «no»", "respuesta": None})
    recursos = []
    for modelo, rs in sorted(por_modelo.items()):
        cadena = duenos[modelo]
        m = codigo.modelos[modelo]
        descripcion = " → ".join(
            (f"{p['modelo']}.{p['campo']}" if p.get("campo") else f"{p['modelo']} (miembros: "
             f"{p.get('union') or p.get('m2m')})") for p in cadena)
        recursos.append({"nombre": singular(modelo), "modelo": modelo,
                         "campo_dueno": cadena[0].get("campo") if cadena[0]["tipo"] == "directo" else None,
                         "dueno": descripcion, "cadena": cadena, "origen": f"{m['fichero']}:{m['linea']}",
                         "rutas": rs[:16]})
    return recursos, dudas


def recursos_sin_dueno(rutas: list, codigo: Codigo, con_nombre: set) -> list:
    """Modelos sin dueño cuyo nombre casa con el trozo anterior a un parámetro: solo rellenan la matriz."""
    sin = []
    for nombre_m in sorted(codigo.modelos):
        if nombre_m in codigo.duenos:                 # el propio usuario sí: rellena /usuarios/{id}
            continue
        nombre = singular(nombre_m)
        if nombre in con_nombre or nombre in {x["nombre"] for x in sin}:
            continue
        rutas_m = []
        for r in rutas:
            segs = r["ruta"].strip("/").split("/")
            for i, s in enumerate(segs):
                if s.startswith("{") and i > 0 and casa_nombre(segs[i - 1], nombre_m):
                    patron = "/" + "/".join(segs[: i + 1])
                    if {"metodo": "*", "ruta": patron} not in rutas_m:
                        rutas_m.append({"metodo": "*", "ruta": patron})
                    break
        if rutas_m:
            m = codigo.modelos[nombre_m]
            sin.append({"nombre": nombre, "modelo": nombre_m, "origen": f"{m['fichero']}:{m['linea']}", "rutas": rutas_m[:8]})
    return sin


def agrupar(esperado: list, metodos_ruta: dict | None = None) -> list:
    """Junta los métodos de una misma ruta con los mismos roles (metodo «*», solo si son TODOS los métodos de esa ruta
    en el inventario: si no, «*» abarcaría métodos que no tienen esa expectativa) y, si todas las rutas y métodos bajo
    un mismo primer trozo tienen los mismos roles, las junta en «/trozo/*»."""
    metodos_ruta = metodos_ruta or {}
    por_ruta, origen = {}, {}
    for e in esperado:
        por_ruta.setdefault((e["ruta"], tuple(e["roles"])), []).append(e["metodo"])
        origen.setdefault((e["ruta"], tuple(e["roles"])), e.get("origen"))
    filas = []
    for (r, roles), ms in sorted(por_ruta.items()):
        extra = {"origen": origen[(r, roles)]} if origen.get((r, roles)) else {}
        if len(ms) > 1 and set(ms) == metodos_ruta.get(r, set(ms)):
            filas.append({"metodo": "*", "ruta": r, "roles": list(roles), **extra})
        else:
            filas += [{"metodo": m, "ruta": r, "roles": list(roles), **extra} for m in sorted(ms)]
    grupos = {}
    for f in filas:
        seg = f["ruta"].strip("/").split("/")[0]
        if seg and not seg.startswith("{"):
            grupos.setdefault(seg, []).append(f)
    out, hechos = [], set()
    for seg, fs in sorted(grupos.items()):
        conjuntos = {tuple(f["roles"]) for f in fs}
        cubiertos = {(m, f["ruta"]) for f in fs for m in (metodos_ruta.get(f["ruta"], set()) if f["metodo"] == "*"
                                                          else {f["metodo"]})}
        todos = {(m, r) for r, ms in metodos_ruta.items() if r.startswith(f"/{seg}/") for m in ms}
        if len(fs) >= 3 and len(conjuntos) == 1 and all(f["ruta"].startswith(f"/{seg}/") for f in fs) and \
                (not metodos_ruta or todos <= cubiertos):
            orig = sorted({f.get("origen") for f in fs if f.get("origen")})
            out.append({"metodo": "*", "ruta": f"/{seg}/*", "roles": list(next(iter(conjuntos))),
                        **({"origen": "; ".join(orig)[:160]} if orig else {})})
            hechos.update(id(f) for f in fs)
    out += [f for f in filas if id(f) not in hechos]
    return out


# ----------------------------------------------------------------------------------------------------------------
# Las respuestas
# ----------------------------------------------------------------------------------------------------------------
def aplicar(ficha: dict) -> tuple[dict, list, list]:
    """Pasa a la ficha las respuestas de las preguntas contestadas y no aplicadas: (ficha, aplicadas, errores).
    acceso: «si» → la propuesta; una lista de roles → esos roles; «publica» → rutas_publicas; «no_se» → nada (sin
    expectativa). produccion/limites: un objeto con los campos. recurso: «no», el nombre de un modelo o un recurso
    {nombre, rutas}. Cualquier otro texto: «lo corregí a mano» (se marca, no se toca la ficha)."""
    aplicadas, errores = [], []
    roles = ficha.get("roles", [])
    for p in ficha.get("preguntas") or []:
        r = p.get("respuesta")
        if r in (None, "", []) or p.get("aplicada"):
            continue
        tema, rutas = p.get("tema"), p.get("rutas") or []
        try:
            if tema in ("acceso_rol", "acceso_anonimo"):
                if r == "si":
                    prop = p.get("propuesta") or {}
                    if prop.get("publica"):
                        r = "publica"
                    elif prop.get("roles"):
                        r = list(prop["roles"])
                    else:
                        raise ValueError("«si» sin propuesta: contesta con la lista de roles o «publica»")
                if r == "publica":
                    ficha.setdefault("rutas_publicas", []).extend(
                        {"metodo": x["metodo"], "ruta": x["ruta"], "origen": f"respuesta {p['id']}"} for x in rutas)
                elif isinstance(r, list):
                    malos = [x for x in r if x not in roles]
                    if malos:
                        raise ValueError(f"roles que no están en «roles»: {malos}")
                    ficha.setdefault("acceso_esperado", []).extend(
                        {"metodo": x["metodo"], "ruta": x["ruta"], "roles": list(r), "origen": f"respuesta {p['id']}"}
                        for x in rutas)
            elif tema in ("produccion", "limites"):
                if isinstance(r, dict):
                    destino = ficha.setdefault(tema, {})
                    for k, v in r.items():
                        if k not in destino:
                            raise ValueError(f"«{k}» no es un campo de {tema}")
                        destino[k] = v
            elif tema == "recurso":
                if isinstance(r, dict) and r.get("nombre") and isinstance(r.get("rutas"), list):
                    ficha.setdefault("recursos_con_dueno", []).append(dict(r, origen=f"respuesta {p['id']}"))
                elif isinstance(r, str) and r not in ("no", "no_se"):
                    rec = next((x for x in ficha.get("recursos_con_dueno", []) if r in (x.get("modelo"), x["nombre"])),
                               None)
                    if rec is None:
                        ficha.setdefault("recursos_con_dueno", []).append(
                            {"nombre": singular(r), "modelo": r, "rutas": list(rutas), "origen": f"respuesta {p['id']}"})
                    else:
                        rec["rutas"] += [x for x in rutas if x not in rec["rutas"]]
            p["aplicada"] = True
            p.pop("rechazada", None)
            aplicadas.append(p["id"])
        except ValueError as e:
            _rechazar(p, str(e))
            errores.append(f"{p.get('id')}: {e}")
    # un recurso cuyas rutas quedan todas para la administración no tiene IDOR entre usuarios: pasa a sin dueño (sigue
    # rellenando sus rutas en la matriz)
    privilegiados = {"admin", "staff"}
    tmp = {"rutas_publicas": ficha.get("rutas_publicas", []), "acceso_esperado": ficha.get("acceso_esperado", [])}
    for rec in list(ficha.get("recursos_con_dueno", [])):
        vistos = [_esperado_simple(tmp, x["metodo"], x["ruta"]) for x in rec.get("rutas", [])]
        if vistos and all(v is not None and set(v) <= privilegiados for v in vistos):
            ficha["recursos_con_dueno"].remove(rec)
            ficha.setdefault("recursos_sin_dueno", []).append(
                {k: v for k, v in rec.items() if k not in ("campo_dueno", "dueno")} |
                {"nota": "solo lo usa la administración: sin IDOR, solo rellena sus rutas"})
            aplicadas.append(f"{rec['nombre']} → recursos_sin_dueno")
    return ficha, aplicadas, errores


def _rechazar(p: dict, motivo: str) -> None:
    """Una respuesta que no se puede aplicar deja la pregunta PENDIENTE: si se quedara puesta, la pregunta parecería
    contestada y esas rutas se quedarían sin juzgar en silencio."""
    p["rechazada"] = {"respuesta": p.get("respuesta"), "motivo": motivo}
    p["respuesta"] = None
    p.pop("aplicada", None)


def _esperado_simple(ficha: dict, metodo: str, ruta: str):
    """Los roles esperados de una ruta según la ficha (la entrada más específica que la cubre), o None."""
    def cubre(e):
        if e.get("metodo", "*") not in ("*", metodo):
            return False
        patron = e["ruta"]
        if patron.endswith("/*"):
            return ruta.startswith(patron[:-1]) or ruta == patron[:-2]
        return patron == ruta
    if any(cubre(e) for e in ficha.get("rutas_publicas", [])):
        return None
    cand = [e for e in ficha.get("acceso_esperado", []) if cubre(e)]
    if not cand:
        return None
    return max(cand, key=lambda e: (not e["ruta"].endswith("*"), len(e["ruta"]), e.get("metodo") != "*"))["roles"]


# ----------------------------------------------------------------------------------------------------------------
# El adaptador de partida
# ----------------------------------------------------------------------------------------------------------------
CABECERA = '''"""Adaptador de seguridad (contrato 8) para {app}. BORRADOR de ficha_borrador.py {version}.

Revisa cada «COMPLETAR» y pásalo por comprobar_adaptador_seguridad.py --raiz <copia> antes de confirmar la ficha. La
base es SIEMPRE una SQLite de usar y tirar dentro de `carpeta`, nunca la del proyecto: comprobar_adaptador_seguridad.py
y en_marcha.py paran si aparece o cambia algo en el proyecto fuera de `carpeta`. Valores de prueba inventados.
"""
import os
import re
import sqlite3
import sys
from pathlib import Path

FRAMEWORK = "{marco}"
# La copia del proyecto: la que dan las herramientas con --raiz (SEGURIDAD_RAIZ) o, si no, la de cuando se escribió el
# borrador, relativa a este fichero (sin suponer una estructura de carpetas fija).
RAIZ = Path(os.environ.get("SEGURIDAD_RAIZ") or (Path(__file__).resolve().parent / {relativa!r})).resolve()
CLAVE_PRUEBA = "clave-de-prueba-local-123"
_E = {{}}


def _copiar(origen, destino):
    a, b = sqlite3.connect(str(origen)), sqlite3.connect(str(destino))
    a.backup(b)
    a.close()
    b.close()


def _entorno(carpeta):
    """Las variables que el proyecto LEE (buscadas en su código), a valores de prueba: la base en `carpeta`, la clave
    secreta y los hosts. Va antes de importar nada del proyecto."""
{entorno}


def _casa(parametro, modelo):
    p = re.sub(r"(_?id|_?pk|_?uuid|_?slug)$", "", parametro.lower())
    m = modelo.lower()
    return bool(p) and (p == m or p.rstrip("s") == m or p == m + "es" or p[:-2] == m)


def _valores(creados, parametros):
    """El valor de cada parámetro de sus rutas: el id del objeto que nombra (proyecto_id → el proyecto), o el del
    recurso."""
    out = {{"id": creados[-1][1], "pk": creados[-1][1]}}
    for p in parametros:
        out[p] = next((pk for nombre, pk in creados if _casa(p, nombre)), creados[-1][1])
    return out

'''

DJANGO = '''
ROLES_SIN_GRUPO = {sin_grupo!r}     # los demás roles son grupos de Django con ese nombre (los nombra el código)
CAMPO_ROL = {campo_rol!r}           # un campo de texto con el rol en el modelo de usuario, o None
RECURSOS = {recursos}


def preparar(carpeta):
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    _E["carpeta"] = carpeta
    _E["bd"] = carpeta / "seguridad.sqlite3"
    _entorno(carpeta)
    if str(RAIZ) not in sys.path:
        sys.path.insert(0, str(RAIZ))
    sys.path.insert(0, str(carpeta))
    (carpeta / "ajustes_seguridad.py").write_text(
        "from {ajustes} import *  # noqa\\n"                          # COMPLETAR si los ajustes son otros
        "DATABASES = {{alias: {{'ENGINE': 'django.db.backends.sqlite3', 'NAME': %r}} for alias in DATABASES}}\\n"
        "SECRET_KEY = 'clave-secreta-de-prueba-local-0123456789abcdefghij'\\n"
        "ALLOWED_HOSTS = list(ALLOWED_HOSTS) + ['testserver', 'localhost', '127.0.0.1']\\n"
        "MEDIA_ROOT = %r\\n"
        "PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']  # solo para crear usuarios deprisa\\n"
        "EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'\\n"
        "CACHES = {{'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}}}\\n"
        % (str(_E["bd"]), str(carpeta / "media")), encoding="utf-8")
    os.environ["DJANGO_SETTINGS_MODULE"] = "ajustes_seguridad"
    import django
    django.setup()
    from django.core.management import call_command
    call_command("migrate", run_syncdb=True, verbosity=0)
    from django.db import connections
    connections.close_all()
    _copiar(_E["bd"], carpeta / "limpia.sqlite_copia")


def aplicacion():
    from django.core.wsgi import get_wsgi_application
    return get_wsgi_application()


def crear_usuario(rol, nombre):
    from django.contrib.auth import get_user_model
    User = get_user_model()
    campos = {{User.USERNAME_FIELD: nombre if User.USERNAME_FIELD != "email" else nombre + "@example.test"}}
    u = User.objects.create_user(**campos, password=CLAVE_PRUEBA)
    if rol in ("staff", "admin"):
        u.is_staff = True
    if rol == "admin":
        u.is_superuser = True
    if CAMPO_ROL:
        setattr(u, CAMPO_ROL, rol)
    u.save()
    if rol not in ROLES_SIN_GRUPO:                   # COMPLETAR si el rol no es un grupo (un permiso, otro modelo)
        from django.contrib.auth.models import Group
        u.groups.add(Group.objects.get_or_create(name=rol)[0])
    return {{"id": u.pk, "usuario": getattr(u, User.USERNAME_FIELD), "clave": CLAVE_PRUEBA}}


def entrar(cliente, usuario):
    from django.contrib.auth import get_user_model
    cliente.force_login(get_user_model().objects.get(pk=usuario["id"]))


def _modelo(nombre):
    from django.apps import apps
    return next(m for m in apps.get_models() if m.__name__ == nombre)


def _rellenar(Modelo, valores, nombre="prueba", dueno=None, nivel=0):
    """Los campos obligatorios sin valor por defecto, con valores de prueba (COMPLETAR si alguno tiene reglas). Una
    clave ajena obligatoria a otro modelo crea ese otro objeto (al usuario: el dueño)."""
    import datetime
    from django.contrib.auth import get_user_model
    from django.db import models
    from django.utils import timezone
    for f in Modelo._meta.concrete_fields:
        if f.primary_key or f.null or f.has_default() or f.name in valores or f.attname in valores \\
                or getattr(f, "auto_now", False) or getattr(f, "auto_now_add", False):
            continue
        if f.is_relation:
            if nivel > 3:
                continue
            if f.related_model is get_user_model() and dueno:
                valores[f.attname] = dueno["id"]
            else:
                Padre = f.related_model
                valores[f.attname] = Padre.objects.create(**_rellenar(Padre, {{}}, nombre, dueno, nivel + 1)).pk
            continue
        if isinstance(f, models.BooleanField):
            v = False
        elif isinstance(f, (models.IntegerField, models.FloatField, models.DecimalField)):
            v = 1
        elif isinstance(f, models.DateTimeField):
            v = timezone.now()
        elif isinstance(f, models.DateField):
            v = datetime.date(2026, 1, 1)
        elif isinstance(f, models.EmailField):
            v = nombre + "@example.test"
        elif isinstance(f, (models.CharField, models.TextField)):
            v = (nombre + "-" + f.name)[: f.max_length or 200]
        else:
            continue
        valores[f.name] = v
    return valores


def crear_recurso(recurso, dueno):
    """Crea el objeto y, si su dueño va a través de otros (anidado o por miembros), la cadena hasta el usuario."""
    if recurso not in RECURSOS:
        raise NotImplementedError("COMPLETAR: crear_recurso para " + recurso)
    info, arriba, creados = RECURSOS[recurso], None, []
    for paso in reversed(info["cadena"]):
        Modelo = _modelo(paso["modelo"])
        valores = {{}}
        if paso.get("hacia") == "USUARIO":
            valores[paso["campo"] + "_id"] = dueno["id"]
        elif paso.get("campo") and arriba is not None:
            valores[paso["campo"] + "_id"] = arriba.pk
        obj = Modelo.objects.create(**_rellenar(Modelo, valores, dueno=dueno))
        if paso.get("m2m") and dueno:
            getattr(obj, paso["m2m"]).add(dueno["id"])
        if paso.get("union") and dueno:
            Union = _modelo(paso["union"])
            Union.objects.create(**_rellenar(Union, {{paso["campo_objeto"] + "_id": obj.pk,
                                                      paso["campo_usuario"] + "_id": dueno["id"]}}, dueno=dueno))
        creados.append((paso["modelo"], obj.pk))
        arriba = obj
    return _valores(creados, info["parametros"])


def reiniciar():
    from django.db import connections
    connections.close_all()
    _copiar(_E["carpeta"] / "limpia.sqlite_copia", _E["bd"])
'''

SQLA = '''
APP = ({modulo!r}, {fabrica!r}, {config!r})   # módulo, objeto o fábrica de la aplicación, y su configuración
MODELOS = {modelos!r}
USUARIO_MODELO = {usuario!r}                    # COMPLETAR si el modelo de usuario es otro
CAMPO_NOMBRE = {campo_nombre!r}
CAMPO_CLAVE = {campo_clave!r}
CAMPO_ROL = {campo_rol!r}                        # campo de texto con el nombre del rol, o None
CAMPO_ADMIN = {campo_admin!r}                    # campo booleano de administrador, o None
RECURSOS = {recursos}


def _crear_app():
    import importlib
    import inspect
    obj = getattr(importlib.import_module(APP[0]), APP[1])
    if inspect.isfunction(obj):                      # una fábrica (create_app, crear_app…): se llama
        obj = obj(APP[2]) if APP[2] else obj()
    return obj


def _modelo(nombre):
    import importlib
    return getattr(importlib.import_module(MODELOS[nombre]), nombre)


def _motor():
    if "motor" not in _E:
        from sqlalchemy import create_engine
        _E["motor"] = create_engine(_E["url"])
    return _E["motor"]


def _pk(obj):
    from sqlalchemy import inspect as inspeccionar
    return inspeccionar(obj).identity[0]


def _rellenar(obj, Modelo, nombre="prueba", s=None, dueno=None, nivel=0):
    """Las columnas obligatorias sin valor por defecto, con valores de prueba (COMPLETAR si alguna tiene reglas). Una
    clave ajena obligatoria a otra tabla crea ese otro objeto (a la del usuario: el dueño)."""
    import datetime
    for col in Modelo.__table__.columns:
        if col.primary_key or col.nullable or col.default is not None or col.server_default is not None \\
                or getattr(obj, col.key, None) is not None:
            continue
        if col.foreign_keys:
            if s is None or nivel > 3:
                continue
            tabla = next(iter(col.foreign_keys)).column.table
            if dueno and USUARIO_MODELO and tabla is _modelo(USUARIO_MODELO).__table__:
                setattr(obj, col.key, dueno["id"])
                continue
            Padre = next((m.class_ for m in Modelo.registry.mappers if m.local_table is tabla), None)
            if Padre is not None:
                padre = Padre()
                _rellenar(padre, Padre, nombre, s, dueno, nivel + 1)
                s.add(padre)
                s.flush()
                setattr(obj, col.key, _pk(padre))
            continue
        try:
            tipo = col.type.python_type
        except NotImplementedError:
            tipo = str
        if tipo is str:
            v = nombre + "@example.test" if re.search(r"(mail|correo)", col.key) else f"{{nombre}}-{{col.key}}"
            v = v[: getattr(col.type, "length", None) or 200]
        elif tipo is bool:
            v = False
        elif tipo in (int, float):
            v = tipo(1)
        elif tipo is datetime.datetime:
            v = datetime.datetime(2026, 1, 1)
        elif tipo is datetime.date:
            v = datetime.date(2026, 1, 1)
        else:
            continue
        setattr(obj, col.key, v)


def preparar(carpeta):
{parar}    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    _E["carpeta"] = carpeta
    _E["bd"] = carpeta / "seguridad.sqlite3"
    _E["url"] = "sqlite:///" + _E["bd"].as_posix()
    _entorno(carpeta)
    if str(RAIZ) not in sys.path:
        sys.path.insert(0, str(RAIZ))
    _E["app"] = _crear_app()
{tablas}    _copiar(_E["bd"], carpeta / "limpia.sqlite_copia")


def aplicacion():
    return _E["app"]


def _clave(u):
{clave}


def crear_usuario(rol, nombre):
{sin_usuario}    from sqlalchemy.orm import Session
    Modelo = _modelo(USUARIO_MODELO)
    with Session(_motor()) as s:
        u = Modelo()
        setattr(u, CAMPO_NOMBRE, nombre + "@example.test" if re.search(r"(mail|correo)", CAMPO_NOMBRE) else nombre)
        _clave(u)
        if CAMPO_ROL:
            setattr(u, CAMPO_ROL, rol)               # COMPLETAR si el rol va con otro valor
        if CAMPO_ADMIN:
            setattr(u, CAMPO_ADMIN, rol == "admin")
        _rellenar(u, Modelo, nombre, s)
        s.add(u)
        s.commit()
        return {{"id": _pk(u), "usuario": getattr(u, CAMPO_NOMBRE), "clave": CLAVE_PRUEBA, "rol": rol}}


def crear_recurso(recurso, dueno):
    """Crea el objeto y, si su dueño va a través de otros (anidado o por miembros), la cadena hasta el usuario."""
    if recurso not in RECURSOS:
        raise NotImplementedError("COMPLETAR: crear_recurso para " + recurso)
    from sqlalchemy.orm import Session
    info, creados = RECURSOS[recurso], []
    with Session(_motor()) as s:
        arriba = None
        for paso in reversed(info["cadena"]):
            Modelo = _modelo(paso["modelo"])
            obj = Modelo()
            if paso.get("hacia") == "USUARIO":
                setattr(obj, paso["campo"], dueno["id"])
            elif paso.get("campo") and arriba is not None:
                setattr(obj, paso["campo"], _pk(arriba))
            _rellenar(obj, Modelo, s=s, dueno=dueno)
            s.add(obj)
            s.flush()
            if paso.get("union") and dueno:
                Union = _modelo(paso["union"])
                x = Union()
                setattr(x, paso["campo_objeto"], _pk(obj))
                setattr(x, paso["campo_usuario"], dueno["id"])
                _rellenar(x, Union, s=s, dueno=dueno)
                s.add(x)
                s.flush()
            creados.append((paso["modelo"], _pk(obj)))
            arriba = obj
        s.commit()
    return _valores(creados, info["parametros"])


def reiniciar():
    if "motor" in _E:
        _E["motor"].dispose()
    _copiar(_E["carpeta"] / "limpia.sqlite_copia", _E["bd"])
'''

ENTRAR_FLASK = '''

def entrar(cliente, usuario):
    # Flask-Login guarda el id en la sesión; si el proyecto usa otra clave (session["id"]…), cámbiala aquí
    with cliente.session_transaction() as s:
        s["_user_id"] = str(usuario["id"])
        s["_fresh"] = True
'''

ENTRAR_FLASK_NO = '''

def entrar(cliente, usuario):
    raise NotImplementedError("COMPLETAR: entrar (el proyecto no usa Flask-Login: entra por el formulario de acceso "
                              "o pon en la sesión lo que pone la vista de acceso)")
'''

ENTRAR_FASTAPI = '''
ACCESO = {acceso!r}                                  # la ruta de acceso de la ficha (OAuth2 de contraseña)
CAMPOS_ACCESO = {campos!r}


def entrar(cliente, usuario):
    r = cliente.post(ACCESO, data={{CAMPOS_ACCESO["usuario"]: usuario["usuario"], CAMPOS_ACCESO["clave"]: usuario["clave"]}})
    r.raise_for_status()
    cliente.headers["Authorization"] = "Bearer " + r.json()["access_token"]
'''

RE_HASH = re.compile(r"^((get_)?(cifrar|hash|hashear|encriptar|generar_hash|crear_hash|hacer_hash)(_?(la_)?(clave|password|"
                     r"contrasena|pass))?|hash_password|make_password|get_password_hash|password_hash)$", re.I)
RE_SETTER = re.compile(r"^(set|poner|cambiar|establecer|guardar|fijar)_?(password|clave|contrasena)$", re.I)


def como_guardar_clave(codigo: Codigo) -> tuple[str, str]:
    """(código de _clave(u), de dónde): cómo guarda la clave el proyecto. Por orden: un método del modelo de usuario
    (set_password…), un campo que el modelo cifra al asignarlo (@validates), una función propia de cifrar, un
    CryptContext de passlib, werkzeug, bcrypt. Si no se sabe, COMPLETAR (NotImplementedError)."""
    m = codigo.modelos.get(codigo.usuario or "", {})
    campo = next((c["campo"] for c in m.get("campos", []) if RE_CAMPO_CLAVE.search(c["campo"])), None)
    setter = next((x for x in m.get("metodos", []) if RE_SETTER.match(x)), None)
    if setter:
        return f"    u.{setter}(CLAVE_PRUEBA)", f"el método {codigo.usuario}.{setter}"
    if campo and campo in m.get("validados", []):
        return f"    setattr(u, CAMPO_CLAVE, CLAVE_PRUEBA)              # el modelo la cifra al asignarla (@validates)", \
            f"@validates({campo!r}) en {codigo.usuario}"
    for nombre, defs in sorted(codigo.funciones.items()):
        if RE_HASH.match(nombre):
            rel, f = defs[0]
            if f.args.args:
                mod = rel[:-3].replace("/", ".").removesuffix(".__init__")
                return (f"    from {mod} import {nombre}\n    setattr(u, CAMPO_CLAVE, {nombre}(CLAVE_PRUEBA))",
                        f"la función {nombre} de {rel}")
    for rel, arbol in codigo.arboles.items():
        for n in arbol.body:
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and \
                    _nombre_llamada(n.value).endswith("CryptContext") and isinstance(n.targets[0], ast.Name):
                mod = rel[:-3].replace("/", ".").removesuffix(".__init__")
                return (f"    from {mod} import {n.targets[0].id}\n    setattr(u, CAMPO_CLAVE, "
                        f"{n.targets[0].id}.hash(CLAVE_PRUEBA))", f"el CryptContext de {rel}")
    if codigo.usa(r"check_password_hash|generate_password_hash"):
        return ("    from werkzeug.security import generate_password_hash\n"
                "    setattr(u, CAMPO_CLAVE, generate_password_hash(CLAVE_PRUEBA))", "werkzeug.security")
    if codigo.usa(r"bcrypt\.(checkpw|hashpw)"):
        return ("    import bcrypt\n    setattr(u, CAMPO_CLAVE, bcrypt.hashpw(CLAVE_PRUEBA.encode(), bcrypt.gensalt())"
                ".decode())", "bcrypt")
    return ('    raise NotImplementedError("COMPLETAR: cómo guarda la clave el proyecto (cifrada) en " + str(CAMPO_CLAVE))',
            "no lo sé")


def campo_de_acceso(ficha: dict, inv: dict, codigo: Codigo, campos: set) -> str | None:
    """El campo del modelo de usuario que la vista de acceso compara con lo que llega: `Usuario.nombre == x`,
    `filter_by(apodo=x)`, `where(Usuario.correo == x)`."""
    acceso = ficha.get("acceso") or {}
    fila = next((r for r in inv.get("rutas", []) if r.get("ruta") == acceso.get("ruta") and r.get("metodo") == "POST"),
                None)
    nodo = codigo.nodo_vista(fila) if fila else None
    if nodo is None or not codigo.usuario:
        return None
    for x in ast.walk(nodo):
        if isinstance(x, ast.Compare):
            for lado in [x.left, *x.comparators]:
                if isinstance(lado, ast.Attribute) and isinstance(lado.value, ast.Name) and \
                        lado.value.id == codigo.usuario and lado.attr in campos:
                    return lado.attr
        if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr in ("filter_by", "get_by"):
            for k in x.keywords:
                if k.arg in campos:
                    return k.arg
    return None


def lineas_entorno(variables: dict, marco: str) -> tuple[str, list, bool]:
    """(cuerpo de _entorno, notas, ¿la base queda redirigida?)."""
    lineas, notas = [], []
    for v in variables["bd_url"]:
        lineas.append(f'    os.environ[{v["nombre"]!r}] = "sqlite:///" + (Path(carpeta) / "seguridad.sqlite3").as_posix()'
                      f'   # la base: {v["fichero"]}:{v["linea"]}')
    for v in variables["bd_fichero"]:
        lineas.append(f'    os.environ[{v["nombre"]!r}] = str(Path(carpeta) / "seguridad.sqlite3")   # la base: '
                      f'{v["fichero"]}:{v["linea"]}')
    for v in variables["secreto"]:
        lineas.append(f'    os.environ[{v["nombre"]!r}] = "clave-secreta-de-prueba-local-0123456789abcdefghij"   # '
                      f'{v["fichero"]}:{v["linea"]}')
    for v in variables["hosts"]:
        defecto = str(v.get("defecto") or "")
        valor = ",".join([h for h in re.split(r"[,\s]+", defecto) if h] + ["localhost", "127.0.0.1", "testserver"])
        lineas.append(f'    os.environ[{v["nombre"]!r}] = {valor!r}   # los de siempre más los locales: '
                      f'{v["fichero"]}:{v["linea"]}')
    for v in variables["bd_piezas"]:
        lineas.append(f'    # COMPLETAR: {v["nombre"]} ({v["fichero"]}:{v["linea"]}) es una pieza de la base (servidor, '
                      'usuario…): no se puede apuntar a una SQLite cambiándola')
    for v in variables["otras_obligatorias"]:
        lineas.append(f'    # COMPLETAR: os.environ[{v["nombre"]!r}] = …   # obligatoria ({v["fichero"]}:{v["linea"]})')
    redirigida = marco == "django" or bool(variables["bd_url"] or variables["bd_fichero"])
    if not lineas:
        lineas.append("    pass   # COMPLETAR: el proyecto no lee variables de entorno que yo reconozca")
    if variables["bd_piezas"] and not (variables["bd_url"] or variables["bd_fichero"]):
        notas.append("la base se configura por piezas (servidor, usuario…): no sé apuntarla a una SQLite")
    return "\n".join(lineas), notas, redirigida


def adaptador(ficha: dict, inv: dict, raiz: Path, ajustes: str | None, app_spec: str | None,
              salida: Path | None = None) -> str:
    marco = ficha["framework"]
    carga = inv.get("carga") or {}
    codigo = Codigo(raiz, inv.get("configuracion") or {})
    app_spec = app_spec or carga.get("app") or "app:app"
    modulo, _, fabrica = app_spec.partition(":")
    fabrica = (fabrica or "app").rstrip("()").split(".")[-1]
    try:
        relativa = os.path.relpath(raiz, (salida or raiz).resolve())
    except ValueError:                               # otra unidad en Windows
        relativa = str(raiz)
    variables = clasificar_variables(codigo.lecturas_entorno())
    entorno, _, redirigida = lineas_entorno(variables, marco)
    datos = {"app": raiz.name, "version": VERSION, "marco": marco, "relativa": relativa.replace("\\", "/"),
             "entorno": entorno}
    texto = CABECERA.format(**datos)
    recursos = {}
    for rec in ficha.get("recursos_con_dueno", []) + ficha.get("recursos_sin_dueno", []):
        cadena = rec.get("cadena") or [{"modelo": rec.get("modelo") or rec["nombre"].capitalize(), "tipo": "solo"}]
        parametros = sorted({p for r in rec.get("rutas", []) for p in re.findall(r"\{([^{}:]+)", r["ruta"])})
        recursos[rec["nombre"]] = {"cadena": cadena, "parametros": parametros}
    rec_txt = json.dumps(recursos, ensure_ascii=False, indent=4).replace("null", "None").replace("true", "True") \
        .replace("false", "False")
    roles = ficha.get("roles", [])
    if marco == "django":
        usuario = codigo.modelos.get(codigo.usuario or "", {})
        campo_rol = next((c["campo"] for c in usuario.get("campos", []) if RE_ROL_CAMPO.match(c["campo"])
                          and c.get("texto") == "texto"), None)
        sin_grupo = sorted({roles[1] if len(roles) > 1 else "usuario", "staff", "admin", "anonimo"})
        return texto + DJANGO.format(ajustes=ajustes or carga.get("ajustes") or "COMPLETAR.settings",
                                     recursos=rec_txt, sin_grupo=sin_grupo, campo_rol=campo_rol)
    usuario = codigo.modelos.get(codigo.usuario or "", {})
    campos = usuario.get("campos", [])
    nombres = [c["campo"] for c in campos]
    campo_clave = next((c["campo"] for c in campos if RE_CAMPO_CLAVE.search(c["campo"])), None)
    # el nombre con que se entra: el que compara la vista de acceso (Usuario.nombre == …, filter_by(apodo=…)); si
    # no, uno de los de siempre; si no, el texto único; si no, el primer texto que no es la clave
    campo_nombre = campo_de_acceso(ficha, inv, codigo, set(nombres) - {campo_clave}) or next(
        (n for n in NOMBRES_CAMPO_USUARIO if n in nombres), None) or next(
        (c["campo"] for c in campos if c.get("unico") and c.get("texto") == "texto"), None) or next(
        (c["campo"] for c in campos if c.get("texto") == "texto" and c["campo"] != campo_clave
         and not RE_ROL_CAMPO.match(c["campo"])), None)
    campo_rol = next((c["campo"] for c in campos if RE_ROL_CAMPO.match(c["campo"]) and c.get("texto") != "bool"), None)
    campo_admin = next((c["campo"] for c in campos if RE_ADMIN_CAMPO.match(c["campo"])), None)
    clave, _ = como_guardar_clave(codigo)
    modelos = {n: codigo.modulo(n) for n in codigo.modelos}
    parar = "" if redirigida else (
        '    raise NotImplementedError("COMPLETAR: no sé redirigir la base del proyecto a `carpeta` (no encontré la '
        'variable que la apunta, o se configura por piezas). Sin eso la aplicación usaría SU base: no sigo. Pon aquí '
        'la variable o el ajuste que lee el proyecto, antes de importarlo")\n')
    sin_usuario = "" if (codigo.usuario and campo_nombre and campo_clave) else (
        '    raise NotImplementedError("COMPLETAR: crear_usuario (no reconozco el modelo de usuario o sus campos de '
        'nombre y clave)")\n')
    tablas = ("    _modelo(USUARIO_MODELO).metadata.create_all(_motor())   # las tablas, por si la aplicación no las "
              "crea\n") if codigo.usuario else "    # COMPLETAR: crear las tablas (metadata.create_all o las migraciones)\n"
    texto += SQLA.format(modulo=modulo, fabrica=fabrica, config=carga.get("config"), modelos=modelos,
                         usuario=codigo.usuario, campo_nombre=campo_nombre, campo_clave=campo_clave,
                         campo_rol=campo_rol, campo_admin=campo_admin, recursos=rec_txt, parar=parar, tablas=tablas,
                         clave=clave, sin_usuario=sin_usuario)
    if marco == "flask":
        return texto + (ENTRAR_FLASK if codigo.usa(r"flask_login") else ENTRAR_FLASK_NO)
    acceso = ficha.get("acceso") or {}
    return texto + ENTRAR_FASTAPI.format(acceso=acceso.get("ruta") or "/token",
                                         campos=acceso.get("campos") or {"usuario": "username", "clave": "password"})


def informe_adaptador(inv: dict, raiz: Path, marco: str) -> list:
    """Lo que el borrador del adaptador sabe y lo que no (para la persona)."""
    codigo = Codigo(raiz, inv.get("configuracion") or {})
    v = clasificar_variables(codigo.lecturas_entorno())
    _, notas, redirigida = lineas_entorno(v, marco)
    redirigen = [x["nombre"] for x in v["bd_url"] + v["bd_fichero"]]
    if redirigen:
        base = "redirigida a carpeta por " + ", ".join(redirigen)
    else:
        base = "DATABASES de los ajustes de prueba" if marco == "django" else \
            "NO SÉ REDIRIGIRLA: preparar() se para (COMPLETAR)"
    out = [f"base: {base}"]
    if v["secreto"]:
        out.append("clave secreta: " + ", ".join(x["nombre"] for x in v["secreto"]))
    if v["hosts"]:
        out.append("hosts: " + ", ".join(x["nombre"] for x in v["hosts"]))
    if v["otras_obligatorias"]:
        out.append("COMPLETAR, obligatorias sin reconocer: " + ", ".join(x["nombre"] for x in v["otras_obligatorias"]))
    if marco != "django":
        out.append(f"usuario: {codigo.usuario or 'COMPLETAR'}; clave: {como_guardar_clave(codigo)[1]}")
    out += notas
    if not redirigida:
        out.append("sin base redirigida, comprobar_adaptador_seguridad.py dará código 4 hasta que la redirijas")
    return out


# ----------------------------------------------------------------------------------------------------------------
# Autoprueba: cada principio con un caso que pasa, uno que falla (lo que NO debe salir) y uno que rompe la parte
# nueva. Formas propias (un foro, una tesorería, equipos con integrantes, un taller), distintas de las del banco.
# ----------------------------------------------------------------------------------------------------------------
MODELOS_PRUEBA = '''
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
class Base(DeclarativeBase):
    pass
class Cuenta(Base):
    __tablename__ = "cuentas"
    id: Mapped[int] = mapped_column(primary_key=True)
    alias: Mapped[str] = mapped_column(String(40))
    contrasena_cifrada: Mapped[str] = mapped_column(String(200))
    nivel: Mapped[str] = mapped_column(String(20), default="socio")
    es_administrador: Mapped[bool] = mapped_column(default=False)
class Hilo(Base):
    __tablename__ = "hilos"
    id: Mapped[int] = mapped_column(primary_key=True)
    autor_id: Mapped[int] = mapped_column(ForeignKey("cuentas.id"))
class Comentario(Base):
    __tablename__ = "comentarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    hilo_id: Mapped[int] = mapped_column(ForeignKey("hilos.id"))
class Equipo(Base):
    __tablename__ = "equipos"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(40))
class Integrante(Base):
    __tablename__ = "integrantes"
    equipo_id: Mapped[int] = mapped_column(ForeignKey("equipos.id"), primary_key=True)
    cuenta_id: Mapped[int] = mapped_column(ForeignKey("cuentas.id"), primary_key=True)
class Tablero(Base):
    __tablename__ = "tableros"
    id: Mapped[int] = mapped_column(primary_key=True)
    equipo_id: Mapped[int] = mapped_column(ForeignKey("equipos.id"))
class Etiqueta(Base):
    __tablename__ = "etiquetas"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(40))
'''

VISTAS_PRUEBA = '''
from flask import request
from .modelos import Comentario, Equipo, Etiqueta, Hilo, Tablero
def bd():
    return None
def _hilo_de(hid):
    return bd().get(Hilo, hid)
def ver_hilo(hid):
    return str(_hilo_de(hid))
def ver_comentario(cid):
    return str(bd().get(Comentario, cid))
def ver_tablero(tid):
    return str(bd().get(Tablero, tid))
def ver_equipo(equipo_id):
    return str(bd().get(Equipo, equipo_id))
def ver_etiqueta(etiqueta_id):
    return str(bd().get(Etiqueta, etiqueta_id))
def ver_mixto(x):
    return str(bd().get(Hilo, x)) + str(bd().get(Tablero, x))
def entrar():
    return request.form.get("alias", "") + request.form["contrasena"]
'''


def _inventario_prueba() -> dict:
    lineas = {}
    for i, linea in enumerate(VISTAS_PRUEBA.splitlines(), 1):
        m = re.match(r"def (\w+)\(", linea)
        if m:
            lineas[m.group(1)] = i

    def r(metodo, ruta, res, prot=None, vista=None, args=None, parece=None):
        return {"metodo": metodo, "ruta": ruta, "proteccion_resumen": res, "proteccion": prot or [],
                "parametros": re.findall(r"\{([^{}]+)\}", ruta), "tipo": "vista", "proteccion_argumentos": args or [],
                "proteccion_parece": parece, "fichero": "almacen/vistas.py" if vista else None,
                "linea": lineas.get(vista), "vista": f"almacen.vistas:{vista}" if vista else None}
    login = [{"tipo": "login", "nombre": "login_required", "origen": "flask_login"}]
    tes = [{"tipo": "desconocido", "nombre": "solo_para", "argumentos": ["tesoreria"], "lee": ["nivel"]}] + login
    staff = [{"tipo": "staff", "nombre": "user_passes_test", "lee": ["is_staff"], "origen": "django.contrib.auth"}]
    return {"marco": "flask", "configuracion": {"MAX_CONTENT_LENGTH": 5242880, "TRUSTED_HOSTS": ["almacen.example.test"],
                                                "SESSION_COOKIE_SECURE": True},
            "rutas": [r("GET", "/", "ninguna"), r("POST", "/entrar", "ninguna", vista="entrar"),
                      r("POST", "/salir", "login", login),
                      r("GET", "/foro/{hid}", "login", login, "ver_hilo"),
                      r("GET", "/respuestas/{cid}", "login", login, "ver_comentario"),
                      r("GET", "/paneles/{tid}", "desconocida", [{"tipo": "desconocido", "nombre": "exige_integrante"}]
                        + login, "ver_tablero"),
                      r("GET", "/grupos/{equipo_id}", "login", login, "ver_equipo"),
                      r("GET", "/etiquetas/{etiqueta_id}", "ninguna", [], "ver_etiqueta"),
                      r("GET", "/mezcla/{x}", "login", login, "ver_mixto"),
                      r("GET", "/tesoreria/balance", "rol", tes, args=["tesoreria"]),
                      r("GET", "/tesoreria/descargar", "login", login),
                      r("GET", "/tesoreria/cierre", "ninguna"),
                      r("GET", "/moderacion/a", "staff", staff), r("GET", "/moderacion/b", "staff", staff),
                      r("GET", "/moderacion/c", "staff", staff),
                      r("GET", "/publico-api/estado", "publica_declarada",
                        [{"tipo": "publica_declarada", "nombre": "AllowAny"}])]}


TALLER_INIT = '''
import os
from flask import Flask, abort, request
from flask_login import LoginManager, current_user, login_required, login_user
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from werkzeug.security import check_password_hash
from .modelos import Base, Ficha, Socio

def _exigir(nombre):
    valor = os.environ.get(nombre)
    if not valor:
        raise RuntimeError("falta " + nombre)
    return valor

def montar():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = _exigir("TALLER_CLAVE_SECRETA")
    motor = create_engine(os.environ.get("TALLER_ALMACEN_URL", "sqlite:///taller_local.db"))
    Base.metadata.create_all(motor)
    gestor = LoginManager(app)

    @gestor.user_loader
    def cargar(i):
        with Session(motor) as s:
            u = s.get(Socio, int(i))
            if u is not None:
                s.expunge(u)
            return u

    @app.get("/")
    def portada():
        return "taller"

    @app.post("/entrar")
    def entrar():
        with Session(motor) as s:
            u = s.query(Socio).filter_by(apodo=request.form.get("apodo", "")).first()
            if u is None or not check_password_hash(u.contrasena_hash, request.form.get("contrasena", "")):
                return "no", 401
            s.expunge(u)
        login_user(u)
        return "dentro"

    @app.get("/fichas/<int:ficha_id>")
    @login_required
    def ver_ficha(ficha_id):
        with Session(motor) as s:
            f = s.get(Ficha, ficha_id)
            if f is None or f.socio_id != current_user.id:
                abort(404)
            return f.titulo
    return app
'''

TALLER_MODELOS = '''
from flask_login import UserMixin
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
class Base(DeclarativeBase):
    pass
class Socio(UserMixin, Base):
    __tablename__ = "socios"
    id: Mapped[int] = mapped_column(primary_key=True)
    apodo: Mapped[str] = mapped_column(String(40), unique=True)
    contrasena_hash: Mapped[str] = mapped_column(String(200))
class Ficha(Base):
    __tablename__ = "fichas"
    id: Mapped[int] = mapped_column(primary_key=True)
    socio_id: Mapped[int] = mapped_column(ForeignKey("socios.id"))
    titulo: Mapped[str] = mapped_column(String(80))
'''

RED_MAIN = '''
import os
from fastapi import FastAPI
from sqlalchemy import create_engine
from .modelos import Base

def fabricar_api():
    motor = create_engine(os.getenv("RED_DATOS_DSN", "sqlite:///red_local.db"))
    Base.metadata.create_all(motor)
    app = FastAPI()

    @app.get("/nodos")
    def nodos():
        return []
    return app
'''

PIEZAS_MAIN = '''
import os
raise SystemExit("el proyecto se importó: preparar() tenía que pararse antes")
SERVIDOR = os.getenv("POSTGRES_SERVER")
USUARIO_BD = os.getenv("POSTGRES_USER")
app = None
'''


class _SinPuntaAPunta(Exception):
    """Falta lo que necesita el caso de punta a punta: se corta ahí (el caso ya salió «mal» diciendo qué falta)."""


def autoprueba() -> int:
    import shutil
    import subprocess
    bien, mal, sin_medir = [], [], []
    aqui = Path(__file__).resolve().parent

    def comprobar(nombre, cond, detalle=""):
        (bien if cond else mal).append(nombre)
        print(f"  {'✓' if cond else '✗'} {nombre}" + ("" if cond else f": {str(detalle)[:700]}"), flush=True)

    def rutas_de(e):
        return {(x["metodo"], x["ruta"]) for x in e}

    def pregunta_de(ficha, ruta):
        return next((p for p in ficha["preguntas"] if any(x["ruta"] == ruta for x in p.get("rutas") or [])), None)

    tmp = Path(tempfile.mkdtemp(prefix="autoprueba_ficha_"))
    try:
        raiz = tmp / "proy"
        (raiz / "almacen").mkdir(parents=True)
        (raiz / "almacen" / "__init__.py").write_text("", encoding="utf-8")
        (raiz / "almacen" / "modelos.py").write_text(MODELOS_PRUEBA, encoding="utf-8")
        (raiz / "almacen" / "vistas.py").write_text(VISTAS_PRUEBA, encoding="utf-8")
        inv = _inventario_prueba()
        ficha, huecos = redactar(inv, raiz)
        esperado = {(e["metodo"], e["ruta"]): e for e in ficha["acceso_esperado"]}

        # 1. permiso copiado del código: solo sesión → sin expectativa, con pregunta
        p = pregunta_de(ficha, "/foro/{hid}")
        comprobar("solo sesión: sin expectativa y con pregunta («hoy entra cualquier usuario con cuenta»)",
                  not any(e["ruta"] in ("/foro/{hid}", "/foro/*") for e in ficha["acceso_esperado"]) and p and
                  "cualquier usuario con cuenta" in p["hoy"] and p["propuesta"] == {"roles": ficha["roles"][1:]} and
                  p["respuesta"] is None, (ficha["acceso_esperado"], p))
        p = pregunta_de(ficha, "/publico-api/estado")
        comprobar("declarada pública (AllowAny): NO va a rutas_publicas; pregunta con propuesta «publica»",
                  ("GET", "/publico-api/estado") not in rutas_de(ficha["rutas_publicas"]) and p and
                  p["propuesta"] == {"publica": True}, (ficha["rutas_publicas"], p))
        comprobar("lo que restringe y se ve claro (staff de la biblioteca): expectativa con «origen»",
                  any(e["ruta"] == "/moderacion/*" and e["roles"] == ["staff", "admin"] and e.get("origen", "")
                      .startswith("código") for e in ficha["acceso_esperado"]), ficha["acceso_esperado"])
        comprobar("ninguna expectativa sale de algo que solo pide sesión, nada o algo propio (falla si aparece)",
                  all(e.get("origen", "").startswith("código") for e in ficha["acceso_esperado"]) and not any(
                      e["ruta"].startswith(("/tesoreria", "/paneles", "/grupos", "/etiquetas")) for e in
                      ficha["acceso_esperado"]), ficha["acceso_esperado"])
        p1 = ficha["preguntas"][0]
        comprobar("la primera pregunta: las rutas más flojas que sus hermanas, con la propuesta de las hermanas",
                  p1["prioridad"] == 1 and {x["ruta"] for x in p1["rutas"]} <= {"/tesoreria/descargar",
                                                                                "/tesoreria/cierre"}
                  and "OJO" in p1["hoy"] and p1["propuesta"] == {"roles": ["tesoreria"]}, p1)
        comprobar("las preguntas van ordenadas por prioridad y con id P01…",
                  [q["prioridad"] for q in ficha["preguntas"]] == sorted(q["prioridad"] for q in ficha["preguntas"])
                  and ficha["preguntas"][0]["id"] == "P01", [(q["id"], q["prioridad"]) for q in ficha["preguntas"]])
        comprobar("una comprobación propia con argumento: pregunta con el argumento como propuesta",
                  (pregunta_de(ficha, "/tesoreria/balance") or {}).get("propuesta") == {"roles": ["tesoreria"]},
                  pregunta_de(ficha, "/tesoreria/balance"))
        # 2. límites y producción: null, con lo de hoy como dato
        comprobar("límites y producción a null aunque la configuración los traiga",
                  ficha["limites"] == {"cuerpo_max_bytes": None, "intentos_acceso": None} and
                  set(ficha["produccion"].values()) == {None}, (ficha["limites"], ficha["produccion"]))
        lim = next(q for q in ficha["preguntas"] if q["tema"] == "limites")
        comprobar("el valor de hoy (5242880, almacen.example.test) en la nota y en la pregunta, como dato",
                  lim["hoy"].get("cuerpo_max_bytes") == 5242880 and "5242880" in json.dumps(ficha["notas"]) and
                  "almacen.example.test" in json.dumps(ficha["preguntas"]), lim)
        # roles
        comprobar("roles: el valor por defecto del campo de rol, el argumento de la comprobación, staff y admin",
                  ficha["roles"] == ["anonimo", "socio", "tesoreria", "staff", "admin"], ficha["roles"])
        # 6. recursos con dueño: por la vista, anidados y por miembros
        rec = {x["nombre"]: x for x in ficha["recursos_con_dueno"]}
        comprobar("recurso por lo que carga la vista (un ayudante), aunque la ruta no nombre el modelo",
                  "hilo" in rec and rutas_de(rec["hilo"]["rutas"]) == {("GET", "/foro/{hid}")}, rec.keys())
        comprobar("recurso anidado (Comentario → Hilo → la cuenta) y por miembros (Equipo, Tablero → Equipo)",
                  {"comentario", "equipo", "tablero"} <= set(rec) and rec["tablero"]["cadena"][-1].get("union") ==
                  "Integrante", {k: v.get("dueno") for k, v in rec.items()})
        comprobar("un modelo sin dueño no es recurso con dueño (va a recursos_sin_dueno)",
                  "etiqueta" not in rec and any(x["nombre"] == "etiqueta" for x in ficha["recursos_sin_dueno"]),
                  ficha["recursos_sin_dueno"])
        comprobar("una vista que carga dos modelos con dueño: pregunta, no recurso", pregunta_de(ficha, "/mezcla/{x}")
                  is not None and not any(("GET", "/mezcla/{x}") in rutas_de(x["rutas"]) for x in rec.values()),
                  pregunta_de(ficha, "/mezcla/{x}"))
        comprobar("el acceso con los campos que lee su vista (alias, contrasena)",
                  ficha["acceso"] == {"metodo": "POST", "ruta": "/entrar", "formato": "form",
                                      "campos": {"usuario": "alias", "clave": "contrasena"}}, ficha["acceso"])
        comprobar("salir excluida y no pública", any(e["ruta"] == "/salir" for e in ficha["rutas_excluidas"]) and
                  ("POST", "/salir") not in rutas_de(ficha["rutas_publicas"]), ficha["rutas_excluidas"])
        # contrato 8 y preguntas pendientes
        sys.path.insert(0, str(aqui))
        import marcha_comun as mc
        f = tmp / "proyecto.json"
        mc.escribir_json(f, ficha)
        try:
            leida = mc.leer_ficha(f)
            comprobar("el borrador cumple el contrato 8 y sus preguntas están pendientes",
                      leida["confirmada"] is False and len(mc.preguntas_pendientes(leida)) == len(ficha["preguntas"]))
        except mc.ErrorFicha as e:
            comprobar("el borrador cumple el contrato 8 y sus preguntas están pendientes", False, e)
        # --aplicar
        contestada = json.loads(json.dumps(ficha))
        for q in contestada["preguntas"]:
            if any(x["ruta"] == "/foro/{hid}" for x in q.get("rutas") or []):
                q["respuesta"] = "si"
            elif q["prioridad"] == 1:
                q["respuesta"] = ["tesoreria", "admin"]
            elif q["tema"] == "limites":
                q["respuesta"] = {"cuerpo_max_bytes": 262144, "intentos_acceso": 8}
            elif q["tema"] == "produccion":
                q["respuesta"] = {"esquema": "https", "hosts": ["almacen.example.test"]}
            elif any(x["ruta"] == "/publico-api/estado" for x in q.get("rutas") or []):
                q["respuesta"] = ["jefe_inventado"]
            elif any(x["ruta"] == "/grupos/{equipo_id}" for x in q.get("rutas") or []):
                q["respuesta"] = ["admin"]
            else:
                q["respuesta"] = "no_se"
        hecha, aplicadas, errores = aplicar(contestada)
        esp = {(e["metodo"], e["ruta"]): e["roles"] for e in hecha["acceso_esperado"]}
        comprobar("--aplicar: «si» pone la propuesta, una lista pone esos roles, los objetos rellenan límites y "
                  "producción", esp.get(("GET", "/foro/{hid}")) == hecha["roles"][1:] and
                  esp.get(("GET", "/tesoreria/cierre")) == ["tesoreria", "admin"] and
                  hecha["limites"] == {"cuerpo_max_bytes": 262144, "intentos_acceso": 8} and
                  hecha["produccion"]["esquema"] == "https", (esp, hecha["limites"]))
        comprobar("--aplicar: un recurso cuyas rutas quedan solo para admin pasa a sin dueño (sin IDOR); los demás siguen",
                  "equipo" not in {x["nombre"] for x in hecha["recursos_con_dueno"]} and
                  "equipo" in {x["nombre"] for x in hecha["recursos_sin_dueno"]} and
                  "hilo" in {x["nombre"] for x in hecha["recursos_con_dueno"]}, aplicadas)
        comprobar("--aplicar: un rol que no existe es un error y la pregunta vuelve a quedar PENDIENTE (respuesta null)",
                  any("jefe_inventado" in e for e in errores) and pregunta_de(hecha, "/publico-api/estado")
                  .get("respuesta") is None and not pregunta_de(hecha, "/publico-api/estado").get("aplicada"), errores)
        sin_prop = next(q for q in hecha["preguntas"] if q["tema"] == "acceso_anonimo" and not q.get("propuesta"))
        sin_prop["respuesta"] = "si"
        sin_prop.pop("aplicada", None)
        hecha2, _, errores2 = aplicar(hecha)
        comprobar("--aplicar: «si» en una pregunta sin propuesta se rechaza y la deja pendiente (en_marcha la ve)",
                  sin_prop["respuesta"] is None and sin_prop.get("rechazada", {}).get("respuesta") == "si" and
                  any(sin_prop["id"] in e for e in errores2) and sin_prop in mc.preguntas_pendientes(hecha2),
                  (sin_prop, errores2))
        bien_hecha = pregunta_de(hecha2, "/foro/{hid}")
        comprobar("una respuesta válida y aplicada no está pendiente (no se bloquea lo que está bien)",
                  bien_hecha not in mc.preguntas_pendientes(hecha2), bien_hecha)
        global _rechazar
        guardada = _rechazar
        try:
            _rechazar = lambda p, motivo: None  # noqa: E731
            otra = json.loads(json.dumps(hecha2))
            q = next(x for x in otra["preguntas"] if x["id"] == sin_prop["id"])
            q["respuesta"] = "si"
            q.pop("aplicada", None)
            aplicar(otra)
            comprobar("rompe: sin dejarla pendiente, el «si» rechazado se queda puesto (parecería contestada)",
                      q["respuesta"] == "si")
        finally:
            _rechazar = guardada
        # rompe las partes nuevas
        global expectativa_clara, esperados_produccion
        guardada = expectativa_clara
        try:
            expectativa_clara = lambda fila, roles: roles[1:] if fila["proteccion_resumen"] == "login" else None  # noqa: E731
            f2, _ = redactar(inv, raiz)
            comprobar("rompe: copiando «login → todos con cuenta» como esperado, la ruta de solo sesión gana una "
                      "expectativa (lo ve el caso)", any(e["ruta"] == "/foro/{hid}" for e in f2["acceso_esperado"]))
        finally:
            expectativa_clara = guardada
        guardada = esperados_produccion
        try:
            esperados_produccion = lambda cfg: ({"esquema": None, "detras_de_proxy": None, "hosts": cfg.get(  # noqa: E731
                "TRUSTED_HOSTS"), "origenes_cors": None}, {"cuerpo_max_bytes": cfg.get("MAX_CONTENT_LENGTH"),
                                                           "intentos_acceso": None})
            f2, _ = redactar(inv, raiz)
            comprobar("rompe: copiando el límite de la configuración, el límite deja de ser null (lo ve el caso)",
                      f2["limites"]["cuerpo_max_bytes"] == 5242880)
        finally:
            esperados_produccion = guardada
        guardada = Codigo._duenos
        try:
            def solo_directos(self):
                return {k: v for k, v in guardada(self).items() if v[0]["tipo"] == "directo"}
            Codigo._duenos = solo_directos
            f2, _ = redactar(inv, raiz)
            comprobar("rompe: sin anidados ni miembros, faltan comentario, tablero y equipo (lo ve el caso)",
                      not {"comentario", "tablero", "equipo"} & {x["nombre"] for x in f2["recursos_con_dueno"]})
        finally:
            Codigo._duenos = guardada
        g = agrupar([{"metodo": "PATCH", "ruta": "/u/{id}", "roles": ["admin"]},
                     {"metodo": "DELETE", "ruta": "/u/{id}", "roles": ["admin"]}], {"/u/{id}": {"GET", "PATCH", "DELETE"}})
        comprobar("agrupar no pone «*» si la ruta tiene otro método sin esa expectativa",
                  not any(x["metodo"] == "*" for x in g) and len(g) == 2, g)

        # escribir: no pisa una ficha que existe
        salida = tmp / "seg"
        salida.mkdir()
        rutas = tmp / "rutas.json"
        rutas.write_text(json.dumps(inv), encoding="utf-8")
        c1 = main(["--rutas", str(rutas), "--raiz", str(raiz), "--salida", str(salida)])
        c2 = main(["--rutas", str(rutas), "--raiz", str(raiz), "--salida", str(salida)])
        comprobar("escribe la ficha y el adaptador (código 3: con preguntas) y no pisa la ficha (2)",
                  c1 == 3 and c2 == 2 and (salida / "proyecto.json").exists() and
                  (salida / "adaptador_seguridad.py").exists(), (c1, c2))
        c3 = main(["--rutas", str(rutas), "--raiz", str(raiz), "--salida", str(salida), "--forzar"])
        comprobar("con --forzar reescribe la ficha pero el adaptador va a .borrador.py", c3 == 3 and
                  (salida / "adaptador_seguridad.borrador.py").exists(), c3)
        # --salida dentro de la copia: 2 y no escribe nada en ella (ni la ficha ni el adaptador)
        antes = sorted(x.relative_to(raiz).as_posix() for x in raiz.rglob("*"))
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            c4 = main(["--rutas", str(rutas), "--raiz", str(raiz), "--salida", str(raiz / "seguridad")])
        despues = sorted(x.relative_to(raiz).as_posix() for x in raiz.rglob("*"))
        comprobar("--salida dentro de la copia: código 2, propone dónde escribir y no escribe nada en la copia",
                  c4 == 2 and antes == despues and "<trabajo>/seguridad" in err.getvalue() and "_trabajo" in
                  err.getvalue(), (c4, set(despues) - set(antes), err.getvalue()[-300:]))
        SIN.add("salida")
        try:
            c5 = main(["--rutas", str(rutas), "--raiz", str(raiz), "--salida", str(raiz / "seguridad")])
            comprobar("rompe: sin el rechazo, el borrador escribe la ficha y el adaptador dentro de la copia",
                      c5 == 3 and (raiz / "seguridad" / "proyecto.json").exists())
        finally:
            SIN.discard("salida")
        # 4 y 5. el adaptador de partida, de punta a punta con un proyecto Flask de verdad (subprocesos); necesita
        # Flask-Login y SQLAlchemy junto a este Python: sin ellos, el caso falla diciéndolo (nunca se da por bueno)
        import importlib.util
        faltan = [m for m in ("flask", "flask_login", "sqlalchemy", "fastapi") if importlib.util.find_spec(m) is None]
        if faltan:
            sin_medir.append("de punta a punta")
            print(f"  · de punta a punta (taller Flask, FastAPI, base por piezas, Django): SIN MEDIR (faltan {faltan} "
                  "junto a este Python)", flush=True)
            raise _SinPuntaAPunta
        taller = tmp / "taller_copia"
        (taller / "taller").mkdir(parents=True)
        (taller / "taller" / "__init__.py").write_text(TALLER_INIT, encoding="utf-8")
        (taller / "taller" / "modelos.py").write_text(TALLER_MODELOS, encoding="utf-8")
        trabajo = tmp / "trabajo_taller"
        (trabajo / "seguridad").mkdir(parents=True)
        entorno = trabajo / "entorno.sh"
        entorno.write_text("TALLER_CLAVE_SECRETA=inventada-para-el-inventario\nTALLER_ALMACEN_URL=sqlite:///"
                           + (trabajo / "inv.db").as_posix() + "\n", encoding="utf-8")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        env.pop("SEGURIDAD_RAIZ", None)
        r = subprocess.run([sys.executable, str(aqui / "inventario_rutas.py"), "--marco", "flask", "--app",
                            "taller:montar", "--raiz", str(taller), "--entorno", str(entorno), "--salida",
                            str(trabajo / "seguridad" / "rutas.json")], cwd=str(taller), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=180, env=env)
        comprobar("inventario del taller (código 0: con --entorno no escribe en la copia)", r.returncode == 0,
                  r.stdout[-800:] + r.stderr[-800:])
        c = main(["--rutas", str(trabajo / "seguridad" / "rutas.json"), "--raiz", str(taller), "--salida",
                  str(trabajo / "seguridad")])
        texto = (trabajo / "seguridad" / "adaptador_seguridad.py").read_text(encoding="utf-8")
        comprobar("el adaptador redirige la variable que el proyecto LEE (TALLER_ALMACEN_URL) y la clave obligatoria",
                  c == 3 and "os.environ['TALLER_ALMACEN_URL']" in texto and "os.environ['TALLER_CLAVE_SECRETA']" in texto
                  and "DATABASE_URL" not in texto, texto[:1500])
        comprobar("crear_usuario y crear_recurso escritos (sin NotImplementedError en ellos); la fábrica se llama",
                  "raise NotImplementedError(\"COMPLETAR: crear_usuario" not in texto and "generate_password_hash" in texto
                  and "inspect.isfunction(obj)" in texto and '"ficha"' in texto, texto[-2500:])

        def comprobar_adaptador(carpeta_seg, nombre):
            antes = sorted(p.name for p in taller.iterdir())
            r = subprocess.run([sys.executable, str(aqui / "comprobar_adaptador_seguridad.py"), "--seguridad",
                                str(carpeta_seg), "--raiz", str(taller), "--carpeta", str(tmp / f"tmp_{nombre}")],
                               cwd=str(taller), capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=240, env=env)
            despues = sorted(p.name for p in taller.iterdir())
            return r.returncode, r.stdout + r.stderr, antes, despues
        cod, salida_txt, antes, despues = comprobar_adaptador(trabajo / "seguridad", "bien")
        comprobar("de punta a punta: comprobar_adaptador_seguridad da 0 o 3 con el adaptador de partida, sin escribir "
                  "en la copia", cod in (0, 3) and "PROBLEMA" not in salida_txt and antes == despues,
                  salida_txt[-2500:])
        r = subprocess.run([sys.executable, "-c", "import importlib.util,sys;s=importlib.util.spec_from_file_location("
                            "'a',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);print(m.RAIZ)",
                            str(trabajo / "seguridad" / "adaptador_seguridad.py")], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60, env=env)
        comprobar("RAIZ relativa a la ficha (sin SEGURIDAD_RAIZ y con la ficha fuera de la copia)",
                  Path(r.stdout.strip()) == taller.resolve(), r.stdout + r.stderr)
        # rompe: con la variable de siempre (DATABASE_URL) en vez de la que lee el proyecto
        global lineas_entorno
        guardada = lineas_entorno
        try:
            def de_siempre(variables, marco):
                cuerpo, notas, _ = guardada(variables, marco)
                cuerpo = "\n".join(x for x in cuerpo.splitlines() if "TALLER_ALMACEN_URL" not in x)
                return (cuerpo + '\n    os.environ["DATABASE_URL"] = "sqlite:///" + (Path(carpeta) / "s.db").as_posix()',
                        notas, True)
            lineas_entorno = de_siempre
            rompe = tmp / "trabajo_rompe" / "seguridad"
            rompe.mkdir(parents=True)
            shutil.copy(trabajo / "seguridad" / "proyecto.json", rompe / "proyecto.json")
            inv_t = json.loads((trabajo / "seguridad" / "rutas.json").read_text(encoding="utf-8"))
            (rompe / "adaptador_seguridad.py").write_text(
                adaptador(json.loads((rompe / "proyecto.json").read_text(encoding="utf-8")), inv_t, taller, None, None,
                          rompe), encoding="utf-8")
        finally:
            lineas_entorno = guardada
        cod, salida_txt, antes, despues = comprobar_adaptador(rompe, "rompe")
        comprobar("rompe: con DATABASE_URL la aplicación crea su base en la copia y comprobar_adaptador_seguridad da 1",
                  cod == 1 and "taller_local.db" in salida_txt and "taller_local.db" in despues, salida_txt[-1500:])
        (taller / "taller_local.db").unlink(missing_ok=True)

        # FastAPI: la fábrica se llama (antes salían 0 rutas)
        red = tmp / "red_copia"
        (red / "red").mkdir(parents=True)
        (red / "red" / "__init__.py").write_text("", encoding="utf-8")
        (red / "red" / "main.py").write_text(RED_MAIN, encoding="utf-8")
        (red / "red" / "modelos.py").write_text(TALLER_MODELOS.replace("from flask_login import UserMixin\n", "")
                                                .replace("UserMixin, ", ""), encoding="utf-8")
        f_red = {"framework": "fastapi", "roles": ["anonimo", "usuario"], "acceso": None, "recursos_con_dueno": []}
        t_red = adaptador(f_red, {"carga": {"app": "red.main:fabricar_api"}}, red, None, None, tmp / "seg_red")
        (tmp / "seg_red").mkdir()
        (tmp / "seg_red" / "adaptador_seguridad.py").write_text(t_red, encoding="utf-8")
        prueba = ("import importlib.util,sys;s=importlib.util.spec_from_file_location('a',sys.argv[1]);"
                  "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);m.preparar(sys.argv[2]);"
                  "a=m.aplicacion();print(type(a).__name__, len([r for r in a.routes if getattr(r,'path','')=='/nodos']))")
        r = subprocess.run([sys.executable, "-c", prueba, str(tmp / "seg_red" / "adaptador_seguridad.py"),
                            str(tmp / "tmp_red")], cwd=str(red), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120, env=env)
        comprobar("FastAPI: aplicacion() llama a la fábrica (FastAPI con la ruta /nodos) y la base va a la carpeta",
                  r.stdout.strip() == "FastAPI 1" and not (red / "red_local.db").exists() and
                  "RED_DATOS_DSN" in t_red, r.stdout + r.stderr[-800:])
        # la base por piezas: preparar() se para ANTES de importar el proyecto
        piezas = tmp / "piezas_copia"
        (piezas / "piezas").mkdir(parents=True)
        (piezas / "piezas" / "__init__.py").write_text("", encoding="utf-8")
        (piezas / "piezas" / "main.py").write_text(PIEZAS_MAIN, encoding="utf-8")
        t_p = adaptador({"framework": "fastapi", "roles": ["anonimo", "usuario"]}, {"carga": {"app": "piezas.main:app"}},
                        piezas, None, None, tmp / "seg_piezas")
        (tmp / "seg_piezas").mkdir()
        (tmp / "seg_piezas" / "adaptador_seguridad.py").write_text(t_p, encoding="utf-8")
        r = subprocess.run([sys.executable, "-c", prueba, str(tmp / "seg_piezas" / "adaptador_seguridad.py"),
                            str(tmp / "tmp_piezas")], cwd=str(piezas), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120, env=env)
        comprobar("base por piezas (POSTGRES_*): preparar() se para con COMPLETAR antes de importar el proyecto",
                  "NotImplementedError" in r.stderr and "COMPLETAR: no sé redirigir la base" in r.stderr and
                  "se importó" not in r.stderr, r.stderr[-800:])
        # Django: compila, con grupos para los roles que nombra el código
        f_dj = dict(ficha, framework="django", roles=["anonimo", "socio", "tesoreria", "admin"])
        t_dj = adaptador(f_dj, {"carga": {"ajustes": "proy.settings"}}, raiz, None, None, tmp)
        comprobar("adaptador Django: compila, seis funciones, ajustes de prueba con la base en carpeta y grupos",
                  _compila(t_dj) and all(f"def {n}(" in t_dj for n in mc.FUNCIONES_ADAPTADOR) and
                  "for alias in DATABASES" in t_dj and "Group.objects.get_or_create" in t_dj, t_dj[:400])
    except _SinPuntaAPunta:
        pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"autoprueba de ficha_borrador: {len(bien)} bien, {len(mal)} mal"
          + (f", sin medir: {', '.join(sin_medir)}" if sin_medir else ""))
    # lo que no se pudo medir nunca cuenta como bien: código 3
    print("autoprueba de ficha_borrador:", f"FALLA ({len(mal)})" if mal else "SIN MEDIR del todo (código 3)" if sin_medir
          else "BIEN")
    return 4 if mal else 3 if sin_medir else 0


def _compila(texto):
    try:
        compile(texto, "adaptador", "exec")
        return True
    except SyntaxError:
        return False


# ----------------------------------------------------------------------------------------------------------------
#: solo para el caso «rompe» de la autoprueba: FICHA_BORRADOR_SIN=salida apaga el rechazo de --salida en la copia
SIN = {x.strip() for x in os.environ.get("FICHA_BORRADOR_SIN", "").split(",") if x.strip()}


def dentro_de(ruta: Path, raiz: Path) -> bool:
    try:
        Path(ruta).resolve().relative_to(Path(raiz).resolve())
        return True
    except ValueError:
        return False


def imprimir_preguntas(ficha: dict, tope=40) -> None:
    ps = ficha.get("preguntas") or []
    print(f"PREGUNTAS ({len(ps)}, de la más probable de esconder un fallo a la menos; contéstalas una a una en "
          "«respuesta» y pasa `--aplicar`):")
    for p in ps[:tope]:
        rutas = ", ".join(f"{r['metodo']} {r['ruta']}" for r in (p.get("rutas") or [])[:6])
        mas = len(p.get("rutas") or []) - 6
        print(f"  {p['id']} [{p['prioridad']}] {p['tema']}: {rutas}{f' (+{mas})' if mas > 0 else ''}"
              f"{p.get('campo') or ''}")
        print(f"      hoy: {str(p.get('hoy'))[:220]}")
        print(f"      {p['pregunta']} Propuesta: {json.dumps(p.get('propuesta'), ensure_ascii=False)}"
              + (f" · respuesta: {json.dumps(p['respuesta'], ensure_ascii=False)}" if p.get("respuesta") else ""))
    if len(ps) > tope:
        print(f"  … y {len(ps) - tope} más en la ficha")


def main(argv=None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--rutas")
    ap.add_argument("--raiz")
    ap.add_argument("--salida")
    ap.add_argument("--ajustes", help="módulo de ajustes de Django (por defecto, el del inventario)")
    ap.add_argument("--app", help="modulo:objeto de la aplicación (por defecto, el del inventario)")
    ap.add_argument("--forzar", action="store_true")
    ap.add_argument("--aplicar", help="una ficha con preguntas contestadas: pasa las respuestas a la ficha")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if a.aplicar:
        ruta = Path(a.aplicar)
        try:
            ficha = json.loads(ruta.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            print(f"no puedo leer --aplicar: {e}", file=sys.stderr)
            return 2
        ficha, hechas, errores = aplicar(ficha)
        with open(ruta, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(ficha, ensure_ascii=False, indent=1) + "\n")
        pendientes = [p["id"] for p in ficha.get("preguntas") or [] if p.get("respuesta") in (None, "", [])
                      or p.get("aplicada") is not True]
        print(f"aplicadas {len(hechas)}: {', '.join(hechas) or '—'}")
        for e in errores:
            print(f"  RECHAZADA (vuelve a quedar pendiente) {e}")
        print(f"sin contestar {len(pendientes)}: {', '.join(pendientes) or '—'}")
        return 3 if pendientes or errores else 0
    if not (a.rutas and a.raiz and a.salida):
        ap.print_usage()
        print("faltan --rutas, --raiz y --salida", file=sys.stderr)
        return 2
    salida = Path(a.salida)
    raiz = Path(a.raiz).resolve()
    if dentro_de(salida, raiz) and "salida" not in SIN:
        propuesta = raiz.parent / f"{raiz.name}_trabajo" / "seguridad"
        print(f"--salida no puede estar dentro del proyecto ({raiz}): la herramienta no escribe en la copia. Escribe en "
              f"la carpeta de trabajo del preparador, fuera de la copia: --salida <trabajo>/seguridad "
              f"(p. ej. --salida {propuesta})", file=sys.stderr)
        return 2
    try:
        inv = json.loads(Path(a.rutas).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        print(f"no puedo leer --rutas: {e}", file=sys.stderr)
        return 2
    if inv.get("codigo") == 4 or not inv.get("rutas"):
        print("el inventario de rutas no tiene rutas (o falló): no hay nada que redactar", file=sys.stderr)
        return 4
    ficha_p = salida / "proyecto.json"
    if ficha_p.exists() and not a.forzar:
        print(f"{ficha_p} ya existe: no la piso (bórrala o usa --forzar si sabes que es un borrador)", file=sys.stderr)
        return 2
    inv["_ruta"] = str(Path(a.rutas).resolve())
    ficha, huecos = redactar(inv, raiz)
    salida.mkdir(parents=True, exist_ok=True)
    with open(ficha_p, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(ficha, ensure_ascii=False, indent=1) + "\n")
    ad = salida / "adaptador_seguridad.py"
    if ad.exists():
        ad = salida / "adaptador_seguridad.borrador.py"
    with open(ad, "w", encoding="utf-8", newline="\n") as f:
        f.write(adaptador(ficha, inv, raiz, a.ajustes, a.app, salida))
    print(f"borrador de la ficha → {ficha_p} (confirmada: false)")
    print(f"adaptador de partida → {ad} (revisa cada COMPLETAR)")
    print(f"  roles {ficha['roles']} · públicas {len(ficha['rutas_publicas'])} · acceso esperado claro "
          f"{len(ficha['acceso_esperado'])} · recursos con dueño {len(ficha['recursos_con_dueno'])} · preguntas "
          f"{len(ficha['preguntas'])}")
    for linea in informe_adaptador(inv, raiz, ficha["framework"]):
        print(f"  [adaptador] {linea}")
    if inv.get("escrito_en_proyecto"):
        print(f"  OJO: al cargar el inventario la aplicación escribió en el proyecto: {inv['escrito_en_proyecto'][:6]}")
    imprimir_preguntas(ficha)
    if huecos or ficha["preguntas"]:
        print(f"Código 3: {len(ficha['preguntas'])} preguntas sin contestar; valores sin dato (null): {huecos}")
        return 3
    return 0


if __name__ == "__main__":
    try:
        codigo = main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        codigo = 4
    sys.exit(codigo)
