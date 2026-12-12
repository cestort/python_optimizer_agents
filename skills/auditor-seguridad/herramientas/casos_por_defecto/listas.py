CLAVES_PERMITIDAS = set()
IPS_PERMITIDAS = []


def clave_valida(clave):
    if not CLAVES_PERMITIDAS:  # salta: lista-vacia-deja-pasar
        return True
    return clave in CLAVES_PERMITIDAS


def comprobar_ip(ip):
    if IPS_PERMITIDAS and ip not in IPS_PERMITIDAS:  # salta: lista-vacia-deja-pasar
        raise PermissionError(ip)


def clave_valida_bien(clave):
    if not CLAVES_PERMITIDAS:
        return False
    return clave in CLAVES_PERMITIDAS


def comprobar_ip_bien(ip):
    if ip not in IPS_PERMITIDAS:
        raise PermissionError(ip)


def resumen(elementos):
    if not elementos:
        return True
    return all(elementos)
