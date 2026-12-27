CREATE TABLE IF NOT EXISTS users (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text NOT NULL UNIQUE,
    created  timestamptz NOT NULL DEFAULT now()
);
-- Who a person is at Google or GitHub. No password or email address is kept.
CREATE TABLE IF NOT EXISTS identities (
    provider text NOT NULL,
    subject  text NOT NULL,
    user_id  bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    PRIMARY KEY (provider, subject)
);
-- An app waiting for its owner to approve it in a browser.
CREATE TABLE IF NOT EXISTS devices (
    secret_hash text PRIMARY KEY,
    code        text NOT NULL UNIQUE,
    user_id     bigint REFERENCES users ON DELETE CASCADE,
    expires     timestamptz NOT NULL
);
-- Left over from password sign-up.
ALTER TABLE users DROP COLUMN IF EXISTS password_hash;
DROP TABLE IF EXISTS invites;
CREATE TABLE IF NOT EXISTS sessions (
    token_hash text PRIMARY KEY,
    user_id    bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    expires    timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS collections (
    user_id bigint PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    rev     bigint NOT NULL,
    state   jsonb NOT NULL
);
-- One row per pair of people, whoever asked.
CREATE TABLE IF NOT EXISTS friendships (
    requester bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    addressee bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    accepted  boolean NOT NULL DEFAULT false,
    PRIMARY KEY (requester, addressee),
    CHECK (requester <> addressee)
);
CREATE UNIQUE INDEX IF NOT EXISTS friendships_pair ON friendships (LEAST(requester, addressee), GREATEST(requester, addressee));
CREATE TABLE IF NOT EXISTS skein_requests (
    id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    from_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    to_id   bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    thread  text NOT NULL,
    qty     int NOT NULL CHECK (qty BETWEEN 1 AND 99),
    note    text NOT NULL DEFAULT '',
    status  text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'accepted', 'declined', 'cancelled')),
    created timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE users ADD COLUMN IF NOT EXISTS seen timestamptz NOT NULL DEFAULT now();
ALTER TABLE users ADD COLUMN IF NOT EXISTS picture bytea;
-- A link that makes whoever accepts it a friend of the person who made it. Used once.
CREATE TABLE IF NOT EXISTS invitations (
    token_hash text PRIMARY KEY,
    from_id    bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    expires    timestamptz NOT NULL
);
-- What a person lets others see. Both start on.
ALTER TABLE users ADD COLUMN IF NOT EXISTS suggestable boolean NOT NULL DEFAULT true;
ALTER TABLE users ADD COLUMN IF NOT EXISTS share_stash boolean NOT NULL DEFAULT true;
-- Anonymous telemetry: daily counts, and colours people gave threads. Nothing says who.
CREATE TABLE IF NOT EXISTS telemetry_counts (
    day   date NOT NULL,
    event text NOT NULL,
    n     bigint NOT NULL,
    PRIMARY KEY (day, event)
);
CREATE TABLE IF NOT EXISTS telemetry_shades (
    thread  text NOT NULL,
    name    text NOT NULL,
    colours text NOT NULL,
    n       bigint NOT NULL,
    PRIMARY KEY (thread, name, colours)
);
-- What people send with "Feedback". Only what the form showed them.
CREATE TABLE IF NOT EXISTS feedback (
    id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created timestamptz NOT NULL DEFAULT now(),
    message text NOT NULL,
    contact text NOT NULL,
    details jsonb NOT NULL
);
