import socket
RESULTADO = None
s = socket.socket()
try:
    s.connect(('192.0.2.1', 80))
    RESULTADO = 'conectó'
except OSError as e:
    RESULTADO = repr(e)
finally:
    s.close()
