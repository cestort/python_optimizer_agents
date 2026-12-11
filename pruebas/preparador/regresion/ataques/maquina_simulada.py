"""Lanza comprobar_servicios.py en una MÁQUINA SIMULADA: qué contenedores publican qué puertos y qué puertos escuchan
salen de aquí, no de `docker ps` ni de `netstat`. Así los casos de ataque de las verificaciones del preparador no
dependen de la máquina donde se corren. Solo para las pruebas: la herramienta no tiene ninguna puerta para esto.

Ningún caso se conecta a nada: comprobar_servicios.py solo carga los ajustes (con el corte de red puesto) y juzga las
URL. Los números 5432 o 6379 que salen en los casos son valores de configuración, nunca un destino.

Uso: python maquina_simulada.py <carpeta de herramientas> [--sin-docker] -- <argumentos de comprobar_servicios.py>
"""
import sys
from pathlib import Path

# La máquina simulada: dos contenedores «de producción» (protegidos con CONTENEDORES_PROTEGIDOS en las pruebas), el
# contenedor de la base de prueba, otro de otra prueba y una API local en el 8000.
CONTENEDORES = {5432: "pg_produccion_ficticio", 6379: "redis_produccion_ficticio", 5471: "otra_app_prueba_db",
                5470: "mi_proyecto_db", 8000: "api_local"}
ESCUCHANDO = {80, 5432, 5470, 5471, 5480, 6379, 8000, 9999}
PROTEGIDOS = "pg_produccion_*,redis_produccion_*"


def main():
    herr = Path(sys.argv[1]).resolve()
    corte = sys.argv.index("--")
    sin_docker = "--sin-docker" in sys.argv[2:corte]
    sys.path.insert(0, str(herr))
    import comprobar_servicios as cs
    cs.contenedores = (lambda: None) if sin_docker else (lambda: dict(CONTENEDORES))
    cs.escuchando = lambda: set(ESCUCHANDO)
    cs.mapa_hosts = lambda: {}
    sys.argv = [str(herr / "comprobar_servicios.py")] + sys.argv[corte + 1:]
    try:
        sys.exit(cs.main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 — como el __main__ de la herramienta: una traza sale con 4, sin claves
        import traceback
        print(cs.sin_secreto(traceback.format_exc()), file=sys.stderr)
        sys.exit(4)


if __name__ == "__main__":
    main()
