#!/usr/bin/env bash
# Remote deployment entrypoint. Sent over SSH by the manual GitHub Actions workflow.
set -Eeuo pipefail

readonly REPO_URL="https://github.com/artclass11/AISCALPER.git"
readonly APP_DIR="${HOME}/AISCALPER"

fail() {
  printf 'AISCALPER deploy: %s\n' "$*" >&2
  exit 1
}

command -v git >/dev/null 2>&1 || fail "git is missing. Install git on the Ubuntu VPS first."
command -v docker >/dev/null 2>&1 || fail "Docker Engine is missing. Install Docker Engine and Compose v2 first."
docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 plugin is missing."
docker info >/dev/null 2>&1 || fail "Docker is not running or this SSH user is not allowed to use Docker."

if [[ ! -d "${APP_DIR}/.git" ]]; then
  if [[ -e "$APP_DIR" ]] && [[ -n "$(find "$APP_DIR" -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]]; then
    fail "$APP_DIR exists and is not an empty AISCALPER checkout. Move it aside or choose a clean account home."
  fi
  git clone --depth 1 --branch main "$REPO_URL" "$APP_DIR"
else
  origin="$(git -C "$APP_DIR" remote get-url origin)"
  case "$origin" in
    "$REPO_URL"|"git@github.com:artclass11/AISCALPER.git") ;;
    *) fail "Existing $APP_DIR checkout has an unexpected origin: $origin" ;;
  esac

  if [[ -n "$(git -C "$APP_DIR" status --porcelain --untracked-files=no)" ]]; then
    fail "Tracked changes exist in $APP_DIR. Commit or revert them before deployment."
  fi

  git -C "$APP_DIR" fetch --prune origin main
  git -C "$APP_DIR" checkout main
  git -C "$APP_DIR" pull --ff-only origin main
fi

cd "$APP_DIR"

if [[ ! -f .env ]]; then
  install -m 600 .env.example .env
  printf '\nAISCALPER: created %s/.env from the safe template.\n' "$APP_DIR"
  printf 'Edit that file on the VPS with Alpaca PAPER credentials and a generated Fernet key, then run the Deploy workflow again.\n'
  exit 20
fi

chmod 600 .env

for name in APCA_API_KEY_ID APCA_API_SECRET_KEY AISCALPER_STATE_KEY; do
  grep -Eq "^\${name}=.+" .env || fail "$name is missing or empty in $APP_DIR/.env."
done

if grep -Eq '^(APCA_API_KEY_ID=YOUR_ALPACA_PAPER_KEY|APCA_API_SECRET_KEY=YOUR_ALPACA_PAPER_SECRET|AISCALPER_STATE_KEY=PASTE_GENERATED_FERNET_KEY)$' .env; then
  fail "The .env template still contains placeholder values. Add Alpaca PAPER credentials and a Fernet key on the VPS."
fi

docker compose config --quiet
docker compose build --pull

# Validate the Fernet key inside the built application image without printing it.
docker compose run --rm --no-deps aiscalper python -c \
  'import os; from cryptography.fernet import Fernet; Fernet(os.environ["AISCALPER_STATE_KEY"].encode()); print("AISCALPER encryption key: valid")'

docker compose up -d --remove-orphans

healthy=0
for _ in $(seq 1 36); do
  if docker compose exec -T aiscalper python -c \
    'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8080/health", timeout=3).read()' \
    >/dev/null 2>&1; then
    healthy=1
    break
  fi
  sleep 5
done

if [[ "$healthy" -ne 1 ]]; then
  docker compose ps
  fail "Container did not pass its health endpoint within 3 minutes. Inspect with: cd $APP_DIR && docker compose logs --tail=100 aiscalper"
fi

printf '\nAISCALPER deployment completed.\n'
printf 'Revision: '
git rev-parse --short HEAD
printf 'Health response: '
docker compose exec -T aiscalper python -c \
  'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:8080/health", timeout=3).read().decode())'
docker compose ps
