import os

import jwt

EXIGIR_AUTENTICACION = os.getenv("EXIGIR_AUTENTICACION", "false")  # salta: falla-abierto
COMPROBAR_FIRMA = os.environ.get("COMPROBAR_FIRMA", "0")  # salta: falla-abierto
SIN_VERIFICACION = os.getenv("SIN_VERIFICACION", "true")  # salta: falla-abierto
REQUIRE_LOGIN = os.getenv("REQUIRE_LOGIN", "no")  # salta: falla-abierto
EXIGIR_CSRF = os.getenv("EXIGIR_CSRF", "true")
PAGINAR = os.getenv("PAGINAR", "false")
DESACTIVAR_AUTENTICACION = os.getenv("DESACTIVAR_AUTENTICACION", "false")
DESACTIVAR_CSRF = os.getenv("DESACTIVAR_CSRF", "true")  # salta: falla-abierto
NORMALIZAR_AUTH = os.getenv("NORMALIZAR_AUTH", "true")


def es_admin(usuario):
    try:
        return usuario.rol == "admin"
    except Exception:  # salta: falla-abierto-en-excepcion
        return True


def token_valido(token):
    try:
        jwt.decode(token, os.environ["CLAVE"], algorithms=["HS256"])
    except:  # salta: falla-abierto-en-excepcion
        pass
    return True


def requiere_login(vista):
    def envoltura(*args, **kwargs):
        try:
            comprobar_sesion()
        except BaseException:  # salta: falla-abierto-en-excepcion
            return vista(*args, **kwargs)
        return vista(*args, **kwargs)
    return envoltura


def check_permission(user, obj):
    try:
        return obj.owner_id == user.id
    except (KeyError, Exception):  # salta: falla-abierto-en-excepcion
        return True


def verificar_bien(token):
    try:
        jwt.decode(token, os.environ["CLAVE"], algorithms=["HS256"])
        return True
    except Exception:
        return False


def cargar_preferencias(usuario):
    try:
        return usuario.preferencias
    except Exception:
        return True


def puede_editar(usuario, doc):
    try:
        return doc.autor == usuario
    except AttributeError:
        return True
