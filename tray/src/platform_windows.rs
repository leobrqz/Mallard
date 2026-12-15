// SPDX-License-Identifier: GPL-3.0-only
//! Windows-specific layer: single-instance mutex, hidden message window,
//! notification-area icon and menu, Win32 MessageBox dialogs, default-browser
//! launch, and the polling worker that feeds the UI thread.
//!
//! Everything here is isolated under `tray/` and compiled only on Windows.

use crate::alerts::{self, menu_alerts_label};
use crate::api::BackendClient;
use crate::branding::{duck_icon_rgba, ICON_SIZE};
use crate::config::Config;
use crate::exit_flow::{build_exit_decision, build_pending_exit_decision, ExitDecision};
use crate::health::{
    checking_game_line, checking_panel_line, game_menu_line, panel_menu_line, status_dialog_text,
    tooltip_text,
};
use crate::state::TrayModel;
use crate::util::{copy_wide_fixed, escape_menu_label, now_unix_secs};
use std::cell::{Cell, RefCell};
use std::ffi::c_void;
use std::mem::size_of;
use std::ptr;
use std::rc::Rc;
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, Sender};
use std::sync::{Arc, Mutex, MutexGuard};
use std::thread;
use std::time::Duration;
use windows::core::PCWSTR;
use windows::Win32::Foundation::{
    CloseHandle, GetLastError, BOOL, ERROR_ALREADY_EXISTS, ERROR_CLASS_ALREADY_EXISTS, HANDLE,
    HINSTANCE, HWND, LPARAM, LRESULT, POINT, WPARAM,
};
use windows::Win32::Graphics::Gdi::{
    CreateBitmap, CreateDIBSection, DeleteObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB,
    DIB_RGB_COLORS, HBITMAP, HBRUSH, HGDIOBJ,
};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::System::Threading::CreateMutexW;
use windows::Win32::UI::Shell::{
    ShellExecuteW, Shell_NotifyIconW, NIF_ICON, NIF_MESSAGE, NIF_TIP, NIM_ADD, NIM_DELETE,
    NIM_MODIFY, NOTIFYICONDATAW,
};
use windows::Win32::UI::WindowsAndMessaging::{
    AppendMenuW, CreateIconIndirect, CreatePopupMenu, CreateWindowExW, DefWindowProcW, DestroyIcon,
    DestroyMenu, DestroyWindow, DispatchMessageW, GetCursorPos, GetMessageW, KillTimer,
    LoadCursorW, LoadIconW, MessageBoxW, PostMessageW, PostQuitMessage, RegisterClassExW,
    RegisterWindowMessageW, SetForegroundWindow, SetMenuDefaultItem, SetTimer, TrackPopupMenu,
    TranslateMessage, HICON, ICONINFO, IDC_ARROW, IDI_APPLICATION, IDOK, MB_DEFBUTTON2,
    MB_ICONERROR, MB_ICONINFORMATION, MB_ICONWARNING, MB_OK, MB_OKCANCEL, MB_SETFOREGROUND,
    MB_TOPMOST, MF_DISABLED, MF_GRAYED, MF_SEPARATOR, MF_STRING, MSG, SW_SHOWNORMAL, TPM_NONOTIFY,
    TPM_RETURNCMD, TPM_RIGHTBUTTON, WINDOW_EX_STYLE, WINDOW_STYLE, WM_APP, WM_CLOSE,
    WM_CONTEXTMENU, WM_DESTROY, WM_ENDSESSION, WM_LBUTTONDBLCLK, WM_NULL, WM_QUERYENDSESSION,
    WM_RBUTTONUP, WM_TIMER, WNDCLASSEXW, WNDCLASS_STYLES,
};

/// Per-session mutex name: one tray instance per signed-in Windows session.
pub const SINGLE_INSTANCE_MUTEX: &str = "Local\\MallardTray.SingleInstance.v1";

const WINDOW_CLASS_NAME: &str = "MallardTrayHostWindow";
const WINDOW_TITLE: &str = "Mallard Tray";
const TRAY_ICON_ID: u32 = 1;
const WM_TRAYICON: u32 = WM_APP + 1;
const WM_STATE_UPDATED: u32 = WM_APP + 2;
const TIMER_RETRY_ICON: usize = 1;

const MENU_ID_OPEN: u32 = 1001;
const MENU_ID_STATUS: u32 = 1002;
const MENU_ID_ALERTS: u32 = 1003;
const MENU_ID_REFRESH: u32 = 1004;
const MENU_ID_EXIT: u32 = 1005;

fn to_wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Named-mutex duplicate-instance guard. The first process creates the mutex
/// and holds the handle; a second process gets `ERROR_ALREADY_EXISTS` and
/// receives `Ok(None)`.
pub struct SingleInstance {
    handle: HANDLE,
}

impl SingleInstance {
    pub fn acquire(name: &str) -> Result<Option<SingleInstance>, String> {
        let wide = to_wide(name);
        let handle = unsafe { CreateMutexW(None, true, PCWSTR(wide.as_ptr())) }
            .map_err(|err| format!("CreateMutexW failed: {err}"))?;
        if unsafe { GetLastError() } == ERROR_ALREADY_EXISTS {
            unsafe {
                let _ = CloseHandle(handle);
            }
            return Ok(None);
        }
        Ok(Some(SingleInstance { handle }))
    }
}

impl Drop for SingleInstance {
    fn drop(&mut self) {
        unsafe {
            let _ = CloseHandle(self.handle);
        }
    }
}

struct TrayIconHandle {
    handle: HICON,
    owned: bool,
}

impl Drop for TrayIconHandle {
    fn drop(&mut self) {
        if self.owned && !self.handle.0.is_null() {
            unsafe {
                let _ = DestroyIcon(self.handle);
            }
        }
    }
}

fn create_icon_from_rgba(rgba: &[u8], size: i32) -> Option<HICON> {
    if size <= 0 {
        return None;
    }
    let pixel_count = (size as usize).checked_mul(size as usize)?;
    if rgba.len() != pixel_count * 4 {
        return None;
    }
    unsafe {
        let mut bmi: BITMAPINFO = std::mem::zeroed();
        bmi.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
        bmi.bmiHeader.biWidth = size;
        bmi.bmiHeader.biHeight = -size; // top-down DIB
        bmi.bmiHeader.biPlanes = 1;
        bmi.bmiHeader.biBitCount = 32;
        bmi.bmiHeader.biCompression = BI_RGB.0;

        let mut bits: *mut c_void = ptr::null_mut();
        let color: HBITMAP =
            CreateDIBSection(None, &bmi, DIB_RGB_COLORS, &mut bits, None, 0).ok()?;
        if bits.is_null() {
            let _ = DeleteObject(HGDIOBJ(color.0));
            return None;
        }
        {
            let dst = std::slice::from_raw_parts_mut(bits as *mut u8, pixel_count * 4);
            for index in (0..pixel_count * 4).step_by(4) {
                dst[index] = rgba[index + 2]; // blue
                dst[index + 1] = rgba[index + 1]; // green
                dst[index + 2] = rgba[index]; // red
                dst[index + 3] = rgba[index + 3]; // alpha
            }
        }
        // 1bpp AND mask, all zeros (let the 32bpp alpha channel control
        // transparency). Each row is padded to a 16-bit boundary.
        let mask_stride = (size as usize).div_ceil(16) * 2;
        let mask_bits = vec![0u8; mask_stride * size as usize];
        let mask: HBITMAP =
            CreateBitmap(size, size, 1, 1, Some(mask_bits.as_ptr() as *const c_void));
        if mask.0.is_null() {
            let _ = DeleteObject(HGDIOBJ(color.0));
            return None;
        }
        let info = ICONINFO {
            fIcon: BOOL(1),
            xHotspot: 0,
            yHotspot: 0,
            hbmMask: mask,
            hbmColor: color,
        };
        let icon_result = CreateIconIndirect(&info);
        let _ = DeleteObject(HGDIOBJ(mask.0));
        let _ = DeleteObject(HGDIOBJ(color.0));
        icon_result.ok()
    }
}

fn create_duck_icon() -> Option<TrayIconHandle> {
    if let Some(handle) = create_icon_from_rgba(&duck_icon_rgba(), ICON_SIZE as i32) {
        return Some(TrayIconHandle {
            handle,
            owned: true,
        });
    }
    // Fallback so the tray can still appear if GDI icon creation failed.
    unsafe { LoadIconW(None, IDI_APPLICATION).ok() }.map(|handle| TrayIconHandle {
        handle,
        owned: false,
    })
}

fn message_box(owner: Option<&HWND>, title: &str, body: &str, style: u32) -> i32 {
    let title_w = to_wide(title);
    let body_w = to_wide(body);
    let result = unsafe {
        MessageBoxW(
            owner,
            PCWSTR(body_w.as_ptr()),
            PCWSTR(title_w.as_ptr()),
            windows::Win32::UI::WindowsAndMessaging::MESSAGEBOX_STYLE(style),
        )
    };
    result.0
}

/// Error dialog not tied to the tray window (used for startup/config errors
/// and for duplicate-instance notice).
pub fn show_error_dialog(title: &str, body: &str) {
    message_box(
        None,
        title,
        body,
        (MB_OK | MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST).0,
    );
}

fn show_info_dialog(owner: &HWND, title: &str, body: &str) {
    message_box(
        Some(owner),
        title,
        body,
        (MB_OK | MB_ICONINFORMATION | MB_SETFOREGROUND | MB_TOPMOST).0,
    );
}

fn show_error_dialog_owned(owner: &HWND, title: &str, body: &str) {
    message_box(
        Some(owner),
        title,
        body,
        (MB_OK | MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST).0,
    );
}

/// Real confirmation dialog. Cancel is the default button so an accidental
/// Enter press never confirms exiting.
fn confirm_dialog(owner: &HWND, title: &str, body: &str) -> bool {
    let style = MB_OKCANCEL | MB_ICONWARNING | MB_DEFBUTTON2 | MB_SETFOREGROUND | MB_TOPMOST;
    message_box(Some(owner), title, body, style.0) == IDOK.0
}

fn open_url(owner: &HWND, url: &str) -> Result<(), String> {
    let verb = to_wide("open");
    let target = to_wide(url);
    let result = unsafe {
        ShellExecuteW(
            Some(owner),
            PCWSTR(verb.as_ptr()),
            PCWSTR(target.as_ptr()),
            PCWSTR(ptr::null()),
            PCWSTR(ptr::null()),
            SW_SHOWNORMAL,
        )
    };
    let code = result.0 as usize;
    if code > 32 {
        Ok(())
    } else {
        Err(format!(
            "Windows could not launch the default browser (ShellExecuteW code {code})"
        ))
    }
}

struct Ui {
    hwnd: HWND,
    icon: TrayIconHandle,
    tray_added: Cell<bool>,
    taskbar_created_msg: u32,
    shared: Arc<Mutex<TrayModel>>,
    client: Arc<BackendClient>,
    config: Config,
    refresh_tx: Sender<()>,
}

thread_local! {
    static UI: RefCell<Option<Rc<Ui>>> = const { RefCell::new(None) };
}

fn current_tooltip(ui: &Ui) -> String {
    let snapshot = lock(&ui.shared).snapshot().cloned();
    match snapshot {
        Some(snapshot) => tooltip_text(&snapshot),
        None => "Mallard Tray | Checking panel… | Checking game servers…".to_string(),
    }
}

fn make_nid(hwnd: HWND, icon: HICON, tip: &str) -> NOTIFYICONDATAW {
    let mut nid: NOTIFYICONDATAW = unsafe { std::mem::zeroed() };
    nid.cbSize = size_of::<NOTIFYICONDATAW>() as u32;
    nid.hWnd = hwnd;
    nid.uID = TRAY_ICON_ID;
    nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
    nid.uCallbackMessage = WM_TRAYICON;
    nid.hIcon = icon;
    copy_wide_fixed(&mut nid.szTip, tip);
    nid
}

fn add_tray_icon(ui: &Ui) {
    let nid = make_nid(ui.hwnd, ui.icon.handle, &current_tooltip(ui));
    let added = unsafe { Shell_NotifyIconW(NIM_ADD, &nid) }.0 != 0;
    if added {
        ui.tray_added.set(true);
        unsafe {
            let _ = KillTimer(ui.hwnd, TIMER_RETRY_ICON);
        }
    } else {
        ui.tray_added.set(false);
        unsafe {
            SetTimer(ui.hwnd, TIMER_RETRY_ICON, 2_000, None);
        }
    }
}

fn remove_tray_icon(ui: &Ui) {
    if !ui.tray_added.replace(false) {
        return;
    }
    let mut nid: NOTIFYICONDATAW = unsafe { std::mem::zeroed() };
    nid.cbSize = size_of::<NOTIFYICONDATAW>() as u32;
    nid.hWnd = ui.hwnd;
    nid.uID = TRAY_ICON_ID;
    unsafe {
        let _ = Shell_NotifyIconW(NIM_DELETE, &nid);
    }
}

fn update_tray_tip(ui: &Ui) {
    if !ui.tray_added.get() {
        return;
    }
    let mut nid: NOTIFYICONDATAW = unsafe { std::mem::zeroed() };
    nid.cbSize = size_of::<NOTIFYICONDATAW>() as u32;
    nid.hWnd = ui.hwnd;
    nid.uID = TRAY_ICON_ID;
    nid.uFlags = NIF_TIP;
    copy_wide_fixed(&mut nid.szTip, &current_tooltip(ui));
    unsafe {
        let _ = Shell_NotifyIconW(NIM_MODIFY, &nid);
    }
}

fn append_menu_item(
    menu: windows::Win32::UI::WindowsAndMessaging::HMENU,
    flags: windows::Win32::UI::WindowsAndMessaging::MENU_ITEM_FLAGS,
    id: u32,
    label: &str,
) {
    let wide = to_wide(&escape_menu_label(label));
    let result = unsafe { AppendMenuW(menu, flags, id as usize, PCWSTR(wide.as_ptr())) };
    let _ = result;
}

fn show_menu(ui: &Rc<Ui>) {
    let (panel_line, game_line, alerts_label) = {
        let model = lock(&ui.shared);
        match model.snapshot() {
            Some(snapshot) => (
                panel_menu_line(snapshot),
                game_menu_line(snapshot),
                menu_alerts_label(model.active_alerts().len()),
            ),
            None => (
                checking_panel_line().to_string(),
                checking_game_line().to_string(),
                menu_alerts_label(0),
            ),
        }
    };

    let Ok(menu) = (unsafe { CreatePopupMenu() }) else {
        return;
    };
    let disabled = MF_STRING | MF_GRAYED | MF_DISABLED;
    append_menu_item(menu, disabled, 0, &panel_line);
    append_menu_item(menu, disabled, 0, &game_line);
    append_menu_item(menu, MF_SEPARATOR, 0, "");
    append_menu_item(menu, MF_STRING, MENU_ID_OPEN, "Open Mallard");
    append_menu_item(menu, MF_STRING, MENU_ID_STATUS, "Server status…");
    append_menu_item(menu, MF_STRING, MENU_ID_ALERTS, &alerts_label);
    append_menu_item(menu, MF_SEPARATOR, 0, "");
    append_menu_item(menu, MF_STRING, MENU_ID_REFRESH, "Refresh now");
    append_menu_item(menu, MF_SEPARATOR, 0, "");
    append_menu_item(menu, MF_STRING, MENU_ID_EXIT, "Exit Mallard Tray");
    unsafe {
        let _ = SetMenuDefaultItem(menu, MENU_ID_OPEN, 0);
    }

    let mut point = POINT { x: 0, y: 0 };
    unsafe {
        let _ = GetCursorPos(&mut point);
        let _ = SetForegroundWindow(ui.hwnd);
    }
    let result = unsafe {
        TrackPopupMenu(
            menu,
            TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
            point.x,
            point.y,
            0,
            ui.hwnd,
            None,
        )
    };
    let command = result.0 as u32;
    unsafe {
        let _ = DestroyMenu(menu);
        let _ = PostMessageW(ui.hwnd, WM_NULL, WPARAM(0), LPARAM(0));
    }

    match command {
        MENU_ID_OPEN => open_mallard(ui),
        MENU_ID_STATUS => show_status_dialog(ui),
        MENU_ID_ALERTS => show_alerts_dialog(ui),
        MENU_ID_REFRESH => {
            let _ = ui.refresh_tx.send(());
        }
        MENU_ID_EXIT => request_exit(ui),
        _ => {}
    }
}

fn open_mallard(ui: &Ui) {
    if let Err(err) = open_url(&ui.hwnd, ui.config.url.as_str()) {
        show_error_dialog_owned(
            &ui.hwnd,
            "Mallard Tray",
            &format!(
                "Could not open Mallard in the default browser:\n{err}\n\nAddress: {}",
                ui.config.url.as_str()
            ),
        );
    }
}

fn show_status_dialog(ui: &Ui) {
    let snapshot = lock(&ui.shared).snapshot().cloned();
    let now = now_unix_secs();
    let body = match snapshot {
        Some(snapshot) => status_dialog_text(
            &snapshot,
            ui.config.url.as_str(),
            ui.config.has_token(),
            now,
        ),
        None => "Mallard Tray — Server status\n\nNo health check has completed yet. Choose Refresh now in the tray menu or wait a moment.".to_string(),
    };
    show_info_dialog(&ui.hwnd, "Mallard Tray — Server status", &body);
}

fn show_alerts_dialog(ui: &Ui) {
    let (snapshot, events) = {
        let model = lock(&ui.shared);
        (model.snapshot().cloned(), model.events())
    };
    let body = alerts::alerts_dialog_text(snapshot.as_ref(), &events, now_unix_secs());
    show_info_dialog(&ui.hwnd, "Mallard Tray — Recent alerts", &body);
}

fn exit_application(ui: &Ui) {
    remove_tray_icon(ui);
    if unsafe { DestroyWindow(ui.hwnd) }.is_err() {
        unsafe { PostQuitMessage(0) };
    }
}

fn request_exit(ui: &Rc<Ui>) {
    // Use the latest completed poll so clicking Exit never blocks the UI
    // thread on network timeouts. If no poll has completed yet, Exit asks for
    // confirmation and states honestly that server state is unknown.
    let snapshot = lock(&ui.shared).snapshot().cloned();
    let decision = match snapshot {
        Some(snapshot) => build_exit_decision(&snapshot),
        None => build_pending_exit_decision(),
    };
    match decision {
        ExitDecision::NoConfirmationNeeded => exit_application(ui),
        ExitDecision::Confirm(confirm) => {
            if confirm_dialog(&ui.hwnd, &confirm.title, &confirm.body) {
                exit_application(ui);
            }
        }
    }
}

unsafe extern "system" fn wndproc(hwnd: HWND, msg: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    let ui = UI.with(|slot| slot.borrow().as_ref().cloned());
    if let Some(ui) = ui {
        match msg {
            WM_TRAYICON => {
                let event = lparam.0 as u32;
                match event {
                    WM_RBUTTONUP | WM_CONTEXTMENU => show_menu(&ui),
                    WM_LBUTTONDBLCLK => open_mallard(&ui),
                    _ => {}
                }
                return LRESULT(0);
            }
            WM_STATE_UPDATED => {
                update_tray_tip(&ui);
                return LRESULT(0);
            }
            WM_TIMER => {
                if wparam.0 == TIMER_RETRY_ICON {
                    add_tray_icon(&ui);
                    return LRESULT(0);
                }
            }
            WM_CLOSE => {
                let _ = DestroyWindow(hwnd);
                return LRESULT(0);
            }
            WM_DESTROY => {
                remove_tray_icon(&ui);
                PostQuitMessage(0);
                return LRESULT(0);
            }
            WM_QUERYENDSESSION => return LRESULT(1),
            WM_ENDSESSION => {
                if wparam.0 != 0 {
                    remove_tray_icon(&ui);
                    PostQuitMessage(0);
                }
                return LRESULT(0);
            }
            _ => {
                if ui.taskbar_created_msg != 0 && msg == ui.taskbar_created_msg {
                    // Explorer restarted: re-register the icon with the new taskbar.
                    ui.tray_added.set(false);
                    add_tray_icon(&ui);
                    return LRESULT(0);
                }
            }
        }
    } else if msg == WM_DESTROY {
        unsafe {
            PostQuitMessage(0);
        }
        return LRESULT(0);
    }
    unsafe { DefWindowProcW(hwnd, msg, wparam, lparam) }
}

fn spawn_monitor(ui: &Rc<Ui>, refresh_rx: Receiver<()>) {
    let shared = ui.shared.clone();
    let client = ui.client.clone();
    let hwnd_raw = ui.hwnd.0 as isize;
    let interval = Duration::from_secs(ui.config.poll_interval_seconds);
    thread::spawn(move || loop {
        let snapshot = client.fetch_snapshot();
        {
            let mut model = lock(&shared);
            model.apply(snapshot);
        }
        unsafe {
            let hwnd = HWND(hwnd_raw as *mut c_void);
            let _ = PostMessageW(hwnd, WM_STATE_UPDATED, WPARAM(0), LPARAM(0));
        }
        match refresh_rx.recv_timeout(interval) {
            Ok(()) => continue, // "Refresh now"
            Err(RecvTimeoutError::Timeout) => continue,
            Err(RecvTimeoutError::Disconnected) => break,
        }
    });
}

/// Run the tray UI and its background polling worker. Blocks until Exit or
/// Windows session shutdown. The single-instance mutex is acquired by the
/// caller before this function is invoked.
pub fn run_tray(config: Config, client: BackendClient) -> Result<(), String> {
    let shared = Arc::new(Mutex::new(TrayModel::new()));
    let (refresh_tx, refresh_rx) = mpsc::channel::<()>();
    let icon = create_duck_icon()
        .ok_or_else(|| "could not create the notification-area icon".to_string())?;
    let module = unsafe { GetModuleHandleW(None) }
        .map_err(|err| format!("GetModuleHandleW failed: {err}"))?;
    let hinstance = HINSTANCE(module.0);

    let class_name = to_wide(WINDOW_CLASS_NAME);
    let window_title = to_wide(WINDOW_TITLE);
    let taskbar_name = to_wide("TaskbarCreated");
    let cursor = unsafe { LoadCursorW(None, IDC_ARROW) }.unwrap_or(
        windows::Win32::UI::WindowsAndMessaging::HCURSOR(ptr::null_mut()),
    );

    let mut wc: WNDCLASSEXW = unsafe { std::mem::zeroed() };
    wc.cbSize = size_of::<WNDCLASSEXW>() as u32;
    wc.style = WNDCLASS_STYLES(0);
    wc.lpfnWndProc = Some(wndproc);
    wc.hInstance = hinstance;
    wc.hIcon = icon.handle;
    wc.hIconSm = icon.handle;
    wc.hCursor = cursor;
    wc.hbrBackground = HBRUSH(ptr::null_mut());
    wc.lpszClassName = PCWSTR(class_name.as_ptr());

    let atom = unsafe { RegisterClassExW(&wc) };
    if atom == 0 {
        let err = unsafe { GetLastError() };
        if err != ERROR_CLASS_ALREADY_EXISTS {
            return Err(format!("RegisterClassExW failed (Win32 error {})", err.0));
        }
    }

    let hwnd = unsafe {
        CreateWindowExW(
            WINDOW_EX_STYLE(0),
            PCWSTR(class_name.as_ptr()),
            PCWSTR(window_title.as_ptr()),
            WINDOW_STYLE(0),
            0,
            0,
            0,
            0,
            None,
            None,
            hinstance,
            None,
        )
    }
    .map_err(|err| format!("CreateWindowExW failed: {err}"))?;

    let taskbar_created_msg = unsafe { RegisterWindowMessageW(PCWSTR(taskbar_name.as_ptr())) };

    let ui = Rc::new(Ui {
        hwnd,
        icon,
        tray_added: Cell::new(false),
        taskbar_created_msg,
        shared,
        client: Arc::new(client),
        config,
        refresh_tx,
    });
    UI.with(|slot| {
        *slot.borrow_mut() = Some(ui.clone());
    });

    add_tray_icon(&ui);
    spawn_monitor(&ui, refresh_rx);

    let mut msg = MSG::default();
    loop {
        let result = unsafe { GetMessageW(&mut msg, None, 0, 0) };
        if result.0 <= 0 {
            break;
        }
        unsafe {
            let _ = TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }

    remove_tray_icon(&ui);
    UI.with(|slot| {
        slot.borrow_mut().take();
    });
    drop(ui);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicU32, Ordering};

    static COUNTER: AtomicU32 = AtomicU32::new(0);

    #[test]
    fn single_instance_blocks_second_acquisition_until_released() {
        let suffix = COUNTER.fetch_add(1, Ordering::Relaxed);
        let name = format!("Local\\MallardTrayTest.{}.{}", std::process::id(), suffix);
        let first = SingleInstance::acquire(&name)
            .expect("first acquire should not fail")
            .expect("first acquire should win");
        let second = SingleInstance::acquire(&name).expect("second acquire should not error");
        assert!(second.is_none(), "second instance must be rejected");
        drop(first);
        let third = SingleInstance::acquire(&name)
            .expect("third acquire should not fail")
            .expect("mutex should be acquirable after release");
        drop(third);
    }

    #[test]
    fn duck_gdi_icon_is_created() {
        let handle = create_icon_from_rgba(&duck_icon_rgba(), ICON_SIZE as i32);
        assert!(handle.is_some(), "CreateIconIndirect should succeed");
        if let Some(handle) = handle {
            unsafe {
                let _ = DestroyIcon(handle);
            }
        }
        let icon = create_duck_icon().expect("tray icon handle");
        assert!(!icon.handle.0.is_null());
        assert!(
            icon.owned,
            "original duck icon should be used when GDI succeeds"
        );
    }
}
