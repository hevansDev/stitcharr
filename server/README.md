# Stitcharr server

The web version of Stitcharr, with accounts, friends and requests for skeins.
The desktop and phone apps don't use it and keep working offline.

## Run it

    cd server
    cp .env.example .env        # then set POSTGRES_PASSWORD
    docker compose up -d --build

It listens on `127.0.0.1:8087`. Put it behind something that provides HTTPS:
the session cookie is only sent over HTTPS. With a Cloudflare tunnel in its own
container, add that container to the `stitcharr_default` network and point the
hostname at `http://app:8000`.

## Accounts

Sign-up needs a one-use invite code. There is no email, so you reset passwords.

    docker compose exec app python -m stitcharr_server.admin invite
    docker compose exec app python -m stitcharr_server.admin reset USERNAME

## What people can see

Friends see each other's thread numbers and skein counts. Box locations,
palettes, patterns and progress stay with their owner. Whoever runs the server
can read everything in it.

## Back up

Copy both to another machine, for example nightly from cron:

    docker compose exec -T db pg_dump -U stitcharr stitcharr | gzip > stitcharr-$(date +%F).sql.gz
    docker compose exec -T app tar -C /data -cz . > stitcharr-files-$(date +%F).tar.gz

## Tests

    pip install -r server/requirements.txt httpx
    python -m pytest tests/test_server.py

They need Postgres's `initdb` and `pg_ctl`, and skip without them.
