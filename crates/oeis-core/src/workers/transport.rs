//! Network order !BBQQI: version, event, request number, monotonic stamp, payload bytes.
//! Commands have event zero. A socket is never reused across incarnations.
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
        let data = &self.data[self.offset..];
        if data.len() < HEADER {
            return Ok(None);
        }
        let len = u32::from_be_bytes(data[18..22].try_into().unwrap()) as usize;
        let stamp = u64::from_be_bytes(data[10..18].try_into().unwrap());
        if data[0] != 1
            || !(1..=6).contains(&data[1])
            || data[2..10] != id.to_be_bytes()
            || !(1..=MAX).contains(&len)
            || ((data[1] <= 2) != (stamp > 0))
        {
            return Err(io::ErrorKind::InvalidData.into());
        }
        if data.len() < HEADER + len {
            return Ok(None);
        }
        self.offset += HEADER + len;
        Ok(Some((data[1], stamp, data[HEADER..HEADER + len].to_vec())))
    }
}
