#!/usr/bin/env bash
# Gestion de l'app Parcours Club Vélo
# Usage: ./app.sh {start|stop|restart|status|logs}

set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_FILE="/tmp/parcours-club.log"
PID_FILE="/tmp/parcours-club.pid"
URL="http://localhost:8080"

log() { echo "[parcours] $*"; }

is_running() {
  if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    return 0
  fi
  return 1
}

start() {
  if is_running; then
    log "Déjà en cours (PID $(cat "$PID_FILE"))"
    log "URL: $URL"
    return 0
  fi

  log "Démarrage de l'app…"

  # Vérifier PostgreSQL
  if ! pg_isready -h localhost -p 5432 >/dev/null 2>&1; then
    log "PostgreSQL n'est pas démarré, tentative de démarrage…"
    sudo service postgresql start >/dev/null 2>&1 || true
    sleep 2
  fi

  # Migrations (silencieux si déjà à jour)
  cd "$APP_DIR"
  bash tools/uv.sh run --all-packages python -m cli migrations >/dev/null 2>&1 || true

  # Lancer en arrière-plan
  nohup mistral apps dev --no-open > "$LOG_FILE" 2>&1 &
  echo $! > "$PID_FILE"

  # Attendre que le serveur réponde
  log "Attente du démarrage…"
  for i in $(seq 1 30); do
    if curl -s -o /dev/null "$URL" 2>/dev/null; then
      log "✅ App démarrée !"
      log "🌐 Ouvre : $URL"
      return 0
    fi
    sleep 1
  done

  log "⚠ Le serveur met du temps à démarrer. Logs: $LOG_FILE"
}

stop() {
  if ! is_running; then
    log "L'app n'est pas en cours d'exécution."
    # Nettoyer au cas où
    pkill -f "mistral apps dev" 2>/dev/null || true
    rm -f "$PID_FILE"
    return 0
  fi

  log "Arrêt de l'app…"
  kill "$(cat "$PID_FILE")" 2>/dev/null || true
  pkill -f "mistral apps dev" 2>/dev/null || true
  pkill -f "vite" 2>/dev/null || true
  pkill -f "uvicorn" 2>/dev/null || true
  rm -f "$PID_FILE"
  log "✅ App arrêtée."
}

status() {
  if is_running; then
    log "✅ En cours (PID $(cat "$PID_FILE"))"
    log "🌐 URL: $URL"
    if curl -s -o /dev/null "$URL" 2>/dev/null; then
      log "   Le serveur répond correctement."
    else
      log "   ⚠ Le serveur ne répond pas encore."
    fi
  else
    log "⏹ Arrêtée."
  fi
}

logs() {
  if [ -f "$LOG_FILE" ]; then
    tail -f "$LOG_FILE"
  else
    log "Aucun log trouvé. Lance l'app d'abord."
  fi
}

case "${1:-}" in
  start)   start ;;
  stop)    stop ;;
  restart) stop; sleep 2; start ;;
  status)  status ;;
  logs)    logs ;;
  *)
    echo "Usage: $0 {start|stop|restart|status|logs}"
    echo ""
    echo "Commandes:"
    echo "  start   - Lance l'app en arrière-plan"
    echo "  stop    - Arrête l'app"
    echo "  restart - Redémarre l'app"
    echo "  status  - Vérifie si l'app tourne"
    echo "  logs    - Suit les logs en temps réel"
    exit 1
    ;;
esac
