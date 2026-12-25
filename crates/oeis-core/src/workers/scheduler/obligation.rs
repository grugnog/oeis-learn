//! A manifest names immutable result objects and half-open ordinal ranges.
//! A split retains the admission scope so a late repeat cannot reintroduce
//! recipients already acknowledged by a sibling.
use crate::identity;
use sha2::{Digest, Sha256};

const FORMAT: &str = "obligation/v1";
pub type Spans = Vec<(u64, u64)>;

fn union(mut spans: Spans) -> Result<Spans, String> {
    if spans.is_empty() || spans.iter().any(|(a, b)| a >= b) {
        return Err("invalid obligation span".into());
    }
    spans.sort_unstable();
    let mut out = Vec::new();
    for (start, end) in spans {
        match out.last_mut() {
            Some((_, last)) if start <= *last => *last = end.max(*last),
            _ => out.push((start, end)),
        }
    }
    Ok(out)
}

fn covers(scope: &Spans, spans: &Spans) -> bool {
    let mut remaining = scope.iter().peekable();
    spans.iter().all(|&(a, b)| {
        while remaining.peek().is_some_and(|&&(_, end)| end <= a) {
            remaining.next();
        }
        remaining
            .peek()
            .is_some_and(|&&(start, end)| start <= a && b <= end)
    })
}

fn pack(spans: &Spans) -> Vec<u8> {
    spans
        .iter()
        .flat_map(|&(a, b)| [a, b])
        .flat_map(u64::to_be_bytes)
        .collect()
}

fn unpack(bytes: &[u8]) -> Result<Spans, String> {
    let (pairs, tail) = bytes.as_chunks::<16>();
    let mut spans = Vec::with_capacity(pairs.len());
    for pair in pairs {
        let (a, b) = pair.split_at(8);
        spans.push((number(a)?, number(b)?));
    }
    if !tail.is_empty()
        || spans.is_empty()
        || spans.iter().any(|(a, b)| a >= b)
        || spans.windows(2).any(|pair| pair[0].1 >= pair[1].0)
    {
        return Err("noncanonical obligation spans".into());
    }
    Ok(spans)
}

fn number(bytes: &[u8]) -> Result<u64, String> {
    Ok(u64::from_be_bytes(
        bytes.try_into().map_err(|_| "invalid obligation ordinal")?,
    ))
}

#[derive(Clone)]
#[cfg_attr(feature = "pyo3", pyo3::pyclass(frozen))]
pub struct Obligation {
    pub id: String,
    pub demand: String,
    pub versions: Vec<u8>,
    pub queue: String,
    pub cursor: u64,
    pub spans: Spans,
    scope: Spans,
    pub refs: Vec<Vec<u8>>,
}

impl Obligation {
    pub fn new(
        id: String,
        versions: Vec<u8>,
        queue: String,
        cursor: u64,
        spans: Spans,
        refs: Vec<Vec<u8>>,
    ) -> Result<Self, String> {
        let spans = union(spans)?;
        Self {
            demand: id.clone(),
            id,
            versions,
            queue,
            cursor,
            scope: spans.clone(),
            spans,
            refs,
        }
        .validate()
    }

    fn validate(self) -> Result<Self, String> {
        if self.id.is_empty()
            || self.demand.is_empty()
            || self.versions.is_empty()
            || !super::QUEUES.contains(&self.queue.as_str())
            || !covers(&self.scope, &self.spans)
            || self.refs.iter().any(|key| key.len() != 32)
        {
            return Err("invalid obligation manifest".into());
        }
        Ok(self)
    }

    pub fn encode(&self) -> Result<Vec<u8>, String> {
        let mut body = identity::encode(
            FORMAT,
            &[
                self.id.as_bytes(),
                self.demand.as_bytes(),
                &self.versions,
                self.queue.as_bytes(),
                &self.cursor.to_be_bytes(),
                &pack(&self.scope),
                &pack(&self.spans),
                &self.refs.concat(),
            ],
        )?;
        body.extend_from_slice(&Sha256::digest(&body));
        Ok(body)
    }

    pub fn decode(blob: &[u8]) -> Result<Self, String> {
        let (body, digest) = blob
            .split_last_chunk::<32>()
            .ok_or("truncated obligation")?;
        if Sha256::digest(body).as_slice() != digest {
            return Err("obligation checksum mismatch".into());
        }
        let fields = identity::decode(FORMAT, body)?;
        let [id, demand, versions, queue, cursor, scope, spans, refs] = fields.as_slice() else {
            return Err("invalid obligation fields".into());
        };
        let text = |s: &[u8]| String::from_utf8(s.to_vec()).map_err(|e| e.to_string());
        Self {
            id: text(id)?,
            demand: text(demand)?,
            versions: versions.to_vec(),
            queue: text(queue)?,
            cursor: number(cursor)?,
            scope: unpack(scope)?,
            spans: unpack(spans)?,
            refs: refs.chunks(32).map(<[u8]>::to_vec).collect(),
        }
        .validate()
    }

    pub fn successor(
        &self,
        cursor: u64,
        limit: u64,
        queue: String,
        spans: Spans,
        refs: Vec<Vec<u8>>,
    ) -> Result<Self, String> {
        let spans = union(spans)?;
        if limit == 0
            || cursor
                .checked_sub(self.cursor)
                .is_none_or(|delta| delta > limit)
            || !covers(&self.spans, &spans)
        {
            return Err("invalid slice cursor or successor spans".into());
        }
        Self {
            cursor,
            queue,
            spans,
            refs,
            ..self.clone()
        }
        .validate()
    }

    pub fn split(&self, child: String, mut count: u64) -> Result<(Self, Self), String> {
        let (mut left, mut right) = (Vec::new(), Vec::new());
        for &(start, end) in &self.spans {
            let size = count.min(end - start);
            if size > 0 {
                left.push((start, start + size));
                count -= size;
            }
            if start + size < end {
                right.push((start + size, end));
            }
        }
        if child.is_empty() || child == self.id || left.is_empty() || right.is_empty() {
            return Err("invalid obligation split".into());
        }
        Ok((
            Self {
                spans: left,
                ..self.clone()
            },
            Self {
                id: child,
                spans: right,
                ..self.clone()
            },
        ))
    }

    pub fn has_full_scope(&self) -> bool {
        self.scope == self.spans
    }

    /// Compatible repeat submissions may add consumers before dispatch.
    /// Later repeats join the already admitted scope without rewinding it.
    pub fn includes(&self, request: &Self) -> Result<bool, String> {
        if self.demand != request.id || self.versions != request.versions {
            return Err("incompatible obligation identity or versions".into());
        }
        Ok(covers(&self.scope, &request.spans))
    }

    pub fn merge(&self, other: &Self) -> Result<Self, String> {
        if self.demand != other.demand
            || self.versions != other.versions
            || self.queue != other.queue
            || self.cursor != other.cursor
            || self.refs != other.refs
        {
            return Err("incompatible obligation continuations".into());
        }
        let mut merged = self.clone();
        merged.spans.extend_from_slice(&other.spans);
        merged.spans = union(merged.spans)?;
        if self.scope != other.scope {
            merged.scope.extend_from_slice(&other.scope);
            merged.scope = union(merged.scope)?;
        }
        Ok(merged)
    }
}
