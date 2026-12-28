# Stitcharr server

The web version of Stitcharr, and the account that the desktop and phone apps
can sync with. An account is optional everywhere: without one, the website keeps
your stash in the browser and the apps keep it on the device.

## Run it

    cd server
    cp .env.example .env        # then fill it in (see Sign-in)
    docker compose -p stitcharr up -d --build

It listens on `127.0.0.1:8087`. Put it behind something that provides HTTPS:
the session cookie is only sent over HTTPS. With a Cloudflare tunnel in its own
container, add that container to the `stitcharr_default` network and point the
hostname at `http://app:8000`.

## Sign-in

People sign in with Google or GitHub. There are no passwords or invite codes, so
anyone can make an account. Set `PUBLIC_URL` to the address people use, register
an app with each provider you want, and put its ID and secret in `.env`:

| Provider | Where to register | Redirect URL |
| --- | --- | --- |
| Google | Google Cloud console, OAuth client of type "Web application" | `PUBLIC_URL/auth/google/callback` |
| GitHub | Settings, Developer settings, OAuth Apps | `PUBLIC_URL/auth/github/callback` |

A provider with either value empty isn't offered. The apps sign in through the
website: they open it in the browser, and you approve the code shown.

    docker compose -p stitcharr exec app python -m stitcharr_server.admin users
    docker compose -p stitcharr exec app python -m stitcharr_server.admin adopt OLD NEW

`adopt` moves NEW's sign-in to the account OLD, then removes NEW, which must have
no threads. Use it to reclaim an account from the older password version. Back up
first: upgrading from that version removes its passwords and invite codes.

## What syncs

The stash, palettes, box layout and settings sync between the website and the
apps. Patterns and stitching progress stay where they were added.

## What people can see

Anyone signed in can see the usernames and pictures of people active in the last
30 days, as suggested friends. The Account tab turns that off, and can also hide
a stash from friends. Friends, added by request or by a single-use invite
link, also see each other's thread numbers and skein counts. Box locations,
palettes, patterns and progress stay with their owner. Whoever runs the server
can read everything in it.

Reading a PDF without an account is open to anyone, limited to 10 files an hour
from each address.

## Telemetry

The website counts visits, screens opened and PDF imports by day, and keeps the
number, name and colours of threads people add themselves. No account, cookie or
address is stored with any of it. It's on unless someone turns it off on the
Account tab, or their browser asks not to be tracked. The apps send none unless someone turns it on on their Account tab. The apps reach friends, profile and feedback through their sign-in; patterns and stitching progress sync through `/api/patterns`.

    docker compose -p stitcharr exec app python -m stitcharr_server.admin telemetry

## Feedback

The website has a Feedback button on every screen. A message is stored with
whatever contact the person typed and, unless they untick it, the details the
form showed them: screen, window size, browser, theme, whether signed in, how
many threads and palettes, and recent errors.

    docker compose -p stitcharr exec app python -m stitcharr_server.admin feedback

## Back up

Copy both to another machine, for example nightly from cron:

    docker compose -p stitcharr exec -T db pg_dump -U stitcharr stitcharr | gzip > stitcharr-$(date +%F).sql.gz
    docker compose -p stitcharr exec -T app tar -C /data -cz . > stitcharr-files-$(date +%F).tar.gz

## Tests

    pip install -r server/requirements.txt httpx
    python -m pytest tests/test_server.py

They need Postgres's `initdb` and `pg_ctl`, and skip without them.
