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
CREATE TABLE evidence_occurrences(
    ordinal INTEGER PRIMARY KEY, identity BLOB NOT NULL CHECK(length(identity)=32),
    generation INTEGER NOT NULL, entry TEXT NOT NULL,
    representative INTEGER NOT NULL CHECK(representative IN (0,1)),
    status TEXT NOT NULL, reason TEXT NOT NULL, prefix INTEGER NOT NULL, matched INTEGER NOT NULL,
    block INTEGER NOT NULL REFERENCES evidence_blocks DEFERRABLE INITIALLY DEFERRED, slot INTEGER NOT NULL,
    binding INTEGER NOT NULL REFERENCES evidence_objects,
    proof INTEGER NOT NULL REFERENCES evidence_objects,
    -- One live attempt can qualify several recipients in a later epoch.
    proposal BLOB, evaluation BLOB,
    -- Indexed when selection is a shared object. A donor already has the binding.
    selection INTEGER REFERENCES evidence_objects,
    CHECK ((proposal IS NULL) = (evaluation IS NULL)),
    CHECK ((proposal IS NULL) = (status!='reusable'))
) STRICT;
-- Predicate expressions are the public text identities used by publication.
-- Keep one tree per lookup dimension. NULL offers have no membership edge.
CREATE UNIQUE INDEX evidence_identity ON evidence_occurrences(lower(hex(identity)));
CREATE UNIQUE INDEX evidence_routes ON evidence_occurrences(lower(hex(proposal)),entry)
    WHERE proposal IS NOT NULL;
CREATE INDEX evidence_review ON evidence_occurrences(status,entry,ordinal);
CREATE INDEX evidence_members ON evidence_occurrences(entry) WHERE representative;
CREATE INDEX evidence_origins ON evidence_occurrences(evaluation,ordinal) WHERE evaluation IS NOT NULL;
