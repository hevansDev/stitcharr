CREATE TABLE IF NOT EXISTS users (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username      text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    created       timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS invites (
    code_hash text PRIMARY KEY,
    created   timestamptz NOT NULL DEFAULT now(),
    used_at   timestamptz
);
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
