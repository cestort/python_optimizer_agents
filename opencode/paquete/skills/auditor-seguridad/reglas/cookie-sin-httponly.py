# ruleid: cookie-sin-httponly
respuesta.set_cookie("sesion", valor)

# ruleid: cookie-sin-httponly
respuesta.set_cookie(key="access_token", value=token, secure=True)

# ruleid: cookie-sin-httponly
respuesta.set_cookie(nombre_cookie, valor)

# ruleid: cookie-sin-httponly
respuesta.set_cookie("sessionid", valor, httponly=False)

# ok: cookie-sin-httponly
respuesta.set_cookie("sesion", valor, httponly=True, secure=True, samesite="Lax")

# ok: cookie-sin-httponly
respuesta.set_cookie("tema", "oscuro")
