//! Immutable verification before a page can affect membership. Keep the
//! canonical input bytes for identities (including Python float spellings).
use crate::{catalog, identity, runtime, score};
use serde::Deserialize;
use serde_json::{value::RawValue, Value};
use std::collections::BTreeMap;

const INVALID: &str = "inconsistent ordered source coverage";

#[derive(Deserialize)]
struct Source {
    chain: String,
    context: String,
    pair_digest: String,
    count: u64,
    entry: String,
    parser: String,
    prompt_start: u64,
    revision: String,
    source_id: String,
    verified_end: bool,
    visible_count: u64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Retry {
    start: u64,
    end: u64,
    attempts: Vec<(u64, String)>,
}

#[derive(Deserialize)]
struct Check {
    source_id: String,
    coverage: Source,
    coverage_seal: String,
    eligible: bool,
    executed: u64,
    matched: u64,
    first_failure: Value,
    first_unresolved: Value,
    held_out: u64,
    source_end: bool,
    stop_reason: String,
    weight: Box<RawValue>,
    retries: Vec<Retry>,
    #[serde(default)]
    grants: Vec<runtime::GrantRun>,
    #[serde(default)]
    inherited: Option<usize>,
    #[serde(default)]
    sparse: Vec<Value>,
    #[serde(default)]
    allowance: u64,
}

pub(super) fn before(a: &str, b: &str) -> bool {
    let neg = a.starts_with('-');
    match (neg, b.starts_with('-')) {
        (true, false) => true,
        (false, true) => false,
        _ if neg => (a.len(), a) > (b.len(), b),
        _ => (a.len(), a) < (b.len(), b),
    }
}

fn sha(text: &str) -> bool {
    text.strip_prefix("sha256:").is_some_and(|s| {
        s.len() == 64
            && s.bytes()
                .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    })
}

fn decimal<'a>(v: &'a Value, key: &str) -> Result<&'a str, String> {
    let s = v[key].as_str().ok_or(INVALID)?;
    identity::decimal(s)?;
    Ok(s)
}

impl Check {
    fn validate(
        &self,
        entry: &str,
        prompt: &[(String, String)],
        revision: &str,
        fuel: u64,
        mode: &Value,
    ) -> Result<(), String> {
        let c = &self.coverage;
        let (n, k, h, v) = (
            self.executed,
            self.matched,
            self.held_out,
            prompt.len() as u64,
        );
        let source = &self.source_id;
        let limited = (source.starts_with("git:") && source.len() > 4)
            || source.strip_prefix("main-").is_some_and(sha);
        let exact = self.stop_reason == "source_end";
        let eligible = exact && k >= 20 && h > 0;
        if c.entry != entry
            || c.revision != revision
            || c.parser != catalog::SOURCE_PARSER
            || source != &c.source_id
            || (!limited && !sha(source))
            || c.verified_end == limited
            || ![&c.chain, &c.context, &c.pair_digest]
                .into_iter()
                .all(|s| sha(s))
            || c.count > i64::MAX as u64
            || c.prompt_start >= c.count
            || n > c.count
            || k > n
            || v == 0
            || c.visible_count != v
            || v != 20.min((c.count - c.prompt_start) / 2)
            || h != k - k.saturating_sub(c.prompt_start).min(v)
            || self.eligible != eligible
            || self.source_end != exact
            || !self.first_unresolved.is_null()
            || self.weight.get().parse::<f64>().map_err(|_| INVALID)?
                != if eligible {
                    score::evidence_weight(h)
                } else {
                    0.
                }
            || prompt.windows(2).any(|p| !before(&p[0].0, &p[1].0))
        {
            return Err(INVALID.into());
        }
        let fail = &self.first_failure;
        match self.stop_reason.as_str() {
            "source_end" | "source_limited"
                if n == k && n == c.count && exact != limited && k - h == v && fail.is_null() =>
            {
                ()
            }
            "mismatch" | "invalid_operation"
                if n == k + 1 && fail["ordinal"].as_u64() == Some(k) =>
            {
                let index = decimal(fail, "index")?;
                let expected = decimal(fail, "expected")?;
                if !(k == h && before(index, &prompt[0].0)
                    || k - h == v && before(&prompt[prompt.len() - 1].0, index))
                {
                    return Err(INVALID.into());
                }
                if self.stop_reason == "mismatch" {
                    if decimal(fail, "actual")? == expected
                        || fail.get("error") != Some(&Value::Null)
                    {
                        return Err(INVALID.into());
                    }
                } else if fail["error"] != "invalid_operation"
                    || fail.get("actual") != Some(&Value::Null)
                {
                    return Err(INVALID.into());
                }
            }
            _ => return Err(INVALID.into()),
        }
        let mut probes = BTreeMap::new();
        for p in &self.sparse {
            let ordinal = p["ordinal"].as_u64().ok_or(INVALID)?;
            let index = decimal(p, "index")?;
            decimal(p, "expected")?;
            if p.as_object().is_none_or(|m| {
                m.len() != 6 + usize::from(m.contains_key("issue"))
                    || !m.contains_key("error")
                    || !m.contains_key("actual")
            }) || !(1..c.count).contains(&ordinal)
                || probes.insert(ordinal, index).is_some()
                || p["matched"].as_bool() != Some(p["expected"] == p["actual"])
            {
                return Err(INVALID.into());
            }
            if p["error"].is_null() {
                decimal(p, "actual")?;
            } else if !p["actual"].is_null()
                || !matches!(
                    p["error"].as_str(),
                    Some("invalid_operation" | "fuel_exhausted" | "memory_exhausted")
                )
            {
                return Err(INVALID.into());
            }
            if (p["error"].is_null() || p["error"] == "invalid_operation")
                && ((p["matched"] == false && (ordinal < k || fail.is_null()))
                    || (!fail.is_null()
                        && ordinal == k
                        && fail
                            .as_object()
                            .unwrap()
                            .iter()
                            .any(|(key, x)| p.get(key) != Some(x))))
            {
                return Err(INVALID.into());
            }
        }
        if probes
            .values()
            .zip(probes.values().skip(1))
            .any(|(a, b)| !before(a, b))
        {
            return Err(INVALID.into());
        }
        let raised = *mode == score::checks::PREFIX_FUEL_V2;
        let tiers = raised || *mode == score::checks::PREFIX_FUEL;
        let mut previous = 0;
        let retry = "inconsistent execution retry range";
        if self.allowance > 3 {
            return Err(retry.into());
        }
        for r in &self.retries {
            let extra = if tiers {
                runtime::tiers(usize::try_from(r.start).unwrap_or(usize::MAX), 0)
            } else {
                0
            };
            let count = r.attempts.len();
            let invalid = r.end == n && self.stop_reason == "invalid_operation";
            if previous > r.start
                || r.start >= r.end
                || r.end > n
                || !(2..=1 + extra + self.allowance as usize).contains(&count)
                || invalid && r.end - r.start != 1
            {
                return Err(retry.into());
            }
            for (i, (limit, status)) in r.attempts.iter().enumerate() {
                let outcome = if i + 1 < count {
                    "fuel_exhausted"
                } else if invalid {
                    "invalid_operation"
                } else {
                    "value"
                };
                if *limit == 0
                    || fuel.checked_mul(4u64.pow(i as u32)) != Some(*limit)
                    || status != outcome
                {
                    return Err(retry.into());
                }
            }
            previous = r.end;
        }
        self.validate_grants(fuel, mode, previous)
    }

    fn validate_grants(&self, fuel: u64, mode: &Value, previous: u64) -> Result<(), String> {
        let raised = *mode == score::checks::PREFIX_FUEL_V2;
        let tiers = raised || *mode == score::checks::PREFIX_FUEL;
        let n = self.executed;
        let c = &self.coverage;
        let invalid = "incomplete or incompatible verification grants";
        let mut previous_issue = 0;
        let mut bound = c.count;
        for sample in &self.sparse {
            let ordinal = sample["ordinal"].as_u64().ok_or(invalid)?;
            if ordinal >= bound {
                return Err(invalid.into());
            }
            if sample["matched"] == false
                && (sample["error"].is_null() || sample["error"] == "invalid_operation")
            {
                bound = ordinal;
            }
            if let Some(raw) = sample.get("issue") {
                let issue: runtime::ProbeIssue =
                    serde_json::from_value(raw.clone()).map_err(|_| "invalid sparse grant")?;
                if issue.prefix < previous_issue {
                    return Err(invalid.into());
                }
                previous_issue = issue.prefix;
                if !tiers
                    || !raised && issue.grant.policy == runtime::GrantPolicy::V2
                    || self.grants.is_empty()
                    || !sample["error"].is_null()
                        && sample["error"] != "invalid_operation"
                        && issue.fuel != issue.grant.limit
                {
                    return Err(invalid.into());
                }
                issue.validate(
                    fuel,
                    c.verified_end.then_some(c.count as usize),
                    self.allowance as usize,
                    ordinal as usize,
                    self.matched as usize,
                )?;
            } else if !self.grants.is_empty()
                && self.inherited.is_none()
                && self.grants[0].stepped.is_none()
            {
                return Err(invalid.into());
            }
        }
        if self.grants.is_empty() {
            if raised || self.inherited.is_some() {
                return Err(invalid.into());
            }
            return Ok(());
        }
        let mut start = self.inherited.unwrap_or(0);
        if !tiers || previous > start as u64 || self.inherited == Some(0) {
            return Err(invalid.into());
        }
        let mut activated = false;
        for run in &self.grants {
            let terminal = run.end as u64 == n && self.stop_reason == "invalid_operation";
            if run.start != start
                || run.stepped.is_some() && start != self.inherited.unwrap_or(0)
                || run.end <= start
                || run.end as u64 > n
                || terminal && run.end - run.start != 1
            {
                return Err(invalid.into());
            }
            run.validate(
                fuel,
                c.verified_end.then_some(c.count as usize),
                self.allowance as usize,
                Some(if terminal {
                    "invalid_operation"
                } else {
                    "value"
                }),
            )?;
            for grant in &run.grants {
                if grant.policy == runtime::GrantPolicy::V2 {
                    activated = true;
                } else if activated {
                    return Err(invalid.into());
                }
            }
            start = run.end;
        }
        if start as u64 != n || activated != raised {
            return Err(invalid.into());
        }
        Ok(())
    }
}

/// Recheck this portion independently when decoding a cached or historical
/// check. The complete page verifier also authenticates its outer seals.
#[pyo3::pyfunction]
pub(super) fn verify_grants(data: &str, fuel: u64, mode: &str) -> pyo3::PyResult<()> {
    use pyo3::exceptions::PyValueError;
    let check: Check = serde_json::from_str(data)
        .map_err(|_| PyValueError::new_err("invalid verification grant receipt"))?;
    let previous = check.retries.last().map_or(0, |r| r.end);
    check
        .validate_grants(fuel, &Value::String(mode.into()), previous)
        .map_err(PyValueError::new_err)
}

pub(super) struct Proof {
    pub entry: String,
    pub prompt: String,
    pub source: String,
    pub data: String,
    pub id: String,
    pub digest: String,
    pub eligible: bool,
    pub observation: Option<String>,
}

pub(super) type Input = (String, String, String, Option<String>);

pub(super) fn prepare(
    evaluation: &str,
    rules: &[u8],
    policy: &str,
    revision: &str,
    fuel: u64,
    inputs: Vec<Input>,
) -> Result<Vec<Proof>, String> {
    let original: Value = serde_json::from_str(policy).map_err(|_| INVALID)?;
    let fuel_text = fuel.to_string();
    let mut rows = Vec::<Proof>::with_capacity(inputs.len());
    for (entry, prompt, data, observation) in inputs {
        if rows.last().is_some_and(|r| r.entry >= entry) {
            return Err("duplicate or unordered entry".into());
        }
        let terms: Vec<(String, String)> = serde_json::from_str(&prompt).map_err(|_| INVALID)?;
        let visible = identity::prompt(&entry, catalog::VISIBLE_SPLIT, &terms)?;
        let check: Check = serde_json::from_str(&data).map_err(|_| INVALID)?;
        check.validate(&entry, &terms, revision, fuel, &original[1])?;
        let mut ordered: BTreeMap<String, &RawValue> =
            serde_json::from_str(&data).map_err(|_| INVALID)?;
        ordered.remove("coverage_seal");
        let bytes = serde_json::to_vec(&ordered).map_err(|_| INVALID)?;
        if identity::coverage_seal(evaluation, policy, &visible, fuel_text.as_bytes(), &bytes)?
            != check.coverage_seal
        {
            return Err("incompatible ordered coverage seal".into());
        }
        let (id, digest) = identity::verdict_receipt(
            evaluation,
            rules,
            &visible,
            &check.source_id,
            data.as_bytes(),
        )?;
        rows.push(Proof {
            entry,
            prompt,
            source: check.source_id,
            data,
            id,
            digest,
            eligible: check.eligible,
            observation,
        });
    }
    Ok(rows)
}
