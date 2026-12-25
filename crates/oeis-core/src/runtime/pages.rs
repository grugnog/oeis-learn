//! Exact cross-slice executions. The durable evidence, cursors and active
//! visible answers live with the publisher. These derived pages let a
//! different worker consume a comparison, probe or sibling's earlier call.
//! Only the current signed-index page is decoded during an ordered scan.
use super::{reusable, Execution, ExecutionOwner, Ledger};
use crate::identity;
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{File, OpenOptions},
    os::unix::fs::MetadataExt,
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
};

pub(crate) const PRESSURE: &str = "execution page storage pressure";
type Result<T> = std::result::Result<T, String>;

type LiveOwners = Arc<dyn Fn(Vec<String>) -> Result<Vec<String>> + Send + Sync>;
type Answers = BTreeMap<(String, u64), Execution>;

/// One connection per evaluation worker, including both sides of a comparison.
pub(crate) struct PageStore {
    path: PathBuf,
    db: Mutex<Connection>,
    limit: i64,
}

#[derive(Clone)]
pub(super) struct Scope {
    store: Arc<PageStore>,
    work: String,
    live: Option<LiveOwners>,
}

pub(super) struct Pages {
    scope: Scope,
    binding: String,
    bucket: Option<String>,
    answers: Answers,
    dirty: BTreeSet<(String, u64)>,
}

// Canonical decimal strings partition signed indices into pages of 100.
// Index equality and exact limits are still checked within every page.
fn bucket(index: &str) -> &str {
    &index[..index.len().saturating_sub(2)]
}

fn lock(path: &Path) -> Result<File> {
    let file = OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)
        .map_err(|e| e.to_string())?;
    file.lock().map_err(|e| e.to_string())?;
    Ok(file)
}

/// Protect only an exact binding from duplicate execution across workers.
/// Work leases already serialize one evaluation, but a comparison can also
/// request another evaluation's original. Never stripe unrelated bindings.
struct BindingClaim(PathBuf, File);

impl BindingClaim {
    fn acquire(path: PathBuf) -> Result<Self> {
        loop {
            let file = lock(&path)?;
            // A preceding owner may have unlinked the name while we waited.
            // In that case only a newly opened descriptor can own the claim.
            if file.metadata().map_err(|e| e.to_string())?.nlink() != 0 {
                return Ok(Self(path, file));
            }
        }
    }
}

impl Drop for BindingClaim {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.0);
        let _ = self.1.unlock();
    }
}

fn sql(error: rusqlite::Error) -> String {
    format!("execution page store: {error}")
}

fn usage(db: &Connection) -> Result<i64> {
    db.query_row("SELECT bytes FROM usage WHERE singleton=1", [], |r| {
        r.get(0)
    })
    .map_err(sql)
}

impl PageStore {
    #[cfg(feature = "pyo3")]
    pub(crate) fn open(path: &str, limit: i64) -> Result<Arc<Self>> {
        if path.is_empty() || limit <= 0 {
            return Err("expected an execution store and a positive budget".into());
        }
        let path = PathBuf::from(path);
        let db = Connection::open(&path).map_err(sql)?;
        db.busy_timeout(std::time::Duration::from_secs(30))
            .map_err(sql)?;
        if db
            .query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))
            .map_err(sql)?
            < 2
        {
            let _init = lock(&path.with_extension("init.lock"))?;
            db.execute_batch("
                PRAGMA journal_mode=WAL;
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS programs(id TEXT PRIMARY KEY, binding BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS owners(
                    id TEXT REFERENCES programs ON DELETE CASCADE, work TEXT, PRIMARY KEY(id,work)
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS work_owners ON owners(work);
                CREATE TABLE IF NOT EXISTS pages(
                    id TEXT REFERENCES programs ON DELETE CASCADE, bucket TEXT, data BLOB, seal TEXT,
                    PRIMARY KEY(id,bucket)
                ) WITHOUT ROWID;
                CREATE TABLE IF NOT EXISTS usage(singleton INTEGER PRIMARY KEY, bytes INTEGER);
                INSERT OR IGNORE INTO usage VALUES(1,0);
                CREATE TRIGGER IF NOT EXISTS bind_program AFTER INSERT ON programs BEGIN
                    UPDATE usage SET bytes=bytes+length(new.binding)+128;
                END;
                CREATE TRIGGER IF NOT EXISTS forget_program AFTER DELETE ON programs BEGIN
                    UPDATE usage SET bytes=bytes-length(old.binding)-128;
                END;
                CREATE TRIGGER IF NOT EXISTS pin_execution AFTER INSERT ON owners BEGIN
                    UPDATE usage SET bytes=bytes+length(new.work)+128;
                END;
                CREATE TRIGGER IF NOT EXISTS release_execution AFTER DELETE ON owners BEGIN
                    UPDATE usage SET bytes=bytes-length(old.work)-128;
                END;
                CREATE TRIGGER IF NOT EXISTS charge AFTER INSERT ON pages BEGIN
                    UPDATE usage SET bytes=bytes+length(new.data)+length(new.bucket)+128;
                END;
                CREATE TRIGGER IF NOT EXISTS release AFTER DELETE ON pages BEGIN
                    UPDATE usage SET bytes=bytes-length(old.data)-length(old.bucket)-128;
                END;
                CREATE TRIGGER IF NOT EXISTS resize AFTER UPDATE OF data ON pages BEGIN
                    UPDATE usage SET bytes=bytes+length(new.data)-length(old.data);
                END;
                CREATE TABLE IF NOT EXISTS idle(id TEXT PRIMARY KEY REFERENCES programs ON DELETE CASCADE);
                INSERT OR IGNORE INTO idle SELECT id FROM programs p
                    WHERE NOT EXISTS(SELECT 1 FROM owners WHERE id=p.id);
                CREATE TRIGGER IF NOT EXISTS last_consumer AFTER DELETE ON owners
                    WHEN NOT EXISTS(SELECT 1 FROM owners WHERE id=old.id) BEGIN
                    INSERT OR IGNORE INTO idle VALUES(old.id);
                END;
                CREATE TRIGGER IF NOT EXISTS new_consumer AFTER INSERT ON owners BEGIN
                    DELETE FROM idle WHERE id=new.id;
                END;
                PRAGMA user_version=2;
                COMMIT;").map_err(sql)?;
        }
        db.execute_batch(
            "PRAGMA foreign_keys=ON; PRAGMA recursive_triggers=ON; PRAGMA synchronous=NORMAL;",
        )
        .map_err(sql)?;
        Ok(Arc::new(Self {
            path,
            db: Mutex::new(db),
            limit,
        }))
    }

    #[cfg(feature = "pyo3")]
    pub(crate) fn bytes(&self) -> Result<i64> {
        usage(&self.db.lock().unwrap())
    }

    /// An unreferenced program may contain millions of answers. Bound the
    /// writer interval and leave the rest resumable if this worker is lost.
    fn reclaim_idle(&self, target: i64) -> Result<bool> {
        let mut db = self.db.lock().unwrap();
        while usage(&db)? > target {
            let Some(id) = db
                .query_row("SELECT id FROM idle LIMIT 1", [], |r| r.get::<_, String>(0))
                .optional()
                .map_err(sql)?
            else {
                return Ok(false);
            };
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(sql)?;
            // Another worker can have registered the program since the read.
            tx.execute(
                "DELETE FROM pages WHERE id=?1 AND EXISTS(SELECT 1 FROM idle WHERE id=?1)
                AND bucket IN (SELECT bucket FROM pages WHERE id=?1 LIMIT 32)",
                [&id],
            )
            .map_err(sql)?;
            tx.execute(
                "DELETE FROM programs WHERE id=?1 AND EXISTS(SELECT 1 FROM idle WHERE id=?1)
                AND NOT EXISTS(SELECT 1 FROM pages WHERE id=?1)",
                [&id],
            )
            .map_err(sql)?;
            tx.commit().map_err(sql)?;
        }
        Ok(true)
    }
}

impl Scope {
    /// Probe bounded batches of links without holding a writer transaction
    /// or the connection mutex across the callback into the publisher reader.
    fn reclaim(&self, target: i64) -> Result<bool> {
        if self.store.reclaim_idle(target)? {
            return Ok(true);
        }
        let Some(lookup) = &self.live else {
            return Ok(false);
        };
        let mut cursor = (String::new(), String::new());
        loop {
            let mut links: Vec<(String, String)> = self.store.db.lock().unwrap().prepare(
                "SELECT work,id FROM owners WHERE (work,id)>(?,?) AND work!=? ORDER BY work,id LIMIT 256"
            ).map_err(sql)?.query_map(params![cursor.0, cursor.1, self.work], |r| Ok((r.get(0)?, r.get(1)?)))
                .map_err(sql)?.collect::<std::result::Result<_, _>>().map_err(sql)?;
            let Some(last) = links.last() else {
                return Ok(false);
            };
            cursor = last.clone();
            let live: BTreeSet<_> = lookup(links.iter().map(|(work, _)| work.clone()).collect())?
                .into_iter()
                .collect();
            links.retain(|(work, _)| !live.contains(work));
            if links.is_empty() {
                continue;
            }
            {
                let mut db = self.store.db.lock().unwrap();
                let tx = db
                    .transaction_with_behavior(TransactionBehavior::Immediate)
                    .map_err(sql)?;
                let mut delete = tx
                    .prepare("DELETE FROM owners WHERE work=? AND id=?")
                    .map_err(sql)?;
                for (work, id) in links {
                    delete.execute(params![work, id]).map_err(sql)?;
                }
                drop(delete);
                tx.commit().map_err(sql)?;
            }
            // A dead link need not release its program. Continue looking for
            // more until the actual allocation fits, including the new page.
            if self.store.reclaim_idle(target)? {
                return Ok(true);
            }
        }
    }

    /// Charge every change, including growth of a previously opened page.
    /// Roll back before asking about consumers. Recheck the budget in the
    /// same transaction as the eventual write, even after competing flushes.
    fn write(&self, edit: impl Fn(&Connection) -> Result<()>) -> Result<()> {
        loop {
            let target = {
                let mut db = self.store.db.lock().unwrap();
                let tx = db
                    .transaction_with_behavior(TransactionBehavior::Immediate)
                    .map_err(sql)?;
                let before = usage(&tx)?;
                edit(&tx)?;
                let after = usage(&tx)?;
                if after <= self.store.limit {
                    return tx.commit().map_err(sql);
                }
                self.store.limit - (after - before)
            };
            if target < 0 || !self.reclaim(target)? {
                return Err(PRESSURE.into());
            }
        }
    }
}

impl Pages {
    fn open(scope: &Scope, key: &[u8], binding: String) -> Result<Self> {
        let registered: Option<Vec<u8>> = scope
            .store
            .db
            .lock()
            .unwrap()
            .query_row(
                "SELECT binding FROM programs JOIN owners USING(id) WHERE id=? AND work=?",
                params![binding, scope.work],
                |r| r.get(0),
            )
            .optional()
            .map_err(sql)?;
        if let Some(saved) = registered {
            identity::digest(key, Some(&saved))?;
        } else {
            scope.write(|db| {
                db.execute(
                    "INSERT OR IGNORE INTO programs VALUES(?,?)",
                    params![binding, key],
                )
                .map_err(sql)?;
                let saved: Vec<u8> = db
                    .query_row("SELECT binding FROM programs WHERE id=?", [&binding], |r| {
                        r.get(0)
                    })
                    .map_err(sql)?;
                identity::digest(key, Some(&saved))?;
                db.execute(
                    "INSERT OR IGNORE INTO owners VALUES(?,?)",
                    params![binding, scope.work],
                )
                .map_err(sql)?;
                Ok(())
            })?;
        }
        Ok(Self {
            scope: scope.clone(),
            binding,
            bucket: None,
            answers: BTreeMap::new(),
            dirty: BTreeSet::new(),
        })
    }

    fn seal(&self, bucket: &str, data: &[u8]) -> Result<String> {
        identity::digest(
            &identity::encode(
                "execution-page/v1",
                &[self.binding.as_bytes(), bucket.as_bytes(), data],
            )?,
            None,
        )
    }

    /// An unsealed bucket has no authority, even if part of it parses. Leave
    /// the durable owner and source cursor untouched and recompute on demand.
    /// The next flush atomically replaces only the damaged bucket.
    fn read(&self, db: &Connection, key: &str) -> Result<Answers> {
        let row = db
            .query_row(
                "SELECT data,seal FROM pages WHERE id=? AND bucket=?",
                params![self.binding, key],
                |r| Ok((r.get::<_, Vec<u8>>(0)?, r.get::<_, String>(1)?)),
            )
            .optional();
        let (data, seal) = match row {
            Ok(None) | Err(rusqlite::Error::InvalidColumnType(..)) => return Ok(Answers::new()),
            Err(error) => return Err(sql(error)),
            Ok(Some(row)) => row,
        };
        if self.seal(key, &data)? != seal {
            return Ok(Answers::new());
        }
        let rows: Vec<(u64, Execution)> =
            serde_json::from_slice(&data).map_err(|e| e.to_string())?;
        let mut answers = Answers::new();
        for (fuel, answer) in rows {
            identity::decimal(&answer.index)?;
            if !reusable(&answer)
                || bucket(&answer.index) != key
                || answers
                    .insert((answer.index.clone(), fuel), answer)
                    .is_some()
            {
                return Err("conflicting execution page".into());
            }
        }
        Ok(answers)
    }

    fn flush(&mut self) -> Result<()> {
        if self.dirty.is_empty() {
            return Ok(());
        }
        let key = self.bucket.as_deref().expect("dirty page has a key");
        self.scope.write(|db| {
            let mut merged = self.read(db, key)?;
            for k in &self.dirty {
                let answer = &self.answers[k];
                if merged
                    .insert(k.clone(), answer.clone())
                    .is_some_and(|saved| &saved != answer)
                {
                    return Err("conflicting execution page".into());
                }
            }
            let data = serde_json::to_vec(
                &merged
                    .iter()
                    .map(|((_, fuel), answer)| (fuel, answer))
                    .collect::<Vec<_>>(),
            )
            .map_err(|e| e.to_string())?;
            let seal = self.seal(key, &data)?;
            db.execute(
                "INSERT OR REPLACE INTO pages VALUES(?,?,?,?)",
                params![self.binding, key, data, seal],
            )
            .map_err(sql)?;
            Ok(())
        })?;
        self.dirty.clear();
        Ok(())
    }

    fn load(&mut self, index: &str) -> Result<()> {
        let key = bucket(index);
        if self.bucket.as_deref() == Some(key) {
            return Ok(());
        }
        self.flush()?;
        self.answers = self.read(&self.scope.store.db.lock().unwrap(), key)?;
        self.bucket = Some(key.into());
        Ok(())
    }
}

impl ExecutionOwner {
    #[cfg(feature = "pyo3")]
    pub(crate) fn share(
        &self,
        store: Arc<PageStore>,
        work: &str,
        live: Option<LiveOwners>,
    ) -> Result<()> {
        if work.is_empty() {
            return Err("missing execution store identity".into());
        }
        self.ledger.lock().unwrap().scope = Some(Scope {
            store,
            work: work.into(),
            live,
        });
        Ok(())
    }

    /// Claim exact bindings in a global order for two-sided comparisons.
    /// Neither the SQLite connection nor a writer is held during guest calls.
    pub(crate) fn with_pages<T>(
        &self,
        other: Option<&Self>,
        run: impl FnOnce() -> Result<T>,
    ) -> Result<T> {
        let scope = self.ledger.lock().unwrap().scope.clone();
        let Some(scope) = scope else { return run() };
        let mut owners = vec![self];
        if let Some(left) = other.filter(|left| left.identity() != self.identity()) {
            owners.push(left);
        }
        let bindings = owners
            .iter()
            .map(|o| identity::digest(o.identity(), None))
            .collect::<Result<Vec<_>>>()?;
        let ordered: BTreeSet<_> = bindings.iter().collect();
        let _claims = ordered
            .into_iter()
            .map(|id| BindingClaim::acquire(scope.store.path.with_extension(format!("{id}.claim"))))
            .collect::<Result<Vec<_>>>()?;
        let pages = owners
            .iter()
            .zip(bindings)
            .map(|(owner, binding)| Pages::open(&scope, owner.identity(), binding))
            .collect::<Result<Vec<_>>>()?;
        for (owner, pages) in owners.iter().zip(pages) {
            let mut ledger = owner.ledger.lock().unwrap();
            ledger.pages = Some(pages);
            ledger.page_error = None;
        }
        let mut result = run();
        for owner in owners {
            let (pages, error) = {
                let mut ledger = owner.ledger.lock().unwrap();
                (ledger.pages.take(), ledger.page_error.take())
            };
            if let Some(error) = error {
                result = Err(error);
            } else if let Some(mut pages) = pages {
                if let Err(error) = pages.flush() {
                    result = Err(error);
                }
            }
        }
        result
    }

    pub(super) fn invoke(
        &self,
        ledger: &mut Ledger,
        index: &str,
        fuel: u64,
    ) -> (Execution, u64, bool) {
        let Some(pages) = ledger.pages.as_mut() else {
            let (answer, used) = self.prepared.execute_budget(index, fuel);
            return (answer, used, true);
        };
        if ledger.page_error.is_none() {
            ledger.page_error = pages.load(index).err();
        }
        if ledger.page_error.is_some() {
            return (
                Execution {
                    index: index.into(),
                    outcome: "worker_failure".into(),
                    value: None,
                },
                0,
                false,
            );
        }
        let key = (index.to_owned(), fuel);
        if let Some(answer) = pages.answers.get(&key) {
            ledger.stats.hits += 1;
            return (answer.clone(), 0, false);
        }
        let (answer, used) = self.prepared.execute_budget(index, fuel);
        if reusable(&answer) {
            pages.dirty.insert(key.clone());
            pages.answers.insert(key, answer.clone());
        }
        (answer, used, true)
    }

    /// Compare or observe the base allowance. No optional prediction may
    /// masquerade as an ordered attempt, even when it fills the same page.
    fn auxiliary(&self, index: &str) -> (Execution, u64, bool) {
        let mut ledger = self.ledger.lock().unwrap();
        if let Some(answer) = ledger.results.get(index) {
            return (answer.clone(), 0, false);
        }
        let (answer, used, called) = self.invoke(&mut ledger, index, self.prepared.rules.fuel);
        // Standalone, in-process consumers have no durable page backing.
        if ledger.pages.is_none() && reusable(&answer) {
            ledger.results.insert(index.into(), answer.clone());
        }
        (answer, used, called)
    }

    pub(crate) fn compare(&self, index: &str, accounting: &Self) -> Execution {
        let (answer, used, called) = self.auxiliary(index);
        let mut ledger = accounting.ledger.lock().unwrap();
        ledger.stats.comparison_calls += u64::from(called);
        ledger.stats.comparison_fuel = ledger.stats.comparison_fuel.saturating_add(used);
        answer
    }

    #[cfg(feature = "pyo3")]
    pub(crate) fn predict(&self, index: &str) -> (Execution, bool) {
        let (answer, _, called) = self.auxiliary(index);
        (answer, called)
    }
}
