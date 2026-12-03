#!/bin/zsh
# Run the A-LiME flow once every N days, counted from a fixed start date.
#
# launchd's StartCalendarInterval cannot express "every N days", and cron's
# "*/3" in the day field restarts each month (…28, 31, then the 1st). So
# launchd fires this script daily and the script decides whether today is a
# run day: the start date, +N, +2N, … The cycle stays on those days across
# reboots, logouts and reloads because it depends only on the calendar.
#
# Usage:
#   flows/run_every_n_days.sh N START_DATE [extra alime_flow.py args…]
#   flows/run_every_n_days.sh 3 2026-11-29
#   flows/run_every_n_days.sh 3 2026-11-29 --max-papers 10
#
# Set DRY_RUN=1 to print the decision without running anything.
#
# Prefect: if a Prefect server is up (PREFECT_API_URL, a URL set with
# `prefect config set`, or the default http://127.0.0.1:4200/api), the run
# reports to it live. If not, the run uses a temporary server rather than
# failing with "Failed to reach API". The temporary server writes
# to the same ~/.prefect/prefect.db, so the run and its logs still show up in
# the UI the next time `prefect server start` is running.
#
# See docs/automation.md ("Every N days") for the launchd plist.

set -u

if (( $# < 2 )) || [[ ! "$1" == <1-> ]]; then
    print -u2 "usage: $0 N START_DATE(YYYY-MM-DD) [alime_flow.py args…]"
    exit 2
fi
every=$1
start=$2
shift 2

# launchd starts jobs with PATH=/usr/bin:/bin:/usr/sbin:/sbin, which hides
# Homebrew tools such as tesseract (used for figure panel location).
export PATH=/opt/homebrew/bin:/usr/local/bin:$PATH

project_root=${0:A:h:h}
cd "$project_root" || exit 1
python=$project_root/.venv/bin/python
stamp() { date "+%Y-%m-%d %H:%M:%S" }

midnight() { date -j -f "%Y-%m-%d %H:%M:%S" "$1 00:00:00" +%s 2>/dev/null }
start_s=$(midnight "$start") || { print -u2 "$(stamp) bad START_DATE '$start' (want YYYY-MM-DD)"; exit 2 }
today_s=$(midnight "$(date +%Y-%m-%d)")
# Round to the nearest whole day, which absorbs a 23- or 25-hour day at a DST
# change. Round the magnitude: shell division truncates toward zero, so
# (-1 day + 12h) / 1 day would come out as day 0 and run a day early.
diff=$(( today_s - start_s ))
if (( diff >= 0 )); then
    days=$(( (diff + 43200) / 86400 ))
else
    days=$(( -((43200 - diff) / 86400) ))
fi

if (( days < 0 )); then
    print "$(stamp) not started: first run is $start"
    exit 0
fi
if (( days % every != 0 )); then
    next=$(date -j -v+$(( every - days % every ))d "+%Y-%m-%d")
    print "$(stamp) day $days since $start, not a run day (every $every); next $next"
    exit 0
fi

# The URL to try: the environment, else one set with `prefect config set`,
# else the address `prefect server start` listens on by default.
api_url=${PREFECT_API_URL:-$("$python" -c \
    'from prefect.settings import get_current_settings as g; print(g().api.url or "")' 2>/dev/null)}
api_url=${api_url:-http://127.0.0.1:4200/api}
if curl -sf -m 5 "${api_url%/}/health" >/dev/null; then
    export PREFECT_API_URL=$api_url
    where="Prefect server $api_url"
else
    # Empty, not unset: unset falls back to a URL set with `prefect config
    # set`, and a run pointed at a server that is down fails outright.
    export PREFECT_API_URL=
    where="temporary Prefect server (saved to ~/.prefect/prefect.db)"
fi

print "$(stamp) day $days since $start, run day: alime_flow.py --once${*:+ $*} on $where"
[[ -n "${DRY_RUN-}" ]] && exit 0
exec "$python" flows/alime_flow.py --once "$@"
