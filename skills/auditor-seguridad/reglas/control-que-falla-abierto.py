import os

# ruleid: control-que-falla-abierto
REQUIRE_AUTH = os.getenv("REQUIRE_AUTH", "false") == "true"

# ruleid: control-que-falla-abierto
CSRF_ENABLED = os.environ.get("CSRF_ENABLED", "0") == "1"

# ruleid: control-que-falla-abierto
SKIP_AUTH = os.getenv("SKIP_AUTH", "true").lower() == "true"

# ruleid: control-que-falla-abierto
verificar = config.get("VERIFY_SSL", "no")

# ok: control-que-falla-abierto
REQUIRE_AUTH_BIEN = os.getenv("REQUIRE_AUTH", "true") == "true"

# ok: control-que-falla-abierto
DISABLE_AUTH = os.getenv("DISABLE_AUTH", "false") == "true"

# ok: control-que-falla-abierto
PAGINAR = os.getenv("PAGINATE", "false")

# ruleid: control-que-falla-abierto
EXIGIR = os.getenv("EXIGIR_AUTENTICACION", "false") == "true"

# ruleid: control-que-falla-abierto
FIRMA = os.environ.get("COMPROBAR_FIRMA", "0") == "1"

# ruleid: control-que-falla-abierto
SIN_VERIFICAR = os.getenv("SIN_VERIFICACION", "true") == "true"

# ok: control-que-falla-abierto
EXIGIR_BIEN = os.getenv("EXIGIR_AUTORIZACION", "true") == "true"

# ok: control-que-falla-abierto
DESACTIVAR_AUTENTICACION = os.getenv("DESACTIVAR_AUTENTICACION", "false") == "true"
