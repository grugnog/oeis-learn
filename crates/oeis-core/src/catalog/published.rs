//! Full-source authorization precedes execution. Only byte ranges and one
//! decoded chunk survive a scan. A seek never takes an offset from a caller.
use super::{file_stamp, hex_digest, number, Catalog, FileStamp, IBig, SourceError, Terms};
use crate::identity;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    collections::VecDeque,
    fs::File,
    io::{BufRead, BufReader, Read, Seek, SeekFrom},
    path::PathBuf,
    sync::{Arc, Mutex},
};

pub(crate) const PARSER: &str = "oeis-signed-pairs/v1";
const CHUNK_PAIRS: usize = 512;
const CHUNK_BYTES: u64 = 32 * 1024;
type Diagnostic = (&'static str, String);
type Pair = (String, String);

#[derive(Clone, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SourceReceipt {
    pub entry: String,
    pub revision: String,
    pub context: String,
    pub source_id: String,
    pub parser: String,
    pub pair_digest: String,
    pub count: usize,
    pub verified_end: bool,
    pub prompt_start: usize,
    pub visible_count: usize,
    pub chain: String,
    /// Private to verification. The index alone never establishes a prediction.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub next_unpublished: Option<String>,
}

impl SourceReceipt {
    /// Pairs before the main entry offset are reserved as well.
    pub fn held_out(&self, matched: usize) -> usize {
        matched
            - matched
                .saturating_sub(self.prompt_start)
                .min(self.visible_count)
    }
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct ChunkReceipt {
    pub start: usize,
    pub end: usize,
    pub offset: u64,
    pub bytes: u64,
    pub sha256: String,
    pub previous: String,
    pub commitment: String,
}

pub(super) fn parse_pair(line: &str) -> Result<Option<(IBig, IBig)>, String> {
    let mut fields = line.split('#').next().unwrap().split_whitespace();
    let Some(i) = fields.next() else {
        return Ok(None);
    };
    let i = number(i)?;
    let v = number(fields.next().ok_or("unpaired b-file index")?)?;
    if fields.next().is_some() {
        return Err("invalid original b-file".into());
    }
    Ok(Some((i, v)))
}

fn sha256(hash: Sha256) -> String {
    format!("sha256:{}", hex_digest(&hash.finalize()))
}

#[derive(Default)]
pub(super) struct Recorder {
    chunks: Vec<ChunkReceipt>,
    pairs: Sha256,
    content: Sha256,
    offset: u64,
    bytes: u64,
    count: usize,
    consecutive_start: Option<i64>,
    start: usize,
    before: usize,
    previous: String,
}

impl Recorder {
    pub(super) fn observe(
        &mut self,
        line: &[u8],
        pair: Option<&(IBig, IBig)>,
        offset: &IBig,
    ) -> Result<(), String> {
        if let Some((i, v)) = pair {
            // Split just before the next row. A trailing comment belongs
            // to the last chunk, without creating an empty terminal range.
            if self.count > self.start
                && (self.count - self.start >= CHUNK_PAIRS
                    || self.bytes.saturating_add(line.len() as u64) > CHUNK_BYTES)
            {
                self.close()?;
            }
            // Prove the position run from every parsed source pair, never from
            // the endpoints or the imported claims. A gap or overflow makes
            // the ordinary chunk reader authoritative for this whole file.
            if self.count == 0 {
                self.consecutive_start = i64::try_from(i).ok();
            } else if let Some(first) = self.consecutive_start {
                let expected = i64::try_from(self.count)
                    .ok()
                    .and_then(|n| first.checked_add(n));
                if expected.is_none() || expected != i64::try_from(i).ok() {
                    self.consecutive_start = None;
                }
            }
            self.count = self.count.checked_add(1).ok_or("pair count overflow")?;
            self.before += usize::from(i < offset);
            self.pairs.update(format!("{i} {v}\n"));
        }
        self.bytes = self
            .bytes
            .checked_add(line.len() as u64)
            .ok_or("chunk overflow")?;
        self.content.update(line);
        Ok(())
    }

    fn close(&mut self) -> Result<(), String> {
        let content = sha256(std::mem::take(&mut self.content));
        let record = identity::encode(
            "original-chunk/v1",
            &[
                self.previous.as_bytes(),
                &(self.start as u64).to_be_bytes(),
                &(self.count as u64).to_be_bytes(),
                &self.offset.to_be_bytes(),
                &self.bytes.to_be_bytes(),
                content.as_bytes(),
            ],
        )?;
        let commitment = format!("sha256:{}", identity::digest(&record, None)?);
        self.chunks.push(ChunkReceipt {
            start: self.start,
            end: self.count,
            offset: self.offset,
            bytes: self.bytes,
            sha256: content,
            previous: std::mem::replace(&mut self.previous, commitment.clone()),
            commitment,
        });
        self.start = self.count;
        self.offset = self
            .offset
            .checked_add(self.bytes)
            .ok_or("source length overflow")?;
        self.bytes = 0;
        Ok(())
    }
}

#[derive(Clone, PartialEq, Eq)]
struct Original {
    root: PathBuf,
    relative: String,
    stamp: FileStamp,
}

impl Original {
    fn verify(&self) -> Result<(), SourceError> {
        let current = file_stamp(&self.root, &self.relative)
            .ok_or_else(|| SourceError::retry("missing original b-file"))?;
        if self.stamp != current {
            return Err(SourceError::Integrity("changed original b-file".into()));
        }
        Ok(())
    }
}

/// Workers may reopen a Catalog between two short slices. Retain only
/// immutable directories for unchanged originals. Never cache an unavailable
/// source, a recovered main blob or a partially authenticated scan.
struct Directory {
    key: Vec<u8>,
    original: Original,
    receipt: SourceReceipt,
    consecutive_start: Option<i64>,
    chunks: Arc<[ChunkReceipt]>,
    bytes: usize,
}

static DIRECTORIES: Mutex<VecDeque<Directory>> = Mutex::new(VecDeque::new());

impl Directory {
    fn retain(self) {
        const CACHE_BYTES: usize = 16 << 20;
        if self.bytes > CACHE_BYTES {
            return;
        }
        let mut cache = DIRECTORIES.lock().unwrap();
        if cache
            .iter()
            .any(|hit| hit.original == self.original && hit.key == self.key)
        {
            return;
        }
        cache.push_front(self);
        let mut total: usize = cache.iter().map(|item| item.bytes).sum();
        while total > CACHE_BYTES || cache.len() > 256 {
            total -= cache.pop_back().unwrap().bytes;
        }
    }
}

pub struct PublishedSource {
    receipt: SourceReceipt,
    consecutive_start: Option<i64>,
    chunks: Arc<[ChunkReceipt]>,
    original: Option<Original>,
    first: usize,
    decoded: Terms,
}

impl Catalog {
    pub fn published_source(
        &self,
        id: &str,
        prompt: &Terms,
    ) -> Result<PublishedSource, Diagnostic> {
        self.authenticate(id, prompt)
            .map_err(SourceError::diagnostic)
    }

    fn authenticate(&self, id: &str, prompt: &Terms) -> Result<PublishedSource, SourceError> {
        let r = self.entry_row(id).map_err(SourceError::retry)?;
        let processed = r
            .processed
            .as_deref()
            .ok_or_else(|| SourceError::Unavailable("missing processed row".into()))?;
        let p: serde_json::Value = serde_json::from_str(processed).map_err(|e| e.to_string())?;
        let row_identity = identity::encode(
            "original-source/v1",
            &[
                PARSER.as_bytes(),
                self.revision.as_bytes(),
                id.as_bytes(),
                r.entry_oid.as_deref().unwrap_or_default().as_bytes(),
                r.meta.as_bytes(),
                r.main.as_bytes(),
                r.error.as_deref().unwrap_or_default().as_bytes(),
                processed.as_bytes(),
            ],
        )?;
        let context = format!("sha256:{}", identity::digest(&row_identity, None)?);
        let original = if let Some(relative) = p["raw_path"].as_str() {
            let stamp = file_stamp(&self.root, relative)
                .ok_or_else(|| SourceError::retry("missing original b-file"))?;
            Some(Original {
                root: self.root.clone(),
                relative: relative.into(),
                stamp,
            })
        } else {
            None
        };
        let cacheable = r.error.is_none() && original.is_some();
        let key = if cacheable {
            let key = identity::encode(
                "original-directory/v1",
                &[
                    &row_identity,
                    &identity::prompt(id, PARSER, prompt)?,
                    &[u8::from(self.has_objects)],
                ],
            )?;
            let hit = DIRECTORIES
                .lock()
                .unwrap()
                .iter()
                .find(|hit| Some(&hit.original) == original.as_ref() && hit.key == key)
                .map(|hit| {
                    (
                        hit.receipt.clone(),
                        Arc::clone(&hit.chunks),
                        hit.consecutive_start,
                    )
                });
            if let Some((receipt, chunks, consecutive_start)) = hit {
                self.validate_object(id, &p)?;
                return Ok(PublishedSource {
                    receipt,
                    consecutive_start,
                    chunks,
                    original,
                    first: 0,
                    decoded: Vec::new(),
                });
            }
            Some(key)
        } else {
            None
        };
        let mut recorder = Recorder {
            previous: context.clone(),
            ..Recorder::default()
        };
        let file = self.scan_source(r, Some(&mut recorder))?;
        if prompt.is_empty()
            || file.visible_count != prompt.len()
            || !file.terms.starts_with(prompt)
        {
            return Err("changed visible split".into());
        }
        let decoded = if let Some(raw) = &original {
            raw.verify()?;
            recorder.close()?;
            if recorder.offset != raw.stamp.length || file.source_limited {
                return Err("unverified original end".into());
            }
            Vec::new()
        } else {
            if !file.source_limited {
                return Err("unconfirmed b-file absence".into());
            }
            // A confirmed main-only record has no original file to seek.
            // It can describe agreement, but never a verified end.
            for (i, v) in &file.terms {
                recorder.pairs.update(format!("{i} {v}\n"));
            }
            recorder.count = file.terms.len();
            file.terms
        };
        let source = PublishedSource {
            receipt: SourceReceipt {
                entry: id.into(),
                revision: self.revision.clone(),
                context,
                source_id: file.source_id,
                parser: PARSER.into(),
                pair_digest: sha256(recorder.pairs),
                count: recorder.count,
                verified_end: original.is_some(),
                prompt_start: recorder.before,
                visible_count: file.visible_count,
                chain: recorder.previous,
                next_unpublished: file.next_unpublished,
            },
            chunks: recorder.chunks.into(),
            consecutive_start: recorder.consecutive_start,
            original,
            first: 0,
            decoded,
        };
        if let (Some(key), Some(original)) = (key, &source.original) {
            let bytes = std::mem::size_of::<Directory>()
                + key.capacity()
                + original.relative.capacity()
                + original.root.capacity()
                + source
                    .chunks
                    .iter()
                    .map(|c| {
                        std::mem::size_of::<ChunkReceipt>()
                            + c.sha256.capacity()
                            + c.previous.capacity()
                            + c.commitment.capacity()
                    })
                    .sum::<usize>()
                + source.receipt.revision.capacity()
                + source
                    .receipt
                    .next_unpublished
                    .as_ref()
                    .map_or(0, String::capacity)
                + 512;
            Directory {
                key,
                original: original.clone(),
                receipt: source.receipt.clone(),
                consecutive_start: source.consecutive_start,
                chunks: source.chunks.clone(),
                bytes,
            }
            .retain();
        }
        Ok(source)
    }
}

impl PublishedSource {
    /// Only the unchanged, authenticated original can use this projection.
    /// The caller still checks the file stamp before returning the receipt.
    #[cfg(feature = "pyo3")]
    pub(crate) fn position_prefix(&self, claims: &[String], limit: usize) -> Option<usize> {
        let start = self.consecutive_start?;
        if !self.receipt.verified_end || limit > self.receipt.count {
            return None;
        }
        for (ordinal, claim) in claims.iter().take(limit).enumerate() {
            let expected = start.checked_add(i64::try_from(ordinal).ok()?)?;
            if identity::decimal(claim).is_err() || claim.parse::<i64>() != Ok(expected) {
                return Some(ordinal);
            }
        }
        Some(limit.min(claims.len()))
    }

    pub fn receipt(&self) -> &SourceReceipt {
        &self.receipt
    }

    pub fn verify_current(&self) -> Result<(), Diagnostic> {
        if let Some(raw) = &self.original {
            raw.verify().map_err(SourceError::diagnostic)?;
        }
        Ok(())
    }

    fn load(&self, chunk: &ChunkReceipt) -> Result<Terms, SourceError> {
        let raw = self.original.as_ref().ok_or("no original file")?;
        raw.verify()?;
        let mut file = File::open(raw.root.join(&raw.relative)).map_err(SourceError::retry)?;
        file.seek(SeekFrom::Start(chunk.offset))
            .map_err(SourceError::retry)?;
        let mut input = BufReader::new(file.take(chunk.bytes));
        let mut line = String::new();
        let mut hash = Sha256::new();
        let mut pairs = Terms::with_capacity(chunk.end - chunk.start);
        loop {
            line.clear();
            if input.read_line(&mut line).map_err(SourceError::retry)? == 0 {
                break;
            }
            hash.update(line.as_bytes());
            if let Some((i, v)) = parse_pair(&line)? {
                pairs.push((i.to_string(), v.to_string()));
            }
        }
        raw.verify()?;
        if pairs.len() != chunk.end - chunk.start || sha256(hash) != chunk.sha256 {
            return Err(SourceError::Integrity("changed original range".into()));
        }
        Ok(pairs)
    }

    pub fn pair(&mut self, ordinal: usize) -> Result<Pair, Diagnostic> {
        self.verify_current()?;
        self.pinned_pair(ordinal)
    }

    /// The verifier checks the file stamp at each handoff and terminal
    /// observation. Reuse the verified decoded range within the slice.
    pub(crate) fn pinned_pair(&mut self, ordinal: usize) -> Result<Pair, Diagnostic> {
        if ordinal >= self.receipt.count {
            return Err(("source_conflict", "ordinal outside original".into()));
        }
        if ordinal < self.first || ordinal - self.first >= self.decoded.len() {
            let slot = self.chunks.partition_point(|c| c.end <= ordinal);
            let chunk = &self.chunks[slot];
            self.decoded = self.load(chunk).map_err(SourceError::diagnostic)?;
            self.first = chunk.start;
        }
        Ok(self.decoded[ordinal - self.first].clone())
    }
}

#[test]
fn position_runs_require_every_signed_index_to_fit_and_agree() {
    let scan = |indices: &[i128]| {
        let mut record = Recorder::default();
        for &i in indices {
            let row = format!("{i} 1\n");
            record
                .observe(
                    row.as_bytes(),
                    parse_pair(&row).unwrap().as_ref(),
                    &IBig::from(0),
                )
                .unwrap();
        }
        record.consecutive_start
    };
    assert_eq!(scan(&[-2, -1, 0, 1]), Some(-2));
    assert_eq!(scan(&[-2, 0, 1]), None);
    let last = i128::from(i64::MAX);
    assert_eq!(scan(&[last, last + 1]), None);
    assert_eq!(scan(&[last + 1]), None);
}

#[test]
fn committed_ranges_bind_ordinals_offsets_and_predecessors() {
    let mut record = Recorder::default();
    let count = 2 * CHUNK_PAIRS + 1;
    for i in 0..count {
        let row = format!("{i} {i}\n");
        let pair = parse_pair(&row).unwrap();
        record
            .observe(row.as_bytes(), pair.as_ref(), &IBig::from(0))
            .unwrap();
    }
    record.close().unwrap();
    assert_eq!(record.consecutive_start, Some(0));
    let ranges = &record.chunks;
    assert_eq!(ranges.len(), 3);
    assert_eq!(ranges[0].start, 0);
    assert_eq!(ranges.last().unwrap().end, count);
    assert_eq!(ranges.last().unwrap().commitment, record.previous);
    for pair in ranges.windows(2) {
        assert_eq!(pair[0].end, pair[1].start);
        assert_eq!(pair[0].offset + pair[0].bytes, pair[1].offset);
        assert_eq!(pair[0].commitment, pair[1].previous);
    }
    // An independent reconstruction catches a missing ordinal, forged offset
    // or wrong predecessor even if adjacent directory entries agree.
    let mut previous = String::new();
    let mut offset = 0_u64;
    for (number, chunk) in ranges.iter().enumerate() {
        let first = number * CHUNK_PAIRS;
        let end = (first + CHUNK_PAIRS).min(count);
        let raw = (first..end)
            .map(|n| format!("{n} {n}\n"))
            .collect::<String>();
        let bytes = raw.len() as u64;
        let digest = format!("sha256:{}", hex_digest(&Sha256::digest(&raw)));
        let data = identity::encode(
            "original-chunk/v1",
            &[
                previous.as_bytes(),
                &(first as u64).to_be_bytes(),
                &(end as u64).to_be_bytes(),
                &offset.to_be_bytes(),
                &bytes.to_be_bytes(),
                digest.as_bytes(),
            ],
        )
        .unwrap();
        previous = format!("sha256:{}", identity::digest(&data, None).unwrap());
        assert_eq!(chunk.commitment, previous);
        offset += bytes;
    }
}
