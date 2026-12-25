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
