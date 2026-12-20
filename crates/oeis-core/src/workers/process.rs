use std::io;
use std::os::fd::OwnedFd;
use std::os::unix::net::UnixStream;
use std::process::{Child, Command, Stdio};

pub struct Process {
    pub socket: UnixStream,
    pub child: Child,
}
impl Process {
    pub fn new(python: &str) -> io::Result<Self> {
        let (socket, remote) = UnixStream::pair()?;
        socket.set_nonblocking(true)?;
        let child = Command::new(python)
            .args(["-m", "oeis_learn.native_workers"])
            .stdin(Stdio::from(OwnedFd::from(remote)))
            .stdout(Stdio::null())
            .stderr(Stdio::inherit())
            .spawn()?;
        Ok(Self { socket, child })
    }
}
impl Drop for Process {
    fn drop(&mut self) {
        let _ = self.child.kill();
        // Never leave a poller or the owner waiting for a stuck kernel exit.
        for _ in 0..250 {
            match self.child.try_wait() {
                Ok(None) => std::thread::sleep(std::time::Duration::from_millis(1)),
                _ => return,
            }
        }
        let pid = self.child.id();
        let _ = std::thread::Builder::new()
            .name("oeis-reap".into())
            .spawn(move || {
                if let Some(pid) = rustix::process::Pid::from_raw(pid as i32) {
                    let _ =
                        rustix::process::waitpid(Some(pid), rustix::process::WaitOptions::empty());
                }
            });
    }
}
