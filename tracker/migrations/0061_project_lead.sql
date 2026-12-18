-- 0061_project_lead: a campus an article named that was not made a row.
--
-- Since 2026-12-18 an automated read starts a row only when the article quotes a
-- size, a money figure or an online date for the campus (`upsert.states_a_figure`).
-- 151 of the 366 rows added 12-03..12-17 were bare announcements and 1 of them
-- reached T2. An article turned away for that is remembered here, so that the day
-- another article creates the row, this one is read onto it too, and the
-- announcement date and the parties it named are not lost.
--
-- Keyed by the identity the row would have had (`dedup_key`), the same key the
-- later article's row is created under. `attached_to` is set once it has been read
-- onto that row; a lead whose row never arrives is simply never attached.

CREATE TABLE project_lead (
    id           INTEGER  PRIMARY KEY,
    dedup_key    TEXT     NOT NULL,
    name         TEXT,
    url          TEXT     NOT NULL,
    seen_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    attached_to  INTEGER  REFERENCES project(id) ON DELETE SET NULL,
    attached_at  DATETIME,
    UNIQUE (dedup_key, url)
);

CREATE INDEX ix_project_lead_waiting ON project_lead (dedup_key) WHERE attached_at IS NULL;
