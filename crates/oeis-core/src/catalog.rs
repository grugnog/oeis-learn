//! Read the pinned inventory directly. Only the checker can open the reserved view.
use dashu_int::IBig;
use rusqlite::{params, Connection, OpenFlags};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    cell::RefCell,
    collections::{BTreeMap, VecDeque},
    fs,
    io::{BufRead, BufReader},
    path::{Path, PathBuf},
};

pub type Terms = Vec<(String, String)>;
type Result<T> = std::result::Result<T, String>;
#[derive(Clone, Serialize, Deserialize, Debug)]
pub struct Prompt {
    pub entry: String,
    pub revision: String,
    pub terms: Terms,
}
#[derive(Clone)]
pub(crate) struct Split {
    pub prompt: Prompt,
    pub reserved: Terms,
}
pub struct Catalog {
    root: PathBuf,
    db: Connection,
    checked: RefCell<VecDeque<Split>>,
    pub revision: String,
    prompts: RefCell<BTreeMap<String, Prompt>>,
}
#[derive(Serialize)]
pub struct PageRow {
    pub entry: String,
    pub prompt: Option<Prompt>,
    pub error: Option<String>,
}

fn split(entry: String, revision: String, mut terms: Terms) -> Result<Split> {
    terms.truncate(100);
    if terms.len() < 2 {
        return Err("insufficient terms".into());
    }
    let reserved = terms.split_off(20.min(terms.len() / 2));
    Ok(Split {
        prompt: Prompt {
            entry,
            revision,
            terms,
        },
        reserved,
    })
}

fn number(s: &str) -> Result<IBig> {
    let digits = s.trim_start_matches(['+', '-']);
    if digits.is_empty() || !digits.bytes().all(|c| c.is_ascii_digit()) {
        return Err("malformed decimal".into());
    }
    s.parse().map_err(|_| "malformed decimal".into())
}
/// Only old width exclusions require rereading a main record from the pinned
/// bare Git cache. Interpret %V/W/X in preference to %S/T/U, as the donor did.
fn original_main(root: &Path, id: &str, oid: &str, offset: &IBig) -> Result<Vec<String>> {
    if oid.len() != 40 || !oid.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err("missing original main-entry blob".into());
    }
    let data = std::process::Command::new("git")
        .arg("--git-dir")
        .arg(root.join("oeisdata.git"))
        .args(["cat-file", "blob", oid])
        .output()
        .map_err(|e| format!("unavailable original main entry: {e}"))?;
    if !data.status.success() {
        return Err("missing original main entry".into());
    }
    let text = std::str::from_utf8(&data.stdout).map_err(|_| "malformed main entry")?;
    let mut fields = BTreeMap::new();
    for line in text.lines().filter(|line| !line.trim().is_empty()) {
        let mut parts = line.splitn(3, ' ');
        let field = parts.next().unwrap();
        if parts.next() != Some(id) {
            return Err("foreign ID in main entry".into());
        }
        if matches!(field, "%S" | "%T" | "%U" | "%V" | "%W" | "%X" | "%O")
            && fields.insert(field, parts.next().unwrap_or("")).is_some()
        {
            return Err("duplicate main-entry field".into());
        }
    }
    let first = fields
        .get("%O")
        .and_then(|line| line.split(',').next())
        .ok_or("missing original offset")?;
    if number(first.trim())? != *offset {
        return Err("catalog offset conflict".into());
    }
    let keys = if ["%V", "%W", "%X"].iter().any(|k| fields.contains_key(k)) {
        ["%V", "%W", "%X"]
    } else {
        ["%S", "%T", "%U"]
    };
    keys.iter()
        .filter_map(|k| fields.get(k))
        .flat_map(|text| text.trim_matches(',').split(','))
        .map(|n| Ok(number(n)?.to_string()))
        .collect()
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
            let digest = Sha256::digest(serde_json::to_vec(&canonical).map_err(|e| e.to_string())?)
                .iter()
                .map(|b| format!("{b:02x}"))
                .collect::<String>();
            let pinned: String = db
                .query_row("SELECT value FROM identity", [], |row| row.get(0))
                .map_err(|e| e.to_string())?;
            if pinned != format!("sha256:{digest}") {
                return Err("catalog inventory and snapshot revision disagree".into());
            }
        }
        Ok(Self {
            root,
            db,
            revision,
            checked: RefCell::new(VecDeque::new()),
            prompts: RefCell::new(BTreeMap::new()),
        })
    }
    pub fn page(&self, after: &str, size: usize) -> Result<Vec<PageRow>> {
        let mut stmt = self
            .db
            .prepare_cached(&format!("{SELECT} WHERE e.aid>? ORDER BY e.aid LIMIT ?"))
            .map_err(|e| e.to_string())?;
        let rows = stmt
            .query_map(
                params![after, i64::try_from(size).map_err(|_| "page too large")?],
                |r| {
                    let id: String = r.get(0)?;
                    if let Some(prompt) = self.prompts.borrow().get(&id) {
                        return Ok(PageRow { entry: id, prompt: Some(prompt.clone()), error: None });
                    }
                    let result = row(r).map_err(|e| e.to_string()).and_then(|r| self.read(r));
                    Ok(match result {
                        Ok(split) => {
                            self.prompts.borrow_mut().insert(id.clone(), split.prompt.clone());
                            PageRow { entry: id, prompt: Some(split.prompt), error: None }
                        }
                        Err(error) => PageRow { entry: id, prompt: None, error: Some(error) },
                    })
                },
            )
            .map_err(|e| e.to_string())?;
        rows.collect::<rusqlite::Result<Vec<_>>>().map_err(|e| e.to_string())
    }
    pub(crate) fn resolve(&self, id: &str, revision: &str) -> Result<Split> {
        if revision != self.revision {
            return Err("catalog revision mismatch".into());
        }
        if let Some(split) = self.checked.borrow().iter().find(|s| s.prompt.entry == id) {
            return Ok(split.clone());
        }
        let r = self
            .db
            .query_row(&format!("{SELECT} WHERE e.aid=?"), [id], row)
            .map_err(|e| format!("unavailable entry {id}: {e}"))?;
        let split = self.read(r)?;
        let mut cached = self.checked.borrow_mut();
        cached.push_front(split.clone());
        cached.truncate(128);
        Ok(split)
    }
    fn read(&self, r: Row) -> Result<Split> {
        let wide = r.error.as_deref() == Some("non-integer or oversized main-entry term");
        if let Some(error) = r.error.filter(|_| !wide) {
            return Err(format!("entry data unavailable: {error}"));
        }
        let meta: Value = serde_json::from_str(&r.meta).map_err(|e| e.to_string())?;
        let offset = number(
            &meta
                .get("offset")
                .ok_or("missing original offset")?
                .to_string(),
        )?;
        let p: Value = serde_json::from_str(r.processed.as_deref().ok_or("missing processed row")?)
            .map_err(|e| e.to_string())?;
        if p["aid"].as_str() != Some(&r.id) {
            return Err("inventory ID conflict".into());
        }
        if !p["conflict"].is_null() || p["status"] == "EXCLUDED" {
            return Err("catalog source conflict".into());
        }
        if p["status"] != "PROCESSED" {
            return Err(format!("entry unavailable: {}", p["error"]));
        }
        let main: Vec<String> = if wide {
            if r.entry_oid.as_deref() != p["entry_oid"].as_str() {
                return Err("main-entry blob identity mismatch".into());
            }
            original_main(
                &self.root,
                &r.id,
                p["entry_oid"].as_str().ok_or("missing main entry")?,
                &offset,
            )?
        } else {
            serde_json::from_str(&r.main).map_err(|e| e.to_string())?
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
        let reasons = p["reasons"].as_array().ok_or("missing processing status")?;
        let mut prefix_count = false;
        let mut needs_original = terms.len() < 100 && count > terms.len() as u64;
        for reason in reasons {
            match reason.as_str() {
                Some("finite" | "table" | "incomplete100" | "no_bfile_main_terms_only") => (),
                Some("malformed indexed b-file" | "oversized b-file line") if has_bfile => {
                    prefix_count = true;
                    needs_original = true
                }
                Some("non-integer or oversized main-entry term") if wide => (),
                other => return Err(format!("unavailable source: {other:?}")),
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
        let mut selected = if !has_bfile {
            if !wide && count != original_main.len() as u64 {
                return Err("missing main-entry terms".into());
            }
            original_main
                .iter()
                .take(100)
                .map(|(i, v)| (i.clone(), v.clone()))
                .collect()
        } else if needs_original {
            let rel = p["raw_path"].as_str().ok_or("missing original b-file")?;
            let path = self
                .root
                .join(rel)
                .canonicalize()
                .map_err(|e| format!("missing original b-file: {e}"))?;
            if !path.starts_with(&self.root) {
                return Err("b-file outside catalog".into());
            }
            let mut input = BufReader::new(fs::File::open(path).map_err(|e| e.to_string())?);
            let mut selected = BTreeMap::new();
            let mut previous = None;
            let mut line = String::new();
            let mut hash = Sha256::new();
            let mut original_count = 0u64;
            let mut confirmed_projection = 0;
            loop {
                line.clear();
                if input.read_line(&mut line).map_err(|e| e.to_string())? == 0 {
                    break;
                }
                hash.update(line.as_bytes());
                let mut fields = line.split('#').next().unwrap().split_whitespace();
                let Some(i) = fields.next() else {
                    continue;
                };
                let i = number(i)?;
                let v = number(fields.next().ok_or("unpaired b-file index")?)?;
                if fields.next().is_some() || previous.as_ref().is_some_and(|last| last >= &i) {
                    return Err("invalid original b-file".into());
                }
                previous = Some(i.clone());
                original_count += 1;
                confirmed_projection += usize::from(projected.contains_key(&i));
                if projected
                    .get(&i)
                    .or_else(|| original_main.get(&i))
                    .is_some_and(|x| *x != v)
                {
                    return Err("catalog source conflict".into());
                }
                if i >= offset && selected.len() < 100 {
                    selected.insert(i, v);
                }
            }
            let expected = p["bfile"]["oid"].as_str().ok_or("missing original b-file digest")?;
            let actual: String = hash.finalize().iter().map(|b| format!("{b:02x}")).collect();
            if expected != actual {
                return Err("original b-file digest mismatch".into());
            }
            if confirmed_projection != projected.len() {
                return Err("original b-file missing projected indices".into());
            }
            if original_count < count || (!prefix_count && original_count != count) {
                return Err("original b-file term count mismatch".into());
            }
            selected
        } else {
            terms.clone()
        };
        for (i, v) in projected {
            if original_main.get(i).is_some_and(|x| x != v)
                || (selected.len() < 100 || selected.last_key_value().is_some_and(|(k, _)| k >= i))
                    && selected.get(i) != Some(v)
            {
                return Err("catalog source conflict".into());
            }
        }
        selected.retain(|i, _| i >= &offset);
        split(
            r.id,
            self.revision.clone(),
            selected
                .into_iter()
                .take(100)
                .map(|(i, v)| (i.to_string(), v.to_string()))
                .collect(),
        )
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn split_boundaries_keep_source_indices() {
        for (n, visible, reserved) in [
            (0, 0, 0),
            (1, 0, 0),
            (2, 1, 1),
            (12, 6, 6),
            (99, 20, 79),
            (100, 20, 80),
            (115, 20, 80),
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
            assert_eq!(s.prompt.terms.len(), visible);
            assert_eq!(s.reserved.len(), reserved);
            assert_eq!(s.reserved[0].0, (3 * visible as i32 - 7).to_string());
        }
    }
}
