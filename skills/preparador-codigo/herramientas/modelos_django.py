"""Resumen de los modelos del proyecto para escribir el sembrado: por modelo, sus campos; obligatorio marcado con *,
relaciones con ->Modelo y opciones entre llaves.

Se ejecuta dentro del proyecto con su entorno de prueba:
  python manage.py shell -c "exec(open(r'<esta ruta>', encoding='utf-8').read())"
Solo lee los modelos (no hace peticiones ni consultas): no necesita topes de tiempo. --help imprime esta ayuda sin
necesitar Django.

Códigos de salida: 0 hecho (nunca sale con 1); 2 falta un fichero o un módulo; 4 falló. Un error de Django antes de
llegar a la herramienta sale con el código que dé Django.
"""
import sys as _sys

for _f in (_sys.stdout, _sys.stderr):
    try:
        _f.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
if any(_a in ("-h", "--help") for _a in _sys.argv[1:]):
    print(__doc__)
    raise SystemExit(0)
import sys  # noqa: E402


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

from django.apps import apps
from django.db import models

for m in apps.get_models():
    if m._meta.app_label in ("admin", "auth", "contenttypes", "sessions"):
        continue
    partes = []
    for f in m._meta.get_fields():
        if f.auto_created and not f.concrete:
            continue
        if not getattr(f, "concrete", False) and not f.many_to_many:
            continue
        t = type(f).__name__.replace("Field", "")
        extra = ""
        if f.is_relation and f.related_model:
            extra = "->" + f.related_model.__name__
        oblig = ""
        if getattr(f, "concrete", False) and not f.many_to_many:
            if not f.null and not f.blank and f.default is models.NOT_PROVIDED and not getattr(f, "auto_now", False) \
                    and not getattr(f, "auto_now_add", False) and not f.primary_key:
                oblig = "*"
        ch = ""
        if getattr(f, "choices", None):
            ch = "{" + ",".join(str(c[0]) for c in list(f.choices)[:6]) + "}"
        partes.append(f"{f.name}{oblig}:{t}{extra}{ch}")
    print(f"{m._meta.label} [{m._meta.db_table}] :: " + ", ".join(partes))
