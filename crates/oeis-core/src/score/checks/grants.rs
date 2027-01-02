//! Ordered direct calls and reauthorization of one saved gap. No authority
//! is inferred from another recipient, an observed cost or a later success.
use super::*;
use crate::runtime::{Grant, GrantPolicy, GrantRun, Priority};

impl Progress {
    fn authorize(&mut self, grant: Grant, base: u64) -> Grant {
        let start = self.matched;
        if self.grants.is_empty() && start != 0 {
            self.inherited = Some(start);
        }
        if let Some(open) = self.grants.last_mut().filter(|r| r.start == start) {
            let previous = *open.grants.last().unwrap();
            if open
                .attempts
                .last()
                .is_some_and(|a| a.1 == "memory_exhausted")
                || grant.limit < previous.limit
                || grant.limit == previous.limit && grant.policy == previous.policy
            {
                return previous;
            }
            open.grants.push(grant);
            return grant;
        }
        let mut attempts = Vec::new();
        // Convert only a real unfinished input from a historical staircase.
        // Completed v1 ranges are immutable before the activation ordinal.
        if self.retries.last().is_some_and(|r| r.start == start) {
            attempts = self.retries.pop().unwrap().attempts;
        } else if let Some(result) = &self.base {
            if result.outcome == "fuel_exhausted" {
                attempts.push((base, result.outcome.clone()));
            }
        }
        self.grants.push(GrantRun {
            start,
            end: start + 1,
            grants: vec![grant],
            stepped: (!attempts.is_empty()).then_some(attempts.len()),
            attempts,
        });
        grant
    }

    fn record(&mut self, fuel: u64, status: &str) {
        let last = self.grants.last_mut().unwrap();
        if last.attempts.last().is_none_or(|(f, _)| *f != fuel) && status != "worker_failure" {
            last.attempts.push((fuel, status.to_owned()));
        }
        if !matches!(status, "value" | "invalid_operation") {
            return;
        }
        let len = self.grants.len();
        if len > 1 {
            let (earlier, last) = self.grants.split_at_mut(len - 1);
            let previous = earlier.last_mut().unwrap();
            let row = &last[0];
            if row.grants.len() == 1
                && previous.stepped.is_none()
                && row.stepped.is_none()
                && previous.grants == row.grants
                && previous.attempts == row.attempts
            {
                previous.end = row.end;
                self.grants.pop();
            }
        }
    }

    pub(super) fn validate_grants(&self, base: u64, allowance: usize) -> Result<(), String> {
        let mut start = self.inherited.unwrap_or(0);
        if self.inherited.is_some() && (start == 0 || self.grants.is_empty())
            || !self.grants.is_empty() && self.retries.last().is_some_and(|r| r.end > start)
        {
            return Err("invalid inherited grant prefix".into());
        }
        for run in &self.grants {
            if run.start != start
                || run.end > self.matched && run.start != self.matched
                || run.stepped.is_some() && start != self.inherited.unwrap_or(0)
            {
                return Err("incomplete grant coverage".into());
            }
            run.validate(
                base,
                self.extent(),
                allowance,
                (run.end <= self.matched).then_some("value"),
            )?;
            start = run.end;
        }
        if !self.grants.is_empty() && start < self.matched {
            return Err("missing grant receipt".into());
        }
        Ok(())
    }

    pub(super) fn extent(&self) -> Option<usize> {
        self.receipt.verified_end.then_some(self.receipt.count)
    }
}

impl Checks {
    /// Set once per service turn. Only a suspended gap can adopt v2 after v1.
    pub fn direct(
        &mut self,
        policy: GrantPolicy,
        priority: BTreeMap<String, Priority>,
        replay: Option<Vec<GrantRun>>,
    ) -> Result<(), String> {
        if !self.escalating {
            return Err("direct grant requires prefix verification".into());
        }
        for stream in self.requests.values().flatten() {
            let p = &stream.progress;
            let current = p.grants.last().and_then(|r| r.grants.last());
            if current.is_some_and(|g| {
                g.policy != policy && !(self.suspended && g.policy == GrantPolicy::V1)
            }) || current.is_none()
                && p.matched > 0
                && !self.suspended
                && policy == GrantPolicy::V2
            {
                return Err("incompatible verification grant activation".into());
            }
            if replay.is_none() && policy == GrantPolicy::V2 {
                let &(count, improves, _) = priority
                    .get(stream.entry())
                    .ok_or("missing grant support snapshot")?;
                if count == 0 && improves {
                    return Err("inconsistent grant support snapshot".into());
                }
            }
            let deepest = p.receipt.count - 1;
            Grant::new(
                self.owner.base_fuel(),
                policy,
                deepest,
                p.extent(),
                self.allowance,
                Some((0, false, 0)),
            )?;
        }
        if let Some(plan) = &replay {
            let mut streams = self.requests.values().flatten();
            let stream = streams.next().ok_or("missing replay recipient")?;
            if streams.next().is_some() || plan.is_empty() {
                return Err("incompatible grant replay".into());
            }
            let mut start = plan[0].start;
            let mut version = GrantPolicy::V1;
            for run in plan {
                if run.start != start
                    || run.end > stream.progress.receipt.count
                    || run.stepped.is_some() && start != plan[0].start
                {
                    return Err("incomplete grant replay".into());
                }
                for g in &run.grants {
                    if version == GrantPolicy::V2 && g.policy != version {
                        return Err("reversed grant replay".into());
                    }
                    version = g.policy;
                }
                start = run.end;
                run.validate(
                    self.owner.base_fuel(),
                    stream.progress.extent(),
                    self.allowance,
                    Some(
                        run.attempts
                            .last()
                            .ok_or("missing replay attempt")?
                            .1
                            .as_str(),
                    ),
                )?;
            }
            if version != policy {
                return Err("incompatible grant replay policy".into());
            }
        }
        self.policy = Some(policy);
        self.priority = priority;
        self.replay = replay;
        Ok(())
    }

    pub(super) fn begin_grant(&self, p: &Progress) -> Grant {
        Grant::new(
            self.owner.base_fuel(),
            self.policy.unwrap(),
            p.matched,
            p.extent(),
            self.allowance,
            self.priority.get(&p.receipt.entry).copied(),
        )
        .expect("validated grant envelope")
    }

    pub(super) fn ordered(
        &mut self,
        stream: &mut Stream,
        budget: usize,
        turn: Option<(Instant, Duration)>,
        delta: &mut Delta,
    ) -> Option<Execution> {
        let p = &mut stream.progress;
        let i = &stream.head.0;
        let plan = self.replay.as_ref().and_then(|runs| {
            runs.get(runs.partition_point(|r| r.end <= p.matched))
                .filter(|r| r.start <= p.matched)
        });
        if self.policy.is_none() || self.replay.is_some() && plan.is_none() {
            let level = tiers(if self.escalating { p.matched } else { 0 }, self.allowance);
            let (answer, calls) =
                self.owner
                    .demand_until(i, level, budget - delta.new_calls, turn, |fuel| {
                        *delta
                            .observations
                            .entry(format!("tier_{fuel}"))
                            .or_default() += 1
                    });
            delta.new_calls += calls;
            if level > 0 {
                let mut attempts = self.owner.attempts(i);
                attempts.retain(|(f, _)| Some(*f) != self.owner.base_fuel().checked_mul(128));
                // A sparse higher-budget sibling might already have a value.
                // Never import it as a step on the legacy staircase.
                let expected = attempts
                    .iter()
                    .enumerate()
                    .take(1 + level)
                    .take_while(|(n, (fuel, _))| {
                        self.owner.base_fuel().checked_mul(4_u64.pow(*n as u32)) == Some(*fuel)
                            && (*n == 0 || attempts[n - 1].1.outcome == "fuel_exhausted")
                    })
                    .count();
                attempts.truncate(expected);
                p.record_limits(&attempts);
            }
            return answer;
        }
        let base = self.owner.base_fuel();
        let mut grant = plan.map_or_else(|| self.begin_grant(p), |r| r.grants[0]);
        grant = p.authorize(grant, base);
        if let Some(plan) = plan {
            let row = p.grants.last_mut().unwrap();
            row.grants.clone_from(&plan.grants);
            row.stepped = plan.stepped;
        }
        loop {
            let limit = if let Some(plan) = plan {
                let n = p.grants.last().unwrap().attempts.len();
                plan.attempts.get(n)?.0
            } else {
                grant.limit
            };
            let attempt =
                self.owner
                    .at_limit(i, limit, delta.new_calls < budget, plan.is_none())?;
            delta.new_calls += usize::from(attempt.called);
            if attempt.called {
                *delta
                    .observations
                    .entry(format!("tier_{}", attempt.fuel))
                    .or_default() += 1;
                if attempt.fuel > base {
                    *delta.observations.entry("direct_calls".into()).or_default() += 1;
                }
            } else {
                *delta
                    .observations
                    .entry("verification_hits".into())
                    .or_default() += 1;
            }
            p.record(attempt.fuel, &attempt.answer.outcome);
            if plan.is_none() || attempt.answer.outcome != "fuel_exhausted" {
                return Some(attempt.answer);
            }
            if plan.is_some_and(|row| p.grants.last().unwrap().attempts.len() >= row.attempts.len())
            {
                return Some(attempt.answer);
            }
        }
    }
}
