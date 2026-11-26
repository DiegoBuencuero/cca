from django.db import models


class Mensaje(models.Model):
    recibido = models.DateTimeField(auto_now_add=True, db_index=True)
    tipo = models.CharField(max_length=10)
    id_transaccion = models.CharField(max_length=20, db_index=True)
    origen = models.CharField(max_length=3)
    destino = models.CharField(max_length=3)
    monto = models.BigIntegerField()
    fecha_hora_origen = models.DateTimeField()
    contenido = models.TextField()

    class Meta:
        db_table = "mensaje"
        ordering = ["-recibido"]

    def __str__(self):
        return f"{self.recibido:%d-%m-%Y %H:%M:%S} {self.tipo} {self.id_transaccion}"


class ErrorRecepcion(models.Model):
    TIPOS = [
        ("formato", "Formato inválido"),
        ("base", "Error de base de datos"),
        ("otro", "Otro error"),
    ]

    recibido = models.DateTimeField(auto_now_add=True, db_index=True)
    ip = models.GenericIPAddressField()
    tipo = models.CharField(max_length=10, choices=TIPOS)
    detalle = models.CharField(max_length=255)
    contenido = models.TextField(blank=True)

    class Meta:
        db_table = "error_recepcion"
        ordering = ["-recibido"]

    def __str__(self):
        return f"{self.recibido:%d-%m-%Y %H:%M:%S} {self.tipo} {self.ip}"