from django.db import models


class Pedido(models.Model):
    codigo = models.CharField(max_length=36, unique=True)
    creado = models.DateTimeField()
    cliente = models.CharField(max_length=80)
    total = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        ordering = ["creado", "id"]
