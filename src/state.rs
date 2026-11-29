//! Shared amp state fed by serial lines, plus the hub that
//! broadcasts every applied change to its SSE subscribers.

use std::sync::Mutex;
use tokio::sync::broadcast;

use crate::serial;

/// broadcast ring for state-change events. A slow SSE client that
/// falls behind gets a fresh snapshot instead of an error (see the
/// /events stream), so the size only bounds buffering.
pub const EVENT_CAPACITY: usize = 16;

#[derive(Default)]
pub struct State {
    power: Option<String>,
    mute: Option<String>,
    source: Option<String>,
    /// serial protocol version ("1.1") and raw firmware id
    /// ("05C00G01A61E"), answered to the version queries
    protocol: Option<String>,
    firmware: Option<String>,
}

impl State {
    /// Apply one raw serial reply ("02,01,1", "04,01,02", "00,01"…).
    /// Returns true when the state changed.
    pub fn apply(&mut self, sources: &'static [(&'static str, u8)], line: &str) -> bool {
        let mut parts = line.split(',');
        let (group, number, data) = (
            parts.next().unwrap_or(""),
            parts.next().unwrap_or(""),
            parts.next().unwrap_or("").trim(),
        );
        let word = |d: &str| -> String {
            match d {
                "1" | "01" => "on".into(),
                "0" | "00" => "off".into(),
                o => o.to_string(),
            }
        };
        let (changed, field) = match (group, number) {
            ("02", "01") => {
                let value = word(data);
                let changed = self.power.as_deref() != Some(value.as_str());
                self.power = Some(value);
                (changed, "power")
            }
            ("02", "03") => {
                let value = word(data);
                let changed = self.mute.as_deref() != Some(value.as_str());
                self.mute = Some(value);
                (changed, "mute")
            }
            ("04", "01") => {
                let value = source_name(sources, data).unwrap_or(data).to_string();
                let changed = self.source.as_deref() != Some(value.as_str());
                self.source = Some(value);
                (changed, "source")
            }
            ("14", "01") => {
                let changed = self.protocol.as_deref() != Some(data);
                self.protocol = Some(data.to_string());
                (changed, "protocol")
            }
            ("14", "02") => {
                let changed = self.firmware.as_deref() != Some(data);
                self.firmware = Some(data.to_string());
                (changed, "firmware")
            }
            // protocol errors ("00,01"…): the amp refused something,
            // the state itself is untouched
            ("00", _) => {
                serial::log(&format!("serial error #{line}"));
                return false;
            }
            _ => {
                serial::log(&format!("state ignored #{line}"));
                return false;
            }
        };
        if changed {
            serial::log(&format!(
                "state {field} changed (from #{line}): power={:?} mute={:?} source={:?} firmware={:?}",
                self.power, self.mute, self.source, self.firmware
            ));
        }
        changed
    }

    fn json(&self, sources: &[(&str, u8)], identity: &str) -> String {
        let f = |v: &Option<String>, n: &str| match v {
            Some(s) => format!("\"{n}\":\"{s}\""),
            None => format!("\"{n}\":null"),
        };
        let list = sources
            .iter()
            .map(|(n, _)| format!("\"{n}\""))
            .collect::<Vec<_>>()
            .join(",");
        format!(
            "{{{},{},\"source\":\"{}\",\"sources\":[{}],{},{},{identity}}}",
            f(&self.power, "power"),
            f(&self.mute, "mute"),
            self.source.as_deref().unwrap_or(""),
            list,
            f(&self.protocol, "protocol"),
            f(&self.firmware, "firmware")
        )
    }
}

pub fn source_name(sources: &'static [(&'static str, u8)], code: &str) -> Option<&'static str> {
    // parse as decimal ("02"), fall back to raw ("2")
    let value = code
        .parse::<u8>()
        .or_else(|_| u8::from_str_radix(code, 16))
        .ok();
    sources
        .iter()
        .find(|(_, c)| Some(*c) == value)
        .map(|(n, _)| *n)
}

pub fn source_code(sources: &[(&str, u8)], name: &str) -> Option<u8> {
    let wanted = name.to_lowercase();
    sources.iter().find(|(n, _)| *n == wanted).map(|(_, c)| *c)
}

/// Live state plus a broadcast of every change. Serial lines are
/// applied here (reader thread, query replies, action replies — a
/// state line is a state line, whatever its origin) and every
/// change is broadcast to all subscribers; the serial reader thread
/// calls apply_line from plain sync code, so this type must stay
/// usable without a tokio runtime.
pub struct Hub {
    sources: &'static [(&'static str, u8)],
    /// fixed JSON fields: the configured model and the daemon version
    identity: String,
    state: Mutex<State>,
    events: broadcast::Sender<String>,
}

impl Hub {
    pub fn new(sources: &'static [(&'static str, u8)], model: &str) -> Self {
        Hub {
            sources,
            identity: format!(
                "\"model\":\"{model}\",\"version\":\"{}\"",
                env!("CARGO_PKG_VERSION")
            ),
            state: Mutex::new(State::default()),
            events: broadcast::channel(EVENT_CAPACITY).0,
        }
    }

    /// Apply a serial line to the state; true = changed. On a
    /// change the new JSON is broadcast to every subscriber. The
    /// state lock is held across the broadcast so subscribe() can
    /// take its snapshot under the same lock without a change
    /// slipping in between.
    pub fn apply_line(&self, line: &str) -> bool {
        let mut state = self.state.lock().unwrap();
        let changed = state.apply(self.sources, line);
        if changed {
            let _ = self.events.send(state.json(self.sources, &self.identity));
        }
        changed
    }

    /// Subscribe to state changes. Returns the current JSON (a
    /// fresh SSE client gets it as the first event, so it starts
    /// in sync) and the change stream, both taken under the state
    /// lock.
    pub fn subscribe(&self) -> (String, broadcast::Receiver<String>) {
        let state = self.state.lock().unwrap();
        (
            state.json(self.sources, &self.identity),
            self.events.subscribe(),
        )
    }

    pub fn snapshot_json(&self) -> String {
        self.state
            .lock()
            .unwrap()
            .json(self.sources, &self.identity)
    }

    pub fn power_is_on(&self) -> bool {
        self.state.lock().unwrap().power.as_deref() == Some("on")
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::sync::broadcast::error::TryRecvError;

    const SOURCES: &[(&str, u8)] = &[("a1", 0), ("a2", 1), ("mp3", 10), ("bluetooth", 14)];

    #[test]
    fn apply_parses_power_mute_source() {
        let mut state = State::default();
        assert!(state.apply(SOURCES, "02,01,1"));
        assert_eq!(state.power.as_deref(), Some("on"));
        assert!(state.apply(SOURCES, "02,03,0"));
        assert_eq!(state.mute.as_deref(), Some("off"));
        // "01" data also means on — after a real change
        assert!(state.apply(SOURCES, "02,01,0"));
        assert!(state.apply(SOURCES, "02,01,01"));
        assert_eq!(state.power.as_deref(), Some("on"));
        // "00" data also means off — after a real change
        assert!(state.apply(SOURCES, "02,03,1"));
        assert!(state.apply(SOURCES, "02,03,00"));
        assert_eq!(state.mute.as_deref(), Some("off"));
        // source codes map to names, both decimal and hex spelling
        assert!(state.apply(SOURCES, "04,01,10"));
        assert_eq!(state.source.as_deref(), Some("mp3"));
        assert!(state.apply(SOURCES, "04,01,0e"));
        assert_eq!(state.source.as_deref(), Some("bluetooth"));
    }

    #[test]
    fn unknown_and_error_lines_change_nothing() {
        let mut state = State::default();
        assert!(!state.apply(SOURCES, "99,99,9"));
        assert!(!state.apply(SOURCES, "00,01"));
        assert!(!state.apply(SOURCES, ""));
        assert_eq!(state.power, None);
        assert_eq!(state.mute, None);
        assert_eq!(state.source, None);
    }

    #[test]
    fn apply_parses_version_replies() {
        let mut state = State::default();
        assert!(state.apply(SOURCES, "14,01,1.1"));
        assert!(state.apply(SOURCES, "14,02,05C00G01A61E"));
        assert_eq!(state.protocol.as_deref(), Some("1.1"));
        assert_eq!(state.firmware.as_deref(), Some("05C00G01A61E"));
        // repeated answers from the periodic query change nothing
        assert!(!state.apply(SOURCES, "14,02,05C00G01A61E"));
    }

    #[test]
    fn json_carries_versions_once_known() {
        let hub = Hub::new(SOURCES, "cxa61");
        assert!(hub.snapshot_json().contains("\"firmware\":null"));
        hub.apply_line("14,02,05C00G01A61E");
        hub.apply_line("14,01,1.1");
        let json = hub.snapshot_json();
        assert!(json.contains("\"firmware\":\"05C00G01A61E\""));
        assert!(json.contains("\"protocol\":\"1.1\""));
        assert!(json.contains("\"model\":\"cxa61\""));
        assert!(json.contains(&format!("\"version\":\"{}\"", env!("CARGO_PKG_VERSION"))));
    }

    #[test]
    fn power_is_on_follows_power_lines() {
        let hub = Hub::new(SOURCES, "cxa61");
        assert!(!hub.power_is_on(), "unknown power is not on");
        hub.apply_line("02,01,1");
        assert!(hub.power_is_on());
        hub.apply_line("02,01,0");
        assert!(!hub.power_is_on());
    }

    #[test]
    fn repeat_line_is_a_no_op() {
        let mut state = State::default();
        assert!(state.apply(SOURCES, "02,01,1"));
        assert!(!state.apply(SOURCES, "02,01,1"));
        assert_eq!(state.power.as_deref(), Some("on"));
    }

    #[test]
    fn subscriber_gets_initial_json_then_one_event_per_change() {
        let hub = Hub::new(SOURCES, "cxa61");
        let (snapshot, mut events) = hub.subscribe();
        // first event right away: the current (still unknown) state
        assert_eq!(snapshot, hub.snapshot_json());
        assert!(hub.apply_line("02,01,1"));
        let json = events.try_recv().unwrap();
        assert!(json.contains("\"power\":\"on\""));
        // a no-op line broadcasts nothing
        assert!(!hub.apply_line("02,01,1"));
        assert_eq!(events.try_recv(), Err(TryRecvError::Empty));
        // error and unknown lines broadcast nothing either
        assert!(!hub.apply_line("00,01"));
        assert!(!hub.apply_line("99,99,9"));
        assert_eq!(events.try_recv(), Err(TryRecvError::Empty));
        // a second change reaches the subscriber again
        assert!(hub.apply_line("02,03,1"));
        let json = events.try_recv().unwrap();
        assert!(json.contains("\"power\":\"on\""));
        assert!(json.contains("\"mute\":\"on\""));
    }

    #[test]
    fn lagged_receiver_keeps_receiving() {
        let hub = Hub::new(SOURCES, "cxa61");
        let (_, mut events) = hub.subscribe();
        // more changes than the ring holds: recv reports the lag
        for i in 0..(EVENT_CAPACITY + 4) {
            hub.apply_line(if i % 2 == 0 { "02,01,1" } else { "02,01,0" });
        }
        assert!(matches!(events.try_recv(), Err(TryRecvError::Lagged(_))));
        // the buffered tail still arrives after the lag report
        assert!(events.try_recv().is_ok());
    }
}
