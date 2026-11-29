//! CXA61/CXA81 serial control link (RS-232, 9600 8N1).
//!
//! Protocol (AP36646/2): ASCII messages "#gg,nn[,dd]\r". Every
//! command gets a reply; state changes made on the device (remote,
//! front panel) are announced the same way, so a background reader
//! can track live state.
//!
//! A reader thread owns incoming data: lines are delivered to a
//! pending transaction reply slot when one is waiting, otherwise
//! passed to the on_line callback (the caller applies state lines
//! into the shared hub).

use std::ffi::CString;
use std::os::fd::RawFd;
use std::sync::mpsc::Sender;
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

pub struct SerialLink {
    fd: RawFd,
    /// reply slot: Some(sender) while a transact waits for its reply
    pending: Arc<Pending>,
}

struct Pending {
    slot: Mutex<Option<Sender<String>>>,
    signal: Condvar,
}

const REPLY_TIMEOUT_MS: u64 = 1000;

/// stderr log line with a UTC wall-clock timestamp (HH:MM:SS.mmm)
pub fn log(message: &str) {
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default();
    let day_ms = now.as_millis() % 86_400_000;
    eprintln!(
        "{:02}:{:02}:{:02}.{:03} {message}",
        day_ms / 3_600_000,
        day_ms / 60_000 % 60,
        day_ms / 1000 % 60,
        day_ms % 1000
    );
}

impl SerialLink {
    /// Open, configure (9600 8N1 raw) and start the reader thread.
    /// Lines that arrive while no transaction waits are passed to
    /// on_line (state lines go straight into the shared hub).
    pub fn open<F>(device: &str, on_line: F) -> Result<Self, String>
    where
        F: FnMut(String) + Send + 'static,
    {
        let path = CString::new(device).map_err(|_| "invalid device path")?;
        let fd = unsafe { libc::open(path.as_ptr(), libc::O_RDWR | libc::O_NOCTTY) };
        if fd < 0 {
            return Err(format!("cannot open {device}"));
        }

        let mut tio: libc::termios = unsafe { std::mem::zeroed() };
        if unsafe { libc::tcgetattr(fd, &mut tio) } != 0 {
            unsafe { libc::close(fd) };
            return Err(format!("{device} is not a serial device"));
        }
        unsafe {
            libc::cfsetispeed(&mut tio, libc::B9600);
            libc::cfsetospeed(&mut tio, libc::B9600);
        }
        // raw mode: 8N1, no echo, no line discipline
        tio.c_cflag = libc::CS8 | libc::CREAD | libc::CLOCAL;
        tio.c_iflag = 0;
        tio.c_oflag = 0;
        tio.c_lflag = 0;
        tio.c_cc[libc::VMIN] = 0;
        tio.c_cc[libc::VTIME] = 5; // 0.5s read timeout
        unsafe {
            if libc::tcsetattr(fd, libc::TCSANOW, &tio) != 0 {
                libc::close(fd);
                return Err(format!("cannot configure {device}"));
            }
            libc::tcflush(fd, libc::TCIOFLUSH);
        }

        let pending = Arc::new(Pending {
            slot: Mutex::new(None),
            signal: Condvar::new(),
        });

        // reader thread: owns all incoming bytes, splits on \r
        let pump_pending = pending.clone();
        std::thread::Builder::new()
            .name("cxa-serial-reader".into())
            .spawn(move || reader_loop(fd, on_line, pump_pending))
            .map_err(|e| e.to_string())?;

        Ok(SerialLink { fd, pending })
    }

    /// Send "#gg,nn[,dd]\r" and wait for the amp's reply (the
    /// reader thread routes it to us; anything else it reads
    /// meanwhile goes to on_line). Returns the reply without the
    /// leading '#' and the trailing '\r'.
    /// The reply slot is armed BEFORE writing — the amp answers
    /// within microseconds, a slot armed late loses the reply to
    /// on_line.
    pub fn transact(&mut self, message: &str) -> Result<String, String> {
        self.send(message)?
            .ok_or_else(|| "reply timeout".to_string())
    }

    /// Send a message; wait up to the reply timeout for a reply.
    /// Returns None if none arrives (actions are fire-and-forget:
    /// some set-commands get no echo, the amp announces the state
    /// change instead — the reader thread applies it via on_line).
    pub fn send(&mut self, message: &str) -> Result<Option<String>, String> {
        self.send_all(&[message])
    }

    /// Send several messages in ONE write; the first reply wins the
    /// slot, later ones go to on_line. The amp only queues a command
    /// behind power-on when both arrive together: a separate
    /// "#3,04,xx" after "#1,02,1" is refused (#00,04) while it boots.
    pub fn send_all(&mut self, messages: &[&str]) -> Result<Option<String>, String> {
        let request: String = messages.iter().map(|m| format!("#{m}\r")).collect();
        let message = messages.join(" + #");
        log(&format!("serial tx #{message}"));
        let (reply_tx, reply_rx) = std::sync::mpsc::channel();
        {
            let mut slot = self.pending.slot.lock().unwrap();
            *slot = Some(reply_tx);
            self.pending.signal.notify_all();
        }
        let written = unsafe { libc::write(self.fd, request.as_ptr() as *const _, request.len()) };
        if written != request.len() as libc::ssize_t {
            *self.pending.slot.lock().unwrap() = None;
            return Err("write failed".into());
        }
        let reply = reply_rx
            .recv_timeout(Duration::from_millis(REPLY_TIMEOUT_MS))
            .ok();
        if reply.is_none() {
            log(&format!("serial no reply to #{message}"));
        }
        // never leave a stale slot behind
        *self.pending.slot.lock().unwrap() = None;
        Ok(reply)
    }
}

fn reader_loop<F: FnMut(String)>(fd: RawFd, mut on_line: F, pending: Arc<Pending>) {
    let mut buffer: Vec<u8> = Vec::new();
    let mut chunk = [0u8; 64];
    loop {
        let n = unsafe { libc::read(fd, chunk.as_mut_ptr() as *mut _, chunk.len()) };
        if n < 0 {
            // EAGAIN (VTIME) — loop; real errors would mean the
            // device is gone, retry anyway
            continue;
        }
        buffer.extend_from_slice(&chunk[..n as usize]);
        while let Some(pos) = buffer.iter().position(|&b| b == b'\r') {
            let line: Vec<u8> = buffer.drain(..=pos).collect();
            let text = String::from_utf8_lossy(&line).trim().to_string();
            if text.is_empty() {
                continue;
            }
            let text = text.trim_start_matches('#').to_string();
            // hand to a waiting transaction, else publish
            let waiter = {
                let mut slot = pending.slot.lock().unwrap();
                slot.take()
            };
            match waiter {
                Some(tx) => {
                    log(&format!("serial rx #{text} -> reply"));
                    let _ = tx.send(text);
                }
                None => {
                    log(&format!("serial rx #{text}"));
                    on_line(text);
                }
            }
        }
    }
}

impl Drop for SerialLink {
    fn drop(&mut self) {
        unsafe { libc::close(self.fd) };
    }
}
