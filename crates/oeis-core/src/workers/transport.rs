//! Network order !BBQQI: version, event, request number, monotonic stamp, payload bytes.
//! Commands have event zero. A socket is never reused across incarnations.
use sha2::{Digest, Sha256};
use std::io;
pub const MAX: usize = 64 << 20;
pub const HEADER: usize = 22;
pub type Message = (u8, u64, Vec<u8>);
pub fn frame(event: u8, id: u64, stamp: u64, body: &[u8]) -> Vec<u8> {
    let mut data = Vec::with_capacity(HEADER + body.len());
    data.extend([1, event]);
    data.extend(id.to_be_bytes());
    data.extend(stamp.to_be_bytes());
    data.extend((body.len() as u32).to_be_bytes());
    data.extend(body);
    data
}

#[derive(Default)]
pub struct Decoder {
    data: Vec<u8>,
    offset: usize,
}
impl Decoder {
    pub fn feed(&mut self, bytes: &[u8]) {
        if self.offset > 0 {
            self.data.drain(..self.offset);
            self.offset = 0;
        }
        self.data.extend_from_slice(bytes);
    }
    pub fn next(&mut self, id: u64) -> io::Result<Option<Message>> {
        let Some((event, stamp, body)) = decode(&self.data[self.offset..], id)? else {
            return Ok(None);
        };
        self.offset += HEADER + body.len();
        Ok(Some((event, stamp, body.to_vec())))
    }
}

fn decode(data: &[u8], id: u64) -> io::Result<Option<(u8, u64, &[u8])>> {
    if data.len() < HEADER {
        return Ok(None);
    }
    let len = u32::from_be_bytes(data[18..22].try_into().unwrap()) as usize;
    let stamp = u64::from_be_bytes(data[10..18].try_into().unwrap());
    if data[0] != 1
        || !(matches!(data[1], 1..=4 | PROGRESS))
        || data[2..10] != id.to_be_bytes()
        || !(1..=MAX).contains(&len)
        || ((data[1] <= 2) != (stamp > 0))
    {
        return Err(io::ErrorKind::InvalidData.into());
    }
    if data.len() < HEADER + len {
        return Ok(None);
    }
    Ok(Some((data[1], stamp, &data[HEADER..HEADER + len])))
}

/// An Advance delta travels as a sequence of progress frames. The request
/// number is the lease epoch. Each body contains the exact identity, prior
/// frame and byte counts, a rolling checksum, and one nonempty data chunk.
/// A final empty chunk commits the counts and the complete ordered stream.
pub struct Advance {
    pub context: String,
    identity: Vec<u8>,
    epoch: u64,
    limit: usize,
    count: u64,
    bytes: u64,
    checksum: [u8; 32],
    ended: bool,
}

const PROGRESS: u8 = 6;
const METADATA: usize = 8 + 8 + 32;
pub type Receipt = (u64, u64, Vec<u8>);

impl Advance {
    pub fn new(
        stage: &str,
        work_id: &str,
        owner: &str,
        lease_epoch: u64,
        attempt: u64,
        cursor: u64,
        max_bytes: usize,
    ) -> Result<Self, String> {
        let context = format!(
            "stage={stage:?} work={work_id:?} owner={owner:?} epoch={lease_epoch} attempt={attempt} cursor={cursor}"
        );
        let identity = crate::identity::encode(
            "advance/v1",
            &[
                stage.as_bytes(),
                work_id.as_bytes(),
                owner.as_bytes(),
                &lease_epoch.to_be_bytes(),
                &attempt.to_be_bytes(),
                &cursor.to_be_bytes(),
            ],
        )?;
        if stage.is_empty()
            || work_id.is_empty()
            || owner.is_empty()
            || max_bytes == 0
            || identity
                .len()
                .checked_add(METADATA)
                .and_then(|n| n.checked_add(max_bytes))
                .is_none_or(|n| n > MAX)
        {
            return Err(format!("{context} invalid Advance context or frame limit"));
        }
        Ok(Self {
            checksum: Sha256::digest(&identity).into(),
            identity,
            context,
            epoch: lease_epoch,
            limit: max_bytes,
            count: 0,
            bytes: 0,
            ended: false,
        })
    }

    fn step(&mut self, chunk: &[u8]) -> Result<(), String> {
        if self.ended || chunk.len() > self.limit {
            return Err("unexpected or oversized Advance chunk".into());
        }
        let mut hash = Sha256::new();
        hash.update(self.checksum);
        hash.update(self.count.to_be_bytes());
        hash.update(self.bytes.to_be_bytes());
        hash.update(chunk);
        self.checksum = hash.finalize().into();
        if chunk.is_empty() {
            self.ended = true;
        } else {
            self.count = self.count.checked_add(1).ok_or("Advance count overflow")?;
            self.bytes = self
                .bytes
                .checked_add(chunk.len() as u64)
                .ok_or("Advance size overflow")?;
        }
        Ok(())
    }

    pub fn encode(&mut self, chunk: &[u8]) -> Result<Vec<u8>, String> {
        let (count, bytes) = (self.count, self.bytes);
        self.step(chunk)?;
        let mut body = Vec::with_capacity(self.identity.len() + METADATA + chunk.len());
        body.extend_from_slice(&self.identity);
        body.extend_from_slice(&count.to_be_bytes());
        body.extend_from_slice(&bytes.to_be_bytes());
        body.extend_from_slice(&self.checksum);
        body.extend_from_slice(chunk);
        Ok(frame(PROGRESS, self.epoch, 0, &body))
    }

    /// Consume the prior state. A malformed fragment cannot leave a usable
    /// partial receiver, even when the caller catches its error.
    pub fn receive(mut self, raw: &[u8]) -> Result<(Self, &[u8]), String> {
        let Some((PROGRESS, 0, body)) = decode(raw, self.epoch).map_err(|e| e.to_string())? else {
            return Err("incomplete or invalid Advance frame".into());
        };
        if raw.len() != HEADER + body.len() {
            return Err("trailing Advance frame data".into());
        }
        let (sum, chunk) = body
            .strip_prefix(self.identity.as_slice())
            .and_then(|data| data.strip_prefix(self.count.to_be_bytes().as_slice()))
            .and_then(|data| data.strip_prefix(self.bytes.to_be_bytes().as_slice()))
            .and_then(|data| data.split_first_chunk::<32>())
            .ok_or("mismatched Advance identity or sequence")?;
        self.step(chunk)?;
        if sum != &self.checksum {
            return Err("Advance checksum mismatch".into());
        }
        Ok((self, chunk))
    }

    pub fn receipt(self) -> Result<Receipt, String> {
        if !self.ended {
            return Err("missing Advance end receipt".into());
        }
        Ok((self.count, self.bytes, self.checksum.to_vec()))
    }
}

// Inline evaluation results have a single list of Advance frames. A standard
// sender emits at most 64 full chunks plus the terminal receipt. Reject
// count and cumulative length before constructing the inner frame list.
const MEMBERS: usize = 1 + MAX / (1 << 20);

// A recognizer for CPython protocol 5's uninstrumented evaluation replies.
// Only bytes, a spill marker or a failure string may be present. Validate
// the whole envelope before returning even a marker to the Python adapter.
struct Current<'a> {
    bytes: &'a [u8],
    remaining: Option<usize>,
}
impl<'a> Current<'a> {
    fn read(&mut self, n: usize) -> Result<&'a [u8], String> {
        if let Some(remaining) = &mut self.remaining {
            *remaining = remaining
                .checked_sub(n)
                .ok_or("evaluation crossed frame boundary")?;
        }
        self.bytes
            .split_off(..n)
            .ok_or_else(|| "truncated evaluation".into())
    }

    fn op(&mut self) -> Result<u8, String> {
        if self.remaining == Some(0) {
            self.remaining = None;
        }
        if self.remaining.is_none() && self.bytes.first() == Some(&0x95) {
            let header = self.read(9)?;
            let n = u64::from_le_bytes(header[1..].try_into().unwrap());
            if n == 0 || n > self.bytes.len() as u64 {
                return Err("invalid evaluation frame size".into());
            }
            self.remaining = Some(n as usize);
        }
        Ok(self.read(1)?[0])
    }

    fn expect(&mut self, op: u8) -> Result<(), String> {
        if self.op()? != op {
            return Err("unexpected evaluation field".into());
        }
        Ok(())
    }

    fn stamp(&mut self) -> Result<u64, String> {
        let op = self.op()?;
        let n = match op {
            b'K' => 1,
            b'M' => 2,
            b'J' => 4,
            0x8a => self.read(1)?[0] as usize,
            _ => return Err("invalid completion stamp".into()),
        };
        if !(1..=8).contains(&n) {
            return Err("completion stamp overflow".into());
        }
        let mut bytes = [0; 8];
        bytes[..n].copy_from_slice(self.read(n)?);
        if matches!(op, b'J' | 0x8a) && bytes[n - 1] >= 128 {
            return Err("negative completion stamp".into());
        }
        Ok(u64::from_le_bytes(bytes))
    }

    fn fragments(&mut self) -> Result<Vec<&'a [u8]>, String> {
        self.expect(0x94)?;
        let mut frames = Vec::new();
        let mut op = self.op()?;
        let multiple = op == b'(';
        if multiple {
            op = self.op()?;
        }
        loop {
            if frames.len() >= MEMBERS {
                return Err("too many evaluation fragments".into());
            }
            let n = match op {
                b'C' => self.read(1)?[0] as usize,
                b'B' => u32::from_le_bytes(self.read(4)?.try_into().unwrap()) as usize,
                _ => return Err("invalid evaluation fragment type".into()),
            };
            if n == 0 {
                return Err("empty evaluation fragment".into());
            }
            frames.push(self.read(n)?);
            self.expect(0x94)?;
            op = self.op()?;
            if multiple && op == b'e' || !multiple && op == b'a' {
                return Ok(frames);
            }
            if !multiple {
                return Err("invalid evaluation member".into());
            }
        }
    }

    fn finish(&mut self, marker: bool, stamp: u64) -> Result<(), String> {
        self.expect(b'a')?;
        if self.stamp()? != stamp {
            return Err("inconsistent worker stamp".into());
        }
        let op = self.op()?;
        if marker && op != 0x87 {
            // Failure receipts carry (stamp, detail) instead of a lone stamp.
            let n = match op {
                0x8c => self.read(1)?[0] as usize,
                b'X' => u32::from_le_bytes(self.read(4)?.try_into().unwrap()) as usize,
                _ => return Err("invalid evaluation failure".into()),
            };
            if n == 0 || std::str::from_utf8(self.read(n)?).is_err() {
                return Err("invalid evaluation failure".into());
            }
            for op in [0x94, 0x86, 0x94, 0x87] {
                self.expect(op)?;
            }
        } else if op != 0x87 {
            return Err("invalid evaluation completion".into());
        }
        self.expect(0x94)?;
        self.expect(b'.')?;
        if !self.bytes.is_empty() || self.remaining.unwrap_or_default() != 0 {
            return Err("trailing evaluation data".into());
        }
        Ok(())
    }
}

pub fn current_frames(data: &[u8], stamp: u64) -> Result<Option<Vec<&[u8]>>, String> {
    if data.len() > MAX {
        return Err("oversized evaluation".into());
    }
    let mut input = Current {
        bytes: data
            .strip_prefix(b"\x80\x05")
            .ok_or("unknown evaluation protocol")?,
        remaining: None,
    };
    input.expect(0x8c)?;
    if input.read(5)? != b"\x04done" {
        return Err("unknown evaluation event".into());
    }
    for op in [0x94, b']', 0x94] {
        input.expect(op)?;
    }
    let frames = match input.op()? {
        b'N' => None,
        b']' => Some(input.fragments()?),
        _ => return Err("invalid evaluation result".into()),
    };
    input.finish(frames.is_none(), stamp)?;
    Ok(frames)
}

#[cfg(test)]
mod tests {
    use super::*;

    // Protocol 5 encodes each small tuple within a single pickle FRAME.
    fn envelope(body: &[u8]) -> Vec<u8> {
        let mut raw = b"\x80\x05\x95".to_vec();
        raw.extend_from_slice(&(body.len() as u64).to_le_bytes());
        raw.extend_from_slice(body);
        raw
    }

    #[test]
    fn require_exact_envelopes_for_inline_spill_and_failure() {
        let inline = envelope(b"\x8c\x04done\x94]\x94]\x94C\x03end\x94aaK\x03\x87\x94.");
        let spill = envelope(b"\x8c\x04done\x94]\x94NaK\x03\x87\x94.");
        let error = envelope(b"\x8c\x04done\x94]\x94NaK\x03\x8c\x03bad\x94\x86\x94\x87\x94.");
        assert_eq!(
            current_frames(&inline, 3).unwrap().unwrap(),
            [b"end".as_slice()]
        );
        for marker in [&spill, &error] {
            assert!(current_frames(marker, 3).unwrap().is_none());
        }
        for raw in [inline, spill, error] {
            assert!(current_frames(&raw, 4).is_err());
            let mut corrupt = raw.clone();
            corrupt.push(0);
            assert!(current_frames(&corrupt, 3).is_err());
            for end in 0..raw.len() {
                assert!(current_frames(&raw[..end], 3).is_err());
            }
            for at in [3, 4, 11] {
                let mut corrupt = raw.clone();
                corrupt[at] = 1;
                assert!(current_frames(&corrupt, 3).is_err());
            }
        }
    }
}
