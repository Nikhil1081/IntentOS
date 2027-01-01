//! Starts the local execution engine and tells the interface how to reach it.

use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

use serde::{Deserialize, Serialize};

const START_LIMIT: Duration = Duration::from_secs(60);

#[derive(Clone, Serialize)]
pub struct Info {
    port: u16,
    token: String,
}

#[derive(Deserialize)]
struct Ready {
    ready: bool,
    port: u16,
}

#[derive(Default)]
struct State {
    result: Option<Result<Info, String>>,
    child: Option<Child>,
    stdin: Option<ChildStdin>,
}

#[derive(Clone, Default)]
pub struct Backend(Arc<(Mutex<State>, Condvar)>);

fn new_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|e| format!("No secure random numbers: {e}"))?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

/// The packaged engine, or `python -m backend` from the repository in development.
fn command(resources: Option<&Path>) -> Result<Command, String> {
    let name = if cfg!(windows) { "intentos-backend.exe" } else { "intentos-backend" };
    if let Some(exe) = resources.map(|r| r.join("backend").join(name)).filter(|p| p.is_file()) {
        return Ok(Command::new(exe));
    }
    if cfg!(debug_assertions) {
        let root: PathBuf = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..");
        let mut c = Command::new(std::env::var("INTENTOS_PYTHON").unwrap_or_else(|_| "python".into()));
        c.args(["-m", "backend"]).current_dir(root);
        return Ok(c);
    }
    Err("The engine is missing from this installation. Install IntentOS again.".into())
}

impl Backend {
    pub fn start(&self, resources: Option<PathBuf>) {
        let this = self.clone();
        std::thread::spawn(move || {
            let result = this.launch(resources.as_deref());
            let (lock, ready) = &*this.0;
            lock.lock().unwrap().result = Some(result);
            ready.notify_all();
        });
    }

    fn launch(&self, resources: Option<&Path>) -> Result<Info, String> {
        let token = new_token()?;
        let mut cmd = command(resources)?;
        // The token goes through the environment, which the engine clears at once. It is never an argument or a log line.
        cmd.arg("--exit-with-parent").env("INTENTOS_TOKEN", &token).env("PYTHONUTF8", "1");
        if cfg!(debug_assertions) {
            cmd.args(["--dev-origin", "http://127.0.0.1:1420"]);
        }
        cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
        }
        let mut child = cmd.spawn().map_err(|e| format!("The engine could not start: {e}"))?;
        let stdout = child.stdout.take().ok_or("The engine has no output")?;
        {
            let mut s = self.0 .0.lock().unwrap();
            s.stdin = child.stdin.take(); // closing this pipe is the signal to stop
            s.child = Some(child);
        }
        let mut line = String::new();
        BufReader::new(stdout).read_line(&mut line).map_err(|e| e.to_string())?;
        match serde_json::from_str::<Ready>(&line) {
            Ok(r) if r.ready => Ok(Info { port: r.port, token }),
            _ => Err("The engine stopped while starting.".into()),
        }
    }

    pub fn wait(&self) -> Result<Info, String> {
        let (lock, ready) = &*self.0;
        let guard = lock.lock().unwrap();
        let (guard, _) = ready.wait_timeout_while(guard, START_LIMIT, |s| s.result.is_none()).unwrap();
        guard.result.clone().unwrap_or_else(|| Err("The engine took too long to start.".into()))
    }

    /// Ask the engine to stop, then make sure it has.
    pub fn stop(&self) {
        let (child, stdin) = {
            let mut s = self.0 .0.lock().unwrap();
            (s.child.take(), s.stdin.take())
        };
        drop(stdin);
        if let Some(mut child) = child {
            for _ in 0..100 {
                if matches!(child.try_wait(), Ok(Some(_)) | Err(_)) {
                    return;
                }
                std::thread::sleep(Duration::from_millis(100));
            }
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tokens_are_long_and_unique() {
        let (a, b) = (new_token().unwrap(), new_token().unwrap());
        assert_eq!(a.len(), 64);
        assert_ne!(a, b);
    }

    #[test]
    fn a_missing_engine_reports_an_error_instead_of_hanging() {
        std::env::set_var("INTENTOS_PYTHON", "no-such-program-intentos");
        let b = Backend::default();
        b.start(None);
        assert!(b.wait().is_err());
        b.stop();
    }
}
