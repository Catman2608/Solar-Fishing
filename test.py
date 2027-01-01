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
# Central Area Definitions.  To Add A New Selectable Area:
# 1. Add An Entry Below (Key, Color, Label, Default Ratios 0-1).
# 2. That'S It — Selector Ui, Save/Load, Defaults, And The Show/Hide Menu
#      all pick it up automatically.  Use get_areas("your_key") later if needed.
AREA_CONFIG = {
    "fish": {
        "color": "#00beff",
        "label": "Fish Box",
        "default": {"x": 0.2844, "y": 0.8377, "width": 0.4297, "height": 0.0376},
    },
    "fish_1_bellona": {
        "color": "#00beff",
        "label": "Fish Box 1 (Bellona)",
        "default": {"x": 0.0817, "y": 0.8488, "width": 0.3953, "height": 0.0404},
    },
    "fish_2_bellona": {
        "color": "#ff9b00",
        "label": "Fish Box 2 (Bellona)",
        "default": {"x": 0.5140, "y": 0.8488, "width": 0.3953, "height": 0.0404},
    },
    "fish_tranquility": {
        "color": "#00beff",
        "label": "Fish Box (Tranquility)",
        "default": {"x": 0.3119, "y": 0.1969, "width": 0.377, "height": 0.6561},
    },
    "friend": {
        "color": "#ffed00",
        "label": "Friend Box (Fish End)",
        "default": {"x": 0.0046, "y": 0.9031, "width": 0.0355, "height": 0.085},
    },
    "totem": {
        "color": "#00de07",
        "label": "Totem Box (Day/Night)",
        "default": {"x": 0.9493, "y": 0.8687, "width": 0.0234, "height": 0.0509},
    },
    "sovereign": {
        "color": "#d994ff",
        "label": "Sovereign Box (Bar)",
        "default": {"x": 0.2844, "y": 0.8515, "width": 0.4297, "height": 0.0192},
    },
    "noiseform": {
        "color": "#ff9b00",
        "label": "Noiseform Box (Shapes)",
        "default": {"x": 0.4222, "y": 0.3686, "width": 0.2056, "height": 0.2873},
    },
    "lullaby": {
        "color": "#7b00ff",
        "label": "Lullaby Box (Above Fish)",
        "default": {"x": 0.4222, "y": 0.7327, "width": 0.1556, "height": 0.1415},
    },
    "stellarwave": {
        "color": "#19ff5f",
        "label": "Stellarwave Melody Box (Above Fish)",
        "default": {"x": 0.3359, "y": 0.7515, "width": 0.3286, "height": 0.0423},
    },
    "chat": {
        "color": "#ff008c",
        "label": "Chat Box",
        "default": {"x": 0.0030, "y": 0.0683, "width": 0.2536, "height": 0.3323},
    },
    "backpack": {
        "color": "#007cb5",
        "label": "Backpack Box",
        "default": {"x": 0.3842, "y": 0.8256, "width": 0.2316, "height": 0.1276},
    },
    "treasure_appraisal": {
        "color": "#df0000",
        "label": "Treasure Appraisal Box (Grid)",
        "default": {"x": 0.3343, "y": 0.4156, "width": 0.3385, "height": 0.1629},
    },
    "appraisal_hotbar": {
        "color": "#00beff",
        "label": "Hotbar Box (Appraisal)",
        "default": {"x": 0.5529, "y": 0.8905, "width": 0.0373, "height": 0.0619},
    },
    "enchantment": {
        "color": "#ffed00",
        "label": "Enchantment Box (Text)",
        "default": {"x": 0.3061, "y": 0.3932, "width": 0.3649, "height": 0.1674},
    },
    "angler_quest": {
        "color": "#00de07",
        "label": "Quest Box (Angler)",
        "default": {"x": 0.0139, "y": 0.5006, "width": 0.2316, "height": 0.1276},
    },
}
# Display / Iteration Order (Also Used For Numberkey Toggles 1-9 In The Selector)
AREA_ORDER = list(AREA_CONFIG.keys())
class YOLOOnnx:
    """Lightweight YOLO inference using OpenCV DNN and ONNX models.
    Compatible with the subset of Ultralytics API used by this application.
    Expects YOLOv8-style ONNX models exported with imgsz=640.
    """

    def __init__(self, model_path, input_size=640, class_names=None, iou_threshold=0.45):
        self.net = cv2.dnn.readNetFromONNX(model_path)
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
        self.input_size = input_size
        self.class_names = class_names or ["icon", "bar"]
        self.iou_threshold = iou_threshold
        self.names = {i: name for i, name in enumerate(self.class_names)}

    def _letterbox(self, image):
        """Resize and pad image to input_size x input_size keeping aspect ratio."""
        h, w = image.shape[:2]
        scale = min(self.input_size / w, self.input_size / h)
        new_w = int(round(w * scale))
        new_h = int(round(h * scale))
        resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        canvas = np.full((self.input_size, self.input_size, 3), 114, dtype=np.uint8)
        pad_x = (self.input_size - new_w) // 2
        pad_y = (self.input_size - new_h) // 2
        canvas[pad_y:pad_y + new_h, pad_x:pad_x + new_w] = resized
        return canvas, scale, pad_x, pad_y

    def _yolo_rows(self, output):
        """Normalize YOLO output to (N, 4+nc) rows."""
        preds = output[0] if isinstance(output, (list, tuple)) else output
        if preds.ndim == 3:
            preds = preds[0]
        # Transpose if channels-first (4+nc, N)
        if preds.shape[0] < preds.shape[1]:
            preds = preds.T
        return preds

    def predict(self, img_bgr, conf=0.5, verbose=False):
        """Run inference and return results compatible with the existing parsing code."""
        # Settings/GUI values arrive as strings; normalize once so comparisons and NMS work.
        try:
            conf = float(conf)
        except (TypeError, ValueError):
            conf = 0.5
        orig_h, orig_w = img_bgr.shape[:2]
        input_img, scale, pad_x, pad_y = self._letterbox(img_bgr)

        blob = cv2.dnn.blobFromImage(
            input_img, 1 / 255.0, (self.input_size, self.input_size),
            swapRB=True, crop=False
        )
        self.net.setInput(blob)
        outputs = self.net.forward()
        rows = self._yolo_rows(outputs)

        boxes = []
        scores = []
        class_ids = []

        for row in rows:
            class_scores = row[4:]
            if len(class_scores) == 0:
                continue
            class_id = int(np.argmax(class_scores))
            score = float(class_scores[class_id])
            if score < conf:
                continue

            cx, cy, bw, bh = row[:4]
            # Convert from letterboxed coordinates back to original image
            x1 = (cx - bw / 2 - pad_x) / scale
            y1 = (cy - bh / 2 - pad_y) / scale
            x2 = (cx + bw / 2 - pad_x) / scale
            y2 = (cy + bh / 2 - pad_y) / scale

            # Clip to image bounds
            x1 = max(0, min(x1, orig_w - 1))
            y1 = max(0, min(y1, orig_h - 1))
            x2 = max(0, min(x2, orig_w - 1))
            y2 = max(0, min(y2, orig_h - 1))

            boxes.append([x1, y1, x2 - x1, y2 - y1])  # xywh for NMS
            scores.append(score)
            class_ids.append(class_id)

        # Apply NMS
        indices = cv2.dnn.NMSBoxes(boxes, scores, conf, self.iou_threshold)
        if len(indices) == 0:
            detections = []
        else:
            indices = np.array(indices).reshape(-1)
            detections = []
            for i in indices:
                x, y, w, h = boxes[i]
                xyxy = np.array([x, y, x + w, y + h], dtype=np.float32)
                detections.append(_DetectionBox(xyxy, class_ids[i]))

        return [_Results(detections, self.names)]


class _DetectionBox:
    """Minimal box object compatible with existing code that does box.xyxy[0].cpu().numpy() and box.cls[0]."""
    def __init__(self, xyxy, cls_id):
        self._xyxy = xyxy
        self.cls = [cls_id]

    @property
    def xyxy(self):
        # Return a list containing a dummy tensor-like object
        return [_DummyTensor(self._xyxy)]


class _DummyTensor:
    """Dummy to support .cpu().numpy() chain."""
    def __init__(self, arr):
        self.arr = arr

    def cpu(self):
        return self

    def numpy(self):
        return self.arr


class _Results:
    """Minimal results object with .boxes and .names."""
    def __init__(self, boxes, names):
        self.boxes = boxes
        self.names = names
class AreaSelector:
    # Do not expose to JS API — holds pywebview Window (native.AccessibilityObject recursion / WebView2 COM).
    _serializable = False
    HTML_FILE = os.path.join(UI_PATH, "area_selector.html")
    def __init__(self, parent_app):
        self.parent_app = parent_app
        self.overlay_window = None  
        self._open = False
        self._visible = False
        self._areas = {}
        self._visible_areas = {}
        self._screen_capture = None
        self._screenshot_b64 = None
        self._page_ready = False
        self._pending_js = []
        # Track active viewport geometry (logical points for pywebview)
        self.left = 0
        self.top = 0
        self.width = 0
        self.height = 0
    def _to_window_coords(self, left, top, width, height):
        """
        Convert physical-pixel geometry (from _get_areas / capture) into the
        logical points pywebview expects for window x/y/width/height.
        On Windows scale is always 1; on macOS Retina it is typically 2.0.
        Also clamps width/height so a bad (e.g. post-reset) size cannot make
        the overlay cover the entire screen or exceed monitor bounds.
        """
        scale = get_scale_factor()
        if scale <= 0:
            scale = 1.0
        left = int(left)
        top = int(top)
        width = max(1, int(width))
        height = max(1, int(height))
        # SCREEN_* are physical pixels; window geometry is in logical points.
        screen_w = max(1, int(SCREEN_WIDTH * scale))
        screen_h = max(1, int(SCREEN_HEIGHT * scale))
        width = min(width, screen_w)
        height = min(height, screen_h)
        left = max(0, min(left, max(0, screen_w - width)))
        top = max(0, min(top, max(0, screen_h - height)))
        return left, top, width, height

    def show(self):
        """Creates and displays the transparent frameless overlay window.
        Arguments are physical-pixel screen coordinates (same space as _get_areas / capture_frame). They are converted to logical points
        for pywebview.
        """
        # Position below the macOS menu area; use physical pixels because
        # _to_window_coords converts its geometry to logical window points.
        scale = get_scale_factor()
        if scale <= 0:
            scale = 1.0
        macos_offset = int(round(get_macos_menu_offset()))
        left, top, width, height = self._to_window_coords(0, macos_offset, SCREEN_WIDTH, max(1, SCREEN_HEIGHT - macos_offset))
        if self._open and self.overlay_window:
            # If already open, shift/resize it instead of duplicating
            self.resize(left, top, width, height, already_logical=True)
            return

        self._page_ready = False
        self._pending_js = []
        self._screen_capture = self._capture_and_crop()
        self._screenshot_b64 = self._encode_screenshot(self._screen_capture)
        self._view_w = float(width)
        self._view_h = float(height)
        self.left = left
        self.top = top
        self.width = width
        self.height = height
        # Thin js_api only. Do not pass self — it holds the pywebview Window,
        # and pywebview walks that into AccessibilityObject.Bounds recursion.
        outer = self
        class _AreaSelectorApi:
            def window_ready(self, win_x, win_y, width=None, height=None):
                return outer.window_ready(win_x, win_y, width, height)

            def get_screenshot_data(self):
                return outer.get_screenshot_data()

            def save_areas(self, areas):
                return outer.save_areas(areas)

        self.overlay_window = webview.create_window("Area Selector", self.HTML_FILE, js_api=_AreaSelectorApi(), transparent=False, 
                                                    frameless=True, easy_drag=False, on_top=True, resizable=False, focus=True, 
                                                    width=self.width, height=self.height, x=self.left, y=self.top, background_color="#000000", 
                                                    min_size=(10, 10))
        self._open = True
        self._visible = True
        self.overlay_window.events.closed += self._on_closed
        if sys.platform == "win32":
            def maximize_area_selector():
                try:
                    hwnd = _get_hwnd(self.overlay_window)
                    if hwnd:
                        user32.ShowWindow(wintypes.HWND(hwnd), SW_MAXIMIZE)
                except Exception as e:
                    try:
                        self.parent_app.set_status("Failed to maximize area selector:", e)
                    except Exception:
                        pass

            self.overlay_window.events.shown += maximize_area_selector
    def hide(self):
        """Destroys the current window instance completely.
        Clear _open BEFORE destroy so concurrent minigame threads that still
        call clear()/draw()/_eval skip the disposed WebView2 and avoid
        ObjectDisposedException (logged by pywebview as 'Error occurred in script').
        Destroy is scheduled off the JS-API thread to avoid pywebview deadlock.
        """
        win = self.overlay_window
        if not win or not self._open:
            self._open = False
            self._visible = False
            return

        self._open = False
        self._visible = False
        self.overlay_window = None
        _schedule_webview_destroy(win, after=self._on_closed)
    def window_ready(self, win_x, win_y, width=None, height=None):
        """JS signals the page is ready — record CSS client size and push screenshot.
        width/height are window.innerWidth / innerHeight (CSS pixels). Using
        these for box conversion fixes the off-screen drawing that happens
        when display scale ≠ 100% and SCREEN_* (physical) ≠ canvas size.
        """
        try:
            if width is not None and height is not None:
                w = float(width)
                h = float(height)
                if w > 0 and h > 0:
                    self._view_w = w
                    self._view_h = h
        except (TypeError, ValueError):
            pass

        if self._screenshot_b64 and self.overlay_window and self._open:
            # Inject Via A Short Data Reference; Js Stores It And Draws.
            try:
                # Pass As Return Value Of A Dedicated Getter Instead Of
                # Embedding A Huge String In Evaluate_Js When Possible.
                self.overlay_window.evaluate_js("window.__applyScreenshot && window.__applyScreenshot()")
            except Exception:
                pass

        self._page_ready = True
        self._flush_pending_js()
        return None

    def update(self, areas_dict, data):
        self.clear()
        scale = get_scale_factor() or 1.0
        if scale <= 0:
            scale = 1.0
        menu_offset_pixels = int(round(get_macos_menu_offset() * scale))
        self._visible_areas = {}
        visible_areas = []
        automation_mode = data["automation_mode"]
        special_rod = data["special_rod"]
        if automation_mode == "fishing":
            if special_rod == "bellona":
                visible_areas.append("fish_1_bellona")
                visible_areas.append("fish_2_bellona")
            elif special_rod == "tranquility":
                visible_areas.append("fish_tranquility")
            else:
                visible_areas.append("fish")
            if data["detection_method"] == "friend_area" or data["restart_method"] == "friend_area":
                visible_areas.append("friend")
            if data["auto_totem"] == True:
                visible_areas.append("totem")
            if data["hunt_detect"] == True:
                visible_areas.append("chat")
            if data["sovereign_recharge"] == True:
                visible_areas.append("sovereign")
            if special_rod == "noiseform":
                visible_areas.append("noiseform")
            elif special_rod == "lullaby":
                visible_areas.append("lullaby")
            elif special_rod == "stellarwave":
                visible_areas.append("stellarwave")
        elif automation_mode == "appraisal":
            visible_areas.append("appraisal_hotbar")
        elif automation_mode == "treasure_appraisal":
            visible_areas.append("treasure_appraisal")
        elif automation_mode == "enchant":
            visible_areas.append("enchantment")
        elif automation_mode == "angler":
            visible_areas.append("angler_quest")
        if automation_mode == "angler" or data["sovereign_recharge"] == True:
            visible_areas.append("backpack")
        for name in AREA_ORDER:
            area_data = (areas_dict or {}).get(name)
            if not isinstance(area_data, dict):
                # Unset: treat default as relative to the current Roblox window
                default = dict(AREA_CONFIG[name]["default"])
                try:
                    area_data = self.parent_app._map_relative_area_to_screen(default)
                except Exception:
                    area_data = default
            color = AREA_CONFIG[name]["color"]
            label = AREA_CONFIG[name].get("label", name)
            self._areas[name] = self.pixels_to_ratios(area_data)
            # Now draw the areas
            if name in visible_areas:
                self._visible_areas[name] = {"color": color, "label": label}
        # Convert ratios to logical canvas coordinates (CSS pixels).
        # SCREEN_WIDTH/HEIGHT are logical; menu_offset_pixels is physical and
        # must be converted to logical before subtracting from the canvas y.
        menu_offset_logical = menu_offset_pixels / scale
        boxes = {}
        for name, style in self._visible_areas.items():
            area = self._areas[name]
            boxes[name] = {
                "x": area["x"] * SCREEN_WIDTH,
                "y": area["y"] * SCREEN_HEIGHT - menu_offset_logical,
                "width": area["width"] * SCREEN_WIDTH,
                "height": area["height"] * SCREEN_HEIGHT,
                **style,
            }
        self._eval(f"window.fishOverlay && window.fishOverlay.setBoxes({json.dumps(boxes)})")
        # Draw cyan outline of the detected Roblox window (or full screen fallback)
        roblox = getattr(self.parent_app, "roblox_bounds", None)
        if roblox and isinstance(roblox, dict):
            try:
                left = float(roblox.get("left", 0) or 0)
                top = float(roblox.get("top", 0) or 0)
                width = float(roblox.get("width", 0) or 0)
                height = float(roblox.get("height", 0) or 0)
                # Same coordinate space as the area boxes (logical CSS pixels)
                roblox_js = {
                    "x": left,
                    "y": top - menu_offset_logical,
                    "width": width,
                    "height": height,
                    "color": "#00FFFF",
                    "label": "Roblox",
                }
                self._eval(f"window.fishOverlay && window.fishOverlay.setRobloxRect({json.dumps(roblox_js)})")
            except Exception:
                self._eval("window.fishOverlay && window.fishOverlay.setRobloxRect(null)")
        else:
            self._eval("window.fishOverlay && window.fishOverlay.setRobloxRect(null)")
    def resize(self, left, top, width, height, already_logical=False):
        """Resizes and moves the window dynamically if it exists.
        By default arguments are physical pixels (same as show()).
        Pass already_logical=True when the caller has already converted them.
        """
        if not already_logical:
            left, top, width, height = self._to_window_coords(left, top, width, height)
        self.left = left
        self.top = top
        self.width = width
        self.height = height
        if self.overlay_window and self._open:
            try:
                self.overlay_window.move(self.left, self.top)
                self.overlay_window.resize(self.width, self.height)
            except Exception:
                # Window may already be disposed (race with stop_macro / hide)
                self._open = False
                self.overlay_window = None
    def pixels_to_ratios(self, area):
        """Convert pixels to ratios by dividing values by screen width and height"""
        if not isinstance(area, dict):
            return {"x": 0.0, "y": 0.0, "width": 0.0, "height": 0.0}

        values = {
            "x": float(area.get("x", 0)),
            "y": float(area.get("y", 0)),
            "width": float(area.get("width", area.get("w", 0))),
            "height": float(area.get("height", area.get("h", 0))),
        }
        if any(abs(values[key]) > 1 for key in values):
            values["x"] /= SCREEN_WIDTH
            values["y"] /= SCREEN_HEIGHT
            values["width"] /= SCREEN_WIDTH
            values["height"] /= SCREEN_HEIGHT
        return values

    def clear(self):
        """Clears rendering elements inside the web view context."""
        self._eval("window.fishOverlay && window.fishOverlay.clear()")
    def get_screenshot_data(self):
        """Return the data-URL of the frozen (menu-bar-cropped) screenshot."""
        return self._screenshot_b64 or ""

    def save_areas(self, areas):
        """Persist the current canvas boxes as ratios relative to the Roblox window.
        0,0 = left/top of the cached Roblox bounds; 1,1 = width/height of the Roblox bounds.
        Also caches the Roblox window coordinates used for the conversion.
        Called from JS on Esc / F6 / beforeunload so changes are always written back.
        """
        if not isinstance(areas, dict):
            areas = {}
        scale = get_scale_factor() or 1.0
        if scale <= 0:
            scale = 1.0
        # menu_offset is stored/used in logical units to match the canvas and
        # SCREEN_WIDTH/HEIGHT (which are logical).
        menu_offset_logical = get_macos_menu_offset()
        # Detect and cache the Roblox window bounds (falls back to full screen)
        try:
            roblox = self.parent_app.detect_roblox()
        except Exception:
            roblox = {"left": 0, "top": 0, "width": SCREEN_WIDTH, "height": SCREEN_HEIGHT}
        r_left = float(roblox.get("left", 0) or 0)
        r_top = float(roblox.get("top", 0) or 0)
        r_w = float(roblox.get("width", 0) or 0)
        r_h = float(roblox.get("height", 0) or 0)
        if r_w < 10 or r_h < 10:
            r_left, r_top, r_w, r_h = 0.0, 0.0, float(SCREEN_WIDTH), float(SCREEN_HEIGHT)
        self.parent_app.roblox_bounds_cache = {
            "left": r_left,
            "top": r_top,
            "width": r_w,
            "height": r_h,
        }
        self.parent_app.roblox_bounds = dict(self.parent_app.roblox_bounds_cache)
        for name, box in areas.items():
            if name not in self._areas or not isinstance(box, dict):
                continue

            # Canvas pixels → absolute screen position (undo menu offset on Y)
            abs_x = float(box.get("x", 0))
            abs_y = float(box.get("y", 0)) + menu_offset_logical
            abs_w = float(box.get("width", box.get("w", 0)))
            abs_h = float(box.get("height", box.get("h", 0)))
            # Convert absolute → relative to cached Roblox window
            rel_x = (abs_x - r_left) / r_w if r_w > 0 else 0.0
            rel_y = (abs_y - r_top) / r_h if r_h > 0 else 0.0
            rel_w = abs_w / r_w if r_w > 0 else 0.0
            rel_h = abs_h / r_h if r_h > 0 else 0.0
            self._areas[name] = {
                "x": rel_x,
                "y": rel_y,
                "width": rel_w,
                "height": rel_h,
            }
            self.parent_app.bar_areas[name] = dict(self._areas[name])
        self.parent_app.save_misc_settings()
        try:
            self.parent_app.set_status(f"Areas saved relative to Roblox ({int(r_left)}, {int(r_top)}, {int(r_w)}×{int(r_h)})")
        except Exception:
            pass

        self.hide()
    def request_save_and_close(self):
        """Ask the page to persist its current boxes before closing."""
        if not self._open or not self.overlay_window:
            return

        if not self._page_ready:
            self.hide()
            return

        self.overlay_window.evaluate_js("window.fishOverlay && window.fishOverlay.saveAndClose()")
    def draw(self, x1, y1, x2, y2, color, show_bar_center=False, label=""):
        """Evaluates JS drawing contexts based on calculations inside the viewport.
        bar_center / box_size / canvas_offset are in physical pixels relative to
        the fish capture region; they are converted to logical CSS pixels for
        the overlay canvas (which matches the logical window size).
        """
        # Ensure the overlay exists before trying to execute scripts on it
        if not self._open or not self.overlay_window:
            return

        scale = get_scale_factor()
        if scale <= 0:
            scale = 1.0
        shape = {
            "x1": int(x1 / scale),
            "y1": int(y1 / scale),
            "x2": int(x2 / scale),
            "y2": int(y2 / scale),
            "color": str(color),
            "show_bar_center": bool(show_bar_center),
            "label": str(label or "")
        }
        self._eval(f"window.fishOverlay && window.fishOverlay.draw({json.dumps(shape)})")
    def _eval(self, script):
        """Safely executes JavaScript strings within the running window environment.
        Calls made before the page is ready are queued — evaluate_js during
        create_window can fail and must not tear the overlay down (that was dropping the screenshot)."""
        if not (self.overlay_window and self._open):
            return

        if not self._page_ready:
            self._pending_js.append(script)
            return

        try:
            self.overlay_window.evaluate_js(script)
        except Exception:
            # Page may not be attached yet; keep the window and retry later.
            self._pending_js.append(script)
    def _flush_pending_js(self):
        if not (self.overlay_window and self._open and self._page_ready):
            return

        pending = self._pending_js
        self._pending_js = []
        for script in pending:
            try:
                self.overlay_window.evaluate_js(script)
            except Exception:
                self._pending_js.append(script)
    def _capture_and_crop(self):
        """Capture full screen and remove the macOS menu bar strip so the
        image matches the frameless window geometry (no menu bar)."""
        frame = self.parent_app.capture_single_frame()
        if frame is None:
            return None

        if frame.ndim == 3 and frame.shape[2] == 4:
            frame = frame[:, :, :3].copy()
        scale = get_scale_factor()
        macos_offset = get_macos_menu_offset()
        if scale <= 0:
            scale = 1.0
        self._scale = scale
        # Crop top (macOS menu bar) so canvas y=0 aligns with menu macos_offset
        menu_bar_pixels = int(round(macos_offset * scale))
        if 0 < menu_bar_pixels < frame.shape[0]:
            frame = frame[
                menu_bar_pixels:int(round(SCREEN_HEIGHT * scale)),
                0:int(round(SCREEN_WIDTH * scale)),
            ]
        frame = np.clip(frame.astype(np.int16) - 15, 0, 255).astype(np.uint8)
        return frame

    def _encode_screenshot(self, frame):
        """Encode BGR numpy frame as a JPEG data-URL for the canvas."""
        if frame is None:
            return None

        try:
            # Jpeg Keeps The Payload Small Enough For Evaluate_Js
            ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            if not ok:
                return None

            b64 = base64.b64encode(buf.tobytes()).decode("ascii")
            return "data:image/jpeg;base64," + b64

        except Exception:
            return None

    def is_open(self):
        return self._open

    def _on_closed(self):
        """Internal callback cleaning lifecycle states upon execution exit."""
        self.overlay_window = None
        self._open = False
        self._visible = False
class Api:
    def __init__(self):
        self.vars = {} # Save Entry Variables Here
        self.current_config = self.get_last_config()

        # Start Hotkey Listener
        self.hotkey_state = 0
        self.rebind_target = None
        try:
            self.key_listener = KeyListener(on_press=self.on_key_press)
            self.key_listener.daemon = True
            self.key_listener.start()
        except Exception as e:
            self.set_status(f"Key Listener error: {e}")
        # Store Screen Width And Height To Use Later
        self.SCREEN_SCALE = ((SCREEN_WIDTH / 1920) + (SCREEN_HEIGHT / 1080)) / 2
        # Macro State
        self.macro_running = False
        self.macro_thread = None
        self.active_config = "Default"
        # Screen Capture
        self.capture_thread = None
        self.capture_frame = None
        self.capture_id = 0
        self.scan_delay = 0.1
        # Utility Classes
        self.area_selector = AreaSelector(self)
        # Safe Defaults Before Key Listener Starts (Will Be Overwritten By Load_Misc_Settings)
        self.js_version_info = {}
        scale = get_scale_factor()
        menu_offset = get_macos_menu_offset()
        self.bar_areas = {name: None for name in AREA_ORDER}
        self.roblox_bounds_cache = None
        self.current_rod_name = "Default"
        self.session_start = 0.0
        self.catch_rate = 0.0
        # ONNX model (lazy loaded)
        self.roblox_bounds = {}
        self.yolo_model = None
        # Message box synchronization (custom banner)
        self.misc_settings = {}
        self._message_box_event = None
        self._message_box_result = None
        self.perfect_catch_rate = 0.0
        self.current_cycle = 0
        self.middle_top = 0
        self.scale_x_1440 = SCREEN_WIDTH / 2560
        self.scale_y_1440 = SCREEN_HEIGHT / 1440
        self.scale_x_1080 = SCREEN_WIDTH / 1920
        self.scale_y_1080 = SCREEN_HEIGHT / 1080
        self.scale_x_roblox = SCREEN_WIDTH / 1920
        self.scale_y_roblox = SCREEN_WIDTH / 1049
        self.status_left = 20
        self.status_top = (menu_offset * scale) + 40
        self.status_right = (300 * scale * self.scale_x_1080)
        self.status_bottom = (230 * scale * self.scale_y_1080)
        self.status_overlay.hide()
        self._ensure_default_config()
    # Area Selector
    def open_area_selector(self):
        # Detect Roblox window (falls back to full-screen coordinates) and store for the overlay
        self.roblox_bounds = self.detect_roblox()
        # Build Current Areas From Bar_Areas Or Area_Config Defaults (All Keys, Including Appraisal)
        # If a Roblox cache exists, stored areas are relative and must be mapped onto the
        # current Roblox window (or full screen if not found) before rendering.
        self.status_overlay.hide()
        areas = {}
        use_relative = isinstance(getattr(self, "roblox_bounds_cache", None), dict)
        for name in AREA_ORDER:
            a = self.bar_areas.get(name)
            # Valid stored area: map if relative cache exists, else treat as absolute (legacy)
            if (isinstance(a, dict) and float(a.get("width", 0) or 0) > 0
                    and float(a.get("height", 0) or 0) > 0):
                if use_relative:
                    areas[name] = self._map_relative_area_to_screen(a)
                else:
                    areas[name] = dict(a)
            else:
                # Unset area: treat AREA_CONFIG default as relative to the current
                # Roblox window (falls back to full-screen when Roblox is not found).
                # This ensures defaults track the Roblox window instead of the full screen.
                default = dict(AREA_CONFIG[name]["default"])
                areas[name] = self._map_relative_area_to_screen(default)
        if hasattr(self, "area_selector") and self.area_selector and self.area_selector.is_open():
            self.area_selector.request_save_and_close()
        else:
            self.save_settings()
            self.area_selector.show()
            self.area_selector.update(areas, self.vars)
    # Debug Screenshots
    def take_debug_screenshot(self):
        """
        Capture every area in AREA_ORDER plus a full-screen shot, and save
        debug images as debug_<name>.png / debug_full.png.
        """
        full_img = self.capture_single_frame()
        if full_img is None:
            self.set_status("Full screen is empty")
            return

        try:
            cv2.imwrite(os.path.join(EDITABLE_PATH, "debug_full.png"), full_img)
        except Exception as e:
            self.set_status(f"Error saving full screenshot: {e}")
            return

        visible_areas = []
        automation_mode = self.vars["automation_mode"]
        special_rod = self.vars["special_rod"]
        if automation_mode == "fishing":
            if special_rod == "bellona":
                visible_areas.append("fish_1_bellona")
                visible_areas.append("fish_2_bellona")
            elif special_rod == "tranquility":
                visible_areas.append("fish_tranquility")
            else:
                visible_areas.append("fish")
            if self.vars["detection_method"] == "friend_area" or self.vars["restart_method"] == "friend_area":
                visible_areas.append("friend")
            if self.vars["auto_totem"] == True:
                visible_areas.append("totem")
            if self.vars["hunt_detect"] == True:
                visible_areas.append("chat")
            if self.vars["sovereign_recharge"] == True:
                visible_areas.append("sovereign")
            if special_rod == "noiseform":
                visible_areas.append("noiseform")
            elif special_rod == "lullaby":
                visible_areas.append("lullaby")
            elif special_rod == "stellarwave":
                visible_areas.append("stellarwave")
        elif automation_mode == "appraisal":
            visible_areas.append("appraisal_hotbar")
        elif automation_mode == "treasure_appraisal":
            visible_areas.append("treasure_appraisal")
        elif automation_mode == "enchant":
            visible_areas.append("enchantment")
        elif automation_mode == "angler":
            visible_areas.append("angler_quest")

        saved = ["full"]
        try:
            for name in AREA_ORDER:
                if name not in visible_areas:
                    continue
                left, top, right, bottom, _, _ = self.get_areas(name)
                # Clamp To Image Bounds
                h, w = full_img.shape[:2]
                top = max(0, min(top, h - 1))
                bottom = max(top + 1, min(bottom, h))
                left = max(0, min(left, w - 1))
                right = max(left + 1, min(right, w))
                crop = full_img[top:bottom, left:right]
                if crop.size == 0:
                    continue

                cv2.imwrite(os.path.join(EDITABLE_PATH, f"debug_{name}.png"), crop)
                saved.append(name)
        except Exception as e:
            self.set_status(f"Error saving region screenshots: {e}")
            return

        self.set_status(f"Took a screenshot of {', '.join(saved)}")
    def _enumerate_windows(self):
        """Cross-platform window list (similar to SolarAutomateV3.refresh_windows).
        Returns a list of dicts with keys: title, exe, hwnd, left, top, width, height.
        """
        windows = []
        if sys.platform == "win32":
            # Pure ctypes EnumWindows path.
            # Avoids pygetwindow which breaks on Python 3.13+/3.14 with:
            # ctypes.ArgumentError: expected LP_RECT instance instead of pointer to RECT
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            # Explicit argtypes so byref(RECT) is accepted as LP_RECT
            user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
            user32.GetWindowRect.restype = wintypes.BOOL
            user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
            user32.GetWindowTextLengthW.restype = ctypes.c_int
            user32.GetWindowTextW.argtypes = [wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
            user32.GetWindowTextW.restype = ctypes.c_int
            user32.IsWindowVisible.argtypes = [wintypes.HWND]
            user32.IsWindowVisible.restype = wintypes.BOOL
            user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            user32.GetWindowThreadProcessId.restype = wintypes.DWORD
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.QueryFullProcessImageNameW.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, ctypes.c_wchar_p, ctypes.POINTER(wintypes.DWORD)
            ]
            kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL

            collected = []

            def _enum_callback(hwnd, lparam):
                try:
                    if not user32.IsWindowVisible(hwnd):
                        return True
                    length = user32.GetWindowTextLengthW(hwnd)
                    title = ""
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buf, length + 1)
                        title = buf.value or ""
                    rect = RECT()
                    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                        return True
                    left = int(rect.left)
                    top = int(rect.top)
                    width = int(rect.right - rect.left)
                    height = int(rect.bottom - rect.top)
                    # Skip empty/tiny windows early
                    if width < 1 or height < 1:
                        return True

                    exe = ""
                    try:
                        pid = wintypes.DWORD()
                        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                        if pid.value:
                            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
                            if handle:
                                try:
                                    size = wintypes.DWORD(260)
                                    buf = ctypes.create_unicode_buffer(size.value)
                                    if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                                        exe = os.path.basename(buf.value) or ""
                                finally:
                                    kernel32.CloseHandle(handle)
                    except Exception:
                        exe = ""

                    collected.append({
                        "title": title,
                        "exe": exe,
                        "hwnd": int(hwnd),
                        "left": left,
                        "top": top,
                        "width": width,
                        "height": height,
                    })
                except Exception:
                    pass
                return True

            WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            user32.EnumWindows(WNDENUMPROC(_enum_callback), 0)
            windows.extend(collected)
        elif sys.platform == "darwin":
            window_list = Quartz.CGWindowListCopyWindowInfo(
                Quartz.kCGWindowListExcludeDesktopElements | Quartz.kCGWindowListOptionOnScreenOnly,
                Quartz.kCGNullWindowID,
            )
            for window in window_list or []:
                owner = window.get(Quartz.kCGWindowOwnerName, "") or ""
                title = window.get(Quartz.kCGWindowName, "") or ""
                bounds = window.get(Quartz.kCGWindowBounds, {}) or {}
                hwnd = window.get(Quartz.kCGWindowNumber, 0) or 0
                windows.append({
                    "title": title,
                    "exe": owner,
                    "hwnd": int(hwnd) if hwnd else 0,
                    "left": int(bounds.get("X", 0) or 0),
                    "top": int(bounds.get("Y", 0) or 0),
                    "width": int(bounds.get("Width", 0) or 0),
                    "height": int(bounds.get("Height", 0) or 0),
                })
        elif sys.platform.startswith("linux"):
            try:
                disp = _get_xdisplay()
                root = disp.screen().root
                NET_CLIENT_LIST = disp.intern_atom("_NET_CLIENT_LIST")
                NET_WM_NAME = disp.intern_atom("_NET_WM_NAME")
                NET_WM_PID = disp.intern_atom("_NET_WM_PID")
                UTF8_STRING = disp.intern_atom("UTF8_STRING")
                prop = root.get_full_property(NET_CLIENT_LIST, X.AnyPropertyType)
                if prop:
                    for win_id in prop.value:
                        try:
                            window = disp.create_resource_object("window", win_id)
                        except Exception:
                            continue

                        title = ""
                        try:
                            net_name = window.get_full_property(NET_WM_NAME, UTF8_STRING)
                            if net_name and net_name.value:
                                raw = net_name.value
                                title = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
                        except Exception:
                            pass

                        if not title:
                            try:
                                wm_name = window.get_wm_name()
                                if wm_name:
                                    title = wm_name if isinstance(wm_name, str) else str(wm_name)
                            except Exception:
                                pass

                        exe = ""
                        try:
                            pid_prop = window.get_full_property(NET_WM_PID, X.AnyPropertyType)
                            if pid_prop and pid_prop.value:
                                comm_path = f"/proc/{int(pid_prop.value[0])}/comm"
                                with open(comm_path, "r", encoding="utf-8") as comm:
                                    exe = comm.read().strip()
                        except Exception:
                            pass

                        left = top = width = height = 0
                        try:
                            geom = window.get_geometry()
                            width, height = geom.width, geom.height
                            try:
                                abs_coords = root.translate_coords(window, 0, 0)
                                left, top = abs_coords.x, abs_coords.y
                            except Exception:
                                left, top = geom.x, geom.y
                        except Exception:
                            pass

                        windows.append({
                            "title": title or "",
                            "exe": exe,
                            "hwnd": int(win_id),
                            "left": int(left or 0),
                            "top": int(top or 0),
                            "width": int(width or 0),
                            "height": int(height or 0),
                        })
            except Exception:
                pass

        return windows

    def get_window_info(self, window_name):
        """Return (left, top, width, height) of the first matching window.
        Matches on title or process/owner name containing window_name (case-insensitive).
        Prefers larger windows when several match. Falls back to full screen if none found.
        Cross-platform (Windows / macOS / Linux), adapted from SolarAutomateV3 window finding.
        """
        name = (window_name or "").strip().lower()
        candidates = []
        try:
            for info in self._enumerate_windows():
                title = (info.get("title") or "").lower()
                exe = (info.get("exe") or "").lower()
                if name and (name in title or name in exe):
                    # Skip tiny / empty windows
                    if info.get("width", 0) < 50 or info.get("height", 0) < 50:
                        continue

                    candidates.append(info)
        except Exception:
            candidates = []
        if candidates:
            # Prefer windows whose title contains the name, then largest area
            def score(info):
                title = (info.get("title") or "").lower()
                area = (info.get("width") or 0) * (info.get("height") or 0)
                title_hit = 1 if name in title else 0
                return (title_hit, area)

            best = max(candidates, key=score)
            return best["left"], best["top"], best["width"], best["height"]

        # Fallback
        try:
            import pyautogui
            sw, sh = pyautogui.size()
        except Exception:
            sw, sh = getattr(self, "SCREEN_WIDTH", 1920), getattr(self, "SCREEN_HEIGHT", 1080)
        return 0, 0, abs(int(sw)), abs(int(sh))

    def detect_roblox(self):
        """Called from the Detect Roblox button. Prints and reports window bounds."""
        left, top, width, height = self.get_window_info("Roblox")
        if left == 0 and top == 0 and width == SCREEN_WIDTH and height == SCREEN_HEIGHT:
            # Fallback: primary monitor's usable work area
            work_area = get_primary_work_area()
            self.set_status(f"Detected Full Screen coordinates at {work_area}")
            return {
                "left": work_area["left"],
                "top": work_area["top"],
                "width": work_area["width"],
                "height": work_area["height"],
            }
        self.set_status(f"Detected Roblox window coordinates at {left}, {top}, {width}, {height}")
        return {"left": left, "top": top, "width": width, "height": height}

    def activate_roblox(self):
        """Bring the Roblox window to the foreground.
        Uses the same window-matching and platform activation approach as
        SolarAutomate.cmd_winactivate (see SolarAutomate.py ~4427-4741).
        """
        name = "roblox"
        candidates = []
        try:
            for info in self._enumerate_windows():
                title = (info.get("title") or "").lower()
                exe = (info.get("exe") or "").lower()
                if name in title or name in exe:
                    # Skip tiny / empty windows
                    if info.get("width", 0) < 50 or info.get("height", 0) < 50:
                        continue
                    candidates.append(info)
        except Exception:
            candidates = []

        if not candidates:
            self.set_status("Roblox window not found")
            return False

        # Prefer windows whose title contains the name, then largest area
        def score(info):
            title = (info.get("title") or "").lower()
            area = (info.get("width") or 0) * (info.get("height") or 0)
            title_hit = 1 if name in title else 0
            return (title_hit, area)

        info = max(candidates, key=score)

        try:
            if sys.platform == "win32":
                user32 = ctypes.windll.user32
                hwnd = info.get("hwnd") or 0
                if not hwnd:
                    self.set_status("Roblox window handle not available")
                    return False
                # Restore if minimized (SW_RESTORE = 9)
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)
                user32.SetForegroundWindow(hwnd)
                self.set_status("Activated Roblox window")
                return True

            elif sys.platform == "darwin":
                # Prefer process name for activation (more reliable than title)
                process_name = info.get("exe") or ""
                title = info.get("title") or ""
                if process_name:
                    script = f'''
                    tell application "System Events"
                        set frontmost of process "{process_name}" to true
                    end tell
                    '''
                else:
                    script = f'''
                    tell application "System Events"
                        set procs to every process whose name contains "{title}"
                        if (count of procs) > 0 then
                            set frontmost of item 1 of procs to true
                        end if
                    end tell
                    '''
                subprocess.run(
                    ["osascript", "-e", script],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                self.set_status("Activated Roblox window")
                return True

            elif sys.platform.startswith("linux"):
                d = Xdisplay.Display()
                try:
                    win = d.create_resource_object("window", info["hwnd"])
                    win.set_input_focus(X.RevertToParent, X.CurrentTime)
                    win.configure(stack_mode=X.Above)
                    d.sync()
                finally:
                    d.close()
                self.set_status("Activated Roblox window")
                return True

        except Exception:
            print(traceback.format_exc())
            self.set_status("Failed to activate Roblox window")
            return False

        self.set_status("Activate Roblox not supported on this platform")
        return False