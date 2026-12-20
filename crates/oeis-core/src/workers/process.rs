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
        let _ = self.child.wait();
    }
}
