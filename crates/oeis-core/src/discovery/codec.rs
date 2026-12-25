//! Historical pins are hashes of zlib streams, not just of their contents.
//! Use the same zlib level and wrapper as the Python encoder.
use std::ffi::{c_int, c_ulong};

#[link(name = "z")]
extern "C" {
    fn compressBound(len: c_ulong) -> c_ulong;
    fn compress2(
        out: *mut u8,
        written: *mut c_ulong,
        data: *const u8,
        len: c_ulong,
        level: c_int,
    ) -> c_int;
    fn uncompress2(
        out: *mut u8,
        written: *mut c_ulong,
        data: *const u8,
        read: *mut c_ulong,
    ) -> c_int;
}

fn buffer(size: usize) -> Result<Vec<u8>, String> {
    let mut out = Vec::new();
    out.try_reserve_exact(size)
        .map_err(|_| "zlib buffer allocation")?;
    out.resize(size, 0);
    Ok(out)
}

pub fn compress(data: &[u8]) -> Result<Vec<u8>, String> {
    let n = c_ulong::try_from(data.len()).map_err(|_| "zlib input too large")?;
    // SAFETY: compressBound is pure. Guard any wrap in its upper bound.
    let mut written = unsafe { compressBound(n) };
    if written < n {
        return Err("zlib length overflow".into());
    }
    let mut out = buffer(written as usize)?;
    // SAFETY: both slices are live, disjoint and have exactly the supplied capacities.
    if unsafe { compress2(out.as_mut_ptr(), &mut written, data.as_ptr(), n, 1) } != 0 {
        return Err("zlib compression failed".into());
    }
    out.truncate(written as usize);
    Ok(out)
}

pub fn decompress(data: &[u8], limit: usize) -> Result<Vec<u8>, String> {
    let n = c_ulong::try_from(data.len()).map_err(|_| "zlib input too large")?;
    let mut size = data.len().saturating_mul(3).max(256).min(limit.max(1));
    loop {
        let mut out = buffer(size)?;
        let mut written = c_ulong::try_from(size).map_err(|_| "zlib output too large")?;
        let mut read = n;
        // SAFETY: the two buffers are disjoint, valid and borrowed throughout.
        let result =
            unsafe { uncompress2(out.as_mut_ptr(), &mut written, data.as_ptr(), &mut read) };
        match result {
            0 if read != n => return Err("trailing compressed data".into()),
            0 if written as usize <= limit => {
                out.truncate(written as usize);
                return Ok(out);
            }
            -5 if size < limit => size = size.saturating_mul(2).min(limit),
            -5 | 0 => return Err("expanded payload exceeds limit".into()),
            _ => return Err("invalid or truncated zlib data".into()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn historic_pins_and_exact_stream_lengths() {
        // Python zlib.compress(b'["a",-123,0.0]', 1).
        let raw = br#"["a",-123,0.0]"#;
        let packed = compress(raw).unwrap();
        assert_eq!(
            packed
                .iter()
                .map(|b| format!("{b:02x}"))
                .collect::<String>(),
            "78018b564a54d2d1353432d631d033880500170c0307"
        );
        assert_eq!(decompress(&packed, raw.len()).unwrap(), raw);
        assert!(decompress(&packed, raw.len() - 1).is_err());
        assert!(decompress(&packed[1..], 128).is_err());
        assert!(decompress(&packed[..packed.len() - 1], 128).is_err());
        assert!(decompress(&[packed.clone(), packed].concat(), 128).is_err());
        assert_eq!(decompress(&compress(&[]).unwrap(), 0).unwrap(), b"");
        let large = vec![0; 300_000];
        assert_eq!(
            decompress(&compress(&large).unwrap(), large.len()).unwrap(),
            large
        );
    }
}
