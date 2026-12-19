# Self-hosting Fantasy Streams on a Windows desktop

Moves Fantasy Streams off Render onto one Windows desktop, for personal use.
The app listens on the desktop only. Phones and laptops reach it through
Tailscale with real HTTPS: privately with Tailscale Serve (only your own
signed-in devices), or publicly with Tailscale Funnel (anyone with the link) -
see step 6.

What replaces what:

| On Render | Self-hosted |
|---|---|
| `fantasy-streams` web service (gunicorn) | `web` container, same gunicorn command |
| `fantasy-streams-db` Postgres | `db` container (Postgres 18), data in a Docker volume |
| `fantasy-streams-nightly` cron, 08:30 UTC | `nightly` container: `selfhost/scheduler.py`, same time, catches up missed nights |
| `https://fantasystreams.app` | `https://<desktop>.<tailnet>.ts.net` via Tailscale Serve |
| Render's managed backups | `docker compose run --rm backup`, dumps in `selfhost/backups/` |

**The desktop has to be on.** Asleep or off, the app is unreachable and the
nightly update waits. It does not lose the night: when it wakes it scrapes every
night missed since the last one (`nightly_update.py --catch-up`).

---

## Before you start: save your leagues to an account

League Home keeps leagues in the browser, per web address. A browser that opens
the new address starts empty. Leagues saved to an account are in Render's
database and come across with it in step 4, so:

1. On fantasystreams.app, on each device you use, open League Home and sign in
   to your account (the button at the end of the nav). Check every league you
   care about is listed in the account modal.
2. Anything that lives only on the device is not carried: bench lineups for a
   private league (Update from Yahoo reads them again) and per-device settings
   (open tab, Stat Sourcing).

## 1. Install the tools (once)

1. **Docker Desktop** for Windows (WSL 2 backend, which its installer sets up).
   In Settings > General, tick **Start Docker Desktop when you sign in**.
2. **Git for Windows**, if the repo is not already cloned.
3. **Tailscale** for Windows, signed in. Then Tailscale on your phone, signed in
   to the same account.
4. In the Tailscale admin console (login.tailscale.com > DNS), make sure
   **MagicDNS** and **HTTPS Certificates** are on.

## 2. Settings

In PowerShell, in the repo folder:

```powershell
git pull
Copy-Item selfhost\env.example .env.selfhost
notepad .env.selfhost
```

Fill in:

- `POSTGRES_PASSWORD` and the same password inside `DATABASE_URL`.
- `FLASK_SECRET_KEY`: `python -c "import secrets; print(secrets.token_hex(32))"`.
- `RENDER_DATABASE_URL`: Render dashboard > `fantasy-streams-db` > Connect >
  **External** Database URL, with `?sslmode=require` on the end.
- `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY`: copy them from the Render web
  service's Environment page (or make a new pair with
  `python move_reminders.py keys`). Either way, phones turn reminders on again
  from the new address, since a push subscription belongs to the site that
  made it.
- `VAPID_SUBJECT`: `mailto:` and your email.
- `YAHOO_CONSUMER_KEY` / `_SECRET` and `YAHOO_REDIRECT_URI`: see step 6.

`.env.selfhost` is git-ignored. Never commit it.

## 3. Start the database only

```powershell
docker compose up -d db
```

## 4. Copy Render's database

So nothing changes on Render mid-copy, first **suspend** the
`fantasy-streams-nightly` cron and the `fantasy-streams` web service in the
Render dashboard (Settings > Suspend). The database stays up and keeps its data.
Then:

```powershell
docker compose run --rm render-pull
```

It dumps Render into `selfhost\backups\render-<date>.dump` (keep this file: it
is your copy of everything Render held) and restores it locally, then lists the
tables. You should see `final_projections`, `nhl_schedule`, `player_game_stats`,
`team_stats`, `player_game_lines`, `current_injuries`, `local_accounts`,
`account_leagues`, `yahoo_public_cache` and the rest.

If Render's Postgres is newer than 18, the dump refuses; change the three
`postgres:18` images in `docker-compose.yml` to match before the first `up`.

## 5. Start everything

```powershell
docker compose up -d --build
docker compose ps
docker compose logs -f nightly     # Ctrl+C to stop watching
```

The `nightly` container runs one catch-up at start, which fills the nights since
Render's last run, then waits for 08:30 UTC each day. Check the app on the
desktop itself at <http://127.0.0.1:5000/standalone/> and sign in to your
account; your leagues should come back.

## 6. Reach it from your phone (Tailscale Serve)

```powershell
tailscale serve --bg 5000
tailscale serve status
```

`status` prints the address, `https://<desktop>.<tailnet>.ts.net`. It only
answers devices signed in to your Tailscale, and `--bg` keeps it across
restarts. On the phone, with Tailscale connected, open
`https://<desktop>.<tailnet>.ts.net/standalone/` and sign in.

- **iPhone reminders:** Share > Add to Home Screen from that address, open it
  from the Home Screen, sign in there, and turn reminders on (Free Agents tab >
  Move reminders > Send a test).
- **Yahoo:** add `https://<desktop>.<tailnet>.ts.net/callback` to the Yahoo
  app's Redirect URIs (it accepts several), and set the same value as
  `YAHOO_REDIRECT_URI` in `.env.selfhost`. Yahoo only needs your browser to
  reach that address, so a private one works. The Fantasy API is still gated,
  so this only matters once access is granted.

After editing `.env.selfhost`, apply it with `docker compose up -d`.

### Or: open to anyone (Tailscale Funnel)

Serve reaches only your own Tailscale devices. **Funnel** puts the same
address on the public internet, so anyone with the link can open it without
installing Tailscale, and anyone can sign up for an account. Nothing else
changes: same https address, same Yahoo callback, same cookies.

```powershell
tailscale funnel --bg 5000        # replaces the Serve above on port 443
tailscale funnel status
```

The first time, it prints a login.tailscale.com link to allow Funnel for
this machine; open it, approve, and run the command again. A new public name
can take a few minutes to resolve.

Before turning it on, check `.env.selfhost`: `APP_ENV=production` (debug
off, Secure cookies) and no `DEV_BACKDOOR_PASS`. The database stays on
127.0.0.1 only; Funnel exposes the web app and nothing else.

Back to private: `tailscale funnel reset`, then `tailscale serve --bg 5000`.

## 7. Keep it running

- Containers restart by themselves (`restart: unless-stopped`) once Docker
  Desktop starts, which is when you sign in to Windows.
- **Watchdog:** `selfhost\watchdog.ps1`, run every 5 minutes by a scheduled
  task, recreates the web container when the site stops answering while Docker
  is up. That is the fix for Docker's port forward breaking after WSL or Docker
  Desktop restarts (a Windows Update to WSL did this on 12/11/2026: containers
  running, site giving "empty reply", Funnel 502). By hand:
  `docker compose up -d --force-recreate web`. It logs to
  `selfhost\watchdog.log`. Register it once, in PowerShell from the repo:
  ```powershell
  $a = New-ScheduledTaskAction -Execute wscript.exe -Argument "`"$PWD\selfhost\watchdog.vbs`""
  $t = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)
  Register-ScheduledTask -TaskName "FantasyStreams Watchdog" -Action $a -Trigger $t -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew)
  ```
  `watchdog.vbs` starts the script with no window; pointing the task at
  powershell.exe directly flashes a console every 5 minutes.
  Remove it with `Unregister-ScheduledTask -TaskName "FantasyStreams Watchdog"`.
- Windows > Settings > System > Power: set sleep to **Never** when plugged in,
  if you want the app reachable at any hour.
- **Backups:** `docker compose run --rm backup` writes a dated dump to
  `selfhost\backups\`. Worth a weekly Windows Task Scheduler task running
  `docker compose -f <repo>\docker-compose.yml run --rm backup`, and copying the
  folder somewhere off the desktop now and then. To restore one:
  `docker compose exec db pg_restore --clean --if-exists --no-owner -U fantasy_streams -d fantasy_streams /backups/<file>`.
- **Updating the app:** `git pull` then `docker compose up -d --build`.

## 8. Projections and scripts on the desktop

The database is published on `127.0.0.1:5433`, so the preseason pipeline and
any script run from your venv can use it by pointing `DATABASE_URL` at it:

```powershell
$env:DATABASE_URL = "postgresql://fantasy_streams:<password>@127.0.0.1:5433/fantasy_streams"
cd preseason_db_build; ..\venv\Scripts\python.exe build_database.py; cd ..
Remove-Item Env:\DATABASE_URL
```

Or run a one-off inside the web container, which already has the settings:
`docker compose exec web python in_season.py --yahoo`.

`transfer_to_render.py` is no longer needed. Your separate dev database (your
`.env`, port 5432) is untouched and stays your development copy.

## 9. Shut Render down

Once the app has run here for a few days and the nightly log shows real nights
scraped:

1. In Render, **delete** `fantasy-streams-nightly` and `fantasy-streams`.
2. Keep `fantasy-streams-db` about a week as a fallback, then take one last
   `render-pull` if anything changed (it should not have; both services are
   suspended), and delete it. Paid Postgres bills until deleted.
3. Delete the Blueprint, and remove Render's access to the GitHub repo
   (GitHub > Settings > Applications).
4. Remove `RENDER_DATABASE_URL` from `.env.selfhost`.
5. `fantasystreams.app`: remove its DNS records pointing at Render, and let the
   domain lapse or keep it; the self-hosted app does not use it.
6. A follow-up change removes `render.yaml`, `docs/DEPLOY.md` and
   `transfer_to_render.py` from the repo, and updates CLAUDE.md.

## Troubleshooting

- **Signed out on every visit over plain http from another device**: cookies
  are Secure in production. Use the Tailscale https address (or
  `http://127.0.0.1:5000` on the desktop itself, which browsers treat as
  secure).
- **`render-pull` says "server version mismatch"**: see step 4.
- **Nothing happens at 08:30**: `docker compose logs nightly`. Before opening
  night, or with no `nhl_schedule`, it stands down on purpose.
