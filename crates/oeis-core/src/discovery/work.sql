-- The publisher is the only writer. All charges follow their owning transaction.
CREATE TABLE IF NOT EXISTS continuation_checks(
    kind INTEGER, key ANY, part ANY, value BLOB NOT NULL CHECK(length(value)=32),
    PRIMARY KEY(kind,key,part)) WITHOUT ROWID, STRICT;
CREATE TABLE IF NOT EXISTS work_clock(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), tick INTEGER NOT NULL,
    turn INTEGER NOT NULL, used INTEGER NOT NULL CHECK(used>=0)) STRICT;
INSERT OR IGNORE INTO work_clock VALUES(1,0,0,0);
CREATE TABLE IF NOT EXISTS work_items(
    id TEXT PRIMARY KEY, demand TEXT NOT NULL, execution BLOB NOT NULL,
    queue TEXT NOT NULL, manifest BLOB NOT NULL,
    born INTEGER NOT NULL, waiting INTEGER NOT NULL, owner TEXT,
    state TEXT NOT NULL CHECK(state IN ('ready','leased','parked')),
    reason TEXT NOT NULL, epoch INTEGER NOT NULL, attempt INTEGER NOT NULL,
    allowance INTEGER NOT NULL, slice_limit INTEGER NOT NULL,
    CHECK((state='leased')=(owner IS NOT NULL))) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS work_lease ON work_items(execution) WHERE state='leased';
CREATE INDEX IF NOT EXISTS work_demand ON work_items(demand);
CREATE INDEX IF NOT EXISTS parked_items ON work_items(id) WHERE state='parked';
CREATE INDEX IF NOT EXISTS checking_owner ON work_items(execution,born) WHERE state='ready' AND queue='check';
CREATE TABLE IF NOT EXISTS work_load(
    id TEXT PRIMARY KEY, bytes INTEGER NOT NULL, recipients INTEGER NOT NULL DEFAULT 0,
    unresolved INTEGER NOT NULL DEFAULT 0, gaps TEXT NOT NULL DEFAULT '{}',
    extra INTEGER DEFAULT 0) STRICT;
CREATE TRIGGER IF NOT EXISTS forget_load AFTER DELETE ON work_items BEGIN
      DELETE FROM work_load WHERE id=old.id;
    END;
CREATE TABLE IF NOT EXISTS work_pages(
    work TEXT, page INTEGER, data BLOB, PRIMARY KEY(work,page)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS work_gaps(
    work TEXT, entry TEXT, page INTEGER, reason TEXT, cursor BLOB, PRIMARY KEY(work,entry)) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS forget_pages AFTER DELETE ON work_items BEGIN
      DELETE FROM work_pages WHERE work=old.id;
      DELETE FROM work_gaps WHERE work=old.id;
    END;
CREATE INDEX IF NOT EXISTS work_fifo ON work_items(waiting,id) WHERE state='ready';
CREATE INDEX IF NOT EXISTS work_class ON work_items(queue,waiting,id) WHERE state='ready';
CREATE TABLE IF NOT EXISTS work_objects(
    digest BLOB PRIMARY KEY, payload BLOB NOT NULL, pins INTEGER NOT NULL CHECK(pins>0)) STRICT;
CREATE TRIGGER IF NOT EXISTS charge_work_pages_INSERT AFTER INSERT ON work_pages BEGIN
    UPDATE work_clock SET used=used+length(new.data);
    UPDATE work_load SET extra=extra+length(new.data) WHERE id=new.work;
END;
CREATE TRIGGER IF NOT EXISTS charge_work_pages_DELETE AFTER DELETE ON work_pages BEGIN
    UPDATE work_clock SET used=used-length(old.data);
    UPDATE work_load SET extra=extra-length(old.data) WHERE id=old.work;
END;
CREATE TRIGGER IF NOT EXISTS charge_work_gaps_INSERT AFTER INSERT ON work_gaps BEGIN
    UPDATE work_clock SET used=used+coalesce(length(new.cursor),0);
    UPDATE work_load SET extra=extra+coalesce(length(new.cursor),0) WHERE id=new.work;
END;
CREATE TRIGGER IF NOT EXISTS charge_work_gaps_DELETE AFTER DELETE ON work_gaps BEGIN
    UPDATE work_clock SET used=used-coalesce(length(old.cursor),0);
    UPDATE work_load SET extra=extra-coalesce(length(old.cursor),0) WHERE id=old.work;
END;

-- The clock counts distinct objects. Active owners reserve their full working
-- set, including pins shared with parked owners.
CREATE TABLE IF NOT EXISTS work_flow(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    active INTEGER NOT NULL CHECK(active>=0), charge INTEGER NOT NULL CHECK(charge>=0),
    added INTEGER NOT NULL, removed INTEGER NOT NULL, parked INTEGER NOT NULL,
    reactivated INTEGER NOT NULL, discarded INTEGER NOT NULL) STRICT;
INSERT OR IGNORE INTO work_flow VALUES(1,0,0,0,0,0,0,0);
CREATE TRIGGER IF NOT EXISTS admit_work AFTER INSERT ON work_items BEGIN
      UPDATE work_flow SET active=active+(new.state!='parked'),added=added+1;
    END;
CREATE TRIGGER IF NOT EXISTS retire_work BEFORE DELETE ON work_items BEGIN
      UPDATE work_flow SET active=active-(old.state!='parked'),removed=removed+1,
        discarded=discarded+(old.state='parked'),
        charge=charge-CASE WHEN old.state='parked' THEN 0 ELSE
          (SELECT bytes+extra FROM work_load WHERE id=old.id) END;
    END;
CREATE TRIGGER IF NOT EXISTS suspend_work AFTER UPDATE OF state ON work_items
    WHEN (new.state='parked')!=(old.state='parked') BEGIN
      UPDATE work_flow SET active=active+(old.state='parked')-(new.state='parked'),
        parked=parked+(new.state='parked'),reactivated=reactivated+(old.state='parked'),
        charge=charge+((old.state='parked')-(new.state='parked'))*(SELECT bytes+extra FROM work_load WHERE id=new.id);
    END;
CREATE TRIGGER IF NOT EXISTS open_load AFTER INSERT ON work_load
    WHEN EXISTS(SELECT 1 FROM work_items WHERE id=new.id AND state!='parked') BEGIN
      UPDATE work_flow SET charge=charge+new.bytes+new.extra;
    END;
CREATE TRIGGER IF NOT EXISTS resize_load AFTER UPDATE OF bytes,extra ON work_load
    WHEN EXISTS(SELECT 1 FROM work_items WHERE id=new.id AND state!='parked') BEGIN
      UPDATE work_flow SET charge=charge+new.bytes+new.extra-old.bytes-old.extra;
    END;
CREATE INDEX IF NOT EXISTS live_queues ON work_items(queue,execution) WHERE state!='parked';
CREATE TABLE IF NOT EXISTS work_intake(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), prior INTEGER NOT NULL, next_turn INTEGER NOT NULL) STRICT;
CREATE INDEX IF NOT EXISTS repair_order ON work_items(waiting,id) WHERE state='parked';
CREATE TABLE IF NOT EXISTS work_repair(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), through INTEGER NOT NULL,
    visited INTEGER NOT NULL, tiers INTEGER NOT NULL) STRICT;

CREATE TABLE IF NOT EXISTS replay_inputs(id INTEGER PRIMARY KEY CHECK(id=1), config BLOB);
-- Keep this as the unmarked, byte-checked layout. The binary trials
-- replace it only on empty stores and bind their version in storage_trial.
-- Admission publishes the receipt and its evaluation_counts deltas together.
CREATE TABLE IF NOT EXISTS proposals_seen(id TEXT PRIMARY KEY, digest TEXT, failed BLOB);
CREATE TABLE IF NOT EXISTS evaluation_counts(key TEXT PRIMARY KEY, n INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS comparison_log(key TEXT PRIMARY KEY,data BLOB);
CREATE TABLE IF NOT EXISTS rewrite_counts(
    channel TEXT,rule TEXT,metric TEXT,n INTEGER NOT NULL,PRIMARY KEY(channel,rule,metric)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS visible_behaviors(id BLOB PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS visible_order(
    seq INTEGER PRIMARY KEY, work TEXT UNIQUE, request BLOB, delta BLOB, slot INTEGER, born INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS rewrite_decisions(proposal TEXT PRIMARY KEY, disposition TEXT, scopes TEXT);
CREATE TABLE IF NOT EXISTS verified_source(evaluation TEXT, entry TEXT, stamp TEXT,
                                          PRIMARY KEY(evaluation,entry));

-- An earlier, unreserved delivery has neither an owner nor a birth tick.
CREATE INDEX IF NOT EXISTS delivery_fifo ON visible_order(
    (work IS NOT NULL OR born IS NOT NULL),coalesce(slot,seq),seq);
CREATE INDEX IF NOT EXISTS delivery_age ON visible_order(born);
CREATE TABLE IF NOT EXISTS visible_load(id INTEGER PRIMARY KEY CHECK(id=1), n INTEGER, bytes INTEGER);
INSERT OR IGNORE INTO visible_load VALUES(1,0,0);
CREATE TRIGGER IF NOT EXISTS reserve_delivery AFTER INSERT ON visible_order BEGIN
  INSERT INTO continuation_checks VALUES(5,new.seq,0,
    oeis_continuation(5,new.seq,new.work,new.request,new.delta,new.slot,new.born));
  UPDATE visible_load SET n=n+1,bytes=bytes+length(new.request)+coalesce(length(new.delta),0);
END;
CREATE TRIGGER IF NOT EXISTS update_delivery AFTER UPDATE OF delta ON visible_order BEGIN
  -- Earlier unreserved deliveries may complete a NULL delta by direct update.
  UPDATE continuation_checks SET value=oeis_continuation(5,new.seq,new.work,new.request,new.delta,new.slot,new.born)
    WHERE kind=5 AND key=new.seq AND part=0 AND old.delta IS NULL AND old.work IS NULL;
  UPDATE visible_load SET bytes=bytes+coalesce(length(new.delta),0)-coalesce(length(old.delta),0);
END;
CREATE TRIGGER IF NOT EXISTS release_delivery AFTER DELETE ON visible_order BEGIN
  -- Only a consumer or an explicit reservation cancellation may retire
  -- the check. A missing row must leave evidence of the lost delivery.
  UPDATE visible_load SET n=n-1,bytes=bytes-length(old.request)-coalesce(length(old.delta),0);
END;


CREATE TRIGGER IF NOT EXISTS forget_continuation AFTER DELETE ON work_items BEGIN
    -- The owner explicitly retires the work identity and outstanding
    -- gaps after settlement. Only the subordinate pages and load cascade.
    DELETE FROM continuation_checks WHERE kind IN (2,3) AND key=old.id;
END;
