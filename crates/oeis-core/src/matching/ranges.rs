//! Immutable columns over exact visible prompt layouts. The publisher writes
//! one file, then shares a sealed copy across workers. Nothing in this file
//! depends on the existence, length or values of a reserved suffix.
use super::Result;
use crate::catalog::{hex_digest, Terms, VISIBLE_SPLIT};
use crate::identity;
use dashu_int::IBig;
use rustix::{
    fs::{fcntl_get_seals, SealFlags},
    mm::{mmap, munmap, MapFlags, ProtFlags},
};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet, HashMap, HashSet},
    fs::File,
    io::{BufRead, BufReader, BufWriter, Write},
    ops::Range,
    path::Path,
    ptr::NonNull,
};

const MAGIC: &[u8] = b"oeis-visible\x01";

#[derive(Serialize, Deserialize)]
struct Layout {
    // Keep original prompt order for origin scores.
    indices: Vec<String>,
    probes: Vec<usize>,
    rows: usize,
}
#[derive(Serialize, Deserialize)]
struct Header {
    projection: String,
    split: String,
    width: u8,
    values: usize,
    layouts: Vec<Layout>,
}

type Groups = BTreeMap<Vec<String>, Vec<(u32, Vec<u32>)>>;

fn entry_number(entry: &str) -> Result<u32> {
    let digits = entry.strip_prefix('A').ok_or("invalid catalog ID")?;
    if digits.len() != 6 || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid catalog ID".into());
    }
    Ok(digits.parse()?)
}

// Earliest finishing interval chooses the next unhit endpoint. Test actual
// membership even for sparse layouts, whose interior holes impose no demand.
fn probe_order(groups: &Groups) -> Result<HashMap<String, usize>> {
    let mut coverage = HashMap::new();
    let mut numeric = HashMap::new();
    for (indices, rows) in groups {
        for i in indices {
            numeric
                .entry(i.clone())
                .or_insert(i.parse::<IBig>().map_err(|_| "bad index")?);
            *coverage.entry(i.clone()).or_insert(0usize) += rows.len();
        }
    }
    if groups.keys().any(|layout| {
        layout
            .windows(2)
            .any(|pair| numeric[&pair[0]] >= numeric[&pair[1]])
    }) {
        return Err("unordered visible positions".into());
    }
    let mut layouts: Vec<_> = groups.keys().collect();
    layouts.sort_by_cached_key(|indices| indices.iter().map(|i| &numeric[i]).max().unwrap());
    let mut endpoints = HashSet::new();
    for layout in layouts {
        if !layout.iter().any(|i| endpoints.contains(i)) {
            endpoints.insert(layout.iter().max_by_key(|i| &numeric[*i]).unwrap().clone());
        }
    }
    let mut ordered = endpoints.iter().cloned().collect::<Vec<_>>();
    ordered.sort_by_key(|i| (std::cmp::Reverse(coverage[i]), numeric[i].clone()));

    // After the endpoints, use the most broadly shared position among
    // layouts still unrepresented by this second ordering. Precompute once.
    let mut remaining: Vec<_> = groups.iter().collect();
    let mut selected = HashSet::new();
    while !remaining.is_empty() {
        let mut counts = HashMap::new();
        for (indices, rows) in &remaining {
            for index in *indices {
                *counts.entry(index.as_str()).or_insert(0usize) += rows.len();
            }
        }
        let (&best, _) = counts
            .iter()
            .min_by_key(|(i, count)| {
                let n = &numeric[**i];
                (std::cmp::Reverse(**count), n.clone().into_parts().1, n)
            })
            .ok_or("missing position")?;
        if !endpoints.contains(best) {
            ordered.push(best.to_owned());
        }
        selected.insert(best);
        remaining.retain(|(indices, _)| !indices.iter().any(|i| i == best));
    }
    let mut tail = numeric
        .keys()
        .filter(|i| !endpoints.contains(*i) && !selected.contains(i.as_str()))
        .cloned()
        .collect::<Vec<_>>();
    tail.sort_by_key(|i| (numeric[i].clone().into_parts().1, numeric[i].clone()));
    ordered.extend(tail);
    Ok(ordered
        .into_iter()
        .enumerate()
        .map(|(rank, i)| (i, rank))
        .collect())
}

fn word(writer: &mut impl Write, n: usize) -> Result<()> {
    writer.write_all(&u32::try_from(n)?.to_le_bytes())?;
    Ok(())
}

fn split(probes: &mut Vec<usize>, start: usize, end: usize) {
    if start < end {
        let middle = (start + end) / 2;
        probes.push(middle);
        split(probes, start, middle);
        split(probes, middle + 1, end);
    }
}

pub(super) fn build(input: &Path, output: &Path, trial: &str) -> Result<()> {
    if !matches!(
        trial,
        "current" | "sequential" | "split" | "collision" | "hybrid" | "origin"
    ) {
        return Err("unknown screen order".into());
    }
    let mut groups = Groups::new();
    let mut intern = HashMap::new();
    let mut seen = HashSet::new();
    let mut digest = Sha256::new();
    let mut file = BufReader::new(File::open(input)?);
    let mut line = Vec::new();
    while file.read_until(b'\n', &mut line)? != 0 {
        digest.update(&line);
        let (entry, indices, values): (String, Vec<String>, Vec<String>) =
            serde_json::from_slice(&line)?;
        line.clear();
        let id = entry_number(&entry)?;
        if !seen.insert(id) || indices.len() > 20 || indices.len() != values.len() {
            return Err("duplicate entry or invalid split".into());
        }
        let terms = indices.into_iter().zip(values).collect::<Terms>();
        identity::prompt(&entry, VISIBLE_SPLIT, &terms)?;
        let mut positions = Vec::new();
        let mut row = Vec::new();
        for (i, v) in terms {
            positions.push(i);
            let next = u32::try_from(intern.len())?;
            row.push(*intern.entry(v).or_insert(next));
        }
        groups.entry(positions).or_default().push((id, row));
    }
    let order = probe_order(&groups)?;
    let layouts = groups
        .iter()
        .map(|(indices, rows)| {
            let mut probes: Vec<_> = (0..indices.len()).collect();
            probes.sort_by_key(|&p| order[&indices[p]]);
            match trial {
                "sequential" => probes.sort_unstable(),
                "split" => {
                    probes.clear();
                    probes.push(indices.len() - 1);
                    split(&mut probes, 0, indices.len() - 1);
                }
                "collision" | "hybrid" | "origin" => {
                    let first = probes[0];
                    probes.sort_by_cached_key(|&p| {
                        let mut counts = HashMap::<u32, u64>::new();
                        for (_, row) in rows {
                            *counts.entry(row[p]).or_default() += 1;
                        }
                        let priority = match trial {
                            "hybrid" => p == first,
                            "origin" => indices[p]
                                .parse::<i64>()
                                .is_ok_and(|i| (0..20).contains(&i)),
                            _ => false,
                        };
                        (
                            !priority,
                            counts.values().map(|n| n * n).sum::<u64>(),
                            order[&indices[p]],
                        )
                    });
                }
                _ => {}
            }
            Layout {
                indices: indices.clone(),
                probes,
                rows: rows.len(),
            }
        })
        .collect::<Vec<_>>();
    // Use lexicographic dictionary order only for equality and range narrowing.
    // No arithmetic depends on these ordinals.
    let mut values: Vec<_> = intern.into_iter().collect();
    values.sort_unstable_by(|a, b| a.0.cmp(&b.0));
    let mut ordinals = vec![0; values.len()];
    let mut out = BufWriter::new(File::create_new(output)?);
    let header = Header {
        projection: hex_digest(&digest.finalize()),
        split: VISIBLE_SPLIT.into(),
        width: 4,
        values: values.len(),
        layouts,
    };
    let bytes = serde_json::to_vec(&header)?;
    out.write_all(MAGIC)?;
    word(&mut out, bytes.len())?;
    out.write_all(&bytes)?;
    let mut offset = 0;
    for (n, (value, prior)) in values.iter().enumerate() {
        ordinals[*prior as usize] = u32::try_from(n)?;
        word(&mut out, offset)?;
        offset = offset
            .checked_add(value.len())
            .ok_or("dictionary overflow")?;
    }
    word(&mut out, offset)?;
    for (v, _) in values {
        out.write_all(v.as_bytes())?;
    }
    for (layout, (_, mut rows)) in header.layouts.iter().zip(groups) {
        for (_, row) in &mut rows {
            for v in row {
                *v = ordinals[*v as usize];
            }
        }
        rows.sort_unstable_by(|(a, x), (b, y)| {
            layout
                .probes
                .iter()
                .map(|&i| x[i])
                .cmp(layout.probes.iter().map(|&i| y[i]))
                .then(a.cmp(b))
        });
        for (id, _) in &rows {
            out.write_all(&id.to_le_bytes())?;
        }
        for &p in &layout.probes {
            for (_, row) in &rows {
                out.write_all(&row[p].to_le_bytes())?;
            }
        }
    }
    out.flush()?;
    out.get_ref().sync_all()?;
    Ok(())
}

struct Mapping(NonNull<u8>, usize);

// SAFETY: the kernel seals prevent writes and resizing for the entire lifetime
// of every mapping. No mutable reference or unsealed mapping is accepted.
unsafe impl Send for Mapping {}
unsafe impl Sync for Mapping {}

impl Mapping {
    fn open(file: &File) -> Result<Self> {
        let seals = fcntl_get_seals(file).map_err(|_| "missing file seals")?;
        if !seals.contains(SealFlags::GROW | SealFlags::SHRINK | SealFlags::WRITE) {
            return Err("unsealed visible index".into());
        }
        let len = usize::try_from(file.metadata()?.len())?;
        if len == 0 || len > isize::MAX as usize {
            return Err("invalid index length".into());
        }
        // SAFETY: nonzero, immutable, file-sized read-only mapping at offset zero.
        let ptr = unsafe {
            mmap(
                std::ptr::null_mut(),
                len,
                ProtFlags::READ,
                MapFlags::SHARED,
                file,
                0,
            )?
        };
        Ok(Self(NonNull::new(ptr.cast()).ok_or("null mapping")?, len))
    }

    fn bytes(&self) -> &[u8] {
        // SAFETY: self owns the complete mapping, and references borrow self.
        unsafe { std::slice::from_raw_parts(self.0.as_ptr(), self.1) }
    }
}
impl Drop for Mapping {
    fn drop(&mut self) {
        // SAFETY: one owner, no outstanding borrows and the exact mapped range.
        unsafe {
            let _ = munmap(self.0.as_ptr().cast(), self.1);
        }
    }
}

fn at(bytes: &[u8], offset: usize) -> u32 {
    u32::from_le_bytes(bytes[offset..offset + 4].try_into().unwrap())
}

struct Group {
    layout: Layout,
    base: usize,
}

pub(super) struct Ranges {
    map: Mapping,
    strings: usize,
    offsets: usize,
    values: usize,
    groups: Vec<Group>,
    positions: HashMap<u32, (usize, usize)>,
    pub projection: String,
}

impl Ranges {
    pub fn open(path: &Path, expected: &str) -> Result<Self> {
        let map = Mapping::open(&File::open(path)?)?;
        let bytes = map.bytes();
        if hex_digest(&Sha256::digest(bytes)) != expected {
            return Err("visible index digest mismatch".into());
        }
        if !bytes.starts_with(MAGIC) || bytes.len() < MAGIC.len() + 4 {
            return Err("invalid visible index header".into());
        }
        let start = MAGIC.len() + 4;
        let offsets = start + at(bytes, MAGIC.len()) as usize;
        let header: Header =
            serde_json::from_slice(bytes.get(start..offsets).ok_or("missing header")?)?;
        if header.split != VISIBLE_SPLIT || header.width != 4 || header.values > bytes.len() / 4 {
            return Err("incompatible visible index".into());
        }
        let strings = offsets + 4 * (header.values + 1);
        if strings > bytes.len() || at(bytes, offsets) != 0 {
            return Err("truncated dictionary".into());
        }
        let mut base = strings;
        let mut previous = "";
        for i in 1..=header.values {
            let end = strings + at(bytes, offsets + 4 * i) as usize;
            let next = std::str::from_utf8(bytes.get(base..end).ok_or("invalid offset")?)?;
            if next <= previous {
                return Err("unsorted dictionary".into());
            }
            previous = next;
            base = end;
        }
        let mut groups = Vec::new();
        let mut positions = HashMap::new();
        for layout in header.layouts {
            let n = layout.indices.len();
            if !(1..=20).contains(&n)
                || layout.rows == 0
                || layout.rows > (bytes.len() - base) / 4 / (n + 1)
                || layout.probes.len() != n
                || layout.probes.iter().copied().collect::<BTreeSet<_>>() != (0..n).collect()
            {
                return Err("invalid layout bounds".into());
            }
            for row in 0..layout.rows {
                let entry = at(bytes, base + row * 4);
                if entry > 999999 || positions.insert(entry, (groups.len(), row)).is_some() {
                    return Err("invalid terminal".into());
                }
            }
            let end = base + 4 * layout.rows * (n + 1);
            if (base + 4 * layout.rows..end)
                .step_by(4)
                .any(|p| at(bytes, p) as usize >= header.values)
            {
                return Err("invalid value reference".into());
            }
            groups.push(Group { layout, base });
            base = end;
        }
        if base != bytes.len() {
            return Err("trailing index data".into());
        }
        Ok(Self {
            map,
            strings,
            offsets,
            groups,
            positions,
            values: header.values,
            projection: header.projection,
        })
    }

    fn text(&self, n: usize) -> &str {
        let bytes = self.map.bytes();
        let offset = |i| self.strings + at(bytes, self.offsets + 4 * i) as usize;
        std::str::from_utf8(&bytes[offset(n)..offset(n + 1)]).unwrap()
    }

    pub fn value(&self, s: &str) -> Option<u32> {
        let mut search = 0..self.values;
        while !search.is_empty() {
            let mid = search.start + search.len() / 2;
            match self.text(mid).cmp(s) {
                std::cmp::Ordering::Equal => return Some(mid as u32),
                std::cmp::Ordering::Less => search.start = mid + 1,
                std::cmp::Ordering::Greater => search.end = mid,
            }
        }
        None
    }

    fn column(&self, g: &Group, c: usize, row: usize) -> u32 {
        at(self.map.bytes(), g.base + 4 * (c * g.layout.rows + row))
    }

    // The authenticated layout already defines every row's visible width.
    // Checking a count or a parent mask need not copy arbitrary-size integers.
    pub fn prompt_length(&self, entry: &str) -> Result<Option<usize>> {
        Ok(self
            .positions
            .get(&entry_number(entry)?)
            .map(|&(group, _)| self.groups[group].layout.indices.len()))
    }

    pub fn prompt(&self, entry: &str) -> Result<Option<Terms>> {
        let Some(&(group, row)) = self.positions.get(&entry_number(entry)?) else {
            return Ok(None);
        };
        let g = &self.groups[group];
        let mut terms = vec![Default::default(); g.layout.indices.len()];
        for (column, &index) in g.layout.probes.iter().enumerate() {
            terms[index] = (
                g.layout.indices[index].clone(),
                self.text(self.column(g, column + 1, row) as usize)
                    .to_owned(),
            );
        }
        Ok(Some(terms))
    }

    // Only expand the recorded spans for recovery or explicit inspection.
    pub fn residual(&self, spans: &[[usize; 3]]) -> Result<Vec<String>> {
        let mut last = (0, 0);
        let mut entries = Vec::new();
        for &[layout, start, end] in spans {
            let group = self.groups.get(layout).ok_or("unknown layout")?;
            if (layout, start) < last || start >= end || end > group.layout.rows {
                return Err("invalid or overlapping residual span".into());
            }
            for row in start..end {
                entries.push(format!("A{:06}", self.column(group, 0, row)));
            }
            last = (layout, end);
        }
        Ok(entries)
    }

    // Once a prefix is known, each next column is sorted inside the surviving
    // range. No prefix nodes or per-query bitmap over the whole corpus.
    fn narrow(&self, g: &Group, col: usize, rows: Range<usize>, key: u32) -> Range<usize> {
        // Within a sorted prefix, equal endpoints certify a constant
        // column. This also handles the common one-row suffix directly.
        let first = self.column(g, col, rows.start);
        if first == self.column(g, col, rows.end - 1) {
            return if first == key { rows } else { 0..0 };
        }
        let bound = |mut lo: usize, upper: bool| {
            let mut hi = rows.end;
            while lo < hi {
                let mid = lo + (hi - lo) / 2;
                let v = self.column(g, col, mid);
                if v < key || (upper && v == key) {
                    lo = mid + 1;
                } else {
                    hi = mid;
                }
            }
            lo
        };
        let lo = bound(rows.start, false);
        lo..bound(lo, true)
    }

    pub fn search(&self, mut ask: impl FnMut(&str) -> Result<Demand>) -> Result<Matches> {
        let mut result = Matches::default();
        for (layout, g) in self.groups.iter().enumerate() {
            let mut rows = 0..g.layout.rows;
            let mut sparse = None::<Vec<usize>>;
            let mut unknown = false;
            for (col, &i) in g.layout.probes.iter().enumerate() {
                let key = match ask(&g.layout.indices[i])? {
                    Demand::Reject => {
                        rows = 0..0;
                        sparse = None;
                        break;
                    }
                    Demand::Pending => {
                        unknown = true;
                        continue;
                    }
                    Demand::Value(v) => v,
                };
                // An unknown earlier column breaks lexicographic ordering for
                // later columns. They can still independently disprove matches.
                if unknown {
                    let active = sparse.get_or_insert_with(|| rows.clone().collect());
                    active.retain(|&row| self.column(g, col + 1, row) == key);
                    if active.is_empty() {
                        break;
                    }
                } else {
                    rows = self.narrow(g, col + 1, rows, key);
                    if rows.is_empty() {
                        break;
                    }
                }
            }
            if unknown {
                if let Some(live) = sparse {
                    for row in live {
                        result.pending(layout, row..row + 1);
                    }
                } else {
                    result.pending(layout, rows);
                }
            } else {
                for row in rows {
                    result
                        .survivors
                        .push(format!("A{:06}", self.column(g, 0, row)));
                }
            }
        }
        result.survivors.sort_unstable();
        result.excluded = self.positions.len() - result.survivors.len() - result.unresolved;
        Ok(result)
    }
}

#[derive(Clone, Copy)]
pub(super) enum Demand {
    Value(u32),
    Reject,
    Pending,
}

#[derive(Default, Serialize, PartialEq, Eq)]
pub(super) struct Matches {
    pub survivors: Vec<String>,
    pub excluded: usize,
    pub unresolved: usize,
    // (layout, first, end) identifies exactly the outstanding terminals.
    pub spans: Vec<(usize, usize, usize)>,
}

impl Matches {
    pub fn retained_bytes(&self) -> usize {
        std::mem::size_of::<Self>()
            + self.survivors.capacity() * std::mem::size_of::<String>()
            + self.survivors.iter().map(String::capacity).sum::<usize>()
            + self.spans.capacity() * std::mem::size_of::<(usize, usize, usize)>()
    }

    fn pending(&mut self, layout: usize, rows: Range<usize>) {
        if rows.is_empty() {
            return;
        }
        self.unresolved += rows.len();
        if let Some((g, _, end)) = self.spans.last_mut() {
            if *g == layout && *end == rows.start {
                *end = rows.end;
                return;
            }
        }
        self.spans.push((layout, rows.start, rows.end));
    }
}
