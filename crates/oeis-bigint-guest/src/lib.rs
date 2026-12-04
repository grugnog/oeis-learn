//! Private, immutable append-only bigint arena. All candidate arithmetic is WASM.
//! Host transfer/status exports must NEVER be registered in the candidate linker.
use dashu_int::{IBig, UBig};
use std::cell::RefCell;

const INVALID_HANDLE: i32 = 1;
const LITERAL_LIMIT: i32 = 3;
const OUTPUT_LIMIT: i32 = 4;
const CONTROL_RANGE: i32 = 6;
const RUNTIME_FAILURE: i32 = 8;
struct Arena {
    values: Vec<IBig>,
    literals: Vec<i32>,
    status: i32,
    sealed: bool,
    loading: Option<bool>,
    buffer: Vec<u8>,
    output: Vec<u8>,
    output_sign: i32,
}
thread_local! { static STATE:RefCell<Option<Arena>>=const { RefCell::new(None) }; }
impl Arena {
    fn fail(&mut self, status: i32) -> i32 {
        if self.status == 0 {
            self.status = status;
        }
        0
    }
    fn insert(&mut self, n: IBig) -> i32 {
        if self.status != 0 {
            return 0;
        }
        if self.values.len() >= i32::MAX as usize {
            return self.fail(INVALID_HANDLE);
        }
        self.values.push(n);
        self.values.len() as i32
    }
    fn get(&mut self, h: i32) -> Option<IBig> {
        if self.status != 0 {
            return None;
        }
        if h <= 0 || h as usize > self.values.len() {
            self.fail(INVALID_HANDLE);
            return None;
        }
        Some(self.values[h as usize - 1].clone())
    }
}
fn with(f: impl FnOnce(&mut Arena) -> i32) -> i32 {
    STATE.with(|s| match s.borrow_mut().as_mut() {
        Some(a) => f(a),
        None => 0,
    })
}

#[no_mangle]
pub extern "C" fn host_init() -> i32 {
    STATE.with(|s| {
        let mut state = s.borrow_mut();
        if let Some(a) = state.as_mut() {
            return a.fail(RUNTIME_FAILURE);
        }
        *state = Some(Arena {
            values: Vec::new(),
            literals: Vec::new(),
            status: 0,
            sealed: false,
            loading: None,
            buffer: Vec::new(),
            output: Vec::new(),
            output_sign: 0,
        });
        1
    })
}
#[no_mangle]
pub extern "C" fn host_begin_load(literal: i32) -> i32 {
    with(|a| {
        if a.status != 0 {
            return 0;
        }
        if a.sealed || a.loading.is_some() || !(0..=1).contains(&literal) {
            return a.fail(RUNTIME_FAILURE);
        }
        a.loading = Some(literal == 1);
        a.buffer.clear();
        1
    })
}
#[no_mangle]
pub extern "C" fn host_load_byte(byte: i32) -> i32 {
    with(|a| {
        if a.status != 0 {
            return 0;
        }
        if a.loading.is_none() {
            return a.fail(RUNTIME_FAILURE);
        }
        if !(0..=255).contains(&byte) {
            return a.fail(LITERAL_LIMIT);
        }
        a.buffer.push(byte as u8);
        1
    })
}
#[no_mangle]
pub extern "C" fn host_finish_load(sign: i32) -> i32 {
    with(|a| {
        if a.status != 0 {
            return 0;
        }
        let Some(literal) = a.loading.take() else {
            return a.fail(RUNTIME_FAILURE);
        };
        if !(-1..=1).contains(&sign)
            || a.buffer.is_empty()
            || (a.buffer.len() > 1 && a.buffer.last() == Some(&0))
        {
            return a.fail(LITERAL_LIMIT);
        }
        let magnitude = UBig::from_le_bytes(&a.buffer);
        if (magnitude == UBig::ZERO) != (sign == 0) {
            return a.fail(LITERAL_LIMIT);
        }
        let mut value = IBig::from(magnitude);
        if sign < 0 {
            value = -value;
        }
        let h = a.insert(value);
        if literal && h != 0 {
            a.literals.push(h);
        }
        a.buffer.clear();
        h
    })
}
#[no_mangle]
pub extern "C" fn host_seal() -> i32 {
    with(|a| {
        if a.loading.is_some() {
            return a.fail(RUNTIME_FAILURE);
        }
        a.sealed = true;
        i32::from(a.status == 0)
    })
}
#[no_mangle]
pub extern "C" fn host_status() -> i32 {
    STATE.with(|s| s.borrow().as_ref().map_or(RUNTIME_FAILURE, |a| a.status))
}
#[no_mangle]
pub extern "C" fn from_i64(n: i64) -> i32 {
    with(|a| a.insert(IBig::from(n)))
}
#[no_mangle]
pub extern "C" fn constant(ordinal: i32) -> i32 {
    with(|a| {
        if a.status != 0 {
            return 0;
        }
        if ordinal < 0 || ordinal as usize >= a.literals.len() {
            return a.fail(INVALID_HANDLE);
        }
        a.literals[ordinal as usize]
    })
}
fn binary(x: i32, y: i32, op: u8) -> i32 {
    with(|a| {
        let Some(x) = a.get(x) else {
            return 0;
        };
        let Some(y) = a.get(y) else {
            return 0;
        };
        let value = match op {
            0 => x + y,
            1 => x - y,
            _ => x * y,
        };
        a.insert(value)
    })
}
#[no_mangle]
pub extern "C" fn add(x: i32, y: i32) -> i32 {
    binary(x, y, 0)
}
#[no_mangle]
pub extern "C" fn sub(x: i32, y: i32) -> i32 {
    binary(x, y, 1)
}
#[no_mangle]
pub extern "C" fn mul(x: i32, y: i32) -> i32 {
    binary(x, y, 2)
}
#[no_mangle]
pub extern "C" fn cmp(x: i32, y: i32) -> i32 {
    with(|a| {
        let Some(x) = a.get(x) else {
            return 0;
        };
        let Some(y) = a.get(y) else {
            return 0;
        };
        match x.cmp(&y) {
            std::cmp::Ordering::Less => -1,
            std::cmp::Ordering::Equal => 0,
            std::cmp::Ordering::Greater => 1,
        }
    })
}
#[no_mangle]
pub extern "C" fn to_control(x: i32) -> i32 {
    with(|a| {
        let Some(x) = a.get(x) else {
            return 0;
        };
        match u32::try_from(&x) {
            Ok(n) if n <= i32::MAX as u32 => n as i32,
            _ => a.fail(CONTROL_RANGE),
        }
    })
}
#[no_mangle]
pub extern "C" fn host_serialize(h: i32) -> i32 {
    with(|a| {
        let Some(n) = a.get(h) else {
            return 0;
        };
        let magnitude = n.clone().into_parts().1;
        a.output = magnitude.to_le_bytes().into_vec();
        if a.output.is_empty() {
            a.output.push(0);
        }
        a.output_sign = if n < IBig::ZERO {
            -1
        } else if n == IBig::ZERO {
            0
        } else {
            1
        };
        a.output.len() as i32
    })
}
#[no_mangle]
pub extern "C" fn host_output_sign() -> i32 {
    with(|a| if a.status == 0 { a.output_sign } else { 0 })
}
#[no_mangle]
pub extern "C" fn host_output_byte(index: i32) -> i32 {
    with(|a| {
        if a.status != 0 {
            return 0;
        }
        if index < 0 || index as usize >= a.output.len() {
            return a.fail(OUTPUT_LIMIT);
        }
        a.output[index as usize] as i32
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn signed_round_trip_and_sticky_failure() {
        assert_eq!(host_init(), 1);
        assert_eq!(host_begin_load(0), 1);
        for byte in [0, 0, 1] {
            assert_eq!(host_load_byte(byte), 1);
        }
        let handle = host_finish_load(-1);
        assert_eq!(host_seal(), 1);
        assert_eq!(host_serialize(handle), 3);
        assert_eq!(host_output_sign(), -1);
        assert_eq!(host_output_byte(2), 1);
        assert_eq!(to_control(handle), 0);
        assert_eq!(host_status(), CONTROL_RANGE);
    }
    #[test]
    fn invalid_handle_is_distinct() {
        host_init();
        assert_eq!(mul(0, 0), 0);
        assert_eq!(host_status(), INVALID_HANDLE);
    }
}
