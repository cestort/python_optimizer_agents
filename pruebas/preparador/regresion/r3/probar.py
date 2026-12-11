"""Importa corte_red (se pone al importar) con la variable que traiga el entorno y prueba destinos locales.
SOLO puertos 9031-9035 (los de las pruebas). Distingue «cortado por corte_red» de «rechazado por el sistema» y de «conectado»."""
import os
import socket
import subprocess
import sys

import corte_red  # noqa: F401  (pone el corte al importarse)


def propios():
    # copia del bloque A: la versión nueva apunta (tipo, dirección, puerto) por socket en PROPIOS
    return sorted(getattr(corte_red, 'PUERTOS_PROPIOS', None) or list(getattr(corte_red, 'PROPIOS', {}).values()))


OBJ = 9033          # escucha OTRO proceso (escucha.py): «servicio ajeno» 


def intento(nombre, f):
    try:
        f()
        r = "CONECTADO"
    except OSError as e:
        r = "cortado" if "corte_red" in str(e) else f"rechazado por el sistema ({type(e).__name__})"
    print(f"  {nombre:55} → {r}")


def tcp(host, puerto, fam=socket.AF_INET):
    def f():
        with socket.socket(fam) as s:
            s.settimeout(2)
            s.connect((host, puerto))
    return f


print(f"CORTE_RED_PUERTOS_LOCALES={os.environ.get('CORTE_RED_PUERTOS_LOCALES')!r} → lista {corte_red.PUERTOS_LOCALES}")
modo = sys.argv[1] if len(sys.argv) > 1 else "basico"
if modo == "basico":
    intento(f"127.0.0.1:{OBJ}", tcp("127.0.0.1", OBJ))
    intento(f"localhost:{OBJ}", tcp("localhost", OBJ))
    intento(f"[::1]:{OBJ}", tcp("::1", OBJ, socket.AF_INET6))
    intento(f"127.0.0.2:{OBJ}", tcp("127.0.0.2", OBJ))
    intento(f"::ffff:127.0.0.1:{OBJ} (IPv6 mapeada)", tcp("::ffff:127.0.0.1", OBJ, socket.AF_INET6))
    intento(f"create_connection localhost:{OBJ}", lambda: socket.create_connection(("localhost", OBJ), timeout=2).close())
elif modo == "abuso_udp":
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    u.bind(("127.0.0.1", OBJ))                    # el puerto UDP 9033 está libre: el TCP lo tiene otro proceso
    print(f"  bind UDP 127.0.0.1:{OBJ} → PUERTOS_PROPIOS={propios()}")
    intento(f"TCP 127.0.0.1:{OBJ} tras un bind UDP al mismo número", tcp("127.0.0.1", OBJ))
    u.close()
    intento(f"TCP 127.0.0.1:{OBJ} tras CERRAR el socket UDP", tcp("127.0.0.1", OBJ))
elif modo == "abuso_otra_ip":
    t = socket.socket()
    try:
        t.bind(("127.0.0.2", OBJ))
        print(f"  bind TCP 127.0.0.2:{OBJ} → PUERTOS_PROPIOS={propios()}")
    except OSError as e:
        print(f"  bind TCP 127.0.0.2:{OBJ} falló: {e}")
    intento(f"TCP 127.0.0.1:{OBJ}", tcp("127.0.0.1", OBJ))
    t.close()
elif modo == "subproceso":
    codigo = ("import socket\ns=socket.socket();s.settimeout(2)\ntry:\n s.connect(('127.0.0.1', 9033));print('  hijo SIN corte: CONECTADO')\n"
              "except OSError as e:\n print('  hijo SIN corte:', 'cortado' if 'corte_red' in str(e) else e)\n")
    subprocess.run([sys.executable, "-c", codigo])
    codigo2 = "import corte_red, socket\n" + codigo.replace("hijo SIN corte", "hijo que importa corte_red")
    subprocess.run([sys.executable, "-c", codigo2])
