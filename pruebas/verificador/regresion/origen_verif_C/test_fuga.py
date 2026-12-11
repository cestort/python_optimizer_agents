import asyncio, socket

def test_connect_tcp():
    s = socket.socket(); s.settimeout(2)
    try:
        s.connect(("192.0.2.1", 80)); r = "CONECTÓ"
    except Exception as e:
        r = type(e).__name__
    print("connect:", r)

def test_udp_sendto():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        n = s.sendto(b"x", ("192.0.2.1", 9)); r = f"ENVIADO {n} bytes"
    except Exception as e:
        r = type(e).__name__
    print("sendto:", r)

def test_asyncio_ip_literal():
    async def f():
        try:
            await asyncio.wait_for(asyncio.open_connection("192.0.2.1", 80), 2); return "CONECTÓ"
        except Exception as e:
            return type(e).__name__
    print("asyncio:", asyncio.run(f()), type(asyncio.new_event_loop()).__name__)
