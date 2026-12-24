//! Immutable, visible-only catalog lookup. Each value group has dense ordinals
//! so rotating through a common prefix takes two bounded index seeks.
pub(crate) mod evaluation;
mod ranges;

use crate::{
    catalog::{Catalog, Terms},
    lowering::Lowered,
    runtime::{Execution, Runtime},
    tested_cache::Cache,
};
use rusqlite::{params, Connection, OpenFlags};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    path::{Path, PathBuf},
    sync::Arc,
    time::Instant,
};

pub(crate) const FORMAT: i64 = 2; // Includes the current catalog split and digest encoding.
const EXAMINE: usize = 16;

fn digest<'a>(values: impl Iterator<Item = &'a str>) -> Vec<u8> {
    let mut hash = Sha256::new();
    for value in values {
        hash.update((value.len() as u64).to_be_bytes());
        hash.update(value.as_bytes());
    }
    hash.finalize().to_vec()
}

type Error = Box<dyn std::error::Error + Send + Sync>;
type Result<T> = std::result::Result<T, Error>;

pub(crate) struct Builder {
    catalog: Catalog,
    db: Connection,
    layouts: HashMap<Vec<String>, i64>,
    cursor: String,
    indexed: usize,
    invalid: usize,
    start: Instant,
    done: bool,
}

impl Builder {
    pub fn new(catalog: &Path, file: &Path) -> Result<Self> {
        let catalog = Catalog::open(catalog)?;
        let db = Connection::open(file)?;
        db.execute_batch("CREATE TABLE layouts(id INTEGER PRIMARY KEY, indices TEXT NOT NULL, entries INTEGER DEFAULT 0);
            CREATE TABLE groups(layout INTEGER, digest BLOB, n INTEGER NOT NULL, PRIMARY KEY(layout,digest)) WITHOUT ROWID;
            CREATE TABLE members(layout INTEGER, digest BLOB, ordinal INTEGER, entry TEXT NOT NULL,
                PRIMARY KEY(layout,digest,ordinal)) WITHOUT ROWID;
            CREATE TABLE metadata(format INTEGER, revision TEXT, indexed_ids INTEGER, invalid_rows INTEGER,
                                  layouts INTEGER, build_seconds REAL);")?;
        Ok(Self {
            catalog,
            db,
            layouts: HashMap::new(),
            cursor: String::new(),
            indexed: 0,
            invalid: 0,
            start: Instant::now(),
            done: false,
        })
    }

    pub fn step(&mut self) -> Result<bool> {
        if self.done {
            return Ok(true);
        }
        let page = self.catalog.scan_page(&self.cursor, 256)?;
        let tx = self.db.transaction()?;
        if page.is_empty() {
            tx.execute(
                "INSERT INTO metadata VALUES (?,?,?,?,?,?)",
                params![
                    FORMAT,
                    self.catalog.revision,
                    self.indexed as i64,
                    self.invalid as i64,
                    self.layouts.len() as i64,
                    self.start.elapsed().as_secs_f64()
                ],
            )?;
            self.done = true;
        } else {
            for row in page {
                self.cursor = row.entry;
                let Some(prompt) = row.prompt else {
                    self.invalid += 1;
                    continue;
                };
                let indices: Vec<_> = prompt.terms.iter().map(|(i, _)| i.clone()).collect();
                let id = if let Some(&id) = self.layouts.get(&indices) {
                    id
                } else {
                    let id = self.layouts.len() as i64;
                    tx.execute(
                        "INSERT INTO layouts(id,indices) VALUES (?,?)",
                        params![id, serde_json::to_string(&indices)?],
                    )?;
                    self.layouts.insert(indices, id);
                    id
                };
                let hash = digest(prompt.terms.iter().map(|(_, v)| v.as_str()));
                let ordinal: i64 = tx
                    .prepare_cached(
                        "INSERT INTO groups VALUES (?1,?2,1)
                    ON CONFLICT(layout,digest) DO UPDATE SET n=n+1 RETURNING n-1",
                    )?
                    .query_row(params![id, hash], |r| r.get(0))?;
                tx.prepare_cached("INSERT INTO members VALUES (?,?,?,?)")?
                    .execute(params![id, hash, ordinal, self.cursor])?;
                tx.prepare_cached("UPDATE layouts SET entries=entries+1 WHERE id=?")?
                    .execute([id])?;
                self.indexed += 1;
            }
        }
        tx.commit()?;
        Ok(self.done)
    }
}

// Materialize small groups on demand in each reader. The workers have
// independent address spaces, so eager copies would multiply startup I/O
// and resident size by the check-worker count. Large groups keep the two
// bounded seeks. Only recipient IDs are cached, never evidence or prompts.
const RESIDENT_LIMIT: usize = 256;
fn group_cache() -> Cache<Arc<[String]>> {
    Cache::new(4096, 4 << 20)
}

enum Members {
    Resident(Arc<[String]>),
    OnDisk(usize),
}

pub(crate) struct Index {
    pub file: PathBuf,
    db: Connection,
    data_version: i64,
    groups: Cache<Arc<[String]>>,
    layouts: Vec<(Vec<String>, usize)>,
    by_indices: HashMap<Vec<String>, usize>,
}

#[derive(Default, Serialize)]
pub(crate) struct Probe {
    pub hits: Vec<(Terms, Vec<String>)>,
    layouts: Vec<(usize, usize)>,
    same_probes: usize,
    alternate_probes: usize,
    extra_indices: usize,
    examined: usize,
    truncated: usize,
    failed_layouts: usize,
    recipient_read_errors: usize,
}

impl Index {
    pub fn open(file: &Path, revision: &str) -> Result<Self> {
        let db = Connection::open_with_flags(file, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        let data_version = db.query_row("PRAGMA data_version", [], |r| r.get(0))?;
        let (format, rev): (i64, String) =
            db.query_row("SELECT format,revision FROM metadata", [], |r| {
                Ok((r.get(0)?, r.get(1)?))
            })?;
        if format != FORMAT || rev != revision {
            return Err("incompatible visible index".into());
        }
        let mut layouts = Vec::new();
        let mut by_indices = HashMap::new();
        {
            let mut stmt = db.prepare("SELECT id,indices,entries FROM layouts ORDER BY id")?;
            let mut rows = stmt.query([])?;
            while let Some(row) = rows.next()? {
                let indices: Vec<String> = serde_json::from_str(&row.get::<_, String>(1)?)?;
                let id = usize::try_from(row.get::<_, i64>(0)?)?;
                if id != layouts.len() {
                    return Err("invalid layout ordinal".into());
                }
                by_indices.insert(indices.clone(), id);
                layouts.push((indices, usize::try_from(row.get::<_, i64>(2)?)?));
            }
        }
        Ok(Self {
            file: file.to_owned(),
            db,
            data_version,
            groups: group_cache(),
            layouts,
            by_indices,
        })
    }

    fn members(&mut self, id: usize, hash: &[u8], catalog: &Catalog) -> Result<Option<Members>> {
        let key = [hash, &id.to_le_bytes()].concat();
        if let Some(entries) = self.groups.get(&key) {
            // One version check replaces the count and ordinal seeks on a hit.
            let version = self
                .db
                .prepare_cached("PRAGMA data_version")?
                .query_row([], |row| row.get::<_, i64>(0))?;
            if version == self.data_version {
                catalog.count("group_hits", 1);
                return Ok(Some(Members::Resident(entries)));
            }
            self.groups = group_cache();
            self.data_version = version;
        }
        catalog.count("group_reads", 1);
        let mut stmt = self.db.prepare_cached(
            "SELECT format, revision, (SELECT n FROM groups WHERE layout=? AND digest=?) FROM metadata",
        )?;
        let mut rows = stmt.query(params![id as i64, hash])?;
        let row = rows.next()?.ok_or("missing visible index metadata")?;
        if row.get::<_, i64>(0)? != FORMAT || row.get_ref(1)?.as_str()? != catalog.revision {
            return Err("incompatible visible index".into());
        }
        let Some(n) = row.get::<_, Option<i64>>(2)? else {
            return Ok(None);
        };
        let n = usize::try_from(n)?;
        if n == 0 {
            return Err("empty visible index group".into());
        }
        if n > RESIDENT_LIMIT {
            return Ok(Some(Members::OnDisk(n)));
        }
        let mut stmt = self.db.prepare_cached(
            "SELECT ordinal,entry FROM members WHERE layout=? AND digest=? ORDER BY ordinal LIMIT ?",
        )?;
        let mut rows = stmt.query(params![id as i64, hash, n as i64])?;
        let mut entries = Vec::with_capacity(n);
        for ordinal in 0..n {
            let row = rows.next()?.ok_or("incomplete visible index group")?;
            if row.get::<_, i64>(0)? != ordinal as i64 {
                return Err("invalid visible member ordinal".into());
            }
            entries.push(row.get::<_, String>(1)?);
        }
        let size = entries
            .iter()
            .map(|s| size_of::<String>() + s.capacity())
            .sum();
        let entries: Arc<[String]> = entries.into();
        self.groups.put(key, entries.clone(), size, 0);
        Ok(Some(Members::Resident(entries)))
    }

    fn lookup(
        &mut self,
        catalog: &Catalog,
        id: usize,
        pairs: Terms,
        source: &str,
        cursor: u64,
        budget: usize,
        report: &mut Probe,
    ) -> Result<()> {
        let _span = catalog.observe("lookup_ns");
        catalog.count("lookups", 1);
        report.layouts.push((id, self.layouts[id].1));
        let hash = digest(pairs.iter().map(|(_, v)| v.as_str()));
        let Some(group) = self.members(id, &hash, catalog)? else {
            return Ok(());
        };
        let n = match &group {
            Members::Resident(entries) => entries.len(),
            Members::OnDisk(n) => *n,
        };
        let limit = budget.min(n);
        report.truncated += n - limit;
        let start = (cursor % n as u64) as usize;
        let mut hits = Vec::new();
        let mut examine = |entry: &str| {
            report.examined += 1;
            if entry != source {
                match catalog.with_visible_prompt(entry, |prompt| prompt.terms == pairs) {
                    Ok(true) => hits.push(entry.to_owned()),
                    Err(_) => report.recipient_read_errors += 1,
                    Ok(false) => {} // A digest collision cannot become a candidate.
                }
            }
        };
        let first = (n - start).min(limit);
        let spans = [(start, first), (0, limit - first)];
        match group {
            Members::Resident(entries) => {
                for (at, count) in spans {
                    for entry in &entries[at..at + count] {
                        examine(entry);
                    }
                }
            }
            Members::OnDisk(_) => {
                let mut stmt = self.db.prepare_cached(
                    "SELECT entry FROM members WHERE layout=? AND digest=?
                    AND ordinal>=? ORDER BY ordinal LIMIT ?",
                )?;
                for (at, count) in spans {
                    if count == 0 {
                        continue;
                    }
                    let mut rows = stmt.query(params![id as i64, hash, at as i64, count as i64])?;
                    while let Some(row) = rows.next()? {
                        examine(row.get_ref(0)?.as_str()?);
                    }
                }
            }
        }
        if !hits.is_empty() {
            report.hits.push((pairs, hits));
        }
        Ok(())
    }

    pub fn probe(
        &mut self,
        rt: &mut Runtime,
        catalog: &Catalog,
        exe: &Lowered,
        answers: &[Execution],
        source: &str,
        cursor: u64,
        serial: u64,
    ) -> Result<Probe> {
        let indices: Vec<_> = answers.iter().map(|a| a.index.clone()).collect();
        let Some(&same) = self.by_indices.get(&indices) else {
            return Err("source layout missing from visible index".into());
        };
        if serial == 0 {
            return Err("invalid probe serial".into());
        }
        let alternate = serial.is_multiple_of(64) && self.layouts.len() > 1;
        let mut report = Probe::default();
        let value = |a: &Execution| {
            (a.outcome == "value")
                .then(|| a.value.as_deref())
                .flatten()
                .map(str::to_owned)
        };
        let pairs = answers
            .iter()
            .map(|a| Some((a.index.clone(), value(a)?)))
            .collect::<Option<Terms>>();
        if let Some(pairs) = pairs {
            report.same_probes += 1;
            // Reserve some seeks for the second layout even on a very common source prefix.
            let budget = if alternate { EXAMINE / 2 } else { EXAMINE };
            self.lookup(catalog, same, pairs, source, cursor, budget, &mut report)?;
        } else {
            report.failed_layouts += 1;
        }
        if alternate {
            let mut other = ((serial / 64 - 1) % (self.layouts.len() - 1) as u64) as usize;
            if other >= same {
                other += 1;
            }
            let target = &self.layouts[other].0;
            let mut known: HashMap<_, _> = answers
                .iter()
                .map(|a| (a.index.as_str(), value(a)))
                .collect();
            if target.iter().any(|i| known.get(i.as_str()) == Some(&None)) {
                report.failed_layouts += 1;
                return Ok(report);
            }
            let missing: Vec<_> = target
                .iter()
                .filter(|i| !known.contains_key(i.as_str()))
                .cloned()
                .collect();
            report.extra_indices += missing.len();
            let extra = if missing.is_empty() {
                vec![]
            } else {
                match rt.run(exe, &missing) {
                    Ok(outputs) => outputs,
                    Err(_) => {
                        report.failed_layouts += 1;
                        return Ok(report);
                    }
                }
            };
            known.extend(extra.iter().map(|a| (a.index.as_str(), value(a))));
            let pairs = target
                .iter()
                .map(|i| Some((i.clone(), known.get(i.as_str())?.clone()?)))
                .collect::<Option<Terms>>();
            if let Some(pairs) = pairs {
                report.alternate_probes += 1;
                self.lookup(
                    catalog,
                    other,
                    pairs,
                    source,
                    cursor,
                    EXAMINE - report.examined,
                    &mut report,
                )?;
            } else {
                report.failed_layouts += 1;
            }
        }
        Ok(report)
    }
}
