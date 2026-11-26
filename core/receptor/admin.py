from django.contrib import admin
from receptor.models import ErrorRecepcion, Mensaje


class MensajeAdmin(admin.ModelAdmin):
    list_display = ("recibido", "tipo", "id_transaccion", "origen", "destino", "monto")
    search_fields = ("id_transaccion",)


class ErrorRecepcionAdmin(admin.ModelAdmin):
    list_display = ("recibido", "ip", "tipo", "detalle")
    list_filter = ("tipo",)
    search_fields = ("contenido",)


admin.site.register(Mensaje, MensajeAdmin)
admin.site.register(ErrorRecepcion, ErrorRecepcionAdmin)