"""Servidor TCP de escucha en mis puertos (hace de «servicio real» ajeno al proceso de las pruebas).
Uso: escucha.py <puerto> [segundos]. Escucha en 0.0.0.0 y en :: y cuenta las conexiones aceptadas."""
import socket
import sys
import threading
import time

puerto = int(sys.argv[1])
dura = float(sys.argv[2]) if len(sys.argv) > 2 else 120
socks = []
for fam, h in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
    s = socket.socket(fam)
    if fam == socket.AF_INET6:
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    s.bind((h, puerto))
    s.listen(16)
    socks.append(s)


def aceptar(s):
    while True:
        try:
            c, d = s.accept()
            print(f"ACEPTADA {d}", flush=True)
            c.close()
        except OSError:
            break


for s in socks:
    threading.Thread(target=aceptar, args=(s,), daemon=True).start()
print("listo", flush=True)
time.sleep(dura)
