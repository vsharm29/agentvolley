// No console window behind the widget.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod jobs;

use serde_json::{json, Value};
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::Duration;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{Manager, Monitor, PhysicalPosition, PhysicalSize, State, WebviewWindow};

/// Sizes in logical pixels.
const SMALL: (f64, f64) = (120.0, 94.0);
const BIG: (f64, f64) = (372.0, 190.0);
const FROM_RIGHT: f64 = 24.0;

/// Where the person wants the widget.
#[derive(Default)]
struct Spot {
    dragged: bool,
    /// Bottom right corner of the small widget, while the big one had to move to fit on the screen.
    corner: Option<(i32, i32)>,
}

#[derive(Default)]
struct Shared {
    reader: Mutex<jobs::Reader>,
    spot: Mutex<Spot>,
}

fn lock<T>(value: &Mutex<T>) -> MutexGuard<'_, T> {
    value.lock().unwrap_or_else(PoisonError::into_inner)
}

#[tauri::command(async)]
fn snapshot(shared: State<'_, Shared>) -> Value {
    jobs::home().map_or_else(|| json!({ "now": 0, "jobs": [], "limits": {} }), |home| lock(&shared.reader).snapshot(&home))
}

/// Changes size around the bottom right corner, so that the characters stay where the person put them.
#[tauri::command]
fn layout(window: WebviewWindow, shared: State<'_, Shared>, size: &str) -> tauri::Result<()> {
    let (width, height) = match size {
        "small" => SMALL,
        "big" => BIG,
        _ => return window.hide(),
    };
    let scale = window.scale_factor()?;
    let (place, old) = (window.outer_position()?, window.outer_size()?);
    let new = PhysicalSize::new((width * scale).round() as u32, (height * scale).round() as u32);
    if new != old {
        let mut spot = lock(&shared.spot);
        let now = (place.x + old.width as i32, place.y + old.height as i32);
        let corner = spot.corner.take().unwrap_or(now);
        let (mut x, mut y) = (corner.0 - new.width as i32, corner.1 - new.height as i32);
        if size == "big" {
            if let Some(screen) = window.current_monitor()? {
                let area = screen.work_area();
                (x, y) = (x.max(area.position.x), y.max(area.position.y));
            }
            spot.corner = Some(corner);
        }
        // Never larger than it has to be on the way, so that it does not touch another screen.
        if new.width > old.width {
            window.set_position(PhysicalPosition::new(x, y))?;
            window.set_size(new)?;
        } else {
            window.set_size(new)?;
            window.set_position(PhysicalPosition::new(x, y))?;
        }
    }
    window.show()
}

#[tauri::command]
fn drag(window: WebviewWindow, shared: State<'_, Shared>) -> tauri::Result<()> {
    *lock(&shared.spot) = Spot { dragged: true, corner: None };
    window.start_dragging()
}

/// Bottom right, standing on the taskbar.
fn put_in_corner(window: &WebviewWindow) -> tauri::Result<()> {
    let Some(monitor) = window.primary_monitor()? else { return Ok(()) };
    let (scale, area) = (monitor.scale_factor(), monitor.work_area());
    // On a screen with another scale the window gets another size: move it there first, then measure.
    for _ in 0..2 {
        let size = window.outer_size()?;
        let x = area.position.x + area.size.width as i32 - size.width as i32 - (FROM_RIGHT * scale) as i32;
        let y = area.position.y + area.size.height as i32 - size.height as i32;
        window.set_position(PhysicalPosition::new(x, y))?;
    }
    *lock(&window.state::<Shared>().spot) = Spot::default();
    Ok(())
}

type Area = (i32, i32, i32, i32);

fn areas(window: &WebviewWindow) -> tauri::Result<Vec<Area>> {
    let area = |screen: &Monitor| {
        let area = screen.work_area();
        (area.position.x, area.position.y, area.position.x + area.size.width as i32, area.position.y + area.size.height as i32)
    };
    Ok(window.available_monitors()?.iter().map(area).collect())
}

/// After a screen was unplugged or the taskbar moved: back to the corner, unless the person chose a place that still exists.
fn follow_screens(window: &WebviewWindow, screens: &[Area]) -> tauri::Result<()> {
    let (place, size) = (window.outer_position()?, window.outer_size()?);
    let (x, y) = (place.x + size.width as i32 / 2, place.y + size.height as i32 / 2);
    let visible = screens.iter().any(|&(left, top, right, bottom)| x >= left && x < right && y >= top && y < bottom);
    if visible && lock(&window.state::<Shared>().spot).dragged {
        return Ok(());
    }
    put_in_corner(window)
}

/// Is there something to click at this place in the window? In logical pixels, `width` tells small from big.
fn is_solid(x: f64, y: f64, width: f64) -> bool {
    let inside = |left, top, right, bottom| x >= left && x < right && y >= top && y < bottom;
    if width < BIG.0 - 1.0 {
        return inside(0.0, 8.0, SMALL.0, SMALL.1);
    }
    let (characters, words) = (inside(196.0, 26.0, BIG.0, BIG.1), inside(6.0, 45.0, 206.0, 138.0));
    characters || words
}

/// Asks for the mouse only while the window is visible.
fn mouse_if_visible<T, E>(visible: Result<bool, E>, mouse: impl FnOnce() -> Result<T, E>) -> Result<Option<T>, E> {
    if !visible? {
        return Ok(None);
    }
    mouse().map(Some)
}

/// Lets clicks on the empty parts of the window through to whatever is behind it, and notices when the screens change.
fn watch(window: WebviewWindow) {
    let mut through = false;
    let mut still = (0.0, 0.0);
    let mut screens = areas(&window).unwrap_or_default();
    let mut look = move |turn: u32| -> tauri::Result<()> {
        if turn % 50 == 0 {
            let now = areas(&window)?;
            if now != screens && !now.is_empty() {
                follow_screens(&window, &now)?;
                screens = now;
            }
        }
        let Some(mouse) = mouse_if_visible(window.is_visible(), || window.cursor_position())? else {
            return Ok(());
        };
        // A still mouse needs a look only now and then, for when the widget itself changes size.
        if (mouse.x, mouse.y) == still && turn % 5 != 0 {
            return Ok(());
        }
        still = (mouse.x, mouse.y);
        let scale = window.scale_factor()?;
        let (place, size) = (window.outer_position()?, window.outer_size()?);
        let (x, y) = ((mouse.x - place.x as f64) / scale, (mouse.y - place.y as f64) / scale);
        let empty = !is_solid(x, y, size.width as f64 / scale);
        if empty != through {
            window.set_ignore_cursor_events(empty)?;
            through = empty;
        }
        Ok(())
    };
    std::thread::spawn(move || {
        for turn in (0..50).cycle() {
            let _ = look(turn);
            std::thread::sleep(Duration::from_millis(100));
        }
    });
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = put_in_corner(&window);
            }
        }))
        .manage(Shared::default())
        .invoke_handler(tauri::generate_handler![snapshot, layout, drag])
        .setup(|app| {
            let corner = MenuItem::with_id(app, "corner", "Back to the corner", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let mut tray = TrayIconBuilder::new()
                .tooltip("AgentVolley")
                .menu(&Menu::with_items(app, &[&corner, &quit])?)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "corner" => {
                        if let Some(window) = app.get_webview_window("main") {
                            let _ = put_in_corner(&window);
                        }
                    }
                    "quit" => app.exit(0),
                    _ => {}
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;
            if let Some(window) = app.get_webview_window("main") {
                put_in_corner(&window)?;
                watch(window);
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("the widget could not start");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_characters_and_words_catch_clicks() {
        assert!(is_solid(90.0, 70.0, SMALL.0));
        assert!(!is_solid(-1.0, 70.0, SMALL.0));
        assert!(is_solid(290.0, 120.0, BIG.0)); // the dog
        assert!(is_solid(100.0, 90.0, BIG.0)); // the words
        assert!(!is_solid(100.0, 160.0, BIG.0)); // below the words
        assert!(!is_solid(290.0, 10.0, BIG.0)); // above the characters
    }

    #[test]
    fn mouse_is_only_read_while_visible() {
        let mut calls = 0;
        let hidden = mouse_if_visible(Ok::<bool, &str>(false), || {
            calls += 1;
            Ok((1.0_f64, 2.0_f64))
        });
        assert_eq!(hidden, Ok(None));
        assert_eq!(calls, 0);

        let failed = mouse_if_visible(Err::<bool, &str>("boom"), || {
            calls += 1;
            Ok((1.0_f64, 2.0_f64))
        });
        assert_eq!(failed, Err("boom"));
        assert_eq!(calls, 0);

        let shown = mouse_if_visible(Ok::<bool, &str>(true), || {
            calls += 1;
            Ok((1.0_f64, 2.0_f64))
        });
        assert_eq!(shown, Ok(Some((1.0_f64, 2.0_f64))));
        assert_eq!(calls, 1);
    }
}
