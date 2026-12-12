import jwt


def es_admin(usuario):
    # ruleid: control-que-falla-abierto-en-excepcion
    try:
        return usuario.rol == "admin"
    except Exception:
        return True


def token_valido(token, clave):
    # ruleid: control-que-falla-abierto-en-excepcion
    try:
        jwt.decode(token, clave, algorithms=["HS256"])
    except:
        pass
    return True


def check_permission(user, obj):
    # ruleid: control-que-falla-abierto-en-excepcion
    try:
        return obj.owner_id == user.id
    except Exception as error:
        registrar(error)
        return True


def verificar_bien(token, clave):
    # ok: control-que-falla-abierto-en-excepcion
    try:
        jwt.decode(token, clave, algorithms=["HS256"])
        return True
    except Exception:
        return False


def cargar_preferencias(usuario):
    # ok: control-que-falla-abierto-en-excepcion
    try:
        return usuario.preferencias
    except Exception:
        return True
