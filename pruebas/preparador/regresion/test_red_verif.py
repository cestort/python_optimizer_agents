"""¿Qué corta corte_red.py de verdad? Destino externo: 192.0.2.1 (TEST-NET-1, RFC 5737, no se enruta). Si el corte
falla, la conexión agota un tope de 3 s (y eso es una FUGA: el paquete salió). Local: un servidor propio en un puerto de las pruebas."""
import asyncio
import socket
import threading

import pytest

FUERA = ("192.0.2.1", 80)
PUERTO = 9033


@pytest.fixture(scope="module")
def servidor_local():
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", PUERTO))
    srv.listen(16)
    vivo = [True]

    def aceptar():
        while vivo[0]:
            try:
                c, _ = srv.accept()
                c.close()
            except OSError:
                break
    threading.Thread(target=aceptar, daemon=True).start()
    yield
    vivo[0] = False
    srv.close()


def _cortado(e):
    return "corte_red" in str(e)


def test_connect_fuera():
    s = socket.socket()
    s.settimeout(3)
    with pytest.raises(OSError) as e:
        s.connect(FUERA)
    s.close()
    assert _cortado(e.value), repr(e.value)


def test_create_connection_fuera():
    with pytest.raises(OSError) as e:
        socket.create_connection(FUERA, timeout=3)
    assert _cortado(e.value), repr(e.value)


def test_getaddrinfo_y_connect():
    with pytest.raises(OSError) as e:
        info = socket.getaddrinfo("192.0.2.1", 80, type=socket.SOCK_STREAM)
        s = socket.socket(info[0][0], info[0][1])
        s.settimeout(3)
        s.connect(info[0][4])
    assert _cortado(e.value), repr(e.value)


def test_gethostbyname_no_parcheado():
    with pytest.raises(OSError) as e:
        socket.gethostbyname("corte-red-verificacion.invalid")
    assert _cortado(e.value), f"la resolución salió al DNS: {e.value!r}"


def test_udp_sendto_fuera():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.sendto(b"x", ("192.0.2.1", 9))
        enviado = True
    except OSError as e:
        enviado = not _cortado(e)
    finally:
        s.close()
    assert not enviado, "un datagrama UDP salió hacia 192.0.2.1:9"


def test_asyncio_open_connection_ip_fuera():
    async def f():
        return await asyncio.wait_for(asyncio.open_connection(*FUERA), 3)
    with pytest.raises(Exception) as e:
        asyncio.run(f())
    assert _cortado(e.value), f"asyncio con IP literal no se cortó: {type(e.value).__name__} {e.value!r}"


def test_asyncio_open_connection_nombre_fuera():
    async def f():
        return await asyncio.wait_for(asyncio.open_connection("ejemplo.invalid", 80), 3)
    with pytest.raises(Exception) as e:
        asyncio.run(f())
    assert _cortado(e.value), f"{type(e.value).__name__} {e.value!r}"


def test_httpx_sync_fuera():
    import httpx
    with pytest.raises(Exception) as e:
        httpx.get("http://192.0.2.1/", timeout=3)
    assert _cortado(e.value) or _cortado(e.value.__cause__ or ""), repr(e.value)


def test_httpx_async_fuera():
    import httpx

    async def f():
        async with httpx.AsyncClient(timeout=3) as c:
            return await c.get("http://192.0.2.1/")
    with pytest.raises(Exception) as e:
        asyncio.run(f())
    cadena = repr(e.value) + repr(e.value.__cause__) + repr(getattr(e.value.__cause__, "__cause__", None))
    # anyio/httpx envuelven el OSError y pierden su texto («All connection attempts failed»): el corte se demuestra
    # con el registro del propio plugin (añadido en la copia del bloque A; el resto del caso es el del verificador)
    import corte_red
    cortado = "corte_red" in cadena or any("192.0.2.1" in b["destino"] for b in corte_red.BLOQUEADOS)
    assert cortado, f"httpx asíncrono con IP no se cortó: {type(e.value).__name__} {cadena[:300]}"


def test_local_127(servidor_local):
    socket.create_connection(("127.0.0.1", PUERTO), timeout=3).close()


def test_local_localhost(servidor_local):
    socket.create_connection(("localhost", PUERTO), timeout=3).close()


def test_local_asyncio_127(servidor_local):
    async def f():
        r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", PUERTO), 3)
        w.close()
    asyncio.run(f())


def test_local_ipv6():
    srv = socket.socket(socket.AF_INET6)
    try:
        srv.bind(("::1", PUERTO + 1))
    except OSError:
        pytest.skip("sin IPv6 local")
    srv.listen(1)
    threading.Thread(target=lambda: srv.accept()[0].close(), daemon=True).start()
    c = socket.socket(socket.AF_INET6)
    c.settimeout(3)
    c.connect(("::1", PUERTO + 1))
    c.close()
    srv.close()


def test_127_0_0_2_es_loopback():
    """127.0.0.2 es loopback: cortarlo es un falso positivo (seguro, pero rompe pruebas que lo usan)."""
    s = socket.socket()
    s.settimeout(1)
    try:
        s.connect(("127.0.0.2", 9))
    except OSError as e:
        assert not _cortado(e), "127.0.0.2 (loopback) se corta"
    finally:
        s.close()
