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
APP_VERSION = "2027.1.1"
BETA_VERSION = 0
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

# Validate Tesseract Path
def get_tesseract_path(configured_path=None):
    """
    Return a valid Tesseract path for the current operating system.
    If an imported config contains a Tesseract path from another OS,
    automatically fall back to the current OS's Tesseract installation.
    """
    # 1. Try the path stored in the config first
    if configured_path:
        try:
            configured_path = str(configured_path).strip().strip('"')
            if Path(configured_path).is_file():
                return configured_path

        except (OSError, ValueError, TypeError):
            pass

    # 2. Check if Tesseract is already available in PATH
    detected = shutil.which("tesseract")
    if detected:
        return detected

    # 3. Check common paths for the CURRENT operating system
    if sys.platform == "win32":
        possible_paths = [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ]
    elif sys.platform == "darwin":
        possible_paths = [
            "/opt/homebrew/bin/tesseract",   # Apple Silicon Homebrew
            "/usr/local/bin/tesseract",      # Intel Homebrew
        ]
    else:
        # Linux
        possible_paths = [
            "/usr/bin/tesseract",
            "/usr/local/bin/tesseract",
        ]
    for path in possible_paths:
        if Path(path).is_file():
            return path

    # Nothing found
    return None

def _schedule_webview_destroy(win, after=None, delay=0.05):
    """Destroy a pywebview window after the current JS/GUI call returns.
    Calling Window.destroy() from that window's js_api deadlocks pywebview
    (the bridge waits for destroy; destroy waits for the bridge). The stall
    freezes every other window too. Tear windows down from a short-lived
    thread instead.
    """
    if win is None:
        if after:
            try:
                after()
            except Exception:
                pass

        return

    def _destroy():
        if delay:
            time.sleep(delay)
        try:
            win.destroy()
        except Exception:
            pass

        if after:
            try:
                after()
            except Exception:
                pass

    threading.Thread(target=_destroy, daemon=True).start()
# Config Management
def get_base_path():
    # 1. Check If The Application Is Bundled/Frozen
    if getattr(sys, 'frozen', False):
        # Detect If It'S A macOS Application Bundle (.App)
        if sys.platform == 'darwin':
            if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
                #   Windows/Linux onedir →  <app>/_internal
                #   macOS .app           →  <app>.app/Contents/Frameworks
                #   onefile              →  temp extract dir
                return Path(sys._MEIPASS).resolve(), True

        # Detect If It'S A Linux Packaged Environment (Like Appimage)
        # Linux Appimages Extract To A Mount Point, Keeping Assets Inside The Binary Environment
        elif sys.platform == "linux":
            if 'AppRun' in sys.executable:
                return Path(sys.executable).parent.resolve(), True

        # 2. Windows Exe (Onefile) Or Standard Local Folder Deployment
        # Returns The Directory Containing The Actual .Exe File, Not The Temporary _Meipass Folder
        else:
            return Path(sys.executable).parent.resolve(), True

    # 3. Running From Raw Source Code (.Py File)
    else:
        return Path(__file__).parent.resolve(), False

# Get Read Only Path
def get_resource_path():
    """
    Packaged assets (ui/, images/, bundled default configs/).
    Compiled macOS/Linux: PyInstaller onedir --add-data folder (sys._MEIPASS, typically <app>/_internal or .app/Contents/Frameworks).
    Compiled Windows: directory next to the .exe (unchanged).
    Dev: project directory.
    """
    if getattr(sys, 'frozen', False):
        if sys.platform == "win32":
            return Path(sys.executable).parent.resolve()

        if hasattr(sys, "_MEIPASS"):
            return Path(sys._MEIPASS).resolve()

        return Path(sys.executable).parent.resolve()

    return Path(__file__).parent.resolve()

# Move Configs Automatically
def seed_configs():
    source = Path(READ_ONLY_PATH) / "configs"
    destination = Path(CONFIGS_PATH)
    # Nothing to seed if the bundled configs do not exist
    if not source.exists() or not source.is_dir():
        return

    # Create the editable configs directory if needed
    destination.mkdir(parents=True, exist_ok=True)
    # Copy only files that do not already exist
    for source_file in source.iterdir():
        destination_file = destination / source_file.name
        if source_file.is_file() and not destination_file.exists():
            shutil.copy2(source_file, destination_file)
# Establish The Global Base Path For Solar Fishing V5
EDITABLE_PATH, IS_COMPILED = get_base_path()
READ_ONLY_PATH = get_resource_path()
# Make Sure Base Path Exists
os.makedirs(EDITABLE_PATH, exist_ok=True)
os.makedirs(READ_ONLY_PATH, exist_ok=True)
# Configs Path
LAST_CONFIG = os.path.join(EDITABLE_PATH, "last_config.json")
data = load_misc_settings(LAST_CONFIG)
CONFIGS_PATH = os.path.join(EDITABLE_PATH, "configs")
IMAGES_PATH = os.path.join(READ_ONLY_PATH, "images")
UI_PATH = os.path.join(READ_ONLY_PATH, "ui")
# None until index.html is parsed. Must exist before _get_prompt_defaults reads it.
_PROMPT_DEFAULTS = None
# If Editable And Read Only Path Is Different, Seed Configs from Read Only Path To Editable Path
if EDITABLE_PATH != READ_ONLY_PATH:
    seed_configs()
# File Management
def open_base_folder(folder=EDITABLE_PATH):
    if sys.platform == "win32":
        os.startfile(folder)
    elif sys.platform == "darwin":  # Macos
        subprocess.run(["open", folder])
    else:  # Linux
        subprocess.run(["xdg-open", folder])
class StatusOverlay:
    # Prevent Pywebview From Walking This Object When The Main Api Is Js_Api.
    # Statusoverlay.Show() Runs During Api.__Init__, So Overlay_Window Is A Live
    # Window By The Time Create_Window(..., Js_Api=Api) Runs — That Is What
    # Produced Status_Overlay.Overlay_Window.Native.Accessibilityobject.Bounds
    # recursion and the WebView2 "must be accessed from the UI thread" errors.
    _serializable = False
    HTML_FILE = os.path.join(UI_PATH, "status_overlay.html")
    def __init__(self, parent_app):
        self.parent_app = parent_app
        self._overlay_window = None
        self._open = False
        self._visible = False
        # Track Active Viewport Geometry
        # (Logical Points For Pywebview)
        self.left = 0
        self.top = 0
        self.width = 0
        self.height = 0
    def _to_window_coords(self, left, top, width, height):
        """
        Convert physical-pixel geometry into logical points
        for pywebview.
        On Windows scale is usually 1.
        On macOS Retina it is typically 2.0.
        """
        scale = get_scale_factor()
        if scale <= 0:
            scale = 1.0
        left = int(left / scale)
        top = int(top / scale)
        width = max(1, int(width / scale))
        height = max(1, int(height / scale))
        # Clamp Window Dimensions To Screen Bounds
        screen_w = max(1, SCREEN_WIDTH)
        screen_h = max(1, SCREEN_HEIGHT)
        width = min(width, screen_w)
        height = min(height, screen_h)
        left = max(0, min(left, max(0, screen_w - width)))
        top = max(0, min(top, max(0, screen_h - height)))
        return left, top, width, height

    def show(self, left, top, width, height):
        """
        Creates and displays the status overlay window.
        Arguments are physical-pixel screen coordinates.
        """
        left, top, width, height = self._to_window_coords(left, top, width, height)
        if self._open and self._overlay_window:
            self.resize(left, top, width, height, already_logical=True)
            return

        self.left = left
        self.top = top
        self.width = width
        self.height = height
        self._overlay_window = webview.create_window("Status Overlay", url=self.HTML_FILE, transparent=False, frameless=True, easy_drag=False, on_top=True, resizable=False, focus=False, width=self.width, height=self.height, x=self.left, y=self.top, background_color="#000000", min_size=(0.1 * SCREEN_WIDTH, 0.1 * SCREEN_HEIGHT))
        self._open = True
        self._visible = True
        self._overlay_window.events.closed += self._on_closed
    def hide(self):
        """
        Destroys the current window instance completely.
        Scheduled so hide() from stop_macro / main-window close cannot
        deadlock the pywebview GUI thread.
        """
        win = self._overlay_window
        if not win or not self._open:
            self._open = False
            self._visible = False
            return

        self._open = False
        self._visible = False
        self._overlay_window = None
        _schedule_webview_destroy(win, after=self._on_closed)
    def resize(self, left, top, width, height, already_logical=False):
        """
        Resizes and moves the window dynamically.
        By default arguments are physical pixels.
        Pass already_logical=True when already converted.
        """
        if not already_logical:
            left, top, width, height = self._to_window_coords(left, top, width, height)
        self.left = left
        self.top = top
        self.width = width
        self.height = height
        if self._overlay_window and self._open:
            try:
                self._overlay_window.move(self.left, self.top)
                self._overlay_window.resize(self.width, self.height)
            except Exception:
                self._open = False
                self._overlay_window = None
    def set_title(self, title):
        """
        Updates the overlay title.
        """
        self._eval(f"window.statusOverlay && " f"window.statusOverlay.setTitle(" f"{json.dumps(str(title))})")
    def set_main_status(self, status):
        """
        Updates the main process/status label.
        """
        self._eval(f"window.statusOverlay && " f"window.statusOverlay.setMainStatus(" f"{json.dumps(str(status))})")
    def set_line(self, number, label, value):
        """
        Updates one of the four status lines.
        number must be 1, 2, 3, or 4.
        """
        if number not in (1, 2, 3, 4):
            raise ValueError("Status line number must be 1, 2, 3, or 4")

        self._eval(f"window.statusOverlay && " f"window.statusOverlay.setLine(" f"{number}, " f"{json.dumps(str(label))}, " f"{json.dumps(str(value))})")
    def set_status(self, title, main_status, line1, line2, line3, line4=None):
        """
        Updates the entire status overlay.
        Each line should be a (label, value) tuple.
        line4 is optional.
        """
        self.set_title(title)
        self.set_main_status(main_status)
        self.set_line(1, line1[0], line1[1])
        self.set_line(2, line2[0], line2[1])
        self.set_line(3, line3[0], line3[1])
        if line4 is not None:
            self.set_line(4, line4[0], line4[1])
    def clear(self):
        """
        Resets the status overlay to its default state.
        """
        self._eval("window.statusOverlay && " "window.statusOverlay.clear()")
    def _eval(self, script):
        """
        Safely executes JavaScript within the WebView.
        Prevents calls against a WebView that has already been destroyed.
        """
        if not (self._overlay_window and self._open):
            return

        try:
            self._overlay_window.evaluate_js(script)
        except Exception:
            self._open = False
            self._overlay_window = None
    def _on_closed(self):
        """
        Cleans lifecycle state when the window closes.
        """
        self._overlay_window = None
        self._open = False
        self._visible = False