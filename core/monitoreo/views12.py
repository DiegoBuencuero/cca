import socket
import time
from datetime import datetime, timedelta

from django.db.models import Count
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from receptor.models import ErrorRecepcion, Mensaje
from receptor.views import PUERTO, esta_operativo, leer_control


# ===========================================================================
# CONFIGURACIÓN
# ===========================================================================

VENTANA_TPS_S   = 3                         # el medidor cuenta los últimos 3 segundos
LATIDO_MAXIMO_S = 10                        # si el receptor no escribe en 10 s, los datos están viejos
SILENCIO_S      = 60                        # sin mensajes en 60 s = "Sin mensajes"
VENTANA_ALERTA  = timedelta(minutes=5)      # el semáforo mira los últimos 5 minutos
UMBRAL_ERROR    = 0.10                      # en %: desde acá el semáforo se pone amarillo
ULTIMOS_ERRORES = 10                        # cuántos errores se listan en el panel
CAPACIDAD_TPS   = 120                       # tope del medidor
DIAS_GRAFICO    = 30                        # días del gráfico de la pantalla vieja (index5)

UN_DIA     = timedelta(days=1)
UNA_SEMANA = timedelta(days=7)

DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

# Opciones del gráfico: cuánto abarca, de cuánto es cada punto y cómo se escribe la etiqueta
PERIODOS = {
    "24h": (timedelta(hours=24), timedelta(minutes=15), "%H:%M"),
    "7d" : (timedelta(days=7),   timedelta(hours=1),    "%d/%m %H:%M"),
    "30d": (timedelta(days=30),  UN_DIA,                "%d/%m"),
}


# ===========================================================================
# FUNCIONES DE APOYO
# ===========================================================================

def numero(valor):
    """
    Escribe un número como en Chile, para los textos de la pantalla.
        1912902  ->  1.912.902
        1250.5   ->  1.250,5
        120.0    ->  120
    """
    texto = f"{valor:,}"                # Python lo escribe en inglés: 1,250.5
    texto = texto.replace(",", "_")     # 1_250.5
    texto = texto.replace(".", ",")     # 1_250,5
    texto = texto.replace("_", ".")     # 1.250,5

    if texto.endswith(",0"):            # 120,0 queda 120
        texto = texto[:-2]

    return texto


def hace_cuanto(segundos):
    """
    Pasa segundos a un texto que se entiende.
        45   ->  hace 45 s
        300  ->  hace 5 min
    """
    if segundos < 60:
        return "hace " + str(round(segundos)) + " s"

    return "hace " + str(round(segundos / 60)) + " min"


def hora_local(segundos):
    """
    El receptor anota las horas como segundos contados desde 1970 (así trabaja time.time()).
    Esto las pasa a hora de Chile.
        1793574486  ->  20:14
    """
    fecha = datetime.fromtimestamp(segundos, tz=timezone.get_current_timezone())
    return fecha.strftime("%H:%M")


def inicio_del_dia(fecha):
    """El mismo día a las 00:00:00. Sirve para contar 'lo de hoy'."""
    return fecha.replace(hour=0, minute=0, second=0, microsecond=0)


def contar_mensajes(desde, hasta):
    """Cuántos mensajes se grabaron entre dos horas."""
    return Mensaje.objects.filter(recibido__gte=desde, recibido__lt=hasta).count()


def contar_errores(desde, hasta):
    """Cuántos errores hubo entre dos horas."""
    return ErrorRecepcion.objects.filter(recibido__gte=desde, recibido__lt=hasta).count()


def porcentaje_errores(errores, correctos):
    """
    Qué porcentaje de lo que llegó fue error.
        5 errores y 95 correctos  ->  5.0
    Si no llegó nada devuelve 0, para no dividir por cero.
    """
    total = errores + correctos

    if total == 0:
        return 0

    return round(errores * 100 / total, 2)


def calcular_tps():
    """
    Mensajes por segundo de ahora: cuenta los últimos 3 segundos y divide por 3.
    Es el número grande del medidor.
    """
    ahora        = timezone.now()
    hace_un_rato = ahora - timedelta(seconds=VENTANA_TPS_S)
    cantidad     = contar_mensajes(hace_un_rato, ahora)

    return round(cantidad / VENTANA_TPS_S, 1)


def tasa_error_reciente():
    """Porcentaje de errores de los últimos 5 minutos. Si pasa el umbral, semáforo amarillo."""
    ahora      = timezone.now()
    hace_5_min = ahora - VENTANA_ALERTA
    errores    = contar_errores(hace_5_min, ahora)
    correctos  = contar_mensajes(hace_5_min, ahora)

    return porcentaje_errores(errores, correctos)


def armar_conexiones(estado):
    """Arma la tabla 'Conexiones activas' con los emisores que anotó el receptor."""
    ahora      = time.time()
    conexiones = []

    for emisor in estado["conexiones"]:
        segundos_sin_mandar = round(ahora - emisor["ultimo"], 1)

        conexiones.append({
            "ip"      : emisor["ip"],
            "desde"   : hora_local(emisor["desde"]),     # a qué hora se conectó
            "msg_s"   : numero(emisor["msg_s"]),         # cuántos manda por segundo
            "ultimo_s": numero(segundos_sin_mandar),     # hace cuánto mandó el último
        })

    return conexiones


# ===========================================================================
# ESTADO DEL RECEPTOR  (la pantalla lo pide cada 1 segundo)
# ===========================================================================

@require_GET
def ajax_estado_receptor(request):
    ahora     = timezone.now()
    estado    = leer_control()              # lo que escribió el receptor
    operativo = esta_operativo(estado)      # True si escribió hace menos de 10 s

    # ¿Hace cuánto escribió el receptor por última vez?
    antiguedad_s = None
    if estado:
        antiguedad_s = round(time.time() - estado["latido"], 1)

    datos_al_dia = antiguedad_s is not None and antiguedad_s <= LATIDO_MAXIMO_S

    # ¿Hace cuánto llegó el último mensaje?
    ultimo   = Mensaje.objects.order_by("-recibido").values_list("recibido", flat=True).first()
    ultimo_s = None
    if ultimo:
        ultimo_s = round((ahora - ultimo).total_seconds(), 1)

    recibiendo = operativo and ultimo_s is not None and ultimo_s < SILENCIO_S

    # Semáforo: rojo si el receptor no contesta, amarillo si hay muchos errores, verde si no
    conexiones = []

    if not operativo:
        semaforo = "caido"
        motivo   = "Sin latido del receptor"
    else:
        conexiones = armar_conexiones(estado)
        tasa       = tasa_error_reciente()

        if tasa >= UMBRAL_ERROR:
            semaforo = "alerta"
            motivo   = "Tasa de error " + numero(tasa) + " % en los últimos 5 minutos"
        else:
            semaforo = "ok"
            motivo   = "En servicio desde las " + hora_local(estado["inicio"])

    # Textos de aviso
    if estado:
        aviso_receptor = "Receptor sin datos " + hace_cuanto(antiguedad_s)
    else:
        aviso_receptor = "Sin datos del receptor"

    if ultimo:
        ultimo_texto = "Último " + hace_cuanto(ultimo_s)
    else:
        ultimo_texto = "Todavía no llegó ninguno"

    # Medidor
    tps            = calcular_tps()
    tps_porcentaje = min(round(tps * 100 / CAPACIDAD_TPS, 1), 100)

    return JsonResponse({
        "success"        : True,
        "estado"         : semaforo,
        "motivo"         : motivo,
        "servicio_ok"    : operativo,
        "servicio"       : operativo,
        "recibiendo"     : recibiendo,
        "datos_al_dia"   : datos_al_dia,
        "antiguedad_s"   : antiguedad_s,
        "ultimo_s"       : ultimo_s,
        "hora"           : timezone.localtime(ahora).strftime("%H:%M:%S"),
        "puerto"         : PUERTO,
        "tps"            : tps,
        "tps_texto"      : numero(round(tps)),
        "tps_porcentaje" : tps_porcentaje,
        "capacidad_texto": "Capacidad: " + numero(CAPACIDAD_TPS) + " tps",
        "aviso_receptor" : aviso_receptor,
        "ultimo_texto"   : ultimo_texto,
        "conexiones"     : conexiones,
    })


# ===========================================================================
# ESTADÍSTICAS  (la pantalla las pide cada 30 segundos)
# ===========================================================================

def errores_por_tipo(desde):
    """Cuántos errores hubo de cada tipo (formato, base, otro) desde una hora."""
    nombres = dict(ErrorRecepcion.TIPOS)    # "formato" -> "Formato inválido"

    filas = (
        ErrorRecepcion.objects
        .filter(recibido__gte=desde)
        .values("tipo")
        .annotate(total=Count("id"))
        .order_by("-total")
    )

    resultado = []
    for fila in filas:
        resultado.append({
            "tipo"       : nombres.get(fila["tipo"], fila["tipo"]),
            "total"      : fila["total"],
            "total_texto": numero(fila["total"]),
        })

    return resultado


def ultimos_errores(desde):
    """Los últimos errores, del más nuevo al más viejo, para la tabla del panel."""
    errores = ErrorRecepcion.objects.filter(recibido__gte=desde).order_by("-recibido")[:ULTIMOS_ERRORES]

    resultado = []
    for error in errores:
        resultado.append({
            "hora"   : timezone.localtime(error.recibido).strftime("%d/%m %H:%M:%S"),
            "ip"     : error.ip,
            "tipo"   : error.get_tipo_display(),
            "detalle": error.detalle,
        })

    return resultado


def transacciones_por_dia(inicio_hoy):
    """Total de mensajes de cada uno de los últimos 30 días. Lo usa la pantalla vieja (index5)."""
    dias = []

    for dias_atras in range(DIAS_GRAFICO - 1, -1, -1):
        inicio = inicio_hoy - timedelta(days=dias_atras)
        dias.append({
            "dia"  : inicio.strftime("%d/%m"),
            "total": contar_mensajes(inicio, inicio + UN_DIA),
        })

    return dias


@require_GET
def ajax_estadisticas(request):
    ahora      = timezone.localtime()
    inicio_hoy = inicio_del_dia(ahora)
    inicio_mes = inicio_hoy.replace(day=1)

    # Cuántos mensajes
    ultima_hora = contar_mensajes(ahora - timedelta(hours=1), ahora)
    hoy         = contar_mensajes(inicio_hoy, ahora)
    mes         = contar_mensajes(inicio_mes, ahora)
    promedio    = round(ultima_hora / 3600, 1)       # mensajes por segundo en la última hora

    # Comparación con el mismo día de la semana pasada, hasta la misma hora
    dia_semana    = DIAS_SEMANA[ahora.weekday()]
    semana_pasada = contar_mensajes(inicio_hoy - UNA_SEMANA, ahora - UNA_SEMANA)

    variacion       = None
    texto_variacion = "Sin datos del " + dia_semana + " pasado"

    if semana_pasada > 0:
        variacion = round((hoy - semana_pasada) * 100 / semana_pasada, 1)

        if variacion < 0:
            flecha = "▼"
        else:
            flecha = "▲"

        texto_variacion = flecha + " " + numero(abs(variacion)) + " % vs. " + dia_semana + " pasado a esta hora"

    # Errores de hoy
    errores_hoy = contar_errores(inicio_hoy, ahora)
    porcentaje  = porcentaje_errores(errores_hoy, hoy)
    en_alerta   = porcentaje >= UMBRAL_ERROR

    ultimo       = ErrorRecepcion.objects.order_by("-recibido").first()
    ultimo_error = None
    if ultimo:
        ultimo_error = timezone.localtime(ultimo.recibido).strftime("%d/%m %H:%M")

    # Textos ya armados para la pantalla
    textos = {
        "promedio"        : "Promedio última hora: " + numero(promedio) + " tps",
        "hoy"             : numero(hoy),
        "variacion"       : texto_variacion,
        "hora_mes"        : "Última hora: " + numero(ultima_hora) + " · Mes: " + numero(mes),
        "tasa"            : numero(porcentaje) + " %",
        "rechazos"        : numero(errores_hoy) + " rechazos de " + numero(hoy + errores_hoy),
        "umbral"          : "Umbral de alerta: " + numero(UMBRAL_ERROR) + " %",
        "respuestas_ok"   : numero(round(100 - porcentaje, 2)) + " % OK",
        "respuestas_error": numero(errores_hoy) + " con ERROR hoy",
    }

    return JsonResponse({
        "success"           : True,
        "ultima_hora"       : ultima_hora,
        "promedio_hora"     : promedio,
        "hoy"               : hoy,
        "mes"               : mes,
        "variacion"         : variacion,
        "dia_semana"        : dia_semana,
        "errores_hoy"       : errores_hoy,
        "porcentaje_errores": porcentaje,
        "umbral_error"      : UMBRAL_ERROR,
        "error_en_alerta"   : en_alerta,
        "en_alerta"         : en_alerta,
        "textos"            : textos,
        "por_dia"           : transacciones_por_dia(inicio_hoy),
        "por_tipo"          : errores_por_tipo(inicio_hoy),
        "ultimos_errores"   : ultimos_errores(ahora - timedelta(hours=24)),
        "ultimo_error"      : ultimo_error,
    })


# ===========================================================================
# GRÁFICO  (la pantalla lo pide cada 60 segundos)
# ===========================================================================

@require_GET
def ajax_serie(request):
    """
    Arma los puntos del gráfico. Cada punto tiene dos números:
        actual   = mensajes de ese tramo
        anterior = mensajes del mismo tramo en el período anterior (para comparar)
    """
    periodo = request.GET.get("periodo", "24h")
    if periodo not in PERIODOS:
        periodo = "24h"

    largo, paso, formato = PERIODOS[periodo]
    ahora = timezone.localtime()

    # Contra qué se compara: 24 h y 7 días contra la semana pasada; 30 días contra los 30 días anteriores
    desfase = max(largo, UNA_SEMANA)

    # Dónde termina el gráfico
    if paso == UN_DIA:
        fin = inicio_del_dia(ahora) + UN_DIA                                    # hoy incluido
    else:
        fin = ahora.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)   # próxima hora en punto

    puntos = []
    desde  = fin - largo

    while desde < fin:
        hasta = desde + paso

        # El tramo que todavía no terminó no se muestra: estaría incompleto y la línea caería
        if paso != UN_DIA and hasta > ahora:
            break

        # Para hoy se compara solo hasta la hora actual, no contra el día entero
        hasta_real = min(hasta, ahora)

        puntos.append({
            "etiqueta": desde.strftime(formato),
            "actual"  : contar_mensajes(desde, hasta_real),
            "anterior": contar_mensajes(desde - desfase, hasta_real - desfase),
        })

        desde = hasta

    return JsonResponse({"success": True, "puntos": puntos})


# ===========================================================================
# PROBAR CONEXIÓN  (cuando se toca el botón)
# ===========================================================================

@require_GET
def ajax_probar_conexion(request):
    """Intenta conectarse al puerto del receptor y mide cuánto tarda en contestar."""
    inicio = time.perf_counter()

    try:
        conexion = socket.create_connection(("127.0.0.1", PUERTO), timeout=2)
        conexion.close()
    except OSError:
        return JsonResponse({"success": False, "mensaje": "Sin respuesta en el puerto " + str(PUERTO)})

    milisegundos = round((time.perf_counter() - inicio) * 1000, 1)

    return JsonResponse({"success": True, "mensaje": "Respondió en " + numero(milisegundos) + " ms"})
