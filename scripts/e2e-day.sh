#!/usr/bin/env bash
# The end-to-end day test (scripts/e2e_day.py), on demand, not in CI.
#
#   scripts/e2e-day.sh            local Vayu (scripts/local.sh up) + local rockwell
#   scripts/e2e-day.sh --only e1  one expert's day only (e1: the clean day; e2..e5 their own)
#   scripts/e2e-day.sh --edges    then the edge cases of docs/sanity-test.md (deny, reschedule,
#                                 take over, missing files, a notice, the app floor, an API key)
#   scripts/e2e-day.sh staging --only e1
#                                 staging + the live rockwell, Vayu's REAL Slack channels (the run's
#                                 posts are deleted at the end); one expert only
#   E2E_KEEP=1 scripts/e2e-day.sh staging --only e1   the same, the posts kept to look at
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

fail() { echo "e2e-day: $*" >&2; exit 2; }

if [[ "${1:-}" == "staging" ]]; then
  # Staging + the live rockwell, posting in Vayu's REAL channels (owner, 2026-12-10: staging is
  # always tested there); the run's posts are deleted at the end. One expert only, so 9 PM
  # never posts a beta tester's day.
  shift
  [[ " $* " == *" --only "* ]] || fail "staging runs one expert's day only: add --only e1 (e1..e5)"
  STAGING="deploy@vayu-staging.carcid.in"
  ROCKWELL_HOST="${ROCKWELL_HOST:-cidaws2}"
  # the staging api container, as the deploy runs it; ssh appends the command's own arguments
  ON_STAGING="cd /srv/vayu && VAYU_TAG=\$(cat .deployed) bash -c 'source infra/lib.sh; compose exec -T api \"\$@\"' _"
  curl -sf -o /dev/null https://vayu-staging.carcid.in/api/v1/health || fail "staging is not up"
  ssh -o ConnectTimeout=10 "$ROCKWELL_HOST" true || fail "can't reach rockwell's server ($ROCKWELL_HOST)"
  # rockwell's real Vayu channels, read from its server (conveyance first: @hisabvayu is asked there)
  CHANNELS=$(ssh "$ROCKWELL_HOST" "grep -E '^VAYU_SLACK_CHANNEL_(CONVEYANCE|ATTENDANCE|INSPECTIONS|ALERTS)=' \
    /home/ubuntu/rvDev/rockwell/.env | sort | cut -d= -f2 | tr -d '\"' | paste -sd, -")
  [[ "$CHANNELS" == *,*,*,* ]] || fail "rockwell's .env doesn't name its 4 Vayu channels"
  # a test Admin of the run's own: a fresh password each run, never printed (it goes in on
  # stdin, with the code that sets it), made inactive when the run ends
  E2E_ADMIN_USER=e2eadmin
  E2E_ADMIN_PASSWORD="$(openssl rand -base64 18 | tr -d '/+=')aA1!"
  admin_py() {   # $1 = True/False: the test Admin active or not; $2 = a new password or ""
    printf 'from apps.accounts.models import User\n'
    printf 'u, _ = User.objects.get_or_create(username="e2eadmin", defaults={"name": "E2E Admin", "role": "admin"})\n'
    printf 'u.role, u.is_active, u.must_change_password = "admin", %s, False\n' "$1"
    [[ -n "${2:-}" ]] && printf 'u.set_password("%s")\n' "$2"
    printf 'u.save()\n'
  }
  # the code (and the password in it) goes in on stdin: never in a command line or a log
  admin_py True "$E2E_ADMIN_PASSWORD" | ssh "$STAGING" "$ON_STAGING" python manage.py shell \
    >/dev/null || fail "couldn't make the test Admin on staging"
  trap 'admin_py False "" | ssh "$STAGING" "$ON_STAGING" python manage.py shell >/dev/null 2>&1' EXIT
  E2E_SLACK_TOKEN=$(cd "$ROCKWELL_DIR" && "$ROCKWELL_PY" -c \
    "from slack_module.constants import SLACK_BOT_TOKEN as t; print(t)" 2>/dev/null | tail -1)
  [[ "$E2E_SLACK_TOKEN" == xoxb-* ]] || fail "could not read rockwell's Slack token"
  export E2E_SLACK_TOKEN E2E_SLACK_CHANNEL="$CHANNELS" E2E_ROCKWELL="http://api.carcid.com"
  export E2E_ADMIN_USER E2E_ADMIN_PASSWORD E2E_VAYU="https://vayu-staging.carcid.in"
  # E2E_KEEP=1 keeps the run's posts so people can look at them (delete them after by hand)
  CLEAN=--clean-up; [[ -n "${E2E_KEEP:-}" ]] && CLEAN=
  "$ROOT/backend/.venv/bin/python" "$ROOT/scripts/e2e_day.py" $CLEAN \
    --backdate "ssh $STAGING $(printf %q "$ON_STAGING") python manage.py e2e_backdate" \
    --eod "ssh $ROCKWELL_HOST docker exec rockwell_web_1 python -m vayu_bridge.eod" "$@"
  exit $?    # the EXIT trap makes the test Admin inactive again
fi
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
