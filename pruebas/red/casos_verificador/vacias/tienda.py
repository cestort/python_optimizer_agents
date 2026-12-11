def precio(p, d):
    if p < 0:
        raise ValueError("negativo")
    return round(p * (100 - d) / 100, 2)
def categoria(e):
    return "menor" if e < 18 else ("adulto" if e < 65 else "mayor")
def normalizar(t):
    l = "".join(c for c in t.upper() if c.isalnum())
    return l[:4] + "-" + l[4:] if len(l) > 4 else l
def servicio(m):
    m.enviar(1)
