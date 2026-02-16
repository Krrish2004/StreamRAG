//! StreamRAG native parser daemon for Rust, C, and C++ files.
//!
//! Listens on a Unix domain socket, reads length-prefixed msgpack frames,
//! and dispatches parse requests by file extension.

mod c_parser;
mod cpp_parser;
mod rust_parser;

use std::env;
use std::path::{Path, PathBuf};
use std::process;
use std::sync::Arc;

use rmpv::Value;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::UnixListener;
use tokio::signal::unix::{signal, SignalKind};
use tokio::sync::Notify;

// ---------------------------------------------------------------------------
// CLI arg parsing
// ---------------------------------------------------------------------------

struct Config {
    socket_path: PathBuf,
}

fn parse_args() -> Config {
    let args: Vec<String> = env::args().collect();
    let socket_idx = args.iter().position(|a| a == "--socket");
    match socket_idx {
        Some(i) if i + 1 < args.len() => Config {
            socket_path: PathBuf::from(&args[i + 1]),
        },
        _ => {
            eprintln!("Usage: streamrag-parser --socket <path>");
            process::exit(1);
        }
    }
}

// ---------------------------------------------------------------------------
// PID file helpers
// ---------------------------------------------------------------------------

fn pid_path(socket_path: &Path) -> PathBuf {
    let s = socket_path.to_string_lossy().replace(".sock", ".pid");
    PathBuf::from(s)
}

fn write_pid_file(path: &Path) {
    let pid = process::id();
    if let Err(e) = std::fs::write(path, pid.to_string()) {
        eprintln!("Warning: failed to write PID file {:?}: {}", path, e);
    }
}

fn cleanup_files(socket_path: &Path) {
    let _ = std::fs::remove_file(socket_path);
    let _ = std::fs::remove_file(pid_path(socket_path));
}

// ---------------------------------------------------------------------------
// Msgpack framing helpers
// ---------------------------------------------------------------------------

/// Read exactly `n` bytes from `buf`, returning the consumed slice.
/// Returns `None` if the buffer doesn't have enough data yet.
fn try_read_frame(buf: &[u8]) -> Option<(Value, usize)> {
    if buf.len() < 4 {
        return None;
    }
    let payload_len =
        u32::from_be_bytes([buf[0], buf[1], buf[2], buf[3]]) as usize;
    let total = 4 + payload_len;
    if buf.len() < total {
        return None;
    }
    let payload = &buf[4..total];
    match rmpv::decode::read_value(&mut &payload[..]) {
        Ok(val) => Some((val, total)),
        Err(_) => {
            // Return an error value so the caller can respond with an error.
            let err = Value::Map(vec![
                (Value::from("ok"), Value::from(false)),
                (
                    Value::from("error"),
                    Value::from("Failed to decode msgpack payload"),
                ),
            ]);
            Some((err, total))
        }
    }
}

fn encode_response(value: &Value) -> Vec<u8> {
    let mut payload = Vec::new();
    rmpv::encode::write_value(&mut payload, value)
        .expect("failed to encode msgpack response");
    let len = payload.len() as u32;
    let mut frame = Vec::with_capacity(4 + payload.len());
    frame.extend_from_slice(&len.to_be_bytes());
    frame.extend_from_slice(&payload);
    frame
}

// ---------------------------------------------------------------------------
// Request handling
// ---------------------------------------------------------------------------

fn get_str<'a>(map: &'a [(Value, Value)], key: &str) -> Option<&'a str> {
    map.iter().find_map(|(k, v)| {
        if k.as_str() == Some(key) {
            v.as_str()
        } else {
            None
        }
    })
}

/// Extract a string value from the map, handling both msgpack String and Binary types.
/// Python's msgpack may encode strings as binary (bytes), so we handle both.
fn get_string_or_bin(map: &[(Value, Value)], key: &str) -> Option<String> {
    map.iter().find_map(|(k, v)| {
        if k.as_str() == Some(key) {
            match v {
                Value::String(s) => s.as_str().map(|s| s.to_string()),
                Value::Binary(b) => String::from_utf8(b.clone()).ok(),
                _ => None,
            }
        } else {
            None
        }
    })
}

fn handle_request(request: &Value) -> (Value, bool) {
    let map = match request.as_map() {
        Some(m) => m,
        None => {
            return (
                Value::Map(vec![
                    (Value::from("ok"), Value::from(false)),
                    (
                        Value::from("error"),
                        Value::from("Request must be a msgpack map"),
                    ),
                ]),
                false,
            );
        }
    };

    let action = get_str(map, "action").unwrap_or("");

    match action {
        "ping" => (
            Value::Map(vec![(Value::from("ok"), Value::from(true))]),
            false,
        ),

        "shutdown" => (
            Value::Map(vec![(Value::from("ok"), Value::from(true))]),
            true, // signal shutdown
        ),

        "parse" => {
            let file_path = get_str(map, "file_path").unwrap_or("");
            let response = handle_parse(file_path, map);
            (response, false)
        }

        _ => (
            Value::Map(vec![
                (Value::from("ok"), Value::from(false)),
                (
                    Value::from("error"),
                    Value::from(format!("Unknown action: {}", action)),
                ),
            ]),
            false,
        ),
    }
}

fn handle_parse(file_path: &str, map: &[(Value, Value)]) -> Value {
    let ext = Path::new(file_path)
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("");

    match ext {
        "rs" => {
            let source = match get_string_or_bin(map, "source") {
                Some(s) => s,
                None => {
                    return Value::Map(vec![
                        (Value::from("ok"), Value::from(false)),
                        (
                            Value::from("error"),
                            Value::from("Missing 'source' field in parse request"),
                        ),
                    ]);
                }
            };
            rust_parser::parse_rust(&source, file_path)
        }
        "c" => {
            let source = match get_string_or_bin(map, "source") {
                Some(s) => s,
                None => {
                    return Value::Map(vec![
                        (Value::from("ok"), Value::from(false)),
                        (
                            Value::from("error"),
                            Value::from("Missing 'source' field in parse request"),
                        ),
                    ]);
                }
            };
            c_parser::parse_c(&source, file_path)
        }
        "cpp" | "cc" | "cxx" | "hpp" | "hh" | "hxx" | "h" => {
            let source = match get_string_or_bin(map, "source") {
                Some(s) => s,
                None => {
                    return Value::Map(vec![
                        (Value::from("ok"), Value::from(false)),
                        (
                            Value::from("error"),
                            Value::from("Missing 'source' field in parse request"),
                        ),
                    ]);
                }
            };
            cpp_parser::parse_cpp(&source, file_path)
        }
        _ => Value::Map(vec![
            (Value::from("ok"), Value::from(false)),
            (
                Value::from("error"),
                Value::from(format!(
                    "Unsupported file extension: .{}",
                    ext
                )),
            ),
        ]),
    }
}


// ---------------------------------------------------------------------------
// Connection handler
// ---------------------------------------------------------------------------

async fn handle_connection(
    stream: tokio::net::UnixStream,
    shutdown: Arc<Notify>,
) {
    let (mut reader, mut writer) = stream.into_split();
    let mut buf = Vec::with_capacity(8192);
    let mut tmp = [0u8; 8192];

    loop {
        // Read data from the socket
        let n = match reader.read(&mut tmp).await {
            Ok(0) => break, // Connection closed
            Ok(n) => n,
            Err(e) => {
                eprintln!("Read error: {}", e);
                break;
            }
        };

        buf.extend_from_slice(&tmp[..n]);

        // Process all complete frames in the buffer
        while let Some((request, consumed)) = try_read_frame(&buf) {
            buf.drain(..consumed);

            let (response, should_shutdown) = handle_request(&request);
            let frame = encode_response(&response);

            if let Err(e) = writer.write_all(&frame).await {
                eprintln!("Write error: {}", e);
                return;
            }

            if should_shutdown {
                // Notify the main loop to shut down
                shutdown.notify_one();
                return;
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------

#[tokio::main]
async fn main() {
    let config = parse_args();
    let socket_path = &config.socket_path;

    // Clean up stale socket file
    if socket_path.exists() {
        let _ = std::fs::remove_file(socket_path);
    }

    // Bind the Unix domain socket listener
    let listener = match UnixListener::bind(socket_path) {
        Ok(l) => l,
        Err(e) => {
            eprintln!(
                "Failed to bind Unix socket at {:?}: {}",
                socket_path, e
            );
            process::exit(1);
        }
    };

    // Write PID file
    let pid_file = pid_path(socket_path);
    write_pid_file(&pid_file);

    eprintln!(
        "Rust parser daemon listening on {:?} (pid: {})",
        socket_path,
        process::id()
    );

    // Shutdown coordination
    let shutdown = Arc::new(Notify::new());

    // Spawn signal handlers
    let socket_path_clone = socket_path.clone();
    tokio::spawn(async move {
        let mut sigterm =
            signal(SignalKind::terminate()).expect("failed to register SIGTERM");
        let mut sigint =
            signal(SignalKind::interrupt()).expect("failed to register SIGINT");

        tokio::select! {
            _ = sigterm.recv() => {
                eprintln!("Received SIGTERM, shutting down");
            }
            _ = sigint.recv() => {
                eprintln!("Received SIGINT, shutting down");
            }
        }

        cleanup_files(&socket_path_clone);
        process::exit(0);
    });

    // Accept loop
    let shutdown_accept = shutdown.clone();
    let socket_path_for_cleanup = socket_path.clone();
    tokio::select! {
        _ = async {
            loop {
                match listener.accept().await {
                    Ok((stream, _addr)) => {
                        let shutdown_conn = shutdown.clone();
                        tokio::spawn(handle_connection(stream, shutdown_conn));
                    }
                    Err(e) => {
                        eprintln!("Accept error: {}", e);
                    }
                }
            }
        } => {}
        _ = shutdown_accept.notified() => {
            eprintln!("Shutdown requested, cleaning up");
        }
    }

    cleanup_files(&socket_path_for_cleanup);
}
