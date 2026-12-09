-- 0060_fact_project_entity_index: look a campus's statements up by campus.
--
-- Every read of one campus's statements filters on `project_id` and `entity`
-- together. With only `ix_fact_project_id` and `ix_fact_field (entity, field)` to
-- choose from, SQLite chose the second: "entity = 'campus'" matches 145,608 of the
-- 201,213 rows on production, so reading 30 campuses for a page of the Projects
-- table scanned nearly the whole table — 380 ms, where the right index takes 1 ms.
-- The same read for a single campus, which the nightly checks make one at a time,
-- paid the same 380 ms each.
--
-- Two equality columns beat one, so the planner now takes this index. It starts
-- with `project_id`, so it also serves every lookup the old single-column index
-- did, which is dropped rather than kept as a second copy to update on each write.

CREATE INDEX ix_fact_project_entity ON fact (project_id, entity, field);
DROP INDEX ix_fact_project_id;
