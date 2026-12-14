# Back up and restore

> **Critical invariant:** a backup file holds every alert, audit entry, and user password hash.
> Store it encrypted, and keep it as private as `.env`.

All of the core's state is in Postgres: alerts, the audit log, users, runners, and settings.
The `.env` file, `agent-keys.env`, and `pins.toml` are not in the database. Back them up with
your host's own backups or password manager.

Each runner's state is its identity in the `runner-home` volume and the files in `config/`.
If you lose a runner's identity, enroll the runner again with a new token. You do not need to
back it up.

## Back up the database

Run these commands from the core folder, such as `/opt/ops-desk-core`. The core can keep
running.

1. Make the backup folder: `mkdir -p backups && chmod 700 backups`.
2. Dump the database in Postgres's custom format:

   ```bash
   docker compose exec -T db pg_dump --username=ops_desk --dbname=ops_desk --format=custom \
       > "backups/ops-desk-$(date -u +%Y%m%dT%H%M%SZ).dump"
   ```

3. Check the dump:

   ```bash
   docker compose exec -T db pg_restore --list < "$(ls -t backups/*.dump | head -n 1)" | head -n 5
   ```

   The output shows `; Archive created at` with the time of the dump, and `dbname: ops_desk`.

4. Copy the dump off the host, to your backup store.

To back up every night, put step 2 in a cron job or a systemd timer. Keep `-T`: without it,
`docker compose exec` adds terminal codes to the file.

## Restore the database

Warning: a restore replaces every alert, audit entry, and user with the backup's contents.
Anything written after the backup is lost.

1. Go to the core folder.
2. Stop every service that uses the database:

   ```bash
   docker compose --profile telegram stop core worker bot
   ```

3. Start only Postgres, if it is not running:

   ```bash
   docker compose up -d --wait db
   ```

4. Drop the database and create it empty:

   ```bash
   docker compose exec -T db dropdb --username=ops_desk ops_desk
   docker compose exec -T db createdb --username=ops_desk ops_desk
   ```

5. Restore the dump. Replace `FILE` with the dump's path:

   ```bash
   docker compose exec -T db pg_restore --username=ops_desk --dbname=ops_desk --no-owner < FILE
   ```

   The command prints nothing when it succeeds.

6. Start every service:

   ```bash
   docker compose up -d --wait
   ```

   If you use Telegram without `COMPOSE_PROFILES=telegram` in `.env`, add the profile, or
   the bot stays stopped:

   ```bash
   docker compose --profile telegram up -d --wait
   ```

7. Check the restore with `docker compose exec core python manage.py list_setup`. The output
   lists the organizations, environments, and users from the backup.

## Restore on a new host

1. Get the deploy files on the new host, as in
   [install the core](core.md#get-the-deploy-files), with the backup's release.
2. Copy the old `.env`, `agent-keys.env`, `compose.override.yaml`, and `pins.toml` into the
   new core folder. Do not write a new `.env`: Postgres takes its password from the first
   start, and the core needs the old `DJANGO_SECRET_KEY`.
3. Do restore steps 3 to 7 above.
4. Point the core's DNS name at the new host.

Runners reconnect on their own when the core's DNS name reaches the new host. If the new
host has a new DNS name, enroll each runner again.
