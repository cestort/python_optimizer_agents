import os, random, secrets, ssl
from os import urandom as urandom_importado


def token_secrets():
    return secrets.token_hex(8)


def token_sysrandom():
    return random.SystemRandom().getrandbits(32)


def token_importado():
    return urandom_importado(4).hex()


def token_ssl():
    return ssl.RAND_bytes(4).hex()


def dos_tokens():
    return [secrets.token_hex(4), secrets.token_hex(4)]
