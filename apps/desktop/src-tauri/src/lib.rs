mod backend;

use backend::{Backend, Info};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, RunEvent, WindowEvent};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

#[tauri::command(async)]
fn backend_info(backend: tauri::State<'_, Backend>) -> Result<Info, String> {
    backend.wait()
}

fn show(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
        let _ = w.emit("summoned", ());
    }
}

pub fn run() {
    let engine = Backend::default();
    let summon = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::SHIFT), Code::Space);

    let app = tauri::Builder::default()
        // Must be first: a second start only brings the first one forward.
        .plugin(tauri_plugin_single_instance::init(|app, _, _| show(app)))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(move |app, shortcut, event| {
                    if shortcut == &summon && event.state() == ShortcutState::Pressed {
                        show(app);
                    }
                })
                .build(),
        )
        .manage(engine.clone())
        .invoke_handler(tauri::generate_handler![backend_info])
        .setup(move |app| {
            app.state::<Backend>().start(app.path().resource_dir().ok());

            // Another program may already own the shortcut. IntentOS still works without it.
            if let Err(e) = app.global_shortcut().register(summon) {
                eprintln!("Ctrl+Shift+Space is not available: {e}");
            }

            let open = MenuItem::with_id(app, "open", "Open IntentOS", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit (stops schedules)", true, None::<&str>)?;
            let mut tray = TrayIconBuilder::new()
                .tooltip("IntentOS")
                .menu(&Menu::with_items(app, &[&open, &quit])?)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, e| match e.id().as_ref() {
                    "open" => show(app),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, e| {
                    if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = e {
                        show(tray.app_handle());
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing the window keeps schedules and reminders running in the tray.
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("IntentOS could not start");

    app.run(move |_, event| {
        if let RunEvent::Exit = event {
            engine.stop();
        }
    });
}
