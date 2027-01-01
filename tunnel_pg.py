#!/usr/bin/env python3
"""
Tunnel TCP local → servidor via SSH exec+nc.
Escuta em 127.0.0.1:PORTA_LOCAL e encaminha cada conexão para
o Postgres do servidor via `ssh admin@servidor nc IP_PG 5432`.

Uso: python tunnel_pg.py [porta_local]   (padrão: 5555)
"""

import socket
import subprocess
import threading
import sys
import signal
import os

SERVIDOR    = "admin@100.113.170.67"
CHAVE       = os.path.expanduser("~/.ssh/id_ed25519")
CONTAINER   = "pub-tcc-pipeline-1"   # container na rede Docker com acesso ao Postgres
PG_HOST     = "pub-coldstart-postgres-1"
PG_PORTA    = 5432
PORTA_LOCAL = int(sys.argv[1]) if len(sys.argv) > 1 else 5555


def _pipe_sock_to_pipe(sock, fd_write):
    try:
        while True:
            dados = sock.recv(4096)
            if not dados:
                break
            os.write(fd_write, dados)
    except Exception:
        pass
    finally:
        try: os.close(fd_write)
        except Exception: pass


def _pipe_pipe_to_sock(fd_read, sock):
    try:
        while True:
            dados = os.read(fd_read, 4096)
            if not dados:
                break
            sock.sendall(dados)
    except Exception:
        pass
    finally:
        try: sock.close()
        except Exception: pass


_PROXY_REMOTO_SRC = (
    "import socket,sys,threading\n"
    "s=socket.socket();s.connect(('{host}',{port}))\n"
    "s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)\n"
    "def cp(r,w,flush=None):\n"
    "  try:\n"
    "    while True:\n"
    "      d=r(4096)\n"
    "      if not d:break\n"
    "      w(d)\n"
    "      if flush:flush()\n"
    "  except:pass\n"
    "  finally:\n"
    "    try:s.close()\n"
    "    except:pass\n"
    "threading.Thread(target=cp,args=(sys.stdin.buffer.read1,s.send),daemon=True).start()\n"
    "cp(s.recv,sys.stdout.buffer.write,sys.stdout.buffer.flush)\n"
).format(host=PG_HOST, port=PG_PORTA)

# Hex-encoda o proxy para evitar conflitos de aspas no shell remoto
_PROXY_HEX = _PROXY_REMOTO_SRC.encode().hex()
# O comando remoto decodifica o hex e executa — sem aspas simples no payload
_CMD_REMOTO = f"python3 -c \"exec(bytes.fromhex('{_PROXY_HEX}').decode())\""


def _handle(cliente_sock):
    proc = subprocess.Popen(
        ["ssh", "-i", CHAVE, "-o", "BatchMode=yes",
         "-o", "StrictHostKeyChecking=no",
         "-o", "ServerAliveInterval=30",
         SERVIDOR, f"docker exec -i {CONTAINER} {_CMD_REMOTO}"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    # dup() garante FDs estáveis: quando o SO reutiliza o FD original para um
    # novo Popen(), o os.close() do thread antigo não fecha o stdin errado.
    fd_in  = os.dup(proc.stdin.fileno())
    fd_out = os.dup(proc.stdout.fileno())
    proc.stdin.close()   # libera o FD original; fd_in ainda mantém o pipe aberto
    proc.stdout.close()  # idem
    t1 = threading.Thread(target=_pipe_sock_to_pipe, args=(cliente_sock, fd_in),  daemon=True)
    t2 = threading.Thread(target=_pipe_pipe_to_sock, args=(fd_out, cliente_sock), daemon=True)
    t1.start(); t2.start()
    proc.wait()


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", PORTA_LOCAL))
    srv.listen(32)
    print(f"Tunnel ativo: 127.0.0.1:{PORTA_LOCAL} → {SERVIDOR}/{CONTAINER} → {PG_HOST}:{PG_PORTA}")

    signal.signal(signal.SIGTERM, lambda *_: (srv.close(), sys.exit(0)))
    signal.signal(signal.SIGINT,  lambda *_: (srv.close(), sys.exit(0)))

    while True:
        try:
            cli, _ = srv.accept()
        except OSError:
            break
        threading.Thread(target=_handle, args=(cli,), daemon=True).start()


if __name__ == "__main__":
    main()
