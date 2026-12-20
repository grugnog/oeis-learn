use std::collections::{HashMap, VecDeque};

pub type Batch = (usize, String, Vec<u64>);

#[derive(Default)]
pub struct Scheduler {
    queues: HashMap<String, VecDeque<u64>>,
    pub ordinary: usize,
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
