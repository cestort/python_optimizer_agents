from dataclasses import dataclass

from pydantic_settings import BaseSettings
from werkzeug.debug import DebuggedApplication


class Ajustes(BaseSettings):
    debug: bool = True  # salta: depuracion-por-defecto
    nombre: str = "app"


@dataclass
class Configuracion:
    DEBUG: bool = True  # salta: depuracion-por-defecto


class ProductionConfig:
    DEBUG = True  # salta: depuracion-por-defecto


class DevelopmentConfig:
    DEBUG = True


class AjustesBien(BaseSettings):
    debug: bool = False


def envolver(app):
    return DebuggedApplication(app, evalex=True)  # salta: depuracion-encendida


def envolver_bien(app):
    return DebuggedApplication(app, evalex=False)
