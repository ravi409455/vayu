#!/usr/bin/env bash
# The sanity test before a release (docs/sanity-test.md), on staging, never in CI.
#
#   scripts/sanity.sh              CI status, the day test + edge cases (real Slack channels, the
#                                  run's posts deleted), the look sheet; writes the run sheet
#                                  docs/sanity-runs/<date>.md with the automatic results filled in
#   scripts/sanity.sh phone        the phone part's test experts and leads (logins in .sanity-phone)
#   scripts/sanity.sh phone-done   deletes them again: bookings, notice, Slack posts; experts inactive
#
# Each run makes its own test people and bookings (no reseed: beta data stays). Test logins get a
# fresh password each run, never printed, and are made inactive when the run ends.
# Costs: real Google Maps for about 10 check-ins (a few paise). Takes about 15 minutes.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
STAGING="deploy@vayu-staging.carcid.in"
ROCKWELL_HOST="${ROCKWELL_HOST:-cidaws2}"
ROCKWELL_DIR="${ROCKWELL_DIR:-$HOME/DevSpace/rockwell-vayu}"
ROCKWELL_PY="${ROCKWELL_PY:-$HOME/DevSpace/rockwell/.nenv/bin/python}"
ON_STAGING="cd /srv/vayu && VAYU_TAG=\$(cat .deployed) bash -c 'source infra/lib.sh; compose exec -T api \"\$@\"' _"
PY="$ROOT/backend/.venv/bin/python"
fail() { echo "sanity: $*" >&2; exit 2; }

curl -sf -o /dev/null https://vayu-staging.carcid.in/api/v1/health || fail "staging is not up (Actions → staging up)"

# A test login on staging: $1 username, $2 role, $3 True/False active, $4 new password or "".
# The code (and the password in it) goes in on stdin: never in a command line or a log.
staging_user() {
  { printf 'from apps.accounts.models import User\n'
    printf 'u, _ = User.objects.get_or_create(username="%s", defaults={"name": "%s", "role": "%s"})\n' \
      "$1" "Sanity ${1#e2e}" "$2"
    printf 'u.role, u.is_active, u.must_change_password = "%s", %s, False\n' "$2" "$3"
    [[ -n "${4:-}" ]] && printf 'u.set_password("%s")\n' "$4"
    printf 'u.save()\n'; } | ssh "$STAGING" "$ON_STAGING" python manage.py shell >/dev/null \
    || fail "couldn't set the test login $1 on staging"
}
newpw() { echo "$(openssl rand -base64 18 | tr -d '/+=')aA1!"; }

# what the phone scripts need: a test Admin, rockwell's Slack token and Vayu's real channels
slack_env() {
  E2E_SLACK_TOKEN=$(cd "$ROCKWELL_DIR" && "$ROCKWELL_PY" -c \
    "from slack_module.constants import SLACK_BOT_TOKEN as t; print(t)" 2>/dev/null | tail -1)
  [[ "$E2E_SLACK_TOKEN" == xoxb-* ]] || fail "could not read rockwell's Slack token"
  E2E_SLACK_CHANNEL=$(ssh "$ROCKWELL_HOST" "grep -E '^VAYU_SLACK_CHANNEL_(CONVEYANCE|ATTENDANCE|INSPECTIONS|ALERTS)=' \
    /home/ubuntu/rvDev/rockwell/.env | sort | cut -d= -f2 | tr -d '\"' | paste -sd, -")
  export E2E_SLACK_TOKEN E2E_SLACK_CHANNEL E2E_VAYU="https://vayu-staging.carcid.in"
}
with_admin() {   # runs "$@" with a test Admin signed in; the Admin is made inactive after. Its own
  # login (not the day test's e2eadmin), so the phone part can be set up while the day test runs
  E2E_ADMIN_USER=e2ephoneadmin E2E_ADMIN_PASSWORD="$(newpw)"
  export E2E_ADMIN_USER E2E_ADMIN_PASSWORD
  staging_user e2ephoneadmin admin True "$E2E_ADMIN_PASSWORD"
  trap 'staging_user e2ephoneadmin admin False ""' EXIT
  "$@"
}

case "${1:-}" in
  phone)
    slack_env
    umask 077
    PHONE_PW=$(newpw) EMU_PW=$(newpw)
    staging_user e2ephone expert True "$PHONE_PW"
    staging_user e2eemu expert True "$EMU_PW"
    staging_user e2esanops ops True "$(newpw)"     # owns the leads; nobody signs in as it
    printf '{"logins": {"e2ephone": "%s", "e2eemu": "%s"}}\n' "$PHONE_PW" "$EMU_PW" > .sanity-phone
    with_admin "$PY" scripts/sanity_phone.py setup
    exit 0 ;;
  phone-done)
    [[ -f .sanity-phone ]] || fail "no phone run to clean up (.sanity-phone is missing)"
    slack_env
    with_admin "$PY" scripts/sanity_phone.py done
    exit 0 ;;
  "") ;;
  *) fail "unknown step '$1' (none, phone or phone-done)" ;;
esac

DAY=$(date +%F)
SHEET="docs/sanity-runs/$DAY.md"
COMMIT=$(git rev-parse --short origin/main)

echo "== A. CI on main ($COMMIT)"
CI=$(gh run list --branch main --workflow ci.yml --limit 1 --json conclusion,headSha \
  -q '.[0] | "\(.conclusion) \(.headSha[0:8])"' 2>/dev/null || echo "unknown")
echo "   $CI"

echo "== B. The day + edge cases on staging"
DAY_OK=PASS
scripts/e2e-day.sh staging --only e1 --edges --out "$ROOT/e2e-report.md" || DAY_OK=FAIL

echo "== C. The look sheet"
LOOK_OK=PASS
look() {
  LOOK_ADMIN_USER=e2elookadmin LOOK_ADMIN_PASSWORD="$(newpw)"
  LOOK_OPS_USER=e2elookops LOOK_OPS_PASSWORD="$(newpw)"
  export LOOK_ADMIN_USER LOOK_ADMIN_PASSWORD LOOK_OPS_USER LOOK_OPS_PASSWORD
  staging_user e2elookadmin admin True "$LOOK_ADMIN_PASSWORD"
  staging_user e2elookops ops True "$LOOK_OPS_PASSWORD"
  (cd web && npx playwright test -c playwright.look.config.ts) || LOOK_OK=FAIL
  staging_user e2elookadmin admin False ""
  staging_user e2elookops ops False ""
}
look

mkdir -p docs/sanity-runs
"$PY" - "$SHEET" "$COMMIT" "$CI" "$DAY_OK" "$LOOK_OK" <<'EOF'
"""The run sheet: every checklist row; automatic ones filled in, the rest left for the run."""
import re, sys
from pathlib import Path
sheet, commit, ci, day_ok, look_ok = sys.argv[1:]
report = Path("e2e-report.md").read_text() if Path("e2e-report.md").exists() else ""
rows = [r for r in Path("docs/sanity-test.md").read_text().splitlines()
        if re.match(r"\| [A-Z]+-[A-Z0-9-]+ \|", r)]
out = [f"# Sanity run — {sheet[-13:-3]}", "",
       f"Code: main {commit} · CI: {ci} · App build: _fill in_ · Run by: _fill in_", "",
       "Result: PASS / FAIL (with an F-id below) / SKIPPED (with why).", "",
       "| ID | How | Result | Note |", "|---|---|---|---|"]
for r in rows:
    cells = [c.strip() for c in r.strip("|").split("|")]
    rid, how = cells[0], cells[-1]
    result = ""
    if how.startswith("Day test"):
        hit = re.search(rf"^- ([✓✗]) {re.escape(rid)} .*$", report, re.M)
        result = ("PASS" if hit.group(1) == "✓" else "FAIL") if hit else day_ok
    elif how.startswith("CI"):
        result = "PASS" if ci.startswith("success") else "FAIL"
    elif how.startswith("Look sheet") and rid == "LOOK-SCROLL":
        result = look_ok
    out.append(f"| {rid} | {how} | {result} | |")
out += ["", "## Failures", "", "_F-1 …: what happened, the screenshot, the fix PR._", "",
        "## Day test report", "", report]
Path(sheet).write_text("\n".join(out) + "\n")
print(f"Run sheet: {sheet}")
EOF
echo "Look sheet: web/look-out/index.html. Next: the phone part (scripts/sanity.sh phone)."
