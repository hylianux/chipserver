//! chipserver desktop: a window onto a chipserver (the web player, served by the server), or onto
//! one the app runs itself on 127.0.0.1 for music on this computer.
//!
//! The window starts on the launcher (../ui, the app's own files). Connecting to a server simply
//! navigates the window to that server's address; its pages get no access to the app (only the
//! launcher's capability allows the local-server commands). Server -> Switch server... comes back.

use std::fs;
use std::io::{Read, Seek, SeekFrom};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::{AppHandle, Manager, RunEvent, Url};

/// The bundled server while it runs: the process and its port.
struct LocalServer(Mutex<Option<(Child, u16)>>);

/// Where the launcher lives (tauri://localhost/ on Linux and macOS, http://tauri.localhost/ on Windows).
struct Launcher(Mutex<Option<Url>>);

/// The chipserver to run: $CHIPSERVER_BIN, the one bundled in the app's resources, or `chipserver`
/// on PATH (a development checkout: `uv tool install .` or a venv).
fn server_binary(app: &AppHandle) -> (PathBuf, Option<PathBuf>) {
    if let Ok(p) = std::env::var("CHIPSERVER_BIN") {
        return (PathBuf::from(p), None);
    }
    if let Ok(res) = app.path().resource_dir() {
        let dir = res.join("chipserver");
        let exe = dir.join(if cfg!(windows) { "chipserver.exe" } else { "chipserver" });
        if exe.is_file() {
            return (exe, Some(dir));
        }
    }
    (PathBuf::from("chipserver"), None)
}

fn free_port() -> std::io::Result<u16> {
    Ok(TcpListener::bind("127.0.0.1:0")?.local_addr()?.port())
}

fn toml_str(p: &Path) -> String {
    // TOML basic string: backslashes and quotes escaped (Windows paths)
    format!("\"{}\"", p.display().to_string().replace('\\', "\\\\").replace('"', "\\\""))
}

/// The local server's config: written once, then left alone so it can be edited by hand.
fn ensure_config(data: &Path) -> std::io::Result<PathBuf> {
    let cfg = data.join("chipserver.toml");
    if !cfg.exists() {
        // no helper paths: the bundled server finds its helpers next to itself
        let text = format!(
            "# chipserver run by the desktop app, for music on this computer.\n\
             # Listens on 127.0.0.1 only; with open = true anyone on this computer may use it.\n\
             data_dir = {}\n\n[server]\nopen = true\n",
            toml_str(&data.join("data"))
        );
        fs::write(&cfg, text)?;
    }
    Ok(cfg)
}

fn log_tail(path: &Path) -> String {
    let mut f = match fs::File::open(path) {
        Ok(f) => f,
        Err(_) => return String::new(),
    };
    let len = f.metadata().map(|m| m.len()).unwrap_or(0);
    let _ = f.seek(SeekFrom::Start(len.saturating_sub(1500)));
    let mut s = String::new();
    let _ = f.read_to_string(&mut s);
    s
}

fn start(app: &AppHandle) -> Result<String, String> {
    let state = app.state::<LocalServer>();
    let mut guard = state.0.lock().map_err(|e| e.to_string())?;
    if let Some((child, port)) = guard.as_mut() {
        if matches!(child.try_wait(), Ok(None)) {
            return Ok(format!("http://127.0.0.1:{port}/"));
        }
    }
    *guard = None;

    let data = app.path().app_data_dir().map_err(|e| e.to_string())?;
    fs::create_dir_all(&data).map_err(|e| format!("can't make {}: {e}", data.display()))?;
    let (exe, _) = server_binary(app);
    let cfg = ensure_config(&data).map_err(|e| e.to_string())?;
    // the same port as last time when it's free: the web player keeps its settings per address
    let port_file = data.join("port");
    let port = fs::read_to_string(&port_file).ok().and_then(|s| s.trim().parse::<u16>().ok())
        .filter(|p| TcpListener::bind(("127.0.0.1", *p)).is_ok())
        .map_or_else(|| free_port().map_err(|e| e.to_string()), Ok)?;
    let _ = fs::write(&port_file, port.to_string());
    let log_path = data.join("server.log");
    let log = fs::File::create(&log_path).map_err(|e| e.to_string())?;
    let mut cmd = Command::new(&exe);
    if let Ok(appdir) = std::env::var("APPDIR") {
        // in an AppImage, its launcher points these at the AppImage's own libraries, for the web
        // view; the server and the system ffmpeg it runs must use the system's
        for k in ["LD_LIBRARY_PATH", "LD_LIBRARY_PATH_ORIG", "LD_PRELOAD", "PYTHONHOME", "PYTHONPATH",
                  "GST_PLUGIN_SYSTEM_PATH", "GST_PLUGIN_SYSTEM_PATH_1_0", "GIO_MODULE_DIR",
                  "GDK_PIXBUF_MODULE_FILE", "GTK_PATH", "PERLLIB", "QT_PLUGIN_PATH"] {
            cmd.env_remove(k);
        }
        if let Ok(path) = std::env::var("PATH") {
            let kept: Vec<&str> = path.split(':').filter(|p| !p.is_empty() && !p.starts_with(&appdir)).collect();
            cmd.env("PATH", kept.join(":"));
        }
    }
    let mut child = cmd
        .arg("-c")
        .arg(&cfg)
        .args(["serve", "--host", "127.0.0.1", "--port", &port.to_string()])
        .env("CHIPSERVER_EXIT_WITH_PARENT", "1")      // and stop if the app dies without stopping us
        .stdin(Stdio::null())
        .stdout(log.try_clone().map_err(|e| e.to_string())?)
        .stderr(log)
        .spawn()
        .map_err(|e| format!("couldn't start {}: {e}", exe.display()))?;

    // ready when the port answers; give up after 45 s or if the server exits
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let t0 = Instant::now();
    loop {
        if TcpStream::connect_timeout(&addr, Duration::from_millis(200)).is_ok() {
            break;
        }
        if let Ok(Some(status)) = child.try_wait() {
            return Err(format!("the server stopped ({status}):\n{}", log_tail(&log_path)));
        }
        if t0.elapsed() > Duration::from_secs(45) {
            let _ = child.kill();
            return Err(format!("the server didn't start in 45 s:\n{}", log_tail(&log_path)));
        }
        std::thread::sleep(Duration::from_millis(150));
    }
    *guard = Some((child, port));
    Ok(format!("http://127.0.0.1:{port}/"))
}

fn stop(app: &AppHandle) {
    if let Ok(mut guard) = app.state::<LocalServer>().0.lock() {
        if let Some((mut child, _)) = guard.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

#[tauri::command]
async fn start_local_server(app: AppHandle) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || start(&app)).await.map_err(|e| e.to_string())?
}

#[tauri::command]
fn local_server_status(app: AppHandle) -> serde_json::Value {
    let data = app.path().app_data_dir().ok();
    let (exe, bundled) = server_binary(&app);
    let running = app.state::<LocalServer>().0.lock().ok().and_then(|mut g| {
        g.as_mut().and_then(|(child, port)| matches!(child.try_wait(), Ok(None)).then_some(*port))
    });
    serde_json::json!({
        "running": running.map(|p| format!("http://127.0.0.1:{p}/")),
        "data_dir": data.map(|d| d.display().to_string()),
        "binary": exe.display().to_string(),
        "bundled": bundled.is_some(),
    })
}

#[tauri::command]
fn stop_local_server(app: AppHandle) {
    stop(&app);
}

fn open_url(app: &AppHandle, url: &str) {
    match (Url::parse(url), app.get_webview_window("main")) {
        (Ok(u), Some(win)) => {
            let _ = win.navigate(u);
        }
        (Err(e), _) => eprintln!("not an address: {url}: {e}"),
        _ => {}
    }
}

fn go_to_launcher(app: &AppHandle) {
    let url = app.state::<Launcher>().0.lock().ok().and_then(|g| g.clone());
    if let (Some(mut url), Some(win)) = (url, app.get_webview_window("main")) {
        url.set_fragment(Some("switch"));       // the launcher doesn't auto-connect after this
        let _ = win.navigate(url);
    }
}

pub fn run() {
    tauri::Builder::default()
        .manage(LocalServer(Mutex::new(None)))
        .manage(Launcher(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![start_local_server, local_server_status, stop_local_server])
        .setup(|app| {
            if let Some(win) = app.get_webview_window("main") {
                if let Ok(url) = win.url() {
                    *app.state::<Launcher>().0.lock().unwrap() = Some(url);
                }
            }
            let switch = MenuItem::with_id(app, "switch", "Switch server…", true, Some("CmdOrCtrl+Shift+S"))?;
            let reload = MenuItem::with_id(app, "reload", "Reload", true, Some("CmdOrCtrl+R"))?;
            let server = Submenu::with_items(app, "Server", true, &[
                &switch, &reload, &PredefinedMenuItem::separator(app)?, &PredefinedMenuItem::quit(app, None)?,
            ])?;
            let edit = Submenu::with_items(app, "Edit", true, &[
                &PredefinedMenuItem::undo(app, None)?, &PredefinedMenuItem::redo(app, None)?,
                &PredefinedMenuItem::separator(app)?,
                &PredefinedMenuItem::cut(app, None)?, &PredefinedMenuItem::copy(app, None)?,
                &PredefinedMenuItem::paste(app, None)?, &PredefinedMenuItem::select_all(app, None)?,
            ])?;
            let view = Submenu::with_items(app, "View", true, &[&PredefinedMenuItem::fullscreen(app, None)?])?;
            app.set_menu(Menu::with_items(app, &[&server, &edit, &view])?)?;
            // chipserver-desktop --local | --server <address>: skip the launcher
            let args: Vec<String> = std::env::args().collect();
            let handle = app.handle().clone();
            if args.iter().any(|a| a == "--local") {
                std::thread::spawn(move || match start(&handle) {
                    Ok(url) => open_url(&handle, &url),
                    Err(e) => eprintln!("local server: {e}"),
                });
            } else if let Some(i) = args.iter().position(|a| a == "--server") {
                if let Some(url) = args.get(i + 1) {
                    open_url(&handle, url);
                }
            }
            app.on_menu_event(|app, event| match event.id().as_ref() {
                "switch" => go_to_launcher(app),
                "reload" => {
                    if let Some(win) = app.get_webview_window("main") {
                        let _ = win.eval("location.reload()");
                    }
                }
                _ => {}
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building the app")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                stop(app);
            }
        });
}
