# Little Hands coffee workshop

Little Hands is an example booking app for a coffee workshop, with a Django 6.1 service and MySQL 9.7 LTS. This guide deploys it on one Linux host with Docker Compose v2. Gunicorn listens only on the loopback address, and nginx on the host handles HTTPS. The app creates no accounts or bookings on its own, takes no payments, and sends no messages.

- [`ARCHITECTURE.md`](ARCHITECTURE.md) describes the data and permissions.
- [`config/deployment.json`](config/deployment.json) holds the image digests, ports, database roles, and secret file names. After you change it, run `python3 -B deploy/publish_config.py --write` in this folder. Without `--write`, the script checks that the Docker, Compose, nginx, and SQL files match.
- `requirements.lock` pins every Python package with its SHA-256. Change `requirements.txt` and the lock together and test the new image.

Anyone who can use the Docker socket can read every secret and the database.

## Database driver

The app uses PyMySQL (MIT). `config/__init__.py` registers it under the name that the Django MySQL backend loads.

- **Django does not officially support PyMySQL.** The Django documentation names `mysqlclient` and MySQL Connector/Python. Run the app tests against MySQL 9.7 after each update of Django or PyMySQL.
- **The server must offer TLS.** MySQL 9 signs accounts in with `caching_sha2_password`. PyMySQL uses TLS when the server offers it. The pinned MySQL image makes its own certificate at the first start, so Compose and the tests have TLS. On a server without TLS, the first sign-in fails unless you install `PyMySQL[rsa]` and add `cryptography` to the lock with its hashes.
- **The certificate is not verified by default.** That is enough on the internal Compose network. For a database on another host, set `ssl_ca` and `ssl_verify_identity` in `OPTIONS` in `config/settings.py`.

The Python packages of the app have permissive licenses. If you pass on a built app image or the MySQL image, you must also follow the licenses of the Debian packages in it and of MySQL.

## 1. Create the secrets

Run the commands in this folder. Keep the secrets outside the checkout, and never put them in a command argument or a repository file. This script is for the first installation. It stops if a file already exists.

```sh
export LH_SECRETS_DIR="$HOME/.config/littlehands-production/secrets"
python3 - <<'PY'
import os, secrets
from pathlib import Path
root = Path(os.environ['LH_SECRETS_DIR'])
root.mkdir(parents=True, exist_ok=True, mode=0o700)
import json
files = json.loads(Path('config/deployment.json').read_text())['secrets']
for name in (value for key, value in files.items() if key.endswith('File')):
    with (root / name).open('x') as f:
        os.chmod(f.name, 0o600)
        f.write(secrets.token_urlsafe(64) + '\n')
PY
```

Compose mounts the files. Give read access only to the users that need it:

- App user 10001: the Django secret and the password file of the database account it uses
- The `mysql` user of the pinned image: the root, owner, and runtime passwords, which it reads at the first start

Do not make a secret readable by everyone. Docker Desktop and Linux handle file permissions differently, so check them on the target host. The initialization script requires URL-safe passwords of at least 32 characters.

Changing a password file does not change the password in the database. To rotate one, plan a maintenance window, change the role password and the file together, and create the app container again.

Set the address of the service:

```sh
export LH_ALLOWED_HOSTS='workshop.example.invalid'
export LH_SITE_URL='https://workshop.example.invalid'
export LH_HTTP_PORT=8870
```

Replace the example domain with one you own. `LH_ALLOWED_HOSTS` takes exact host names, separated by commas. `LH_ENV=production` requires HTTPS, secure cookies, CSRF checks, and HSTS. HSTS includes subdomains and preload, so every other service on that domain must also support HTTPS.

## 2. Start the app for the first time

Keep a Compose project name that no other project uses. Use `config --quiet`, because the full `config` output can show environment values.

```sh
docker compose config --quiet
docker compose build web
docker compose up -d db
docker compose run --rm migrate
docker compose exec -T db sh -ec 'MYSQL_PWD="$(cat "$MYSQL_ROOT_PASSWORD_FILE")"; export MYSQL_PWD; exec mysql --protocol=socket --user=root' < deploy/grants.sql
docker compose run --rm web python manage.py check --deploy --fail-level WARNING
docker compose up -d web
docker compose ps
```

- The initialization SQL runs once, on an **empty** MySQL volume. A restart does not add new roles to an existing volume.
- Only one operator or deploy job runs the migrations. The web container never migrates on start.
- Run `grants.sql` after every migration. New tables have no permissions for the web account until you do, so the app fails instead of getting too much access.
- `littlehands_owner` changes the schema. The web account cannot create, truncate, or own tables. It can only read and add audit and operation records, and triggers reject changes to them.

**Existing PostgreSQL data.** Do not reuse a PostgreSQL volume or copy its migration numbers. Keep the source, move the data to a separate schema, and compare rows, sequences, booking intervals, permissions, and sign-ins.

**Existing MySQL server with binary logging.** A normal account may not be allowed to create triggers. Run only the first `migrate` as an administrator with `LH_DB_ADMIN_INSTALL_TRIGGERS=1`. That account needs the DDL and TRIGGER permissions on the schema, plus the binary logging permissions that your server asks for, such as `SET_ANY_DEFINER`. The triggers run as the schema owner in the deployment settings. Afterward, remove the variable, revoke the extra global permissions, and run `grants.sql`.

The image build collects static files, and the app serves them with WhiteNoise. The build needs no secrets or database. The container file system is read-only except for `/tmp`. Gunicorn access logs are off, because URLs can contain personal data. Decide how long the nginx logs are kept and who can read them.

### Update the app

1. Make a backup and plan a maintenance window.
2. Run `docker compose stop web`.
3. Build, migrate, apply `grants.sql`, and run the deploy check. If a step fails, do not start the new code.
4. Run `docker compose up -d web`.

A migration may not work with the previous image, so starting the old image is not a rollback of the database. This setup has no zero-downtime updates or high availability.

The 9.7 image upgrades a MySQL 8.4 volume at its first start, and 8.4 cannot open that volume again. To go back, restore a backup from before the upgrade into a new 8.4 volume.

## 3. Create an operator

There is no default administrator or password. Run this command. It asks for the ID and the password. Check that it raises no exception. The staging seed uses the same group name, which means "workshop operators".

```sh
docker compose run --rm web python manage.py shell -c "
from getpass import getpass
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
User = get_user_model()
username = input('Operator ID: ').strip()
password = getpass('New password: ')
assert username and password == getpass('Repeat the new password: ')
user = User(username=username, is_staff=True)
validate_password(password, user)
with transaction.atomic():
    user.set_password(password)
    user.save(force_insert=True)
    group, _ = Group.objects.get_or_create(name='공방 운영자')
    group.permissions.add(*Permission.objects.filter(content_type__app_label='booking', codename__in=[
        'manage_operations', 'view_course', 'add_course', 'change_course', 'view_room', 'add_room', 'change_room']))
    user.groups.add(group)
"
```

Then sign in as the operator at `/django-admin/` and add at least one course and one room. A class session needs both, and the operator creates the sessions at `/staff/sessions/`.

Do not make a normal operator a superuser. If you need an emergency administrator, create one with `docker compose run --rm web python manage.py createsuperuser`. Do not run the staging seed in production.

## 4. Set up HTTPS

1. Get the certificate first. The example configuration has no ACME challenge path, so use a DNS challenge or another method.
2. Put `deploy/nginx.conf.example` in the `http` block of nginx on the host. Set your domain, certificate paths, and port.
3. Open ports 80 and 443, set up certificate renewal, test the nginx configuration, and reload it.
4. At the real HTTPS address, check `/health/`, sign-in and sign-out, booking and canceling, operator access, static files, cookies, and CSRF. Then allow traffic.

nginx replaces the `Host`, `X-Forwarded-Proto`, and IP headers, and `LH_TRUST_PROXY=1` makes the app trust them. Do not expose the app port or add another proxy. Every local user and container on the host must be trusted. The database has no port on the host.

The container health check covers the app and the database over internal HTTP. It does not test TLS or your domain.

## 5. Back up and restore

A backup contains personal data of members. Store it encrypted, with limited access, outside the checkout. Schedule and monitor it to match your retention time and recovery targets. Keep the secrets, image digests, and code version in a separate encrypted place. This command does not upload anything:

```sh
umask 077
export LH_BACKUP_DIR="$HOME/.local/share/littlehands-backups"
mkdir -p "$LH_BACKUP_DIR"
backup_file="$LH_BACKUP_DIR/$(date -u +%Y%m%dT%H%M%SZ).sql"
if docker compose exec -T db sh -ec 'MYSQL_PWD="$(cat "$MYSQL_ROOT_PASSWORD_FILE")"; export MYSQL_PWD; exec mysqldump --protocol=socket --user=root --single-transaction --set-gtid-purged=OFF --no-tablespaces "$MYSQL_DATABASE"' > "$backup_file.partial"; then
  mv "$backup_file.partial" "$backup_file"
else
  rm -f "$backup_file.partial"
  false
fi
```

Practice the restore on a separate MySQL 9.7 server:

1. Create an empty schema and the account that owns the triggers.
2. Restore the dump into that schema.
3. Apply the `grants.sql` that you generated for that server.
4. Run `verify.sql` as an administrator. Every violation count must be 0.
5. Compare the number of bookings and audit records with your backup notes.

Switch production to a restored copy only after these checks.

## Check the package

```sh
python3 -B -m unittest discover -s tests -p test_deployment.py
```

This test does not cover DNS and TLS for a real domain, file permissions and restarts on the target host, backup automation, your data retention policy, or acceptance in production. Check those on the target host.
