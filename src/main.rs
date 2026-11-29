//! cxa-link: network control for Cambridge Audio CXA amps: RC5 (GPIO) for
//! volume, serial (RS-232) for everything else including live
//! state. The serial reader thread applies every incoming state
//! line straight into the shared hub; HTTP serves it: GET /state
//! (JSON snapshot), GET /events (SSE push), GET /?cmd=... (actions).

mod mdns;
mod rc5;
mod serial;
mod state;

use axum::Router;
use axum::extract::{Request, State};
use axum::http::{HeaderValue, StatusCode, Uri, header};
use axum::middleware::{self, Next};
use axum::response::sse::{Event, KeepAlive, Sse};
use axum::response::{IntoResponse, Response};
use axum::routing::any;
use clap::{Parser, Subcommand};
use futures_util::stream::{self, Stream, StreamExt};
use state::{Hub, source_code};
use std::convert::Infallible;
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tokio::sync::broadcast;

// --- CXA tables (serial protocol AP36646/2, RC5 system 16) ---

/// per-model input sources: HTTP name ↔ serial code
/// (AP36646/2). Adding a model = one more entry.
const MODELS: &[(&str, &[(&str, u8)])] = &[
    (
        "cxa61",
        &[
            ("a1", 0),
            ("a2", 1),
            ("a3", 2),
            ("a4", 3),
            ("d1", 4),
            ("d2", 5),
            ("d3", 6),
            ("mp3", 10),
            ("bluetooth", 14),
            ("usb", 16),
        ],
    ),
    (
        "cxa81",
        &[
            ("a1", 0),
            ("a2", 1),
            ("a3", 2),
            ("a4", 3),
            ("d1", 4),
            ("d2", 5),
            ("d3", 6),
            ("bluetooth", 14),
            ("usb", 16),
            ("a1balanced", 20),
        ],
    ),
];

/// serial actions without data
const SERIAL: &[(&str, &str)] = &[
    ("on", "1,02,1"),
    ("off", "1,02,0"),
    ("muteon", "1,04,1"),
    ("muteoff", "1,04,0"),
    ("sourcenext", "3,02"),
    ("sourceprev", "3,03"),
];

/// serial state queries (reply lines are applied to the hub); the
/// version queries ride along, so a value missed while the amp was
/// booting is filled in on the next round
const QUERIES: &[&str] = &["1,01", "1,03", "3,01", "13,01", "13,02"];

/// RC5 (system 16): volume only, 114ms gap between repeats
const RC5: &[(&str, u8)] = &[("volup", 16), ("voldown", 17)];

/// SSE keep-alive comment; amp re-query safety net in case an
/// announcement gets lost
const PING_EVERY: Duration = Duration::from_secs(15);
const REQUERY_EVERY: Duration = Duration::from_secs(30);

// --- controller ---

struct Amp {
    rc5: Option<rc5::RC5Sender>,
    serial: serial::SerialLink,
    sources: &'static [(&'static str, u8)],
    hub: Arc<Hub>,
    repeat: u8,
}

impl Amp {
    /// query power/mute/source from the amp (initial fill + 30s
    /// safety net); the reader thread keeps the state live on its
    /// own in between
    fn refresh_state(&mut self) {
        for message in QUERIES {
            if let Ok(reply) = self.serial.transact(message) {
                self.hub.apply_line(&reply);
            }
        }
    }

    /// actions: serial + sourceset + RC5 volume
    fn run(&mut self, name: &str, data: Option<&str>) -> Result<String, String> {
        // serial actions
        if let Some((_, message)) = SERIAL.iter().find(|(n, _)| *n == name) {
            return Ok(self.fire(&[message]));
        }
        if name == "sourceset" {
            let code = data
                .and_then(|d| source_code(self.sources, d))
                .ok_or(format!(
                    "sourceset needs data=<source> ({})",
                    self.sources
                        .iter()
                        .map(|(n, _)| *n)
                        .collect::<Vec<_>>()
                        .join(",")
                ))?;
            let select = format!("3,04,{code:02}");
            // in standby the amp refuses a lone source-set (#00,04)
            if self.hub.power_is_on() {
                return Ok(self.fire(&[&select]));
            }
            return Ok(self.fire(&["1,02,1", &select]));
        }

        // 3. RC5 volume (the only RC5 job)
        if let Some((_, code)) = RC5.iter().find(|(n, _)| *n == name) {
            let sender = self.rc5.as_mut().ok_or("volume needs the RC5 link (--pin)");
            sender?.send(*code, self.repeat);
            return Ok("OK".into());
        }

        Err(format!("unknown command {name:?}"))
    }

    /// send an action: return the reply's last field if a reply
    /// arrives within the timeout, else OK — a late announcement
    /// is applied by the reader thread either way
    fn fire(&mut self, messages: &[&str]) -> String {
        match self.serial.send_all(messages) {
            Ok(Some(reply)) => {
                self.hub.apply_line(&reply);
                reply.rsplit(',').next().unwrap_or(&reply).to_string()
            }
            Ok(None) => "OK".into(),
            Err(err) => {
                serial::log(&format!(
                    "serial send #{} failed: {err}",
                    messages.join(" + #")
                ));
                "OK".into()
            }
        }
    }
}

// --- CLI ---

#[derive(Parser)]
#[command(
    name = "cxa-link",
    about = "Control a Cambridge Audio CXA61/CXA81: RC5 (GPIO) volume + serial (RS-232) everything else"
)]
struct Cli {
    /// GPIO pin for the RC5 link (BCM), required for volume
    #[arg(short, long)]
    pin: Option<u8>,

    /// serial device, e.g. /dev/ttyUSB0 (required)
    #[arg(short, long)]
    device: String,

    /// RC5 address
    #[arg(short, long, default_value_t = 16)]
    address: u8,

    /// RC5 repeat count for volume
    #[arg(short, long, default_value_t = 1)]
    repeat: u8,

    /// amplifier model (picks the input-source table)
    #[arg(short, long, default_value = "cxa61")]
    model: String,

    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Run an action: on off muteon muteoff sourcenext sourceprev
    /// sourceset <source> volup voldown
    Run { name: String, data: Option<String> },
    /// Print the live state (power mute source)
    State,
    /// Send a raw RC5 code
    Raw { code: u8 },
    /// Serve HTTP on the given port
    Serve {
        #[arg(long, default_value_t = 9696)]
        port: u16,
        /// don't announce the daemon over mDNS (_cxa-link._tcp)
        #[arg(long)]
        no_mdns: bool,
    },
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let cli = Cli::parse();
    let sources = MODELS
        .iter()
        .find(|(name, _)| *name == cli.model)
        .map(|(_, sources)| *sources)
        .ok_or(format!(
            "unknown model {:?} (available: {})",
            cli.model,
            MODELS
                .iter()
                .map(|(n, _)| *n)
                .collect::<Vec<_>>()
                .join(", ")
        ))?;
    let hub = Arc::new(Hub::new(sources, &cli.model));
    let serial = serial::SerialLink::open(&cli.device, {
        let hub = hub.clone();
        move |line| {
            hub.apply_line(&line);
        }
    })?;
    let mut amp = Amp {
        rc5: cli
            .pin
            .map(|pin| rc5::RC5Sender::new(pin, cli.address))
            .transpose()?,
        serial,
        sources,
        hub,
        repeat: cli.repeat,
    };
    amp.refresh_state();

    match cli.command {
        Command::Run { name, data } => println!("{}", amp.run(&name, data.as_deref())?),
        Command::State => println!("{}", amp.hub.snapshot_json()),
        Command::Raw { code } => {
            let sender = amp.rc5.as_mut().ok_or("raw needs the RC5 link (--pin)")?;
            sender.send(code, 1);
        }
        Command::Serve { port, no_mdns } => serve(amp, port, &cli.model, !no_mdns)?,
    }
    Ok(())
}

// --- HTTP ---

/// GET /state → live state as JSON (from the hub, no serial round trip)
/// GET /events → SSE stream, one `data:` event per state change
/// GET /?cmd=<action>&data=<source>&repeat=N → actions
///
/// actions: on off muteon muteoff sourcenext sourceprev
/// sourceset (data=<source>) volup voldown
fn serve(
    amp: Amp,
    port: u16,
    model: &str,
    announce: bool,
) -> Result<(), Box<dyn std::error::Error>> {
    let hub = amp.hub.clone();
    let amp = Arc::new(Mutex::new(amp));
    // from the environment, not a flag: flags show up in `ps`
    let token = std::env::var(TOKEN_ENV).ok().filter(|t| !t.is_empty());
    let app = AppState {
        hub: hub.clone(),
        commands: Arc::new(AmpCommands(amp.clone())),
        token,
    };

    tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()?
        .block_on(async move {
            // safety net: re-query the amp every 30 s
            let requery = amp.clone();
            tokio::spawn(async move {
                let mut ticker = tokio::time::interval_at(
                    tokio::time::Instant::now() + REQUERY_EVERY,
                    REQUERY_EVERY,
                );
                loop {
                    ticker.tick().await;
                    let amp = requery.clone();
                    let _ =
                        tokio::task::spawn_blocking(move || amp.lock().unwrap().refresh_state())
                            .await;
                }
            });

            // kept alive until the server stops; dropping it unregisters
            let _announcement = announce
                .then(|| mdns::announce(port, model, app.token.is_some()))
                .flatten();
            println!(
                "cxa-link serving on port {port} ({})",
                if app.token.is_some() {
                    "token required"
                } else {
                    "no token"
                }
            );
            let listener = tokio::net::TcpListener::bind(("0.0.0.0", port)).await?;
            axum::serve(listener, router(app)).await?;
            Ok::<(), std::io::Error>(())
        })?;
    Ok(())
}

/// everything the HTTP handlers need: the hub for state and an
/// executor for actions (a trait so tests can serve the router
/// without serial hardware)
#[derive(Clone)]
struct AppState {
    hub: Arc<Hub>,
    commands: Arc<dyn CommandExecutor>,
    /// when set, every request needs `Authorization: Bearer <token>`
    token: Option<String>,
}

/// environment variable holding the API token
const TOKEN_ENV: &str = "CXA_LINK_TOKEN";

/// rejects requests without the right bearer token before any handler
/// runs, so an unauthorised /events never starts streaming
async fn require_token(State(app): State<AppState>, request: Request, next: Next) -> Response {
    let Some(token) = app.token.as_deref() else {
        return next.run(request).await;
    };
    let given = request
        .headers()
        .get(header::AUTHORIZATION)
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.strip_prefix("Bearer "));
    match given {
        Some(given) if token_matches(token, given) => next.run(request).await,
        _ => {
            serial::log("http 401: missing or wrong token");
            (
                StatusCode::UNAUTHORIZED,
                [(header::WWW_AUTHENTICATE, "Bearer")],
                "unauthorized",
            )
                .into_response()
        }
    }
}

/// constant-time comparison: the time taken does not reveal how much of
/// the token was right
fn token_matches(expected: &str, given: &str) -> bool {
    let (expected, given) = (expected.as_bytes(), given.as_bytes());
    let mut diff = expected.len() ^ given.len();
    for (i, &byte) in expected.iter().enumerate() {
        diff |= usize::from(byte ^ given.get(i).copied().unwrap_or(!byte));
    }
    diff == 0
}

/// amp side of the cmd handler, called on blocking threads
trait CommandExecutor: Send + Sync + 'static {
    fn set_repeat(&self, repeat: u8);
    fn run(&self, cmd: &str, data: Option<&str>) -> Result<String, String>;
}

/// real executor: the Amp behind a std Mutex, touched only inside
/// spawn_blocking (serial sends block, RC5 busy-waits)
struct AmpCommands(Arc<Mutex<Amp>>);

impl CommandExecutor for AmpCommands {
    fn set_repeat(&self, repeat: u8) {
        self.0.lock().unwrap().repeat = repeat;
    }

    fn run(&self, cmd: &str, data: Option<&str>) -> Result<String, String> {
        self.0.lock().unwrap().run(cmd, data)
    }
}

/// /state and /events have their own routes; every other path
/// falls through to the cmd handler, as before
fn router(app: AppState) -> Router {
    Router::new()
        .route("/state", any(state_handler))
        .route("/events", any(events_handler))
        .fallback(cmd_handler)
        .layer(middleware::from_fn_with_state(app.clone(), require_token))
        .with_state(app)
}

async fn state_handler(State(app): State<AppState>) -> Response {
    serial::log("http /state");
    let body = app.hub.snapshot_json();
    serial::log(&format!("http /state -> {body}"));
    ([(header::CONTENT_TYPE, "application/json")], body).into_response()
}

async fn events_handler(State(app): State<AppState>) -> Response {
    serial::log("http /events");
    let (snapshot, events) = app.hub.subscribe();
    let mut response = Sse::new(event_stream(app.hub, snapshot, events))
        .keep_alive(KeepAlive::new().interval(PING_EVERY).text("ping"))
        .into_response();
    response
        .headers_mut()
        .insert(header::CACHE_CONTROL, HeaderValue::from_static("no-cache"));
    response
}

/// SSE stream: unnamed `data: <json>` events. The first one is the
/// snapshot from subscribe(); then one event per state change. A
/// receiver that lagged behind (more changes than the broadcast
/// ring holds) resyncs with the current snapshot instead of
/// failing; the stream ends only when the hub is gone.
fn event_stream(
    hub: Arc<Hub>,
    snapshot: String,
    events: broadcast::Receiver<String>,
) -> impl Stream<Item = Result<Event, Infallible>> {
    stream::once(async move { Ok(Event::default().data(snapshot)) }).chain(stream::unfold(
        (hub, events),
        |(hub, mut events)| async move {
            match events.recv().await {
                Ok(json) => Some((Ok(Event::default().data(json)), (hub, events))),
                Err(broadcast::error::RecvError::Lagged(_)) => Some((
                    Ok(Event::default().data(hub.snapshot_json())),
                    (hub, events),
                )),
                Err(broadcast::error::RecvError::Closed) => None,
            }
        },
    ))
}

async fn cmd_handler(uri: Uri, State(app): State<AppState>) -> String {
    serial::log(&format!("http {uri}"));
    let query = uri.query().unwrap_or("");
    let (mut cmd, mut data, mut repeat) = (None, None, None);
    for kv in query.split('&').filter_map(|kv| kv.split_once('=')) {
        match kv {
            ("cmd", v) => cmd = Some(v.to_string()),
            ("data", v) => data = Some(v.to_string()),
            ("repeat", v) => repeat = v.parse().ok(),
            _ => {}
        }
    }
    if let Some(r) = repeat {
        let commands = app.commands.clone();
        let _ = tokio::task::spawn_blocking(move || commands.set_repeat(r)).await;
    }
    match cmd.as_deref() {
        None => "usage: /state or /?cmd=<action>[&data=<source>][&repeat=N]".into(),
        Some("list") => "actions: on off muteon muteoff sourcenext sourceprev                              sourceset volup voldown — state: GET /state".into(),
        Some(cmd) => {
            let cmd = cmd.to_string();
            let commands = app.commands.clone();
            match tokio::task::spawn_blocking(move || commands.run(&cmd, data.as_deref())).await {
                Ok(Ok(result)) => format!("OK {result}"),
                Ok(Err(err)) => err,
                Err(err) => err.to_string(),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::body::{Body, BodyDataStream};
    use axum::http::Request;
    use tower::ServiceExt;

    const SOURCES: &[(&str, u8)] = &[("a1", 0), ("mp3", 10)];

    struct FakeCommands;

    impl CommandExecutor for FakeCommands {
        fn set_repeat(&self, _repeat: u8) {}

        fn run(&self, cmd: &str, _data: Option<&str>) -> Result<String, String> {
            match cmd {
                "known" => Ok("done".into()),
                other => Err(format!("unknown command {other:?}")),
            }
        }
    }

    fn test_app() -> AppState {
        AppState {
            hub: Arc::new(Hub::new(SOURCES, "cxa61")),
            commands: Arc::new(FakeCommands),
            token: None,
        }
    }

    async fn get(app: &AppState, uri: &str) -> Response {
        get_with(app, uri, None).await
    }

    async fn get_with(app: &AppState, uri: &str, authorization: Option<&str>) -> Response {
        let mut request = Request::builder().uri(uri);
        if let Some(value) = authorization {
            request = request.header(header::AUTHORIZATION, value);
        }
        router(app.clone())
            .oneshot(request.body(Body::empty()).unwrap())
            .await
            .unwrap()
    }

    #[tokio::test]
    async fn token_guards_every_path() {
        let app = AppState {
            token: Some("s3cret".into()),
            ..test_app()
        };
        for path in ["/state", "/events", "/?cmd=known", "/anything"] {
            for authorization in [
                None,
                Some("Bearer wrong"),
                Some("s3cret"),
                Some("Basic s3cret"),
            ] {
                let response = get_with(&app, path, authorization).await;
                assert_eq!(response.status(), 401, "{path} {authorization:?}");
                assert_eq!(response.headers()["www-authenticate"], "Bearer");
            }
        }
        for path in ["/state", "/?cmd=known"] {
            let response = get_with(&app, path, Some("Bearer s3cret")).await;
            assert_eq!(response.status(), 200, "{path}");
        }
        let response = get_with(&app, "/events", Some("Bearer s3cret")).await;
        assert_eq!(response.status(), 200);
        assert_eq!(response.headers()["content-type"], "text/event-stream");
    }

    #[tokio::test]
    async fn no_token_means_open() {
        let response = get(&test_app(), "/state").await;
        assert_eq!(response.status(), 200);
    }

    #[test]
    fn token_compare_is_exact() {
        assert!(token_matches("abc", "abc"));
        assert!(!token_matches("abc", "abd"));
        assert!(!token_matches("abc", "ab"));
        assert!(!token_matches("abc", "abcd"));
        assert!(!token_matches("abc", ""));
    }

    async fn body_text(body: Body) -> String {
        let bytes = axum::body::to_bytes(body, usize::MAX).await.unwrap();
        String::from_utf8(bytes.to_vec()).unwrap()
    }

    async fn chunk(events: &mut BodyDataStream) -> String {
        let bytes = events.next().await.unwrap().unwrap();
        String::from_utf8(bytes.to_vec()).unwrap()
    }

    #[tokio::test]
    async fn state_serves_hub_json() {
        let app = test_app();
        app.hub.apply_line("02,01,1");
        let response = get(&app, "/state").await;
        assert_eq!(response.headers()["content-type"], "application/json");
        assert_eq!(
            body_text(response.into_body()).await,
            app.hub.snapshot_json()
        );
    }

    #[tokio::test]
    async fn cmd_endpoint_bodies() {
        let app = test_app();
        assert_eq!(
            body_text(get(&app, "/?cmd=list").await.into_body()).await,
            "actions: on off muteon muteoff sourcenext sourceprev                              sourceset volup voldown — state: GET /state"
        );
        // every other path falls into the cmd handler, as before
        assert_eq!(
            body_text(get(&app, "/anything?cmd=list").await.into_body()).await,
            "actions: on off muteon muteoff sourcenext sourceprev                              sourceset volup voldown — state: GET /state"
        );
        assert_eq!(
            body_text(get(&app, "/?cmd=known").await.into_body()).await,
            "OK done"
        );
        assert_eq!(
            body_text(get(&app, "/?cmd=bogus").await.into_body()).await,
            "unknown command \"bogus\""
        );
        assert_eq!(
            body_text(get(&app, "/").await.into_body()).await,
            "usage: /state or /?cmd=<action>[&data=<source>][&repeat=N]"
        );
    }

    #[tokio::test]
    async fn events_stream_first_chunk_is_the_snapshot() {
        let app = test_app();
        app.hub.apply_line("02,01,1");
        let response = get(&app, "/events").await;
        assert_eq!(response.headers()["content-type"], "text/event-stream");
        let mut events = response.into_body().into_data_stream();
        let first = chunk(&mut events).await;
        assert_eq!(first, format!("data: {}\n\n", app.hub.snapshot_json()));
    }

    #[tokio::test]
    async fn events_follow_changes_and_stay_silent_on_no_op() {
        let app = test_app();
        let response = get(&app, "/events").await;
        let mut events = response.into_body().into_data_stream();
        let first = chunk(&mut events).await;
        assert_eq!(first, format!("data: {}\n\n", app.hub.snapshot_json()));
        app.hub.apply_line("02,01,1");
        let second = chunk(&mut events).await;
        assert_eq!(second, format!("data: {}\n\n", app.hub.snapshot_json()));
        // a no-op line broadcasts nothing (the next chunk would be
        // the 15 s keep-alive ping)
        app.hub.apply_line("02,01,1");
        let silent = tokio::time::timeout(Duration::from_millis(100), events.next()).await;
        assert!(silent.is_err());
    }

    #[tokio::test]
    async fn events_resync_with_snapshot_after_lag() {
        let app = test_app();
        let before = app.hub.snapshot_json();
        let response = get(&app, "/events").await;
        let mut events = response.into_body().into_data_stream();
        // more changes than the broadcast ring holds: the receiver
        // lags, and the next chunk is a fresh snapshot instead of
        // an error
        for i in 0..(state::EVENT_CAPACITY + 4) {
            app.hub
                .apply_line(if i % 2 == 0 { "02,01,1" } else { "02,01,0" });
        }
        let first = chunk(&mut events).await;
        assert_eq!(first, format!("data: {before}\n\n"));
        let resync = chunk(&mut events).await;
        assert_eq!(resync, format!("data: {}\n\n", app.hub.snapshot_json()));
        // the buffered tail replays after the resync and ends at
        // the current state
        let mut last = resync;
        for _ in 0..state::EVENT_CAPACITY {
            last = chunk(&mut events).await;
        }
        assert_eq!(last, format!("data: {}\n\n", app.hub.snapshot_json()));
    }
}
