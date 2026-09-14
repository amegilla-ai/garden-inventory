# garden-inventory commands

Web app commands. The venv is the shared one at `~/Projects/.venv/`
(not a project-local `.venv`). Activate it before any `garden` command.

## Activate the venv

```bash
source ~/Projects/.venv/bin/activate
```

## Start / restart the web app (recommended)

Kills any running server, starts fresh detached on :8077, waits until it answers.

```bash
~/Projects/garden-apps/inventory/scripts/dev-restart.sh
```

Different port:

```bash
PORT=8079 ~/Projects/garden-apps/inventory/scripts/dev-restart.sh
```

## Start the web app manually

```bash
source ~/Projects/.venv/bin/activate
cd ~/Projects/garden-apps/inventory
garden serve --port 8077
```

## Stop the web app

```bash
pkill -f "garden serve"
```

## Check the server log

```bash
tail -20 /tmp/garden-serve.log
```

## Open the app

```bash
xdg-open http://localhost:8077/
```

## Phone viewer (offline, no server needed)

```bash
cd ~/Projects/garden-apps/inventory/output/viewer
python3 -m http.server 8078 --bind 0.0.0.0
```

Then open `http://192.168.68.122:8078/` on the phone.
