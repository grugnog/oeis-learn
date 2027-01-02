//! Explicit, bounded local diagnostics. Never imported into the owner cache,
//! recipient evidence, solver feedback or a saved verification checkpoint.
//! The caller identifies the lease. Serial numbers count physical attempts
//! in that lease, including any omitted from the bounded sample.
use super::*;

#[derive(Default, Serialize)]
pub(super) struct Trace {
    #[serde(skip)]
    capacity: usize,
    #[serde(skip)]
    checking: bool,
    records: Vec<serde_json::Value>,
    bytes: usize,
    dropped: u64,
}

impl Ledger {
    pub(super) fn trace_call(
        &mut self,
        binding: &[u8],
        answer: &Execution,
        limit: u64,
        spent: u64,
        purpose: Option<&'static str>,
    ) {
        let Some(trace) = &mut self.trace else { return };
        if trace.records.len() == trace.capacity
            || trace.bytes >= 65536
            || answer.index.len() + answer.value.as_ref().map_or(0, String::len) > 65536
        {
            trace.dropped += 1;
            return;
        }
        let purpose = purpose.unwrap_or(if trace.checking { "ordered" } else { "visible" });
        let record = serde_json::json!({
            "serial": trace.records.len() as u64 + trace.dropped,
            "binding": identity::digest(binding, None).ok(),
            "purpose": purpose,
            "index": answer.index,
            "limit": limit,
            "spent": spent,
            "outcome": answer.outcome,
            "value": answer.value
        });
        let size = record.to_string().len();
        if trace.bytes + size > 65536 {
            trace.dropped += 1;
        } else {
            trace.bytes += size;
            trace.records.push(record);
        }
    }
}

#[cfg(feature = "pyo3")]
impl ExecutionOwner {
    pub(crate) fn trace_attempts(&self, capacity: usize) -> Result<(), String> {
        if !(1..=256).contains(&capacity) {
            return Err("invalid execution trace limit".into());
        }
        self.ledger.lock().unwrap().trace = Some(Box::new(Trace {
            capacity,
            ..Trace::default()
        }));
        Ok(())
    }

    pub(crate) fn trace_checking(&self) {
        if let Some(trace) = &mut self.ledger.lock().unwrap().trace {
            trace.checking = true;
        }
    }

    pub(crate) fn take_attempt_trace(&self) -> Result<String, String> {
        let trace = self.ledger.lock().unwrap().trace.take();
        serde_json::to_string(&trace).map_err(|e| e.to_string())
    }
}
