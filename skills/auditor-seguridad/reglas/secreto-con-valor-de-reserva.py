import os

# ruleid: secreto-con-valor-de-reserva
SECRET_KEY = os.getenv("SECRET_KEY", "clave-de-desarrollo")

# ruleid: secreto-con-valor-de-reserva
JWT_SECRET = os.environ.get("JWT_SECRET", "cambiar")

# ruleid: secreto-con-valor-de-reserva
DB_PASSWORD = os.getenv("DB_PASSWORD") or "postgres"

# ruleid: secreto-con-valor-de-reserva
token = app.config.get("API_TOKEN", "abc")

# ok: secreto-con-valor-de-reserva
SECRET_KEY_BIEN = os.environ["SECRET_KEY"]

# ok: secreto-con-valor-de-reserva
PAGE_SIZE = os.getenv("PAGE_SIZE", "20")

# ok: secreto-con-valor-de-reserva
VACIO = os.getenv("SECRET_KEY", "")

# ok: secreto-con-valor-de-reserva
SIN_RESERVA = os.getenv("SECRET_KEY")

# ruleid: secreto-con-valor-de-reserva
CLAVE_API = os.getenv("CLAVE_API", "clave-de-pruebas")

# ruleid: secreto-con-valor-de-reserva
CONTRASENA = os.environ.get("CONTRASENA_BD", "postgres")

# ok: secreto-con-valor-de-reserva
URL_TOKEN = os.getenv("TOKEN_URL", "https://auth.ejemplo.invalid/token")

# ok: secreto-con-valor-de-reserva
COMPROBAR_FIRMA = os.getenv("COMPROBAR_FIRMA", "false")
