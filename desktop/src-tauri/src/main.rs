#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

// Knowledge Distiller 桌面壳（Tauri 2）。
//
// 职责：
// 1. 启动本地 Python Worker（独立线程读取 ready 事件并持续排空 stdout/stderr）；
// 2. 导航主窗口到 http://127.0.0.1:<port>（同源托管前端与 API）；
// 3. 应用退出时终止并回收 Worker 子进程，避免僵尸进程或管道阻塞。

use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{mpsc, Mutex};
use std::time::Duration;
use tauri::Manager;

struct WorkerState(Mutex<Option<Child>>);

fn resolve_worker_dir(resource_dir: &Path) -> Option<PathBuf> {
    let candidates = [
        resource_dir.join("worker"),
        PathBuf::from("../../worker"),
        PathBuf::from("../worker"),
        PathBuf::from("worker"),
    ];
    candidates
        .into_iter()
        .find(|p| p.join("app").join("__main__.py").is_file())
}

/// 启动 Worker；等待 ready JSON 行（最多 15s）并持续排空 stdout/stderr 避免 BrokenPipe。
fn spawn_worker(worker_dir: &Path) -> Option<(Child, u16)> {
    let venv_py = worker_dir.join(".venv").join("Scripts").join("python.exe");
    let mut candidates: Vec<(String, Vec<&str>)> = Vec::new();
    if venv_py.is_file() {
        candidates.push((venv_py.to_string_lossy().into_owned(), vec!["-m", "app", "--port", "0", "--print-port"]));
    }
    candidates.push(("py".into(), vec!["-3", "-m", "app", "--port", "0", "--print-port"]));
    candidates.push(("python".into(), vec!["-m", "app", "--port", "0", "--print-port"]));

    for (program, args) in candidates {
        let mut child = match Command::new(&program)
            .args(&args)
            .current_dir(worker_dir)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
        {
            Ok(c) => c,
            Err(_) => continue,
        };

        let stdout = match child.stdout.take() {
            Some(s) => s,
            None => {
                let _ = child.kill();
                let _ = child.wait();
                continue;
            }
        };

        if let Some(stderr) = child.stderr.take() {
            std::thread::spawn(move || {
                let reader = BufReader::new(stderr);
                for line in reader.lines().flatten() {
                    eprintln!("[worker:err] {}", line);
                }
            });
        }

        let (tx, rx) = mpsc::channel::<u16>();
        std::thread::spawn(move || {
            let reader = BufReader::new(stdout);
            let mut sent = false;
            for line in reader.lines().flatten() {
                if !sent {
                    if let Ok(v) = serde_json::from_str::<serde_json::Value>(&line) {
                        if v.get("event").and_then(|e| e.as_str()) == Some("ready") {
                            if let Some(port) = v.get("port").and_then(|p| p.as_u64()) {
                                let _ = tx.send(port as u16);
                                sent = true;
                                continue;
                            }
                        }
                    }
                }
            }
        });

        match rx.recv_timeout(Duration::from_secs(15)) {
            Ok(port) => return Some((child, port)),
            Err(_) => {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
    None
}

fn shutdown_worker(app: &tauri::AppHandle) {
    if let Some(state) = app.try_state::<WorkerState>() {
        if let Ok(mut guard) = state.0.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

fn main() {
    let app = tauri::Builder::default()
        .manage(WorkerState(Mutex::new(None)))
        .setup(|app| {
            let resource_dir = app.path().resource_dir().unwrap_or_else(|_| PathBuf::from("."));
            if let Some(worker_dir) = resolve_worker_dir(&resource_dir) {
                match spawn_worker(&worker_dir) {
                    Some((child, port)) => {
                        if let Some(state) = app.try_state::<WorkerState>() {
                            if let Ok(mut guard) = state.0.lock() {
                                *guard = Some(child);
                            }
                        }
                        let url = format!("http://127.0.0.1:{}", port);
                        if let Some(win) = app.get_webview_window("main") {
                            if let Ok(parsed) = url.parse() {
                                let _ = win.navigate(parsed);
                            }
                        }
                    }
                    None => {
                        eprintln!("Worker 启动失败：请确认已安装 Python 与依赖（worker/requirements.txt）");
                    }
                }
            } else {
                eprintln!("未找到 worker 目录（期待 app/__main__.py）");
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                shutdown_worker(window.app_handle());
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|app_handle, event| {
        if let tauri::RunEvent::Exit = event {
            shutdown_worker(app_handle);
        }
    });
}
