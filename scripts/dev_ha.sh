#!/usr/bin/env sh
# Start a local Home Assistant from the project venv with this integration
# mounted, for manual testing. State lives in .ha-config/ (ignored by git),
# so appliances and files you add survive restarts. Delete that folder to
# start over.
#
#   scripts/dev_ha.sh            # http://localhost:8124
#   PORT=8200 scripts/dev_ha.sh
#
# The server listens on 127.0.0.1 only, so it is reachable from this machine
# alone. First run: open the URL and create an account in the onboarding
# screens, then Settings > Devices & services > Add integration > Appliance
# Binder.
set -eu

cd "$(dirname "$0")/.."
PORT="${PORT:-8124}"
CONFIG="$PWD/.ha-config"
PY=.venv/bin/python

if [ ! -x .venv/bin/hass ]; then
  echo "No .venv/bin/hass. Run: uv sync --group dev --group live" >&2
  exit 1
fi
if ! $PY -c "import hassil, haffmpeg, numpy" 2>/dev/null; then
  echo "Missing the live dependency group. Run: uv sync --group dev --group live" >&2
  exit 1
fi
# Two voice libraries only build from source; stand in for them if absent.
if ! $PY -c "import pymicro_vad, pyspeex_noise" 2>/dev/null; then
  export PYTHONPATH="$PWD/scripts/dev_stubs${PYTHONPATH:+:$PYTHONPATH}"
fi

mkdir -p "$CONFIG/media" "$CONFIG/.storage"
ln -sfn "$PWD/custom_components" "$CONFIG/custom_components"

if [ ! -f "$CONFIG/configuration.yaml" ]; then
  cat > "$CONFIG/configuration.yaml" <<YAML
# Local Home Assistant for manual testing of Appliance Binder.
# The http settings live in .storage/http (written by scripts/dev_ha.sh);
# Home Assistant 2026.12 no longer takes them from YAML without confirmation.
homeassistant:
  name: Appliance Binder dev
  media_dirs:
    local: $CONFIG/media
frontend:
config:
api:
websocket_api:
history:
logbook:
mobile_app:
my:
logger:
  default: warning
  logs:
    custom_components.appliance_binder: debug
YAML
fi

# Bind to localhost on the chosen port. Written as the stable config so no
# in-app confirmation is needed.
if [ ! -f "$CONFIG/.storage/http" ]; then
  $PY - "$CONFIG/.storage/http" "$PORT" <<'PYEOF'
import json, sys
from datetime import UTC, datetime
path, port = sys.argv[1], int(sys.argv[2])
stable = {
    "server_host": ["127.0.0.1"],
    "server_port": port,
    "cors_allowed_origins": ["https://cast.home-assistant.io"],
    "login_attempts_threshold": -1,
    "ip_ban_enabled": True,
    "ssl_profile": "intermediate_v6",
    "use_x_frame_options": True,
    "ssl_peer_certificate_remote": False,
    "created_at": datetime.now(UTC).isoformat(),
    "error": None,
    "error_message": None,
}
json.dump({"version": 3, "minor_version": 2, "key": "http",
           "data": {"stable": stable, "pending": None, "yaml_migration_done": True}},
          open(path, "w"), indent=2)
PYEOF
fi

echo "Home Assistant on http://localhost:$PORT  (config: $CONFIG)"
# --skip-pip: uv venvs have no pip, and every requirement comes from the
# dev and live dependency groups.
exec .venv/bin/hass -c "$CONFIG" --skip-pip
