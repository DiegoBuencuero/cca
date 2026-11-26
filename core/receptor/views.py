"""
RECEPTOR TCP DE CCA

Qué hace, en orden:
    1. Escucha en el puerto 5000.
    2. Cuando un emisor se conecta, lee lo que manda, línea por línea.
    3. Cada línea es un mensaje. Lo graba en la tabla Mensaje.
    4. Le contesta al emisor: OK si se grabó, ERROR si no.
    5. Si algo falla, lo anota en el log y en la tabla ErrorRecepcion.
    6. Cada 2 segundos escribe estado_receptor.txt para que el panel sepa que está vivo.

Se arranca con:
    python arrancar_receptor.py
"""
import json
import logging
import os
import signal
import socketserver
import sys
import threading
import time
from datetime import datetime
from logging.handlers import RotatingFileHandler

from django.conf import settings
from django.db import close_old_connections, connection
from django.utils import timezone

from receptor.models import ErrorRecepcion, Mensaje


# ===========================================================================
# CONFIGURACIÓN  (después pasa a settings.py)
# ===========================================================================

HOST            = "0.0.0.0"                 # acepta conexiones de cualquier máquina
PUERTO          = 5000
CADA_CUANTO_S   = 2                         # cada cuántos segundos se escribe el estado
SIN_SENAL_S     = 10                        # sin estado en este tiempo = receptor caído
ARCHIVO_ESTADO  = str(settings.BASE_DIR / "estado_receptor.txt")
ARCHIVO_LOG     = str(settings.BASE_DIR / "errores_receptor.log")
CAMPOS          = 6                         # TIPO|ID|ORIGEN|DESTINO|MONTO|FECHA
FORMATO_FECHA   = "%Y%m%d%H%M%S"

HORA_INICIO = time.time()

# Emisores conectados ahora. Lo usan varios hilos a la vez,
# por eso se toca siempre con el candado puesto.
conectados = {}
candado    = threading.Lock()

log = logging.getLogger("receptor")


# ===========================================================================
# PASO 1: ESCUCHAR EL PUERTO Y ATENDER A CADA EMISOR
# ===========================================================================

class Emisor(socketserver.StreamRequestHandler):
    """Se crea uno por cada emisor que se conecta, y vive mientras siga conectado."""

    def handle(self):
        ip    = self.client_address[0]
        datos = {"ip": ip, "desde": time.time(), "ultimo": time.time(), "mensajes": 0}

        with candado:
            conectados[self.client_address] = datos
        log.info("Conectado: %s", ip)

        try:
            # Lee del cable, línea por línea, hasta que el emisor corta
            for linea in self.rfile:
                datos["mensajes"] += 1
                datos["ultimo"]    = time.time()
                self.procesar(ip, linea)
        finally:
            with candado:
                del conectados[self.client_address]
            connection.close()
            log.info("Desconectado: %s", ip)

    def procesar(self, ip, linea):
        """Paso 2 a 4: limpia la línea, la graba y contesta."""
        texto = linea.decode("utf-8", errors="replace").strip()
        if texto == "":
            return

        # Si el emisor estuvo conectado mucho tiempo, la conexión a la base
        # puede haberse cortado. Esto la renueva si hace falta.
        close_old_connections()

        try:
            grabar_mensaje(texto)
            self.contestar("OK")
        except Exception as error:
            registrar_error(ip, texto, error)
            self.contestar("ERROR")

    def contestar(self, respuesta):
        """Paso 4: le manda OK o ERROR al emisor."""
        try:
            self.wfile.write((respuesta + "\n").encode())
        except OSError:
            pass    # el emisor ya cortó; no hay a quién contestarle


# ===========================================================================
# PASO 3: GRABAR EL MENSAJE EN LA BASE
# ===========================================================================

def grabar_mensaje(texto):
    """
    Recibe:  TRF|TXN001|BCI|SAN|150000|20261101134800
    Graba una fila en la tabla Mensaje.
    Si el mensaje viene mal, lanza un error y no graba nada.
    """
    partes = texto.split("|")

    if len(partes) != CAMPOS:
        raise ValueError("llegaron " + str(len(partes)) + " campos y se esperaban " + str(CAMPOS))

    tipo           = partes[0]
    id_transaccion = partes[1]
    origen         = partes[2]
    destino        = partes[3]
    monto          = int(partes[4])                                  # error si no es número
    fecha_hora     = datetime.strptime(partes[5], FORMATO_FECHA)     # error si la fecha está mal

    # Si el emisor reintenta un mensaje que ya grabamos, no se duplica.
    # Se contesta OK igual, porque el mensaje está guardado.
    if Mensaje.objects.filter(id_transaccion=id_transaccion).exists():
        log.info("Repetido, no se graba de nuevo: %s", id_transaccion)
        return

    Mensaje.objects.create(
        tipo              = tipo,
        id_transaccion    = id_transaccion,
        origen            = origen,
        destino           = destino,
        monto             = monto,
        fecha_hora_origen = timezone.make_aware(fecha_hora),
        contenido         = texto,
    )


# ===========================================================================
# PASO 5: ANOTAR LOS ERRORES
# ===========================================================================

def registrar_error(ip, texto, error):
    """Anota el error en el archivo de log y en la tabla ErrorRecepcion."""
    if isinstance(error, ValueError):
        tipo = "formato"            # el mensaje vino mal armado
    elif "django.db" in type(error).__module__:
        tipo = "base"               # la base no pudo grabar
    else:
        tipo = "otro"

    # Primero el archivo: si la base está caída, al menos queda acá
    log.error("%s | %s | %s | %s", ip, tipo, error, texto)

    try:
        ErrorRecepcion.objects.create(ip=ip, tipo=tipo, detalle=str(error)[:255], contenido=texto)
    except Exception as error_base:
        log.error("Tampoco se pudo grabar el error en la tabla: %s", error_base)


# ===========================================================================
# PASO 6: ESTADO DEL RECEPTOR  (el panel lo lee para pintar el semáforo)
# ===========================================================================

def escribir_estado():
    """Corre aparte, para siempre. Cada 2 segundos anota que el receptor está vivo."""
    anteriores = {}

    while True:
        lista = []
        with candado:
            for clave, datos in conectados.items():
                nuevos = datos["mensajes"] - anteriores.get(clave, datos["mensajes"])
                anteriores[clave] = datos["mensajes"]
                lista.append({
                    "ip"    : datos["ip"],
                    "desde" : datos["desde"],
                    "ultimo": datos["ultimo"],
                    "msg_s" : round(nuevos / CADA_CUANTO_S, 1),
                })

        estado = {"latido": time.time(), "inicio": HORA_INICIO, "conexiones": lista}

        try:
            # Se escribe en un archivo temporal y después se renombra.
            # Así el panel nunca lee un archivo escrito a la mitad.
            archivo = open(ARCHIVO_ESTADO + ".tmp", "w")
            json.dump(estado, archivo)
            archivo.close()
            os.replace(ARCHIVO_ESTADO + ".tmp", ARCHIVO_ESTADO)
        except Exception as error:
            log.error("No se pudo escribir el estado: %s", error)

        time.sleep(CADA_CUANTO_S)


# Las dos funciones de abajo las usa el panel (monitoreo/views.py)

def leer_control():
    """Devuelve lo que escribió el receptor, o None si no hay nada."""
    try:
        archivo = open(ARCHIVO_ESTADO)
        estado  = json.load(archivo)
        archivo.close()
    except (FileNotFoundError, ValueError):
        return None
    return estado


def esta_operativo(estado):
    """True si el receptor escribió su estado hace menos de 10 segundos."""
    if estado is None:
        return False
    return time.time() - estado["latido"] < SIN_SENAL_S


# ===========================================================================
# ARRANQUE  (lo llama arrancar_receptor.py)
# ===========================================================================

def configurar_log():
    """Errores al archivo errores_receptor.log; todo lo demás a la pantalla."""
    formato = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    # Cuando el archivo llega a 10 MB empieza otro; guarda los últimos 5
    archivo = RotatingFileHandler(ARCHIVO_LOG, maxBytes=10_000_000, backupCount=5, encoding="utf-8")
    archivo.setLevel(logging.ERROR)
    archivo.setFormatter(formato)

    pantalla = logging.StreamHandler(sys.stdout)
    pantalla.setFormatter(formato)

    log.setLevel(logging.INFO)
    log.addHandler(archivo)
    log.addHandler(pantalla)


def detener(senal, marco):
    """Cuando el sistema pide apagar el servicio, se sale igual que con Ctrl+C."""
    raise KeyboardInterrupt


def main():
    configurar_log()
    signal.signal(signal.SIGTERM, detener)

    socketserver.ThreadingTCPServer.allow_reuse_address = True   # reiniciar sin esperar el puerto
    socketserver.ThreadingTCPServer.daemon_threads      = True   # al salir, corta todas las conexiones
    servidor = socketserver.ThreadingTCPServer((HOST, PUERTO), Emisor)

    threading.Thread(target=escribir_estado, daemon=True).start()

    log.info("Receptor escuchando en %s:%s", HOST, PUERTO)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        log.info("Receptor detenido")
    finally:
        servidor.server_close()