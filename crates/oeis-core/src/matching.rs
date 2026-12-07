//! Immutable, visible-only catalog lookup. Each value group has dense ordinals
//! so rotating through a common prefix takes two bounded index seeks.
use crate::{
    catalog::{Catalog, Terms},
    lowering::Lowered,
    runtime::{Execution, Runtime},
};
use rusqlite::{Connection, OpenFlags, OptionalExtension, params};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::{collections::HashMap, path::Path, time::Instant};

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

pub(crate) struct Index {
    pub lookup_time: std::cell::Cell<Option<std::time::Duration>>,
    db: Connection,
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
        let (version, rev): (i64, String) =
            db.query_row("SELECT format,revision FROM metadata", [], |r| {
                Ok((r.get(0)?, r.get(1)?))
            })?;
        if version != FORMAT || rev != revision {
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
            db,
            layouts,
            by_indices,
            lookup_time: std::cell::Cell::new(None),
        })
    }

    fn lookup(
        &self,
        catalog: &Catalog,
        id: usize,
        pairs: Terms,
        source: &str,
        cursor: u64,
        budget: usize,
        report: &mut Probe,
    ) -> Result<()> {
        let start = self.lookup_time.get().map(|_| std::time::Instant::now());
        let result = self.find_recipients(catalog, id, pairs, source, cursor, budget, report);
        if let (Some(start), Some(total)) = (start, self.lookup_time.get()) {
            self.lookup_time.set(Some(total + start.elapsed()));
        }
        result
    }

    fn find_recipients(
        &self,
        catalog: &Catalog,
        id: usize,
        pairs: Terms,
        source: &str,
        cursor: u64,
        budget: usize,
        report: &mut Probe,
    ) -> Result<()> {
        report.layouts.push((id, self.layouts[id].1));
        let hash = digest(pairs.iter().map(|(_, v)| v.as_str()));
        let count: Option<i64> = self
            .db
            .prepare_cached("SELECT n FROM groups WHERE layout=? AND digest=?")?
            .query_row(params![id as i64, hash], |r| r.get(0))
            .optional()?;
        let Some(n) = count else { return Ok(()) };
        let n = usize::try_from(n)?;
        if n == 0 {
            return Err("empty visible index group".into());
        }
        let limit = budget.min(n);
        report.truncated += n - limit;
        let start = (cursor % n as u64) as usize;
        let mut hits = Vec::new();
        let mut stmt = self.db.prepare_cached(
            "SELECT entry FROM members WHERE layout=? AND digest=?
            AND ordinal>=? ORDER BY ordinal LIMIT ?",
        )?;
        let first = (n - start).min(limit);
        for (at, count) in [(start, first), (0, limit - first)] {
            if count == 0 {
                continue;
            }
            let mut rows = stmt.query(params![id as i64, hash, at as i64, count as i64])?;
            while let Some(row) = rows.next()? {
                report.examined += 1;
                let entry: String = row.get(0)?;
                if entry == source {
                    continue;
                }
                match catalog.resolve(&entry, &catalog.revision) {
                    Ok(split) if split.prompt.terms == pairs => hits.push(entry),
                    Err(_) => report.recipient_read_errors += 1,
                    _ => {} // A digest collision cannot become a candidate.
                }
            }
        }
        if !hits.is_empty() {
            report.hits.push((pairs, hits));
        }
        Ok(())
    }

    pub fn probe(
        &self,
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
