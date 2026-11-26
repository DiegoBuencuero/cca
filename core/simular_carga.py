"""
Simulador de carga para probar el dashboard.

Manda transferencias al receptor oscilando entre 70 y 120 por segundo.
Ejecutar desde la carpeta de manage.py, con el receptor levantado:
    python simular_carga.py

Cortar con Ctrl+C.
"""
import math
import random
import socket
import sys
import time
from datetime import datetime

HOST = "127.0.0.1"
PUERTO = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
TPS_MINIMO = 70
TPS_MAXIMO = 120
PERIODO_S = 30


def tasa_objetivo(segundos):
    """Sube y baja suave entre el mínimo y el máximo, con un poco de ruido."""
    centro = (TPS_MINIMO + TPS_MAXIMO) / 2
    amplitud = (TPS_MAXIMO - TPS_MINIMO) / 2 - 2
    onda = math.sin(2 * math.pi * segundos / PERIODO_S)
    return centro + amplitud * onda + random.uniform(-2, 2)


def main():
    conexion = socket.create_connection((HOST, PUERTO))
    respuestas = conexion.makefile("rb")

    inicio = time.time()
    corrida = datetime.now().strftime("%d%H%M%S")    # día+hora de arranque: cambia en cada corrida
    proximo = inicio
    numero = 0
    errores = 0

    print(f"Enviando a {HOST}:{PUERTO}. Cortar con Ctrl+C")
    try:
        while True:
            numero += 1
            fecha = datetime.now().strftime("%Y%m%d%H%M%S")
            mensaje = f"TRF|S{corrida}{numero:07d}|001|002|1000|{fecha}\n"
            conexion.sendall(mensaje.encode())

            if respuestas.readline().strip() != b"OK":
                errores += 1

            proximo += 1 / tasa_objetivo(time.time() - inicio)
            espera = proximo - time.time()
            if espera > 0:
                time.sleep(espera)
    except KeyboardInterrupt:
        print(f"\nEnviados: {numero}. Con error: {errores}")
    finally:
        conexion.close()


if __name__ == "__main__":
    main()
