#!/usr/bin/env bash
# Roda o pipeline localmente em paralelo com o servidor.
# Conecta ao banco do servidor via tunnel_pg.py (SSH + docker exec) e usa 30 workers (Ryzen 7950X3D).
# Pré-requisito (uma vez): secret-tool store --label="TCC Boost - PostgreSQL" service tcc-boost username coldstart
# Uso: ./boost-local.sh
set -euo pipefail

PORTA_TUNNEL=5555
CONFIG="configuracao-local-boost.yaml"
TUNNEL_PID=""
EXECUTAR_PID=""

VERDE="\033[32m"; VERMELHO="\033[31m"; AMARELO="\033[33m"; RESET="\033[0m"

encerrar() {
  echo -e "\n${AMARELO}Encerrando...${RESET}"
  # Sinaliza o pipeline para salvar o buffer antes de sair (SIGTERM -> handler Python)
  if [[ -n "$EXECUTAR_PID" ]] && kill -0 "$EXECUTAR_PID" 2>/dev/null; then
    echo "Aguardando pipeline salvar buffer pendente..."
    kill -TERM "$EXECUTAR_PID" 2>/dev/null || true
    wait "$EXECUTAR_PID" 2>/dev/null || true
  fi
  if [[ -n "$TUNNEL_PID" ]] && kill -0 "$TUNNEL_PID" 2>/dev/null; then
    kill "$TUNNEL_PID"
    wait "$TUNNEL_PID" 2>/dev/null || true
    echo -e "${VERDE}Tunnel encerrado.${RESET}"
  fi
}
trap encerrar EXIT INT TERM

cd "$(dirname "$0")"

# Recupera senha do GNOME Keyring e remove espaços/quebras de linha extras
PG_SENHA="$(secret-tool lookup service tcc-boost username coldstart 2>/dev/null | tr -d '[:space:]' || true)"
if [[ -z "$PG_SENHA" ]]; then
  echo -e "${VERMELHO}ERRO: senha não encontrada no keyring.${RESET}"
  echo "Execute uma vez antes de usar:"
  echo "  secret-tool store --label='TCC Boost - PostgreSQL' service tcc-boost username coldstart"
  exit 1
fi

echo -e "${VERDE}=== TCC Boost Local ===${RESET}"
echo "Abrindo tunnel para o banco do servidor (via SSH + docker exec)..."

python3 tunnel_pg.py "$PORTA_TUNNEL" &
TUNNEL_PID=$!

# Aguarda o tunnel abrir (até 30 segundos)
echo -n "Aguardando conexão"
for i in $(seq 1 30); do
  if PGPASSWORD="$PG_SENHA" pg_isready -h 127.0.0.1 -p "$PORTA_TUNNEL" -U coldstart -d coldstart -q 2>/dev/null; then
    echo -e "\n${VERDE}Banco acessível (tunnel porta ${PORTA_TUNNEL}).${RESET}"
    break
  fi
  if ! kill -0 "$TUNNEL_PID" 2>/dev/null; then
    echo -e "\n${VERMELHO}ERRO: tunnel_pg.py encerrou prematuramente.${RESET}"
    exit 1
  fi
  if [[ $i -eq 30 ]]; then
    echo -e "\n${VERMELHO}ERRO: banco inacessível após 30s. Verifique o servidor e o tunnel.${RESET}"
    exit 1
  fi
  echo -n "."
  sleep 1
done

echo -e "Iniciando pipeline com 30 workers (Ryzen 7950X3D)...\n"
export TCC_PG_SENHA="$PG_SENHA"
python3 executar.py --config "$CONFIG" &
EXECUTAR_PID=$!
wait "$EXECUTAR_PID"
