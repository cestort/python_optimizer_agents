"""Funciones puras de la tienda del banco sintético (iguales en mini_flask, mini_fastapi y mini_django)."""
from __future__ import annotations


def precio_final(precio: float, descuento: int) -> float:
    """Precio con un descuento en porcentaje; el descuento se limita a 0..90."""
    if precio < 0:
        raise ValueError("precio negativo")
    if descuento < 0:
        descuento = 0
    elif descuento > 90:
        descuento = 90
    return round(precio * (100 - descuento) / 100, 2)


def categoria_edad(edad: int) -> str:
    """Menor (<18), adulto (18-64) o mayor (>=65)."""
    if edad < 0:
        raise ValueError("edad negativa")
    if edad < 18:
        return "menor"
    if edad < 65:
        return "adulto"
    return "mayor"


def normalizar_codigo(texto: str) -> str:
    """Código en mayúsculas, solo letras y cifras, con guion tras el cuarto carácter. SIN PRUEBAS."""
    limpio = "".join(c for c in texto.upper() if c.isalnum())
    if len(limpio) < 4:
        raise ValueError("código demasiado corto")
    if len(limpio) > 4:
        return limpio[:4] + "-" + limpio[4:]
    return limpio


def resumen(valores: list[int]) -> dict:
    """Recuento, total, media y máximo. SIN PRUEBAS."""
    if not valores:
        return {"n": 0, "total": 0, "media": None, "maximo": None}
    total = sum(valores)
    return {"n": len(valores), "total": total, "media": total / len(valores), "maximo": max(valores)}


class Carrito:
    """Carrito con líneas (nombre, precio, cantidad). SIN PRUEBAS."""

    def __init__(self):
        self.lineas = []

    def anadir(self, nombre: str, precio: float, cantidad: int = 1) -> None:
        if cantidad <= 0:
            raise ValueError("cantidad no positiva")
        self.lineas.append((nombre, precio, cantidad))

    def total(self, descuento: int = 0) -> float:
        bruto = sum(precio * cantidad for _, precio, cantidad in self.lineas)
        return precio_final(bruto, descuento)
