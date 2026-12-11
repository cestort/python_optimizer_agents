class Trivial:
    def __init__(self):
        self.lineas = []


class ConIf:
    def __init__(self, tope=None):
        if tope is None:
            self.tope = 10
        else:
            self.tope = tope
        self.lineas = []


class ConLlamada:
    def __init__(self, nombre):
        self.nombre = nombre.strip()
