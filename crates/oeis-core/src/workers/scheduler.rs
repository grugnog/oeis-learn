use std::collections::{HashMap, VecDeque};

pub type Batch = (usize, String, Vec<u64>);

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

    pub fn requeue(&mut self, stage: &str, items: Vec<u64>) {
        let q = self.queues.entry(stage.to_owned()).or_default();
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

    pub fn pop(&mut self, stage: &str, left: bool) -> Option<u64> {
        let queue = self.queues.get_mut(stage)?;
        if left {
            queue.pop_front()
        } else {
            queue.pop_back()
        }
    }
    pub fn depth(&self, stage: &str) -> usize {
        self.queues.get(stage).map_or(0, VecDeque::len)
    }

    pub fn dispatch(&mut self, lanes: &[String], busy: &[bool], fast_only: bool) -> Vec<Batch> {
        let mut free = HashMap::new();
        for (lane, used) in lanes.iter().zip(busy) {
            if !used {
                *free.entry(lane).or_insert(0usize) += 1;
            }
        }
        let mut assigned = Vec::new();
        for (slot, (lane, used)) in lanes.iter().zip(busy).enumerate() {
            if *used || fast_only && lane != "fast" {
                continue;
            }
            let order: &[&str] = match lane.as_str() {
                "solver" => &["stateful", "solver"],
                "check" if self.ordinary >= 8 => &["cross_admit", "admit", "visible"],
                "check" => &["admit", "visible", "cross_admit"],
                _ => &["fast"],
            };
            let Some(&stage) = order.iter().find(|s| self.depth(s) > 0) else {
                continue;
            };
            let shared = free.get_mut(lane).unwrap();
            let mut n = self.depth(stage).div_ceil(*shared).min(8);
            *shared -= 1;
            if stage == "cross_admit" {
                if self.depth("visible") + self.depth("admit") > 0 {
                    n = 1;
                }
                self.ordinary = 0;
            } else if lane == "check" {
                if self.depth("cross_admit") > 0 {
                    n = n.min(8 - self.ordinary);
                }
                self.ordinary = (self.ordinary + n).min(8);
            }
            let items = self.queues.get_mut(stage).unwrap().drain(..n).collect();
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
    pub fn select(&mut self, fast: bool) -> Vec<Batch> {
        let lanes = self
            .slots
            .iter()
            .map(|s| s.as_ref().map_or(String::new(), |s| s.lane.clone()))
            .collect::<Vec<_>>();
        let busy = self
            .slots
            .iter()
            .map(|s| s.as_ref().is_none_or(|s| !s.active.is_empty()))
            .collect::<Vec<_>>();
        let saved = self.ordinary;
        let batches = self.dispatch(&lanes, &busy, fast);
        // Commit one slot at a time so callbacks see the correct fairness
        // and queue prefix. Failed sends leave later choices untouched.
        for (_, stage, handles) in batches.iter().rev() {
            self.requeue(stage, handles.clone())
        }
        self.ordinary = saved;
        batches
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
    pub fn take(&mut self, i: usize, id: u64, n: usize) -> Option<Vec<u64>> {
        if n > self.active(i, id)?.len() {
            return None;
        }
        Some(self.slots[i].as_mut()?.active.drain(..n).collect())
    }
    pub fn retire(&mut self, i: usize, id: u64) -> Option<()> {
        self.active(i, id)?;
        let seat = self.slots[i].take()?;
        self.requeue(&seat.stage, seat.active.into());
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
