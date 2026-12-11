"""Siembra fija para las instantáneas (se llama con la base de PRUEBA ya creada por instantaneas.py)."""
from datetime import datetime, timezone
from decimal import Decimal

from .models import Pedido

PEDIDOS = [
    ("00000000-0000-4000-8000-000000000001", datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc), "ana", "90.00"),
    ("00000000-0000-4000-8000-000000000002", datetime(2026, 6, 2, 11, 30, tzinfo=timezone.utc), "luis", "45.50"),
    ("00000000-0000-4000-8000-000000000003", datetime(2026, 6, 3, 9, 15, tzinfo=timezone.utc), "marta", "12.00"),
]


def sembrar() -> None:
    for codigo, creado, cliente, total in PEDIDOS:
        Pedido.objects.create(codigo=codigo, creado=creado, cliente=cliente, total=Decimal(total))
