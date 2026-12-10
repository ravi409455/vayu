#!/usr/bin/env bash
# The end-to-end day test (scripts/e2e_day.py), on demand, not in CI.
#
#   scripts/e2e-day.sh            local Vayu (scripts/local.sh up) + local rockwell
#   scripts/e2e-day.sh --only e1  one expert's day only (e1: the clean day; e2..e5 their own)
#
# Needs: Vayu running locally (scripts/local.sh up), rockwell running locally from
# ROCKWELL_DIR (default ~/DevSpace/rockwell-vayu) with its .env pointing every Slack post
# at one test channel (CONVEYANCE_SLACK_CHANNEL, VAYU_SLACK_CHANNEL_INSPECTIONS and
# VAYU_SLACK_CHANNEL_ATTENDANCE all the same). Real Google Maps and real Slack: a few paise.
# Writes e2e-report.md; exit 0 = every check passed.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
ROCKWELL_DIR="${ROCKWELL_DIR:-$HOME/DevSpace/rockwell-vayu}"
ROCKWELL_PY="${ROCKWELL_PY:-$HOME/DevSpace/rockwell/.nenv/bin/python}"
ROCKWELL_URL="${ROCKWELL_URL:-http://127.0.0.1:5055}"

if [[ "${1:-}" == "staging" ]]; then
  echo "Staging is not set up for this test: there Vayu talks to the real rockwell, which posts in"
  echo "the real Slack channels. Run it locally (no argument)." >&2
  exit 2
fi

fail() { echo "e2e-day: $*" >&2; exit 2; }
curl -s -o /dev/null http://127.0.0.1:8000/api/v1/health || fail "Vayu is not running: scripts/local.sh up"
# just started: the worker counts as up at its first heartbeat (within 5 minutes)
for _ in $(seq 66); do curl -sf -o /dev/null http://127.0.0.1:8000/api/v1/health && break; sleep 5; done
curl -sf -o /dev/null http://127.0.0.1:8000/api/v1/health || fail "Vayu's worker is not running (scripts/local.sh status)"
curl -s -o /dev/null "$ROCKWELL_URL/" || fail "rockwell is not running at $ROCKWELL_URL"
[[ -f "$ROCKWELL_DIR/.env" ]] || fail "no $ROCKWELL_DIR/.env"

# every rockwell post must go to the one test channel: never the team's real channels
env_of() { grep -E "^$1=" "$ROCKWELL_DIR/.env" | tail -1 | cut -d= -f2- | tr -d '"'"'"; }
CHANNEL=$(env_of CONVEYANCE_SLACK_CHANNEL)
[[ -n "$CHANNEL" ]] || fail "rockwell's .env has no CONVEYANCE_SLACK_CHANNEL (posts would go to the real channel)"
for k in VAYU_SLACK_CHANNEL_INSPECTIONS VAYU_SLACK_CHANNEL_ATTENDANCE; do
  [[ "$(env_of $k)" == "$CHANNEL" ]] || fail "rockwell's $k is not the test channel $CHANNEL"
done

# the bot's token, as rockwell holds it (never printed)
E2E_SLACK_TOKEN=$(cd "$ROCKWELL_DIR" && "$ROCKWELL_PY" -c \
  "from slack_module.constants import SLACK_BOT_TOKEN as t; print(t)" 2>/dev/null | tail -1)
[[ "$E2E_SLACK_TOKEN" == xoxb-* ]] || fail "could not read rockwell's Slack token"

export E2E_SLACK_TOKEN E2E_SLACK_CHANNEL="$CHANNEL" E2E_ROCKWELL="$ROCKWELL_URL"
export DJANGO_SETTINGS_MODULE=vayu.settings.local
# Admin signs in as any local admin (the local password for all: scripts/local.sh)
if [[ -z "${E2E_ADMIN_USER:-}" ]]; then
  E2E_ADMIN_USER=$(uv run --directory backend python manage.py shell -c \
    "from apps.accounts.models import User; print(User.objects.filter(role='admin', is_active=True, username__regex=r'^[a-z]+[0-9]*$').order_by('id').values_list('username', flat=True).first())" 2>/dev/null | tail -1)
fi
export E2E_ADMIN_USER E2E_ADMIN_PASSWORD="${E2E_ADMIN_PASSWORD:-Vayu-local-1}"

BACKDATE="uv run --directory $ROOT/backend python manage.py e2e_backdate"
# rockwell's 9 PM job, exactly as its schedule will run it (its own folder and .env)
EOD="bash -c 'cd \"$ROCKWELL_DIR\" && set -a && . ./.env && set +a && exec \"$ROCKWELL_PY\" -m vayu_bridge.eod \"\$@\"' eod"

exec "$ROOT/backend/.venv/bin/python" "$ROOT/scripts/e2e_day.py" --backdate "$BACKDATE" --eod "$EOD" "$@"
