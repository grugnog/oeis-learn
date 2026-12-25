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
const VERSION: &[u8; 3] = b"OE\x02";

pub fn pack_evaluation(nonce: &[u8], frames: &[&[u8]]) -> Result<Vec<u8>, String> {
    if nonce.len() != 32 || !(1..=MEMBERS).contains(&frames.len()) {
        return Err("invalid evaluation assignment or count".into());
    }
    let size = frames
        .iter()
        .try_fold(40usize, |n, frame| {
            if frame.is_empty() {
                return None;
            }
            n.checked_add(4)?
                .checked_add(frame.len())
                .filter(|&n| n <= MAX)
        })
        .ok_or("invalid evaluation frame length")?;
    let mut data = Vec::with_capacity(size);
    data.extend_from_slice(VERSION);
    data.push(1);
    data.extend_from_slice(nonce);
    data.extend_from_slice(&(frames.len() as u32).to_be_bytes());
    for frame in frames {
        data.extend_from_slice(&(frame.len() as u32).to_be_bytes());
        data.extend_from_slice(frame);
    }
    Ok(data)
}

pub fn evaluation_frames<'a>(nonce: &[u8], data: &'a [u8]) -> Result<Vec<&'a [u8]>, String> {
    if data.len() > MAX
        || data.len() < 40
        || !data.starts_with(VERSION)
        || data[3] != 1
        || nonce != &data[4..36]
    {
        return Err("wrong evaluation version, tag or incarnation".into());
    }
    let count = u32::from_be_bytes(data[36..40].try_into().unwrap()) as usize;
    if !(1..=MEMBERS).contains(&count) {
        return Err("invalid evaluation member count".into());
    }
    let mut bytes = &data[40..];
    let mut frames = Vec::with_capacity(count);
    for _ in 0..count {
        let (len, remaining) = bytes
            .split_first_chunk::<4>()
            .ok_or("truncated evaluation length")?;
        let size = u32::from_be_bytes(*len) as usize;
        if size == 0 || size > remaining.len() {
            return Err("invalid evaluation length".into());
        }
        let (frame, rest) = remaining.split_at(size);
        frames.push(frame);
        bytes = rest;
    }
    if !bytes.is_empty() {
        return Err("trailing evaluation bytes".into());
    }
    Ok(frames)
}

// A recognizer for exactly CPython protocol 5's successful, uninstrumented
// ("done", [[bytes, ...]], stamp) tuple. No object construction, globals or
// memo lookups. Byte strings larger than 64 KiB are written outside FRAME.
struct Current<'a> {
    bytes: &'a [u8],
    remaining: usize,
}
impl<'a> Current<'a> {
    fn read(&mut self, n: usize) -> Result<&'a [u8], String> {
        if self.remaining > 0 {
            self.remaining = self
                .remaining
                .checked_sub(n)
                .ok_or("evaluation crossed frame boundary")?;
        }
        self.bytes
            .split_off(..n)
            .ok_or_else(|| "truncated evaluation".into())
    }
    fn op(&mut self) -> Result<u8, String> {
        if self.remaining == 0 && self.bytes.first() == Some(&0x95) {
            let header = self.read(9)?;
            let n = u64::from_le_bytes(header[1..].try_into().unwrap());
            if n == 0 || n > self.bytes.len() as u64 {
                return Err("invalid evaluation frame size".into());
            }
            self.remaining = n as usize;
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
        let n = match self.op()? {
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
        Ok(u64::from_le_bytes(bytes))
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
        remaining: 0,
    };
    input.expect(0x8c)?;
    if input.read(5)? != b"\x04done" {
        return Err("unknown evaluation event".into());
    }
    for op in [0x94, b']', 0x94] {
        input.expect(op)?;
    }
    match input.op()? {
        // The existing Python adapter handles errors and private-file reads.
        b'N' => return Ok(None),
        b']' => (),
        _ => return Err("invalid evaluation result".into()),
    }
    input.expect(0x94)?;
    let mut frames = Vec::new();
    let mut op = input.op()?;
    let multiple = op == b'(';
    if multiple {
        op = input.op()?;
    }
    loop {
        if frames.len() >= MEMBERS {
            return Err("too many evaluation fragments".into());
        }
        let n = match op {
            b'C' => input.read(1)?[0] as usize,
            b'B' => u32::from_le_bytes(input.read(4)?.try_into().unwrap()) as usize,
            _ => return Err("invalid evaluation fragment type".into()),
        };
        if n == 0 {
            return Err("empty evaluation fragment".into());
        }
        frames.push(input.read(n)?);
        input.expect(0x94)?;
        op = input.op()?;
        if multiple && op == b'e' || !multiple && op == b'a' {
            break;
        }
        if !multiple {
            return Err("invalid evaluation member".into());
        }
    }
    input.expect(b'a')?;
    if input.stamp()? != stamp {
        return Err("inconsistent worker stamp".into());
    }
    for op in [0x87, 0x94, b'.'] {
        input.expect(op)?;
    }
    if !input.bytes.is_empty() || input.remaining != 0 {
        return Err("trailing evaluation data".into());
    }
    Ok(Some(frames))
}
