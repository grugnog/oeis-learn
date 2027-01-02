-- A check lease can visit one page, but every live recipient competes for
-- the oldest turn. A partial cursor is owned here instead of work_objects.
CREATE TABLE IF NOT EXISTS service_work(
    work TEXT PRIMARY KEY, evaluation TEXT NOT NULL, audit INTEGER NOT NULL CHECK(audit IN (0,1))
) STRICT;
CREATE TABLE IF NOT EXISTS service_recipient(
    work TEXT, entry TEXT, page INTEGER NOT NULL, born INTEGER NOT NULL,
    waiting INTEGER NOT NULL, depth INTEGER NOT NULL, extent INTEGER, cursor BLOB,
    PRIMARY KEY(work,entry), CHECK(waiting>=born AND depth>=0 AND depth<extent)
) WITHOUT ROWID, STRICT;
CREATE INDEX IF NOT EXISTS service_fifo ON service_recipient(waiting,work,entry);
CREATE INDEX IF NOT EXISTS service_page ON service_recipient(work,page);
CREATE INDEX IF NOT EXISTS service_resume ON service_recipient(work,entry) WHERE cursor IS NOT NULL;
CREATE INDEX IF NOT EXISTS service_entry ON service_recipient(entry);
CREATE TABLE IF NOT EXISTS service_assignment(
    work TEXT, entry TEXT, epoch INTEGER NOT NULL, decision TEXT,
    PRIMARY KEY(work,entry)
) WITHOUT ROWID, STRICT;
CREATE INDEX IF NOT EXISTS service_busy ON service_assignment(entry);
CREATE TABLE IF NOT EXISTS service_effort(
    entry TEXT PRIMARY KEY, charged_ns INTEGER NOT NULL CHECK(charged_ns>=0),
    last INTEGER NOT NULL, turns INTEGER NOT NULL CHECK(turns>0)
) WITHOUT ROWID, STRICT;
CREATE TABLE IF NOT EXISTS service_clock(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), initialized INTEGER NOT NULL CHECK(initialized IN (0,1)),
    dispatched INTEGER NOT NULL, oldest INTEGER NOT NULL, charged_ns INTEGER NOT NULL,
    CHECK(charged_ns>=0 AND dispatched>=oldest AND oldest>=0)
) STRICT;
INSERT OR IGNORE INTO service_clock VALUES(1,0,0,0,0);
CREATE TRIGGER IF NOT EXISTS charge_service_insert AFTER INSERT ON service_recipient
    WHEN new.cursor IS NOT NULL BEGIN
    UPDATE work_clock SET used=used+length(new.cursor);
    UPDATE work_load SET extra=extra+length(new.cursor) WHERE id=new.work;
END;
CREATE TRIGGER IF NOT EXISTS charge_service_update AFTER UPDATE OF cursor ON service_recipient BEGIN
    UPDATE work_clock SET used=used+length(new.cursor)-coalesce(length(old.cursor),0);
    UPDATE work_load SET extra=extra+length(new.cursor)-coalesce(length(old.cursor),0) WHERE id=new.work;
END;
CREATE TRIGGER IF NOT EXISTS charge_service_delete AFTER DELETE ON service_recipient
    WHEN old.cursor IS NOT NULL BEGIN
    UPDATE work_clock SET used=used-length(old.cursor);
    UPDATE work_load SET extra=extra-length(old.cursor) WHERE id=old.work;
END;
