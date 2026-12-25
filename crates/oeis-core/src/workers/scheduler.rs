use std::collections::{HashMap, VecDeque};

mod obligation;
pub use obligation::{Obligation, Spans};

const QUEUES: [&str; 5] = ["fresh", "group", "check", "rare", "maintenance"];

/// Reserve one turn per class and one for the oldest waiting head. The
/// publisher falls back to that head whenever a reserved class is empty.
/// Save the turn with the claim so restart cannot bias service to fresh work.
pub fn reserved_queue(turn: u64) -> Option<&'static str> {
    QUEUES
        .get((turn % (QUEUES.len() as u64 + 1)) as usize)
        .copied()
}

pub type Batch = (usize, String, Vec<u64>);

fn stage_index(stage: &str) -> usize {
    match stage {
        "fast" => 0,
        "solver" => 1,
        "stateful" => 2,
        "admit" => 3,
        "cross_admit" => 4,
        "visible" => 5,
        "evaluation" => 6,
        _ => unreachable!("internal scheduler stage"),
    }
}

#[derive(Default)]
pub struct Scheduler {
    queues: HashMap<String, VecDeque<u64>>,
    pub ordinary: usize,
    slots: Vec<Option<Seat>>,
}

impl Scheduler {
    pub fn submit(&mut self, stage: &str, item: u64) {
        self.queues
            .entry(stage.to_owned())
            .or_default()
            .push_back(item);
    }

    fn requeue(&mut self, stage: String, items: VecDeque<u64>) {
        if items.is_empty() {
            return;
        }
        let q = self.queues.entry(stage).or_default();
        for item in items.into_iter().rev() {
            q.push_front(item);
        }
    }

    pub fn snapshot(&self, stage: &str) -> Vec<u64> {
        self.queues
            .get(stage)
            .into_iter()
            .flatten()
            .copied()
            .collect()
    }

    pub fn depth(&self, stage: &str) -> usize {
        self.queues.get(stage).map_or(0, VecDeque::len)
    }

    fn priorities(lane: &str, ordinary: usize) -> &'static [&'static str] {
        match lane {
            "solver" => &["stateful", "solver"],
            "check" if ordinary >= 8 => &["cross_admit", "admit", "evaluation", "visible"],
            "check" => &["admit", "evaluation", "visible", "cross_admit"],
            _ => &["fast"],
        }
    }

    // The handoff profiler observes the same order as dispatch.
    pub fn next_stage(&self, lane: &str) -> Option<&'static str> {
        Self::priorities(lane, self.ordinary)
            .iter()
            .copied()
            .find(|stage| self.depth(stage) > 0)
    }

    // Preview queue slices. Commit once per assignment so callbacks see
    // exactly the prefix that actually reached dispatch.
    pub fn select(&self, lane: Option<&str>) -> Vec<Batch> {
        let mut ordinary = self.ordinary;
        let mut used_counts = [0usize; 7];
        let lane_index = |lane: &str| match lane {
            "solver" => 1,
            "check" => 2,
            _ => 0,
        };
        let mut free = [0usize; 3];
        let idle = self.slots.iter().enumerate().filter_map(|(slot, seat)| {
            let seat = seat.as_ref()?;
            (seat.active.is_empty() && lane.is_none_or(|lane| seat.lane == lane))
                .then_some((slot, seat.lane.as_str()))
        });
        for (_, lane) in idle.clone() {
            free[lane_index(lane)] += 1;
        }
        let mut assigned = Vec::new();
        for (slot, lane) in idle {
            let depth = |s: &str| self.depth(s) - used_counts[stage_index(s)];
            let order = Self::priorities(lane, ordinary);
            let Some(&stage) = order.iter().find(|s| depth(s) > 0) else {
                continue;
            };
            let shared = &mut free[lane_index(lane)];
            let mut n = depth(stage).div_ceil(*shared).min(8);
            *shared -= 1;
            if stage == "cross_admit" {
                if depth("visible") + depth("admit") + depth("evaluation") > 0 {
                    n = 1;
                }
                ordinary = 0;
            } else if lane == "check" {
                if depth("cross_admit") > 0 {
                    n = n.min(8 - ordinary);
                }
                ordinary = (ordinary + n).min(8);
            }
            let offset = &mut used_counts[stage_index(stage)];
            let items = self.queues[stage]
                .range(*offset..*offset + n)
                .copied()
                .collect();
            *offset += n;
            assigned.push((slot, stage.to_owned(), items));
        }
        assigned
    }
}

// The owner holds opaque job payloads. These are the only authoritative
// assignments, including uncollected replies and interrupted batch tails.
struct Seat {
    incarnation: u64,
    lane: String,
    stage: String,
    active: VecDeque<u64>,
    previous: usize,
}

impl Scheduler {
    pub fn open(&mut self, id: u64, lane: String) -> usize {
        let seat = Some(Seat {
            incarnation: id,
            lane,
            stage: String::new(),
            active: VecDeque::new(),
            previous: 0,
        });
        let i = self
            .slots
            .iter()
            .position(Option::is_none)
            .unwrap_or(self.slots.len());
        if i == self.slots.len() {
            self.slots.push(seat)
        } else {
            self.slots[i] = seat
        }
        i
    }
    pub fn unsent(&mut self, i: usize, id: u64) -> Option<()> {
        let seat = self.slots.get_mut(i)?.as_mut()?;
        if seat.incarnation != id || seat.active.is_empty() {
            return None;
        }
        self.ordinary = seat.previous;
        let keys = std::mem::take(&mut seat.active);
        let stage = std::mem::take(&mut seat.stage);
        self.requeue(stage, keys);
        Some(())
    }
    pub fn assign(&mut self, i: usize, id: u64, stage: String, keys: Vec<u64>) -> Option<()> {
        let seat = self.slots.get_mut(i)?.as_mut()?;
        let queue = self.queues.get_mut(&stage)?;
        if seat.incarnation != id
            || !seat.active.is_empty()
            || keys.is_empty()
            || !queue.iter().take(keys.len()).eq(keys.iter())
        {
            return None;
        }
        seat.previous = self.ordinary;
        seat.active = queue.drain(..keys.len()).collect();
        if stage == "cross_admit" {
            self.ordinary = 0
        } else if seat.lane == "check" {
            self.ordinary = (self.ordinary + keys.len()).min(8)
        }
        seat.stage = stage;
        Some(())
    }
    pub fn active(&self, i: usize, id: u64) -> Option<&VecDeque<u64>> {
        let seat = self.slots.get(i)?.as_ref()?;
        (seat.incarnation == id).then_some(&seat.active)
    }
    pub fn complete(&mut self, i: usize, id: u64) -> Option<u64> {
        let seat = self.slots.get_mut(i)?.as_mut()?;
        if seat.incarnation != id {
            return None;
        }
        seat.active.pop_front()
    }
    pub fn retire(&mut self, i: usize, id: u64) -> Option<()> {
        self.active(i, id)?;
        let seat = self.slots[i].take()?;
        self.requeue(seat.stage, seat.active);
        Some(())
    }
    pub fn pending(&self, stages: Vec<String>) -> Vec<(String, u64)> {
        let mut out = Vec::new();
        for s in self.slots.iter().flatten() {
            if stages.contains(&s.stage) {
                out.extend(s.active.iter().map(|k| (s.stage.clone(), *k)))
            }
        }
        for stage in stages {
            out.extend(
                self.snapshot(&stage)
                    .into_iter()
                    .map(|k| (stage.clone(), k)),
            );
        }
        out
    }
    pub fn order(&self) -> Vec<(usize, u64)> {
        self.slots
            .iter()
            .enumerate()
            .filter_map(|(i, s)| s.as_ref().map(|s| (i, s.incarnation)))
            .collect()
    }
}
