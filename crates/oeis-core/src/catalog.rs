//! Read the pinned inventory directly. Only the checker can open the reserved view.
use dashu_int::IBig;
use rusqlite::{
    params, params_from_iter,
    types::{Value as SqlValue, ValueRef},
    Connection, OpenFlags, OptionalExtension,
};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    cell::RefCell,
    collections::BTreeMap,
    fs,
    io::{BufRead, BufReader, Write},
    path::{Path, PathBuf},
};

mod published;
#[cfg(feature = "pyo3")]
pub(crate) use published::PARSER as SOURCE_PARSER;
pub use published::{PublishedSource, SourceReceipt};

#[cfg(feature = "pyo3")]
pub(crate) const VISIBLE_SPLIT: &str = "visible-first-half-up-to-20/v1";

pub type Terms = Vec<(String, String)>;

/// Keep the visible split and source identity. The authenticated original
/// is read through EOF, with its ordered pairs available via PublishedSource.
struct Source {
    terms: Terms,
    visible_count: usize,
    source_id: String,
    source_limited: bool,
    next_unpublished: Option<String>,
}

type Result<T> = std::result::Result<T, String>;

enum SourceError {
    Invalid(String),
    Retry(String),
    Integrity(String),
    Unavailable(String),
}

impl From<String> for SourceError {
    fn from(error: String) -> Self {
        Self::Invalid(error)
    }
}

impl From<&str> for SourceError {
    fn from(error: &str) -> Self {
        Self::Invalid(error.into())
    }
}

impl SourceError {
    fn retry(error: impl std::fmt::Display) -> Self {
        Self::Retry(error.to_string())
    }

    fn diagnostic(self) -> (&'static str, String) {
        let reason = match &self {
            Self::Retry(_) | Self::Unavailable(_) => "source_unavailable",
            Self::Invalid(_) | Self::Integrity(_) => "source_conflict",
        };
        (reason, self.message())
    }

    fn message(self) -> String {
        match self {
            Self::Invalid(s) | Self::Unavailable(s) | Self::Retry(s) | Self::Integrity(s) => s,
        }
    }
}

fn entry_id(key: ValueRef<'_>) -> Option<&str> {
    match key {
        ValueRef::Text(b)
            if b.len() == 7 && b[0] == b'A' && b[1..].iter().all(u8::is_ascii_digit) =>
        {
            std::str::from_utf8(b).ok()
        }
        _ => None,
    }
}
#[derive(Clone, Serialize, Deserialize, Debug)]
pub struct Prompt {
    pub entry: String,
    pub revision: String,
    pub terms: Terms,
}
/// Read-through caching is valid only while the same local authenticated file remains available.
#[derive(Clone, PartialEq, Eq, Serialize)]
struct FileStamp {
    device: u64,
    inode: u64,
    length: u64,
    mtime: (i64, i64),
    ctime: (i64, i64),
}

#[cfg(unix)]
fn file_stamp(root: &Path, relative: &str) -> Option<FileStamp> {
    use std::os::unix::fs::MetadataExt;
    let path = root.join(relative).canonicalize().ok()?;
    if !path.starts_with(root) {
        return None;
    }
    let meta = path.metadata().ok()?;
    meta.is_file().then(|| FileStamp {
        device: meta.dev(),
        inode: meta.ino(),
        length: meta.size(),
        mtime: (meta.mtime(), meta.mtime_nsec()),
        ctime: (meta.ctime(), meta.ctime_nsec()),
    })
}

#[cfg(not(unix))]
fn file_stamp(_: &Path, _: &str) -> Option<FileStamp> {
    None
}

pub(crate) struct Observation<'a>(&'a Catalog, &'static str, std::time::Instant);

impl Drop for Observation<'_> {
    fn drop(&mut self) {
        self.0.count(self.1, self.2.elapsed().as_nanos() as u64);
    }
}

pub struct Catalog {
    pub(crate) profile: Option<RefCell<BTreeMap<&'static str, u64>>>,
    #[cfg(feature = "pyo3")]
    verified_files: RefCell<std::collections::VecDeque<(String, FileStamp)>>,
    root: PathBuf,
    db: Connection,
    has_objects: bool,
    pub revision: String,
    prompts: RefCell<BTreeMap<String, Result<Prompt>>>,
}
#[derive(Serialize)]
pub struct PageRow {
    pub entry: String,
    pub prompt: Option<Prompt>,
    pub error: Option<String>,
}

fn split(entry: String, revision: String, mut terms: Terms) -> Result<Prompt> {
    terms.truncate(100);
    if terms.len() < 2 {
        return Err("insufficient terms".into());
    }
    terms.truncate(20.min(terms.len() / 2));
    Ok(Prompt {
        entry,
        revision,
        terms,
    })
}

pub(crate) fn hex_digest(bytes: &[u8]) -> String {
    const HEX: &[u8] = b"0123456789abcdef";
    let mut text = String::with_capacity(2 * bytes.len());
    for &byte in bytes {
        text.push(HEX[(byte >> 4) as usize] as char);
        text.push(HEX[(byte & 15) as usize] as char);
    }
    text
}

fn number(s: &str) -> Result<IBig> {
    let digits = s.trim_start_matches(['+', '-']);
    if digits.is_empty() || !digits.bytes().all(|c| c.is_ascii_digit()) {
        return Err("malformed decimal".into());
    }
    s.parse().map_err(|_| "malformed decimal".into())
}
struct OriginalMain {
    offset: IBig,
    terms: Vec<String>,
    full: bool,
    finite: bool,
}

/// Recover import exclusions from their pinned main-entry blob.
fn original_main(
    root: &Path,
    id: &str,
    oid: &str,
    single_offset: bool,
) -> std::result::Result<OriginalMain, SourceError> {
    if oid.len() != 40 || !oid.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err("missing original main-entry blob".into());
    }
    let mut git = std::process::Command::new("git");
    let data = git
        .arg("--no-replace-objects")
        .arg("--git-dir")
        .arg(root.join("oeisdata.git"))
        .args(["cat-file", "blob", oid])
        .output()
        .map_err(|e| SourceError::retry(format!("unavailable original main entry: {e}")))?;
    if !data.status.success() {
        return Err(SourceError::retry("missing original main entry"));
    }
    // cat-file resolves the supplied name. Verify the returned bytes as well,
    // including for an object read from an alternate or a packed repository.
    let mut verify = std::process::Command::new("git")
        .arg("--git-dir")
        .arg(root.join("oeisdata.git"))
        .args(["hash-object", "--stdin"])
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .spawn()
        .map_err(SourceError::retry)?;
    verify
        .stdin
        .take()
        .unwrap()
        .write_all(&data.stdout)
        .map_err(SourceError::retry)?;
    let hash = verify.wait_with_output().map_err(SourceError::retry)?;
    if !hash.status.success() || hash.stdout.strip_suffix(b"\n") != Some(oid.as_bytes()) {
        return Err("main-entry blob digest mismatch".into());
    }
    let text = std::str::from_utf8(&data.stdout).map_err(|_| "malformed main entry")?;
    parse_original_main(text, id, single_offset).map_err(SourceError::from)
}

fn parse_original_main(text: &str, id: &str, single_offset: bool) -> Result<OriginalMain> {
    let mut fields = BTreeMap::new();
    for line in text.lines().filter(|line| !line.trim().is_empty()) {
        let mut parts = line.splitn(3, ' ');
        let field = parts.next().unwrap();
        if parts.next() != Some(id) {
            return Err("foreign ID in main entry".into());
        }
        if matches!(field, "%S" | "%T" | "%U" | "%V" | "%W" | "%X" | "%O" | "%K")
            && fields.insert(field, parts.next().unwrap_or("")).is_some()
        {
            return Err("duplicate main-entry field".into());
        }
    }
    let field = fields.get("%O").ok_or("missing original offset")?;
    let mut parts = field.split(',');
    let offset = number(parts.next().unwrap().trim())?;
    if single_offset {
        if parts.next().is_some() {
            return Err("malformed explicit offset".into());
        }
        // The donor stopped at the offset before validating the keywords.
        if !fields.get("%K").is_some_and(|field| {
            field
                .split(',')
                .all(|k| !k.is_empty() && k.bytes().all(|b| b.is_ascii_lowercase()))
        }) {
            return Err("malformed keywords".into());
        }
    }
    let keys = if ["%V", "%W", "%X"].iter().any(|k| fields.contains_key(k)) {
        ["%V", "%W", "%X"]
    } else {
        ["%S", "%T", "%U"]
    };
    let values = keys
        .iter()
        .filter_map(|k| fields.get(k))
        .flat_map(|text| text.trim_matches(',').split(','))
        .map(|n| Ok(number(n)?.to_string()))
        .collect::<Result<Vec<_>>>()?;
    let keyword = |name: &str| {
        fields
            .get("%K")
            .is_some_and(|s| s.split(',').any(|k| k == name))
    };
    Ok(OriginalMain {
        offset,
        terms: values,
        full: keyword("full"),
        finite: keyword("fini"),
    })
}
/// Only a checksummed original can establish a permanent source error. A partial
/// or replaced cache file must be retried even if its first line failed to parse.
fn read_original(
    path: &Path,
    expected: &str,
    mut observe: impl FnMut(&str) -> Result<()>,
) -> std::result::Result<(), SourceError> {
    let mut input = BufReader::new(fs::File::open(path).map_err(SourceError::retry)?);
    let mut hash = Sha256::new();
    let mut bytes = Vec::new();
    let mut parsed = Ok(());
    loop {
        bytes.clear();
        if input
            .read_until(b'\n', &mut bytes)
            .map_err(SourceError::retry)?
            == 0
        {
            break;
        }
        hash.update(&bytes);
        if parsed.is_ok() {
            parsed = std::str::from_utf8(&bytes)
                .map_err(|_| "malformed original b-file".to_owned())
                .and_then(&mut observe);
        }
    }
    if hex_digest(&hash.finalize()) != expected {
        let message = match parsed {
            Ok(()) => "original b-file digest mismatch".to_owned(),
            Err(detail) => format!("original b-file digest mismatch: {detail}"),
        };
        return Err(SourceError::Integrity(message));
    }
    parsed.map_err(SourceError::from)
}

struct Row {
    id: String,
    meta: String,
    main: String,
    error: Option<String>,
    processed: Option<String>,
    entry_oid: Option<String>,
}
const SELECT:&str="SELECT e.aid,e.metadata,e.main_terms,e.error,p.result,e.entry_oid FROM entries e LEFT JOIN processed p ON e.aid=p.aid";
fn row(r: &rusqlite::Row<'_>) -> rusqlite::Result<Row> {
    Ok(Row {
        id: r.get(0)?,
        meta: r.get(1)?,
        main: r.get(2)?,
        error: r.get(3)?,
        processed: r.get(4)?,
        entry_oid: r.get(5)?,
    })
}
impl Catalog {
    pub(crate) fn count(&self, key: &'static str, value: u64) {
        if let Some(stats) = &self.profile {
            *stats.borrow_mut().entry(key).or_default() += value;
        }
    }

    pub(crate) fn observe(&self, key: &'static str) -> Option<Observation<'_>> {
        self.profile
            .as_ref()
            .map(|_| Observation(self, key, std::time::Instant::now()))
    }

    pub fn open(path: &Path) -> Result<Self> {
        let root = path.canonicalize().map_err(|e| format!("catalog: {e}"))?;
        let snapshot: Value = serde_json::from_slice(
            &fs::read(root.join("snapshot.json")).map_err(|e| format!("catalog snapshot: {e}"))?,
        )
        .map_err(|e| e.to_string())?;
        let revision = snapshot["commit"]
            .as_str()
            .filter(|s| !s.is_empty())
            .ok_or("missing catalog revision")?
            .to_owned();
        let db = Connection::open_with_flags(
            root.join("inventory.sqlite"),
            OpenFlags::SQLITE_OPEN_READ_ONLY,
        )
        .map_err(|e| format!("catalog inventory: {e}"))?;
        db.prepare(&format!("{SELECT} LIMIT 0"))
            .map_err(|e| format!("catalog schema: {e}"))?;
        if db
            .table_exists(None, "identity")
            .map_err(|e| e.to_string())?
        {
            let mut canonical = snapshot;
            canonical.sort_all_objects();
            let digest = hex_digest(&Sha256::digest(
                serde_json::to_vec(&canonical).map_err(|e| e.to_string())?,
            ));
            let pinned: String = db
                .query_row("SELECT value FROM identity", [], |row| row.get(0))
                .map_err(|e| e.to_string())?;
            if pinned != format!("sha256:{digest}") {
                return Err("catalog inventory and snapshot revision disagree".into());
            }
        }
        let has_objects = db
            .table_exists(None, "objects")
            .map_err(|e| e.to_string())?;
        Ok(Self {
            has_objects,
            profile: matches!(
                std::env::var("OEIS_PHASE_TIMING").as_deref(),
                Ok("1" | "summary")
            )
            .then(RefCell::default),
            #[cfg(feature = "pyo3")]
            verified_files: RefCell::default(),
            root,
            db,
            revision,
            prompts: RefCell::new(BTreeMap::new()),
        })
    }
    pub fn validate_cursor(&self, cursor: &str) -> Result<()> {
        if cursor.is_empty() {
            return Ok(());
        }
        let found = if let Some(value) = cursor.strip_prefix("!invalid/") {
            let rowid = value.parse::<i64>().map_err(|_| "invalid catalog cursor")?;
            value == rowid.to_string()
                && self
                    .db
                    .query_row("SELECT aid FROM entries WHERE rowid=?", [rowid], |r| {
                        Ok(entry_id(r.get_ref(0)?).is_none())
                    })
                    .optional()
                    .map_err(|e| e.to_string())?
                    .unwrap_or(false)
        } else {
            entry_id(ValueRef::Text(cursor.as_bytes())).is_some()
                && self
                    .db
                    .query_row("SELECT 1 FROM entries WHERE aid=?", [cursor], |_| Ok(()))
                    .optional()
                    .map_err(|e| e.to_string())?
                    .is_some()
        };
        if found {
            Ok(())
        } else {
            Err("invalid catalog cursor".into())
        }
    }

    pub fn page(&self, after: &str, size: usize) -> Result<Vec<PageRow>> {
        let _span = self.observe("page_ns");
        // Scan the covering key index. Cached entries never touch either payload table.
        let (sql, key) = if after.is_empty() {
            (
                "SELECT rowid, aid FROM entries ORDER BY aid, rowid LIMIT ?2",
                SqlValue::Null,
            )
        } else if let Some(rowid) = after.strip_prefix("!invalid/") {
            let rowid = rowid.parse::<i64>().map_err(|_| "invalid catalog cursor")?;
            (
                "SELECT e.rowid, e.aid FROM entries e JOIN entries k ON k.rowid=?1
              WHERE e.aid>k.aid OR (k.aid IS NULL AND (e.aid IS NOT NULL OR e.rowid>k.rowid))
              ORDER BY e.aid, e.rowid LIMIT ?2",
                SqlValue::Integer(rowid),
            )
        } else {
            (
                "SELECT rowid, aid FROM entries WHERE aid>?1 ORDER BY aid, rowid LIMIT ?2",
                SqlValue::Text(after.to_owned()),
            )
        };
        let mut stmt = self.db.prepare_cached(sql).map_err(|e| e.to_string())?;
        let mut rows = stmt
            .query(params![
                key,
                i64::try_from(size).map_err(|_| "page too large")?
            ])
            .map_err(|e| e.to_string())?;
        let mut page = Vec::new();
        let mut missing = BTreeMap::new();
        while let Some(row) = rows.next().map_err(|e| e.to_string())? {
            let key = row.get_ref(1).map_err(|e| e.to_string())?;
            if let Some(id) = entry_id(key) {
                let mut item = PageRow {
                    entry: id.to_owned(),
                    prompt: None,
                    error: None,
                };
                match self.prompts.borrow().get(id) {
                    Some(Ok(prompt)) => item.prompt = Some(prompt.clone()),
                    Some(Err(error)) => item.error = Some(error.clone()),
                    None => {
                        missing.insert(id.to_owned(), page.len());
                    }
                }
                page.push(item);
            } else {
                let rowid: i64 = row.get(0).map_err(|e| e.to_string())?;
                page.push(PageRow {
                    entry: format!("!invalid/{rowid}"),
                    prompt: None,
                    error: Some(format!(
                        "invalid OEIS inventory key at row {rowid} ({})",
                        key.data_type()
                    )),
                });
            }
        }
        self.count("prompt_hits", (page.len() - missing.len()) as u64);
        let ids: Vec<_> = missing.keys().collect();
        for chunk in ids.chunks(128) {
            let placeholders = vec!["?"; chunk.len()].join(",");
            let mut get = self
                .db
                .prepare_cached(&format!("{SELECT} WHERE e.aid IN ({placeholders})"))
                .map_err(|e| e.to_string())?;
            let mut data = get
                .query(params_from_iter(chunk))
                .map_err(|e| e.to_string())?;
            while let Some(record) = data.next().map_err(|e| e.to_string())? {
                let id: String = record.get(0).map_err(|e| e.to_string())?;
                let item = &mut page[missing[&id]];
                match row(record)
                    .map_err(|e| SourceError::Invalid(e.to_string()))
                    .and_then(|r| self.read(r))
                {
                    Ok(prompt) => {
                        self.prompts.borrow_mut().insert(id, Ok(prompt.clone()));
                        item.prompt = Some(prompt);
                    }
                    Err(SourceError::Invalid(error) | SourceError::Unavailable(error)) => {
                        self.prompts.borrow_mut().insert(id, Err(error.clone()));
                        item.error = Some(error);
                    }
                    Err(SourceError::Retry(error) | SourceError::Integrity(error)) => {
                        item.error = Some(error)
                    }
                }
            }
        }
        Ok(page)
    }
    /// Only the builder owns the catalog connection. An index consumer gets
    /// the signed projection, never a catalog handle or a verifier cursor.
    #[cfg(feature = "pyo3")]
    pub(crate) fn project_page(
        &self,
        after: &str,
    ) -> Result<(String, Vec<u8>, Vec<(String, String)>, usize)> {
        let page = self.scan_page(after, 256)?;
        let mut cursor = String::new();
        let mut bytes = Vec::new();
        let mut unavailable = Vec::new();
        let size = page.len();
        for row in page {
            cursor = row.entry;
            if let Some(p) = row.prompt {
                let (indices, values): (Vec<_>, Vec<_>) = p.terms.into_iter().unzip();
                serde_json::to_writer(&mut bytes, &(&cursor, indices, values))
                    .map_err(|e| e.to_string())?;
                bytes.push(b'\n');
            } else {
                unavailable.push((cursor.clone(), row.error.ok_or("missing coverage reason")?));
            }
        }
        Ok((cursor, bytes, unavailable, size))
    }

    /// The derived index owns this reader. Release each page and never mark a
    /// transient object/read failure as a completed inventory row.
    #[cfg(feature = "pyo3")]
    pub(crate) fn scan_page(&self, after: &str, size: usize) -> Result<Vec<PageRow>> {
        let page = self.page(after, size)?;
        let cached = self.prompts.take();
        for row in &page {
            if row.prompt.is_none()
                && !row.entry.starts_with("!invalid/")
                && !cached.contains_key(&row.entry)
            {
                return Err(format!(
                    "retryable catalog read for {}: {}",
                    row.entry,
                    row.error.as_deref().unwrap_or("missing inventory data")
                ));
            }
        }
        Ok(page)
    }

    fn entry_row(&self, id: &str) -> rusqlite::Result<Row> {
        // Reuse only the compiled statement. Source stamps and original
        // checks always read the current inventory row.
        self.db
            .prepare_cached(&format!("{SELECT} WHERE e.aid=?"))?
            .query_row([id], row)
    }

    #[cfg(feature = "pyo3")]
    pub(crate) fn with_visible_prompt<T>(
        &self,
        id: &str,
        read: impl FnOnce(&Prompt) -> T,
    ) -> Result<T> {
        // A common prefix can have many recipients. Borrow the cached signed
        // pairs for the exact check instead of cloning every decimal string.
        if let Some(result) = self.prompts.borrow().get(id) {
            self.count("prompt_hits", 1);
            return result.as_ref().map(read).map_err(Clone::clone);
        }
        let r = self
            .entry_row(id)
            .map_err(|e| format!("unavailable entry {id}: {e}"))?;
        let prompt = self.read(r).map_err(SourceError::message)?;
        let result = read(&prompt);
        self.prompts.borrow_mut().insert(id.into(), Ok(prompt));
        Ok(result)
    }
    fn read(&self, r: Row) -> std::result::Result<Prompt, SourceError> {
        let id = r.id.clone();
        let source = self.scan_source(r, None)?;
        split(id, self.revision.clone(), source.terms).map_err(SourceError::from)
    }

    /// A successful qualification authenticated the bytes under this stamp.
    /// A changed object, inventory row or domain never reuses the old result.
    #[cfg(feature = "pyo3")]
    pub(crate) fn reuse_identity(&self, entry: &str, revision: &str) -> Option<String> {
        if revision != self.revision
            || entry.len() != 7
            || !entry.starts_with('A')
            || !entry.as_bytes()[1..].iter().all(u8::is_ascii_digit)
        {
            return None;
        }
        let row = self.entry_row(entry).ok()?;
        let p: Value = serde_json::from_str(row.processed.as_deref()?).ok()?;
        if let Some(error) = row.error.as_deref() {
            let single = match error {
                "malformed explicit offset" => true,
                "non-integer or oversized main-entry term" => false,
                _ => return None,
            };
            let oid = row.entry_oid.as_deref()?;
            if p["entry_oid"].as_str() != Some(oid) {
                return None;
            }
            original_main(&self.root, entry, oid, single).ok()?;
        }
        self.validate_object(entry, &p).ok()?;
        let stamp = match p["raw_path"].as_str() {
            Some(path) => Some(file_stamp(&self.root, path)?),
            None if p["bfile"].is_null() => None,
            None => return None,
        };
        if row.error.is_some() {
            if let (Some(path), Some(stamp)) = (p["raw_path"].as_str(), stamp.as_ref()) {
                let oid = p["bfile"]["oid"].as_str()?;
                let mut verified = self.verified_files.borrow_mut();
                if !verified
                    .iter()
                    .any(|(digest, seen)| digest == oid && seen == stamp)
                {
                    read_original(&self.root.join(path), oid, |_| Ok(())).ok()?;
                    if file_stamp(&self.root, path).as_ref() != Some(stamp) {
                        return None;
                    }
                    verified.push_front((oid.to_owned(), stamp.clone()));
                    verified.truncate(64);
                }
            }
        }
        let bytes = serde_json::to_vec(&(
            "source-context/v2",
            revision,
            entry,
            row.entry_oid,
            row.error,
            row.meta,
            row.main,
            row.processed,
            stamp,
        ))
        .ok()?;
        Some(hex_digest(&Sha256::digest(bytes)))
    }

    /// Expected object at the time of a failed read, retained for the retry diagnostic.
    pub(crate) fn source_reference(&self, entry: &str) -> Option<String> {
        let (oid, payload) = self.db.query_row(
            "SELECT e.entry_oid,p.result FROM entries e LEFT JOIN processed p USING(aid) WHERE e.aid=?",
            [entry], |r| Ok((r.get::<_, Option<String>>(0)?, r.get::<_, Option<String>>(1)?)),
        ).ok()?;
        if let Some(result) = payload.and_then(|s| serde_json::from_str::<Value>(&s).ok()) {
            if let Some(bfile) = result["bfile"]["oid"].as_str() {
                return Some(format!("sha256:{bfile}"));
            }
        }
        oid.map(|s| format!("git:{s}"))
    }

    #[cfg(feature = "pyo3")]
    pub(crate) fn keyword_records(&self, entry: &str) -> Result<Vec<Value>> {
        let mut query = self.db.prepare(
            "SELECT e.metadata,p.result FROM entries e LEFT JOIN processed p USING(aid) WHERE e.aid=?"
        ).map_err(|e| e.to_string())?;
        let mut records = Vec::new();
        let mut rows = query.query([entry]).map_err(|e| e.to_string())?;
        while let Some(row) = rows.next().map_err(|e| e.to_string())? {
            let read = |column: usize| {
                row.get::<_, String>(column)
                    .ok()
                    .and_then(|text| serde_json::from_str::<Value>(&text).ok())
            };
            records.push(read(0).unwrap_or_default()["keywords"].clone());
            if let Some(processed) = read(1) {
                if let Some(words) = processed["metadata"].get("keywords") {
                    records.push(words.clone());
                }
            }
        }
        Ok(records)
    }

    fn validate_object(&self, id: &str, p: &Value) -> std::result::Result<(), SourceError> {
        let _span = self.observe("validation_ns");
        if self.has_objects {
            let path = format!("files/{}/b{}.txt", &id[..4], &id[1..]);
            let mut stmt = self
                .db
                .prepare_cached("SELECT oid,storage,error FROM objects WHERE path=?")
                .map_err(SourceError::retry)?;
            let pinned = stmt
                .query_row([&path], |row| {
                    Ok((
                        row.get::<_, Option<String>>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, Option<String>>(2)?,
                    ))
                })
                .optional()
                .map_err(SourceError::retry)?;
            let bfile = &p["bfile"];
            match pinned {
                Some((Some(oid), storage, None))
                    if bfile["oid"].as_str() == Some(oid.as_str())
                        && bfile["storage"].as_str() == Some(storage.as_str())
                        && bfile
                            .get("path")
                            .is_none_or(|v| v.as_str() == Some(path.as_str())) =>
                {
                    ()
                }
                None if bfile.is_null() && p["raw_path"].is_null() => (),
                _ => return Err("pinned b-file identity mismatch".into()),
            }
        }
        Ok(())
    }

    fn scan_source(
        &self,
        r: Row,
        mut chunks: Option<&mut published::Recorder>,
    ) -> std::result::Result<Source, SourceError> {
        let _span = self.observe("source_ns");
        self.count("source_reads", 1);
        let checking = chunks.is_some();
        let wide = r.error.as_deref() == Some("non-integer or oversized main-entry term");
        let single_offset = r.error.as_deref() == Some("malformed explicit offset");
        if let Some(error) = r.error.filter(|_| !wide && !single_offset) {
            return Err(SourceError::Unavailable(format!(
                "entry data unavailable: {error}"
            )));
        }
        let p: Value = serde_json::from_str(
            r.processed
                .as_deref()
                .ok_or_else(|| SourceError::Unavailable("missing processed row".into()))?,
        )
        .map_err(|e| e.to_string())?;
        if r.id.len() != 7
            || !r.id.starts_with('A')
            || !r.id.as_bytes()[1..].iter().all(u8::is_ascii_digit)
            || p["aid"].as_str() != Some(&r.id)
        {
            return Err("inventory ID conflict".into());
        }
        if !p["conflict"].is_null() || p["status"] == "EXCLUDED" {
            return Err("catalog source conflict".into());
        }
        if p["status"] != "PROCESSED" {
            return Err(SourceError::Unavailable(format!(
                "entry unavailable: {}",
                p["error"]
            )));
        }
        if (self.has_objects || wide || single_offset || p.get("entry_oid").is_some())
            && (r.entry_oid.is_none() || r.entry_oid.as_deref() != p["entry_oid"].as_str())
        {
            return Err("main-entry blob identity mismatch".into());
        }
        self.validate_object(&r.id, &p)?;
        let meta: Value = serde_json::from_str(&r.meta).map_err(|e| e.to_string())?;
        let saved_offset = meta
            .get("offset")
            .map(|v| number(&v.to_string()))
            .transpose()?;
        let mut full_main = meta["keywords"]
            .as_array()
            .is_some_and(|v| v.iter().any(|k| k == "full"));
        let mut finite = meta["domain"] == "finite"
            || meta["finite"] == true
            || meta["keywords"]
                .as_array()
                .is_some_and(|v| v.iter().any(|k| k == "fini"));
        let (offset, main) = if wide || single_offset {
            let original = original_main(
                &self.root,
                &r.id,
                p["entry_oid"].as_str().ok_or("missing main entry")?,
                single_offset,
            )?;
            if (!single_offset || saved_offset.is_some())
                && saved_offset.as_ref() != Some(&original.offset)
            {
                return Err("catalog offset conflict".into());
            }
            full_main = original.full;
            finite |= original.finite;
            (original.offset, original.terms)
        } else {
            (
                saved_offset.ok_or("missing original offset")?,
                serde_json::from_str(&r.main).map_err(|e| e.to_string())?,
            )
        };
        let indices = p["indices"].as_array().ok_or("missing index projection")?;
        let values = p["values"].as_array().ok_or("missing value projection")?;
        if indices.len() != values.len() {
            return Err("unpaired index projection".into());
        }
        let mut terms = BTreeMap::new();
        for (i, v) in indices.iter().zip(values) {
            let i = number(i.as_str().ok_or("invalid index")?)?;
            if terms.last_key_value().is_some_and(|(last, _)| last >= &i) || i < offset {
                return Err("unordered projection".into());
            }
            terms.insert(i, number(v.as_str().ok_or("invalid value")?)?);
        }
        let count = p["available_terms"].as_u64().ok_or("missing term count")?;
        let projected = &terms;
        let has_bfile = !p["bfile"].is_null() || p["raw_path"].is_string();
        // Verification keeps just enough post-offset rows to establish the
        // split. Main-only sources have no backing file, so retain them all.
        let limit = match (checking, has_bfile) {
            (true, true) => 40,
            (true, false) => usize::MAX,
            (false, _) => 100,
        };
        if checking
            && has_bfile
            && !p["bfile"]["oid"]
                .as_str()
                .is_some_and(|oid| oid.len() == 64 && oid.bytes().all(|b| b.is_ascii_hexdigit()))
        {
            return Err("missing pinned b-file digest".into());
        }
        // The donor hashes the published projection as sorted decimal pairs, one per line.
        // Short/table members may have no projection receipt. Check their pinned original.
        let receipt = p.get("projections").and_then(|refs| refs.get("terms"));
        if let Some(receipt) = receipt {
            let expected = receipt["sha256"]
                .as_str()
                .ok_or("missing projection digest")?;
            let mut digest = Sha256::new();
            for (i, v) in &terms {
                digest.update(format!("{i} {v}\n").as_bytes());
            }
            if expected != format!("sha256:{}", hex_digest(&digest.finalize())) {
                return Err("indexed projection digest mismatch".into());
            }
        }
        let reasons = p["reasons"].as_array().ok_or("missing processing status")?;
        let mut prefix_count = false;
        let mut prompt_needs_original = has_bfile
            && (single_offset
                || receipt.is_none()
                || (terms.len() < 100 && count > terms.len() as u64));
        for reason in reasons {
            match reason.as_str() {
                Some("finite" | "table" | "incomplete100" | "no_bfile_main_terms_only") => (),
                Some("malformed indexed b-file" | "oversized b-file line") if has_bfile => {
                    prefix_count = true;
                    prompt_needs_original = true
                }
                Some("non-integer or oversized main-entry term") if wide => (),
                Some("malformed explicit offset") if single_offset => (),
                other => return Err(format!("unavailable source: {other:?}").into()),
            }
        }
        if !prefix_count && count < terms.len() as u64 {
            return Err("original term count conflicts with projection".into());
        }
        let original_main = main
            .iter()
            .enumerate()
            .map(|(i, v)| Ok((&offset + IBig::from(i), number(v)?)))
            .collect::<Result<BTreeMap<_, _>>>()?;
        let needs_original = has_bfile && (checking || prompt_needs_original);
        let mut successor = None;
        let mut selected = if !has_bfile {
            if checking
                && (!reasons.iter().any(|r| r == "no_bfile_main_terms_only")
                    || !p["raw_path"].is_null())
            {
                return Err("unconfirmed absence of b-file".into());
            }
            // Failed metadata parses can leave entries with zero saved main terms.
            if !wide && !(single_offset && count == 0) && count != original_main.len() as u64 {
                return Err("missing main-entry terms".into());
            }
            original_main
                .iter()
                .take(limit)
                .map(|(i, v)| (i.clone(), v.clone()))
                .collect()
        } else if needs_original {
            let rel = p["raw_path"]
                .as_str()
                .ok_or_else(|| SourceError::retry("missing original b-file"))?;
            let path = self
                .root
                .join(rel)
                .canonicalize()
                .map_err(|e| SourceError::retry(format!("missing original b-file: {e}")))?;
            if !path.starts_with(&self.root) {
                return Err("b-file outside catalog".into());
            }
            let expected = p["bfile"]["oid"]
                .as_str()
                .ok_or("missing original b-file digest")?;
            let mut selected = BTreeMap::new();
            let mut previous = None;
            let mut original_count = 0u64;
            let mut confirmed_projection = 0;
            let mut first = None;
            let mut confirmed_main = 0;
            read_original(&path, expected, |line| {
                let pair = published::parse_pair(line)?;
                if let Some(recorder) = chunks.as_deref_mut() {
                    recorder.observe(line.as_bytes(), pair.as_ref(), &offset)?;
                }
                let Some((i, v)) = pair else {
                    return Ok(());
                };
                if previous.as_ref().is_some_and(|last| last >= &i) {
                    return Err("invalid original b-file".into());
                }
                if first.is_none() && checking {
                    first = Some(i.clone());
                }
                previous = Some(i.clone());
                original_count += 1;
                confirmed_projection += usize::from(projected.contains_key(&i));
                let main_term = original_main.get(&i);
                confirmed_main += usize::from(main_term.is_some());
                if projected.get(&i).is_some_and(|x| *x != v) || main_term.is_some_and(|x| *x != v)
                {
                    return Err("catalog source conflict".into());
                }
                if i >= offset && selected.len() < limit {
                    selected.insert(i, v);
                }
                Ok(())
            })?;
            if confirmed_projection != projected.len() {
                return Err("original b-file missing projected indices".into());
            }
            if original_count < count || (!prefix_count && original_count != count) {
                return Err("original b-file term count mismatch".into());
            }
            // The stream only retains the visible prefix. Derive the next
            // index from the authenticated full span, including pre-offset
            // pairs. A sparse list needs an explicit integer-domain promise.
            if let Some((first, last)) = first.zip(previous) {
                if confirmed_main == original_main.len()
                    && (meta["domain"] == "infinite"
                        || &last - first == IBig::from(original_count - 1))
                {
                    successor = Some((last + IBig::ONE).to_string());
                }
            }
            selected
        } else {
            terms.clone()
        };
        for (i, v) in projected {
            if original_main.get(i).is_some_and(|x| x != v)
                || (selected.len() < limit
                    || selected.last_key_value().is_some_and(|(k, _)| k >= i))
                    && selected.get(i) != Some(v)
            {
                return Err("catalog source conflict".into());
            }
        }
        selected.retain(|i, _| i >= &offset);
        if checking && has_bfile && !prompt_needs_original {
            // A stored projection that supplied the prompt may omit later coverage,
            // but its visible prefix must agree position for position with the original.
            let visible = 20.min(projected.len() / 2);
            if !selected
                .iter()
                .take(visible)
                .eq(projected.iter().take(visible))
            {
                return Err("original b-file and pinned visible prompt disagree".into());
            }
        }
        let source_id = if has_bfile {
            p["bfile"]["oid"]
                .as_str()
                .map(|oid| format!("sha256:{oid}"))
                .unwrap_or_default()
        } else if let Some(oid) = r.entry_oid {
            format!("git:{oid}")
        } else {
            let mut h = Sha256::new();
            for (i, v) in &original_main {
                h.update(format!("{i} {v}\n"));
            }
            format!("main-sha256:{}", hex_digest(&h.finalize()))
        };
        let visible_count = 20.min(selected.len() / 2);
        let finite = finite || full_main || reasons.iter().any(|r| r == "finite");
        let next_unpublished = if finite { None } else { successor };
        let terms = selected
            .into_iter()
            .take(limit)
            .map(|(i, v)| (i.to_string(), v.to_string()))
            .collect();
        let source_limited = !has_bfile;
        Ok(Source {
            visible_count,
            source_limited,
            source_id,
            terms,
            next_unpublished,
        })
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn split_boundaries_keep_source_indices() {
        for (n, visible) in [
            (0, 0),
            (1, 0),
            (2, 1),
            (12, 6),
            (99, 20),
            (100, 20),
            (115, 20),
        ] {
            let terms = (0..n)
                .map(|i| ((i * 3 - 7).to_string(), i.to_string()))
                .collect();
            let result = split("A1".into(), "rev".into(), terms);
            if n < 2 {
                assert!(result.is_err());
                continue;
            }
            let s = result.unwrap();
            assert_eq!(s.terms.len(), visible);
            assert_eq!(
                s.terms.last().unwrap().0,
                (3 * (visible as i32 - 1) - 7).to_string()
            );
        }
    }
}
