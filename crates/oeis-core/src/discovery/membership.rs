//! Training and donor rows are ordered by visible keys. A verdict ID does
//! not identify its surviving origin, which can change without a new epoch.
use super::learning::{Error, Result};
use rusqlite::Connection;
use std::collections::BTreeMap;

pub(super) type Key = (String, String);

#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) struct Support {
    pub entry: String,
    pub structure: String,
    pub verdict: String,
    pub proposal: String,
    pub revision: String,
    pub prompt: String,
    pub target: String,
    pub weight: i64,
    source: String,
    digest: String,
}

pub(super) fn exists(db: &Connection, table: &str) -> Result<bool> {
    Ok(db.query_row(
        "SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE name=?)",
        [table],
        |row| row.get(0),
    )?)
}

// Re-attestations apply to one recipient only. Other fits apply to the
// entire evaluation. Older work images predate the explicit link table.
pub(super) fn linked(db: &Connection) -> Result<String> {
    proposal_link(db, "a.solver", "v.id")
}

// The same relation is used when a receipt is looked up by parameter
// and when a joined history or support row supplies the verdict.
pub(super) fn proposal_link(
    db: &Connection,
    solver: &'static str,
    verdict: &'static str,
) -> Result<String> {
    let link = if exists(db, "attested_links")? {
        format!("SELECT 1 FROM attested_links l WHERE l.verdict={verdict} AND l.proposal=p.id")
    } else if exists(db, "historical_audits")? {
        format!(
            "SELECT 1 FROM historical_audits h WHERE h.verdict={verdict}
                  AND h.id=json_extract(p.data,'$.rng_ref')"
        )
    } else {
        return Ok("1".to_owned());
    };
    Ok(format!("({solver}!='reattest' OR EXISTS({link}))"))
}

pub(super) fn proof_weight(raw: &str, source: &str, entry: &str, revision: &str) -> Result<i64> {
    let bad = || Error::Invalid("incomplete or inconsistent training support");
    let v: serde_json::Value = serde_json::from_str(raw).map_err(|_| bad())?;
    let c = &v["coverage"];
    let h = v["held_out"].as_u64().ok_or_else(bad)?;
    let n = v["matched"].as_u64().ok_or_else(bad)?;
    if v["eligible"] != true
        || v["stop_reason"] != "source_end"
        || v["source_end"] != true
        || v["source_id"] != source
        || !source.starts_with("sha256:")
        || c["source_id"] != source
        || c["entry"] != entry
        || c["revision"] != revision
        || c["verified_end"] != true
        || c["count"] != n
        || v["executed"] != n
        || n < 20
        || n > i64::MAX as u64
        || h == 0
        || h >= n
        || c["visible_count"] != n - h
        || !v["first_failure"].is_null()
        || !v["first_unresolved"].is_null()
    {
        return Err(bad());
    }
    let exact = crate::score::evidence_weight(h).to_bits();
    // Use the original JSON spelling. The SQLite decimal parser is not the
    // authority for exact support weight bits.
    let stored: f64 = v["weight"].to_string().parse().map_err(|_| bad())?;
    if stored.to_bits() != exact {
        return Err(bad());
    }
    Ok(exact as i64)
}

fn revocation_cursor(db: &Connection) -> Result<i64> {
    if !exists(db, "revoked_proposals")? {
        return Ok(0);
    }
    Ok(db.query_row(
        "SELECT coalesce(max(rowid),0) FROM revoked_proposals",
        [],
        |r| r.get(0),
    )?)
}

#[derive(Default)]
pub(super) struct Projection {
    pub entries: Vec<String>,
    pub by_entry: BTreeMap<String, Vec<Support>>,
    pub revision: Option<String>,
    revoked: i64,
}

impl Projection {
    pub fn lineage_changes(&mut self, db: &Connection) -> Result<Vec<Key>> {
        let cursor = revocation_cursor(db)?;
        if cursor == self.revoked {
            return Ok(Vec::new());
        }
        if self.entries.is_empty() {
            self.revoked = cursor;
            return Ok(Vec::new());
        }
        if cursor < self.revoked {
            return Ok(self
                .by_entry
                .values()
                .flatten()
                .map(|s| (s.entry.clone(), s.structure.clone()))
                .collect());
        }
        let mut stmt = db.prepare_cached("SELECT DISTINCT c.entry,c.structure FROM revoked_proposals r
            JOIN fitted_proposals p ON p.id=r.proposal JOIN recipient_verdicts v ON v.evaluation=p.evaluation
            JOIN current_examples c ON c.verdict=v.id WHERE r.rowid>? ORDER BY c.entry,c.structure")?;
        let rows = stmt.query_map([self.revoked], |row| Ok((row.get(0)?, row.get(1)?)))?;
        let affected = rows.collect::<rusqlite::Result<Vec<_>>>()?;
        if affected.is_empty() {
            // No refresh will follow for this prefix. Otherwise replace()
            // advances the cursor only after the delta has been read.
            self.revoked = cursor;
        }
        Ok(affected)
    }

    pub fn read(db: &Connection, keys: Option<&[Key]>) -> Result<Self> {
        if let Some([(entry, structure)]) = keys {
            return Self::donor(db, entry, structure);
        }
        // Use both columns of the current_examples primary key. A popular
        // entry can have thousands of other, unrelated structures.
        let keys = keys.map(|k| serde_json::to_string(k).expect("strings encode as JSON"));
        Self::select(
            db,
            "(c.entry,c.structure) IN (
            SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]') FROM json_each(?1))",
            keys,
        )
    }

    pub fn donor(db: &Connection, entry: &str, structure: &str) -> Result<Self> {
        let key = serde_json::to_string(&(entry, structure)).expect("strings encode as JSON");
        Self::select(
            db,
            "c.entry=json_extract(?1,'$[0]') AND c.structure=json_extract(?1,'$[1]')",
            Some(key),
        )
    }

    pub fn approved(db: &Connection, ordered: &[Support]) -> Result<bool> {
        // Each verdict identifies one recipient and its exact representative.
        // A large family of unrelated alternatives must not enlarge this check.
        let ids: Vec<_> = ordered.iter().map(|s| s.verdict.as_str()).collect();
        let keys = serde_json::to_string(&ids).expect("strings encode as JSON");
        let current = Self::select(
            db,
            "c.verdict IN (SELECT value FROM json_each(?1))",
            Some(keys),
        )?;
        Ok(ordered.iter().all(|s| current.contains(s)))
    }

    fn select(db: &Connection, criteria: &'static str, keys: Option<String>) -> Result<Self> {
        let revoked = revocation_cursor(db)?;
        let allowed = if revoked > 0 {
            "AND NOT EXISTS(SELECT 1 FROM revoked_proposals r WHERE r.proposal=p.id)"
        } else {
            ""
        };
        let links = linked(db)?;
        let subset = if keys.is_some() {
            format!("WHERE {criteria}")
        } else {
            "WHERE ?1 IS NULL".into()
        };
        let (_, _, verdicts) = super::active::tables(db)?;
        let (suppliers, evaluation) = if db.table_exists(Some("main"), "proposal_keys")? {
            ("evaluation_sizes z JOIN proposal_keys p ON p.target=z.ref JOIN proposal_profiles a ON a.id=p.profile","z.evaluation")
        } else {
            (
                "fitted_proposals p JOIN origin_summary a ON a.proposal=p.id",
                "p.evaluation",
            )
        };
        let sql = format!(
            "SELECT c.entry,c.structure,c.verdict,e.revision,s.prompt,e.target,
             v.result,s.source,v.digest,
             (SELECT p.id FROM {suppliers}
              WHERE {evaluation}=v.evaluation AND {links} {allowed} ORDER BY p.rowid LIMIT 1)
             FROM current_examples c
             JOIN {verdicts} v ON v.id=c.verdict AND v.entry=c.entry
             JOIN fitted_evaluations e ON e.id=v.evaluation AND e.structure=c.structure
             JOIN recipient_sources s ON s.entry=c.entry
             JOIN learning_use u ON u.verdict=c.verdict
             {subset} AND NOT EXISTS (SELECT 1 FROM membership_events m
             WHERE m.verdict=c.verdict AND m.kind='withdrawal') ORDER BY c.entry,c.structure"
        );
        let mut stmt = db.prepare_cached(&sql)?;
        let mut rows = stmt.query([keys])?;
        let mut result = Projection {
            revoked,
            ..Default::default()
        };
        while let Some(row) = rows.next()? {
            let entry: String = row.get(0)?;
            let revision: String = row.get(3)?;
            if result.revision.get_or_insert_with(|| revision.clone()) != &revision {
                return Err(Error::Invalid(
                    "mixed revisions in current training generation",
                ));
            }
            let source: String = row.get(7)?;
            let weight = proof_weight(&row.get::<_, String>(6)?, &source, &entry, &revision)?;
            let support = Support {
                entry: entry.clone(),
                structure: row.get(1)?,
                verdict: row.get(2)?,
                revision,
                prompt: row.get(4)?,
                target: row.get(5)?,
                weight,
                source,
                digest: row.get(8)?,
                proposal: row
                    .get::<_, Option<String>>(9)?
                    .ok_or(Error::Invalid("no surviving supporting proposal"))?,
            };
            result.by_entry.entry(entry).or_default().push(support);
        }
        result.entries = result.by_entry.keys().cloned().collect();
        Ok(result)
    }

    pub fn replace(&mut self, keys: &[Key], mut delta: Self) -> Result<()> {
        if self.revision.is_some() && delta.revision.is_some() && self.revision != delta.revision {
            return Err(Error::Invalid(
                "mixed revisions in current training generation",
            ));
        }
        self.revoked = delta.revoked;
        if delta.revision.is_some() {
            self.revision = delta.revision;
        }
        // Both inputs are ordered and unique. A requested key with no
        // surviving row is a deletion. Preserve every other draw position.
        let rebuild = keys.len() > 512;
        for group in keys.chunk_by(|a, b| a.0 == b.0) {
            let entry = &group[0].0;
            let rows = delta.by_entry.remove(entry).unwrap_or_default();
            if let Some(choices) = self.by_entry.get_mut(entry) {
                let mut fresh = rows.into_iter().peekable();
                for (_, structure) in group {
                    let row = fresh.next_if(|s| &s.structure == structure);
                    match (
                        choices.binary_search_by(|s| s.structure.cmp(structure)),
                        row,
                    ) {
                        (Ok(at), Some(row)) => choices[at] = row,
                        (Err(at), Some(row)) => choices.insert(at, row),
                        (Ok(at), None) => {
                            choices.remove(at);
                        }
                        (Err(_), None) => {}
                    }
                }
                if !choices.is_empty() {
                    continue;
                }
                self.by_entry.remove(entry);
            } else if !rows.is_empty() {
                self.by_entry.insert(entry.clone(), rows);
            } else {
                continue;
            }
            if !rebuild {
                match self.entries.binary_search(entry) {
                    Ok(at) => {
                        self.entries.remove(at);
                    }
                    Err(at) => self.entries.insert(at, entry.clone()),
                }
            }
        }
        if rebuild {
            self.entries = self.by_entry.keys().cloned().collect();
        }
        Ok(())
    }

    fn contains(&self, support: &Support) -> bool {
        self.by_entry
            .get(&support.entry)
            .is_some_and(|rows| rows.contains(support))
    }
}
