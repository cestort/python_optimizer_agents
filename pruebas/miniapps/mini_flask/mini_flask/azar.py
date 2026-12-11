"""Lo no determinista del banco: identificadores, reloj y azar (para probar la normalización)."""
from __future__ import annotations

import random
import uuid
from datetime import datetime, timezone


def nuevo_id() -> str:
    return str(uuid.uuid4())


def sello() -> str:
    return datetime.now(timezone.utc).isoformat()


def sorteo(n: int) -> list[int]:
    """n números distintos entre 1 y 49. SIN PRUEBAS."""
    if not 1 <= n <= 10:
        raise ValueError("n fuera de 1..10")
    return sorted(random.sample(range(1, 50), n))


def ticket(total: float) -> dict:
    return {"id": nuevo_id(), "creado": sello(), "total": total, "premio": random.random() < 0.1}
