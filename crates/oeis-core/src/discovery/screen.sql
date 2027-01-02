-- One comparison-free visible partition per frozen evaluation. Its first
-- lease owns outstanding ranges. Later occurrences never own b-file pages.
CREATE TABLE IF NOT EXISTS screen_roots(
    evaluation TEXT PRIMARY KEY,
    owner TEXT NOT NULL UNIQUE,
    identity BLOB NOT NULL,
    requested BLOB NOT NULL,
    certificate BLOB
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS screen_waiters(
    work TEXT PRIMARY KEY,
    evaluation TEXT NOT NULL REFERENCES screen_roots(evaluation),
    origins BLOB
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS screen_pending ON screen_waiters(evaluation,work);
CREATE TRIGGER IF NOT EXISTS screen_insert AFTER INSERT ON screen_roots BEGIN
    INSERT INTO continuation_checks VALUES(10,new.evaluation,0,
        oeis_continuation(10,new.evaluation,new.owner,new.identity,new.requested,new.certificate));
END;
CREATE TRIGGER IF NOT EXISTS screen_update AFTER UPDATE ON screen_roots BEGIN
    UPDATE continuation_checks SET value=oeis_continuation(10,new.evaluation,new.owner,
        new.identity,new.requested,new.certificate) WHERE kind=10 AND key=new.evaluation;
    SELECT CASE WHEN changes()!=1 THEN raise(ABORT,'missing screen witness') END;
END;
CREATE TRIGGER IF NOT EXISTS screen_wait AFTER INSERT ON screen_waiters BEGIN
    INSERT INTO continuation_checks VALUES(11,new.work,0,
        oeis_continuation(11,new.work,new.evaluation,new.origins));
END;
CREATE TRIGGER IF NOT EXISTS screen_scored AFTER UPDATE ON screen_waiters BEGIN
    UPDATE continuation_checks SET value=oeis_continuation(11,new.work,new.evaluation,new.origins)
        WHERE kind=11 AND key=new.work;
    SELECT CASE WHEN changes()!=1 THEN raise(ABORT,'missing waiter witness') END;
END;
CREATE TRIGGER IF NOT EXISTS screen_release AFTER DELETE ON screen_waiters BEGIN
    DELETE FROM continuation_checks WHERE kind=11 AND key=old.work;
    SELECT CASE WHEN changes()!=1 THEN raise(ABORT,'missing waiter witness') END;
END;

-- A thousand ready occurrences can share one executable. The admission
-- poll reads one row, independently checked against work_items on recovery.
CREATE TABLE IF NOT EXISTS screen_runnable(
    execution BLOB PRIMARY KEY,
    n INTEGER NOT NULL CHECK(n>=0),
    leased INTEGER NOT NULL CHECK(leased BETWEEN 0 AND 1),
    fresh INTEGER NOT NULL CHECK(fresh BETWEEN 0 AND n),
    serving INTEGER NOT NULL CHECK(serving BETWEEN 0 AND leased)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS screen_capacity(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    ready INTEGER NOT NULL, fresh INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS screen_add AFTER INSERT ON screen_runnable BEGIN
    UPDATE screen_capacity SET ready=ready+(new.n>0 AND NOT new.leased),
        fresh=fresh+(new.serving OR (new.fresh AND NOT new.leased));
END;
CREATE TRIGGER IF NOT EXISTS screen_move AFTER UPDATE ON screen_runnable BEGIN
    UPDATE screen_capacity SET ready=ready+(new.n>0 AND NOT new.leased)-(old.n>0 AND NOT old.leased),
        fresh=fresh+(new.serving OR (new.fresh AND NOT new.leased))-(old.serving OR (old.fresh AND NOT old.leased));
END;
CREATE TRIGGER IF NOT EXISTS screen_admit AFTER INSERT ON work_items
WHEN new.state='leased' OR (new.state='ready' AND new.queue!='maintenance') BEGIN
    INSERT INTO screen_runnable VALUES(new.execution,
        new.state='ready' AND new.queue!='maintenance', new.state='leased',
        new.state='ready' AND new.queue='fresh', new.state='leased' AND new.queue='fresh')
    ON CONFLICT(execution) DO UPDATE SET n=n+excluded.n, leased=leased+excluded.leased,
        fresh=fresh+excluded.fresh, serving=serving+excluded.serving;
END;
CREATE TRIGGER IF NOT EXISTS screen_change AFTER UPDATE OF state,queue ON work_items
WHEN old.state!=new.state OR old.queue!=new.queue BEGIN
    UPDATE screen_runnable SET n=n-(old.state='ready' AND old.queue!='maintenance'),
        leased=leased-(old.state='leased'), fresh=fresh-(old.state='ready' AND old.queue='fresh'),
        serving=serving-(old.state='leased' AND old.queue='fresh') WHERE execution=old.execution;
    INSERT INTO screen_runnable VALUES(new.execution,
        new.state='ready' AND new.queue!='maintenance', new.state='leased',
        new.state='ready' AND new.queue='fresh', new.state='leased' AND new.queue='fresh')
    ON CONFLICT(execution) DO UPDATE SET n=n+excluded.n, leased=leased+excluded.leased,
        fresh=fresh+excluded.fresh, serving=serving+excluded.serving;
    DELETE FROM screen_runnable WHERE execution=old.execution AND n=0 AND leased=0;
END;
CREATE TRIGGER IF NOT EXISTS screen_retire BEFORE DELETE ON work_items BEGIN
    UPDATE screen_runnable SET n=n-(old.state='ready' AND old.queue!='maintenance'),
        leased=leased-(old.state='leased'), fresh=fresh-(old.state='ready' AND old.queue='fresh'),
        serving=serving-(old.state='leased' AND old.queue='fresh') WHERE execution=old.execution;
    DELETE FROM screen_runnable WHERE execution=old.execution AND n=0 AND leased=0;
END;
INSERT INTO screen_runnable
    SELECT execution,sum(state='ready' AND queue!='maintenance'),sum(state='leased'),
        sum(state='ready' AND queue='fresh'),sum(state='leased' AND queue='fresh')
    FROM work_items WHERE NOT EXISTS (SELECT 1 FROM screen_capacity)
        AND (state='leased' OR (state='ready' AND queue!='maintenance')) GROUP BY execution;
INSERT OR IGNORE INTO screen_capacity SELECT 1,coalesce(sum(n>0 AND NOT leased),0),
    coalesce(sum(serving OR (fresh AND NOT leased)),0) FROM screen_runnable;
