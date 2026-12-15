"""Nonblocking reads with independent, measurement-only serial/TCP transports."""
import socket


class SerialInput:
    def __init__(self, port, baud):
        import serial
        self.device = serial.Serial(port, baudrate=baud, timeout=0, write_timeout=0.25)

    def read(self):
        return self.device.read(min(self.device.in_waiting, 8192))

    def configure_encoder(self):
        self.device.write(b"P2\nI50\n")

    def close(self):
        self.device.close()


class TcpInput:
    def __init__(self, host, port):
        self.device = socket.create_connection((host, port), timeout=2)
        self.device.setblocking(False)

    def read(self):
        try:
            data = self.device.recv(8192)
        except BlockingIOError:
            return b""
        if not data:
            raise ConnectionError("TCP peer closed")
        return data

    def configure_encoder(self):
        self.device.sendall(b"P2\nI50\n")

    def close(self):
        self.device.close()
