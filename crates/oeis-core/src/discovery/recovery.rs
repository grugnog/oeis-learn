//! Work-file side of the paused checkpoint. Use a single SQLite backup
//! step while publication is frozen. Busy or lost ownership is a failure,
//! never permission to publish a partial pair or rewind to an older save.

use super::{continuation, store::sqlite_error};
use crate::{identity, workers::scheduler::Obligation};
use pyo3::{
    exceptions::{PyRuntimeError, PyValueError},
    prelude::*,
};
use rusqlite::{
    backup::{Backup, StepResult},
    Connection, OpenFlags,
};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    fmt::Write,
    fs::{File, OpenOptions},
    io::Write as _,
    os::unix::{ffi::OsStrExt, fs::MetadataExt},
    path::Path,
};

pub(super) fn open_reader(path: &Path, immutable: bool) -> PyResult<Connection> {
    let flags = OpenFlags::SQLITE_OPEN_READ_ONLY
        | OpenFlags::SQLITE_OPEN_NO_MUTEX
        | OpenFlags::SQLITE_OPEN_NOFOLLOW;
    if !immutable {
        return Connection::open_with_flags(path, flags).map_err(sqlite_error);
    }
    if path.is_symlink() || path.file_name().is_some_and(|s| s == "current.sqlite") {
        return Err(PyValueError::new_err(
            "immutable reads require a standalone work image",
        ));
    }
    for extension in ["-wal", "-journal"] {
        let mut name = path.as_os_str().to_owned();
        name.push(extension);
        let sidecar = Path::new(&name);
        if sidecar.is_symlink() || sidecar.try_exists()? && sidecar.metadata()?.len() != 0 {
            return Err(PyValueError::new_err(
                "nonempty or indirect work image sidecar",
            ));
        }
    }
    // Escape URI metacharacters and non-UTF8 paths. SQLite must never
    // create a journal, WAL or SHM file beside a stopped source.
    let mut uri = String::from("file:");
    for &byte in path.as_os_str().as_bytes() {
        if byte.is_ascii_alphanumeric() || b"/.-_".contains(&byte) {
            uri.push(byte as char);
        } else {
            write!(uri, "%{byte:02x}").unwrap();
        }
    }
    uri.push_str("?mode=ro&immutable=1");
    Connection::open_with_flags(uri, flags | OpenFlags::SQLITE_OPEN_URI).map_err(sqlite_error)
}

pub(super) fn open_writer(path: &Path) -> PyResult<Connection> {
    let flags = OpenFlags::SQLITE_OPEN_READ_WRITE
        | OpenFlags::SQLITE_OPEN_CREATE
        | OpenFlags::SQLITE_OPEN_NO_MUTEX
        | OpenFlags::SQLITE_OPEN_NOFOLLOW;
    let db = Connection::open_with_flags(path, flags).map_err(sqlite_error)?;
    // Refuse an unsupported image before even changing its journal mode.
    require_layout(&db)?;
    if path
        .file_name()
        .is_some_and(|name| name == "current.sqlite")
    {
        live_policy(&db)?;
    }
    db.set_prepared_statement_cache_capacity(256);
    db.execute_batch("PRAGMA foreign_keys=ON; PRAGMA recursive_triggers=ON;")
        .map_err(sqlite_error)?;
    Ok(db)
}

// The published layout has text receipt keys, full failed payloads and a
// snapshot and epoch on every step. Reject retired markers without reading
// their contents, including on an empty or partially created trial image.
fn check_layout(db: &Connection) -> rusqlite::Result<()> {
    if db.table_exists(Some("main"), "storage_trial")?
        || db.table_exists(Some("main"), "learning_boundary_v1")?
        || (db.table_exists(None, "learning_steps")?
            && (!db.column_exists(None, "learning_steps", "snapshot")?
                || !db.column_exists(None, "learning_steps", "epoch")?))
    {
        return Err(rusqlite::Error::InvalidQuery);
    }
    if db.table_exists(None, "proposals_seen")? {
        let columns: String = db.query_row(
            "SELECT group_concat(name||':'||upper(type),',') FROM pragma_table_info('proposals_seen')",
            [], |row| row.get(0))?;
        if columns != "id:TEXT,digest:TEXT,failed:BLOB" {
            return Err(rusqlite::Error::InvalidQuery);
        }
    }
    Ok(())
}

pub(super) fn require_layout(db: &Connection) -> PyResult<()> {
    check_layout(db).map_err(|_| invalid("invalid storage layout"))
}

/// Fresh tables include all current columns. No historical data is inspected
/// during ordinary construction. The caller owns the encompassing transaction.
pub(super) fn initialize_work(db: &Connection) -> PyResult<()> {
    require_layout(db)?;
    if continuation::version(db).map_err(sqlite_error)? != 0
        || db.table_exists(None, "work_items").map_err(sqlite_error)?
    {
        if continuation::version(db).map_err(sqlite_error)? != continuation::VERSION
            || !continuation::current(db).map_err(sqlite_error)?
        {
            return Err(invalid("invalid continuation ledger schema"));
        }
        return Ok(());
    }
    db.execute_batch(include_str!("work.sql"))
        .map_err(sqlite_error)?;
    extend(db)?;
    continuation::initialize(db, false).map_err(sqlite_error)
}

fn extend(db: &Connection) -> PyResult<()> {
    super::schedule::install(db).map_err(sqlite_error)?;
    db.execute_batch(include_str!("screen.sql"))
        .map_err(sqlite_error)
}

/// Only a verified training pair goes through this path. Reader copies (in
/// particular migration inventories) retain their original table layout.
fn upgrade(db: &mut Connection) -> PyResult<()> {
    super::continuation::register(db).map_err(sqlite_error)?;
    db.execute_batch("PRAGMA foreign_keys=ON; PRAGMA recursive_triggers=ON;")
        .map_err(sqlite_error)?;
    let tx = db.transaction().map_err(sqlite_error)?;
    let has = |table: &str| tx.table_exists(None, table).map_err(sqlite_error);
    let current = continuation::current(&tx).map_err(sqlite_error)?;
    if !current && continuation::version(&tx).map_err(sqlite_error)? != 0 {
        return Err(invalid("invalid continuation ledger schema"));
    }
    let prior_flow = has("work_flow")?;
    let prior_checks = has("continuation_checks")?;
    if !current {
        tx.execute_batch(
            "DROP TRIGGER IF EXISTS reserve_delivery;
            DROP TRIGGER IF EXISTS update_delivery; DROP TRIGGER IF EXISTS release_delivery;
            DROP TRIGGER IF EXISTS forget_gap; DROP TRIGGER IF EXISTS forget_continuation;",
        )
        .map_err(sqlite_error)?;
    }
    let prior_load = has("visible_load")?;
    let legacy = has("visible_delivery")?;
    for (table, column, definition) in [
        ("visible_order", "slot", "INTEGER"),
        ("visible_order", "born", "INTEGER DEFAULT 0"),
        // Earlier aggregates have no recoverable first-use step.
        ("learning_use", "first_step", "INTEGER"),
        ("work_load", "extra", "INTEGER DEFAULT 0"),
    ] {
        if has(table)?
            && !tx
                .column_exists(None, table, column)
                .map_err(sqlite_error)?
        {
            tx.execute_batch(&format!(
                "ALTER TABLE {table} ADD COLUMN {column} {definition}"
            ))
            .map_err(sqlite_error)?;
        }
    }
    if legacy && !current {
        // Rebuild the earlier index with the unreserved prefix ahead of
        // every owner slot. Ties within a slot still use insertion order.
        tx.execute_batch("DROP INDEX IF EXISTS delivery_fifo")
            .map_err(sqlite_error)?;
    }
    if !current {
        tx.execute_batch(include_str!("work.sql"))
            .map_err(sqlite_error)?;
    }
    if !prior_flow {
        super::ledger::backfill(&tx)?;
        tx.execute_batch(
            "UPDATE work_flow SET (active,charge)=(
            SELECT count(*),coalesce(sum(bytes+extra),0)
            FROM work_items JOIN work_load USING(id) WHERE state!='parked')",
        )
        .map_err(sqlite_error)?;
    }
    if !prior_load {
        tx.execute_batch(
            "UPDATE visible_load SET (n,bytes)=(
            SELECT count(*),coalesce(sum(length(request)+coalesce(length(delta),0)),0)
            FROM visible_order)",
        )
        .map_err(sqlite_error)?;
    }
    if !current || continuation::version(&tx).map_err(sqlite_error)? == continuation::PREVIOUS {
        extend(&tx)?;
        continuation::initialize(&tx, prior_checks).map_err(sqlite_error)?;
    }
    if legacy {
        // Preserve the original sequence in slot and let SQLite allocate
        // noncolliding row IDs. A NULL delta must remain a blocking head.
        let expected: usize = tx
            .query_row("SELECT count(*) FROM visible_delivery", [], |r| r.get(0))
            .map_err(sqlite_error)?;
        let moved = tx
            .execute(
                "INSERT INTO visible_order(request,delta,slot,born)
            SELECT request,delta,seq,NULL FROM visible_delivery ORDER BY seq",
                [],
            )
            .map_err(sqlite_error)?;
        if moved != expected {
            return Err(invalid("incomplete delivery upgrade"));
        }
        tx.execute_batch("DROP TABLE visible_delivery")
            .map_err(sqlite_error)?;
    }
    tx.commit().map_err(sqlite_error)
}

// Keep the create_new descriptor until cleanup, so a replacement cannot
// reuse the inode even if the original name has since disappeared.
fn remove_created(path: &Path, created: &File) -> bool {
    let Ok(original) = created.metadata() else {
        return false;
    };
    match path.symlink_metadata() {
        Err(e) => e.kind() == std::io::ErrorKind::NotFound,
        Ok(now)
            if now.dev() == original.dev() && now.ino() == original.ino() && now.nlink() == 1 =>
        {
            std::fs::remove_file(path).is_ok()
        }
        _ => false,
    }
}

// Called only after the caller takes publisher.lock and validates the entire
// pair. Discard the reconstructible, possibly corrupt tail without ever
// attaching it to a new SQLite connection.
pub(super) fn install(source: &Connection, path: &Path, consolidate: bool) -> PyResult<Connection> {
    if !path.file_name().is_some_and(|s| s == "current.sqlite") || path.is_symlink() {
        return Err(PyValueError::new_err("invalid recovery destination"));
    }
    let version = continuation::version(source).map_err(sqlite_error)?;
    if version == continuation::PREVIOUS && !consolidate {
        return Err(invalid(
            "previous ledger requires explicit consolidation to a private destination",
        ));
    }
    if consolidate {
        for suffix in ["", "-wal", "-shm", "-journal"] {
            if path
                .with_file_name(format!("current.sqlite{suffix}"))
                .symlink_metadata()
                .is_ok()
            {
                return Err(invalid(
                    "consolidation requires an unused private destination",
                ));
            }
        }
    }
    if (consolidate || version == 0)
        && source
            .table_exists(None, "work_items")
            .map_err(sqlite_error)?
    {
        // Only the checked, read-only predecessor selected by recovery may
        // establish new witnesses. Never backfill from an editable live copy.
        if !source.is_readonly("main").map_err(sqlite_error)? {
            return Err(invalid("legacy ledger requires a verified recovery image"));
        }
        check_ledger(source, false, false)?;
    }
    let staged = path.with_file_name(format!(".restoring-{:016x}", rand::random::<u64>()));
    let owner = staged.with_extension("owner");
    let temp = OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(&staged)?;
    let mut written = None;
    let result = (|| -> PyResult<_> {
        // Bind the disposable staging name to this physical inode before
        // SQLite can write a large image. Unknown .restoring-* files are
        // never removal authority, even when they look like our names.
        let stat = temp.metadata()?;
        let receipt = written.insert(
            OpenOptions::new()
                .create_new(true)
                .write(true)
                .open(&owner)?,
        );
        writeln!(receipt, "restore/v1 {} {}", stat.dev(), stat.ino())?;
        receipt.sync_all()?;
        File::open(staged.parent().unwrap())?.sync_all()?;
        copy_into(source, &staged, upgrade)?;
        for suffix in ["-wal", "-shm", "-journal"] {
            let sidecar = path.with_file_name(format!("current.sqlite{suffix}"));
            match std::fs::remove_file(sidecar) {
                Ok(()) => (),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => (),
                Err(e) => return Err(e.into()),
            }
        }
        std::fs::rename(&staged, path)?;
        Ok(())
    })();
    // Clean up ordinary failures immediately. After a crash, the next
    // exclusive publisher can remove only the matching pair.
    if remove_created(&staged, &temp) {
        if let Some(receipt) = written {
            remove_created(&owner, &receipt);
        }
        File::open(staged.parent().unwrap())?.sync_all()?;
    }
    result?;
    drop(temp);
    open_writer(path)
}

pub(super) fn live_policy(db: &Connection) -> PyResult<()> {
    let mode: String = db
        .query_row("PRAGMA journal_mode=WAL", [], |row| row.get(0))
        .map_err(sqlite_error)?;
    if mode != "wal" {
        return Err(PyRuntimeError::new_err("work database cannot enable WAL"));
    }
    db.execute_batch("PRAGMA synchronous=NORMAL;")
        .map_err(sqlite_error)
}

fn copy(source: &Connection, dest: &mut Connection) -> PyResult<()> {
    if !source.is_autocommit() || !dest.is_autocommit() {
        return Err(PyRuntimeError::new_err(
            "cannot copy a partially published transaction",
        ));
    }
    dest.flush_prepared_statement_cache();
    let backup = Backup::new(source, dest).map_err(sqlite_error)?;
    match backup.step(-1).map_err(sqlite_error)? {
        StepResult::Done => Ok(()),
        _ => Err(PyRuntimeError::new_err(
            "work backup interrupted, retry with exclusive ownership",
        )),
    }
}

// Bind partial files to the private directory before the first large write.
// A missing receipt can never grant the sweeper permission to unlink.
fn create_stage(path: &Path) -> PyResult<File> {
    let file = OpenOptions::new().create_new(true).write(true).open(path)?;
    if let Some(folder) = path.parent().filter(|p| {
        p.file_name()
            .is_some_and(|n| n.as_bytes().starts_with(b".checkpoint-"))
    }) {
        use rustix::fs::{fsetxattr, XattrFlags};
        let tag = format!(
            "stage/v1 {} {} {}",
            folder.symlink_metadata()?.ino(),
            file.metadata()?.ino(),
            path.file_name().unwrap().to_string_lossy()
        );
        if let Err(error) = fsetxattr(
            &file,
            "user.oeis.checkpoint",
            tag.as_bytes(),
            XattrFlags::CREATE,
        ) {
            use rustix::io::Errno;
            if !matches!(error, Errno::OPNOTSUPP | Errno::NOSYS | Errno::PERM) {
                return Err(std::io::Error::from(error).into());
            }
        }
    }
    Ok(file)
}

pub(super) fn backup(source: &Connection, path: &Path) -> PyResult<()> {
    // Never truncate a predecessor or reuse a partially written destination.
    create_stage(path)?;
    copy_into(source, path, |_| Ok(()))
}

fn copy_into(
    source: &Connection,
    path: &Path,
    prepare: impl FnOnce(&mut Connection) -> PyResult<()>,
) -> PyResult<()> {
    if !source.is_autocommit() {
        return Err(PyRuntimeError::new_err(
            "cannot checkpoint inside a transaction",
        ));
    }
    let mut dest = Connection::open(path).map_err(sqlite_error)?;
    copy(source, &mut dest)?;
    let mode: String = dest
        .query_row("PRAGMA journal_mode=DELETE", [], |r| r.get(0))
        .map_err(sqlite_error)?;
    if mode != "delete" {
        return Err(PyRuntimeError::new_err("work backup is not standalone"));
    }
    prepare(&mut dest)?;
    dest.close().map_err(|(_, e)| sqlite_error(e))?;
    Ok(())
}

pub(super) fn restore(dest: &mut Connection, source: &Connection) -> PyResult<()> {
    copy(source, dest)?;
    if dest.path().is_some_and(|p| {
        Path::new(p)
            .file_name()
            .is_some_and(|s| s == "current.sqlite")
    }) {
        live_policy(dest)?;
    }
    Ok(())
}

fn invalid(reason: &'static str) -> PyErr {
    PyValueError::new_err(reason)
}

/// Reconstruct the ledger independently of the writer's incremental charges.
/// One object may occur repeatedly within a manifest. The bytes encode
/// every occurrence, while the pin count is per consuming manifest.
pub(super) fn verify_ledger(db: &Connection) -> PyResult<u64> {
    check_ledger(db, true, false)
}

fn check_ledger(db: &Connection, integrity: bool, live: bool) -> PyResult<u64> {
    // Both Freeze::begin and immutable recovery selection pass this boundary.
    require_layout(db)?;
    // A paired save runs the full SQLite check on the exact immutable
    // backup before publication. Standalone freezes always check here.
    let mut integrity_ns = 0;
    if integrity {
        let start = std::time::Instant::now();
        let check: String = db
            .query_row("PRAGMA integrity_check", [], |r| r.get(0))
            .map_err(sqlite_error)?;
        integrity_ns = start.elapsed().as_nanos() as u64;
        if check != "ok" {
            return Err(invalid("work image failed SQLite integrity check"));
        }
    }
    // The earliest ledgers had the clock, manifests and pins together.
    // Charges, paged work and aggregate flow arrived in successive releases.
    // Identify available projections without writing to an immutable image.
    let has = |table: &str| db.table_exists(None, table).map_err(sqlite_error);
    let version = continuation::version(db).map_err(sqlite_error)?;
    if version != continuation::VERSION
        && db
            .prepare_cached("SELECT 1 FROM sqlite_schema WHERE tbl_name GLOB 'service_*' OR tbl_name GLOB 'screen_*' LIMIT 1")
            .and_then(|mut s| s.exists([]))
            .map_err(sqlite_error)?
    {
        return Err(invalid("invalid continuation ledger schema"));
    }
    let current = version != 0;
    if current && !continuation::current(db).map_err(sqlite_error)? {
        return Err(invalid("invalid continuation ledger schema"));
    }
    let load = has("work_load")?;
    let flow = has("work_flow")?;
    let sealed = has("continuation_checks")?;
    if !has("work_items")? {
        if current
            || sealed
            || load
            || flow
            || has("work_clock")?
            || has("work_objects")?
            || has("replay_inputs")?
        {
            return Err(invalid("missing work manifests"));
        }
        // A standalone publication without a replay ledger can be listed.
        return Ok(integrity_ns);
    }
    if (live && continuation::version(db).map_err(sqlite_error)? != continuation::VERSION)
        || (sealed && !flow)
        || current && !(flow && sealed)
    {
        return Err(invalid("incomplete continuation ledger schema"));
    }
    let extra = load
        && db
            .column_exists(None, "work_load", "extra")
            .map_err(sqlite_error)?;
    if has("work_pages")? != extra || has("work_gaps")? != extra || flow && !extra {
        return Err(invalid("incomplete work accounting schema"));
    }
    struct Pin {
        remaining: i64,
        charge: i64,
        last_manifest: u64,
    }
    let mut pins = HashMap::new();
    let mut stored = 0i64;
    let mut objects = db
        .prepare("SELECT digest,payload,pins FROM work_objects")
        .map_err(sqlite_error)?;
    let mut rows = objects.query([]).map_err(sqlite_error)?;
    while let Some(row) = rows.next().map_err(sqlite_error)? {
        let key = row
            .get_ref(0)
            .map_err(sqlite_error)?
            .as_blob()
            .map_err(|_| invalid("damaged obligation pin"))?;
        let bytes = row
            .get_ref(1)
            .map_err(sqlite_error)?
            .as_blob()
            .map_err(|_| invalid("invalid obligation payload"))?;
        let count: i64 = row.get(2).map_err(sqlite_error)?;
        let data =
            identity::encode("obligation-result/v1", &[bytes]).map_err(PyValueError::new_err)?;
        let digest: [u8; 32] = Sha256::digest(data).into();
        if count < 1 || key != digest.as_slice() {
            return Err(invalid("damaged obligation pin"));
        }
        let charge = 32 + bytes.len() as i64;
        stored += charge;
        pins.insert(
            digest,
            Pin {
                remaining: count,
                charge,
                last_manifest: 0,
            },
        );
    }
    let mut active = 0i64;
    let mut reserved = 0i64;
    let expanded;
    let query = if extra {
        let pending = if continuation::version(db).map_err(sqlite_error)? == continuation::VERSION {
            "+ coalesce((SELECT sum(length(cursor)) FROM service_recipient WHERE work=w.id),0)"
        } else {
            ""
        };
        expanded = format!(
            "SELECT w.id,demand,queue,execution,manifest,state,l.bytes,l.extra,
            coalesce((SELECT sum(length(data)) FROM work_pages WHERE work=w.id),0)
            + coalesce((SELECT sum(length(cursor)) FROM work_gaps WHERE work=w.id),0) {pending}
         FROM work_items w LEFT JOIN work_load l USING(id)"
        );
        expanded.as_str()
    } else if load {
        "SELECT w.id,demand,queue,execution,manifest,state,l.bytes,0,0
         FROM work_items w LEFT JOIN work_load l USING(id)"
    } else {
        "SELECT id,demand,queue,execution,manifest,state,NULL,0,0 FROM work_items"
    };
    let mut items = db.prepare(query).map_err(sqlite_error)?;
    let mut rows = items.query([]).map_err(sqlite_error)?;
    let mut ordinal = 0u64;
    while let Some(row) = rows.next().map_err(sqlite_error)? {
        ordinal += 1;
        let manifest = row
            .get_ref(4)
            .map_err(sqlite_error)?
            .as_blob()
            .map_err(|_| invalid("invalid obligation manifest"))?;
        let item = Obligation::decode(manifest).map_err(PyValueError::new_err)?;
        if item.id != row.get::<_, String>(0).map_err(sqlite_error)?
            || item.demand != row.get::<_, String>(1).map_err(sqlite_error)?
            || item.queue != row.get::<_, String>(2).map_err(sqlite_error)?
            || item.refs.first() != Some(&row.get::<_, Vec<u8>>(3).map_err(sqlite_error)?)
        {
            return Err(invalid("mismatched obligation manifest"));
        }
        let mut expected = manifest.len() as i64;
        // Mark each pin in place instead of building a second set per row.
        for key in &item.refs {
            let pin = pins
                .get_mut(key.as_slice())
                .ok_or_else(|| invalid("missing obligation pin"))?;
            if pin.last_manifest != ordinal {
                pin.last_manifest = ordinal;
                pin.remaining -= 1;
                expected += pin.charge;
            }
        }
        let pages: i64 = row.get(8).map_err(sqlite_error)?;
        // Older readers backfill absent derived charges on their private copy.
        // Never excuse a wrong charge or a missing reservation under live flow.
        let charge = row.get::<_, Option<i64>>(6).map_err(sqlite_error)?;
        if (flow || pages != 0 || charge.is_some())
            && (charge != Some(expected)
                || row.get::<_, Option<i64>>(7).map_err(sqlite_error)? != Some(pages))
        {
            return Err(invalid("mismatched obligation reservation"));
        }
        stored += manifest.len() as i64 + pages;
        if row.get::<_, String>(5).map_err(sqlite_error)? != "parked" {
            active += 1;
            reserved += expected + pages;
        }
    }
    if pins.values().any(|pin| pin.remaining != 0) {
        return Err(invalid("mismatched obligation pin count"));
    }
    if db
        .query_row("SELECT used FROM work_clock WHERE singleton=1", [], |r| {
            r.get::<_, i64>(0)
        })
        .map_err(sqlite_error)?
        != stored
    {
        return Err(invalid("mismatched durable work bytes"));
    }
    if load {
        let orphan: bool = db
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM work_load l LEFT JOIN work_items w USING(id)
                    WHERE w.id IS NULL OR l.recipients<0 OR l.unresolved<0)",
                [],
                |r| r.get(0),
            )
            .map_err(sqlite_error)?;
        if orphan {
            return Err(invalid("invalid work reservation"));
        }
    }
    if extra {
        let orphan: bool = db
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM work_pages p LEFT JOIN work_items w ON w.id=p.work
                               WHERE w.id IS NULL OR p.page<0)
                OR EXISTS(SELECT 1 FROM work_gaps g LEFT JOIN work_pages p USING(work,page)
                          WHERE p.work IS NULL)",
                [],
                |r| r.get(0),
            )
            .map_err(sqlite_error)?;
        if orphan {
            return Err(invalid("orphaned work page or gap"));
        }
    }
    if flow {
        let reported: (i64, i64) = db
            .query_row(
                "SELECT active,charge FROM work_flow WHERE singleton=1",
                [],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .map_err(sqlite_error)?;
        if reported != (active, reserved) {
            return Err(invalid("mismatched active work charge"));
        }
    }
    if has("visible_load")? {
        let valid: bool = db.query_row("SELECT n=(SELECT count(*) FROM visible_order)
            AND bytes=(SELECT coalesce(sum(length(request)+coalesce(length(delta),0)),0) FROM visible_order)
            FROM visible_load WHERE id=1", [], |r| r.get(0)).map_err(sqlite_error)?;
        if !valid {
            return Err(invalid("mismatched delivery reservations"));
        }
    }
    if flow {
        let guarded = db.query_row(
            "SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='trigger' AND name='forget_continuation')",
            [], |r| r.get::<_, bool>(0)).map_err(sqlite_error)?;
        if sealed != guarded
            || (sealed && !continuation::valid(db, current).map_err(sqlite_error)?)
            || !continuation::legal_schedule(db).map_err(sqlite_error)?
        {
            return Err(invalid("damaged continuation or visible delivery"));
        }
    }
    Ok(integrity_ns)
}

pub(super) struct Freeze {
    pub ticket: u64,
    generation: u64,
    changes: u64,
    prepared: bool,
}

impl Freeze {
    pub fn begin(
        db: &Connection,
        generation: u64,
        version: Option<i64>,
        defer_integrity: bool,
    ) -> PyResult<Self> {
        if !db.is_autocommit() {
            return Err(PyRuntimeError::new_err(
                "cannot freeze a partially committed transaction",
            ));
        }
        if let Some(version) = version {
            let recorded: Option<i64> = db
                .query_row("SELECT version FROM learning_state", [], |r| r.get(0))
                .map_err(sqlite_error)?;
            if version < 0 || recorded.is_some_and(|v| version != v) {
                return Err(invalid("model version differs from frozen work"));
            }
        }
        check_ledger(db, !defer_integrity, true)?;
        Ok(Self {
            ticket: rand::random(),
            generation,
            changes: db.total_changes(),
            prepared: false,
        })
    }

    pub fn check(&self, db: &Connection, ticket: u64) -> PyResult<()> {
        if !db.is_autocommit() || self.ticket != ticket || db.total_changes() != self.changes {
            return Err(PyRuntimeError::new_err("stale frozen checkpoint"));
        }
        Ok(())
    }

    /// Prepare a synced marker while the owner is paused. The caller then
    /// performs the directory barriers and atomic rename, in that order.
    pub fn prepare(
        &mut self,
        db: &Connection,
        ticket: u64,
        path: &Path,
        data: &[u8],
    ) -> PyResult<String> {
        self.check(db, ticket)?;
        // The owner can hold these exact bytes privately across thaw. A
        // second proposal from the same freeze must never compete with it.
        if self.prepared {
            return Err(PyRuntimeError::new_err(
                "checkpoint marker already prepared",
            ));
        }
        let record: serde_json::Value =
            serde_json::from_slice(data).map_err(|_| invalid("invalid recovery marker"))?;
        let n = self.generation;
        if n == 0
            || n > 9_999_999_999_999_999
            || record["generation"].as_u64() != Some(n)
            || record["format"].as_u64() != Some(1)
            || record
                .get("summary")
                .is_some_and(|s| s["save_generation"].as_u64() != Some(n))
        {
            return Err(invalid("generation changed during frozen publication"));
        }
        let root = path
            .parent()
            .and_then(Path::parent)
            .ok_or_else(|| invalid("missing recovery directory"))?;
        for field in ["work", "learner"] {
            let name = record[field]
                .as_str()
                .ok_or_else(|| invalid("missing recovery segment"))?;
            if name.len() != 64 || !name.bytes().all(|b| b.is_ascii_hexdigit()) {
                return Err(invalid("invalid recovery segment"));
            }
            let target = match (field, record.get("learner_replica")) {
                ("work", _) if record.get("work_replica").is_some() => {
                    if record.get("ranges").is_some()
                        || !record["work_replica"].as_bool().unwrap_or(false)
                    {
                        return Err(invalid("invalid work replica slot"));
                    }
                    root.join(format!("{name}.replica"))
                }
                ("work", _) if record.get("ranges").is_some() => {
                    let folder = root.join("pages");
                    if !folder.symlink_metadata()?.is_dir() {
                        return Err(invalid("indirect recovery ranges"));
                    }
                    let slot = record["ranges"]["slot"]
                        .as_u64()
                        .filter(|&n| n <= 1)
                        .ok_or_else(|| invalid("invalid recovery range replica"))?;
                    let replica = folder.join(format!("replica-{slot}"));
                    let manifest = replica.join(format!("{name}.json"));
                    if !replica.symlink_metadata()?.is_dir()
                        || !manifest.symlink_metadata()?.is_file()
                    {
                        return Err(invalid("indirect recovery range manifest"));
                    }
                    let digest =
                        crate::catalog::hex_digest(&Sha256::digest(std::fs::read(&manifest)?));
                    if record["ranges"]["digest"].as_str() != Some(digest.as_str()) {
                        return Err(invalid("changed recovery range manifest"));
                    }
                    manifest
                }
                ("learner", Some(serde_json::Value::Bool(true))) => {
                    root.join(format!("{name}.replica"))
                }
                ("learner", Some(_)) => return Err(invalid("invalid learner replica slot")),
                _ => root.join(name),
            };
            if !target.symlink_metadata()?.is_file() {
                return Err(invalid("missing or indirect recovery segment"));
            }
        }
        let mut file = create_stage(path)?;
        file.write_all(data)?;
        file.sync_all()?;
        self.prepared = true;
        Ok(format!(
            "{n:016}-{}.commit",
            crate::catalog::hex_digest(&Sha256::digest(data))
        ))
    }
}
