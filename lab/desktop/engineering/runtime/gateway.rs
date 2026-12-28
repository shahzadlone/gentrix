//! Run `gateway [--port PORT]` beside phone.sock, root.pem, host.{key,pem}
//! and the enrolled phone.pem. Only loopback is supported. The first stdout
//! line gives the origin. Create phone.revoked to deny even warm connections.
//! --lab-rtt-ms and --lab-cut-after-verified are opt-in proof controls only.

use openssl::hash::{DigestBytes, MessageDigest};
use openssl::ssl::{SslAcceptor, SslFiletype, SslMethod, SslVerifyMode, SslVersion};
use openssl::x509::X509;
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::error::Error;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::sync::{Arc, mpsc};
use std::thread;
use std::time::{Duration, Instant};

const PAGE: &str = include_str!("../slice/phone.html");
const TIMEOUT: Duration = Duration::from_secs(10);
type Result<T, E = Box<dyn Error>> = std::result::Result<T, E>;

// Decode before forwarding, then encode a single canonical line. No client
// selection of space, session, shell or socket; no pass-through JSON either way.
#[derive(Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
enum Choice {
    Once,
    Deny,
}

#[derive(Deserialize, Serialize)]
#[serde(tag = "op", rename_all = "lowercase", deny_unknown_fields)]
enum Request {
    State {},
    Lookup {
        question: String,
    },
    Decide {
        question: String,
        fingerprint: String,
        choice: Choice,
    },
}

impl Request {
    fn operation(&self) -> Option<&'static str> {
        let hex = |s: &str, n| s.len() == n && s.bytes().all(|c| c.is_ascii_hexdigit());
        match self {
            Self::State {} => Some("state"),
            Self::Lookup { question } if hex(question, 32) => Some("lookup"),
            Self::Decide {
                question,
                fingerprint,
                ..
            } if hex(question, 32) && hex(fingerprint, 64) => Some("decide"),
            _ => None,
        }
    }
}

#[derive(Deserialize, Serialize)]
struct Review {
    result: String,
    phase: String,
    parked: bool,
    word: String,
    fingerprint: String,
    question: String,
    sha: String,
}

fn dispatch(request: &Request) -> Result<Review> {
    let mut socket = UnixStream::connect("phone.sock")?;
    socket.set_read_timeout(Some(TIMEOUT))?;
    socket.set_write_timeout(Some(TIMEOUT))?;
    let mut packet = serde_json::to_vec(request)?;
    packet.push(b'\n');
    socket.write_all(&packet)?;
    packet.clear();
    BufReader::new(socket)
        .take(8192)
        .read_until(b'\n', &mut packet)?;
    if !packet.ends_with(b"\n") {
        return Err("incomplete review reply".into());
    }
    Ok(serde_json::from_slice(&packet)?)
}

struct Gateway {
    tls: SslAcceptor,
    pin: DigestBytes,
    origin: String,
    half_delay: Duration,
    cut: bool,
}

fn reply(
    out: &mut impl Write,
    status: &str,
    mime: &str,
    body: &[u8],
    close: bool,
) -> io::Result<()> {
    let connection = if close { "close" } else { "keep-alive" };
    let headers = format!(
        "HTTP/1.1 {status}\r\nContent-Type: {mime}\r\nContent-Length: {}\r\n\
         Cache-Control: no-store\r\nConnection: {connection}\r\nX-Frame-Options: DENY\r\n\
         X-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\n\r\n",
        body.len()
    );
    out.write_all(headers.as_bytes())?;
    out.write_all(body)
}

fn reject(out: &mut impl Write, status: &str) -> Result<()> {
    Ok(reply(out, status, "text/plain", b"", true)?)
}

impl Gateway {
    fn serve(&self, socket: impl Read + Write, channel: usize) -> Result<()> {
        // Missing/invalid certificates and abandoned browser preconnects stop here.
        let Ok(stream) = self.tls.accept(socket) else {
            return Ok(());
        };
        let peer = stream.ssl().peer_certificate().ok_or("no certificate")?;
        let enrolled = peer.digest(MessageDigest::sha256())?.as_ref() == self.pin.as_ref();
        let mut reader = BufReader::new(stream);
        let mut raw = Vec::new();
        loop {
            raw.clear();
            let mut head = reader.by_ref().take(8192);
            while !raw.ends_with(b"\r\n\r\n") {
                if head.read_until(b'\n', &mut raw)? == 0 {
                    return Ok(());
                }
            }
            let mut fields = [httparse::EMPTY_HEADER; 48];
            let mut req = httparse::Request::new(&mut fields);
            if req.parse(&raw)? != httparse::Status::Complete(raw.len()) || req.version != Some(1) {
                return reject(reader.get_mut(), "400 Bad Request");
            }
            let header = |name: &str| {
                let mut matches = req
                    .headers
                    .iter()
                    .filter(|h| h.name.eq_ignore_ascii_case(name));
                let value = matches.next().map(|h| h.value);
                if matches.next().is_some() {
                    None
                } else {
                    value
                }
            };
            let forbidden = req.headers.iter().any(|h| {
                h.name.eq_ignore_ascii_case("transfer-encoding")
                    || h.name.eq_ignore_ascii_case("expect")
            });
            if !enrolled
                || Path::new("phone.revoked").try_exists()?
                || forbidden
                || header("host") != Some(self.origin[8..].as_bytes())
            {
                return reject(reader.get_mut(), "403 Forbidden");
            }
            let close = header("connection").is_some_and(|s| s.eq_ignore_ascii_case(b"close"));
            if req.method == Some("GET")
                && req.path == Some("/")
                && !req
                    .headers
                    .iter()
                    .any(|h| h.name.eq_ignore_ascii_case("content-length"))
            {
                reply(
                    reader.get_mut(),
                    "200 OK",
                    "text/html; charset=utf-8",
                    PAGE.as_bytes(),
                    close,
                )?;
            } else {
                if req.method != Some("POST")
                    || req.path != Some("/api")
                    || header("origin") != Some(self.origin.as_bytes())
                    || header("content-type") != Some(b"application/json")
                {
                    return reject(reader.get_mut(), "403 Forbidden");
                }
                let length = header("content-length")
                    .filter(|v| v.len() <= 4 && v.iter().all(u8::is_ascii_digit))
                    .and_then(|v| std::str::from_utf8(v).ok()?.parse::<usize>().ok());
                let Some(length @ 1..=1024) = length else {
                    return reject(reader.get_mut(), "413 Content Too Large");
                };
                let mut body = [0u8; 1024];
                reader.read_exact(&mut body[..length])?;
                let Ok(request) = serde_json::from_slice::<Request>(&body[..length]) else {
                    return reject(reader.get_mut(), "400 Bad Request");
                };
                let Some(op) = request.operation() else {
                    return reject(reader.get_mut(), "400 Bad Request");
                };
                // Revocation may have occurred while waiting for the body.
                if Path::new("phone.revoked").try_exists()? {
                    return reject(reader.get_mut(), "403 Forbidden");
                }
                let start = Instant::now();
                let state = dispatch(&request)?;
                let cut = self.cut
                    && op == "decide"
                    && state.phase == "verified"
                    && matches!(state.result.as_str(), "ok" | "saved");
                let fetch = header("x-fetch-id").and_then(|v| std::str::from_utf8(v).ok());
                println!(
                    "{}",
                    json!({
                        "channel": channel, "tls": reader.get_ref().ssl().version_str(),
                        "op": op, "fetch": fetch,
                        "question": state.question, "result": state.result, "phase": state.phase,
                        "native_ms": start.elapsed().as_millis(), "cut": cut
                    })
                );
                if cut {
                    // Terminate this process only. Not one byte of the decision
                    // response enters TLS, even on a reused browser connection.
                    io::stdout().flush()?;
                    // SAFETY: raise takes only a valid signal number and targets this process.
                    unsafe { libc::raise(libc::SIGKILL) };
                    return Err("SIGKILL failed".into());
                }
                reply(
                    reader.get_mut(),
                    "200 OK",
                    "application/json",
                    &serde_json::to_vec(&state)?,
                    close,
                )?;
            }
            if close {
                return Ok(());
            }
        }
    }

    fn connect(&self, socket: TcpStream, channel: usize) -> Result<()> {
        socket.set_nodelay(true)?;
        socket.set_read_timeout(Some(TIMEOUT))?;
        socket.set_write_timeout(Some(TIMEOUT))?;
        if self.half_delay.is_zero() {
            return self.serve(socket, channel);
        }
        // Proof only. Delay the actual encrypted stream (including handshakes)
        // in both directions, not TCP establishment, loss, bandwidth or radio.
        let (inner, relay) = UnixStream::pair()?;
        inner.set_read_timeout(Some(TIMEOUT))?;
        inner.set_write_timeout(Some(TIMEOUT))?;
        relay.set_write_timeout(Some(TIMEOUT))?;
        thread::scope(|scope| {
            scope.spawn(|| {
                delay(&socket, &relay, self.half_delay);
                let _ = relay.shutdown(Shutdown::Write);
            });
            scope.spawn(|| {
                delay(&relay, &socket, self.half_delay);
                let _ = socket.shutdown(Shutdown::Both);
            });
            self.serve(inner, channel)
        })
    }
}

// A bounded queue lets consecutive TLS records travel concurrently. Sleeping
// once per read without this queue would charge a whole hop per buffer.
fn delay(mut input: impl Read + Send, mut output: impl Write, latency: Duration) {
    let (send, receive) = mpsc::sync_channel(8);
    thread::scope(|scope| {
        scope.spawn(move || {
            let mut buffer = [0; 16384];
            while let Ok(n) = input.read(&mut buffer) {
                if n == 0
                    || send
                        .send((Instant::now() + latency, buffer[..n].to_vec()))
                        .is_err()
                {
                    break;
                }
            }
        });
        for (due, bytes) in receive {
            thread::sleep(due.saturating_duration_since(Instant::now()));
            if output.write_all(&bytes).is_err() {
                break;
            }
        }
    });
}

fn main() -> Result<()> {
    let mut args = std::env::args().skip(1);
    let mut port: u16 = 0;
    let mut rtt: u64 = 0;
    let mut cut = false;
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--port" => port = args.next().ok_or("missing port")?.parse()?,
            "--lab-rtt-ms" => rtt = args.next().ok_or("missing delay")?.parse()?,
            "--lab-cut-after-verified" => cut = true,
            _ => return Err("unknown gateway argument".into()),
        }
    }
    if rtt > 2000 {
        return Err("lab RTT must be 0..2000 ms".into());
    }
    let mut tls = SslAcceptor::mozilla_intermediate_v5(SslMethod::tls())?;
    tls.set_min_proto_version(Some(SslVersion::TLS1_3))?;
    tls.set_ca_file("root.pem")?;
    tls.set_verify(SslVerifyMode::PEER | SslVerifyMode::FAIL_IF_NO_PEER_CERT);
    tls.set_certificate_file("host.pem", SslFiletype::PEM)?;
    tls.set_private_key_file("host.key", SslFiletype::PEM)?;
    tls.check_private_key()?;
    let phone = X509::from_pem(&std::fs::read("phone.pem")?)?;
    let listener = TcpListener::bind(("127.0.0.1", port))?;
    let server = Arc::new(Gateway {
        tls: tls.build(),
        pin: phone.digest(MessageDigest::sha256())?,
        origin: format!("https://{}", listener.local_addr()?),
        half_delay: Duration::from_micros(500 * rtt),
        cut,
    });
    println!("{}", json!({"url": server.origin, "delay_ms": rtt}));
    io::stdout().flush()?;
    for (channel, incoming) in listener.incoming().enumerate() {
        let socket = incoming?;
        if Arc::strong_count(&server) > 16 {
            continue;
        }
        let server = server.clone();
        thread::spawn(move || {
            if let Err(error) = server.connect(socket, channel) {
                eprintln!("gateway connection {channel}: {error}");
            }
        });
    }
    Ok(())
}
