import asyncio
import collections
import hashlib
import random
import uuid
from datetime import date, timedelta


def borde(x):
    limite = 10
    if x < limite:
        return "bajo"
    return "alto"


def lista():
    return [3, 1, 2]


def secuencia():
    return [1, 2]


def verdad():
    return True


def entero():
    return 1


def dicc():
    return {"a": 1, "b": 2}


def falla(x):
    raise ValueError("malo", x)


def interna(x):
    return x * 2


def externa(x):
    return interna(x) + 1


def cuenta(l):
    return len(l)


class Punto:
    __slots__ = ("x", "y")

    def __init__(self, x, y):
        self.x = x
        self.y = y


def punto():
    return Punto(1, 2)


def iterador():
    return zip([1, 2], [3, 4])


def contador():
    return collections.Counter("aab")


class MiDict(dict):
    pass


def midict():
    return MiDict(a=1)


def gen():
    yield 1
    yield 2


class Clase:
    @classmethod
    def cm(cls):
        return "cm"

    @staticmethod
    def sm(x):
        return x + 1


async def asin(x):
    await asyncio.sleep(0)
    return x * 3


def manana():
    return date.today() + timedelta(days=1)


def ident():
    return uuid.uuid4()


def dado():
    return random.randint(1, 6)


def hashear(p):
    sal = "salfija"
    h = hashlib.pbkdf2_hmac("sha256", p.encode(), sal.encode(), 1000).hex()
    return f"pbkdf2_sha256$1000${sal}${h}"


def nunca():
    return 42
