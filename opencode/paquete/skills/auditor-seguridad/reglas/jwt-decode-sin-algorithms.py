import jwt

# ruleid: jwt-decode-sin-algorithms
datos = jwt.decode(token, CLAVE)

# ruleid: jwt-decode-sin-algorithms
datos = jwt.decode(token, CLAVE, algorithms=["HS256"], options={"verify_signature": False})

# ruleid: jwt-decode-sin-algorithms
datos = jwt.decode(token, CLAVE, algorithms=None)

# ok: jwt-decode-sin-algorithms
datos = jwt.decode(token, CLAVE, algorithms=["HS256"])

# ok: jwt-decode-sin-algorithms
datos = jwt.decode(token, CLAVE, algorithms=[ajustes.ALGORITMO], options={"require": ["exp"]})
