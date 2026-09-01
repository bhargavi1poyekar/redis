import socket

HOST = "127.0.0.1"
PORT = 6380

message = input("Enter client name: ")

with socket.create_connection((HOST, PORT)) as sock:
    sock.sendall(message.encode())

    response = sock.recv(1024)

    print("Server:", response.decode())