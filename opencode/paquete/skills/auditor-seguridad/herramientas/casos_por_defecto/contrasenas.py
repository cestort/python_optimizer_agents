import hashlib

import bcrypt
from django.contrib.auth.hashers import PBKDF2PasswordHasher, make_password
from passlib.context import CryptContext
from werkzeug.security import generate_password_hash

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # salta: contrasena-con-hash-debil
contexto = CryptContext(schemes=["md5_crypt"])  # salta: contrasena-con-hash-debil
contexto_bien = CryptContext(schemes=["argon2", "bcrypt"])


class HasherRapido(PBKDF2PasswordHasher):
    iterations = 1000  # salta: contrasena-con-hash-debil


class HasherBien(PBKDF2PasswordHasher):
    iterations = 600000


def guardar(contrasena):
    return hashlib.sha256(contrasena.encode()).hexdigest()  # salta: contrasena-con-hash-debil


def guardar2(password, sal):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), sal, 1000)  # salta: contrasena-con-hash-debil


def guardar3(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(4))  # salta: contrasena-con-hash-debil


def guardar4(password):
    return generate_password_hash(password, method="pbkdf2:sha256:1000")  # salta: contrasena-con-hash-debil


def guardar5(password):
    return make_password(password, None, "unsalted_md5")  # salta: contrasena-con-hash-debil


def guardar_bien(password, sal):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), sal, 600000)


def suma_de_control(datos):
    return hashlib.sha256(datos).hexdigest()


def guardar_bien2(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(12))
