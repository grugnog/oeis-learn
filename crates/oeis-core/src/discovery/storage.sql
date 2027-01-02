-- Immutable payloads are local to the verified publication. Public IDs and order
-- are independent of dictionary insertion order.
CREATE TABLE evidence_objects(
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    digest BLOB NOT NULL CHECK(length(digest)=32),
    payload BLOB NOT NULL,
    UNIQUE(kind,digest)
) STRICT;
CREATE TABLE evidence_session(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    domain TEXT NOT NULL, pins BLOB NOT NULL, layout TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0 CHECK(completed IN (0,1))
) STRICT;
-- Keep this installed DDL byte-for-byte. Writers leave payload NULL and
-- readers require one indexed row group in a verified shard.
CREATE TABLE evidence_blocks(
    id INTEGER PRIMARY KEY,
    first_ordinal INTEGER NOT NULL UNIQUE, records INTEGER NOT NULL CHECK(records>0),
    payload_bytes INTEGER NOT NULL, stored_bytes INTEGER NOT NULL,
    digest BLOB NOT NULL CHECK(length(digest)=32),
    chain BLOB NOT NULL CHECK(length(chain)=32),
    payload BLOB,
    -- A block is either an inline SQLite payload or one indexed row group.
    -- External blocks in a commit authenticate the same complete file.
    shard INTEGER, group_no INTEGER, shard_bytes INTEGER,
    CHECK ((payload IS NOT NULL AND shard IS NULL AND group_no IS NULL AND shard_bytes IS NULL)
        OR (payload IS NULL AND shard IS NOT NULL AND shard>0 AND group_no IS NOT NULL AND group_no>=0
            AND shard_bytes IS NOT NULL AND shard_bytes>=stored_bytes))
) STRICT;
