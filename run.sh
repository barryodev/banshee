#!/usr/bin/env bash
# Does one run of Banshee, then tells Healthchecks.io how it went.
#
# cron starts this every 30 minutes. It needs a .env file next to it that sets
# NTFY_TOPIC and HEALTHCHECKS_URL. SERVER.md explains the setup.
#
# This part is shell and not Python so that it can still report a failure when
# uv or Python can't start.

cd "$(dirname "$0")" || exit 1

# Reads HEALTHCHECKS_URL for the last command below.
. ./.env

# cron doesn't look in this folder by itself, and it's where uv is installed.
PATH="$HOME/.local/bin:$PATH"

output=$(uv run --locked --no-dev --env-file .env banshee.py 2>&1)
exit_code=$?
echo "$output"

# Healthchecks.io counts 0 as a check-in and any other number as a failure.
echo "$output" | curl --silent --show-error --fail --output /dev/null \
    --max-time 10 --retry 5 \
    --data-binary @- "$HEALTHCHECKS_URL/$exit_code"
