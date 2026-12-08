-- 0059_console_setting: switches an operator flips at the terminal, read by the
-- running console on every request.
--
-- The first is whether a sign-up from the form waits for an administrator
-- (`signup_approval`). It is a row rather than a line in `.env` because `.env` is
-- read once, when the console starts: a switch there would need a restart to take,
-- and `tracker users approval off` would say "done" about a console still doing
-- the opposite. The database is the one thing the CLI and the console both read
-- fresh.
--
-- A missing row means the default, so a fresh install behaves as it did before
-- this table existed. `changed_by` is free text (the CLI writes the operating
-- system user), since the change is made at a terminal, not by an account.

CREATE TABLE console_setting (
    name        TEXT     PRIMARY KEY,
    value       TEXT     NOT NULL,
    changed_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    changed_by  TEXT
);
