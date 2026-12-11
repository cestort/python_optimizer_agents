from pydantic_settings import BaseSettings
class Ajustes(BaseSettings):
    DATABASE_URL: str = "postgresql://u:p@127.0.0.1:5470/verif"
settings = Ajustes()
