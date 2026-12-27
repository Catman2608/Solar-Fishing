# Imports
# GUI (Primary And Fallback)
import webview
from tkinter import messagebox
# Text Parsing
import json
import re
# Misc
import traceback
import threading
import subprocess
import requests
import io
import base64
from collections import deque
import time
import sys
import webbrowser
import os
import shutil
import math
import random
from pathlib import Path
# Computer Vision
import cv2
import numpy as np
# Capture
if sys.platform == "win32":
    try:
        import dxcam
    except:
        dxcam = None
else:
    dxcam = None
import mss
# Keyboard And Mouse Clicks (Platform-specific)
from pynput.keyboard import Listener as KeyListener, Key
from pynput import keyboard, mouse
from pynput.keyboard import Controller as KeyboardController
from pynput.mouse import Controller as MouseController
from pynput.mouse import Button
import ctypes
if sys.platform == "win32":
    from ctypes import wintypes
    try:
        import pygetwindow as gw
    except ImportError:
        gw = None
elif sys.platform == "darwin":
    import Quartz
    import AppKit
    from AppKit import NSScreen, NSWorkspace
elif sys.platform == "linux":
    from Xlib import X, XK, display as Xdisplay
    from Xlib.ext import xtest
# Check For OCR
try:
    import pytesseract
    possible = shutil.which("tesseract")
    if possible:
        pytesseract.pytesseract.tesseract_cmd = possible
except (ImportError, OSError):
    pytesseract = None
# Define Platform-Specific Constants
# All Platforms
keyboard_controller = KeyboardController()
mouse_controller = MouseController()
APP_VERSION = "2026.12.3"
BETA_VERSION = 1
DEVELOPER = "Catman2608"

def _version_components(version):
    """Parse a dotted numeric version into comparable integer components."""
    parts = str(version).split(".")
    if not parts or any(not part.isdigit() for part in parts):
        raise ValueError(f"Invalid app version: {version}")
    return tuple(int(part) for part in parts)

def _compare_versions(left, right):
    left_parts = _version_components(left)
    right_parts = _version_components(right)
    width = max(len(left_parts), len(right_parts))
    left_parts += (0,) * (width - len(left_parts))
    right_parts += (0,) * (width - len(right_parts))
    return (left_parts > right_parts) - (left_parts < right_parts)

def load_misc_settings(last_config_path):
    try:
        with open(last_config_path, "r", encoding="utf-8") as file:
            data = json.load(file)
        return data

    except:
        return {}

def get_macos_menu_offset():
    if sys.platform != "darwin":
        return 0

    try:
        screen = AppKit.NSScreen.mainScreen()
        full_frame = screen.frame()
        visible_frame = screen.visibleFrame()
        return int(full_frame.size.height - visible_frame.size.height)

    except Exception:
        return 0

if sys.platform == "darwin":
    import Quartz
    _QUARTZ_SRGB_COLOR_SPACE = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
    # Cache display P3 color space (what MSS typically returns on modern Macs)
    _QUARTZ_P3_COLOR_SPACE = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceDisplayP3)
else:
    _QUARTZ_SRGB_COLOR_SPACE = None
    _QUARTZ_P3_COLOR_SPACE = None
def mss_to_srgb_numpy(image, source_is_p3=True):
    """
    Convert an untagged raw MSS/Fastgrab frame buffer from Display P3 to sRGB
    using macOS native ColorSync engine for identical Quartz output.
    """
    if image is None or getattr(image, "ndim", 0) != 3 or image.shape[2] not in (3, 4):
        return image

    if sys.platform != "darwin" or not source_is_p3:
        bgr = image[:, :, :3]
        return bgr if bgr.flags["C_CONTIGUOUS"] else np.ascontiguousarray(bgr)

    height, width = image.shape[:2]
    # 1. Ensure input buffer is BGRA (4 channels required by CGDataProvider)
    if image.shape[2] == 3:
        bgra = np.empty((height, width, 4), dtype=np.uint8)
        bgra[:, :, :3] = image
        bgra[:, :, 3] = 255
    else:
        bgra = image
    # 2. Wrap raw NumPy buffer in CGImage tagged as Display P3
    bytes_per_row = width * 4
    provider = Quartz.CGDataProviderCreateWithData(None, bgra.tobytes(), len(bgra.tobytes()), None)
    src_cg_image = Quartz.CGImageCreate(
        width, height, 8, 32, bytes_per_row,
        _QUARTZ_P3_COLOR_SPACE,
        Quartz.kCGImageAlphaPremultipliedFirst | Quartz.kCGBitmapByteOrder32Little,
        provider, None, False, Quartz.kCGRenderingIntentDefault
    )
    # 3. Draw into an sRGB context (CoreGraphics handles exact ColorSync transformation)
    out_raw = np.empty((height, width, 4), dtype=np.uint8)
    context = Quartz.CGBitmapContextCreate(out_raw, width, height, 8, bytes_per_row, _QUARTZ_SRGB_COLOR_SPACE, Quartz.kCGImageAlphaPremultipliedLast | Quartz.kCGBitmapByteOrder32Big)
    Quartz.CGContextDrawImage(context, Quartz.CGRectMake(0, 0, width, height), src_cg_image)
    # 4. Extract BGR uint8 result matching Quartz/MSS consumers
    return np.ascontiguousarray(out_raw[:, :, :3][:, :, ::-1])

def cgimage_to_srgb_numpy(image):
    if sys.platform == "darwin":
        width = Quartz.CGImageGetWidth(image)
        height = Quartz.CGImageGetHeight(image)
        bytes_per_row = width * 4
        raw = np.empty((height, width, 4), dtype=np.uint8)
        context = Quartz.CGBitmapContextCreate(raw, width, height, 8, bytes_per_row, _QUARTZ_SRGB_COLOR_SPACE, Quartz.kCGImageAlphaPremultipliedLast | Quartz.kCGBitmapByteOrder32Big)
        if context is None:
            return None

        Quartz.CGContextDrawImage(context, Quartz.CGRectMake(0, 0, width, height), image)
        return raw[:, :, :3][:, :, ::-1]

    return image

def get_primary_work_area():
    """Return the usable primary screen area, excluding system UI."""
    try:
        # Windows
        if sys.platform == "win32":
            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            rect = RECT()
            SPI_GETWORKAREA = 0x0030

            ctypes.windll.user32.SystemParametersInfoW(
                SPI_GETWORKAREA, 0, ctypes.byref(rect), 0
            )

            return {
                "left": rect.left,
                "top": rect.top,
                "width": rect.right - rect.left,
                "height": rect.bottom - rect.top,
            }

        # macOS
        elif sys.platform == "darwin":
            screen = NSScreen.mainScreen()
            frame = screen.frame()
            visible = screen.visibleFrame()

            # Cocoa uses bottom-left origin; convert to top-left coordinates.
            return {
                "left": int(visible.origin.x),
                "top": int(frame.size.height - (visible.origin.y + visible.size.height)),
                "width": int(visible.size.width),
                "height": int(visible.size.height),
            }

        # Linux (X11)
        elif sys.platform.startswith("linux"):
            d = _get_xdisplay()
            root = d.screen().root

            workarea_atom = d.intern_atom("_NET_WORKAREA")
            prop = root.get_full_property(workarea_atom, X.AnyPropertyType)

            if prop and prop.value is not None and len(prop.value) >= 4:
                x, y, width, height = map(int, prop.value[:4])

                return {
                    "left": x,
                    "top": y,
                    "width": width,
                    "height": height,
                }

    except Exception:
        pass

    # Last-resort full-screen fallback
    return {
        "left": SCREEN_LEFT,
        "top": SCREEN_TOP,
        "width": SCREEN_WIDTH,
        "height": SCREEN_HEIGHT,
    }

# Reload
def reload_page(skip=True):
    if skip == False:
        return

    if sys.platform == "win32":
        # Wrap in quotes to prevent compilation issues
        args = [sys.executable, f'"{sys.argv[0]}"'] + sys.argv[1:]
        os.execv(sys.executable, args)
    else:
        # os.execv does not use a shell, so do not wrap the script path in quotes.
        # Extra quotes become part of the filename and fail on macOS/Linux.
        args = [sys.executable] + list(sys.argv)
        os.execv(sys.executable, args)
# MSS screen dimensions and attribute checking
try:
    MSS = mss.MSS
except AttributeError:
    MSS = mss.mss
with MSS() as _sct:
    if len(_sct.monitors) > 1:
        _m = _sct.monitors[1]   # Primary monitor
    else:
        _m = _sct.monitors[0]   # Fallback: only one entry exists
    SCREEN_WIDTH  = _m["width"]
    SCREEN_HEIGHT = _m["height"]
    SCREEN_LEFT   = _m["left"]
    SCREEN_TOP    = _m["top"]
HALF_WIDTH = int(SCREEN_WIDTH / 2)
HALF_HEIGHT = int(SCREEN_HEIGHT / 2)
# Windows (Transparency And Ctypes Windll)
if sys.platform == "win32":
    windll = ctypes.windll.user32
    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    # Ctypes GUI Constants
    SW_MAXIMIZE = 3
    user32 = ctypes.windll.user32
    user32.GetWindowLongW.restype = wintypes.LONG
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.restype = wintypes.LONG
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
    user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
    user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, ctypes.c_byte, wintypes.DWORD]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [
        wintypes.HWND,
        ctypes.c_int
    ]
    # Set Dpi Awareness Early To Ensure Consistent Coordinate Handling
    try:
        windll.shcore.SetProcessDpiAwareness(1)  # PROCESS_PER_MONITOR_DPI_AWARE
        # Dpi Awareness Successfully Set
    except:
        try:
            windll.user32.SetProcessDPIAware()  # Fallback for older Windows
            # Dpi Awareness Set (Fallback Method)
        except:
            pass  # DPI awareness could not be set - coordinates may be inconsistent

    # Windows Api Related Functions
    def get_scale_factor():
        return 1

    def _get_hwnd(window):
        """Return a Windows HWND int from a pywebview window/native object."""
        native = getattr(window, "native", window)
        candidates = (
            native,
            getattr(native, "Handle", None),  # WinForms BrowserForm -> System.IntPtr
            getattr(window, "Handle", None),
            getattr(window, "hwnd", None),
        )
        for candidate in candidates:
            if not candidate:
                continue

            if isinstance(candidate, int):
                return candidate

            if hasattr(candidate, "value") and candidate.value:
                return int(candidate.value)

            if hasattr(candidate, "ToInt64"):
                value = int(candidate.ToInt64())
                if value:
                    return value

            if hasattr(candidate, "ToInt32"):
                value = int(candidate.ToInt32())
                if value:
                    return value

            try:
                value = int(candidate)
            except (TypeError, ValueError):
                continue

            if value:
                return value

        return None

# macOS (Keyboard, Scale Factor, Mouse Button, ScreenCaptureKit)
elif sys.platform == "darwin":
    # ScreenCaptureKit (preferred capture backend on macOS 12.3+)
    try:
        import ScreenCaptureKit as _SCK
        from ScreenCaptureKit import (
            SCShareableContent,
            SCContentFilter,
            SCStreamConfiguration,
            SCStream,
            SCStreamOutputType,
            SCStreamOutputTypeScreen,
        )
        from Foundation import NSDate, NSObject
        from Foundation import NSRunLoop
        import objc
        _SCK_AVAILABLE = True
        # PyObjC exposes the enum as a NewType. Cases are module constants
        # (SCStreamOutputTypeScreen == 0), not attributes of the NewType.
        _SCK_OUTPUT_SCREEN = SCStreamOutputTypeScreen
    except Exception as e:
        _SCK = None
        SCShareableContent = None
        SCContentFilter = None
        SCStreamConfiguration = None
        SCStream = None
        SCStreamOutputType = None
        NSDate = None
        NSObject = None
        objc = None
        _SCK_AVAILABLE = False
        _SCK_OUTPUT_SCREEN = 0
    _scale_cache = None
    MAC_KEY_MAP = {
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
        "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20,
        "4": 21, "6": 22, "5": 23, "equal": 24, "9": 25, "7": 26, "minus": 27, "-": 27, "8": 28, "0": 29, "o": 31,
        "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "quote": 39, "apostrophe": 39, "k": 40, "semicolon": 41, "comma": 43, "slash": 44, "n": 45,
        "m": 46, "period": 47, "space": 49, "return": 36, "enter": 76, "tab": 48, "backspace": 51, "delete": 51, "escape": 53,
        "command": 55, "cmd": 55, "shift": 56, "option": 58, "alt": 58, "control": 59, "ctrl": 59,
    }
    _QUARTZ_KEY_SOURCE = None

    def _get_quartz_key_source():
        # Private Source So Posted Keys Do Not Inherit Hardware Command/Fn/Globe State
        global _QUARTZ_KEY_SOURCE
        if _QUARTZ_KEY_SOURCE is None:
            _QUARTZ_KEY_SOURCE = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStatePrivate)
            try:
                Quartz.CGEventSourceSetLocalEventsSuppressionInterval(_QUARTZ_KEY_SOURCE, 0.0)
            except Exception:
                pass

        return _QUARTZ_KEY_SOURCE

    def get_scale_factor():
        global _scale_cache
        if _scale_cache is not None:
            return _scale_cache

        try:
            _scale_cache = float(AppKit.NSScreen.mainScreen().backingScaleFactor())
        except Exception:
            _scale_cache = 1.0
        return _scale_cache

    def get_mouse_position():
        event = Quartz.CGEventCreate(None)
        loc = Quartz.CGEventGetLocation(event)
        return loc.x, loc.y

    def _move_mouse(x, y):
        """Expects logical points."""
        point = Quartz.CGPointMake(x, y)
        Quartz.CGWarpMouseCursorPosition(point)
        Quartz.CGAssociateMouseAndMouseCursorPosition(True)
    def _warp_mouse(x, y):
        """
        Instantly warps the mouse cursor to the given (x, y) coordinates
        without generating mouse-motion events.
        """
        # Define the target point
        point = Quartz.CGPointMake(float(x), float(y))
        event = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, point, Quartz.kCGMouseButtonLeft)
        # Warp the cursor
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
    def _mouse_event(button="left", press=True, x=None, y=None):
        """Unified cross-platform mouse event.
        button: 'left'/'right'/'middle' or 1/2/3
        press=True → down, False → up
        """
        if x is None or y is None:
            x, y = get_mouse_position()
        # Map Button → (Quartz Button Constant, Down Event, Up Event)
        button_map = {
            "left":   (Quartz.kCGMouseButtonLeft, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp),
            1:        (Quartz.kCGMouseButtonLeft, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp),
            "right":  (Quartz.kCGMouseButtonRight,Quartz.kCGEventRightMouseDown,Quartz.kCGEventRightMouseUp),
            3:        (Quartz.kCGMouseButtonRight,Quartz.kCGEventRightMouseDown,Quartz.kCGEventRightMouseUp),
            "middle": (Quartz.kCGMouseButtonCenter, Quartz.kCGEventOtherMouseDown,Quartz.kCGEventOtherMouseUp),
            2:        (Quartz.kCGMouseButtonCenter, Quartz.kCGEventOtherMouseDown,Quartz.kCGEventOtherMouseUp),
        }
        key = button.lower() if isinstance(button, str) else button
        if key not in button_map:
            key = "left"
        btn, down_evt, up_evt = button_map[key]
        event_type = down_evt if press else up_evt
        event = Quartz.CGEventCreateMouseEvent(None, event_type, Quartz.CGPointMake(float(x), float(y)), btn)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
    def send_key(key, delay=0.05, click_type=0, flags=0):
        """
        Send a keyboard event.
        click_type:
            0 = click (press + release)   [default]
            1 = hold (press only)
            2 = release (release only)
        flags: Quartz modifier mask. Default 0 so Globe/Fn is never inherited.
        """
        keycode = MAC_KEY_MAP.get(str(key).lower())
        if keycode is None:
            return

        source = _get_quartz_key_source()
        def _post_key(down):
            event = Quartz.CGEventCreateKeyboardEvent(source, keycode, down)
            if event is None:
                return

            # Explicit Flags Only. A Null Source Inherits Combined Session Flags,
            # Often Including Globe/Fn. Two Letters Then Look Like A Double
            # Globe Tap And macOS Opens Siri / Type To Siri / Dictation.
            Quartz.CGEventSetFlags(event, flags or 0)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        if click_type == 1:           # Hold (press only)
            _post_key(True)
        elif click_type == 2:         # Release only
            _post_key(False)
        else:                         # Click (press + release)
            _post_key(True)
            time.sleep(delay)
            _post_key(False)
    def send_hotkey(modifier, key, delay=0.05):
        """Modifier Down, Key Click With That Flag, Modifier Up."""
        flag_map = {
            "command": Quartz.kCGEventFlagMaskCommand,
            "cmd": Quartz.kCGEventFlagMaskCommand,
            "shift": Quartz.kCGEventFlagMaskShift,
            "option": Quartz.kCGEventFlagMaskAlternate,
            "alt": Quartz.kCGEventFlagMaskAlternate,
            "control": Quartz.kCGEventFlagMaskControl,
            "ctrl": Quartz.kCGEventFlagMaskControl,
        }
        flag = flag_map.get(str(modifier).lower(), 0)
        send_key(modifier, click_type=1, flags=flag)
        time.sleep(0.02)
        send_key(key, delay=delay, flags=flag)
        time.sleep(0.02)
        send_key(modifier, click_type=2, flags=0)
# Linux (Mouse Positions And Xdisplay)
elif sys.platform.startswith("linux"):
    _xdisplay = None

    def _get_xdisplay():
        global _xdisplay
        if _xdisplay is None:
            _xdisplay = Xdisplay.Display()
        return _xdisplay

    def get_scale_factor():
        """
        X11 normally works in physical pixels.
        Return 1.0 unless you implement desktop-specific scaling detection.
        """
        return 1.0

    def get_mouse_position():
        d = _get_xdisplay()
        root = d.screen().root
        pointer = root.query_pointer()
        return pointer.root_x, pointer.root_y

    def _move_mouse(x, y):
        d = _get_xdisplay()
        root = d.screen().root
        root.warp_pointer(int(x), int(y))
        d.sync()
    def _mouse_event(button="left", press=True, x=None, y=None):
        """Unified cross-platform mouse event.
        button: 'left'/'right'/'middle' or 1/2/3
        press=True → down, False → up
        """
        d = _get_xdisplay()
        if x is not None and y is not None:
            _move_mouse(x, y)   # move first so the click happens at the desired location
        button_map = {
            "left": 1, 1: 1,
            "middle": 2, 2: 2,
            "right": 3, 3: 3,
        }
        key = button.lower() if isinstance(button, str) else button
        btn = button_map.get(key, 1)
        xtest.fake_input(d, X.ButtonPress if press else X.ButtonRelease, btn)
        d.sync()
    def send_key(key, delay=0.05, click_type=0):
        d = _get_xdisplay()
        keysym = XK.string_to_keysym(str(key))
        if keysym == 0:
            keysym = XK.string_to_keysym(str(key).lower())
        if keysym == 0:
            return

        keycode = d.keysym_to_keycode(keysym)
        if keycode == 0:
            return

        if click_type == 0:
            xtest.fake_input(d, X.KeyPress, keycode)
            d.sync()
            time.sleep(delay)
            xtest.fake_input(d, X.KeyRelease, keycode)
            d.sync()
        elif click_type == 1:
            xtest.fake_input(d, X.KeyPress, keycode)
            d.sync()
        elif click_type == 2:
            xtest.fake_input(d, X.KeyRelease, keycode)
            d.sync()
        else:
            xtest.fake_input(d, X.KeyPress, keycode)
            d.sync()
            time.sleep(delay)
            xtest.fake_input(d, X.KeyRelease, keycode)
            d.sync()

def _cm_time_make(value, timescale):
    """CMTime for SCStreamConfiguration.minimumFrameInterval.
    CMTimeMake is CoreMedia, not Quartz. Quartz.CMTimeMake raises
    AttributeError on current PyObjC (lazy import has no such symbol).
    """
    if sys.platform == "darwin":
        value = int(value)
        timescale = int(timescale)
        try:
            import CoreMedia
            return CoreMedia.CMTimeMake(value, timescale)

        except Exception:
            pass

        maker = getattr(Quartz, "CMTimeMake", None) if sys.platform == "darwin" else None
        if maker is not None:
            try:
                return maker(value, timescale)

            except Exception:
                pass

        # kCMTimeFlags_Valid = 1. Layout matches Apple's CMTime (24 bytes).
        import objc as _objc
        try:
            cm_time = _objc.createStructType("CMTime", b"{CMTime=qiIq}", ["value", "timescale", "flags", "epoch"],)
        except Exception:
            cm_time = _objc.lookUpStructType("CMTime")
        return cm_time(value, timescale, 1, 0)

    else:
        return 0

def _sck_cf_ptr(value):
    """Address of a PyObjC opaque pointer (CMSampleBuffer / CVPixelBuffer)."""
    if sys.platform == "darwin":
        if value is None:
            return 0

        if isinstance(value, int):
            return value

        try:
            import objc as _objc
            raw = _objc.pyobjc_id(value)
            if raw:
                return int(raw)

        except Exception:
            pass

        for attr in ("pointer", "__pointer__", "ptr"):
            raw = getattr(value, attr, None)
            if raw is None:
                continue

            try:
                return int(raw)

            except (TypeError, ValueError):
                pass

        try:
            return int(ctypes.cast(value, ctypes.c_void_p).value or 0)

        except Exception:
            return 0

    else:
        return 0

_SCK_COREMEDIA_HANDLE = None

def _sck_coremedia():
    global _SCK_COREMEDIA_HANDLE
    if sys.platform != "darwin":
        return None
    if _SCK_COREMEDIA_HANDLE is None:
        lib = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/CoreMedia.framework/CoreMedia"
        )
        lib.CMSampleBufferGetImageBuffer.argtypes = [ctypes.c_void_p]
        lib.CMSampleBufferGetImageBuffer.restype = ctypes.c_void_p
        _SCK_COREMEDIA_HANDLE = lib
    return _SCK_COREMEDIA_HANDLE

def _sck_corevideo():
    if sys.platform == "darwin":
        global _SCK_COREVIDEO
        if _SCK_COREVIDEO is None:
            lib = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreVideo.framework/CoreVideo")
            lib.CVPixelBufferLockBaseAddress.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.CVPixelBufferLockBaseAddress.restype = ctypes.c_int
            lib.CVPixelBufferUnlockBaseAddress.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.CVPixelBufferUnlockBaseAddress.restype = ctypes.c_int
            lib.CVPixelBufferGetWidth.argtypes = [ctypes.c_void_p]
            lib.CVPixelBufferGetWidth.restype = ctypes.c_size_t
            lib.CVPixelBufferGetHeight.argtypes = [ctypes.c_void_p]
            lib.CVPixelBufferGetHeight.restype = ctypes.c_size_t
            lib.CVPixelBufferGetBytesPerRow.argtypes = [ctypes.c_void_p]
            lib.CVPixelBufferGetBytesPerRow.restype = ctypes.c_size_t
            lib.CVPixelBufferGetBaseAddress.argtypes = [ctypes.c_void_p]
            lib.CVPixelBufferGetBaseAddress.restype = ctypes.c_void_p
            lib.CVPixelBufferGetPixelFormatType.argtypes = [ctypes.c_void_p]
            lib.CVPixelBufferGetPixelFormatType.restype = ctypes.c_uint32
            _SCK_COREVIDEO = lib
        return _SCK_COREVIDEO

    else:
        return None

def _sck_copy_bgra(pixel_addr):
    """Copy a BGRA CVPixelBuffer by address. Returns a contiguous BGRA array."""
    if sys.platform != "darwin":
        return None

    cv = _sck_corevideo()
    if cv.CVPixelBufferLockBaseAddress(pixel_addr, 1) != 0:
        return None

    try:
        fmt = int(cv.CVPixelBufferGetPixelFormatType(pixel_addr))
        if fmt != 0x42475241:  # 'BGRA'
            return None

        width = int(cv.CVPixelBufferGetWidth(pixel_addr))
        height = int(cv.CVPixelBufferGetHeight(pixel_addr))
        bytes_per_row = int(cv.CVPixelBufferGetBytesPerRow(pixel_addr))
        base = cv.CVPixelBufferGetBaseAddress(pixel_addr)
        if not base or width <= 0 or height <= 0 or bytes_per_row < width * 4:
            return None

        # Zero-copy view over the locked buffer.
        view = np.ctypeslib.as_array(
            ctypes.cast(base, ctypes.POINTER(ctypes.c_uint8)),
            shape=(bytes_per_row * height,),
        )

        if bytes_per_row == width * 4:
            # Packed buffer: one copy into a writable, contiguous array.
            return np.array(view, dtype=np.uint8, copy=True).reshape(height, width, 4)

        # Padded rows: copy only the live pixels, one allocation.
        rows = view.reshape(height, bytes_per_row)
        out = np.empty((height, width, 4), dtype=np.uint8)
        out[:, :, :] = rows[:, : width * 4].reshape(height, width, 4)
        return out

    finally:
        cv.CVPixelBufferUnlockBaseAddress(pixel_addr, 1)

def _sck_copy_bgra_pyobjc(image_buffer):
    """PyObjC CoreVideo path. Base address exposes as_buffer; copy before unlock."""
    if sys.platform == "darwin":
        cv = getattr(Quartz, "CoreVideo", None)
        if cv is None:
            return None

        width = int(cv.CVPixelBufferGetWidth(image_buffer))
        height = int(cv.CVPixelBufferGetHeight(image_buffer))
        bytes_per_row = int(cv.CVPixelBufferGetBytesPerRow(image_buffer))
        if width <= 0 or height <= 0 or bytes_per_row < width * 4:
            return None

        cv.CVPixelBufferLockBaseAddress(image_buffer, 0)
        try:
            base = cv.CVPixelBufferGetBaseAddress(image_buffer)
            if base is None or not hasattr(base, "as_buffer"):
                return None

            raw = np.frombuffer(base.as_buffer(bytes_per_row * height), dtype=np.uint8)
            raw = raw.reshape(height, bytes_per_row)
            return np.ascontiguousarray(raw[:, : width * 4]).reshape(height, width, 4)

        finally:
            cv.CVPixelBufferUnlockBaseAddress(image_buffer, 0)
    else:
        return None

def _sck_ci_to_srgb_bgr(image_buffer):
    """Render a non-BGRA pixel buffer through CoreImage into sRGB BGR."""
    if sys.platform == "darwin":
        global _SCK_CI_CONTEXT
        try:
            ci_image = Quartz.CIImage.imageWithCVPixelBuffer_(image_buffer)
        except Exception:
            ci_image = None
        if ci_image is None:
            return None

        try:
            extent = ci_image.extent()
            width = int(extent.size.width)
            height = int(extent.size.height)
        except Exception:
            return None

        if width <= 0 or height <= 0:
            return None

        try:
            if _SCK_CI_CONTEXT is None:
                options = {}
                working = getattr(Quartz, "kCIContextWorkingColorSpace", None)
                output = getattr(Quartz, "kCIContextOutputColorSpace", None)
                if working is not None:
                    options[working] = _QUARTZ_SRGB_COLOR_SPACE
                if output is not None:
                    options[output] = _QUARTZ_SRGB_COLOR_SPACE
                _SCK_CI_CONTEXT = Quartz.CIContext.contextWithOptions_(options or None)
            cg_image = _SCK_CI_CONTEXT.createCGImage_fromRect_(ci_image, extent)
        except Exception:
            return None

        if cg_image is None:
            return None

        frame = cgimage_to_srgb_numpy(cg_image)
        if frame is None:
            return None

        return np.ascontiguousarray(frame)

    return None

# Module-level scratch buffer, reused across frames when geometry matches.
_SCK_BGR_SCRATCH = None
_SCK_BGR_SCRATCH_SHAPE = None

def _sck_sample_to_bgr(sample_buffer):
    """ScreenCaptureKit sample -> contiguous sRGB BGR uint8.
    SCStreamConfiguration is tagged sRGB, so SCK already performs
    Display P3 -> sRGB; do NOT run a second ColorSync pass.
    """
    global _SCK_BGR_SCRATCH, _SCK_BGR_SCRATCH_SHAPE
    _sck_sample_to_bgr.last_error = None
    if sys.platform != "darwin" or sample_buffer is None:
        return None

    try:
        import CoreMedia
        pixel_addr = CoreMedia.CMSampleBufferGetImageBuffer(_sck_cf_ptr(sample_buffer))
        bgra = _sck_copy_bgra(pixel_addr) if pixel_addr else None

        if bgra is None:
            image_buffer = None
            try:
                import CoreMedia
                image_buffer = CoreMedia.CMSampleBufferGetImageBuffer(sample_buffer)
            except Exception as exc:
                _sck_sample_to_bgr.last_error = exc
            if image_buffer is not None:
                bgra = _sck_copy_bgra_pyobjc(image_buffer)
                if bgra is None:
                    return _sck_ci_to_srgb_bgr(image_buffer)

        if bgra is None:
            if _sck_sample_to_bgr.last_error is None:
                _sck_sample_to_bgr.last_error = "no BGRA image buffer"
            return None

        h, w = bgra.shape[:2]
        if _SCK_BGR_SCRATCH is None or _SCK_BGR_SCRATCH_SHAPE != (h, w):
            _SCK_BGR_SCRATCH = np.empty((h, w, 3), dtype=np.uint8)
            _SCK_BGR_SCRATCH_SHAPE = (h, w)
        # In-place alpha strip into the reused buffer (one pass, no alloc).
        _SCK_BGR_SCRATCH[:] = bgra[:, :, :3]
        return _SCK_BGR_SCRATCH

    except Exception as exc:
        _sck_sample_to_bgr.last_error = exc
        return None

_sck_sample_to_bgr.last_error = None
_SCK_CI_CONTEXT = None
_SCK_COREMEDIA = None
_SCK_COREVIDEO = None
# ScreenCaptureKit
if sys.platform == "darwin" and _SCK_AVAILABLE:
    # Register before the class exists so the callback argument is a
    # CMSampleBuffer, not a generic pointer (that path warns and then
    # CMSampleBufferGetImageBuffer rejects it).
    try:
        objc.registerMetaDataForSelector(
            b"NSObject",
            b"stream:didOutputSampleBuffer:ofType:",
            {
                "arguments": {
                    2: {"type": b"@"},
                    3: {"type": b"^{opaqueCMSampleBuffer=}"},
                    4: {"type": b"q"},
                }
            },
        )
    except Exception:
        pass

    import warnings
    warnings.filterwarnings(
        "ignore",
        message=r"PyObjCPointer created:.*opaqueCMSampleBuffer",
    )
    class _SCStreamOutput(NSObject):
        """
        Delegate that receives CMSampleBuffers from an SCStream and forwards
        them to a Python callback. Runs on a ScreenCaptureKit-owned thread.
        """
        def initWithCallback_(self, callback):
            self = objc.super(_SCStreamOutput, self).init()
            if self is None:
                return None

            self._callback = callback
            return self

        def stream_didOutputSampleBuffer_ofType_(self, stream, sample_buffer, output_type):
            # SCStreamOutputTypeScreen is 0. A NewType wrapper must not drop frames.
            try:
                if int(output_type) != int(_SCK_OUTPUT_SCREEN):
                    return

            except Exception:
                pass

            try:
                self._callback(sample_buffer)
            except Exception:
                # Never let an exception escape into the ObjC/CoreMedia
                # callback — it would crash the process.
                pass

    # Without this, PyObjC wraps the callback argument as a generic pointer and
    # warns "PyObjCPointer created: ... ^{opaqueCMSampleBuffer=}".
    try:
        objc.registerMetaDataForSelector(
            b"NSObject",
            b"stream:didOutputSampleBuffer:ofType:",
            {
                "arguments": {
                    2: {"type": b"@"},
                    3: {"type": b"^{opaqueCMSampleBuffer=}"},
                    4: {"type": b"q"},
                }
            },
        )
    except Exception:
        pass

    import warnings
    warnings.filterwarnings("ignore", message=r"PyObjCPointer created:.*opaqueCMSampleBuffer",)

class Api:
    def __init__(self):
        self.capture_loop_screencapturekit()

    def _build_sck_stream(self, display):
        """Create an SCStream for the given SCDisplay.
        Returns a live SCStream, or None if construction failed.
        Pixel size comes from the SCDisplay (pixels), not SCREEN_WIDTH * scale —
        a doubled Retina size starts cleanly and then never delivers a frame.
        We tag the stream as sRGB via colorSpaceName so SCK performs
        Display P3 -> sRGB conversion for us (matching Quartz/MSS). Without this
        the raw BGRA buffer is untagged (effectively Display P3 on modern Macs)
        and a second P3 -> sRGB pass over-converts greens.
        """
        if sys.platform != "darwin":
            raise RuntimeError("ScreenCaptureKit is not supported on Windows")

        try:
            content_filter = SCContentFilter.alloc().initWithDisplay_excludingWindows_(
                display, []
            )
            if content_filter is None:
                return None

            config = SCStreamConfiguration.alloc().init()
            try:
                scale = get_scale_factor()
                width = int(display.width() * scale)
                height = int(display.height() * scale)
            except Exception:
                width = 0
                height = 0
            if width <= 0 or height <= 0:
                scale = get_scale_factor()
                width = int(SCREEN_WIDTH * scale)
                height = int(SCREEN_HEIGHT * scale)
            config.setWidth_(width)
            config.setHeight_(height)
            config.setPixelFormat_(0x42475241)  # kCVPixelFormatType_32BGRA
            config.setShowsCursor_(False)
            try:
                config.setMinimumFrameInterval_(_cm_time_make(1, 60))
            except Exception:
                pass
            tagged = False
            try:
                config.setColorSpaceName_("kCGColorSpaceSRGB")
                tagged = True
            except Exception:
                try:
                    config.setColorSpaceName_(Quartz.kCGColorSpaceSRGB)
                    tagged = True
                except Exception:
                    pass
            if not tagged:
                print("WARNING: SCStreamConfiguration colorSpaceName not set; "
                    "frames may be untagged P3")
                self.status_overlay.set_line(4, "Warning", "SCStreamConfiguration colorSpaceName not set")

            stream = SCStream.alloc().initWithFilter_configuration_delegate_(
                content_filter, config, None
            )
            if stream is None:
                return None

            # Only keep refs once construction succeeded.
            self._sck_filter = content_filter
            self._sck_config = config
            return stream

        except Exception:
            print("ScreenCaptureKit _build_sck_stream failed:\n", traceback.format_exc())
            return None

    def capture_loop_screencapturekit(self):
        """Continuous capture loop using ScreenCaptureKit (macOS 12.3+).
        Falls back to capture_loop_quartz if SCK is unavailable or fails.
        """
        if sys.platform != "darwin":
            raise RuntimeError("ScreenCaptureKit is not supported on Windows")

        if not _SCK_AVAILABLE:
            return self.capture_loop_quartz()
        if not self.macro_running:
            return

        stream = None
        try:
            # --- resolve primary display (unchanged) ---
            display_holder = {"display": None, "error": None}
            done = threading.Event()

            def _content_handler(content, error):
                try:
                    if error:
                        display_holder["error"] = error
                    elif content is None:
                        display_holder["error"] = "no shareable content"
                    else:
                        displays = content.displays()
                        if displays:
                            display_holder["display"] = displays[0]
                        else:
                            display_holder["error"] = "no displays"
                finally:
                    done.set()

            SCShareableContent.getShareableContentWithCompletionHandler_(_content_handler)
            deadline = time.time() + 5.0
            while not done.is_set() and time.time() < deadline:
                if not self.macro_running:
                    return
                try:

                    NSRunLoop.currentRunLoop().runUntilDate_(
                        NSDate.dateWithTimeIntervalSinceNow_(0.05)
                    )
                except Exception:
                    time.sleep(0.05)

            display = display_holder.get("display")
            if display is None:
                err = display_holder.get("error")
                self.set_status(f"ScreenCaptureKit unavailable ({err}); using Quartz")
                print(f"ScreenCaptureKit Error\n{err}")
                return self.capture_loop_quartz()

            # --- sample callback ---
            self._sck_sample_count = 0
            self._sck_convert_fail = 0
            self._sck_dropped = 0
            self._sck_last_convert = 0.0
            _sck_last_convert = 0.0
            # Minimum seconds between conversions. 0.016 ~= 60 fps cap;
            # raise if the macro polls slower (e.g. 0.05 for 20 fps).
            _SCK_MIN_CONVERT_INTERVAL = 0.016
            _sck_gate_lock = threading.Lock()
            _coremedia = _sck_coremedia()
            def _on_sample(sample_buffer):
                nonlocal _sck_last_convert
                if not self.macro_running:
                    return
                self._sck_sample_count += 1

                now = time.monotonic()
                if now - _sck_last_convert < _SCK_MIN_CONVERT_INTERVAL:
                    self._sck_dropped += 1
                    return

                with _sck_gate_lock:
                    now = time.monotonic()
                    if now - _sck_last_convert < _SCK_MIN_CONVERT_INTERVAL:
                        self._sck_dropped += 1
                        return
                    _sck_last_convert = now
                    self._sck_last_convert = now

                try:
                    frame = _sck_sample_to_bgr(sample_buffer)
                    if frame is not None:
                        h, w = frame.shape[:2]
                        prev = getattr(self, "_sck_last_shape", None)
                        if prev != (h, w):
                            self._sck_last_shape = (h, w)
                except Exception as exc:
                    self._sck_convert_fail += 1
                    self.set_status(f"ScreenCaptureKit sample conversion failed: {exc}")
                    print("ScreenCaptureKit sample conversion error:\n", traceback.format_exc())
                    return
                if frame is None:
                    self._sck_convert_fail += 1
                    return
                self.capture_frame = frame
                self.capture_id = self.capture_id + 1

            output = _SCStreamOutput.alloc().initWithCallback_(_on_sample)
            self._sck_output = output  # keep delegate alive

            # --- build + attach ---
            stream = self._build_sck_stream(display)
            if stream is None:
                self.set_status("ScreenCaptureKit build failed; using Quartz")
                return self.capture_loop_quartz()

            self._sck_stream = stream
            try:
                added = stream.addStreamOutput_type_sampleHandlerQueue_error_(
                    output, _SCK_OUTPUT_SCREEN, None, None,
                )
                add_error = None
                if isinstance(added, tuple):
                    add_ok = added[0]
                    add_error = added[1] if len(added) > 1 else None
                else:
                    add_ok = added
                if add_ok is False or add_error:
                    raise RuntimeError(f"addStreamOutput failed: {add_error or add_ok}")
            except Exception as e:
                self.set_status(f"ScreenCaptureKit setup failed: {e}; using Quartz")
                print("ScreenCaptureKit setup failed:\n", traceback.format_exc())
                return self.capture_loop_quartz()

            # --- start ---
            started = threading.Event()
            start_error = {"error": None}

            def _start_handler(error):
                start_error["error"] = error
                started.set()

            try:
                stream.startCaptureWithCompletionHandler_(_start_handler)
            except Exception as e:
                self.set_status(f"ScreenCaptureKit start raised: {e}; using Quartz")
                print("ScreenCaptureKit start raised:\n", traceback.format_exc())
                return self.capture_loop_quartz()

            start_deadline = time.time() + 5.0
            while (self.macro_running and not started.is_set()
                and time.time() < start_deadline):
                try:

                    NSRunLoop.currentRunLoop().runUntilDate_(
                        NSDate.dateWithTimeIntervalSinceNow_(0.05)
                    )
                except Exception:
                    time.sleep(0.05)

            if not started.is_set() or start_error["error"] is not None:
                self.set_status(
                    f"ScreenCaptureKit start failed ({start_error['error']}); using Quartz"
                )
                print("ScreenCaptureKit start raised:\n", start_error["error"])
                return self.capture_loop_quartz()

            # --- wait for first frame ---
            first_frame_deadline = time.time() + 3.0
            while (self.macro_running and self.capture_frame is None
                and time.time() < first_frame_deadline):
                try:

                    NSRunLoop.currentRunLoop().runUntilDate_(
                        NSDate.dateWithTimeIntervalSinceNow_(0.05)
                    )
                except Exception:
                    time.sleep(0.05)

            if self.capture_frame is None:
                samples = getattr(self, "_sck_sample_count", 0)
                failed = getattr(self, "_sck_convert_fail", 0)
                if samples:
                    self.set_status(
                        f"ScreenCaptureKit frames failed color conversion "
                        f"({failed}/{samples}); using Quartz"
                    )
                    print(
                        f"ScreenCaptureKit received {samples} sample(s) but "
                        f"color conversion failed ({failed}): "
                        f"{getattr(_sck_sample_to_bgr, 'last_error', None)}"
                    )
                else:
                    self.set_status("ScreenCaptureKit produced no frames; using Quartz")
                    print("ScreenCaptureKit produced no frames")
                return self.capture_loop_quartz()

            # --- idle until macro stops ---
            try:
                from Foundation import NSRunLoop
            except Exception:
                NSRunLoop = None

            while self.macro_running:
                if NSRunLoop is not None:
                    NSRunLoop.currentRunLoop().runUntilDate_(
                        NSDate.dateWithTimeIntervalSinceNow_(0.05)
                    )
                else:
                    time.sleep(0.05)

        finally:
            # Always stop a stream that was actually started, on every exit path.
            if stream is not None:
                try:
                    stop_done = threading.Event()
                    def _stop_handler(error):
                        stop_done.set()
                    stream.stopCaptureWithCompletionHandler_(_stop_handler)
                    stop_done.wait(timeout=3.0)
                except Exception:
                    pass

            # Drop native refs so a stale delegate cannot keep writing capture_frame.
            self._sck_stream = None
            self._sck_output = None
            self._sck_filter = None
            self._sck_config = None