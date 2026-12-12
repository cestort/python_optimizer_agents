from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from flask_cors import CORS

app = FastAPI()
# ruleid: cors-comodin-con-credenciales
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"])

# ruleid: cors-comodin-con-credenciales
app.add_middleware(CORSMiddleware, allow_credentials=True, allow_origin_regex=".*")

# ok: cors-comodin-con-credenciales
app.add_middleware(CORSMiddleware, allow_origins=["https://app.ejemplo.invalid"], allow_credentials=True)

# ok: cors-comodin-con-credenciales
app.add_middleware(CORSMiddleware, allow_origins=["*"])

# ruleid: cors-comodin-con-credenciales
CORS(flask_app, supports_credentials=True)

# ruleid: cors-comodin-con-credenciales
CORS(flask_app, origins="*", supports_credentials=True)

# ok: cors-comodin-con-credenciales
CORS(flask_app, origins=["https://app.ejemplo.invalid"], supports_credentials=True)

# ok: cors-comodin-con-credenciales
CORS(flask_app)
