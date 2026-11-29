//! Announces the daemon on the local network as `_cxa-link._tcp`, so Home
//! Assistant (zeroconf) finds it without typing an address.

use mdns_sd::{ServiceDaemon, ServiceInfo};

use crate::serial;

pub const SERVICE_TYPE: &str = "_cxa-link._tcp.local.";

/// TXT record: what a client needs before connecting
pub fn txt(model: &str, token_required: bool) -> Vec<(&'static str, String)> {
    vec![
        ("version", env!("CARGO_PKG_VERSION").to_string()),
        ("model", model.to_string()),
        ("auth", if token_required { "1" } else { "0" }.to_string()),
    ]
}

/// Instance name: unique per machine, readable in discovery lists
pub fn instance_name(hostname: &str) -> String {
    format!("cxa-link on {hostname}")
}

/// Keeps the announcement alive; dropping it unregisters the service.
pub struct Announcement {
    daemon: ServiceDaemon,
    fullname: String,
}

impl Drop for Announcement {
    fn drop(&mut self) {
        let _ = self.daemon.unregister(&self.fullname);
        let _ = self.daemon.shutdown();
    }
}

/// Starts announcing on all non-loopback interfaces. Failures are logged
/// and return None: discovery is a convenience, the API works without it.
pub fn announce(port: u16, model: &str, token_required: bool) -> Option<Announcement> {
    let hostname = hostname();
    let result = (|| -> Result<Announcement, mdns_sd::Error> {
        let daemon = ServiceDaemon::new()?;
        let info = ServiceInfo::new(
            SERVICE_TYPE,
            &instance_name(&hostname),
            &format!("{hostname}.local."),
            "",
            port,
            &txt(model, token_required)[..],
        )?
        .enable_addr_auto();
        let fullname = info.get_fullname().to_string();
        daemon.register(info)?;
        Ok(Announcement { daemon, fullname })
    })();
    match result {
        Ok(announcement) => {
            serial::log(&format!(
                "mdns: announcing {SERVICE_TYPE} as {hostname}:{port}"
            ));
            Some(announcement)
        }
        Err(err) => {
            serial::log(&format!("mdns: not announcing: {err}"));
            None
        }
    }
}

fn hostname() -> String {
    std::fs::read_to_string("/proc/sys/kernel/hostname")
        .ok()
        .map(|name| name.trim().to_string())
        .filter(|name| !name.is_empty())
        .unwrap_or_else(|| "cxa-link".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn txt_carries_version_model_auth() {
        let txt = txt("cxa81", true);
        assert_eq!(txt[0], ("version", env!("CARGO_PKG_VERSION").to_string()));
        assert_eq!(txt[1], ("model", "cxa81".to_string()));
        assert_eq!(txt[2], ("auth", "1".to_string()));
        assert_eq!(super::txt("cxa61", false)[2].1, "0");
    }

    #[test]
    fn instance_name_names_the_host() {
        assert_eq!(instance_name("mestro"), "cxa-link on mestro");
    }
}
