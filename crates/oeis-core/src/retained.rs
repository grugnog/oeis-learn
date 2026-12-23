//! Only accepted edit parents retain their JSON representation. The
//! coordinator supplies the checkpoint encoder, so a save can stream rows
//! without rebuilding a Python graph or rounding any historical score.

use dashu_int::UBig;
use pyo3::{exceptions::PyValueError, prelude::*};
use std::{collections::VecDeque, sync::Arc};

const MAX_TIES: usize = 8;

#[derive(FromPyObject, PartialEq)]
#[pyo3(from_item_all)]
struct Binding {
    structure: String,
    assignment: Vec<String>,
}

struct Rank {
    exact: usize,
    num: UBig,
    den: UBig,
}

impl Rank {
    fn parse(score: &Bound<'_, PyAny>) -> PyResult<Self> {
        let [num, den]: [String; 2] = score.get_item("error_ratio")?.extract()?;
        let number = |s: &str| {
            UBig::from_str_radix(s, 16)
                .map_err(|_| PyValueError::new_err("invalid parent error ratio"))
        };
        let den = number(&den)?;
        if den == UBig::ZERO {
            return Err(PyValueError::new_err("invalid parent denominator"));
        }
        let num = number(&num)?;
        if num > den {
            return Err(PyValueError::new_err("invalid parent error ratio"));
        }
        Ok(Self {
            exact: score.get_item("exact")?.extract()?,
            num,
            den,
        })
    }

    fn beats(&self, incumbent: &Self) -> bool {
        self.exact > incumbent.exact
            || (self.exact == incumbent.exact
                && &self.num * &incumbent.den < &incumbent.num * &self.den)
    }
}

struct Candidate {
    key: Binding,
    rank: Rank,
    mask: Vec<bool>,
    json: String,
}

impl Candidate {
    fn encode(
        obj: &Bound<'_, PyAny>,
        rank: Rank,
        encoder: &Bound<'_, PyAny>,
    ) -> PyResult<Arc<Self>> {
        Ok(Arc::new(Self {
            key: obj.extract()?,
            rank,
            mask: obj.get_item("score")?.get_item("match_mask")?.extract()?,
            json: encoder.call1((obj,))?.extract()?,
        }))
    }
}

// Preserve insertion order independently of position and allow a tied
// candidate to alias the winner in an existing save.
#[pyclass(subclass)]
#[derive(Default)]
pub(crate) struct ParentPool {
    winner: Option<Arc<Candidate>>,
    positions: Vec<(usize, Arc<Candidate>)>,
    ties: VecDeque<Arc<Candidate>>,
    #[pyo3(get)]
    perfect: bool,
}

#[pymethods]
impl ParentPool {
    #[new]
    fn new() -> Self {
        Self::default()
    }

    fn restore(
        &mut self,
        candidates: Vec<Bound<'_, PyAny>>,
        positions: Vec<(usize, usize)>,
        ties: Vec<usize>,
        encoder: &Bound<'_, PyAny>,
    ) -> PyResult<()> {
        let values = candidates
            .iter()
            .map(|c| Candidate::encode(c, Rank::parse(&c.get_item("score")?)?, encoder))
            .collect::<PyResult<Vec<_>>>()?;
        let get = |i: usize| {
            values
                .get(i)
                .cloned()
                .ok_or_else(|| PyValueError::new_err("invalid parent reference"))
        };
        let winner = get(0)?;
        let length = winner.mask.len();
        let mut occupied = vec![false; length];
        let mut witnesses = Vec::with_capacity(positions.len());
        for (pos, index) in positions {
            let p = get(index)?;
            if pos >= length || occupied[pos] || p.mask.get(pos) != Some(&true) {
                return Err(PyValueError::new_err("incompatible parent witness"));
            }
            if p.rank.beats(&winner.rank) {
                return Err(PyValueError::new_err("incompatible parent rank"));
            }
            occupied[pos] = true;
            witnesses.push((pos, p));
        }
        if winner
            .mask
            .iter()
            .zip(occupied)
            .any(|(&m, seen)| m && !seen)
        {
            return Err(PyValueError::new_err("missing parent witness"));
        }
        let ties = ties
            .into_iter()
            .map(get)
            .collect::<PyResult<VecDeque<_>>>()?;
        if ties.len() > MAX_TIES || ties.iter().any(|p| p.rank.exact != length) {
            return Err(PyValueError::new_err("incompatible tied parent"));
        }
        // A saved perfect winner may still have a weaker position witness.
        let perfect = values
            .iter()
            .all(|p| p.rank.exact == length && p.rank.num == UBig::ZERO);
        *self = Self {
            winner: Some(winner),
            positions: witnesses,
            ties,
            perfect,
        };
        Ok(())
    }

    fn update(
        &mut self,
        obj: &Bound<'_, PyAny>,
        previous_best: usize,
        encoder: &Bound<'_, PyAny>,
    ) -> PyResult<Option<&'static str>> {
        let score = obj.get_item("score")?;
        let mask = score.get_item("match_mask")?;
        let length = mask.len()?;
        if self.perfect {
            if score.get_item("exact")?.extract::<usize>()? == length {
                let key: Binding = obj.extract()?;
                if !self.winner.iter().chain(&self.ties).any(|p| p.key == key) {
                    let p = Candidate::encode(obj, Rank::parse(&score)?, encoder)?;
                    if self.ties.len() == MAX_TIES {
                        self.ties.pop_front();
                    }
                    self.ties.push_back(p);
                }
            }
            return Ok(None);
        }

        let rank = Rank::parse(&score)?;
        let partial = rank.exact > 0 && rank.exact < length;
        let mut milestone = (partial
            && rank.exact > previous_best
            && self
                .winner
                .as_ref()
                .is_none_or(|p| rank.exact > p.rank.exact))
        .then_some("best_exact");
        let win = self.winner.as_ref().is_none_or(|p| rank.beats(&p.rank));
        let mask: Vec<bool> = mask.extract()?;
        let mut changes = Vec::new();
        for (pos, matched) in mask.into_iter().enumerate() {
            if !matched {
                continue;
            }
            match self.positions.iter().position(|(i, _)| *i == pos) {
                Some(slot) if rank.beats(&self.positions[slot].1.rank) => {
                    changes.push((pos, Some(slot)))
                }
                Some(_) => (),
                None => {
                    changes.push((pos, None));
                    if partial {
                        milestone.get_or_insert("new_position");
                    }
                }
            }
        }
        let perfect = rank.exact == length && rank.num == UBig::ZERO;
        if win || !changes.is_empty() {
            let p = Candidate::encode(obj, rank, encoder)?;
            if win {
                self.winner = Some(p.clone());
            }
            for (pos, slot) in changes {
                if let Some(i) = slot {
                    self.positions[i].1 = p.clone()
                } else {
                    self.positions.push((pos, p.clone()))
                }
            }
        }
        self.perfect = perfect;
        Ok(milestone)
    }

    #[getter]
    fn visible(&self) -> usize {
        self.winner.as_ref().map_or(0, |p| p.mask.len())
    }

    /// The RNG stays with the coordinator. Return only records eligible
    /// for editing, in winner, tie and first-unmatched-position order.
    fn choice_records(&self) -> Vec<&str> {
        let Some(winner) = &self.winner else {
            return Vec::new();
        };
        let mut choices = vec![winner.json.as_str()];
        choices.extend(self.ties.iter().map(|p| p.json.as_str()));
        let mut seen = vec![&winner.key];
        for (i, matched) in winner.mask.iter().enumerate() {
            if *matched {
                continue;
            }
            let Some((_, p)) = self.positions.iter().find(|(pos, _)| *pos == i) else {
                continue;
            };
            if !seen.contains(&&p.key) {
                choices.push(p.json.as_str());
                seen.push(&p.key);
            }
        }
        choices
    }

    /// Ordered visible-parents/v1 row. Do not collapse distinct but equal
    /// records: equality of bindings is only for choices.
    fn row(&self, entry: &str) -> PyResult<String> {
        let Some(winner) = &self.winner else {
            return Err(PyValueError::new_err("missing parent winner"));
        };
        let mut candidates = vec![winner.clone()];
        let mut slot = |p| {
            if let Some(i) = candidates.iter().position(|v| Arc::ptr_eq(v, p)) {
                i
            } else {
                candidates.push(p.clone());
                candidates.len() - 1
            }
        };
        let positions: Vec<_> = self.positions.iter().map(|(i, p)| (*i, slot(p))).collect();
        let ties: Vec<_> = self.ties.iter().map(slot).collect();
        let payload = candidates
            .iter()
            .map(|p| p.json.as_str())
            .collect::<Vec<_>>()
            .join(",");
        // String, usize and pairs of usize have infallible JSON encodings.
        Ok(format!(
            "[{},[{}],{},{}]",
            serde_json::to_string(entry).unwrap(),
            payload,
            serde_json::to_string(&positions).unwrap(),
            serde_json::to_string(&ties).unwrap()
        ))
    }
}
