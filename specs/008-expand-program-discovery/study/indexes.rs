//! Standalone controls on precomputed exact u32 equality keys. Zero is absent.
//! All original positions have a definitive answer on these panels.
use std::{
    cmp::Reverse,
    collections::{BTreeMap, BinaryHeap},
    env, fs,
    time::Instant,
};

type Row = Vec<(usize, u32)>;
type Answer = (Vec<u32>, usize);

fn words(file: &str) -> Vec<u32> {
    let bytes = fs::read(file).unwrap();
    assert_eq!(bytes.len() % 4, 0);
    bytes
        .chunks_exact(4)
        .map(|b| u32::from_le_bytes(b.try_into().unwrap()))
        .collect()
}

struct Query {
    values: Vec<u32>,
    known: Vec<bool>,
}

struct Lookup<'a> {
    q: &'a Query,
    seen: Vec<bool>,
    extra: usize,
}

impl Lookup<'_> {
    fn get(&mut self, i: usize) -> u32 {
        if !self.seen[i] {
            self.extra += 1;
            self.seen[i] = true;
        }
        self.q.values[i]
    }

    fn check(&mut self, row: &Row) -> bool {
        row.iter()
            .all(|&(i, v)| !self.seen[i] || self.q.values[i] == v)
            && row.iter().all(|&(i, v)| self.get(i) == v)
    }
}

struct Group {
    columns: Vec<(usize, Vec<u32>)>,
    ids: Vec<u32>,
}

fn ranges(rows: &[Row], order: &[usize]) -> Vec<Group> {
    let mut rank = vec![0; order.len()];
    for (r, &i) in order.iter().enumerate() {
        rank[i] = r;
    }
    let mut layouts = BTreeMap::<Vec<usize>, Vec<u32>>::new();
    for (id, row) in rows.iter().enumerate() {
        layouts
            .entry(row.iter().map(|e| e.0).collect())
            .or_default()
            .push(id as u32);
    }
    layouts
        .into_iter()
        .map(|(layout, mut ids)| {
            let mut fields = (0..layout.len()).collect::<Vec<_>>();
            fields.sort_by_key(|&j| rank[layout[j]]);
            let key = |id: u32| fields.iter().map(move |&j| rows[id as usize][j].1);
            ids.sort_unstable_by(|&a, &b| key(a).cmp(key(b)));
            let columns = fields
                .iter()
                .map(|&j| {
                    (
                        layout[j],
                        ids.iter().map(|&id| rows[id as usize][j].1).collect(),
                    )
                })
                .collect();
            Group { columns, ids }
        })
        .collect()
}

fn sorted(groups: &[Group], rows: &[Row], probe: &mut Lookup, s: &Strategy) -> Vec<u32> {
    let mut matches = vec![];
    'layout: for group in groups {
        let mut span = 0..group.ids.len();
        for (i, col) in &group.columns {
            let target = probe.get(*i);
            // A constant subrange is a single path through the prefix
            // tree. Compare its label directly until the next branch.
            if s.compressed && col[span.start] == col[span.end - 1] {
                if col[span.start] != target {
                    continue 'layout;
                }
                continue;
            }
            let start = span.start + col[span.clone()].partition_point(|&v| v < target);
            if start == span.end || col[start] != target {
                continue 'layout;
            }
            span = start..start + col[start..span.end].partition_point(|&v| v == target);
            if span.len() <= s.direct {
                matches.extend(
                    group.ids[span]
                        .iter()
                        .copied()
                        .filter(|&id| probe.check(&rows[id as usize])),
                );
                continue 'layout;
            }
        }
        matches.extend_from_slice(&group.ids[span]);
    }
    matches.sort_unstable();
    matches
}

// Roaring's two container types per high-16 key. Sparse arrays use at most
// 4096 low-16 values, after which an 8 KiB bitmap takes no more space.
// No library convenience operations, run containers or serialization.
enum Container {
    Array(Box<[u16]>),
    Bitmap(Box<[u64]>),
}

enum Posting {
    Inline(u32),
    Short(Box<[u32]>),
    Dense(Box<[u64]>),
    Roaring(Vec<(usize, Container)>),
}

fn bits(ids: &[u32], base: usize, n: usize) -> Box<[u64]> {
    let mut words = vec![0; n.div_ceil(64)];
    for &id in ids {
        let x = id as usize - base;
        words[x / 64] |= 1 << (x % 64);
    }
    words.into_boxed_slice()
}

impl Posting {
    fn build(ids: &[u32], n: usize, roaring: bool) -> Self {
        if let [id] = ids {
            return Self::Inline(*id);
        }
        if roaring && ids.len() >= 64 {
            let blocks = ids
                .chunk_by(|a, b| a >> 16 == b >> 16)
                .map(|chunk| {
                    let base = (chunk[0] as usize >> 16) << 16;
                    let data = if chunk.len() <= 4096 {
                        Container::Array(chunk.iter().map(|&id| id as u16).collect())
                    } else {
                        Container::Bitmap(bits(chunk, base, 65536))
                    };
                    (base / 64, data)
                })
                .collect();
            Self::Roaring(blocks)
        } else if ids.len() * 32 > n {
            Self::Dense(bits(ids, 0, n))
        } else {
            Self::Short(ids.into())
        }
    }

    // Visit disjoint word masks, allowing an early return on intersection.
    fn visit(&self, mut f: impl FnMut(usize, u64) -> bool) -> bool {
        let one = |x: usize| (x / 64, 1u64 << (x % 64));
        match self {
            Self::Inline(id) => {
                let (i, m) = one(*id as usize);
                f(i, m)
            }
            Self::Short(ids) => ids.iter().any(|&id| {
                let (i, m) = one(id as usize);
                f(i, m)
            }),
            Self::Dense(v) => v.iter().enumerate().any(|(i, &m)| m != 0 && f(i, m)),
            Self::Roaring(blocks) => blocks.iter().any(|(base, data)| match data {
                Container::Array(ids) => ids.iter().any(|&id| {
                    let (i, m) = one(id as usize);
                    f(base + i, m)
                }),
                Container::Bitmap(v) => {
                    v.iter().enumerate().any(|(i, &m)| m != 0 && f(base + i, m))
                }
            }),
        }
    }
}

struct Column {
    required: Posting,
    count: usize,
    keys: Vec<u32>,
    equal: Vec<Posting>,
}

fn inverted(rows: &[Row], width: usize, roaring: bool) -> Vec<Column> {
    let mut columns = vec![Vec::new(); width];
    for (id, row) in rows.iter().enumerate() {
        for &(pos, v) in row {
            columns[pos].push((v, id as u32));
        }
    }
    columns
        .into_iter()
        .map(|mut list| {
            let mut ids: Vec<_> = list.iter().map(|&(_, id)| id).collect();
            let required = Posting::build(&ids, rows.len(), roaring);
            list.sort_unstable(); // includes row ID, even within a single value
            let mut keys = vec![];
            let mut equal = vec![];
            for chunk in list.chunk_by(|a, b| a.0 == b.0) {
                keys.push(chunk[0].0);
                ids.clear();
                ids.extend(chunk.iter().map(|&(_, id)| id));
                equal.push(Posting::build(&ids, rows.len(), roaring));
            }
            Column {
                required,
                count: list.len(),
                keys,
                equal,
            }
        })
        .collect()
}

struct Live {
    bits: Vec<u64>,
    n: usize,
    keep: Vec<(usize, u64)>,
}

impl Live {
    fn filter(&mut self, i: usize, col: &Column, probe: &mut Lookup) {
        if !col.required.visit(|w, m| self.bits[w] & m != 0) {
            return;
        }
        // Keep precisely (live & equal), then remove all rows requiring this
        // position. Never resurrect a row eliminated by an earlier position.
        if let Ok(j) = col.keys.binary_search(&probe.get(i)) {
            col.equal[j].visit(|w, m| {
                let keep = self.bits[w] & m;
                if keep != 0 {
                    self.keep.push((w, keep));
                }
                false
            });
        }
        col.required.visit(|w, m| {
            self.n -= (self.bits[w] & m).count_ones() as usize;
            self.bits[w] &= !m;
            false
        });
        for (w, m) in self.keep.drain(..) {
            self.bits[w] |= m;
            self.n += m.count_ones() as usize;
        }
    }
}

struct Strategy {
    order: Vec<usize>,
    costs: Vec<usize>,
    known_first: bool,
    adaptive: bool,
    direct: usize,
    compressed: bool,
}

fn postings(columns: &[Column], rows: &[Row], probe: &mut Lookup, s: &Strategy) -> Vec<u32> {
    let mut live = Live {
        bits: vec![u64::MAX; rows.len().div_ceil(64)],
        n: rows.len(),
        keep: vec![],
    };
    if rows.len() % 64 != 0 {
        *live.bits.last_mut().unwrap() = (1 << (rows.len() % 64)) - 1;
    }
    if s.known_first {
        for &i in &s.order {
            if probe.q.known[i] {
                live.filter(i, &columns[i], probe);
            }
        }
    }
    if s.adaptive {
        // Lazy greedy: live support can only shrink. Recheck the previous
        // upper bound until one exact support per proxy cost beats every bound.
        let score = |n: usize, i: usize| (n as u64 * 1_000_000 / s.costs[i] as u64, Reverse(i));
        let mut heap: BinaryHeap<_> = s
            .order
            .iter()
            .filter(|&&i| !probe.seen[i])
            .map(|&i| score(columns[i].count, i))
            .collect();
        while let Some((_, Reverse(i))) = heap.pop() {
            if live.n <= s.direct {
                break;
            }
            let mut n = 0;
            columns[i].required.visit(|w, m| {
                n += (live.bits[w] & m).count_ones() as usize;
                false
            });
            if n == 0 {
                continue;
            }
            if heap.peek().is_some_and(|&best| best > score(n, i)) {
                heap.push(score(n, i));
            } else {
                live.filter(i, &columns[i], probe);
            }
        }
    } else {
        for &i in &s.order {
            if live.n <= s.direct {
                break;
            }
            if !s.known_first || !probe.q.known[i] {
                live.filter(i, &columns[i], probe);
            }
        }
    }
    let mut out = vec![];
    for (w, mut word) in live.bits.into_iter().enumerate() {
        while word != 0 {
            let id = w * 64 + word.trailing_zeros() as usize;
            if live.n > s.direct || probe.check(&rows[id]) {
                out.push(id as u32);
            }
            word &= word - 1;
        }
    }
    out
}

enum Index {
    Range(Vec<Group>),
    Inverted(Vec<Column>),
}

impl Index {
    fn lookup(&self, rows: &[Row], q: &Query, s: &Strategy) -> Answer {
        let mut probe = Lookup {
            q,
            seen: q.known.clone(),
            extra: 0,
        };
        let hits = match self {
            Self::Range(g) => sorted(g, rows, &mut probe, s),
            Self::Inverted(c) => postings(c, rows, &mut probe, s),
        };
        (hits, probe.extra)
    }
}

fn cpu_ns() -> u64 {
    // Linux x86_64 clock_gettime(CLOCK_PROCESS_CPUTIME_ID), all reader threads.
    unsafe extern "C" {
        fn clock_gettime(id: i32, timespec: *mut [i64; 2]) -> i32;
    }
    let mut ts = [0, 0];
    // SAFETY: on the stated target timespec contains two signed 64-bit fields.
    assert_eq!(unsafe { clock_gettime(2, &mut ts) }, 0);
    (ts[0] * 1_000_000_000 + ts[1]) as u64
}

fn measure<T>(timed: bool, f: impl FnOnce() -> T) -> (T, [u64; 2]) {
    if !timed {
        return (f(), [0; 2]);
    }
    let cpu = cpu_ns();
    let wall = Instant::now();
    let result = f();
    (result, [wall.elapsed().as_nanos() as u64, cpu_ns() - cpu])
}

fn main() {
    let args: Vec<_> = env::args().collect();
    let mode = args[1].as_str();
    let timed = args[2] == "time";
    let seed: usize = args[3].parse().unwrap();
    let costs: Vec<_> = words("cost").into_iter().map(|v| v as usize).collect();
    let mut order: Vec<_> = words(match mode {
        "asc" | "desc" => "ascending",
        "greedy" => "order",
        "current" => "current",
        _ => "eporder",
    })
    .into_iter()
    .map(|p| p as usize)
    .collect();
    if mode == "desc" {
        order.reverse();
    }
    let mut check = order.clone();
    check.sort_unstable();
    assert!(check.into_iter().eq(0..costs.len()));
    let mut raw = words("grid").into_iter();
    let mut rows = vec![];
    while let Some(n) = raw.next() {
        assert!((1..=20).contains(&n));
        let row: Row = (0..n)
            .map(|_| (raw.next().unwrap() as usize, raw.next().unwrap()))
            .collect();
        assert!(row.iter().all(|&(i, v)| i < order.len() && v != 0));
        rows.push(row);
    }
    let mut queries = vec![];
    for file in ["controls", "real"] {
        let mut input = words(file).into_iter();
        while let Some(n) = input.next() {
            let mut known = vec![false; order.len()];
            for _ in 0..n {
                known[input.next().unwrap() as usize] = true;
            }
            let values = input.by_ref().take(order.len()).collect::<Vec<_>>();
            assert_eq!(values.len(), order.len());
            queries.push(Query { values, known });
        }
    }
    let offset = seed % queries.len();
    queries.rotate_left(offset);
    let (idx, build) = measure(timed, || match mode {
        "dense" | "roaring" => Index::Inverted(inverted(&rows, order.len(), mode == "roaring")),
        _ => Index::Range(ranges(&rows, &order)),
    });
    for name in &args[4..] {
        let direct = name
            .strip_prefix("direct")
            .map_or(0, |s| s.parse().unwrap());
        let strategy = Strategy {
            order: order.clone(),
            costs: costs.clone(),
            known_first: matches!(name.as_str(), "known" | "adaptive"),
            adaptive: name == "adaptive",
            direct,
            compressed: name == "compressed",
        };
        let run = |qq: &[Query]| {
            qq.iter()
                .map(|q| idx.lookup(&rows, q, &strategy))
                .collect::<Vec<_>>()
        };
        let (answers, cold) = measure(timed, || run(&queries));
        let (mut warm, mut shared) = ([0; 2], [0; 2]);
        if timed {
            warm = measure(true, || {
                for _ in 0..4 {
                    assert_eq!(run(&queries), answers);
                }
            })
            .1;
            shared = measure(true, || {
                std::thread::scope(|scope| {
                    let (a, b) = queries.split_at(queries.len() / 2);
                    let left = scope.spawn(|| run(a));
                    let right = run(b);
                    assert_eq!(left.join().unwrap(), answers[..a.len()]);
                    assert_eq!(right, answers[a.len()..]);
                })
            })
            .1;
        }
        let (mut hits, mut calls): (Vec<_>, Vec<_>) = answers.into_iter().unzip();
        hits.rotate_right(offset);
        calls.rotate_right(offset);
        let status = fs::read_to_string("/proc/self/status").unwrap();
        let peak: usize = status
            .lines()
            .find(|s| s.starts_with("VmHWM:"))
            .unwrap()
            .split_whitespace()
            .nth(1)
            .unwrap()
            .parse()
            .unwrap();
        println!(
            r#"{{"engine":"{mode}-{name}","build":{build:?},"cold":{cold:?},"warm4":{warm:?},"two_readers":{shared:?},"peak_kib":{peak},"hits":{hits:?},"calls":{calls:?}}}"#
        );
    }
}
