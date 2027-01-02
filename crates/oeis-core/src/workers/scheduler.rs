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

// Only the ledger selects which evaluation obligations run. The worker
// queues distribute those leases and the two fitting stages across seats.
const STAGES: [&str; 3] = ["fast", "solver", "evaluation"];

fn lane_index(lane: &str) -> Option<usize> {
    match lane {
        "fast" => Some(0),
        "solver" => Some(1),
        "check" => Some(2),
        _ => None,
    }
}

#[derive(Default)]
pub struct Scheduler {
    queues: HashMap<String, VecDeque<u64>>,
    slots: Vec<Option<Seat>>,
}

impl Scheduler {
    pub fn submit(&mut self, stage: &str, item: u64) -> bool {
        if !STAGES.contains(&stage) {
            return false;
        }
        self.queues
            .entry(stage.to_owned())
            .or_default()
            .push_back(item);
        true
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

    pub fn next_stage(&self, lane: &str) -> Option<&'static str> {
        let stage = STAGES[lane_index(lane)?];
        (self.depth(stage) > 0).then_some(stage)
    }

    // Preview queue slices. Commit once per assignment so callbacks see
    // exactly the prefix that actually reached dispatch.
    pub fn select(&self, lane: Option<&str>) -> Vec<Batch> {
        let mut used_counts = [0usize; 3];
        let mut free = [0usize; 3];
        let idle = self.slots.iter().enumerate().filter_map(|(slot, seat)| {
            let seat = seat.as_ref()?;
            (seat.active.is_empty() && lane.is_none_or(|lane| seat.lane == lane))
                .then_some((slot, lane_index(&seat.lane)?))
        });
        for (_, lane) in idle.clone() {
            free[lane] += 1;
        }
        let mut assigned = Vec::new();
        for (slot, lane) in idle {
            let stage = STAGES[lane];
            let offset = &mut used_counts[lane];
            let remaining = self.depth(stage) - *offset;
            if remaining == 0 {
                continue;
            }
            let n = remaining.div_ceil(free[lane]).min(8);
            free[lane] -= 1;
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
}

impl Scheduler {
    pub fn open(&mut self, id: u64, lane: String) -> usize {
        let seat = Some(Seat {
            incarnation: id,
            lane,
            stage: String::new(),
            active: VecDeque::new(),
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
    /// The owner first drains transport replies. Gate the acknowledgement
    /// on the slot incarnation, old lane, remaining pool and queued work in
    /// one operation, including previews that raced the move.
    pub fn reassign(&mut self, i: usize, id: u64, source: &str, destination: &str) -> bool {
        if !matches!(
            (source, destination),
            ("solver", "check") | ("check", "solver")
        ) || self.next_stage(source).is_some()
            || self
                .slots
                .iter()
                .flatten()
                .filter(|s| s.lane == source)
                .count()
                <= 1
        {
            return false;
        }
        let Some(Some(seat)) = self.slots.get_mut(i) else {
            return false;
        };
        if id != seat.incarnation || seat.lane != source || !seat.active.is_empty() {
            return false;
        }
        seat.stage.clear();
        seat.lane = destination.into();
        true
    }
    pub fn unsent(&mut self, i: usize, id: u64) -> Option<()> {
        let seat = self.slots.get_mut(i)?.as_mut()?;
        if seat.incarnation != id || seat.active.is_empty() {
            return None;
        }
        let keys = std::mem::take(&mut seat.active);
        let stage = std::mem::take(&mut seat.stage);
        self.requeue(stage, keys);
        Some(())
    }
    pub fn assign(&mut self, i: usize, id: u64, stage: String, keys: Vec<u64>) -> Option<()> {
        let seat = self.slots.get_mut(i)?.as_mut()?;
        let queue = self.queues.get_mut(&stage)?;
        if seat.incarnation != id
            || stage != STAGES[lane_index(&seat.lane)?]
            || !seat.active.is_empty()
            || !(1..=8).contains(&keys.len())
            || !queue.iter().take(keys.len()).eq(keys.iter())
        {
            return None;
        }
        seat.active = queue.drain(..keys.len()).collect();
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
