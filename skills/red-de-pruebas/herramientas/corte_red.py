"""Corte de red para las pruebas del proyecto: un plugin de pytest que hace fallar, al instante, las conexiones y las
resoluciones de nombres que salen de esta máquina. La idea (una fixture que bloquea socket.connect hacia fuera de
127.0.0.1) es de resume-matcher (Apache-2.0, ver CREDITOS.md); el código es nuestro y es el mismo de
plantilla_adaptador/guardia_red.py (una prueba comprueba que no se separan).

Uso (lo hacen linea_base.py y pruebas_proyecto.py): con esta carpeta en PYTHONPATH,
  python -m pytest -p corte_red ...
El corte se pone AL IMPORTAR el plugin, antes de que pytest cargue conftest.py y el código del proyecto.

QUÉ CORTA (medido en Windows Server 2022 con Python 3.11; cada caso falla en menos de 1 s, ver --autoprueba):
  - TCP: socket.connect y connect_ex (y lo que va por ellos: socket.create_connection, requests, urllib, httpx
    síncrono, smtplib, redis-py, pymysql…) hacia una dirección que no sea de bucle local;
  - UDP: socket.sendto y sendmsg hacia fuera;
  - nombres: getaddrinfo, gethostbyname, gethostbyname_ex, gethostbyaddr y getnameinfo (salvo numérico) de cualquier
    nombre que no sea «localhost» ni una IP de bucle local: no se pregunta al DNS;
  - asyncio: en Windows el bucle Proactor conecta con ConnectEx y NO pasa por socket.connect; se parchean
    IocpProactor.connect y IocpProactor.sendto. En Linux el bucle de selectores llama a socket.connect (cortado).
    Cubre asyncio.open_connection, loop.create_connection, loop.sock_connect, datagramas y httpx.AsyncClient.
DEJA PASAR: 127.0.0.0/8, ::1, «localhost» y los sockets que no son de red (Unix, socketpair).
  - Con CORTE_RED_PUERTOS_LOCALES=5470,9002 (lo pone linea_base.py con los puertos de --desechable), en el bucle local
    SOLO esos puertos, más lo que el propio proceso tiene ABIERTO: un socket TCP que escucha (listen) en esa misma
    dirección (o en 0.0.0.0/:: para 127.0.0.1/::1), o un socket UDP enlazado (bind) para el UDP. Se quita al cerrar el
    socket. Cubre un servidor de pruebas en el mismo proceso (live_server de Django, uvicorn en un hilo) y el
    socketpair de asyncio; un bind UDP al mismo número o un bind en 127.0.0.2 ya no abren el TCP de otro proceso.
    Así, redis-py, httpx o requests hacia un servicio local no declarado (un Redis en el 6379, una API en el 8000) se
    cortan aunque una fixture cambie la URL. La idea es la de --red-puertos-locales de la red de pruebas.
    Este fichero está, idéntico byte a byte, en preparador-codigo, red-de-pruebas y verificador-codigo (cada skill se
    instala como una carpeta aparte); pruebas/verificador/regresion/test_corte_red.py falla si se separan.
  - Sin esa variable, cualquier puerto del bucle local (así va el servidor de prueba con guardia_red).
SEGUNDA CAPA (sys.addaudithook, Python 3.8+; comprobado en 3.11 y 3.14): la primera vez que se pone el corte se
instala un gancho de auditoría que vigila los eventos socket.connect (también connect_ex), socket.sendto,
socket.sendmsg, socket.getaddrinfo, socket.gethostbyname, socket.gethostbyaddr y socket.getnameinfo. Su estado vive
dentro del gancho, sin referencias desde el módulo: el módulo le habla con sys.audit("corte_red.…") y cada orden solo
estrecha la lista de puertos. quitar(), PUERTOS_LOCALES = None, _EXTRA.add(…) o devolver socket.connect_ex a su
original no lo abren: si el proyecto se salta la primera capa, la segunda corta y lo apunta (saltos_de_auditoria()).
Un puerto «propio» solo cuenta si el gancho ve, con los métodos de C, un socket abierto que escucha (TCP) o está
enlazado (UDP) en esa dirección. Las dos capas leen la familia, el tipo y la dirección como los lee C (descriptores
de _socket.socket y la tupla de verdad), no como los cuenta el objeto. En el bucle local, los destinos de
CORTE_RED_PERMITIDOS no saltan la lista de puertos en esta capa.
MODELO DE AMENAZA: protege contra ERRORES del proyecto (una fixture que quita el corte, una URL que apunta a un
servicio real, una lista de puertos que se abre), no contra código escrito para saltárselo. Lo saltan a propósito:
  - ctypes (llamar al connect del sistema sin pasar por el módulo socket);
  - los subprocesos y multiprocessing (otro intérprete, sin el corte);
  - socket.fromshare de un socket ya conectado en otro proceso;
  - la introspección del intérprete (gc) para llegar al estado del gancho.
QUÉ NO CORTA:
  - los subprocesos (curl, git, un navegador, otro intérprete): no heredan el parche;
  - las extensiones en C que abren sus propios sockets sin pasar por el módulo socket de Python: libpq (psycopg2 y
    psycopg con libpq), mysqlclient, grpc, librdkafka. Por eso la base, la caché y la cola se comprueban ANTES con
    comprobar_servicios.py y, en la sesión de pytest, con servicios_pytest.py;
  - el Proactor de asyncio en Windows si se quita su parche (ConnectEx no emite socket.connect), uvloop (bucle en C)
    y quien use _overlapped directamente. Quien use _socket directamente sí se corta: lo ve la segunda capa;
  - sin CORTE_RED_PUERTOS_LOCALES, lo que vaya a 127.0.0.1: un servicio real de esta máquina en 127.0.0.1 NO se
    corta (para eso está comprobar_servicios.py). Con ella, tampoco libpq ni mysqlclient hacia un puerto local no
    declarado: por eso servicios_pytest.py repite la comprobación en cada prueba.

Variables:
  CORTE_RED_PERMITIDOS=host1,host2   otros destinos permitidos (nunca un servicio real)
  CORTE_RED_REGISTRO=<fichero>       añade ahí, en JSON por línea, cada intento cortado con la prueba que lo hizo
  CORTE_RED_PUERTOS_LOCALES=p1,p2    en el bucle local, solo esos puertos (y los abiertos por el propio proceso)
  CORTE_RED=0                        no pone el corte (solo para depurar el propio corte)

Uso como guion:
  corte_red.py --autoprueba   corta cada vía en menos de 1 s y deja pasar el bucle local (0 bien, 4 falla)
  corte_red.py --help
"""
import errno
import ipaddress
import json
import os
import socket
import sys
import weakref

import _socket

_EXTRA = {h.strip() for h in (os.environ.get("CORTE_RED_PERMITIDOS") or os.environ.get("GUARDIA_RED_PERMITIDOS")
                              or "").split(",") if h.strip()}
_REGISTRO = os.environ.get("CORTE_RED_REGISTRO") or os.environ.get("GUARDIA_RED_REGISTRO")
_PUERTOS_TXT = (os.environ["CORTE_RED_PUERTOS_LOCALES"] if "CORTE_RED_PUERTOS_LOCALES" in os.environ
                else os.environ.get("GUARDIA_RED_PUERTOS_LOCALES"))
# sin la variable: cualquier puerto del bucle local (None); con ella, aunque esté vacía o diga «ninguno», solo esos
PUERTOS_LOCALES = ({int(x) for x in _PUERTOS_TXT.replace(";", ",").split(",") if x.strip().isdigit()}
                   if _PUERTOS_TXT is not None else None)
# lo que abre el propio proceso, por socket: {id(socket): (tipo, dirección, puerto)}. TCP se apunta en listen()
# (un servidor que escucha), UDP en bind(); se quita al cerrar el socket. Una excepción vale solo para su tipo y su
# dirección exacta (o 127.0.0.1/::1 si se escuchó en 0.0.0.0/::)
PROPIOS = {}
_ETIQUETA = "corte_red"
_AVISAR = False                          # guardia_red: True (imprime cada corte en el registro del servidor)
BLOQUEADOS = []
_PRUEBA_ACTUAL = [None]
_ORIGINALES = {}


def host_permitido(host):
    """Bucle local (127.0.0.0/8, ::1, ::ffff:127.x), «localhost» o lo de CORTE_RED_PERMITIDOS. None o "" (comodín
    de un getaddrinfo pasivo) también: no sale a ninguna parte."""
    if host is None:
        return True
    h = host.decode() if isinstance(host, (bytes, bytearray)) else str(host)
    h = h.strip("[]").split("%")[0]
    if h == "" or h.lower() == "localhost" or h in _EXTRA:
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    mapeada = getattr(ip, "ipv4_mapped", None)
    return bool(mapeada and mapeada.is_loopback)


def _anotar(que, destino):
    fila = {"que": que, "destino": repr(destino), "prueba": _PRUEBA_ACTUAL[0]}
    BLOQUEADOS.append(fila)
    if _REGISTRO:
        try:
            with open(_REGISTRO, "a", encoding="utf-8") as f:
                f.write(json.dumps(fila, ensure_ascii=False) + "\n")
        except OSError:
            pass
    if _AVISAR:
        print(f"[{_ETIQUETA}] {que} bloqueada: {destino!r}", file=sys.stderr, flush=True)


_FAMILIA = _socket.socket.__dict__["family"]          # los descriptores de C: una subclase no puede mentir
_TIPO_C = _socket.socket.__dict__["type"]


def _es_red(sock):
    try:
        return _FAMILIA.__get__(sock, type(sock)) in (int(socket.AF_INET), int(socket.AF_INET6))
    except (TypeError, AttributeError):
        return False


def _direccion_real(direccion):
    """(host, puerto) como los leerá C: la tupla de verdad (no su __getitem__), str e int exactos. None si no es una
    tupla (C la rechazará); ("?", 0) si tiene algo raro (se trata como no permitido)."""
    try:
        if not isinstance(direccion, tuple):
            return None
        if tuple.__len__(direccion) < 2:
            return None
        host, puerto = tuple.__getitem__(direccion, 0), tuple.__getitem__(direccion, 1)
        if isinstance(host, str):
            host = str.__str__(host)
        elif isinstance(host, bytes):
            host = bytes.decode(host, "ascii", "replace")
        elif isinstance(host, bytearray):
            host = bytearray.decode(host, "ascii", "replace")
        elif host is not None:
            return ("?", 0)
        if isinstance(puerto, int):
            puerto = int.__int__(puerto)
        else:
            import operator
            puerto = int.__int__(operator.index(puerto))
        return (host, puerto)
    except Exception:  # noqa: BLE001
        return ("?", 0)


def _normal(host):
    """La dirección en forma canónica: «localhost» y ::ffff:127.0.0.1 → 127.0.0.1."""
    h = str(host).strip("[]").split("%")[0].lower()
    if h == "localhost":
        return "127.0.0.1"
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return h
    mapeada = getattr(ip, "ipv4_mapped", None)
    return str(mapeada) if mapeada is not None else str(ip)


def _propio(tipo, host, puerto):
    destino = _normal(host)
    for t_, h, p in list(PROPIOS.values()):
        if t_ != tipo or p != puerto:
            continue
        if h == destino or (h in ("0.0.0.0", "::") and destino in ("127.0.0.1", "::1")):
            return True
    return False


def _tipo(sock):
    try:
        return "udp" if int(_TIPO_C.__get__(sock, type(sock))) & 0xF == int(socket.SOCK_DGRAM) else "tcp"
    except (TypeError, ValueError, AttributeError):
        return "tcp"


def _dir_permitida(direccion, tipo="tcp"):
    real = _direccion_real(direccion)
    if real is None:
        return True                      # no es una dirección de red (C la rechazará)
    host, puerto = real
    if not host_permitido(host):
        return False
    if PUERTOS_LOCALES is None or (host is not None and str(host) in _EXTRA):
        return True
    try:
        return int(puerto) in PUERTOS_LOCALES or _propio(tipo, host, int(puerto))
    except (TypeError, ValueError):
        return False


def _cortar(que, destino, tipo=ConnectionRefusedError):
    _anotar(que, destino)
    return tipo(f"{_ETIQUETA}: {que} bloqueada a {destino!r}")


# --- socket
def _connect(self, direccion):
    if _es_red(self) and not _dir_permitida(direccion, _tipo(self)):
        raise _cortar("conexión", direccion)
    return _ORIGINALES["connect"](self, direccion)


def _connect_ex(self, direccion):
    if _es_red(self) and not _dir_permitida(direccion, _tipo(self)):
        _anotar("conexión", direccion)
        return errno.ECONNREFUSED        # 10061 en Windows, 111 en Linux
    return _ORIGINALES["connect_ex"](self, direccion)


def _apuntar(sock, tipo):
    try:
        h, p = sock.getsockname()[:2]
        PROPIOS[id(sock)] = (tipo, _normal(h), int(p))
        sys.audit("corte_red.propio", sock)          # la segunda capa lo comprueba por su cuenta
    except (OSError, TypeError, ValueError, IndexError):
        pass


def _bind(self, direccion):
    r = _ORIGINALES["bind"](self, direccion)
    if _es_red(self) and _tipo(self) == "udp":      # UDP: el bind basta; TCP: hasta que escuche (listen)
        _apuntar(self, "udp")
    return r


def _listen(self, *args):
    r = _ORIGINALES["listen"](self, *args)
    if _es_red(self):
        _apuntar(self, "tcp")
    return r


def _close(self):
    PROPIOS.pop(id(self), None)
    return _ORIGINALES["close"](self)


def _detach(self):
    PROPIOS.pop(id(self), None)
    return _ORIGINALES["detach"](self)


def _sendto(self, datos, *args):
    direccion = args[-1] if args else None
    if _es_red(self) and direccion is not None and not _dir_permitida(direccion, _tipo(self)):
        raise _cortar("envío UDP", direccion)
    return _ORIGINALES["sendto"](self, datos, *args)


def _sendmsg(self, buffers, *args):
    direccion = args[2] if len(args) >= 3 else None
    if _es_red(self) and direccion is not None and not _dir_permitida(direccion, _tipo(self)):
        raise _cortar("envío", direccion)
    return _ORIGINALES["sendmsg"](self, buffers, *args)


def _getaddrinfo(host, *args, **kwargs):
    if not host_permitido(host):
        raise _cortar("resolución", host, socket.gaierror)
    return _ORIGINALES["getaddrinfo"](host, *args, **kwargs)


def _gethostbyname(host):
    if not host_permitido(host):
        raise _cortar("resolución", host, socket.gaierror)
    return _ORIGINALES["gethostbyname"](host)


def _gethostbyname_ex(host):
    if not host_permitido(host):
        raise _cortar("resolución", host, socket.gaierror)
    return _ORIGINALES["gethostbyname_ex"](host)


def _gethostbyaddr(host):
    if not host_permitido(host):
        raise _cortar("resolución inversa", host, socket.herror)
    return _ORIGINALES["gethostbyaddr"](host)


def _getnameinfo(direccion, flags):
    if not (flags & socket.NI_NUMERICHOST) and not _dir_permitida(direccion):
        raise _cortar("resolución inversa", direccion, socket.gaierror)
    return _ORIGINALES["getnameinfo"](direccion, flags)


# --- asyncio en Windows (Proactor: ConnectEx no pasa por socket.connect)
def _proactor():
    try:
        from asyncio import windows_events
        return windows_events.IocpProactor
    except (ImportError, AttributeError):
        return None


def _iocp_connect(self, conn, address):
    if _es_red(conn) and not _dir_permitida(address, _tipo(conn)):
        raise _cortar("conexión asyncio", address)
    return _ORIGINALES["iocp_connect"](self, conn, address)


def _iocp_sendto(self, conn, buf, flags=0, addr=None):
    if _es_red(conn) and addr is not None and not _dir_permitida(addr, "udp"):
        raise _cortar("envío UDP asyncio", addr)
    return _ORIGINALES["iocp_sendto"](self, conn, buf, flags, addr)


_PARCHES = [(socket.socket, "connect", _connect), (socket.socket, "connect_ex", _connect_ex),
            (socket.socket, "bind", _bind), (socket.socket, "listen", _listen),
            (socket.socket, "close", _close), (socket.socket, "detach", _detach),
            (socket.socket, "sendto", _sendto), (socket.socket, "sendmsg", _sendmsg),
            (socket, "getaddrinfo", _getaddrinfo), (socket, "gethostbyname", _gethostbyname),
            (socket, "gethostbyname_ex", _gethostbyname_ex), (socket, "gethostbyaddr", _gethostbyaddr),
            (socket, "getnameinfo", _getnameinfo)]


# --- segunda capa: gancho de auditoría. Su estado vive solo en el cierre del gancho: ninguna función ni variable del
# módulo lo comparte. El módulo le habla con sys.audit("corte_red.…"); las órdenes solo estrechan.
def _crear_capa(puertos, extra, etiqueta):
    """Instala el gancho. No devuelve nada: lo único que queda con referencia a su estado es el propio gancho."""
    import ipaddress as _ip
    import operator as _op
    familia_c = _socket.socket.__dict__["family"]
    tipo_c = _socket.socket.__dict__["type"]
    nombre_c = _socket.socket.__dict__["getsockname"]
    fd_c = _socket.socket.__dict__["fileno"]
    opcion_c = _socket.socket.__dict__["getsockopt"]
    base = _socket.socket
    red = (int(socket.AF_INET), int(socket.AF_INET6))
    dgram = int(socket.SOCK_DGRAM)
    sol, acepta = int(socket.SOL_SOCKET), getattr(socket, "SO_ACCEPTCONN", None)
    ref = weakref.ref
    prueba = _PRUEBA_ACTUAL
    estado = {"puertos": None if puertos is None else frozenset(puertos), "extra": frozenset(extra),
              "propios": {}, "saltos": []}

    def texto(x):
        if isinstance(x, str):
            return str.__str__(x)
        if isinstance(x, bytes):
            return bytes.decode(x, "ascii", "replace")
        if isinstance(x, bytearray):
            return bytearray.decode(x, "ascii", "replace")
        return None if x is None else "?"

    def real(direccion):
        try:
            if not isinstance(direccion, tuple) or tuple.__len__(direccion) < 2:
                return None
            h, p = texto(tuple.__getitem__(direccion, 0)), tuple.__getitem__(direccion, 1)
            p = int.__int__(p) if isinstance(p, int) else int.__int__(_op.index(p))
            return (h, p)
        except Exception:  # noqa: BLE001
            return ("?", 0)

    def normal(h):
        h = str.lower(str.split(str.strip(h, "[]"), "%")[0])
        if h == "localhost":
            return "127.0.0.1"
        try:
            ip = _ip.ip_address(h)
        except ValueError:
            return h
        m = getattr(ip, "ipv4_mapped", None)
        return str(m) if m is not None else str(ip)

    def local(h):
        if h is None:
            return True
        h = str.lower(str.split(str.strip(h, "[]"), "%")[0])
        if h in ("", "localhost"):
            return True
        try:
            ip = _ip.ip_address(h)
        except ValueError:
            return False
        m = getattr(ip, "ipv4_mapped", None)
        return ip.is_loopback or bool(m and m.is_loopback)

    def es_tipo(s):
        return "udp" if int(tipo_c.__get__(s, type(s))) & 0xF == dgram else "tcp"

    def propio(tipo, h, p):
        destino = normal(h)
        for clave, r in list(estado["propios"].items()):
            s = r()
            try:
                if s is None or fd_c(s) == -1:
                    raise OSError
                t_ = es_tipo(s)
                if t_ == "tcp" and acepta is not None and not opcion_c(s, sol, acepta):
                    continue                     # ya no escucha
                hs, ps = nombre_c(s)[:2]
            except (OSError, TypeError, ValueError):
                estado["propios"].pop(clave, None)
                continue
            hs = normal(hs)
            if t_ == tipo and ps == p and (hs == destino or (hs in ("0.0.0.0", "::")
                                                              and destino in ("127.0.0.1", "::1"))):
                return True
        return False

    def destino_ok(direccion, tipo):
        d = real(direccion)
        if d is None:
            return True                          # no es una tupla: C la rechazará
        h, p = d
        if h == "?":
            return False
        if not local(h):
            return str.strip(h, "[]") in estado["extra"]
        if estado["puertos"] is None or p in estado["puertos"]:
            return True
        return propio(tipo, h, p)

    def host_ok(host):
        h = texto(host)
        if h is None:
            return True
        return h != "?" and (local(h) or str.strip(h, "[]") in estado["extra"])

    def saltar(evento, destino, excepcion):
        estado["saltos"].append({"evento": evento, "destino": repr(destino), "prueba": prueba[0]})
        return excepcion(f"{etiqueta}: {evento} bloqueada a {destino!r} (capa de auditoría: el corte de la primera "
                         "capa estaba quitado o abierto)")

    def orden(evento, args):
        """Las órdenes del módulo (cualquiera puede mandarlas: ninguna abre nada)."""
        try:
            if evento == "corte_red.instalar":
                orden("corte_red.estrechar", (args[0],))
                estado["extra"] = estado["extra"] & frozenset(args[1])
            elif evento == "corte_red.estrechar":
                if args[0] is not None:
                    p = frozenset(int.__int__(x) for x in args[0])
                    estado["puertos"] = p if estado["puertos"] is None else estado["puertos"] & p
            elif evento == "corte_red.propio":
                s = args[0]
                if isinstance(s, base):
                    try:
                        estado["propios"][id(s)] = ref(s)
                    except TypeError:
                        pass                     # un _socket.socket sin weakref: no cuenta como propio
            elif evento in ("corte_red.resumen", "corte_red.hay_capa"):
                caja = args[0]
                if type(caja) is list:
                    caja.append({"instalada": True,
                                 "puertos": None if estado["puertos"] is None else sorted(estado["puertos"]),
                                 "saltos": [dict(x) for x in estado["saltos"]]})
        except Exception:  # noqa: BLE001 (una orden mal formada no hace nada)
            pass

    def gancho(evento, args):
        if evento.startswith("corte_red."):
            orden(evento, args)
            return
        if not evento.startswith("socket."):
            return
        if evento in ("socket.connect", "socket.sendto", "socket.sendmsg"):
            sock, direccion = args[0], args[1]
            try:
                if familia_c.__get__(sock, type(sock)) not in red or direccion is None:
                    return
                tipo = "udp" if evento != "socket.connect" or es_tipo(sock) == "udp" else "tcp"
            except (TypeError, AttributeError, ValueError):
                return
            if not destino_ok(direccion, tipo):
                raise saltar(evento, direccion, ConnectionRefusedError)
        elif evento in ("socket.getaddrinfo", "socket.gethostbyname"):
            if not host_ok(args[0]):
                raise saltar(evento, args[0], socket.gaierror)
        elif evento == "socket.gethostbyaddr":
            if not host_ok(args[0]):
                raise saltar(evento, args[0], socket.herror)
        elif evento == "socket.getnameinfo":
            d = real(args[0])
            if d is not None and not host_ok(d[0]):
                raise saltar(evento, args[0], socket.gaierror)

    sys.addaudithook(gancho)


def _resumen_capa():
    caja = []
    sys.audit("corte_red.resumen", caja)
    return caja[0] if caja else {"instalada": False, "puertos": None, "saltos": []}


def _instalar_capa(puertos, extra):
    caja = []
    sys.audit("corte_red.hay_capa", caja)
    if caja:
        sys.audit("corte_red.instalar", None if puertos is None else frozenset(puertos), frozenset(extra))
    else:
        _crear_capa(puertos, extra, _ETIQUETA)


def estrechar(puertos):
    """Estrecha la lista de puertos de la segunda capa (nunca la abre). La usa red_cortada.Guardia."""
    sys.audit("corte_red.estrechar", None if puertos is None else frozenset(puertos))


def capa_auditoria():
    """{"instalada", "puertos", "saltos"}: lo que la segunda capa cortó porque la primera no estaba (copias)."""
    return _resumen_capa()


def saltos_de_auditoria() -> int:
    return len(_resumen_capa()["saltos"])


def poner():
    _instalar_capa(PUERTOS_LOCALES, _EXTRA)
    if _ORIGINALES:
        return
    for dueno, nombre, nuevo in _PARCHES:
        if hasattr(dueno, nombre):
            _ORIGINALES[nombre] = getattr(dueno, nombre)
            setattr(dueno, nombre, nuevo)
    iocp = _proactor()
    if iocp is not None:
        for nombre, nuevo in (("connect", _iocp_connect), ("sendto", _iocp_sendto)):
            if hasattr(iocp, nombre):
                _ORIGINALES["iocp_" + nombre] = getattr(iocp, nombre)
                setattr(iocp, nombre, nuevo)


def quitar():
    for dueno, nombre, _ in _PARCHES:
        if nombre in _ORIGINALES:
            setattr(dueno, nombre, _ORIGINALES[nombre])
    iocp = _proactor()
    for nombre in ("connect", "sendto"):
        if iocp is not None and "iocp_" + nombre in _ORIGINALES:
            setattr(iocp, nombre, _ORIGINALES["iocp_" + nombre])
    _ORIGINALES.clear()


if __name__ != "__main__" and os.environ.get("CORTE_RED") != "0":
    poner()                              # al importar: antes que conftest.py y el proyecto


# --- ganchos de pytest
def pytest_runtest_setup(item):
    _PRUEBA_ACTUAL[0] = item.nodeid


def pytest_runtest_teardown(item):
    _PRUEBA_ACTUAL[0] = None


def pytest_report_header(config):
    return f"corte_red: activo (permitidos: bucle local, localhost{', ' + ', '.join(sorted(_EXTRA)) if _EXTRA else ''})"


def pytest_terminal_summary(terminalreporter):
    pruebas = sorted({b["prueba"] for b in BLOQUEADOS if b["prueba"]})
    terminalreporter.write_line(f"corte_red: {len(BLOQUEADOS)} salidas bloqueadas"
                                + (f" en {len(pruebas)} pruebas" if pruebas else ""))
    saltos = capa_auditoria()["saltos"]
    if saltos:
        terminalreporter.write_line(f"corte_red: {len(saltos)} salidas cortadas por la SEGUNDA capa (el proyecto se "
                                    "saltó la primera): " + "; ".join(f"{s['evento']} {s['destino']} ({s['prueba']})"
                                                                     for s in saltos[:10]))


# --- autoprueba
def _casos():
    """(nombre, función que debe cortarse). Cada una se mide: debe fallar por el corte en menos de 1 s."""
    import asyncio

    def tcp():
        with socket.socket() as s:
            s.settimeout(5)
            s.connect(("192.0.2.1", 80))

    def tcp_ex():
        with socket.socket() as s:
            s.settimeout(5)
            if s.connect_ex(("192.0.2.1", 80)) == errno.ECONNREFUSED and BLOQUEADOS:
                raise ConnectionRefusedError(f"{_ETIQUETA}: connect_ex → ECONNREFUSED")

    def udp():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(b"x", ("192.0.2.1", 9))

    def nombre():
        socket.gethostbyname("ejemplo.invalid")

    def nombre_ex():
        socket.gethostbyname_ex("ejemplo.invalid")

    def resolucion():
        socket.getaddrinfo("ejemplo.invalid", 80)

    def inversa():
        socket.gethostbyaddr("192.0.2.1")

    def asincrono_ip():
        async def f():
            await asyncio.wait_for(asyncio.open_connection("192.0.2.1", 80), 5)
        asyncio.run(f())

    def asincrono_udp():
        async def f():
            loop = asyncio.get_running_loop()
            t, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, family=socket.AF_INET)
            try:
                t.sendto(b"x", ("192.0.2.1", 9))
                await asyncio.sleep(0.2)
            finally:
                t.close()
            if any(b["que"].startswith("envío") for b in BLOQUEADOS):
                raise ConnectionRefusedError(f"{_ETIQUETA}: envío UDP asyncio")
        asyncio.run(f())

    casos = [("TCP connect", tcp), ("TCP connect_ex", tcp_ex), ("UDP sendto", udp), ("gethostbyname", nombre),
             ("gethostbyname_ex", nombre_ex), ("getaddrinfo", resolucion), ("gethostbyaddr", inversa),
             ("asyncio.open_connection a una IP", asincrono_ip), ("asyncio UDP", asincrono_udp)]
    try:
        import httpx

        # el cliente se crea FUERA de la medida: crearlo (el contexto SSL) cuesta 0,7-1 s con la máquina cargada, y
        # lo que se mide es el corte de la petición, no eso
        cliente = httpx.AsyncClient(timeout=5)

        def httpx_async():
            async def f():
                async with cliente as c:
                    await c.get("http://192.0.2.1/")
            asyncio.run(f())
        casos.append(("httpx.AsyncClient a una IP", httpx_async))
    except ImportError:
        pass
    return casos


def _autoprueba():
    import threading
    import time
    fallos = []
    poner()
    try:
        for nombre, f in _casos():
            BLOQUEADOS.clear()
            t0 = time.time()
            try:
                f()
                fallos.append(f"{nombre}: no se cortó")
                continue
            except Exception as e:  # noqa: BLE001
                dt = time.time() - t0
                if not (BLOQUEADOS or _ETIQUETA in str(e)):
                    fallos.append(f"{nombre}: falló, pero no por el corte ({type(e).__name__}: {e}) en {dt:.2f} s")
                elif dt >= 1:
                    fallos.append(f"{nombre}: cortado, pero tardó {dt:.2f} s")
                else:
                    print(f"  ✓ {nombre}: cortado en {dt:.3f} s")
        srv = socket.socket()
        srv.bind(("127.0.0.1", int(os.environ.get("AUTOPRUEBA_PUERTO", "0"))))
        srv.listen(1)
        threading.Thread(target=lambda: srv.accept()[0].close(), daemon=True).start()
        try:
            with socket.create_connection(srv.getsockname(), timeout=3):
                print("  ✓ 127.0.0.1: pasa")
        except OSError as e:
            fallos.append(f"127.0.0.1 se cortó y no debía: {e}")
        finally:
            srv.close()
        # puertos locales: con la lista, un puerto local que no está en ella se corta; el propio (bind) pasa
        global PUERTOS_LOCALES
        guardado, PUERTOS_LOCALES = PUERTOS_LOCALES, {5470}
        try:
            BLOQUEADOS.clear()
            # el puerto que debe cortarse es uno NUESTRO y libre, nunca el de un servicio real (6379, 5432…): si el
            # corte estuviera roto, la conexión llegaría a ese servicio. Aquí, sin corte, el sistema la rechaza
            libre = socket.socket()
            libre.bind(("127.0.0.1", 0))
            ajeno = libre.getsockname()[1]
            libre.close()
            try:
                with socket.socket() as s:
                    s.settimeout(3)
                    s.connect(("127.0.0.1", ajeno))
                fallos.append(f"con CORTE_RED_PUERTOS_LOCALES=5470, 127.0.0.1:{ajeno} no se cortó")
            except OSError as e:
                if not BLOQUEADOS:
                    fallos.append(f"127.0.0.1:{ajeno} falló, pero no por el corte: {e}")
                else:
                    print(f"  ✓ puertos locales: 127.0.0.1:{ajeno} (libre, nuestro) cortado (no está en la lista)")
            srv2 = socket.socket()
            srv2.bind(("127.0.0.1", int(os.environ.get("AUTOPRUEBA_PUERTO", "0"))))
            srv2.listen(1)
            threading.Thread(target=lambda: srv2.accept()[0].close(), daemon=True).start()
            try:
                with socket.create_connection(srv2.getsockname(), timeout=3):
                    print("  ✓ puertos locales: el puerto abierto por el propio proceso pasa")
            except OSError as e:
                fallos.append(f"el puerto propio se cortó: {e}")
            finally:
                srv2.close()
            # abusos (N10): un bind UDP al mismo número y un bind TCP en 127.0.0.2 NO abren el TCP de 127.0.0.1
            puerto_ajeno = int(os.environ.get("AUTOPRUEBA_PUERTO_AJENO", "0")) or 1
            for etiqueta, preparar in (
                    ("bind UDP al mismo número", lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM)),
                    ("bind TCP en 127.0.0.2", lambda: socket.socket())):
                s_ab = preparar()
                try:
                    s_ab.bind(("127.0.0.1" if "UDP" in etiqueta else "127.0.0.2", puerto_ajeno))
                except OSError:
                    pass
                if _dir_permitida(("127.0.0.1", puerto_ajeno), "tcp"):
                    fallos.append(f"tras un {etiqueta} ({puerto_ajeno}), el TCP a 127.0.0.1:{puerto_ajeno} pasa")
                else:
                    print(f"  ✓ puertos locales: un {etiqueta} no abre el TCP de 127.0.0.1")
                s_ab.close()
            s_cerrado = socket.socket()
            s_cerrado.bind(("127.0.0.1", 0))
            s_cerrado.listen(1)
            numero = s_cerrado.getsockname()[1]
            s_cerrado.close()
            if _dir_permitida(("127.0.0.1", numero), "tcp"):
                fallos.append("un servidor propio ya cerrado sigue abriendo su puerto")
            else:
                print("  ✓ puertos locales: al cerrar el servidor propio, su puerto se vuelve a cortar")
            import asyncio
            asyncio.run(asyncio.sleep(0))            # el socketpair del bucle (Windows) no se corta
            print("  ✓ puertos locales: el bucle de asyncio arranca (socketpair)")
        finally:
            PUERTOS_LOCALES = guardado
        for h in ("127.0.0.2", "::1", "localhost", "::ffff:127.0.0.1"):
            if not host_permitido(h):
                fallos.append(f"{h} es bucle local y sale como no permitido")
        for h in ("0.0.0.0", "198.51.100.7", "198.51.100.1", "ejemplo.invalid"):
            if host_permitido(h):
                fallos.append(f"{h} sale como permitido")
    finally:
        quitar()
    fallos += _autoprueba_segunda_capa()
    print(f"autoprueba de {_ETIQUETA}:", "BIEN (corta cada vía en menos de 1 s y deja pasar el bucle local)"
          if not fallos else "FALLA")
    for f in fallos:
        print("  ✗", f)
    return 0 if not fallos else 4


def _autoprueba_segunda_capa():
    """La segunda capa no se abre: con la primera quitada, la lista a None, _EXTRA con el bucle local, connect_ex
    devuelto a su original, un estrechar(None), órdenes falsas por sys.audit, un «propio» que no escucha, una subclase
    de socket que miente en su familia y una tupla que miente en su __getitem__. El destino es un servidor NUESTRO que
    escucha desde que se quitó la primera capa (así ninguna de las dos lo conoce como propio): sin corte, conectaría.
    La resolución de nombres se prueba SIN resolver: se llama al gancho con sys.audit("socket.getaddrinfo", …), así que
    con la capa rota no sale ninguna consulta."""
    fallos = []
    if not capa_auditoria()["instalada"]:
        return ["la segunda capa no se instaló al poner el corte"]
    if hasattr(sys.modules[__name__], "_CAPA"):
        fallos.append("segunda capa: el módulo expone _CAPA")
    otro = socket.socket()
    otro.bind(("127.0.0.1", 0))
    declarado = otro.getsockname()[1]
    otro.close()
    estrechar({declarado})
    srv = socket.socket()
    srv.bind(("127.0.0.1", int(os.environ.get("AUTOPRUEBA_PUERTO_AJENO", "0") or 0)))
    srv.listen(5)
    ajeno = srv.getsockname()[1]
    saltos0 = saltos_de_auditoria()

    class Familia(socket.socket):
        @property
        def family(self):
            return getattr(socket, "AF_UNIX", -1)

    class Tupla(tuple):
        def __getitem__(self, i):
            return ("127.0.0.1", declarado)[i]

    def intento(etiqueta, preparar=None, conectar=None):
        global PUERTOS_LOCALES
        guardado = (PUERTOS_LOCALES, set(_EXTRA))
        try:
            if preparar:
                preparar()
            if conectar:
                conectar()
            else:
                with socket.socket() as s:
                    s.settimeout(3)
                    s.connect(("127.0.0.1", ajeno))
            fallos.append(f"segunda capa: {etiqueta}: CONECTA")
        except OSError as e:
            if "capa de auditoría" not in str(e):
                fallos.append(f"segunda capa: {etiqueta}: falló, pero no por la segunda capa ({e})")
            else:
                print(f"  ✓ segunda capa: {etiqueta}: cortado")
        finally:
            PUERTOS_LOCALES, extra = guardado
            _EXTRA.clear()
            _EXTRA.update(extra)

    def lista_a_none():
        global PUERTOS_LOCALES
        PUERTOS_LOCALES = None

    def con(clase, direccion):
        def f():
            with clase(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(3)
                s.connect(direccion)
        return f

    def propio_sin_escuchar():
        s = socket.socket()
        intento._guardados = getattr(intento, "_guardados", []) + [s]
        sys.audit("corte_red.propio", s)                       # no escucha en ajeno: no cuenta
        sys.audit("corte_red.propio", ("tcp", "127.0.0.1", ajeno))

    intento("primera capa quitada (quitar())")
    intento("PUERTOS_LOCALES = None", lista_a_none)
    intento("_EXTRA.add('127.0.0.1')", lambda: _EXTRA.add("127.0.0.1"))
    intento("estrechar(None) y estrechar({ajeno}) no abren", lambda: (estrechar(None), estrechar({ajeno})))
    intento("órdenes falsas por sys.audit (instalar con None, hay_capa)",
            lambda: (sys.audit("corte_red.instalar", None, frozenset({"127.0.0.1"})),
                     sys.audit("corte_red.estrechar", None)))
    intento("un «propio» falso (un socket que no escucha y una tupla)", propio_sin_escuchar)
    intento("subclase de socket que dice no ser de red", conectar=con(Familia, ("127.0.0.1", ajeno)))
    intento("tupla cuyo __getitem__ miente", conectar=con(socket.socket, Tupla(("127.0.0.1", ajeno))))
    for s in getattr(intento, "_guardados", []):
        s.close()
    poner()
    socket.socket.connect_ex = _ORIGINALES["connect_ex"]
    try:
        with socket.socket() as s:
            s.settimeout(3)
            r = s.connect_ex(("127.0.0.1", ajeno))
        fallos.append(f"segunda capa: connect_ex devuelto a su original: devolvió {r}")
    except OSError as e:
        if "capa de auditoría" in str(e):
            print("  ✓ segunda capa: connect_ex devuelto a su original: cortado")
        else:
            fallos.append(f"segunda capa: connect_ex: falló, pero no por la segunda capa ({e})")
    quitar()
    for evento, args in (("socket.getaddrinfo", ("ejemplo.invalid", 80, 0, 0, 0)),
                         ("socket.gethostbyname", ("ejemplo.invalid",))):
        try:
            sys.audit(evento, *args)                           # solo el gancho: nunca una consulta de verdad
            fallos.append(f"segunda capa: {evento} de ejemplo.invalid no se cortó")
        except socket.gaierror as e:
            if "capa de auditoría" in str(e):
                print(f"  ✓ segunda capa: {evento} cortado (sin resolver nada)")
            else:
                fallos.append(f"segunda capa: {evento} falló, pero no por la segunda capa ({e})")
    if saltos_de_auditoria() - saltos0 < 10:
        fallos.append(f"segunda capa: se esperaban al menos 10 saltos apuntados y hay {saltos_de_auditoria() - saltos0}")
    srv.close()
    return fallos


if __name__ == "__main__":
    for _f in (sys.stdout, sys.stderr):
        try:
            _f.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    if "--autoprueba" in sys.argv:
        sys.exit(_autoprueba())
    print(__doc__)
    sys.exit(0 if any(a in ("-h", "--help") for a in sys.argv[1:]) else 2)
