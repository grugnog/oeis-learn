//! Deterministic typed rewrites. Frozen slot values are guards, never new writer literals.
mod arithmetic;
mod branches;
mod casts;
mod locals;

use crate::{
    grammar,
    language::{canonical_source, parse, Expr, Program, Statement},
};
use serde::Serialize;
use std::collections::BTreeSet;

// Rule names and their first versions are part of persisted proposal identities.
// The empty selection (execute the original) also carries the v4 identifier.
const V4_VERSION: &str = "typed-rewrite/v4";
const V5_VERSION: &str = "typed-rewrite/v5";
pub const DISCOVERY_VERSION: &str = "typed-rewrite/v6";
// Explicit studies only. Selection is independent of discovery and novelty.
const TRIAL_VERSION: &str = "typed-rewrite/v7";
const LOOP_PROOFS: &[&str] = &["loop-counter", "loop-range", "loop-bound"];

pub fn discovery_rules() -> Vec<String> {
    V5_RULES
        .iter()
        .chain(DISCOVERY_ADDITIONS)
        .map(|s| s.to_string())
        .collect()
}

pub fn rule_version(names: &[String]) -> Result<&'static str, String> {
    let mut version = V4_VERSION;
    for name in names {
        if LOOP_PROOFS.contains(&name.as_str()) {
            version = TRIAL_VERSION;
        } else if DISCOVERY_ADDITIONS.contains(&name.as_str()) {
            if version != TRIAL_VERSION {
                version = DISCOVERY_VERSION;
            }
        } else if !V5_RULES.contains(&name.as_str()) {
            return Err(format!("unknown rewrite rule {name}"));
        } else if version == V4_VERSION && STRUCTURAL_RULES.contains(&name.as_str()) {
            version = V5_VERSION;
        }
    }
    Ok(version)
}

// Each version covers rule order and semantics. Keep the audit beside the switches
// so adding a family also requires describing its guard. Integer and range facts
// derived from parameters expire on refit. Totality excludes language errors only:
// changing operand order, literal loads or even local initialization can shift
// the resource boundary. Compare the final bound pair under identical limits.
macro_rules! reviewed_rules {
    ($($name:literal => $guard:literal,)+
     optional: $($optional:literal => $scope:literal,)+
     structural: $($new:literal => $proof:literal,)+
     discovery: $($added:literal => $precondition:literal,)+) => {
        pub const COST_BASELINE: &[&str] = &[$($name),+];
        const STRUCTURAL_RULES: &[&str] = &[$($new),+];
        pub const V5_RULES: &[&str] = &[$($name),+, $($optional),+, $($new),+];
        pub const DISCOVERY_ADDITIONS: &[&str] = &[$($added),+];
        pub const GUARDS: &[(&str, &str)] = &[
            $(($name, $guard)),+, $(($optional, $scope)),+,
            $(($new, $proof)),+, $(($added, $precondition)),+
        ];
    };
}

reviewed_rules! {
    "compare" => "Fold equal total operands or known integer/control pairs. May expose a constant branch.",
    "branch" => "Inline the chosen arm of a constant statement condition. The other arm is lazy.",
    "select" => "Eager arms. Drop a total unused arm for a constant test or merge equal total arms with a total test.",
    "add-zero" => "Remove a known zero from addition or the right of subtraction. Keep the other operand.",
    "multiply" => "Remove a known one. A known zero may discard only a total factor.",
    "cancel" => "Cancel repeated total terms in x-x or (x+y)-x, retaining the unmatched term.",
    "commute" => "Reorder total add, mul and eq operands only in loop-free programs. Recompute ranks after pruning.",
    "cast-round-trip" => "Remove inverse casts from control, or from a bigint proven in control range.",
    "dead-store" => "Discard a total RHS only if dead across both arms, loop-carried reads and zero trips.",
    "identity-store" => "Drop only a direct self-copy. Revisit liveness after removal.",
    "dead-loop" => "Drop a total bound with dead exit counter and an empty pruned body or literal zero trips.",
    "compact" => "Drop unmentioned locals only in loop-free programs. Always remap surviving slots by first use.",
    optional:
    "loop-liveness" => "Drop total dead stores after stabilizing loop demands, including zero trips, reset and bound reads.",
    "empty-branch" => "Discard a total statement test only when both arms are empty.",
    "empty-loop" => "For empty or zero-trip loops preserve the evaluated bound as the exit counter when needed or fallible.",
    "typed-default" => "Replace reads only where every incoming path proves the typed default. Invalidate possible loop writes.",
    "control-literal" => "Fold to_bigint of literal control 0/1 only. Upfront literal loading can cost fuel even in a lazy branch.",
    structural:
    "control-small" => "Only increment of literal control zero or to_control of a writer integer literal 0 or 1. Never read a fit.",
    "range-proof" => "Discard only total comparisons with proven interval ordering or a bigint round trip entirely inside control range. No sampled facts.",
    "literal-neutral" => "Fold literal controls only where the final writer introduces no new literal or fitted-slot loads, even in lazy arms.",
    "cancel-pair" => "Cancel a structurally equal pair at one read version in a total sum or difference. Preserve the sign.",
    "factor-product" => "Pull one identical factor from two total products without a temporary or distribution.",
    "bounded-terms" => "Examine up to eight total additive terms at one read version for a cancellation or shared factor. Keep unpaired order.",
    "copy-leaf" => "Propagate total leaves only. Intersect facts at joins and invalidate source, destination and possible loop writes.",
    "redundant-set" => "Remove only a total leaf assignment equal to the value known on every predecessor, including typed initialization.",
    "sink-once" => "Inline a total, non-self-referential definition into the sole immediately following straight-line use. Never duplicate work.",
    "strict-cost" => "Keep a structural rewrite only if the complete legal target beats the selected v4 defaults, including EOS.",
    discovery:
    "dominated-store" => "A dead target and a previous evaluation on every path with unchanged inputs.",
    "bound-conversion" => "Prove both control bounds and all intermediate conversions again for each binding.",
    "unused-local" => "Remove unmentioned native controls and booleans. Bigint initialization consumes fuel.",
    "disjoint-literals" => "Skip the speculative literal pass only when control-literal already handles both terminals.",
}

#[derive(Serialize)]
pub struct Normalized {
    pub version: &'static str,
    pub rules: Vec<String>,
    pub trace: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub declined: Option<&'static str>,
    pub structure: String,
    /// Fitting route of the input before any rewrite.
    pub raw_fast_path: bool,
    /// Original slot ordinal for each surviving canonical slot.
    pub slot_map: Vec<usize>,
    pub assignment: Option<Vec<String>>,
}

pub(super) struct Pass<'a> {
    rules: &'a [String],
    binding: Option<&'a [String]>,
    has_loop: bool,
    loop_proofs: bool,
    slot_ranks: Vec<usize>,
    trace: Vec<String>,
    term_limit: bool,
}

impl Pass<'_> {
    fn enabled(&self, name: &str) -> bool {
        self.rules.iter().any(|s| s == name)
    }
    fn record(&mut self, name: &str) {
        self.trace.push(name.to_owned());
    }

    fn integer<'a>(&'a self, expr: &'a Expr) -> Option<&'a str> {
        match expr {
            Expr::Int(n) => Some(n),
            Expr::Param(p) => self.binding?.get(*p).map(String::as_str),
            _ => None,
        }
    }

    fn in_control_range(&self, e: &Expr) -> bool {
        matches!(e, Expr::Call(op, _, _) if op=="to_bigint")
            || self
                .integer(e)
                .is_some_and(|v| v.parse::<i32>().is_ok_and(|n| n >= 0))
    }

    // Resource differences are measured separately in the paired execution.
    // Never statically discard or reorder a possible language error.
    fn total(&self, e: &Expr) -> bool {
        if let Expr::Call(op, args, _) = e {
            args.iter().all(|a| self.total(a))
                && match op.as_str() {
                    "to_control" => self.in_control_range(&args[0]),
                    "increment" => matches!(args[0], Expr::Control(n) if n < i32::MAX as u32),
                    _ => true,
                }
        } else {
            true
        }
    }

    // Strengthen totality only inside the range rule. Other rules retain
    // their original scope, including v4 commutation and fitting guards.
    fn range_total(e: &Expr) -> bool {
        let Expr::Call(op, args, _) = e else {
            return true;
        };
        args.iter().all(|x| Self::range_total(x))
            && match op.as_str() {
                "to_control" => {
                    casts::interval(&args[0]).is_some_and(|(l, h)| l >= 0 && h <= casts::MAX)
                }
                "increment" => casts::interval(&args[0]).is_some_and(|(_, h)| h < casts::MAX),
                _ => true,
            }
    }

    fn expr(&mut self, e: &mut Expr) {
        let Expr::Call(op, args, _) = e else { return };
        for child in args.iter_mut() {
            self.expr(child);
        }
        for family in [
            branches::expression,
            arithmetic::expression,
            casts::expression,
        ] {
            if let Some((rule, replacement)) = family(self, op, args) {
                *e = replacement;
                self.record(rule);
                return;
            }
        }
        if self.enabled("bounded-terms") && matches!(op.as_str(), "add" | "sub") {
            match arithmetic::bounded_terms(op, args) {
                Ok(Some(replacement)) => {
                    *e = replacement;
                    self.record("bounded-terms");
                }
                Err(()) => self.term_limit = true,
                Ok(None) => (),
            }
        }
    }

    fn body(&mut self, body: &mut Vec<Statement>) {
        let mut out = Vec::new();
        for mut stmt in std::mem::take(body) {
            match &mut stmt {
                Statement::Set(_, e) => self.expr(e),
                Statement::Loop(_, e, b) => {
                    self.expr(e);
                    self.body(b);
                }
                Statement::If(c, a, b) => {
                    self.expr(c);
                    self.body(a);
                    self.body(b);
                    if a.is_empty() && b.is_empty() && branches::drop_empty(self, c) {
                        self.record("empty-branch");
                        continue;
                    }
                    if self.enabled("branch") {
                        if let Expr::Bool(choice) = c {
                            out.append(if *choice { a } else { b });
                            self.record("branch");
                            continue;
                        }
                    }
                }
            }
            out.push(stmt);
        }
        *body = out;
    }
}

fn slots(e: &mut Expr, order: &mut Vec<usize>) {
    match e {
        Expr::Param(p) => {
            if !order.contains(p) {
                order.push(*p);
            }
            *p = order.iter().position(|n| n == p).unwrap();
        }
        Expr::Call(_, args, _) => {
            for a in args {
                slots(a, order);
            }
        }
        _ => (),
    }
}

fn body_slots(body: &mut [Statement], order: &mut Vec<usize>) {
    for stmt in body {
        match stmt {
            Statement::Set(_, e) => slots(e, order),
            Statement::Loop(_, e, b) => {
                slots(e, order);
                body_slots(b, order);
            }
            Statement::If(e, a, b) => {
                slots(e, order);
                body_slots(a, order);
                body_slots(b, order);
            }
        }
    }
}

struct Policy {
    version: &'static str,
    rules: Vec<String>,
}

/// Apply exactly the selected rules. Discovery, pre-fit novelty and original
/// execution all supply their own selection, including an explicit empty list.
pub fn normalize(
    source: &str,
    selected: &[String],
    binding: Option<&[String]>,
) -> Result<Normalized, String> {
    let version = rule_version(selected)?;
    let rules = V5_RULES
        .iter()
        .chain(DISCOVERY_ADDITIONS)
        .chain(LOOP_PROOFS)
        .filter(|r| selected.iter().any(|n| n == **r))
        .map(|r| r.to_string())
        .collect();
    let policy = Policy { version, rules };
    if version == V4_VERSION {
        return stable(source, &policy, binding);
    }
    let names = &policy.rules;
    // Establish the best target without the speculative literal first. A
    // rejected load must not veto independent improvements in other families.
    let disjoint = names.iter().any(|n| n == "disjoint-literals")
        && names.iter().any(|n| n == "control-literal");
    let mut best = if !disjoint && names.iter().any(|n| n == "literal-neutral") {
        let mut prior: Vec<_> = names
            .iter()
            .filter(|n| *n != "literal-neutral")
            .cloned()
            .collect();
        if rule_version(&prior)? == V4_VERSION {
            prior.push("strict-cost".into());
        }
        normalize(source, &prior, binding)?
    } else {
        let baseline = Policy {
            version: V4_VERSION,
            rules: names
                .iter()
                .filter(|s| COST_BASELINE.contains(&s.as_str()))
                .cloned()
                .collect(),
        };
        stable(source, &baseline, binding)?
    };
    best.version = version;
    let cost = |s: &str| -> Result<usize, String> { Ok(grammar::encode(&parse(s, true)?)?.len()) };
    let mut tokens = cost(&best.structure)?;
    // The cost is integral and strictly descending. Each pass starts at a valid
    // writer and can be discarded in its entirety, including speculative slots.
    loop {
        let next = match stable(&best.structure, &policy, best.assignment.as_deref()) {
            Ok(next) => next,
            Err(reason) => {
                best.declined = Some(if reason == "structural work limit" {
                    "budget"
                } else {
                    "invalid"
                });
                break;
            }
        };
        best.declined = next.declined.or(best.declined);
        let after = cost(&next.structure)?;
        if after >= tokens {
            if next.structure != best.structure || !next.trace.is_empty() {
                best.declined = Some("cost");
            }
            break;
        }
        if next.trace.iter().any(|r| r == "literal-neutral")
            && !casts::neutral_loads(&best.structure, &next.structure, &next.slot_map)
        {
            best.declined = Some("literal-load");
            break;
        }
        tokens = after;
        best.slot_map = next.slot_map.iter().map(|&i| best.slot_map[i]).collect();
        best.structure = next.structure;
        best.assignment = next.assignment;
        best.trace.extend(next.trace);
    }
    best.rules = policy.rules;
    Ok(best)
}

fn stable(source: &str, policy: &Policy, binding: Option<&[String]>) -> Result<Normalized, String> {
    let mut result = normalize_once(source, policy, binding)?;
    let mut renumbered = result.slot_map.windows(2).any(|p| p[0] > p[1]);
    let mut rounds = 0;
    while renumbered {
        rounds += 1;
        if rounds > 32 && policy.version != V4_VERSION {
            return Err("structural work limit".into());
        }
        let next = normalize_once(&result.structure, policy, result.assignment.as_deref())?;
        if next.structure == result.structure {
            break;
        }
        renumbered = next.slot_map.windows(2).any(|p| p[0] > p[1]);
        result.slot_map = next.slot_map.iter().map(|&i| result.slot_map[i]).collect();
        result.structure = next.structure;
        result.assignment = next.assignment;
        result.declined = next.declined.or(result.declined);
        result.trace.extend(next.trace);
    }
    Ok(result)
}

fn normalize_once(
    source: &str,
    policy: &Policy,
    binding: Option<&[String]>,
) -> Result<Normalized, String> {
    let mut p: Program = parse(source, true)?;
    grammar::encode(&p)?;
    if let Some(values) = binding {
        crate::score::grounded(&p.source, values)?;
    }
    let mut pass = Pass {
        rules: &policy.rules,
        binding,
        has_loop: false,
        loop_proofs: policy.version == TRIAL_VERSION,
        slot_ranks: Vec::new(),
        trace: Vec::new(),
        term_limit: false,
    };
    let raw_fast_path = crate::fit::fast_path(&p);
    let mut rounds = 0;
    loop {
        rounds += 1;
        if rounds > 64 && policy.version != V4_VERSION {
            return Err("structural work limit".into());
        }
        // Recompute after branch and dead-loop pruning. Do not let a second
        // normalization discover a new straight-line optimization.
        pass.has_loop = locals::has_loop(&p.body);
        if !pass.has_loop && p.parameters.len() > 1 && pass.enabled("commute") {
            pass.slot_ranks = arithmetic::slot_ranks(&p, &pass);
        }
        let before = pass.trace.len();
        pass.body(&mut p.body);
        pass.expr(&mut p.result);
        let mut live = BTreeSet::new();
        locals::reads(&p.result, &mut live);
        locals::prune(&mut p.body, &mut live, &mut pass);
        if pass.enabled("dominated-store") {
            locals::dominated(&mut p, &mut pass);
        }
        if pass.enabled("typed-default") {
            locals::substitute_defaults(&mut p, &mut pass);
        }
        if pass.enabled("copy-leaf") {
            locals::leaf_flow(&mut p, &mut pass, false);
        }
        if pass.enabled("redundant-set") {
            locals::leaf_flow(&mut p, &mut pass, true);
        }
        if pass.enabled("sink-once") {
            locals::sink_once(&mut p, &mut pass);
        }
        if pass.trace.len() == before {
            break;
        }
    }
    // A096053: deleting an unused local changed the initialization cost and
    // the fuel boundary in a loop. Preserve the entire layout in that case.
    if pass.enabled("compact") && !pass.has_loop {
        let mut used = BTreeSet::new();
        locals::mentions(&p.body, &mut used);
        locals::reads(&p.result, &mut used);
        let before = p.locals.len();
        p.locals.retain(|n, _| used.contains(n));
        if before != p.locals.len() {
            pass.record("compact");
        }
    }
    if pass.enabled("unused-local") {
        locals::unused_native(&mut p, &mut pass);
    }
    let mut slot_map = Vec::new();
    body_slots(&mut p.body, &mut slot_map);
    slots(&mut p.result, &mut slot_map);
    if pass.enabled("compact") && slot_map != p.parameters {
        pass.record("compact");
    }
    let output = parse(&canonical_source(&p), true)?;
    grammar::encode(&output)?;
    let assignment = binding.map(|values| slot_map.iter().map(|i| values[*i].clone()).collect());
    Ok(Normalized {
        version: policy.version,
        rules: policy.rules.clone(),
        trace: pass.trace,
        declined: pass.term_limit.then_some("term-limit"),
        structure: output.source,
        raw_fast_path,
        assignment,
        slot_map,
    })
}
