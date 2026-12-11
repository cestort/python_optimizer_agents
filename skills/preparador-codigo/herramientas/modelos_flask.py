"""Resumen de los modelos SQLAlchemy de una aplicación Flask, para escribir el sembrado (versión Flask de
modelos_django.py).

Uso, con el Python del entorno del proyecto y las variables de prueba cargadas:
  python modelos_flask.py --carpeta <carpeta de trabajo> [--app <módulo>:<app | fábrica()>] [--cuentas]
                          [--salida modelos.json]
--app sin dar: como rutas_flask.py (servidor:app de la carpeta, FLASK_APP, .flaskenv, wsgi.py, app.py).

Por modelo (de los mappers de SQLAlchemy, así que salen también los de los plugins y los blueprints):
  Modelo [tabla] (herencia: polymorphic_on=type, identidad='standard', hereda de Padre) :: campo*:Tipo->Destino{opciones}
- «*»: obligatorio al crear (NOT NULL, sin valor por defecto ni server_default, y no es una clave autonumérica);
- «->Tabla.columna»: clave ajena; «~relación->Modelo»: relación ORM (lista si es uselist);
- {a,b,c}: valores de un Enum; «único», «índice».
--cuentas: además, cuántas filas tiene cada tabla en la base configurada (para saber qué falta sembrar).
La herencia polimórfica importa al sembrar: en muchas apps hay que crear la subclase (p. ej. AdminUser o
StandardProduct) y no la base, o el «type» queda mal y la pantalla falla.

Códigos de salida: 0 hecho (nunca sale con 1); 2 uso incorrecto o la aplicación no usa Flask-SQLAlchemy; 4 falló.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flask_comun as fc  # noqa: E402


# Códigos de salida (SKILL.md, «Códigos de salida»): 0 todo medido y sin hallazgos · 1 hallazgos o regresiones ·
# 2 uso incorrecto · 3 algo quedó sin medir (manda sobre el 1) · 4 se colgó, falló o el servidor no estaba listo.
def _salir(codigo, mensaje=None):
    if mensaje:
        print(mensaje, file=sys.stderr, flush=True)
    sys.exit(codigo)


def _error_inesperado(tipo, valor, traza):
    """Una traza sin capturar sale con 4 (falló), no con el 1 de Python, que un guion leería como «hay hallazgos». Un
    fichero o un módulo que no existen son de uso o de instalación: 2."""
    import os
    sys.__excepthook__(tipo, valor, traza)
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.flush()
        except Exception:  # noqa: BLE001
            pass
    os._exit(2 if issubclass(tipo, (FileNotFoundError, ModuleNotFoundError)) else 4)


sys.excepthook = _error_inesperado

ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                             epilog=__doc__.split("\n", 2)[2])
ap.add_argument("--app")
ap.add_argument("--carpeta", default=".")
ap.add_argument("--pythonpath", default="")
ap.add_argument("--cuentas", action="store_true")
ap.add_argument("--salida")
a = ap.parse_args()

fc.importar_guardia(a.carpeta)
app, spec = fc.cargar_app(a.app, a.carpeta, [p for p in a.pythonpath.split(";") if p])

import sqlalchemy as sa  # noqa: E402
from sqlalchemy import inspect as sa_inspect  # noqa: E402

db = fc.extension_db(app)
if db is None:
    _salir(2, "La aplicación no usa Flask-SQLAlchemy (app.extensions['sqlalchemy'] no está)")


def mappers():
    modelo = getattr(db, "Model", None)
    registro = getattr(modelo, "registry", None)
    if registro is not None:                                   # SQLAlchemy >= 1.4
        return sorted(registro.mappers, key=lambda m: m.class_.__name__)
    from sqlalchemy.orm import class_mapper                     # más antiguo: el registro de clases declarativas
    clases = getattr(modelo, "_decl_class_registry", {}).values()
    return sorted((class_mapper(c) for c in clases if isinstance(c, type)), key=lambda m: m.class_.__name__)


def obligatorio(col, mapper=None):
    if col.nullable or col.default is not None or col.server_default is not None:
        return False
    if col.primary_key and isinstance(col.type, sa.Integer) and not col.foreign_keys:
        return False                                            # autonumérica
    if col.primary_key and mapper is not None and mapper.inherits is not None and col.foreign_keys:
        return False                    # herencia con tabla aparte: el id lo copia SQLAlchemy de la fila del padre
    return True


salida = []
with app.app_context():
    cuentas = {}
    if a.cuentas:
        try:
            with db.engine.connect() as con:
                for t in sa_inspect(db.engine).get_table_names():
                    cuentas[t] = con.execute(sa.text(f'select count(*) from "{t}"')).scalar()
        except Exception as e:  # noqa: BLE001
            print(f"(sin cuentas: {type(e).__name__}: {e})", flush=True)
    for m in mappers():
        cls = m.class_
        tabla = getattr(m.local_table, "name", "?")
        heredadas = set(m.inherits.columns.keys()) if m.inherits is not None else set()
        partes = []
        for col in m.columns:
            unida = m.inherits is not None and m.local_table is not m.inherits.local_table
            if col.key in heredadas and not (unida and col.primary_key and col.table is m.local_table):
                continue                                         # columna heredada: sale en el padre
            tipo = type(col.type).__name__
            extra = "".join(f"->{fk.target_fullname}" for fk in col.foreign_keys)
            opciones = ""
            enums = getattr(col.type, "enums", None)
            if enums:
                opciones = "{" + ",".join(map(str, list(enums)[:8])) + "}"
            marcas = [x for x, v in (("único", col.unique), ("índice", col.index)) if v]
            partes.append(f"{col.key}{'*' if obligatorio(col, m) else ''}:{tipo}{extra}{opciones}"
                          + (f"[{','.join(marcas)}]" if marcas else ""))
        for rel in m.relationships:
            if m.inherits is not None and rel.parent is not m:
                continue
            partes.append(f"~{rel.key}->{rel.mapper.class_.__name__}{'[]' if rel.uselist else ''}")
        herencia = []
        if m.polymorphic_on is not None:
            herencia.append(f"polymorphic_on={getattr(m.polymorphic_on, 'key', m.polymorphic_on)}")
        if m.polymorphic_identity is not None:
            herencia.append(f"identidad={m.polymorphic_identity!r}")
        if m.inherits is not None:
            herencia.append(f"hereda de {m.inherits.class_.__name__}"
                            + (" (misma tabla)" if m.local_table is m.inherits.local_table else ""))
        fila = {"modelo": cls.__name__, "modulo": cls.__module__, "tabla": tabla, "campos": partes,
                "herencia": herencia, "filas": cuentas.get(tabla)}
        salida.append(fila)
        print(f"{cls.__name__} [{tabla}]" + (f" ({'; '.join(herencia)})" if herencia else "")
              + (f" <{cuentas[tabla]} filas en la tabla>" if tabla in cuentas else "") + " :: " + ", ".join(partes),
              flush=True)

print(f"\n{len(salida)} modelos (aplicación {spec})", flush=True)
if a.salida:
    Path(a.salida).write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")
