# Running Banshee on a server

cron starts `run.sh` every 30 minutes. `run.sh` runs Banshee, then tells [Healthchecks.io](https://healthchecks.io) how it went. If a run fails, or no run checks in, Healthchecks.io sends a Telegram message.

So there are two kinds of message:

- **ntfy** carries the news: something Banshee watches has changed.
- **Telegram** carries the alarms: Banshee itself is in trouble.

These steps are for Ubuntu. Only step 2 needs root. On a host that already gives you an ordinary user, skip it.

## 1. Create the heartbeat check

1. Sign up at [healthchecks.io](https://healthchecks.io). The free plan is enough.
2. Add a check called `Banshee` with a **cron** schedule:
   - Cron expression: `*/30 * * * *`
   - Time zone: the server's, which `timedatectl` shows
   - Grace time: 10 minutes. A run normally takes a second, but can take about two minutes if a name server is down.
3. Connect Telegram: send `/start` to [@HealthchecksBot](https://t.me/HealthchecksBot) and open the link it replies with.
4. Check that Telegram is switched on for the `Banshee` check.
5. Copy the check's ping URL, which looks like `https://hc-ping.com/<uuid>`. Keep it secret: anyone who has it can send fake check-ins.

## 2. Create the user

Log in as a user who can use `sudo`, then:

```
sudo useradd --create-home --shell /bin/bash banshee
sudo -iu banshee
```

The first line makes an ordinary user with no password and no SSH key, so nobody can log in as it directly. The second line switches to that user. Run everything below as `banshee`.

## 3. Install uv and Banshee

```
curl -LsSf https://astral.sh/uv/0.12.20/install.sh | sh
git clone https://github.com/barryodev/banshee.git ~/banshee
cd ~/banshee
```

uv goes in `~/.local/bin`, which is where `run.sh` looks for it.

## 4. Add the secrets

```
install -m 600 /dev/null .env
nano .env
```

The first line creates an empty file that only this user can read. Put these two lines in it, with your own values and no spaces around `=`:

```
NTFY_TOPIC=a-long-random-name
HEALTHCHECKS_URL=https://hc-ping.com/<uuid>
```

## 5. Run it once by hand

```
./run.sh
```

The first run sends a full report to your phone. On Healthchecks.io, the check turns green, and its note starts with `1 open watch` or `No open watches`.

## 6. Schedule it

```
echo '*/30 * * * * $HOME/banshee/run.sh >/dev/null 2>&1' | crontab -
crontab -l
```

The first line replaces this user's whole crontab, so only use it if Banshee is the only thing in there. The second line shows the result.

The output is thrown away because Healthchecks.io already keeps a copy of it. If something looks wrong, run `./run.sh` by hand to see it.

## Test the alarm

Do this once after setting up, to check that a failed run reaches you on Telegram.

1. Make sure the check is green. Telegram only hears about changes, so a failure while it's already red sends nothing.
2. Change `NTFY_TOPIC` in `.env` to `not-a-valid-topic!`, and move `state.json` out of the way so that there's news to send.
3. Run `./run.sh`. The check turns red and Telegram sends a message.
4. Put `.env` and `state.json` back, then run `./run.sh` again. The check turns green and Telegram says so.

## Update

```
sudo -iu banshee
cd ~/banshee
git pull
```

The next run installs any new packages by itself.
