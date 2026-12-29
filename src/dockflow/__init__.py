# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "pyobjc-framework-Cocoa",
#   "pyobjc-framework-Quartz",
#   "pyobjc-framework-QuickLookThumbnailing",
#   "pyobjc-framework-ApplicationServices",
# ]
# ///
"""
Dockflow — Réplica Open Source nativa para macOS
- Módulos: Prateleira (Mover p/ pastas), Recentes (Prints/Vídeos), Downloads (Linhas), Notas
- Customizador Kanban + Tamanhos (Pequeno / Médio / Grande)
- Assistente de Permissões (Acessibilidade & Pastas) + Iniciar com o Mac (LaunchAgent)
- Log automático em ~/Library/Logs/dockflow.log
"""

import json
import logging
import os
import plistlib
import subprocess
import sys
import traceback
from pathlib import Path

import objc
from Cocoa import (
    NSAlert,
    NSAnimationContext,
    NSApp,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSApplicationActivationPolicyRegular,
    NSBackingStoreBuffered,
    NSBezelStyleRounded,
    NSBox,
    NSBoxSeparator,
    NSButton,
    NSColor,
    NSControlStateValueOff,
    NSControlStateValueOn,
    NSDragOperationCopy,
    NSDragOperationGeneric,
    NSDragOperationMove,
    NSDragOperationNone,
    NSDraggingItem,
    NSEventModifierFlagOption,
    NSFilenamesPboardType,
    NSFloatingWindowLevel,
    NSFont,
    NSFontWeightMedium,
    NSFontWeightSemibold,
    NSImage,
    NSImageScaleProportionallyUpOrDown,
    NSImageSymbolConfiguration,
    NSImageView,
    NSLineBreakByTruncatingMiddle,
    NSMakeRect,
    NSMenu,
    NSMenuItem,
    NSObject,
    NSPanel,
    NSPasteboard,
    NSPasteboardItem,
    NSPasteboardTypeFileURL,
    NSPasteboardTypeString,
    NSRunningApplication,
    NSScreen,
    NSScrollView,
    NSSegmentedControl,
    NSStatusBar,
    NSTextField,
    NSTextView,
    NSTimer,
    NSTrackingActiveAlways,
    NSTrackingArea,
    NSTrackingInVisibleRect,
    NSTrackingMouseEnteredAndExited,
    NSURL,
    NSVariableStatusItemLength,
    NSView,
    NSVisualEffectBlendingModeBehindWindow,
    NSVisualEffectMaterialPopover,
    NSVisualEffectStateActive,
    NSVisualEffectView,
    NSWindow,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorIgnoresCycle,
    NSWindowCollectionBehaviorStationary,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskNonactivatingPanel,
    NSWindowStyleMaskTitled,
    NSWorkspace,
)
from PyObjCTools import AppHelper
from Quartz import (
    CGWindowListCopyWindowInfo,
    QLPreviewView,
    kCGNullWindowID,
    kCGWindowListOptionAll,
)

try:
    import QuickLookThumbnailing
    from QuickLookThumbnailing import (
        QLThumbnailGenerationRequest,
        QLThumbnailGenerator,
    )

    HAS_QL_THUMB = True
except ImportError:
    HAS_QL_THUMB = False

try:
    from ApplicationServices import (
        AXIsProcessTrusted,
        AXIsProcessTrustedWithOptions,
        AXUIElementCopyAttributeValue,
        AXUIElementCreateApplication,
        AXValueGetValue,
        kAXTrustedCheckOptionPrompt,
        kAXValueCGPointType,
        kAXValueCGSizeType,
    )

    HAS_AX = True
except ImportError:
    HAS_AX = False

BUNDLE_ID = "com.dockflow.app"
NOTES_FILE = Path.home() / ".dockside_oss_notes.txt"
SHELF_STATE_FILE = Path.home() / ".dockside_oss_shelf.json"
CONFIG_FILE = Path.home() / ".dockside_oss_config.json"
DOCK_PLIST = Path.home() / "Library" / "Preferences" / "com.apple.dock.plist"
LAUNCH_AGENT_PLIST = Path.home() / "Library" / "LaunchAgents" / f"{BUNDLE_ID}.plist"
LOG_DIR = Path.home() / "Library" / "Logs"
LOG_FILE = LOG_DIR / "dockflow.log"

LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    filename=str(LOG_FILE),
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)

_THUMB_CACHE: dict[tuple[str, float], NSImage] = {}

MODULE_META = {
    "shelf": ("Prateleira", "tray.and.arrow.down.fill", "Mover/fixar arquivos"),
    "recents": ("Recentes", "photo.stack.fill", "Prints e vídeos"),
    "downloads": ("Downloads", "arrow.down.circle.fill", "Linhas clicáveis"),
    "notes": ("Notas", "note.text", "Notas rápidas"),
}

DEFAULT_CONFIG = {
    "left": ["shelf"],
    "right": ["recents", "downloads"],
    "hidden": ["notes"],
    "size": "medium",
    "drag_mode": "move",
    "onboarding_done": False,
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".heic", ".webp", ".tiff", ".gif", ".bmp"}
CAPTURE_EXTS = IMAGE_EXTS | {".mov", ".mp4", ".m4v"}
CAPTURE_PREFIXES = (
    "screenshot",
    "captura de tela",
    "captura",
    "screen recording",
    "gravação de tela",
    "gravacao de tela",
    "cleanshot",
    "shottr",
)


def load_config() -> dict:
    cfg = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULT_CONFIG.items()}
    if CONFIG_FILE.exists():
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key in ("left", "right", "hidden"):
                    if isinstance(raw.get(key), list):
                        cfg[key] = [m for m in raw[key] if m in MODULE_META]
                if raw.get("size") in ("small", "medium", "large"):
                    cfg["size"] = raw["size"]
                if raw.get("drag_mode") in ("move", "copy"):
                    cfg["drag_mode"] = raw["drag_mode"]
                if "onboarding_done" in raw:
                    cfg["onboarding_done"] = bool(raw["onboarding_done"])
        except Exception as exc:
            logging.warning("Falha ao ler config: %s", exc)

    seen = set()
    for col in ("left", "right", "hidden"):
        dedup = []
        for m in cfg[col]:
            if m not in seen:
                seen.add(m)
                dedup.append(m)
        cfg[col] = dedup
    for m in MODULE_META:
        if m not in seen:
            cfg["hidden"].append(m)
    return cfg


def save_config(cfg: dict):
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        logging.warning("Falha ao salvar config: %s", exc)


# -------------------- INICIAR JUNTO COM O SISTEMA (LAUNCH AGENT) --------------------

def is_login_item_enabled() -> bool:
    return LAUNCH_AGENT_PLIST.exists()


def set_login_item_enabled(enabled: bool) -> bool:
    uid = os.getuid()
    LAUNCH_AGENT_PLIST.parent.mkdir(parents=True, exist_ok=True)
    if enabled:
        if getattr(sys, "frozen", False):
            prog_args = [sys.executable]
        elif Path("/Applications/dockflow.app/Contents/MacOS/dockflow").exists():
            prog_args = ["/Applications/dockflow.app/Contents/MacOS/dockflow"]
        else:
            prog_args = [sys.executable, str(Path(__file__).resolve())]

        plist_data = {
            "Label": BUNDLE_ID,
            "ProgramArguments": prog_args,
            "RunAtLoad": True,
            "KeepAlive": False,
            "ProcessType": "Interactive",
        }
        try:
            with open(LAUNCH_AGENT_PLIST, "wb") as f:
                plistlib.dump(plist_data, f)
            subprocess.run(
                ["/bin/launchctl", "bootstrap", f"gui/{uid}", str(LAUNCH_AGENT_PLIST)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception as exc:
            logging.error("Erro ao ativar LaunchAgent: %s", exc)
            return False
    else:
        try:
            subprocess.run(
                ["/bin/launchctl", "bootout", f"gui/{uid}", str(LAUNCH_AGENT_PLIST)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if LAUNCH_AGENT_PLIST.exists():
                LAUNCH_AGENT_PLIST.unlink()
            return True
        except Exception as exc:
            logging.error("Erro ao desativar LaunchAgent: %s", exc)
            return False


# -------------------- UTILITÁRIOS NATIVOS --------------------

def sf_symbol(name: str, size: float = 11.0, weight=NSFontWeightMedium) -> NSImage | None:
    img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    if img is None:
        return None
    cfg = NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, weight)
    return img.imageWithSymbolConfiguration_(cfg)


def format_bytes(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def check_folder_access(path: Path) -> bool:
    if not path.exists():
        return True
    try:
        next(path.iterdir(), None)
        return True
    except PermissionError:
        return False
    except OSError:
        return True


def get_screenshot_dir() -> Path:
    try:
        out = subprocess.check_output(
            ["/usr/bin/defaults", "read", "com.apple.screencapture", "location"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        p = Path(os.path.expanduser(out))
        if p.exists():
            return p
    except Exception:
        pass
    return Path.home() / "Desktop"


def is_screen_capture_file(path: Path, custom_dir: Path) -> bool:
    try:
        if not path.is_file() or path.name.startswith("."):
            return False
    except OSError:
        return False
    if path.suffix.lower() not in CAPTURE_EXTS:
        return False

    desktop = (Path.home() / "Desktop").resolve()
    try:
        if custom_dir.resolve() != desktop and path.parent.resolve() == custom_dir.resolve():
            return True
    except OSError:
        pass

    try:
        if hasattr(os, "getxattr"):
            os.getxattr(str(path), "com.apple.metadata:kMDItemIsScreenCapture")
            return True
    except OSError:
        pass

    return path.name.lower().startswith(CAPTURE_PREFIXES)


def get_recent_captures(limit: int = 40) -> list[str]:
    custom_dir = get_screenshot_dir()
    dirs = {custom_dir, Path.home() / "Desktop"}
    candidates = []
    for d in dirs:
        if not d.exists():
            continue
        try:
            entries = list(d.iterdir())
        except (PermissionError, OSError):
            continue
        for entry in entries:
            if is_screen_capture_file(entry, custom_dir):
                try:
                    candidates.append((entry.stat().st_mtime, str(entry)))
                except OSError:
                    pass
    candidates.sort(reverse=True)
    return [path for _, path in candidates[:limit]]


def get_recent_downloads(limit: int = 25) -> list[str]:
    dl_dir = Path.home() / "Downloads"
    if not dl_dir.exists():
        return []
    candidates = []
    try:
        entries = list(dl_dir.iterdir())
    except (PermissionError, OSError):
        return []
    for entry in entries:
        if entry.name.startswith(".") or entry.name.endswith((".download", ".crdownload", ".part")):
            continue
        try:
            if not entry.is_file():
                continue
            candidates.append((entry.stat().st_mtime, str(entry)))
        except OSError:
            pass
    candidates.sort(reverse=True)
    return [path for _, path in candidates[:limit]]


def _read_dock_plist() -> dict:
    if DOCK_PLIST.exists():
        try:
            with open(DOCK_PLIST, "rb") as f:
                return plistlib.load(f)
        except Exception:
            pass
    return {}


def _get_dock_ax_bounds(screen_w: float, screen_h: float) -> tuple[float, float, float, float] | None:
    if not HAS_AX or not AXIsProcessTrusted():
        return None
    dock_apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.dock")
    if not dock_apps:
        return None
    try:
        dock_pid = dock_apps[0].processIdentifier()
        app_ref = AXUIElementCreateApplication(dock_pid)
        err, children = AXUIElementCopyAttributeValue(app_ref, "AXChildren", None)
        if err != 0 or not children:
            return None
        for child in children:
            err_r, role = AXUIElementCopyAttributeValue(child, "AXRole", None)
            if err_r == 0 and role == "AXList":
                ep, pos_val = AXUIElementCopyAttributeValue(child, "AXPosition", None)
                es, size_val = AXUIElementCopyAttributeValue(child, "AXSize", None)
                if ep == 0 and es == 0:
                    ok1, pt = AXValueGetValue(pos_val, kAXValueCGPointType, None)
                    ok2, sz = AXValueGetValue(size_val, kAXValueCGSizeType, None)
                    if ok1 and ok2 and sz.width > 40 and sz.height > 20:
                        pad_x = 12.0
                        dx = max(0.0, float(pt.x) - pad_x)
                        dw = min(screen_w - dx, float(sz.width) + pad_x * 2)
                        dh = float(sz.height)
                        dy = screen_h - (float(pt.y) + dh)
                        return (dx, dy, dw, dh)
    except Exception:
        pass
    return None


def get_dock_geometry() -> tuple[str, tuple[float, float, float, float] | None]:
    screens = NSScreen.screens()
    if not screens:
        return ("bottom", None)
    primary = screens[0]
    sf = primary.frame()
    vf = primary.visibleFrame()
    sw, sh = float(sf.size.width), float(sf.size.height)

    plist = _read_dock_plist()
    orientation = plist.get("orientation", "bottom")
    if orientation not in ("bottom", "left", "right"):
        orientation = "bottom"

    ax_box = _get_dock_ax_bounds(sw, sh)
    if ax_box is not None:
        return (orientation, ax_box)

    if orientation == "bottom":
        reserved_h = float(vf.origin.y - sf.origin.y)
        if reserved_h < 24.0:
            return ("bottom", None)

        dy = 5.0
        dh = max(42.0, reserved_h - 12.0)

        tilesize = float(plist.get("tilesize", 48.0))
        eff_tile = min(tilesize, max(28.0, dh - 14.0))

        pers_apps = plist.get("persistent-apps", [])
        pers_others = plist.get("persistent-others", [])
        show_recents = bool(plist.get("show-recents", True))
        recent_apps = plist.get("recent-apps", []) if show_recents else []

        pinned_bundles = set()
        for item in pers_apps + recent_apps:
            b_id = (
                item.get("tile-data", {}).get("bundle-identifier")
                if isinstance(item, dict)
                else None
            )
            if b_id:
                pinned_bundles.add(b_id)

        extra_running = 0
        for app in NSWorkspace.sharedWorkspace().runningApplications():
            if app.activationPolicy() == NSApplicationActivationPolicyRegular:
                bid = app.bundleIdentifier()
                if bid and bid != "com.apple.finder" and bid not in pinned_bundles:
                    extra_running += 1

        minimized_est = 0
        try:
            wins = CGWindowListCopyWindowInfo(kCGWindowListOptionAll, kCGNullWindowID)
            for w in wins or []:
                if (
                    w.get("kCGWindowLayer") == 0
                    and not w.get("kCGWindowIsOnscreen", True)
                    and w.get("kCGWindowOwnerName") not in ("Dock", "Window Server")
                ):
                    b = w.get("kCGWindowBounds") or {}
                    if float(b.get("Height", 0)) > 120:
                        minimized_est += 1
        except Exception:
            pass
        minimized_est = min(minimized_est, 4)

        slots = 1 + len(pers_apps) + extra_running + len(recent_apps) + len(pers_others) + minimized_est + 1
        seps = 1 + (1 if len(recent_apps) > 0 else 0)
        slot_step = eff_tile + 10.5
        est_dw = min(sw - 32.0, slots * slot_step + seps * 14.0 + 32.0)
        est_dx = (sw - est_dw) / 2.0
        return ("bottom", (est_dx, dy, est_dw, dh))

    if orientation == "left":
        reserved_w = float(vf.origin.x - sf.origin.x)
        if reserved_w < 24.0:
            return ("left", None)
        return ("left", (4.0, 120.0, max(44.0, reserved_w - 8.0), sh - 240.0))

    reserved_w = float((sf.origin.x + sf.size.width) - (vf.origin.x + vf.size.width))
    if reserved_w < 24.0:
        return ("right", None)
    dw = max(44.0, reserved_w - 8.0)
    return ("right", (sw - dw - 4.0, 120.0, dw, sh - 240.0))


def load_thumbnail_async(file_path: str, size: float, callback):
    try:
        mtime = os.path.getmtime(file_path)
    except OSError:
        mtime = 0.0

    cache_key = (file_path, mtime)
    if cache_key in _THUMB_CACHE:
        callback(_THUMB_CACHE[cache_key])
        return

    fallback_icon = NSWorkspace.sharedWorkspace().iconForFile_(file_path)
    callback(fallback_icon)

    if not HAS_QL_THUMB or os.path.isdir(file_path):
        return

    url = NSURL.fileURLWithPath_(file_path)
    rep_all = getattr(
        QuickLookThumbnailing, "QLThumbnailGenerationRequestRepresentationTypeAll", 7
    )
    req = QLThumbnailGenerationRequest.alloc().initWithFileAtURL_size_scale_representationTypes_(
        url, (size, size), 2.0, rep_all
    )
    req.setIconMode_(True)

    def on_generated(rep, err):
        if rep is not None and err is None:
            ns_img = rep.NSImage()
            if ns_img is not None:
                _THUMB_CACHE[cache_key] = ns_img
                AppHelper.callAfter(callback, ns_img)

    QLThumbnailGenerator.sharedGenerator().generateBestRepresentationForRequest_completionHandler_(
        req, on_generated
    )


def copy_image_to_clipboard(file_path: str) -> bool:
    img = NSImage.alloc().initWithContentsOfFile_(file_path)
    if img is None:
        return False
    pb = NSPasteboard.generalPasteboard()
    pb.clearContents()
    pb.writeObjects_([img])
    return True


def copy_file_to_clipboard(file_path: str):
    pb = NSPasteboard.generalPasteboard()
    pb.clearContents()
    pb.writeObjects_([NSURL.fileURLWithPath_(file_path)])


def build_file_context_menu(target, file_path: str, can_remove: bool) -> NSMenu:
    menu = NSMenu.alloc().init()
    ext = Path(file_path).suffix.lower()

    if ext in IMAGE_EXTS and os.path.isfile(file_path):
        item_img = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Copiar Imagem", "ctxCopyImage:", ""
        )
        item_img.setTarget_(target)
        sym = sf_symbol("doc.on.doc", size=12.0)
        if sym:
            item_img.setImage_(sym)
        menu.addItem_(item_img)

    item_file = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
        "Copiar Arquivo", "ctxCopyFile:", ""
    )
    item_file.setTarget_(target)
    menu.addItem_(item_file)

    menu.addItem_(NSMenuItem.separatorItem())

    item_ql = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
        "Pré-visualizar (QuickLook)", "ctxQuickLook:", ""
    )
    item_ql.setTarget_(target)
    menu.addItem_(item_ql)

    item_open = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
        "Abrir", "ctxOpen:", ""
    )
    item_open.setTarget_(target)
    menu.addItem_(item_open)

    item_finder = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
        "Mostrar no Finder", "ctxReveal:", ""
    )
    item_finder.setTarget_(target)
    menu.addItem_(item_finder)

    if can_remove:
        menu.addItem_(NSMenuItem.separatorItem())
        item_rem = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Remover da Prateleira", "ctxRemove:", ""
        )
        item_rem.setTarget_(target)
        menu.addItem_(item_rem)

    return menu


def apply_glass_surface(panel: NSPanel, rect, corner_radius: float = 16.0) -> NSVisualEffectView:
    panel.setLevel_(NSFloatingWindowLevel)
    panel.setFloatingPanel_(True)
    panel.setHidesOnDeactivate_(False)
    panel.setExcludedFromWindowsMenu_(True)
    panel.setOpaque_(False)
    panel.setBackgroundColor_(NSColor.clearColor())
    panel.setHasShadow_(True)
    panel.setCollectionBehavior_(
        NSWindowCollectionBehaviorCanJoinAllSpaces
        | NSWindowCollectionBehaviorStationary
        | NSWindowCollectionBehaviorIgnoresCycle
    )

    effect = NSVisualEffectView.alloc().initWithFrame_(
        NSMakeRect(0, 0, rect.size.width, rect.size.height)
    )
    effect.setMaterial_(NSVisualEffectMaterialPopover)
    effect.setBlendingMode_(NSVisualEffectBlendingModeBehindWindow)
    effect.setState_(NSVisualEffectStateActive)
    effect.setWantsLayer_(True)
    effect.layer().setCornerRadius_(corner_radius)
    effect.layer().setMasksToBounds_(True)
    effect.layer().setBorderWidth_(1.0)
    effect.layer().setBorderColor_(
        NSColor.colorWithSRGBRed_green_blue_alpha_(0.55, 0.55, 0.60, 0.28).CGColor()
    )
    effect.setAutoresizingMask_(18)
    panel.setContentView_(effect)
    return effect


class FlippedView(NSView):
    def isFlipped(self):
        return True


class DockPanel(NSPanel):
    def canBecomeKeyWindow(self):
        return True


class HoverTrackingView(NSView):
    def initWithFrame_controller_(self, frame, controller):
        self = objc.super(HoverTrackingView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.controller = controller
        self._tracking_area = None
        return self

    def updateTrackingAreas(self):
        objc.super(HoverTrackingView, self).updateTrackingAreas()
        if self._tracking_area is not None:
            self.removeTrackingArea_(self._tracking_area)
        opts = NSTrackingMouseEnteredAndExited | NSTrackingActiveAlways | NSTrackingInVisibleRect
        self._tracking_area = NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), opts, self, None
        )
        self.addTrackingArea_(self._tracking_area)

    def mouseEntered_(self, event):
        self.controller.cancel_hide()

    def mouseExited_(self, event):
        self.controller.schedule_hide()


class HoverPreviewController(NSObject):
    def init(self):
        self = objc.super(HoverPreviewController, self).init()
        if self is None:
            return None

        self.width = 320.0
        self.height = 268.0
        self.current_path: str | None = None
        self._show_timer = None
        self._hide_timer = None

        rect = NSMakeRect(0, 0, self.width, self.height)
        style = NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, style, NSBackingStoreBuffered, False
        )
        self.panel.setAlphaValue_(0.0)
        effect = apply_glass_surface(self.panel, rect, corner_radius=14.0)

        tracker = HoverTrackingView.alloc().initWithFrame_controller_(effect.bounds(), self)
        effect.addSubview_(tracker)

        self.ql_view = QLPreviewView.alloc().initWithFrame_style_(
            NSMakeRect(8, 46, self.width - 16, self.height - 54), 0
        )
        self.ql_view.setAutostarts_(True)
        self.ql_view.setShouldCloseWithWindow_(False)
        self.ql_view.setWantsLayer_(True)
        self.ql_view.layer().setCornerRadius_(8.0)
        self.ql_view.layer().setMasksToBounds_(True)
        tracker.addSubview_(self.ql_view)

        sep = NSBox.alloc().initWithFrame_(NSMakeRect(10, 40, self.width - 20, 1))
        sep.setBoxType_(NSBoxSeparator)
        tracker.addSubview_(sep)

        self.icon_view = NSImageView.alloc().initWithFrame_(NSMakeRect(10, 9, 24, 24))
        tracker.addSubview_(self.icon_view)

        self.title_field = NSTextField.labelWithString_("")
        self.title_field.setFrame_(NSMakeRect(40, 20, self.width - 52, 15))
        self.title_field.setFont_(NSFont.systemFontOfSize_weight_(11.5, NSFontWeightSemibold))
        self.title_field.setLineBreakMode_(NSLineBreakByTruncatingMiddle)
        self.title_field.setTextColor_(NSColor.labelColor())
        tracker.addSubview_(self.title_field)

        self.meta_field = NSTextField.labelWithString_("")
        self.meta_field.setFrame_(NSMakeRect(40, 6, self.width - 52, 13))
        self.meta_field.setFont_(NSFont.systemFontOfSize_(10.0))
        self.meta_field.setTextColor_(NSColor.secondaryLabelColor())
        tracker.addSubview_(self.meta_field)
        return self

    def schedule_show(self, anchor_view: NSView, file_path: str):
        self.cancel_hide()
        if self._show_timer is not None:
            self._show_timer.invalidate()
            self._show_timer = None
        if self.panel.isVisible() and self.current_path == file_path:
            return

        info = {"view": anchor_view, "path": file_path}
        self._show_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.24, self, "onShowTimer:", info, False
        )

    def cancel_hide(self):
        if self._hide_timer is not None:
            self._hide_timer.invalidate()
            self._hide_timer = None

    def schedule_hide(self):
        if self._show_timer is not None:
            self._show_timer.invalidate()
            self._show_timer = None
        self.cancel_hide()
        self._hide_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.16, self, "onHideTimer:", None, False
        )

    def hide_immediately(self):
        if self._show_timer is not None:
            self._show_timer.invalidate()
            self._show_timer = None
        self.cancel_hide()
        self.current_path = None
        self.ql_view.setPreviewItem_(None)
        self.panel.orderOut_(None)
        self.panel.setAlphaValue_(0.0)

    def onShowTimer_(self, timer):
        info = timer.userInfo()
        self._show_timer = None
        if not info:
            return
        anchor_view = info["view"]
        file_path = info["path"]
        if not anchor_view.window() or not os.path.exists(file_path):
            return

        self.current_path = file_path
        self.ql_view.setPreviewItem_(NSURL.fileURLWithPath_(file_path))
        self.icon_view.setImage_(NSWorkspace.sharedWorkspace().iconForFile_(file_path))
        self.title_field.setStringValue_(os.path.basename(file_path))

        ext = Path(file_path).suffix.lstrip(".").upper() or (
            "Pasta" if os.path.isdir(file_path) else "Arquivo"
        )
        try:
            meta = f"{ext} • {format_bytes(os.path.getsize(file_path))}"
        except OSError:
            meta = ext
        self.meta_field.setStringValue_(meta)

        win_rect = anchor_view.convertRect_toView_(anchor_view.bounds(), None)
        screen_rect = anchor_view.window().convertRectToScreen_(win_rect)
        screen = anchor_view.window().screen() or NSScreen.screens()[0]
        sf = screen.frame()

        x = screen_rect.origin.x + (screen_rect.size.width - self.width) / 2.0
        x = max(sf.origin.x + 10.0, min(x, sf.origin.x + sf.size.width - self.width - 10.0))
        y = screen_rect.origin.y + screen_rect.size.height + 14.0

        self.panel.setFrame_display_(NSMakeRect(x, y, self.width, self.height), True)
        self.panel.orderFront_(None)

        NSAnimationContext.beginGrouping()
        NSAnimationContext.currentContext().setDuration_(0.14)
        self.panel.animator().setAlphaValue_(1.0)
        NSAnimationContext.endGrouping()

    def onHideTimer_(self, timer):
        self._hide_timer = None
        self.hide_immediately()


class FileTileView(NSView):
    def initWithFrame_path_previewCtrl_onRemove_isFrozenFn_dragModeFn_moveOnDrag_(
        self, frame, file_path, preview_ctrl, on_remove, is_frozen_fn, drag_mode_fn, move_on_drag
    ):
        self = objc.super(FileTileView, self).initWithFrame_(frame)
        if self is None:
            return None

        self.file_path = file_path
        self.preview_ctrl = preview_ctrl
        self.on_remove = on_remove
        self.is_frozen_fn = is_frozen_fn
        self.drag_mode_fn = drag_mode_fn
        self.move_on_drag = move_on_drag

        self._drag_start = None
        self._did_drag = False
        self._force_copy = False
        self._tracking_area = None

        self.setWantsLayer_(True)
        self.layer().setCornerRadius_(9.0)
        self.layer().setMasksToBounds_(True)
        self._set_hovered(False)

        pad = 3.5
        img_size = min(frame.size.width, frame.size.height) - pad * 2
        self.thumb_view = NSImageView.alloc().initWithFrame_(
            NSMakeRect((frame.size.width - img_size) / 2.0, pad, img_size, img_size)
        )
        self.thumb_view.setImageScaling_(NSImageScaleProportionallyUpOrDown)
        self.thumb_view.setWantsLayer_(True)
        self.thumb_view.layer().setCornerRadius_(6.0)
        self.thumb_view.layer().setMasksToBounds_(True)
        self.addSubview_(self.thumb_view)

        self.close_btn = None
        if on_remove is not None:
            x_img = sf_symbol("xmark.circle.fill", size=11.5, weight=NSFontWeightSemibold)
            self.close_btn = NSButton.buttonWithImage_target_action_(x_img, self, "removeClicked:")
            btn_s = 13.0
            self.close_btn.setFrame_(
                NSMakeRect(frame.size.width - btn_s - 1, frame.size.height - btn_s - 1, btn_s, btn_s)
            )
            self.close_btn.setBordered_(False)
            self.close_btn.setContentTintColor_(NSColor.secondaryLabelColor())
            self.close_btn.setAlphaValue_(0.45)
            self.close_btn.setToolTip_("Cancelar mover / remover da prateleira")
            self.addSubview_(self.close_btn)

        load_thumbnail_async(file_path, 112.0, lambda img: self.thumb_view.setImage_(img))
        return self

    def removeClicked_(self, sender):
        if self.on_remove:
            self.preview_ctrl.hide_immediately()
            self.on_remove(self.file_path)

    def _set_hovered(self, hovered: bool):
        alpha = 0.28 if hovered else 0.10
        self.layer().setBackgroundColor_(
            NSColor.colorWithSRGBRed_green_blue_alpha_(0.55, 0.55, 0.62, alpha).CGColor()
        )
        if getattr(self, "close_btn", None) is not None:
            self.close_btn.setAlphaValue_(0.95 if hovered else 0.45)

    def updateTrackingAreas(self):
        objc.super(FileTileView, self).updateTrackingAreas()
        if self._tracking_area is not None:
            self.removeTrackingArea_(self._tracking_area)
        opts = NSTrackingMouseEnteredAndExited | NSTrackingActiveAlways | NSTrackingInVisibleRect
        self._tracking_area = NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), opts, self, None
        )
        self.addTrackingArea_(self._tracking_area)

    def mouseEntered_(self, event):
        self._set_hovered(True)
        self.preview_ctrl.schedule_show(self, self.file_path)

    def mouseExited_(self, event):
        self._set_hovered(False)
        self.preview_ctrl.schedule_hide()

    def mouseDown_(self, event):
        self._drag_start = event.locationInWindow()
        self._did_drag = False

    def mouseDragged_(self, event):
        if self.is_frozen_fn and self.is_frozen_fn():
            return
        if self._did_drag or self._drag_start is None:
            return
        pt = event.locationInWindow()
        dx = pt.x - self._drag_start.x
        dy = pt.y - self._drag_start.y
        if (dx * dx + dy * dy) < 16:
            return

        self._did_drag = True
        self._force_copy = bool(event.modifierFlags() & NSEventModifierFlagOption)
        self.preview_ctrl.hide_immediately()

        url = NSURL.fileURLWithPath_(self.file_path)
        drag_item = NSDraggingItem.alloc().initWithPasteboardWriter_(url)
        img = self.thumb_view.image() or NSWorkspace.sharedWorkspace().iconForFile_(self.file_path)
        drag_item.setDraggingFrame_contents_(self.bounds(), img)
        self.beginDraggingSessionWithItems_event_source_([drag_item], event, self)

    def mouseUp_(self, event):
        if self._did_drag or not os.path.exists(self.file_path):
            return
        self.preview_ctrl.hide_immediately()
        if event.clickCount() >= 2:
            NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(self.file_path))
        else:
            subprocess.Popen(
                ["/usr/bin/qlmanage", "-p", self.file_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

    def rightMouseDown_(self, event):
        self.preview_ctrl.hide_immediately()
        menu = build_file_context_menu(self, self.file_path, can_remove=(self.on_remove is not None))
        NSMenu.popUpContextMenu_withEvent_forView_(menu, event, self)

    def ctxCopyImage_(self, sender):
        copy_image_to_clipboard(self.file_path)

    def ctxCopyFile_(self, sender):
        copy_file_to_clipboard(self.file_path)

    def ctxQuickLook_(self, sender):
        subprocess.Popen(
            ["/usr/bin/qlmanage", "-p", self.file_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def ctxOpen_(self, sender):
        NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(self.file_path))

    def ctxReveal_(self, sender):
        NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_(
            [NSURL.fileURLWithPath_(self.file_path)]
        )

    def ctxRemove_(self, sender):
        if self.on_remove:
            self.on_remove(self.file_path)

    def draggingSession_sourceOperationMaskForDraggingContext_(self, session, context):
        if not self.move_on_drag or self._force_copy:
            return NSDragOperationCopy | NSDragOperationGeneric
        if self.drag_mode_fn and self.drag_mode_fn() == "copy":
            return NSDragOperationCopy | NSDragOperationGeneric
        return NSDragOperationMove | NSDragOperationGeneric

    def draggingSession_endedAtPoint_operation_(self, session, screenPoint, operation):
        if not self.move_on_drag or operation == NSDragOperationNone:
            return
        moved = bool(operation & NSDragOperationMove) or not os.path.exists(self.file_path)
        if moved and self.on_remove:
            AppHelper.callAfter(self.on_remove, self.file_path)


# -------------------- MÓDULO 1: PRATELEIRA --------------------

class ShelfModuleView(NSView):
    def initWithFrame_previewCtrl_getDragModeFn_(self, frame, preview_ctrl, get_drag_mode_fn):
        self = objc.super(ShelfModuleView, self).initWithFrame_(frame)
        if self is None:
            return None

        self.preview_ctrl = preview_ctrl
        self.get_drag_mode_fn = get_drag_mode_fn
        self.items: list[str] = []
        self.frozen: bool = False
        self._load_state()

        self.registerForDraggedTypes_([NSPasteboardTypeFileURL, NSFilenamesPboardType])

        self.header_icon = NSImageView.alloc().initWithFrame_(NSMakeRect(0, 0, 12, 12))
        sym = sf_symbol("tray.and.arrow.down.fill", size=10.0, weight=NSFontWeightSemibold)
        if sym:
            self.header_icon.setImage_(sym)
            self.header_icon.setContentTintColor_(NSColor.secondaryLabelColor())
        self.addSubview_(self.header_icon)

        self.title_lbl = NSTextField.labelWithString_("Prateleira")
        self.title_lbl.setFont_(NSFont.systemFontOfSize_weight_(10.0, NSFontWeightSemibold))
        self.title_lbl.setTextColor_(NSColor.secondaryLabelColor())
        self.addSubview_(self.title_lbl)

        self.freeze_btn = NSButton.buttonWithImage_target_action_(
            sf_symbol("lock.open", size=10.5, weight=NSFontWeightSemibold),
            self,
            "toggleFreeze:",
        )
        self.freeze_btn.setBordered_(False)
        self.addSubview_(self.freeze_btn)

        self.clear_btn = NSButton.buttonWithImage_target_action_(
            sf_symbol("trash", size=10.0, weight=NSFontWeightMedium),
            self,
            "clearClicked:",
        )
        self.clear_btn.setBordered_(False)
        self.clear_btn.setContentTintColor_(NSColor.tertiaryLabelColor())
        self.clear_btn.setToolTip_("Limpar toda a prateleira")
        self.addSubview_(self.clear_btn)

        self.container = NSView.alloc().initWithFrame_(frame)
        self.addSubview_(self.container)

        self.empty_label = NSTextField.labelWithString_("Solte aqui (arrastar move • ⌥ copia)")
        self.empty_label.setAlignment_(1)
        self.empty_label.setFont_(NSFont.systemFontOfSize_(9.5))
        self.empty_label.setTextColor_(NSColor.tertiaryLabelColor())
        self.container.addSubview_(self.empty_label)

        self._sync_freeze_ui()
        self.relayout()
        return self

    def _load_state(self):
        if not SHELF_STATE_FILE.exists():
            return
        try:
            data = json.loads(SHELF_STATE_FILE.read_text(encoding="utf-8"))
            self.frozen = bool(data.get("frozen", False))
            self.items = [p for p in data.get("items", []) if os.path.exists(p)]
        except Exception:
            pass

    def _save_state(self):
        try:
            SHELF_STATE_FILE.write_text(
                json.dumps({"frozen": self.frozen, "items": self.items}, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _sync_freeze_ui(self):
        if self.frozen:
            self.freeze_btn.setImage_(sf_symbol("lock.fill", size=10.5, weight=NSFontWeightSemibold))
            self.freeze_btn.setContentTintColor_(NSColor.controlAccentColor())
            self.freeze_btn.setToolTip_("Congelado: acesso rápido sem mover (2x clique = abrir)")
            self.title_lbl.setStringValue_("Prateleira • Fixa")
        else:
            self.freeze_btn.setImage_(sf_symbol("lock.open", size=10.5, weight=NSFontWeightMedium))
            self.freeze_btn.setContentTintColor_(NSColor.tertiaryLabelColor())
            self.freeze_btn.setToolTip_("Congelar mover: trava itens p/ acesso rápido sem ir ao Finder")
            self.title_lbl.setStringValue_("Prateleira")

    def toggleFreeze_(self, sender):
        self.frozen = not self.frozen
        self._sync_freeze_ui()
        self._save_state()

    def clearClicked_(self, sender):
        self.preview_ctrl.hide_immediately()
        self.items.clear()
        self._save_state()
        self.reload_items()

    def draggingEntered_(self, sender):
        return NSDragOperationCopy

    def performDragOperation_(self, sender):
        pboard = sender.draggingPasteboard()
        files = pboard.propertyListForType_(NSFilenamesPboardType)
        if files:
            for f in files:
                path = str(f)
                if path not in self.items:
                    self.items.append(path)
            self._save_state()
            self.reload_items()
            return True
        return False

    def remove_item(self, path: str):
        if path in self.items:
            self.items.remove(path)
            self._save_state()
            self.reload_items()

    def resizeSubviewsWithOldSize_(self, oldSize):
        objc.super(ShelfModuleView, self).resizeSubviewsWithOldSize_(oldSize)
        self.relayout()

    def relayout(self):
        w = self.bounds().size.width
        h = self.bounds().size.height
        if w <= 10 or h <= 10:
            return
        top_y = h - 16.0
        self.header_icon.setFrame_(NSMakeRect(8, top_y + 1, 11, 11))
        self.title_lbl.setFrame_(NSMakeRect(22, top_y, max(30.0, w - 64), 13))
        self.freeze_btn.setFrame_(NSMakeRect(w - 38, top_y - 1, 15, 15))
        self.clear_btn.setFrame_(NSMakeRect(w - 20, top_y - 1, 15, 15))

        cont_h = max(18.0, h - 18.0)
        self.container.setFrame_(NSMakeRect(6, 2, max(16.0, w - 12), cont_h))
        self.empty_label.setFrame_(NSMakeRect(0, (cont_h - 13) / 2.0, max(16.0, w - 12), 13))
        self.reload_items()

    def reload_items(self):
        valid = [p for p in self.items if os.path.exists(p)]
        if len(valid) != len(self.items):
            self.items = valid
            self._save_state()

        for sub in list(self.container.subviews()):
            if sub != self.empty_label:
                sub.removeFromSuperview()

        has_items = len(self.items) > 0
        self.empty_label.setHidden_(has_items)
        self.clear_btn.setHidden_(not has_items)

        cw = self.container.bounds().size.width
        ch = self.container.bounds().size.height
        tile = max(30.0, min(58.0, ch - 3.0))
        gap = 5.0
        y = max(0.0, (ch - tile) / 2.0)

        x = 0.0
        for path in self.items:
            if x + tile > cw:
                break
            chip = FileTileView.alloc().initWithFrame_path_previewCtrl_onRemove_isFrozenFn_dragModeFn_moveOnDrag_(
                NSMakeRect(x, y, tile, tile),
                path,
                self.preview_ctrl,
                self.remove_item,
                lambda: self.frozen,
                self.get_drag_mode_fn,
                True,
            )
            self.container.addSubview_(chip)
            x += tile + gap


# -------------------- MÓDULO 2: RECENTES (PRINTS E VÍDEOS) --------------------

class RecentsModuleView(NSView):
    def initWithFrame_previewCtrl_(self, frame, preview_ctrl):
        self = objc.super(RecentsModuleView, self).initWithFrame_(frame)
        if self is None:
            return None

        self.preview_ctrl = preview_ctrl
        self.page_index = 0
        self._per_page = 3
        self._items: list[str] = get_recent_captures(limit=40)

        self.header_icon = NSImageView.alloc().initWithFrame_(NSMakeRect(0, 0, 12, 12))
        sym = sf_symbol("photo.stack.fill", size=10.0, weight=NSFontWeightSemibold)
        if sym:
            self.header_icon.setImage_(sym)
            self.header_icon.setContentTintColor_(NSColor.secondaryLabelColor())
        self.addSubview_(self.header_icon)

        self.title_lbl = NSTextField.labelWithString_("Recentes")
        self.title_lbl.setFont_(NSFont.systemFontOfSize_weight_(10.0, NSFontWeightSemibold))
        self.title_lbl.setTextColor_(NSColor.secondaryLabelColor())
        self.addSubview_(self.title_lbl)

        self.prev_btn = NSButton.buttonWithImage_target_action_(
            sf_symbol("chevron.left", size=9.5, weight=NSFontWeightSemibold), self, "prevPage:"
        )
        self.prev_btn.setBordered_(False)
        self.prev_btn.setToolTip_("Mais recentes")
        self.addSubview_(self.prev_btn)

        self.page_lbl = NSTextField.labelWithString_("1/1")
        self.page_lbl.setAlignment_(1)
        self.page_lbl.setFont_(NSFont.monospacedDigitSystemFontOfSize_weight_(9.0, NSFontWeightMedium))
        self.page_lbl.setTextColor_(NSColor.tertiaryLabelColor())
        self.addSubview_(self.page_lbl)

        self.next_btn = NSButton.buttonWithImage_target_action_(
            sf_symbol("chevron.right", size=9.5, weight=NSFontWeightSemibold), self, "nextPage:"
        )
        self.next_btn.setBordered_(False)
        self.next_btn.setToolTip_("Prints anteriores")
        self.addSubview_(self.next_btn)

        self.container = NSView.alloc().initWithFrame_(frame)
        self.addSubview_(self.container)

        self.empty_label = NSTextField.labelWithString_("Sem prints/vídeos")
        self.empty_label.setAlignment_(1)
        self.empty_label.setFont_(NSFont.systemFontOfSize_(9.5))
        self.empty_label.setTextColor_(NSColor.tertiaryLabelColor())
        self.container.addSubview_(self.empty_label)

        self.relayout()
        return self

    def prevPage_(self, sender):
        if self.page_index > 0:
            self.preview_ctrl.hide_immediately()
            self.page_index -= 1
            self.render_page()

    def nextPage_(self, sender):
        total = max(1, (len(self._items) + self._per_page - 1) // self._per_page)
        if self.page_index + 1 < total:
            self.preview_ctrl.hide_immediately()
            self.page_index += 1
            self.render_page()

    def refresh(self):
        latest = get_recent_captures(limit=40)
        if latest != self._items:
            self._items = latest
            self.render_page()

    def resizeSubviewsWithOldSize_(self, oldSize):
        objc.super(RecentsModuleView, self).resizeSubviewsWithOldSize_(oldSize)
        self.relayout()

    def relayout(self):
        w = self.bounds().size.width
        h = self.bounds().size.height
        if w <= 10 or h <= 10:
            return
        top_y = h - 16.0
        self.header_icon.setFrame_(NSMakeRect(8, top_y + 1, 11, 11))
        self.title_lbl.setFrame_(NSMakeRect(22, top_y, max(30.0, w - 80), 13))

        nav_x = w - 58
        self.prev_btn.setFrame_(NSMakeRect(nav_x, top_y - 1, 14, 15))
        self.page_lbl.setFrame_(NSMakeRect(nav_x + 14, top_y, 26, 13))
        self.next_btn.setFrame_(NSMakeRect(nav_x + 40, top_y - 1, 14, 15))

        cont_h = max(18.0, h - 18.0)
        self.container.setFrame_(NSMakeRect(6, 2, max(16.0, w - 12), cont_h))
        self.empty_label.setFrame_(NSMakeRect(0, (cont_h - 13) / 2.0, max(16.0, w - 12), 13))
        self.render_page()

    def render_page(self):
        for sub in list(self.container.subviews()):
            if sub != self.empty_label:
                sub.removeFromSuperview()

        has_items = len(self._items) > 0
        self.empty_label.setHidden_(has_items)

        cw = self.container.bounds().size.width
        ch = self.container.bounds().size.height
        if cw < 24 or ch < 18:
            return

        tile = max(30.0, min(58.0, ch - 3.0))
        gap = 5.0
        self._per_page = max(1, int((cw + gap) // (tile + gap)))

        total_pages = max(1, (len(self._items) + self._per_page - 1) // self._per_page)
        self.page_index = max(0, min(self.page_index, total_pages - 1))

        self.page_lbl.setStringValue_(f"{self.page_index + 1}/{total_pages}")
        self.prev_btn.setEnabled_(self.page_index > 0)
        self.next_btn.setEnabled_(self.page_index + 1 < total_pages)
        self.prev_btn.setContentTintColor_(
            NSColor.secondaryLabelColor() if self.page_index > 0 else NSColor.quaternaryLabelColor()
        )
        self.next_btn.setContentTintColor_(
            NSColor.secondaryLabelColor()
            if (self.page_index + 1 < total_pages)
            else NSColor.quaternaryLabelColor()
        )

        start = self.page_index * self._per_page
        page_items = self._items[start : start + self._per_page]
        y = max(0.0, (ch - tile) / 2.0)
        x = 0.0
        for path in page_items:
            chip = FileTileView.alloc().initWithFrame_path_previewCtrl_onRemove_isFrozenFn_dragModeFn_moveOnDrag_(
                NSMakeRect(x, y, tile, tile), path, self.preview_ctrl, None, None, None, False
            )
            self.container.addSubview_(chip)
            x += tile + gap


# -------------------- MÓDULO 3: DOWNLOADS (LINHAS CLICÁVEIS) --------------------

class DownloadRowView(NSView):
    def initWithFrame_path_previewCtrl_(self, frame, file_path, preview_ctrl):
        self = objc.super(DownloadRowView, self).initWithFrame_(frame)
        if self is None:
            return None

        self.file_path = file_path
        self.preview_ctrl = preview_ctrl
        self._drag_start = None
        self._did_drag = False
        self._tracking_area = None

        self.setWantsLayer_(True)
        self.layer().setCornerRadius_(5.0)

        icon = NSWorkspace.sharedWorkspace().iconForFile_(file_path)
        self.icon_view = NSImageView.alloc().initWithFrame_(NSMakeRect(4, 2, 13, 13))
        self.icon_view.setImage_(icon)
        self.addSubview_(self.icon_view)

        try:
            size_str = format_bytes(os.path.getsize(file_path))
        except OSError:
            size_str = ""

        size_w = 46.0
        self.size_lbl = NSTextField.labelWithString_(size_str)
        self.size_lbl.setFrame_(NSMakeRect(frame.size.width - size_w - 4, 2, size_w, 13))
        self.size_lbl.setAlignment_(2)
        self.size_lbl.setFont_(NSFont.monospacedDigitSystemFontOfSize_weight_(9.0, NSFontWeightMedium))
        self.size_lbl.setTextColor_(NSColor.tertiaryLabelColor())
        self.size_lbl.setAutoresizingMask_(1)
        self.addSubview_(self.size_lbl)

        self.name_lbl = NSTextField.labelWithString_(os.path.basename(file_path))
        self.name_lbl.setFrame_(NSMakeRect(21, 2, max(30.0, frame.size.width - size_w - 27), 13))
        self.name_lbl.setFont_(NSFont.systemFontOfSize_(10.0))
        self.name_lbl.setLineBreakMode_(NSLineBreakByTruncatingMiddle)
        self.name_lbl.setTextColor_(NSColor.labelColor())
        self.name_lbl.setAutoresizingMask_(2)
        self.addSubview_(self.name_lbl)
        return self

    def updateTrackingAreas(self):
        objc.super(DownloadRowView, self).updateTrackingAreas()
        if self._tracking_area is not None:
            self.removeTrackingArea_(self._tracking_area)
        opts = NSTrackingMouseEnteredAndExited | NSTrackingActiveAlways | NSTrackingInVisibleRect
        self._tracking_area = NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), opts, self, None
        )
        self.addTrackingArea_(self._tracking_area)

    def mouseEntered_(self, event):
        self.layer().setBackgroundColor_(
            NSColor.colorWithSRGBRed_green_blue_alpha_(0.55, 0.55, 0.62, 0.24).CGColor()
        )
        self.preview_ctrl.schedule_show(self, self.file_path)

    def mouseExited_(self, event):
        self.layer().setBackgroundColor_(NSColor.clearColor().CGColor())
        self.preview_ctrl.schedule_hide()

    def mouseDown_(self, event):
        self._drag_start = event.locationInWindow()
        self._did_drag = False

    def mouseDragged_(self, event):
        if self._did_drag or self._drag_start is None:
            return
        pt = event.locationInWindow()
        dx = pt.x - self._drag_start.x
        dy = pt.y - self._drag_start.y
        if (dx * dx + dy * dy) < 16:
            return
        self._did_drag = True
        self.preview_ctrl.hide_immediately()
        url = NSURL.fileURLWithPath_(self.file_path)
        drag_item = NSDraggingItem.alloc().initWithPasteboardWriter_(url)
        icon = NSWorkspace.sharedWorkspace().iconForFile_(self.file_path)
        drag_item.setDraggingFrame_contents_(NSMakeRect(0, 0, 24, 24), icon)
        self.beginDraggingSessionWithItems_event_source_([drag_item], event, self)

    def mouseUp_(self, event):
        if not self._did_drag and os.path.exists(self.file_path):
            self.preview_ctrl.hide_immediately()
            NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(self.file_path))

    def rightMouseDown_(self, event):
        self.preview_ctrl.hide_immediately()
        menu = build_file_context_menu(self, self.file_path, can_remove=False)
        NSMenu.popUpContextMenu_withEvent_forView_(menu, event, self)

    def ctxCopyImage_(self, sender):
        copy_image_to_clipboard(self.file_path)

    def ctxCopyFile_(self, sender):
        copy_file_to_clipboard(self.file_path)

    def ctxQuickLook_(self, sender):
        subprocess.Popen(
            ["/usr/bin/qlmanage", "-p", self.file_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def ctxOpen_(self, sender):
        NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(self.file_path))

    def ctxReveal_(self, sender):
        NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_(
            [NSURL.fileURLWithPath_(self.file_path)]
        )

    def draggingSession_sourceOperationMaskForDraggingContext_(self, session, context):
        return NSDragOperationCopy | NSDragOperationGeneric


class DownloadsModuleView(NSView):
    def initWithFrame_previewCtrl_(self, frame, preview_ctrl):
        self = objc.super(DownloadsModuleView, self).initWithFrame_(frame)
        if self is None:
            return None

        self.preview_ctrl = preview_ctrl
        self._items: list[str] = get_recent_downloads(limit=25)

        self.header_icon = NSImageView.alloc().initWithFrame_(NSMakeRect(0, 0, 12, 12))
        sym = sf_symbol("arrow.down.circle.fill", size=10.0, weight=NSFontWeightSemibold)
        if sym:
            self.header_icon.setImage_(sym)
            self.header_icon.setContentTintColor_(NSColor.secondaryLabelColor())
        self.addSubview_(self.header_icon)

        self.title_lbl = NSTextField.labelWithString_("Downloads")
        self.title_lbl.setFont_(NSFont.systemFontOfSize_weight_(10.0, NSFontWeightSemibold))
        self.title_lbl.setTextColor_(NSColor.secondaryLabelColor())
        self.addSubview_(self.title_lbl)

        self.scroll = NSScrollView.alloc().initWithFrame_(frame)
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setDrawsBackground_(False)

        self.doc_view = FlippedView.alloc().initWithFrame_(NSMakeRect(0, 0, frame.size.width, 100))
        self.scroll.setDocumentView_(self.doc_view)
        self.addSubview_(self.scroll)

        self.relayout()
        return self

    def refresh(self):
        latest = get_recent_downloads(limit=25)
        if latest != self._items:
            self._items = latest
            self.render_rows()

    def resizeSubviewsWithOldSize_(self, oldSize):
        objc.super(DownloadsModuleView, self).resizeSubviewsWithOldSize_(oldSize)
        self.relayout()

    def relayout(self):
        w = self.bounds().size.width
        h = self.bounds().size.height
        if w <= 10 or h <= 10:
            return
        top_y = h - 16.0
        self.header_icon.setFrame_(NSMakeRect(8, top_y + 1, 11, 11))
        self.title_lbl.setFrame_(NSMakeRect(22, top_y, max(30.0, w - 30), 13))

        cont_h = max(16.0, h - 18.0)
        self.scroll.setFrame_(NSMakeRect(6, 2, max(16.0, w - 12), cont_h))
        self.render_rows()

    def render_rows(self):
        for sub in list(self.doc_view.subviews()):
            sub.removeFromSuperview()

        sw = max(60.0, self.scroll.bounds().size.width - 4)
        row_h = 17.0
        total_h = max(self.scroll.bounds().size.height, len(self._items) * row_h)
        self.doc_view.setFrame_(NSMakeRect(0, 0, sw, total_h))

        y = 0.0
        for path in self._items:
            row = DownloadRowView.alloc().initWithFrame_path_previewCtrl_(
                NSMakeRect(0, y, sw, row_h), path, self.preview_ctrl
            )
            self.doc_view.addSubview_(row)
            y += row_h


# -------------------- MÓDULO 4: NOTAS --------------------

class NotesModuleView(NSView):
    def initWithFrame_(self, frame):
        self = objc.super(NotesModuleView, self).initWithFrame_(frame)
        if self is None:
            return None

        self.header_icon = NSImageView.alloc().initWithFrame_(NSMakeRect(0, 0, 12, 12))
        sym = sf_symbol("note.text", size=10.0, weight=NSFontWeightSemibold)
        if sym:
            self.header_icon.setImage_(sym)
            self.header_icon.setContentTintColor_(NSColor.secondaryLabelColor())
        self.addSubview_(self.header_icon)

        self.title_lbl = NSTextField.labelWithString_("Notas")
        self.title_lbl.setFont_(NSFont.systemFontOfSize_weight_(10.0, NSFontWeightSemibold))
        self.title_lbl.setTextColor_(NSColor.secondaryLabelColor())
        self.addSubview_(self.title_lbl)

        self.scroll = NSScrollView.alloc().initWithFrame_(frame)
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setDrawsBackground_(False)

        self.text_view = NSTextView.alloc().initWithFrame_(self.scroll.bounds())
        self.text_view.setDrawsBackground_(False)
        self.text_view.setFont_(NSFont.systemFontOfSize_(10.5))
        self.text_view.setTextColor_(NSColor.labelColor())
        if NOTES_FILE.exists():
            self.text_view.setString_(NOTES_FILE.read_text(encoding="utf-8", errors="ignore"))

        self.scroll.setDocumentView_(self.text_view)
        self.addSubview_(self.scroll)
        self.relayout()
        return self

    def save_notes(self):
        try:
            NOTES_FILE.write_text(str(self.text_view.string()), encoding="utf-8")
        except OSError:
            pass

    def resizeSubviewsWithOldSize_(self, oldSize):
        objc.super(NotesModuleView, self).resizeSubviewsWithOldSize_(oldSize)
        self.relayout()

    def relayout(self):
        w = self.bounds().size.width
        h = self.bounds().size.height
        if w <= 10 or h <= 10:
            return
        top_y = h - 16.0
        self.header_icon.setFrame_(NSMakeRect(8, top_y + 1, 11, 11))
        self.title_lbl.setFrame_(NSMakeRect(22, top_y, max(30.0, w - 30), 13))
        self.scroll.setFrame_(NSMakeRect(6, 2, max(16.0, w - 12), max(16.0, h - 18.0)))


# -------------------- CONTAINER MODULAR --------------------

class SidePanelContainerView(NSView):
    def initWithFrame_modulesMap_onOpenConfig_(self, frame, modules_map, on_open_config):
        self = objc.super(SidePanelContainerView, self).initWithFrame_(frame)
        if self is None:
            return None

        self.modules_map = modules_map
        self.on_open_config = on_open_config
        self.active_ids: list[str] = []
        self._separators: list[NSBox] = []

        self.seg = NSSegmentedControl.alloc().initWithFrame_(NSMakeRect(8, 0, 140, 16))
        self.seg.setControlSize_(2)
        self.seg.setFont_(NSFont.systemFontOfSize_(9.5))
        self.seg.setTarget_(self)
        self.seg.setAction_("segChanged:")
        self.seg.setHidden_(True)
        self.addSubview_(self.seg)

        self.gear_btn = NSButton.buttonWithImage_target_action_(
            sf_symbol("gearshape.fill", size=9.5, weight=NSFontWeightMedium),
            self,
            "gearClicked:",
        )
        self.gear_btn.setBordered_(False)
        self.gear_btn.setContentTintColor_(NSColor.tertiaryLabelColor())
        self.gear_btn.setToolTip_("Personalizar Kanban e tamanhos")
        self.addSubview_(self.gear_btn)
        return self

    def gearClicked_(self, sender):
        if self.on_open_config:
            self.on_open_config()

    def segChanged_(self, sender):
        self.relayout()

    def set_modules(self, module_ids: list[str]):
        if module_ids == self.active_ids:
            return
        self.active_ids = list(module_ids)

        for mod_view in self.modules_map.values():
            if mod_view.superview() == self:
                mod_view.removeFromSuperview()

        for sep in self._separators:
            sep.removeFromSuperview()
        self._separators.clear()

        if self.active_ids:
            self.seg.setSegmentCount_(len(self.active_ids))
            for idx, mid in enumerate(self.active_ids):
                self.seg.setLabel_forSegment_(MODULE_META[mid][0], idx)
            if self.seg.selectedSegment() < 0 or self.seg.selectedSegment() >= len(self.active_ids):
                self.seg.setSelectedSegment_(0)

        for mid in self.active_ids:
            self.addSubview_(self.modules_map[mid])

        for _ in range(max(0, len(self.active_ids) - 1)):
            sep = NSBox.alloc().initWithFrame_(NSMakeRect(0, 0, 1, 10))
            sep.setBoxType_(NSBoxSeparator)
            self.addSubview_(sep)
            self._separators.append(sep)

        self.gear_btn.removeFromSuperview()
        self.addSubview_(self.gear_btn)
        self.relayout()

    def resizeSubviewsWithOldSize_(self, oldSize):
        objc.super(SidePanelContainerView, self).resizeSubviewsWithOldSize_(oldSize)
        self.relayout()

    def relayout(self):
        w = self.bounds().size.width
        h = self.bounds().size.height
        if w <= 10 or h <= 10 or not self.active_ids:
            return

        n = len(self.active_ids)
        side_by_side = (n == 1) or (w >= n * 160.0)

        if side_by_side:
            self.seg.setHidden_(True)
            col_w = w / float(n)
            for i, mid in enumerate(self.active_ids):
                mv = self.modules_map[mid]
                mv.setHidden_(False)
                mv.setFrame_(NSMakeRect(i * col_w, 0, col_w, h))
            for i, sep in enumerate(self._separators):
                sep.setHidden_(False)
                sep.setFrame_(NSMakeRect((i + 1) * col_w, 8, 1, max(10.0, h - 16)))

            self.gear_btn.setFrame_(NSMakeRect(w - 16, 2, 13, 13))
        else:
            self.seg.setHidden_(False)
            seg_w = min(w - 26, n * 76.0)
            self.seg.setFrame_(NSMakeRect(8, h - 18, seg_w, 16))
            self.gear_btn.setFrame_(NSMakeRect(w - 18, h - 17, 13, 13))

            for sep in self._separators:
                sep.setHidden_(True)

            sel = max(0, min(self.seg.selectedSegment(), n - 1))
            for i, mid in enumerate(self.active_ids):
                mv = self.modules_map[mid]
                if i == sel:
                    mv.setHidden_(False)
                    mv.setFrame_(NSMakeRect(0, 0, w, max(20.0, h - 18)))
                else:
                    mv.setHidden_(True)


# -------------------- JANELA DE REQUISITOS E PERMISSÕES --------------------

class PermissionsWindowController(NSObject):
    def initWithConfig_(self, cfg):
        self = objc.super(PermissionsWindowController, self).init()
        if self is None:
            return None
        self.cfg = cfg

        w, h = 470.0, 290.0
        rect = NSMakeRect(0, 0, w, h)
        style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, style, NSBackingStoreBuffered, False
        )
        self.window.setTitle_("Requisitos e Permissões — dockflow")
        self.window.center()
        self.window.setReleasedWhenClosed_(False)

        effect = NSVisualEffectView.alloc().initWithFrame_(rect)
        effect.setMaterial_(NSVisualEffectMaterialPopover)
        effect.setBlendingMode_(NSVisualEffectBlendingModeBehindWindow)
        effect.setState_(NSVisualEffectStateActive)
        self.window.setContentView_(effect)

        title = NSTextField.labelWithString_("Permissões recomendadas no macOS")
        title.setFrame_(NSMakeRect(20, h - 38, w - 40, 20))
        title.setFont_(NSFont.systemFontOfSize_weight_(13.5, NSFontWeightSemibold))
        effect.addSubview_(title)

        sub = NSTextField.labelWithString_(
            "Para medir o Dock com exatidão e listar seus prints/downloads sem falhas:"
        )
        sub.setFrame_(NSMakeRect(20, h - 60, w - 40, 16))
        sub.setFont_(NSFont.systemFontOfSize_(11.0))
        sub.setTextColor_(NSColor.secondaryLabelColor())
        effect.addSubview_(sub)

        # Linha 1: Acessibilidade
        self.ax_lbl = NSTextField.labelWithString_("")
        self.ax_lbl.setFrame_(NSMakeRect(20, h - 105, 290, 32))
        self.ax_lbl.setFont_(NSFont.systemFontOfSize_(11.0))
        effect.addSubview_(self.ax_lbl)

        self.ax_btn = NSButton.buttonWithTitle_target_action_("Autorizar", self, "askAX:")
        self.ax_btn.setBezelStyle_(NSBezelStyleRounded)
        self.ax_btn.setFrame_(NSMakeRect(w - 135, h - 100, 115, 26))
        effect.addSubview_(self.ax_btn)

        # Linha 2: Pastas Desktop / Downloads
        self.dir_lbl = NSTextField.labelWithString_("")
        self.dir_lbl.setFrame_(NSMakeRect(20, h - 155, 290, 32))
        self.dir_lbl.setFont_(NSFont.systemFontOfSize_(11.0))
        effect.addSubview_(self.dir_lbl)

        self.dir_btn = NSButton.buttonWithTitle_target_action_("Abrir Ajustes", self, "openFilesPrivacy:")
        self.dir_btn.setBezelStyle_(NSBezelStyleRounded)
        self.dir_btn.setFrame_(NSMakeRect(w - 135, h - 150, 115, 26))
        effect.addSubview_(self.dir_btn)

        # Linha 3: Iniciar com o sistema
        self.login_chk = NSButton.alloc().initWithFrame_(NSMakeRect(20, h - 196, 300, 20))
        self.login_chk.setButtonType_(3)
        self.login_chk.setTitle_("Iniciar dockflow junto com o Mac")
        self.login_chk.setTarget_(self)
        self.login_chk.setAction_("toggleLogin:")
        effect.addSubview_(self.login_chk)

        # Rodapé
        refresh_btn = NSButton.buttonWithTitle_target_action_("Verificar Novamente", self, "refreshClicked:")
        refresh_btn.setBezelStyle_(NSBezelStyleRounded)
        refresh_btn.setFrame_(NSMakeRect(20, 16, 150, 28))
        effect.addSubview_(refresh_btn)

        done_btn = NSButton.buttonWithTitle_target_action_("Concluir", self, "closeWin:")
        done_btn.setBezelStyle_(NSBezelStyleRounded)
        done_btn.setKeyEquivalent_("\r")
        done_btn.setFrame_(NSMakeRect(w - 102, 16, 82, 28))
        effect.addSubview_(done_btn)

        self.refresh_status()
        return self

    def refresh_status(self):
        ax_ok = bool(HAS_AX and AXIsProcessTrusted())
        self.ax_lbl.setStringValue_(
            f"{'✅' if ax_ok else '⚠️'} Acessibilidade (precisão exata do Dock)\n"
            f"{'Ativada' if ax_ok else 'Opcional, mas melhora detecção com janelas minimizadas'}"
        )
        self.ax_btn.setEnabled_(not ax_ok)

        desk_ok = check_folder_access(Path.home() / "Desktop")
        dl_ok = check_folder_access(Path.home() / "Downloads")
        files_ok = desk_ok and dl_ok
        self.dir_lbl.setStringValue_(
            f"{'✅' if files_ok else '⚠️'} Acesso a Desktop e Downloads\n"
            f"{'Permitido' if files_ok else 'Permita em Ajustes > Privacidade > Arquivos e Pastas'}"
        )
        self.login_chk.setState_(
            NSControlStateValueOn if is_login_item_enabled() else NSControlStateValueOff
        )

    def show(self):
        self.refresh_status()
        self.window.makeKeyAndOrderFront_(None)
        NSApp.activateIgnoringOtherApps_(True)

    def askAX_(self, sender):
        if HAS_AX:
            AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})
        NSWorkspace.sharedWorkspace().openURL_(
            NSURL.URLWithString_(
                "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
            )
        )

    def openFilesPrivacy_(self, sender):
        NSWorkspace.sharedWorkspace().openURL_(
            NSURL.URLWithString_(
                "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders"
            )
        )

    def toggleLogin_(self, sender):
        want = self.login_chk.state() == NSControlStateValueOn
        set_login_item_enabled(want)
        self.refresh_status()

    def refreshClicked_(self, sender):
        self.refresh_status()

    def closeWin_(self, sender):
        self.cfg["onboarding_done"] = True
        save_config(self.cfg)
        self.window.orderOut_(None)


# -------------------- JANELA DE PERSONALIZAÇÃO (KANBAN) --------------------

KANBAN_PASTEBOARD_PREFIX = "KANBAN_MOD:"


class KanbanCardView(NSView):
    def initWithFrame_moduleId_(self, frame, module_id):
        self = objc.super(KanbanCardView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.module_id = module_id
        self._drag_start = None
        self._did_drag = False

        self.setWantsLayer_(True)
        self.layer().setCornerRadius_(10.0)
        self.layer().setBackgroundColor_(
            NSColor.colorWithSRGBRed_green_blue_alpha_(0.55, 0.55, 0.62, 0.18).CGColor()
        )
        self.layer().setBorderWidth_(1.0)
        self.layer().setBorderColor_(
            NSColor.colorWithSRGBRed_green_blue_alpha_(0.60, 0.60, 0.65, 0.25).CGColor()
        )

        title, symbol, desc = MODULE_META[module_id]
        iv = NSImageView.alloc().initWithFrame_(NSMakeRect(10, 14, 18, 18))
        sym = sf_symbol(symbol, size=14.0, weight=NSFontWeightSemibold)
        if sym:
            iv.setImage_(sym)
            iv.setContentTintColor_(NSColor.controlAccentColor())
        self.addSubview_(iv)

        lbl = NSTextField.labelWithString_(title)
        lbl.setFrame_(NSMakeRect(34, 22, frame.size.width - 44, 15))
        lbl.setFont_(NSFont.systemFontOfSize_weight_(11.5, NSFontWeightSemibold))
        lbl.setTextColor_(NSColor.labelColor())
        self.addSubview_(lbl)

        sub = NSTextField.labelWithString_(desc)
        sub.setFrame_(NSMakeRect(34, 7, frame.size.width - 44, 13))
        sub.setFont_(NSFont.systemFontOfSize_(9.5))
        sub.setTextColor_(NSColor.secondaryLabelColor())
        self.addSubview_(sub)
        return self

    def mouseDown_(self, event):
        self._drag_start = event.locationInWindow()
        self._did_drag = False

    def mouseDragged_(self, event):
        if self._did_drag or self._drag_start is None:
            return
        pt = event.locationInWindow()
        dx = pt.x - self._drag_start.x
        dy = pt.y - self._drag_start.y
        if (dx * dx + dy * dy) < 9:
            return
        self._did_drag = True

        pb_item = NSPasteboardItem.alloc().init()
        pb_item.setString_forType_(KANBAN_PASTEBOARD_PREFIX + self.module_id, NSPasteboardTypeString)
        drag_item = NSDraggingItem.alloc().initWithPasteboardWriter_(pb_item)
        drag_item.setDraggingFrame_contents_(self.bounds(), None)
        self.beginDraggingSessionWithItems_event_source_([drag_item], event, self)

    def draggingSession_sourceOperationMaskForDraggingContext_(self, session, context):
        return NSDragOperationMove


class KanbanColumnView(NSView):
    def initWithFrame_colKey_title_onDrop_(self, frame, col_key, title, on_drop):
        self = objc.super(KanbanColumnView, self).initWithFrame_(frame)
        if self is None:
            return None

        self.col_key = col_key
        self.on_drop = on_drop
        self.module_ids: list[str] = []

        self.setWantsLayer_(True)
        self.layer().setCornerRadius_(12.0)
        self.layer().setBackgroundColor_(
            NSColor.colorWithSRGBRed_green_blue_alpha_(0.50, 0.50, 0.55, 0.10).CGColor()
        )
        self.layer().setBorderWidth_(1.0)
        self._set_highlight(False)

        self.registerForDraggedTypes_([NSPasteboardTypeString])

        lbl = NSTextField.labelWithString_(title)
        lbl.setFrame_(NSMakeRect(10, frame.size.height - 24, frame.size.width - 20, 16))
        lbl.setFont_(NSFont.systemFontOfSize_weight_(11.0, NSFontWeightSemibold))
        lbl.setTextColor_(NSColor.secondaryLabelColor())
        self.addSubview_(lbl)

        self.cards_container = NSView.alloc().initWithFrame_(
            NSMakeRect(8, 8, frame.size.width - 16, frame.size.height - 36)
        )
        self.addSubview_(self.cards_container)
        return self

    def _set_highlight(self, active: bool):
        if active:
            self.layer().setBorderColor_(NSColor.controlAccentColor().CGColor())
        else:
            self.layer().setBorderColor_(
                NSColor.colorWithSRGBRed_green_blue_alpha_(0.55, 0.55, 0.60, 0.22).CGColor()
            )

    def set_cards(self, module_ids: list[str]):
        self.module_ids = list(module_ids)
        for sub in list(self.cards_container.subviews()):
            sub.removeFromSuperview()

        cw = self.cards_container.bounds().size.width
        ch = self.cards_container.bounds().size.height
        card_h = 46.0
        gap = 8.0
        y = ch - card_h
        for mid in self.module_ids:
            card = KanbanCardView.alloc().initWithFrame_moduleId_(
                NSMakeRect(0, y, cw, card_h), mid
            )
            self.cards_container.addSubview_(card)
            y -= card_h + gap

    def draggingEntered_(self, sender):
        raw = sender.draggingPasteboard().stringForType_(NSPasteboardTypeString) or ""
        if raw.startswith(KANBAN_PASTEBOARD_PREFIX):
            self._set_highlight(True)
            return NSDragOperationMove
        return NSDragOperationNone

    def draggingExited_(self, sender):
        self._set_highlight(False)

    def performDragOperation_(self, sender):
        self._set_highlight(False)
        raw = sender.draggingPasteboard().stringForType_(NSPasteboardTypeString) or ""
        if not raw.startswith(KANBAN_PASTEBOARD_PREFIX):
            return False
        mod_id = raw[len(KANBAN_PASTEBOARD_PREFIX) :]
        if mod_id not in MODULE_META:
            return False

        loc = self.cards_container.convertPoint_fromView_(sender.draggingLocation(), None)
        ch = self.cards_container.bounds().size.height
        card_h = 46.0
        gap = 8.0
        rel_top = ch - loc.y
        insert_idx = max(0, min(len(self.module_ids), int(rel_top // (card_h + gap))))
        self.on_drop(mod_id, self.col_key, insert_idx)
        return True


class KanbanPrefsWindowController(NSObject):
    def initWithConfig_onUpdate_onOpenPerms_(self, cfg, on_update, on_open_perms):
        self = objc.super(KanbanPrefsWindowController, self).init()
        if self is None:
            return None

        self.cfg = cfg
        self.on_update = on_update
        self.on_open_perms = on_open_perms

        w, h = 620.0, 415.0
        rect = NSMakeRect(0, 0, w, h)
        style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, style, NSBackingStoreBuffered, False
        )
        self.window.setTitle_("Personalizar dockflow (Kanban)")
        self.window.center()
        self.window.setReleasedWhenClosed_(False)

        effect = NSVisualEffectView.alloc().initWithFrame_(rect)
        effect.setMaterial_(NSVisualEffectMaterialPopover)
        effect.setBlendingMode_(NSVisualEffectBlendingModeBehindWindow)
        effect.setState_(NSVisualEffectStateActive)
        self.window.setContentView_(effect)

        lbl_size = NSTextField.labelWithString_("Tamanho das Docks:")
        lbl_size.setFrame_(NSMakeRect(20, h - 42, 130, 16))
        lbl_size.setFont_(NSFont.systemFontOfSize_weight_(11.5, NSFontWeightSemibold))
        effect.addSubview_(lbl_size)

        self.size_seg = NSSegmentedControl.alloc().initWithFrame_(NSMakeRect(150, h - 45, 240, 22))
        self.size_seg.setSegmentCount_(3)
        self.size_seg.setLabel_forSegment_("Pequeno", 0)
        self.size_seg.setLabel_forSegment_("Médio (Dock)", 1)
        self.size_seg.setLabel_forSegment_("Grande", 2)
        size_map = {"small": 0, "medium": 1, "large": 2}
        self.size_seg.setSelectedSegment_(size_map.get(self.cfg["size"], 1))
        self.size_seg.setTarget_(self)
        self.size_seg.setAction_("sizeChanged:")
        effect.addSubview_(self.size_seg)

        self.login_chk = NSButton.alloc().initWithFrame_(NSMakeRect(410, h - 44, 195, 20))
        self.login_chk.setButtonType_(3)
        self.login_chk.setTitle_("Iniciar com o Mac")
        self.login_chk.setTarget_(self)
        self.login_chk.setAction_("toggleLogin:")
        effect.addSubview_(self.login_chk)

        lbl_drag = NSTextField.labelWithString_("Arrastar Prateleira:")
        lbl_drag.setFrame_(NSMakeRect(20, h - 74, 130, 16))
        lbl_drag.setFont_(NSFont.systemFontOfSize_weight_(11.5, NSFontWeightSemibold))
        effect.addSubview_(lbl_drag)

        self.drag_seg = NSSegmentedControl.alloc().initWithFrame_(NSMakeRect(150, h - 77, 290, 22))
        self.drag_seg.setSegmentCount_(2)
        self.drag_seg.setLabel_forSegment_("Mover p/ pastas (⌥=Copiar)", 0)
        self.drag_seg.setLabel_forSegment_("Sempre Copiar", 1)
        self.drag_seg.setSelectedSegment_(0 if self.cfg["drag_mode"] == "move" else 1)
        self.drag_seg.setTarget_(self)
        self.drag_seg.setAction_("dragModeChanged:")
        effect.addSubview_(self.drag_seg)

        perms_btn = NSButton.buttonWithTitle_target_action_("Permissões...", self, "openPerms:")
        perms_btn.setBezelStyle_(NSBezelStyleRounded)
        perms_btn.setFrame_(NSMakeRect(w - 122, h - 79, 102, 24))
        effect.addSubview_(perms_btn)

        col_y = 52.0
        col_h = h - 146.0
        gap = 12.0
        col_w = (w - 40.0 - gap * 2) / 3.0

        self.cols: dict[str, KanbanColumnView] = {}
        col_defs = [
            ("left", "Lado Esquerdo"),
            ("right", "Lado Direito"),
            ("hidden", "Ocultos"),
        ]
        for idx, (key, title) in enumerate(col_defs):
            cx = 20.0 + idx * (col_w + gap)
            col = KanbanColumnView.alloc().initWithFrame_colKey_title_onDrop_(
                NSMakeRect(cx, col_y, col_w, col_h), key, title, self.handle_drop
            )
            effect.addSubview_(col)
            self.cols[key] = col

        hint = NSTextField.labelWithString_(
            "Arraste os cartões entre colunas ou acima/abaixo para definir a ordem"
        )
        hint.setFrame_(NSMakeRect(20, 18, 390, 16))
        hint.setFont_(NSFont.systemFontOfSize_(10.5))
        hint.setTextColor_(NSColor.secondaryLabelColor())
        effect.addSubview_(hint)

        reset_btn = NSButton.buttonWithTitle_target_action_("Restaurar Padrão", self, "resetDefaults:")
        reset_btn.setBezelStyle_(NSBezelStyleRounded)
        reset_btn.setFrame_(NSMakeRect(w - 230, 12, 120, 28))
        effect.addSubview_(reset_btn)

        done_btn = NSButton.buttonWithTitle_target_action_("Concluído", self, "closeWin:")
        done_btn.setBezelStyle_(NSBezelStyleRounded)
        done_btn.setKeyEquivalent_("\r")
        done_btn.setFrame_(NSMakeRect(w - 102, 12, 82, 28))
        effect.addSubview_(done_btn)

        self.refresh_columns()
        return self

    def show(self):
        self.login_chk.setState_(
            NSControlStateValueOn if is_login_item_enabled() else NSControlStateValueOff
        )
        self.refresh_columns()
        self.window.makeKeyAndOrderFront_(None)
        NSApp.activateIgnoringOtherApps_(True)

    def refresh_columns(self):
        for key, col in self.cols.items():
            col.set_cards(self.cfg[key])

    def toggleLogin_(self, sender):
        want = self.login_chk.state() == NSControlStateValueOn
        set_login_item_enabled(want)

    def openPerms_(self, sender):
        if self.on_open_perms:
            self.on_open_perms()

    def handle_drop(self, mod_id: str, target_col: str, insert_idx: int):
        for key in ("left", "right", "hidden"):
            if mod_id in self.cfg[key]:
                if key == target_col and self.cfg[key].index(mod_id) < insert_idx:
                    insert_idx -= 1
                self.cfg[key].remove(mod_id)
        insert_idx = max(0, min(insert_idx, len(self.cfg[target_col])))
        self.cfg[target_col].insert(insert_idx, mod_id)
        save_config(self.cfg)
        self.refresh_columns()
        self.on_update()

    def sizeChanged_(self, sender):
        idx = self.size_seg.selectedSegment()
        self.cfg["size"] = ("small", "medium", "large")[idx]
        save_config(self.cfg)
        self.on_update()

    def dragModeChanged_(self, sender):
        self.cfg["drag_mode"] = "move" if self.drag_seg.selectedSegment() == 0 else "copy"
        save_config(self.cfg)
        self.on_update()

    def resetDefaults_(self, sender):
        for k, v in DEFAULT_CONFIG.items():
            self.cfg[k] = list(v) if isinstance(v, list) else v
        self.size_seg.setSelectedSegment_(1)
        self.drag_seg.setSelectedSegment_(0)
        save_config(self.cfg)
        self.refresh_columns()
        self.on_update()

    def closeWin_(self, sender):
        self.window.orderOut_(None)


# -------------------- APLICAÇÃO PRINCIPAL --------------------

def make_dock_panel(rect) -> tuple[DockPanel, NSVisualEffectView]:
    style = NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
    panel = DockPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        rect, style, NSBackingStoreBuffered, False
    )
    panel.setBecomesKeyOnlyIfNeeded_(True)
    effect = apply_glass_surface(panel, rect, corner_radius=16.0)
    return panel, effect


class AppDelegate(NSObject):
    def applicationDidFinishLaunching_(self, notification):
        try:
            logging.info("Iniciando dockflow...")
            NSApp.setActivationPolicy_(NSApplicationActivationPolicyAccessory)

            self.cfg = load_config()
            self.visible = True
            self.preview_ctrl = HoverPreviewController.alloc().init()
            self.prefs_ctrl = None
            self.perms_ctrl = None

            self.shelf_mod = ShelfModuleView.alloc().initWithFrame_previewCtrl_getDragModeFn_(
                NSMakeRect(0, 0, 200, 60), self.preview_ctrl, lambda: self.cfg["drag_mode"]
            )
            self.recents_mod = RecentsModuleView.alloc().initWithFrame_previewCtrl_(
                NSMakeRect(0, 0, 200, 60), self.preview_ctrl
            )
            self.downloads_mod = DownloadsModuleView.alloc().initWithFrame_previewCtrl_(
                NSMakeRect(0, 0, 200, 60), self.preview_ctrl
            )
            self.notes_mod = NotesModuleView.alloc().initWithFrame_(NSMakeRect(0, 0, 200, 60))

            self.modules_map = {
                "shelf": self.shelf_mod,
                "recents": self.recents_mod,
                "downloads": self.downloads_mod,
                "notes": self.notes_mod,
            }

            self.setup_status_bar()

            left_rect, right_rect = self.compute_panel_rects()
            self.left_panel, left_effect = make_dock_panel(left_rect or NSMakeRect(12, 5, 240, 56))
            self.left_container = SidePanelContainerView.alloc().initWithFrame_modulesMap_onOpenConfig_(
                left_effect.bounds(), self.modules_map, self.open_prefs
            )
            self.left_container.setAutoresizingMask_(18)
            left_effect.addSubview_(self.left_container)

            self.right_panel, right_effect = make_dock_panel(right_rect or NSMakeRect(500, 5, 260, 56))
            self.right_container = SidePanelContainerView.alloc().initWithFrame_modulesMap_onOpenConfig_(
                right_effect.bounds(), self.modules_map, self.open_prefs
            )
            self.right_container.setAutoresizingMask_(18)
            right_effect.addSubview_(self.right_container)

            self.apply_layout_config()

            self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                1.5, self, "tick:", None, True
            )

            # Abre assistente de permissões na 1ª execução se faltar algum requisito
            needs_ax = HAS_AX and not AXIsProcessTrusted()
            needs_dirs = not (
                check_folder_access(Path.home() / "Desktop")
                and check_folder_access(Path.home() / "Downloads")
            )
            if not self.cfg.get("onboarding_done") and (needs_ax or needs_dirs):
                AppHelper.callAfter(self.open_perms)

            logging.info("dockflow iniciado com sucesso.")
        except Exception as exc:
            logging.exception("Erro fatal ao iniciar dockflow")
            alert = NSAlert.alloc().init()
            alert.setMessageText_("Erro ao iniciar o dockflow")
            alert.setInformativeText_(f"{exc}\n\nDetalhes em:\n{LOG_FILE}")
            alert.runModal()
            NSApp.terminate_(None)

    def open_prefs(self):
        if self.prefs_ctrl is None:
            self.prefs_ctrl = KanbanPrefsWindowController.alloc().initWithConfig_onUpdate_onOpenPerms_(
                self.cfg, self.apply_layout_config, self.open_perms
            )
        self.prefs_ctrl.show()

    def open_perms(self):
        if self.perms_ctrl is None:
            self.perms_ctrl = PermissionsWindowController.alloc().initWithConfig_(self.cfg)
        self.perms_ctrl.show()

    def apply_layout_config(self):
        self.preview_ctrl.hide_immediately()
        self.left_container.set_modules(self.cfg["left"])
        self.right_container.set_modules(self.cfg["right"])
        left_rect, right_rect = self.compute_panel_rects()
        self._apply_panel_rects(left_rect, right_rect)

    def compute_panel_rects(self):
        screen = NSScreen.screens()[0]
        sw = float(screen.frame().size.width)
        orientation, dock = get_dock_geometry()

        size_mode = self.cfg.get("size", "medium")
        edge = 12.0
        dock_gap = 16.0
        min_side_w = 175.0

        def target_height(dock_h: float) -> float:
            if size_mode == "small":
                return 48.0
            if size_mode == "large":
                return 102.0
            return max(48.0, min(dock_h, 94.0))

        def ideal_width(module_count: int) -> float:
            return 280.0 if module_count <= 1 else min(480.0, 210.0 * module_count + 40.0)

        has_left = len(self.cfg["left"]) > 0
        has_right = len(self.cfg["right"]) > 0

        if not dock:
            panel_h = target_height(58.0)
            panel_y = 6.0
            l_w = min(sw * 0.42, ideal_width(len(self.cfg["left"])))
            r_w = min(sw * 0.45, ideal_width(len(self.cfg["right"])))
            return (
                NSMakeRect(edge, panel_y, l_w, panel_h) if has_left else None,
                NSMakeRect(sw - r_w - edge, panel_y, r_w, panel_h) if has_right else None,
            )

        dx, dy, dw, dh = dock

        if orientation == "bottom":
            panel_h = target_height(dh)
            side_y = max(4.0, dy + (dh - panel_h) / 2.0) if panel_h <= dh else dy
            above_y = dy + dh + 12.0

            left_rect = None
            if has_left:
                avail_left = (dx - dock_gap) - edge
                target_l = ideal_width(len(self.cfg["left"]))
                if avail_left >= min_side_w:
                    left_w = min(avail_left, max(target_l, avail_left * 0.90))
                    left_x = edge + (avail_left - left_w) / 2.0
                    left_rect = NSMakeRect(left_x, side_y, left_w, panel_h)
                else:
                    left_w = min(sw * 0.44, target_l)
                    left_x = edge + max(0.0, (sw * 0.46 - left_w) / 2.0)
                    left_rect = NSMakeRect(left_x, above_y, left_w, panel_h)

            right_rect = None
            if has_right:
                right_start = dx + dw + dock_gap
                avail_right = (sw - edge) - right_start
                target_r = ideal_width(len(self.cfg["right"]))
                if avail_right >= min_side_w:
                    right_w = min(avail_right, max(target_r, avail_right * 0.90))
                    right_x = right_start + (avail_right - right_w) / 2.0
                    right_rect = NSMakeRect(right_x, side_y, right_w, panel_h)
                else:
                    right_w = min(sw * 0.44, target_r)
                    zone_start = sw * 0.54
                    right_x = zone_start + max(0.0, (sw - edge - zone_start - right_w) / 2.0)
                    right_rect = NSMakeRect(right_x, above_y, right_w, panel_h)

            return left_rect, right_rect

        panel_h = target_height(60.0)
        panel_y = 8.0
        if orientation == "left":
            start_x = dx + dw + dock_gap
            avail = sw - start_x - edge
            l_w = min(avail * 0.45, 310.0)
            r_w = min(avail * 0.48, 360.0)
            return (
                NSMakeRect(start_x, panel_y, l_w, panel_h) if has_left and l_w >= 100 else None,
                NSMakeRect(sw - r_w - edge, panel_y, r_w, panel_h) if has_right and r_w >= 100 else None,
            )

        end_x = dx - dock_gap
        avail = end_x - edge
        l_w = min(avail * 0.45, 310.0)
        r_w = min(avail * 0.48, 360.0)
        return (
            NSMakeRect(edge, panel_y, l_w, panel_h) if has_left and l_w >= 100 else None,
            NSMakeRect(end_x - r_w, panel_y, r_w, panel_h) if has_right and r_w >= 100 else None,
        )

    def _apply_panel_rects(self, left_rect, right_rect):
        if not self.visible:
            return
        if left_rect is not None:
            if self.left_panel.frame() != left_rect:
                self.left_panel.setFrame_display_(left_rect, True)
            self.left_panel.orderFront_(None)
        else:
            self.left_panel.orderOut_(None)

        if right_rect is not None:
            if self.right_panel.frame() != right_rect:
                self.right_panel.setFrame_display_(right_rect, True)
            self.right_panel.orderFront_(None)
        else:
            self.right_panel.orderOut_(None)

    def setup_status_bar(self):
        self.status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(
            NSVariableStatusItemLength
        )
        btn = self.status_item.button()
        icon = sf_symbol("dock.rectangle", size=14.0, weight=NSFontWeightMedium)
        if icon is not None:
            icon.setTemplate_(True)
            btn.setImage_(icon)
        else:
            btn.setTitle_("◫")

        menu = NSMenu.alloc().init()

        prefs_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Personalizar Layout (Kanban)...", "openPrefsMenu:", ","
        )
        prefs_item.setTarget_(self)
        menu.addItem_(prefs_item)

        perms_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Requisitos e Permissões...", "openPermsMenu:", ""
        )
        perms_item.setTarget_(self)
        menu.addItem_(perms_item)

        self.login_menu_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Iniciar com o Mac", "toggleLoginMenu:", ""
        )
        self.login_menu_item.setTarget_(self)
        self.login_menu_item.setState_(
            NSControlStateValueOn if is_login_item_enabled() else NSControlStateValueOff
        )
        menu.addItem_(self.login_menu_item)

        menu.addItem_(NSMenuItem.separatorItem())

        toggle_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Mostrar / Ocultar Painéis", "togglePanels:", ""
        )
        toggle_item.setTarget_(self)
        menu.addItem_(toggle_item)

        clear_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Limpar Prateleira", "clearShelf:", ""
        )
        clear_item.setTarget_(self)
        menu.addItem_(clear_item)

        menu.addItem_(NSMenuItem.separatorItem())

        quit_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Sair", "terminateApp:", "q"
        )
        quit_item.setTarget_(self)
        menu.addItem_(quit_item)

        self.status_item.setMenu_(menu)

    def openPrefsMenu_(self, sender):
        self.open_prefs()

    def openPermsMenu_(self, sender):
        self.open_perms()

    def toggleLoginMenu_(self, sender):
        want = not is_login_item_enabled()
        set_login_item_enabled(want)
        self.login_menu_item.setState_(
            NSControlStateValueOn if is_login_item_enabled() else NSControlStateValueOff
        )

    def togglePanels_(self, sender):
        self.visible = not self.visible
        if self.visible:
            left_rect, right_rect = self.compute_panel_rects()
            self._apply_panel_rects(left_rect, right_rect)
        else:
            self.preview_ctrl.hide_immediately()
            self.left_panel.orderOut_(None)
            self.right_panel.orderOut_(None)

    def clearShelf_(self, sender):
        self.shelf_mod.clearClicked_(sender)

    def terminateApp_(self, sender):
        self.preview_ctrl.hide_immediately()
        self.shelf_mod._save_state()
        self.notes_mod.save_notes()
        save_config(self.cfg)
        NSApp.terminate_(None)

    def tick_(self, timer):
        self.recents_mod.refresh()
        self.downloads_mod.refresh()
        self.notes_mod.save_notes()
        left_rect, right_rect = self.compute_panel_rects()
        self._apply_panel_rects(left_rect, right_rect)


def _excepthook(exc_type, exc_value, exc_tb):
    logging.error("Exceção não tratada:\n%s", "".join(traceback.format_exception(exc_type, exc_value, exc_tb)))


def main():
    sys.excepthook = _excepthook
    app = NSApplication.sharedApplication()
    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)
    AppHelper.runEventLoop()


if __name__ == "__main__":
    main()