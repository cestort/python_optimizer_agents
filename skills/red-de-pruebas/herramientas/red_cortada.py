"""red_cortada: el corte de red de la red de pruebas, con su nombre y sus opciones de siempre, sobre el módulo
COMPARTIDO corte_red.py (el mismo fichero, byte a byte, en preparador-codigo, red-de-pruebas y verificador-codigo).

Hasta la integración de la fase 1 este fichero tenía su propio corte. Ahora solo da la interfaz de la red de pruebas
(plugin `-p red_cortada`, `--red-puertos-locales`, `--red-informe`, la clase `Guardia` de instantaneas.py y la fixture)
y deja el corte en sí a corte_red.py, que además corta gethostbyaddr, getnameinfo, sendmsg y el UDP del Proactor de
asyncio, solo abre el bucle local a los sockets que ESCUCHAN en el propio proceso (no a cualquier bind) y no deja
pasar el nombre de la máquina ni «testserver» (el corte anterior los resolvía por DNS).

La idea es de srbhr/resume-matcher (Apache-2.0), `apps/backend/tests/conftest.py:105-147` (fixture
`deny_external_network`); ver CREDITOS.md. Lo que corta y lo que NO corta está en el docstring de corte_red.py.

Uso:
    python -m pytest -p red_cortada [--red-puertos-locales 5470,5480] [--red-informe red.json] ...
    python red_cortada.py --autoprueba | --help

- Sin `--red-puertos-locales` (ni RED_PUERTOS_LOCALES ni CORTE_RED_PUERTOS_LOCALES): cualquier puerto del bucle local.
- Con la opción: en el bucle local SOLO esos puertos y los que el propio proceso tiene escuchando. Una lista VACÍA
  (`--red-puertos-locales=`) es «ningún puerto», nunca «todos».
- El corte se pone al IMPORTAR el plugin (antes que conftest.py); la lista de puertos, al configurar pytest.

Como fixture explícita (sin el plugin): `from red_cortada import red_cortada_fixture as red_cortada`.

Códigos (de la herramienta, no de pytest): 0 autoprueba bien, 1 autoprueba mal, 2 uso incorrecto, 4 entorno.
Con pytest no cambia el código de salida: las pruebas que necesitaban red fallan, que es lo que se quiere, y la
sección «red_cortada» del resumen dice qué se bloqueó.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import tracemalloc  # noqa: F401  (cargado ya: si el proyecto rompe asyncio al quitar el corte, el gancho de pytest para
#                     los avisos «unraisable» no lo importa a medias, que acababa en INTERNALERROR y salida 1)

if __name__ == "__main__":
    # como guion (--help, --autoprueba) el corte no se pone al importar: lo pone la autoprueba cuando toca
    os.environ["CORTE_RED"] = "0"
# corte_red.py está en esta misma carpeta, que ya va en PYTHONPATH (lo ponen las herramientas) o es la del guion. No
# se toca sys.path: un módulo nuestro delante taparía uno del proyecto con el mismo nombre
import corte_red  # noqa: E402  (al importarse pone el corte, salvo CORTE_RED=0)

VERSION = "2.1.0"
SALIDA_PROPIA = None            # 3 si el proyecto quitó el corte durante la sesión (lanzar_pytest.py lo respeta)
SalidaBloqueada = ConnectionRefusedError        # lo que lanza corte_red al cortar una conexión (antes, una subclase)


def _puertos(texto: str | None):
    """None (sin opción): cualquier puerto local. Un texto, aunque esté vacío: solo esos puertos («vacía = nada»)."""
    if texto is None:
        return None
    return {int(p) for p in str(texto).replace(";", ",").split(",") if p.strip().isdigit()}


def parches_quitados() -> list[str]:
    """Los parches de la primera capa que no están puestos (el proyecto puede quitarlos o restaurar uno solo)."""
    if not corte_red._ORIGINALES:
        return ["el corte entero (quitar())"]
    r = [f"{getattr(d, '__name__', d)}.{n}" for d, n, nuevo in corte_red._PARCHES
         if n in corte_red._ORIGINALES and getattr(d, n, None) is not nuevo]
    iocp = corte_red._proactor()
    if iocp is not None:
        for n, nuevo in (("connect", corte_red._iocp_connect), ("sendto", corte_red._iocp_sendto)):
            if "iocp_" + n in corte_red._ORIGINALES and getattr(iocp, n, None) is not nuevo:
                r.append(f"IocpProactor.{n}")
    return r


def corte_puesto() -> bool:
    """¿Sigue puesto el corte entero (todos los parches de la primera capa)?"""
    return not parches_quitados()


class Guardia:
    """La interfaz de siempre (instalar, desinstalar, bloqueos) sobre corte_red.

    La lista de puertos locales NUNCA se abre al instalar una guardia:
    - sin lista (None), la guardia hereda la que ya hay: la de CORTE_RED_PUERTOS_LOCALES, la del plugin o la de otra
      guardia. Solo si no hay ninguna queda «cualquier puerto local»;
    - con lista, si ya había otra, se queda la intersección: una guardia no amplía una lista puesta.
    """

    def __init__(self, puertos_locales: set[int] | None = None):
        self.puertos_locales = puertos_locales  # lo pedido; None = heredar
        self.efectivos = None                   # la lista que queda puesta al instalar (None = cualquier puerto)
        self.activa = False
        self._inicio = 0
        self._puso = False
        self._puertos_previos = None
        self._extra = set()
        self._saltos0 = 0
        self.quitado_por_el_proyecto: list[str] = []

    @property
    def prueba(self):
        return corte_red._PRUEBA_ACTUAL[0] or "<fuera de prueba>"

    @prueba.setter
    def prueba(self, valor):
        corte_red._PRUEBA_ACTUAL[0] = valor

    @property
    def bloqueos(self) -> list[dict]:
        return [{"prueba": b.get("prueba") or "<fuera de prueba>", "tipo": b.get("que"), "destino": b.get("destino")}
                for b in corte_red.BLOQUEADOS[self._inicio:]]

    def instalar(self) -> None:
        if self.activa:
            return
        actual = corte_red.PUERTOS_LOCALES
        self._puertos_previos = actual
        if self.puertos_locales is None:
            efectivos = None if actual is None else set(actual)          # hereda; nunca abre
        elif actual is None:
            efectivos = set(self.puertos_locales)
        else:
            efectivos = set(actual) & set(self.puertos_locales)        # nunca amplía una lista puesta
        corte_red.PUERTOS_LOCALES = efectivos
        self.efectivos = efectivos
        self._puso = not corte_red._ORIGINALES
        corte_red.poner()
        corte_red.estrechar(efectivos)                  # la orden a la segunda capa solo estrecha su lista
        self._extra = set(corte_red._EXTRA)
        self._saltos0 = corte_red.saltos_de_auditoria()
        self._inicio = len(corte_red.BLOQUEADOS)
        self.activa = True

    def problemas(self) -> list[str]:
        """Lo que el proyecto ha cambiado del corte desde que se instaló esta guardia."""
        r = [f"parche quitado: {x}" for x in parches_quitados()]
        actual = corte_red.PUERTOS_LOCALES               # estrecharla (una fixture con su lista) no es un problema
        if self.efectivos is not None and (actual is None or not set(actual) <= set(self.efectivos)):
            r.append(f"lista de puertos abierta: {sorted(self.efectivos)} → "
                     f"{'todos' if actual is None else sorted(actual)}")
        if not set(corte_red._EXTRA) <= self._extra:
            r.append(f"destinos permitidos añadidos: {sorted(set(corte_red._EXTRA) - self._extra)}")
        nuevos = corte_red.saltos_de_auditoria() - self._saltos0
        if nuevos > 0:
            r.append(f"{nuevos} salidas cortadas por la segunda capa (la primera estaba quitada o abierta)")
        return r

    def vigilar(self, donde: str) -> bool:
        """Si el proyecto quitó o abrió el corte (cualquier parche, la lista, _EXTRA) o la segunda capa tuvo que
        cortar, lo apunta, lo vuelve a poner como estaba y devuelve False."""
        if not self.activa:
            return True
        problemas = self.problemas()
        if not problemas:
            return True
        global SALIDA_PROPIA
        self.quitado_por_el_proyecto.append(f"{donde}: {'; '.join(problemas)}")
        SALIDA_PROPIA = 3
        if corte_red._ORIGINALES:
            corte_red.quitar()                          # se vuelve a poner entero, también los parches sueltos
        corte_red.poner()
        corte_red.PUERTOS_LOCALES = self.efectivos
        corte_red._EXTRA.intersection_update(self._extra)
        self._saltos0 = corte_red.saltos_de_auditoria()
        sys.stderr.write(f"[red_cortada] corte quitado o abierto por el proyecto ({donde}: {'; '.join(problemas)}): "
                         "se vuelve a poner; lo medido no vale (3)\n")
        try:
            # lo que el proyecto dejó a medias al quitar el corte (un bucle de asyncio sin su socketpair) se libera
            # AQUÍ: si su __del__ salta más tarde, en medio de otra cosa, pytest puede acabar en INTERNALERROR
            import gc
            gc.collect()
        except Exception:  # noqa: BLE001
            pass
        return False

    def desinstalar(self) -> None:
        if not self.activa:
            return
        self.vigilar("al desinstalar")
        if self._puso:
            corte_red.quitar()
        corte_red.PUERTOS_LOCALES = self._puertos_previos
        self.activa = False


# ----------------------------------------------------------------------------------------------------------------
# pytest
# ----------------------------------------------------------------------------------------------------------------

_CLAVE = "_red_cortada_guardia"


def pytest_addoption(parser):
    g = parser.getgroup("red_cortada", "corte de red durante las pruebas")
    g.addoption("--red-puertos-locales", dest="red_puertos_locales", default=os.environ.get("RED_PUERTOS_LOCALES"),
                help="puertos de 127.0.0.1 permitidos (p. ej. 5470); sin la opción, cualquier puerto local; "
                     "vacía, ninguno")
    g.addoption("--red-informe", dest="red_informe", default=None, help="fichero JSON con los intentos bloqueados")


def pytest_configure(config):
    texto = config.getoption("red_puertos_locales")
    puertos = _puertos(texto) if texto is not None else corte_red.PUERTOS_LOCALES
    guardia = Guardia(puertos)
    guardia.instalar()
    setattr(config, _CLAVE, guardia)


def pytest_runtest_setup(item):
    corte_red._PRUEBA_ACTUAL[0] = item.nodeid
    guardia = getattr(item.config, _CLAVE, None)
    if guardia is not None:
        guardia.vigilar(f"{item.nodeid} (antes de la prueba)")


def pytest_runtest_call(item):
    guardia = getattr(item.config, _CLAVE, None)
    if guardia is not None:
        guardia.vigilar(f"{item.nodeid} (fixtures montadas)")


def pytest_runtest_teardown(item):
    corte_red._PRUEBA_ACTUAL[0] = None
    guardia = getattr(item.config, _CLAVE, None)
    if guardia is not None:
        guardia.vigilar(item.nodeid)


def pytest_sessionfinish(session, exitstatus):
    guardia = getattr(session.config, _CLAVE, None)
    if guardia is not None:
        guardia.vigilar("al acabar la sesión")
        if guardia.quitado_por_el_proyecto:
            session.exitstatus = 3          # lanzar_pytest.py lo deja en 3 (sin medir), por SALIDA_PROPIA


def pytest_unconfigure(config):
    guardia = getattr(config, _CLAVE, None)
    if guardia is None:
        return
    ruta = config.getoption("red_informe")
    if ruta:
        os.makedirs(os.path.dirname(os.path.abspath(ruta)), exist_ok=True)
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump({"version": VERSION, "modulo": "corte_red",
                       "puertos_locales": sorted(guardia.efectivos) if guardia.efectivos is not None else "todos",
                       "corte_quitado_por_el_proyecto": guardia.quitado_por_el_proyecto,
                       "bloqueos": guardia.bloqueos}, f, ensure_ascii=False, indent=2)
    guardia.desinstalar()


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    guardia = getattr(config, _CLAVE, None)
    if guardia is None:
        return
    tr = terminalreporter
    tr.section("red_cortada")
    permit = "cualquier puerto local" if guardia.efectivos is None else \
        f"puertos locales {sorted(guardia.efectivos)} y los propios"
    bloqueos = guardia.bloqueos
    tr.write_line(f"red cortada fuera de 127.0.0.1 ({permit}); intentos bloqueados: {len(bloqueos)}")
    for donde in guardia.quitado_por_el_proyecto:
        tr.write_line(f"  CORTE QUITADO POR EL PROYECTO ({donde}): se volvió a poner; la sesión sale con 3")
    saltos = corte_red.capa_auditoria()["saltos"]
    if saltos:
        tr.write_line(f"  la segunda capa cortó {len(saltos)} salidas: "
                      + "; ".join(f"{s['evento']} {s['destino']}" for s in saltos[:10]))
    for b in bloqueos[:30]:
        tr.write_line(f"  {b['tipo']} {b['destino']} · {b['prueba']}")


try:
    import pytest as _pytest

    @_pytest.fixture
    def red_cortada_fixture():
        """Fixture explícita: corta la red solo durante la prueba que la pide. Devuelve la guardia."""
        guardia = Guardia(_puertos(os.environ.get("RED_PUERTOS_LOCALES")))
        guardia.instalar()
        try:
            yield guardia
        finally:
            guardia.desinstalar()
except ImportError:
    pass


# ----------------------------------------------------------------------------------------------------------------
# Autoprueba (los casos de siempre de la red de pruebas, ahora sobre corte_red)
# ----------------------------------------------------------------------------------------------------------------

def autoprueba() -> int:
    fallos = []
    corte_red.quitar()                       # partimos sin corte: lo pone la guardia
    corte_red.PUERTOS_LOCALES = None         # y sin la lista del entorno (se prueba aparte, abajo)
    original = socket.socket.connect
    servidor = socket.socket()
    servidor.bind(("127.0.0.1", 0))
    servidor.listen(5)
    puerto_libre = servidor.getsockname()[1]
    # un puerto local NUESTRO y libre que no está en la lista: nunca el de un servicio real (con el corte roto, la
    # conexión llegaría a él); sin corte, el sistema la rechaza y la prueba lo nota
    s_ajeno = socket.socket()
    s_ajeno.bind(("127.0.0.1", 0))
    ajeno = s_ajeno.getsockname()[1]
    s_ajeno.close()
    guardia = Guardia(puertos_locales={puerto_libre})
    guardia.instalar()
    try:
        # debe pasar: bucle local en un puerto permitido
        try:
            c = socket.create_connection(("127.0.0.1", puerto_libre), timeout=3)
            c.close()
        except Exception as exc:  # noqa: BLE001
            fallos.append(f"127.0.0.1:{puerto_libre} permitido y falló: {exc}")
        # debe fallar: IP externa (documentación, no se llega a enviar nada)
        s = socket.socket()
        try:
            s.settimeout(1)
            s.connect(("192.0.2.1", 80))
            fallos.append("192.0.2.1:80 no se bloqueó")
        except SalidaBloqueada as exc:
            if "corte_red" not in str(exc):
                fallos.append(f"192.0.2.1:80 rechazada, pero no por el corte: {exc}")
        except Exception as exc:  # noqa: BLE001
            fallos.append(f"192.0.2.1:80 dio {type(exc).__name__}, no el bloqueo")
        finally:
            s.close()
        # debe fallar: puerto local que no está en la lista
        s = socket.socket()
        try:
            s.settimeout(1)
            s.connect(("127.0.0.1", ajeno))
            fallos.append(f"127.0.0.1:{ajeno} no permitido y no se bloqueó")
        except SalidaBloqueada as exc:
            if "corte_red" not in str(exc):
                fallos.append(f"127.0.0.1:{ajeno} rechazada, pero no por el corte: {exc}")
        except Exception as exc:  # noqa: BLE001
            fallos.append(f"127.0.0.1:{ajeno} dio {type(exc).__name__}, no el bloqueo")
        finally:
            s.close()
        # debe fallar: DNS de un nombre externo, del nombre de la máquina y de «testserver»
        for nombre in ("example.org", socket.gethostname() or "maquina", "testserver"):
            try:
                socket.getaddrinfo(nombre, 443)
                fallos.append(f"la resolución de {nombre} no se bloqueó")
            except socket.gaierror:
                pass
        # debe pasar: un servidor propio en un puerto efímero y asyncio (socketpair en Windows)
        try:
            propio = socket.socket()
            propio.bind(("127.0.0.1", 0))
            propio.listen(1)
            p2 = propio.getsockname()[1]
            c2 = socket.create_connection(("127.0.0.1", p2), timeout=3)
            c2.close()
            propio.close()
        except Exception as exc:  # noqa: BLE001
            fallos.append(f"servidor propio en puerto efímero bloqueado: {exc}")
        try:
            import asyncio

            async def nada():
                await asyncio.sleep(0)
                return 1

            if asyncio.run(nada()) != 1:
                fallos.append("asyncio no funciona con la red cortada")
        except Exception as exc:  # noqa: BLE001
            fallos.append(f"asyncio falla con la red cortada: {exc}")
        # asyncio hacia fuera: debe fallar
        try:
            import asyncio

            async def fuera():
                await asyncio.wait_for(asyncio.open_connection("192.0.2.1", 80), 2)

            asyncio.run(fuera())
            fallos.append("asyncio llegó a 192.0.2.1")
        except SalidaBloqueada:
            pass
        except Exception as exc:  # noqa: BLE001
            if "corte_red" not in str(exc):
                fallos.append(f"asyncio a 192.0.2.1 dio {type(exc).__name__}: {exc}")
        if len(guardia.bloqueos) < 4:
            fallos.append(f"se esperaban al menos 4 bloqueos anotados y hay {len(guardia.bloqueos)}")
        if guardia.bloqueos and set(guardia.bloqueos[0]) != {"prueba", "tipo", "destino"}:
            fallos.append(f"los bloqueos no tienen la forma de siempre: {guardia.bloqueos[0]}")
    finally:
        guardia.desinstalar()
        servidor.close()
    if socket.socket.connect is not original:
        fallos.append("no se restauró socket.connect")
    fallos += _autoprueba_listas()
    # vacía = nada: «--red-puertos-locales=» no abre ningún puerto local
    if _puertos("") != set() or _puertos(None) is not None:
        fallos.append("una lista de puertos vacía no significa «ninguno»")
    # el módulo compartido es el de esta carpeta
    if os.path.dirname(os.path.abspath(corte_red.__file__)) != os.path.dirname(os.path.abspath(__file__)):
        fallos.append(f"corte_red no es el de esta carpeta: {corte_red.__file__}")
    for f in fallos:
        print(f"FALLO: {f}")
    print("autoprueba de red_cortada (sobre corte_red): " + ("BIEN" if not fallos else f"{len(fallos)} fallo(s)"))
    return 0 if not fallos else 1


def _conecta(puerto: int) -> str:
    s = socket.socket()
    try:
        s.settimeout(1)
        s.connect(("127.0.0.1", puerto))
        return "CONECTA"
    except OSError as exc:
        return "CORTADO" if "corte_red" in str(exc) else f"OTRO ({type(exc).__name__})"
    finally:
        s.close()


def _autoprueba_listas() -> list[str]:
    """B1: ninguna guardia abre una lista puesta; A5: se detecta un corte quitado. Contra un servicio «ajeno»: un
    socket propio que escucha desde ANTES de poner el corte, así que el corte no lo conoce como propio (como el de otro
    proceso). Nunca contra un servicio real."""
    fallos = []
    ajeno_srv = socket.socket()
    ajeno_srv.bind(("127.0.0.1", 0))
    ajeno_srv.listen(5)
    ajeno = ajeno_srv.getsockname()[1]
    otro = socket.socket()
    otro.bind(("127.0.0.1", 0))
    declarado = otro.getsockname()[1]        # el puerto «declarado» de la prueba (no escucha)
    otro.close()
    try:
        corte_red.PUERTOS_LOCALES = None
        plugin = Guardia({declarado})        # el plugin con --red-puertos-locales=<declarado>
        plugin.instalar()
        try:
            if _conecta(ajeno) != "CORTADO":
                fallos.append("con --red-puertos-locales, un servicio ajeno en otro puerto no se corta")
            fixture = Guardia(_puertos(None))    # la fixture (o instantaneas.py) sin lista
            fixture.instalar()
            try:
                r = _conecta(ajeno)
                if r != "CORTADO" or corte_red.PUERTOS_LOCALES != {declarado}:
                    fallos.append(f"la fixture sin lista abre la del plugin: {r}, lista {corte_red.PUERTOS_LOCALES}")
            finally:
                fixture.desinstalar()
            amplia = Guardia({ajeno, declarado})     # pedir más puertos de los puestos no los abre
            amplia.instalar()
            try:
                if _conecta(ajeno) != "CORTADO":
                    fallos.append("una guardia con más puertos amplió la lista puesta")
            finally:
                amplia.desinstalar()
            if corte_red.PUERTOS_LOCALES != {declarado}:
                fallos.append(f"al desinstalar no se recuperó la lista: {corte_red.PUERTOS_LOCALES}")
            # A5: el proyecto quita o abre el corte → se detecta, se vuelve a poner y la salida será 3
            for etiqueta, abrir in (
                    ("quitar()", corte_red.quitar),
                    ("restaurar solo connect_ex", lambda: setattr(socket.socket, "connect_ex",
                                                                  corte_red._ORIGINALES["connect_ex"])),
                    ("PUERTOS_LOCALES = None", lambda: setattr(corte_red, "PUERTOS_LOCALES", None)),
                    ("_EXTRA.add('127.0.0.1')", lambda: corte_red._EXTRA.add("127.0.0.1"))):
                abrir()
                if plugin.vigilar(f"autoprueba: {etiqueta}"):
                    fallos.append(f"no se detecta que el proyecto abrió el corte con {etiqueta}")
                elif _conecta(ajeno) != "CORTADO" or SALIDA_PROPIA != 3 or plugin.problemas():
                    fallos.append(f"tras {etiqueta}, el corte no queda como estaba o no sale 3")
        finally:
            plugin.desinstalar()
        # CORTE_RED_PUERTOS_LOCALES=ninguno (lista vacía) + Guardia(None), como instantaneas.py sin --puertos-locales
        corte_red.PUERTOS_LOCALES = set()
        g = Guardia(_puertos(None))
        g.instalar()
        try:
            if _conecta(ajeno) != "CORTADO" or corte_red.PUERTOS_LOCALES != set():
                fallos.append("con la lista vacía del entorno, Guardia(None) abre el bucle local")
        finally:
            g.desinstalar()
        corte_red.PUERTOS_LOCALES = None
    finally:
        ajeno_srv.close()
    if not fallos:
        print("  ✓ listas: ninguna guardia abre la lista puesta (fixture, instantaneas sin lista, lista vacía del "
              "entorno); un corte quitado por el proyecto se detecta y sale 3")
    return fallos


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--autoprueba":
        return autoprueba()
    print("uso: red_cortada.py --autoprueba | --help   (como plugin: pytest -p red_cortada)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
