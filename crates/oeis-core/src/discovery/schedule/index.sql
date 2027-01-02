-- The database stores exact evidence. This connection-local index is
-- reconstructible and never writes ranking signals to learning or search.
CREATE INDEX IF NOT EXISTS service_best ON recipient_verdicts(
    entry,json_extract(result,'$.matched') DESC,evaluation
);
-- A best contributor plus the best from a different binding is sufficient:
-- excluding the current binding can invalidate at most one of them.
CREATE TEMP TABLE service_leaders(
    entry TEXT, signature TEXT, leader TEXT, alternate TEXT,
    PRIMARY KEY(entry,signature)
) WITHOUT ROWID;
CREATE TEMP TABLE service_dirty(work TEXT, entry TEXT, PRIMARY KEY(work,entry)) WITHOUT ROWID;
-- Stage one marker per newly opened owner. Consolidation can discard
-- duplicate checks before the first priority dispatch needs their ranks.
CREATE TEMP TABLE service_new(work TEXT PRIMARY KEY) WITHOUT ROWID;
INSERT INTO service_new SELECT work FROM main.service_work WHERE NOT audit;
CREATE TEMP TABLE service_ready(
    work TEXT, entry TEXT, rank BLOB, waiting INTEGER, owners INTEGER, last INTEGER, effort INTEGER,
    PRIMARY KEY(work,entry)
) WITHOUT ROWID;
CREATE INDEX service_order ON service_ready(rank,owners,last,effort,waiting,work,entry);
CREATE INDEX service_share ON service_ready(entry);
CREATE TEMP TRIGGER note_recipient AFTER INSERT ON main.service_work WHEN NOT new.audit BEGIN
    INSERT OR IGNORE INTO service_new VALUES(new.work);
END;
CREATE TEMP TRIGGER change_recipient AFTER UPDATE ON main.service_recipient
WHEN NOT EXISTS (SELECT 1 FROM service_new WHERE work=new.work) BEGIN
    INSERT OR IGNORE INTO service_dirty VALUES(new.work,new.entry);
END;
CREATE TEMP TRIGGER forget_recipient AFTER DELETE ON main.service_recipient
WHEN NOT EXISTS (SELECT 1 FROM service_new WHERE work=old.work) BEGIN
    DELETE FROM service_dirty WHERE work=old.work AND entry=old.entry;
    DELETE FROM service_ready WHERE work=old.work AND entry=old.entry;
END;
CREATE TEMP TRIGGER note_owner AFTER INSERT ON main.service_assignment BEGIN
    UPDATE service_ready SET owners=owners+1 WHERE entry=new.entry;
END;
CREATE TEMP TRIGGER release_owner AFTER DELETE ON main.service_assignment BEGIN
    UPDATE service_ready SET owners=owners-1 WHERE entry=old.entry;
END;
CREATE TEMP TRIGGER note_effort AFTER INSERT ON main.service_effort BEGIN
    UPDATE service_ready SET last=new.last,effort=new.charged_ns WHERE entry=new.entry;
END;
CREATE TEMP TRIGGER note_more_effort AFTER UPDATE ON main.service_effort BEGIN
    UPDATE service_ready SET last=new.last,effort=new.charged_ns WHERE entry=new.entry;
END;
