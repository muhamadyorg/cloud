#!/usr/bin/env bash
# cloud.sh — CloudVault avtomatik o'rnatish va ishga tushirish skripti
# Foydalanish: bash cloud.sh
# Yoki: curl -fsSL https://raw.githubusercontent.com/muhamadyorg/cloud/main/cloud.sh | bash

set -e

REPO_URL="https://github.com/muhamadyorg/cloud"
APP_DIR="$HOME/cloudvault"
CONTAINER_NAME="cloudvault"
IMAGE_NAME="cloudvault:latest"
DATA_DIR="$HOME/cloudvault-data"
DB_CONTAINER="cloudvault-db"
DB_PASSWORD="cvpassword$(openssl rand -hex 4 2>/dev/null || echo 'secret')"
DB_NAME="cloudvault"
PORT="${PORT:-8080}"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
log() { echo -e "${GREEN}[CloudVault]${NC} $1"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
err() { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }

echo ""
echo -e "${BLUE}╔════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║         CloudVault o'rnatuvchi         ║${NC}"
echo -e "${BLUE}╚════════════════════════════════════════╝${NC}"
echo ""

# Docker tekshirish
if ! command -v docker &>/dev/null; then
  log "Docker o'rnatilmoqda..."
  curl -fsSL https://get.docker.com | sh
  sudo usermod -aG docker "$USER"
  warn "Docker guruhiga qo'shildingiz. Keyingi marta sudo talab etilmaydi."
fi

log "Docker versiyasi: $(docker --version)"

# Repo klonlash
if [ -d "$APP_DIR" ]; then
  log "Mavjud papka yangilanmoqda..."
  cd "$APP_DIR" && git pull origin main 2>/dev/null || warn "git pull muvaffaqiyatsiz — mavjud kod ishlatiladi"
else
  log "Repo klonlanmoqda: $REPO_URL"
  git clone "$REPO_URL" "$APP_DIR" 2>/dev/null || {
    warn "git clone muvaffaqiyatsiz — local fayllar ishlatiladi"
    mkdir -p "$APP_DIR"
    cp -r "$(dirname "$0")"/* "$APP_DIR"/ 2>/dev/null || true
  }
fi

cd "$APP_DIR"

# Ma'lumotlar papkasi
mkdir -p "$DATA_DIR/uploads" "$DATA_DIR/postgres"

# Eski konteynerlarni to'xtatish
log "Eski konteynerlar to'xtatilmoqda..."
docker stop "$CONTAINER_NAME" 2>/dev/null || true
docker rm "$CONTAINER_NAME" 2>/dev/null || true
docker stop "$DB_CONTAINER" 2>/dev/null || true

# PostgreSQL konteyneri
log "PostgreSQL ishga tushirilmoqda..."
if ! docker ps -a --format '{{.Names}}' | grep -q "^${DB_CONTAINER}$"; then
  docker run -d \
    --name "$DB_CONTAINER" \
    --restart unless-stopped \
    -e POSTGRES_DB="$DB_NAME" \
    -e POSTGRES_USER="cloudvault" \
    -e POSTGRES_PASSWORD="$DB_PASSWORD" \
    -v "$DATA_DIR/postgres:/var/lib/postgresql/data" \
    postgres:15-alpine
  log "PostgreSQL yaratildi"
  sleep 3
else
  docker start "$DB_CONTAINER" 2>/dev/null || true
  log "Mavjud PostgreSQL ishga tushirildi"
fi

DATABASE_URL="postgresql://cloudvault:${DB_PASSWORD}@${DB_CONTAINER}:5432/${DB_NAME}"

# Docker image yaratish
log "Docker image yaratilmoqda..."
docker build -t "$IMAGE_NAME" -f Dockerfile . || err "Docker build muvaffaqiyatsiz"

# Konteyner ishga tushirish
log "CloudVault ishga tushirilmoqda port $PORT..."
docker run -d \
  --name "$CONTAINER_NAME" \
  --restart unless-stopped \
  --link "$DB_CONTAINER:cloudvault-db" \
  -p "$PORT:8080" \
  -e DATABASE_URL="$DATABASE_URL" \
  -e UPLOAD_DIR=/data/uploads \
  -v "$DATA_DIR/uploads:/data/uploads" \
  "$IMAGE_NAME"

sleep 2

# Tekshirish
if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER_NAME}$"; then
  echo ""
  echo -e "${GREEN}╔════════════════════════════════════════╗${NC}"
  echo -e "${GREEN}║       CloudVault muvaffaqiyatli!       ║${NC}"
  echo -e "${GREEN}╚════════════════════════════════════════╝${NC}"
  echo ""
  echo -e "  URL      : ${BLUE}http://localhost:${PORT}${NC}"
  echo -e "  Login    : ${YELLOW}admin${NC}"
  echo -e "  Parol    : ${YELLOW}admin123${NC}"
  echo -e "  Ma'lumot : $DATA_DIR"
  echo ""
  echo -e "  Loglarni ko'rish : ${BLUE}docker logs -f $CONTAINER_NAME${NC}"
  echo -e "  To'xtatish       : ${BLUE}docker stop $CONTAINER_NAME${NC}"
  echo ""
else
  err "Konteyner ishga tushmadi. docker logs $CONTAINER_NAME"
fi
