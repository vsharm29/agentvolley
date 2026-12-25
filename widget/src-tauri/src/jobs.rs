//! Reads AgentVolley's saved jobs. Never writes: the files belong to AgentVolley.
use serde_json::{json, Map, Value};
use std::collections::HashSet;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use std::{env, fs};

/// Older jobs cannot be news, so their files are not even opened.
const RECENT: Duration = Duration::from_secs(25 * 3600);
/// An accepted job is only news for a moment.
const JUST_ACCEPTED: Duration = Duration::from_secs(60);
/// Far more than AgentVolley writes.
const MAX_BYTES: u64 = 4 << 20;
const GOAL_CHARS: usize = 300;

pub fn home() -> Option<PathBuf> {
    if let Some(home) = env::var_os("VOLLEY_HOME").filter(|v| !v.is_empty()) {
        return Some(home.into());
    }
    let user = if cfg!(windows) { "USERPROFILE" } else { "HOME" };
    env::var_os(user).map(|user| Path::new(&user).join(".agentvolley"))
}

fn read(path: &Path) -> Option<Value> {
    let mut text = Vec::new();
    fs::File::open(path).ok()?.take(MAX_BYTES).read_to_end(&mut text).ok()?;
    serde_json::from_slice(&text).ok()
}

/// Remembers the closed jobs. AgentVolley keeps them all, and they never change again.
#[derive(Default)]
pub struct Reader {
    closed: HashSet<PathBuf>,
    started: bool,
}

impl Reader {
    fn job(&mut self, folder: &Path) -> Option<Value> {
        if self.closed.contains(folder) {
            return None;
        }
        let state_file = folder.join("state.json");
        let changed = fs::metadata(&state_file).ok()?.modified().ok()?;
        let age = changed.elapsed().unwrap_or_default();
        if age > RECENT && self.started {
            return None;
        }
        let state = read(&state_file)?;
        let status = state["status"].as_str();
        if status == Some("canceled") || status == Some("accepted") && age > JUST_ACCEPTED {
            self.closed.insert(folder.into());
            return None;
        }
        if age > RECENT {
            return None;
        }
        let accepted = match status {
            // The time is not in the file, but accepting is the last thing written to it.
            Some("accepted") => Some(changed.duration_since(UNIX_EPOCH).ok()?.as_secs_f64()),
            _ => None,
        };
        let job = read(&folder.join("job.json"))?;
        let goal: String = job["goal"].as_str().unwrap_or_default().chars().take(GOAL_CHARS).collect();
        Some(json!({
            "id": folder.file_name()?.to_str()?,
            "kind": job["kind"], "to": job["to"], "from": job["from"], "created": job["created"], "goal": goal,
            "status": state["status"], "round": state["round"], "began": state["began"], "finished": state["finished"], "heartbeat": state["heartbeat"],
            "accepted": accepted, "signed_out": state["signed_out"],
        }))
    }

    pub fn snapshot(&mut self, home: &Path) -> Value {
        let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs_f64();
        let jobs: Vec<Value> = fs::read_dir(home.join("jobs"))
            .map(|folders| folders.flatten().filter_map(|folder| self.job(&folder.path())).collect())
            .unwrap_or_default();
        let limits = read(&home.join("limits.json")).filter(Value::is_object).unwrap_or_else(|| Value::Object(Map::new()));
        self.started = true;
        json!({ "now": now, "jobs": jobs, "limits": limits })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn snapshot(home: &Path) -> Value {
        Reader::default().snapshot(home)
    }

    fn folder(name: &str) -> PathBuf {
        let path = env::temp_dir().join(format!("volley-widget-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&path);
        fs::create_dir_all(&path).unwrap();
        path
    }

    fn save(home: &Path, id: &str, job: &str, state: &str) {
        let path = home.join("jobs").join(id);
        fs::create_dir_all(&path).unwrap();
        fs::write(path.join("job.json"), job).unwrap();
        fs::write(path.join("state.json"), state).unwrap();
    }

    #[test]
    fn no_folder_means_no_jobs() {
        let found = snapshot(Path::new("this/does/not/exist"));
        assert_eq!(found["jobs"], json!([]));
        assert_eq!(found["limits"], json!({}));
    }

    #[test]
    fn open_jobs_are_read_and_canceled_or_broken_ones_skipped() {
        let home = folder("open");
        let job = r#"{"kind":"task","to":"antigravity","from":"claude","goal":"Tidy up","created":5,"repo":"C:/secret"}"#;
        save(&home, "v-1", job, r#"{"status":"running","round":0,"heartbeat":9}"#);
        save(&home, "v-2", job, r#"{"status":"canceled"}"#);
        save(&home, "v-3", job, r#"{"status":"#);
        let found = snapshot(&home);
        assert_eq!(found["jobs"].as_array().unwrap().len(), 1);
        assert_eq!(found["jobs"][0]["id"], "v-1");
        assert_eq!(found["jobs"][0]["finished"], Value::Null);
        assert!(!found.to_string().contains("secret"));
        fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn only_a_job_accepted_just_now_is_read() {
        let home = folder("accepted");
        for id in ["v-1", "v-2"] {
            save(&home, id, r#"{"goal":"Tidy up"}"#, r#"{"status":"accepted","finished":5}"#);
        }
        let old = fs::File::options().write(true).open(home.join("jobs/v-2/state.json")).unwrap();
        old.set_modified(SystemTime::now() - Duration::from_secs(120)).unwrap();
        let found = snapshot(&home);
        assert_eq!(found["jobs"].as_array().unwrap().len(), 1);
        assert_eq!(found["jobs"][0]["id"], "v-1");
        assert!((found["now"].as_f64().unwrap() - found["jobs"][0]["accepted"].as_f64().unwrap()).abs() < 30.0);
        fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn closed_jobs_are_opened_once_and_old_open_ones_can_still_be_accepted() {
        let home = folder("closed");
        save(&home, "v-1", "{}", r#"{"status":"canceled"}"#);
        save(&home, "v-2", r#"{"goal":"Tidy up"}"#, r#"{"status":"ready"}"#);
        let old = fs::File::options().write(true).open(home.join("jobs/v-2/state.json")).unwrap();
        old.set_modified(SystemTime::now() - RECENT * 2).unwrap();
        drop(old);
        let mut reader = Reader::default();
        assert_eq!(reader.snapshot(&home)["jobs"], json!([]));
        assert!(reader.closed.contains(&home.join("jobs").join("v-1")) && reader.closed.len() == 1);
        save(&home, "v-2", r#"{"goal":"Tidy up"}"#, r#"{"status":"accepted"}"#);
        assert_eq!(reader.snapshot(&home)["jobs"][0]["id"], "v-2");
        fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn long_goals_are_cut_between_characters() {
        let home = folder("long");
        save(&home, "v-1", &json!({ "goal": "é".repeat(5000) }).to_string(), r#"{"status":"ready"}"#);
        assert_eq!(snapshot(&home)["jobs"][0]["goal"].as_str().unwrap().chars().count(), GOAL_CHARS);
        fs::remove_dir_all(home).unwrap();
    }
}
