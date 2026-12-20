# Banshee

A notification and script runner. It stays silent until there's news, then wails.

Banshee runs on a schedule, checks something, and sends a phone notification with [ntfy](https://ntfy.sh) only when the result changes or a deadline passes. Each watch has a finish line. When no watch is open, a run does nothing.

Its first watch is the DNS records of tidalflyer.com.

## Set up

You need [uv](https://docs.astral.sh/uv/). It installs the right Python and packages on the first run.

Create a file called `.env` with the name of your ntfy topic:

```
NTFY_TOPIC=a-long-random-name
```

Anyone who knows the topic name can read the messages, so treat it like a password. Git ignores this file. Subscribe to the same topic in the ntfy app.

## Run

```
uv run --env-file .env banshee.py
```

The first run reports every record. After that, you only hear about changes.

Banshee remembers the last result in `state.json`. Delete that file to start the watch again.

To run it on a schedule, with an alarm if it stops working, see [SERVER.md](SERVER.md).

## Test

```
uv run pytest
```
