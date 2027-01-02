//! One process-independent poll loop. No Python callbacks or owner-held locks.
use super::{
    process::Process,
    transport::{frame, Decoder, MAX},
};
use crate::discovery::{
    session::{Prepare, Prepared},
    workers::Issued,
};
use rustix::{
    event::{poll, PollFd, PollFlags},
    time::{clock_gettime, ClockId, Timespec},
};
use std::{
    collections::{BTreeMap, VecDeque},
    io::{self, Read, Write},
    os::unix::net::UnixStream,
    sync::mpsc::{self, Receiver, Sender},
    thread::{self, JoinHandle},
};

/// Keep the normal dispatch and source-reading window plus a finite
/// allowance for a single non-preemptible input, independent of turn size.
/// The lease stores 2^extra. Never shorten an inherited manual authority.
#[cfg_attr(feature = "pyo3", pyo3::pyfunction)]
pub fn evaluation_watchdog_ns(transport_ns: u64, allowance: u64) -> Option<u64> {
    use crate::runtime::{Grant, GrantPolicy, Rules};

    if !allowance.is_power_of_two() || allowance > 8 || transport_ns == 0 {
        return None;
    }
    let envelope = Grant::new(
        Rules::default().fuel,
        GrantPolicy::V2,
        10_000,
        None,
        allowance.trailing_zeros() as usize,
        None,
    )
    .ok()?;
    // One second per 256M units. Round up. A timeout is an interruption,
    // never a depleted fuel receipt. Dispatch is bounded by the same clock.
    let extra = envelope.limit.div_ceil(256_000_000) * 1_000_000_000;
    transport_ns.checked_add(extra)
}

pub fn now() -> u64 {
    let t = clock_gettime(ClockId::Monotonic);
    t.tv_sec as u64 * 1_000_000_000 + t.tv_nsec as u64
}

// A single wake follows all publications from one poll. In diagnostic mode
// attach its actual write result to the first publication, never the next poll.
pub enum Wake {
    First(Receiver<(u64, bool)>),
    Coalesced,
}
impl Wake {
    pub fn observation(self) -> Option<(u64, bool)> {
        match self {
            Self::First(rx) => rx.recv().ok(),
            Self::Coalesced => Some((0, false)),
        }
    }
}
#[derive(Default)]
struct Publications {
    measured: bool,
    pending: bool,
    receipt: Option<Sender<(u64, bool)>>,
}
impl Publications {
    fn published(&mut self) -> Option<Wake> {
        let first = !std::mem::replace(&mut self.pending, true);
        if !self.measured {
            return None;
        }
        if first {
            let (tx, rx) = mpsc::channel();
            self.receipt = Some(tx);
            Some(Wake::First(rx))
        } else {
            Some(Wake::Coalesced)
        }
    }
}

pub struct Reply {
    pub prepared: Option<Receiver<Prepared>>,
    pub id: u64,
    pub event: u8,
    pub at: u64,
    pub elapsed: u64,
    pub started: bool,
    pub data: Vec<u8>,
    pub sent: u64,
    pub size: usize,
    pub peak: Option<u64>,
    pub write_ns: u64,
    pub reads: u64,
    pub wake: Option<Wake>,
    pub stamp: u64,
}
pub struct Request {
    pub prepare: Option<(u64, Issued, Prepare)>,
    pub bytes: Vec<u8>,
    pub replies: usize,
    pub wall: u64,
    pub fit: u64,
}
enum Command {
    Add(u64, Process, Vec<u8>, Sender<Reply>),
    Send(u64, Vec<Request>),
    Stop(u64, Sender<Option<Box<Slot>>>),
    Quit,
}

struct Slot {
    child: Process,
    output: Sender<Reply>,
    queue: VecDeque<Request>,
    prepare: Option<(u64, Issued, Prepare)>,
    request: u64,
    sending: Vec<u8>,
    offset: usize,
    decoder: Decoder,
    left: usize,
    sent: u64,
    start: Option<u64>,
    wall: u64,
    fit: u64,
    deadline: u64,
    bytes: usize,
    messages: usize,
    first: bool,
    last: u64,
    received: bool,
    write_ns: u64,
    reads: u64,
    retired: bool,
}
impl Slot {
    fn new(child: Process, output: Sender<Reply>, intro: Vec<u8>) -> Self {
        Self {
            child,
            output,
            queue: VecDeque::new(),
            prepare: None,
            request: 0,
            sending: frame(0, 0, 0, &intro),
            offset: 0,
            decoder: Decoder::default(),
            left: 0,
            sent: now(),
            start: None,
            wall: 0,
            fit: 0,
            deadline: now() + 300_000_000_000,
            bytes: 0,
            messages: 0,
            first: true,
            last: 0,
            received: false,
            write_ns: 0,
            reads: 0,
            retired: false,
        }
    }
    fn advance(&mut self) {
        if self.left != 0
            || (self.offset < self.sending.len() && (self.request != 0 || self.queue.is_empty()))
        {
            return;
        }
        if let Some(request) = self.queue.pop_front() {
            self.request += 1;
            self.prepare = request.prepare;
            let next = frame(0, self.request, 0, &request.bytes);
            if self.offset < self.sending.len() {
                // Start the queued request's transport budget even when the
                // child has not consumed its introduction yet.
                self.sending.extend(next);
            } else {
                self.sending = next;
                self.offset = 0;
            }
            self.received = false;
            self.write_ns = 0;
            self.sent = now();
            self.last = self.sent;
            self.first = true;
            self.start = None;
            self.wall = request.wall;
            self.fit = request.fit;
            self.deadline = self.sent.saturating_add(self.wall);
            self.left = request.replies;
        } else {
            self.deadline = u64::MAX;
            self.sending = Vec::new();
            self.offset = 0;
        }
    }
    fn emit(
        &mut self,
        event: u8,
        data: Vec<u8>,
        peak: Option<u64>,
        at: u64,
        wake: Option<Wake>,
        stamp: u64,
    ) -> io::Result<()> {
        let mut data = data;
        let prepared = if event == 2 {
            self.prepare.take().and_then(|(token, issued, endpoint)| {
                if token == self.request {
                    endpoint.offer(issued, &mut data, stamp)
                } else {
                    None
                }
            })
        } else {
            None
        };
        let reply = Reply {
            prepared,
            id: self.request,
            event,
            at,
            elapsed: at.saturating_sub(if self.fit > 0 {
                self.start.unwrap_or(self.sent)
            } else {
                self.sent
            }),
            write_ns: self.write_ns,
            reads: std::mem::take(&mut self.reads),
            wake,
            stamp,
            started: self.start.is_some(),
            data,
            sent: self.sent,
            size: if self.first { self.sending.len() } else { 0 },
            peak,
        };
        self.first = false;
        self.output
            .send(reply)
            .map_err(|_| io::ErrorKind::BrokenPipe.into())
    }
    fn retire(&mut self, expired: bool, batch: &mut Publications) {
        if self.retired {
            return;
        }
        let cutoff = now();
        self.retired = true;
        let peak = if expired && self.fit > 0 {
            std::fs::read_to_string(format!("/proc/{}/status", self.child.child.id()))
                .ok()
                .and_then(|s| {
                    s.lines().find_map(|l| {
                        l.strip_prefix("VmHWM:")?
                            .split_whitespace()
                            .next()?
                            .parse::<u64>()
                            .ok()
                    })
                })
                .map(|v| v * 1024)
        } else {
            None
        };
        let _ = self.child.child.kill();
        let _ = self.emit(
            if expired { 7 } else { 8 },
            Vec::new(),
            peak,
            cutoff,
            batch.published(),
            0,
        );
    }
    fn service(&mut self, batch: &mut Publications) -> io::Result<bool> {
        self.advance();
        if self.offset < self.sending.len() {
            let end = self.sending.len().min(self.offset + 65536);
            match self.child.socket.write(&self.sending[self.offset..end]) {
                Ok(0) => return Err(io::ErrorKind::BrokenPipe.into()),
                Ok(n) => {
                    self.offset += n;
                    if batch.measured && self.offset == self.sending.len() {
                        self.write_ns = now() - self.sent;
                    }
                    self.advance();
                }
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => (),
                Err(e) => return Err(e),
            }
        }
        // Try buffered bytes before applying a cutoff. Rotate after each
        // chunk so a large reply cannot monopolize the other deadlines.
        let mut buf = [0; 65536];
        self.reads += 1;
        match self.child.socket.read(&mut buf) {
            Ok(0) => return Err(io::ErrorKind::UnexpectedEof.into()),
            Ok(n) => {
                self.decoder.feed(&buf[..n]);
                while let Some((kind, stamp, data)) = self.decoder.next(self.request)? {
                    self.bytes += data.len();
                    self.messages += 1;
                    if self.left == 0
                        || self.bytes > 2 * MAX
                        || self.messages > 65536
                        || stamp > now()
                    {
                        return Err(io::ErrorKind::InvalidData.into());
                    }
                    match kind {
                        1 if self.start.is_none() && stamp >= self.last => {
                            self.start = Some(stamp);
                            self.last = stamp;
                            if self.fit > 0 {
                                self.deadline = stamp.saturating_add(self.fit);
                            }
                        }
                        2 if self.start.is_some() && stamp >= self.last => self.last = stamp,
                        3 if self.start.is_some() => (),
                        4 if !self.received && self.start.is_none() && self.first => {
                            self.received = true
                        }
                        _ => return Err(io::ErrorKind::InvalidData.into()),
                    }
                    self.emit(kind, data, None, now(), batch.published(), stamp)?;
                    if kind == 2 {
                        self.left -= 1;
                        self.start = None;
                        self.sent = now();
                        self.deadline = self.sent.saturating_add(self.wall);
                        self.advance();
                    }
                }
            }
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                if now() >= self.deadline {
                    self.retire(true, batch);
                }
                return Ok(false);
            }
            Err(e) => return Err(e),
        }
        Ok(true)
    }
}
fn run(mut control: UnixStream, mut wake: UnixStream, rx: Receiver<Command>, measured: bool) {
    let mut slots = BTreeMap::<u64, Slot>::new();
    loop {
        let mut fds = vec![PollFd::new(&control, PollFlags::IN)];
        let mut deadline = u64::MAX;
        for slot in slots.values().filter(|s| !s.retired) {
            let mut flags = PollFlags::IN;
            if slot.offset < slot.sending.len() {
                flags |= PollFlags::OUT;
            }
            fds.push(PollFd::new(&slot.child.socket, flags));
            deadline = deadline.min(slot.deadline);
        }
        let timeout = Timespec {
            tv_sec: 0,
            tv_nsec: deadline.saturating_sub(now()).min(999_999_999) as _,
        };
        match poll(&mut fds, Some(&timeout)) {
            Ok(_) => (),
            Err(rustix::io::Errno::INTR) => continue,
            Err(_) => return,
        }
        let mut batch = Publications {
            measured,
            ..Publications::default()
        };
        let mut bytes = [0; 4096];
        let _ = control.read(&mut bytes);
        for command in rx.try_iter() {
            match command {
                Command::Quit => return,
                Command::Add(id, p, intro, out) => {
                    slots.insert(id, Slot::new(p, out, intro));
                }
                Command::Send(id, requests) => {
                    if let Some(s) = slots.get_mut(&id) {
                        if s.left != 0 || !s.queue.is_empty() {
                            s.retire(false, &mut batch);
                            continue;
                        }
                        s.bytes = 0;
                        s.messages = 0;
                        s.queue.extend(requests);
                    }
                }
                Command::Stop(id, ack) => {
                    // Transfer ownership. EOF and child reaping never block peers.
                    let _ = ack.send(slots.remove(&id).map(Box::new));
                }
            }
        }
        for s in slots.values_mut().filter(|s| !s.retired) {
            if s.service(&mut batch).is_err() {
                s.retire(false, &mut batch);
            }
        }
        if batch.pending {
            let receipt = batch.receipt.map(|tx| (tx, now()));
            let sent = matches!(wake.write(&[1]), Ok(1));
            if let Some((tx, start)) = receipt {
                let _ = tx.send((now() - start, sent));
            }
        }
    }
}

pub struct Supervisor {
    control: UnixStream,
    pub wake: UnixStream,
    tx: Sender<Command>,
    thread: Option<JoinHandle<()>>,
    next: u64,
    replies: BTreeMap<u64, Receiver<Reply>>,
}
impl Supervisor {
    pub fn new(measured: bool) -> io::Result<Self> {
        let (control, worker) = UnixStream::pair()?;
        let (wake, child) = UnixStream::pair()?;
        for s in [&control, &worker, &wake, &child] {
            s.set_nonblocking(true)?;
        }
        let (tx, rx) = mpsc::channel();
        let thread = thread::Builder::new()
            .name("oeis-worker-io".into())
            .spawn(move || run(worker, child, rx, measured))?;
        Ok(Self {
            control,
            wake,
            tx,
            thread: Some(thread),
            next: 0,
            replies: BTreeMap::new(),
        })
    }
    fn command(&mut self, cmd: Command) -> io::Result<()> {
        self.tx.send(cmd).map_err(|_| io::ErrorKind::BrokenPipe)?;
        match self.control.write(&[1]) {
            Err(e) if e.kind() != io::ErrorKind::WouldBlock => Err(e),
            _ => Ok(()),
        }
    }
    pub fn add(&mut self, python: &str, intro: Vec<u8>) -> io::Result<(u64, u32)> {
        if intro.is_empty() || intro.len() > MAX {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let process = Process::new(python)?;
        let pid = process.child.id();
        self.next += 1;
        let (output, rx) = mpsc::channel();
        self.command(Command::Add(self.next, process, intro, output))?;
        self.replies.insert(self.next, rx);
        Ok((self.next, pid))
    }
    pub fn send(&mut self, id: u64, requests: Vec<Request>) -> io::Result<()> {
        if !self.replies.contains_key(&id)
            || requests.is_empty()
            || requests.len() > 8
            || requests
                .iter()
                .any(|r| r.bytes.len() > MAX || !(1..=8).contains(&r.replies))
        {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        self.command(Command::Send(id, requests))
    }
    pub fn collect(&mut self, id: u64) -> Vec<Reply> {
        self.replies
            .get(&id)
            .map(|rx| rx.try_iter().collect())
            .unwrap_or_default()
    }
    pub fn stop(&mut self, id: u64) -> io::Result<Vec<Reply>> {
        let (tx, rx) = mpsc::channel();
        self.command(Command::Stop(id, tx))?;
        if let Some(mut slot) = rx
            .recv_timeout(std::time::Duration::from_secs(2))
            .map_err(|_| io::ErrorKind::TimedOut)?
        {
            if !slot.retired {
                let _ = slot.child.child.kill();
                slot.offset = slot.sending.len();
                slot.queue.clear();
                // A descendant can hold the socket open. Drain complete buffered
                // frames only, with a hard stop even for a continuing writer.
                let until = now() + 250_000_000;
                while !slot.retired
                    && now() < until
                    && matches!(slot.service(&mut Publications::default()), Ok(true))
                {
                }
            }
        }
        let rows = self.collect(id);
        self.replies.remove(&id);
        Ok(rows)
    }
}
impl Drop for Supervisor {
    fn drop(&mut self) {
        let _ = self.command(Command::Quit);
        if let Some(handle) = self.thread.take() {
            let _ = handle.join();
        }
    }
}

/// Durable ownership is independent of a worker slot's process lifetime.
/// The publisher supplies a monotonically increasing, persisted clock, even
/// after all prior work rows have been reclaimed. A released epoch never
/// matches an outstanding message from the prior worker.
pub type LeaseState = (String, String, u64, u64, u64);

pub fn work_transition(
    previous: LeaseState,
    event: &str,
    now: u64,
    allowances: &[u64],
) -> Result<LeaseState, &'static str> {
    let (state, reason, epoch, mut attempt, mut allowance) = previous;
    if now <= epoch
        || allowance == 0
        || allowances.first().is_none_or(|&n| n == 0)
        || allowances.windows(2).any(|pair| pair[0] >= pair[1])
    {
        return Err("invalid lease epoch or allowances");
    }
    let higher = allowances.iter().copied().find(|&n| n > allowance);
    let next = match (state.as_str(), event) {
        ("ready", "claim") => {
            attempt = attempt.checked_add(1).ok_or("work attempt overflow")?;
            "leased"
        }
        ("leased", "interrupted" | "yielded") => "ready",
        ("leased", "paused" | "missing_source") => "parked",
        ("leased", "exhausted") => match higher {
            Some(next) => {
                allowance = next;
                "ready"
            }
            None => "parked",
        },
        ("parked", "activate") => {
            if reason == "exhausted" {
                let Some(next) = higher else {
                    return Ok((state, reason, epoch, attempt, allowance));
                };
                allowance = next;
            }
            "ready"
        }
        _ => return Err("invalid lease transition"),
    };
    Ok((next.to_owned(), event.to_owned(), now, attempt, allowance))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reactivation_needs_a_higher_limit_after_exhaustion() {
        let parked = ("parked".to_owned(), "exhausted".to_owned(), 6, 2, 3);
        assert_eq!(
            work_transition(parked.clone(), "activate", 7, &[1, 3]).unwrap(),
            parked
        );
        assert_eq!(
            work_transition(parked, "activate", 7, &[1, 3, 12]).unwrap(),
            ("ready".to_owned(), "activate".to_owned(), 7, 2, 12)
        );
    }

    #[test]
    fn delayed_poller_reads_complete_frames_before_expiry() {
        for complete in [false, true] {
            for offset in [-1_i64, 0, 1] {
                let (socket, mut writer) = UnixStream::pair().unwrap();
                socket.set_nonblocking(true).unwrap();
                let child = std::process::Command::new("sleep")
                    .arg("5")
                    .spawn()
                    .unwrap();
                let (tx, rx) = mpsc::channel();
                let mut slot = Slot::new(Process { socket, child }, tx, vec![0]);
                slot.offset = slot.sending.len();
                slot.left = 1;
                slot.request = 1;
                slot.sent = now() - 1_000_000_000;
                slot.deadline = slot.sent + 1_000_000_000;
                let began = slot.sent + 450_000_000;
                writer.write_all(&frame(1, 1, began, b"start")).unwrap();
                let at = slot.deadline.checked_add_signed(offset).unwrap();
                let mut done = frame(2, 1, at, b"done");
                if !complete {
                    done.pop();
                }
                writer.write_all(&done).unwrap();
                // Both frames precede observation. Never infer byte arrival
                // from worker finish time, even at the nominal deadline.
                slot.service(&mut Publications::default()).unwrap();
                slot.service(&mut Publications::default()).unwrap();
                let rows: Vec<_> = rx.try_iter().collect();
                assert_eq!(rows.len(), 2);
                assert_eq!(rows[1].event, if complete { 2 } else { 7 });
                if !complete {
                    assert_eq!(rows[1].elapsed, rows[1].at - slot.sent);
                    assert!(rows[1].at >= slot.deadline);
                }
            }
        }
    }
}
