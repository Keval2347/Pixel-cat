"""Privacy-preserving Windows UI Automation click target classifier.

Inspects ONLY the UIA ControlType / MSAA Role integer ID under `(x, y)` so Pixel Cat
reacts genuinely to buttons, links, and tabs without reacting to empty/random clicks
and without ever reading text, names, passwords, or URLs.
"""

from __future__ import annotations

import ctypes
import os
import sys
import uuid
from typing import Any, Literal

if sys.platform == "win32":
    from ctypes import wintypes
else:  # pragma: no cover - non-Windows import safety
    wintypes = None  # type: ignore[assignment]

ClickTargetKind = Literal["button", "link", "tab", "none"]

# Windows UI Automation ControlType IDs (Microsoft UIAutomationClient.h)
UIA_BUTTON = 50000
UIA_CHECKBOX = 50002
UIA_HYPERLINK = 50005
UIA_IMAGE = 50006
UIA_MENUITEM = 50011
UIA_RADIOBUTTON = 50013
UIA_TABITEM = 50019
UIA_TEXT = 50020
UIA_GROUP = 50026
UIA_SPLITBUTTON = 50031
UIA_PANE = 50033

UIA_LINK_TYPES = {UIA_HYPERLINK}
UIA_TAB_TYPES = {UIA_TABITEM}
UIA_BUTTON_TYPES = {
    UIA_BUTTON,
    UIA_CHECKBOX,
    UIA_MENUITEM,
    UIA_RADIOBUTTON,
    UIA_SPLITBUTTON,
}
# Leaf visuals inside a <button> or <a> link where walking up 1-2 ancestors resolves the host control
UIA_INLINE_LEAF_TYPES = {UIA_TEXT, UIA_IMAGE, UIA_GROUP}


def _release_com(ptr: Any) -> None:
    if ptr and getattr(ptr, "value", None) and _RELEASE_FN is not None:
        try:
            _RELEASE_FN(_vtable(ptr)[2])(ptr)
        except Exception:
            pass


if sys.platform == "win32" and hasattr(ctypes, "WINFUNCTYPE") and wintypes is not None:

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        @classmethod
        def from_str(cls, text: str) -> "_GUID":
            parsed = uuid.UUID(text)
            return cls(
                parsed.time_low,
                parsed.time_mid,
                parsed.time_hi_version,
                (ctypes.c_ubyte * 8)(*parsed.bytes[8:]),
            )

    _CLSID_CUIAUTOMATION = _GUID.from_str("{FF48DBA4-60EF-4201-AA87-54103EEF594E}")
    _IID_IUIAUTOMATION = _GUID.from_str("{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}")

    _INT_PROP_FN = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int))
    _ELEM_FROM_PT_FN = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, wintypes.POINT, ctypes.POINTER(ctypes.c_void_p)
    )
    _WALKER_GET_FN = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
    _PARENT_FN = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
    )
    _RELEASE_FN = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)

    def _vtable(ptr: ctypes.c_void_p) -> ctypes.POINTER(ctypes.c_void_p):
        return ctypes.cast(
            ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p)).contents,
            ctypes.POINTER(ctypes.c_void_p),
        )
else:  # pragma: no cover - non-Windows stub definitions
    _CLSID_CUIAUTOMATION = None
    _IID_IUIAUTOMATION = None
    _INT_PROP_FN = None
    _ELEM_FROM_PT_FN = None
    _WALKER_GET_FN = None
    _PARENT_FN = None
    _RELEASE_FN = None

    def _vtable(ptr: Any) -> Any:
        return None


def classify_uia_control_type(control_type: int) -> ClickTargetKind:
    """Classify a numeric UIA ControlType ID into button/link/tab/none."""
    if control_type in UIA_LINK_TYPES:
        return "link"
    if control_type in UIA_TAB_TYPES:
        return "tab"
    if control_type in UIA_BUTTON_TYPES:
        return "button"
    return "none"


class UIClickInspector:
    """Caches Windows CUIAutomation + ControlViewWalker on the main thread."""

    def __init__(self) -> None:
        self._uia: ctypes.c_void_p | None = None
        self._walker: ctypes.c_void_p | None = None
        self._init_failed = False
        self._own_pid = os.getpid()

    def _ensure_uia(self) -> bool:
        if sys.platform != "win32" or self._init_failed or _WALKER_GET_FN is None:
            return False
        if self._uia and self._uia.value:
            return True
        try:
            ole32 = ctypes.windll.ole32
            ole32.CoInitialize(None)
            uia = ctypes.c_void_p()
            hr = ole32.CoCreateInstance(
                ctypes.byref(_CLSID_CUIAUTOMATION),
                None,
                5,  # CLSCTX_INPROC_SERVER | CLSCTX_LOCAL_SERVER
                ctypes.byref(_IID_IUIAUTOMATION),
                ctypes.byref(uia),
            )
            if hr != 0 or not uia.value:
                self._init_failed = True
                return False
            self._uia = uia
            walker = ctypes.c_void_p()
            vtbl = _vtable(uia)
            if _WALKER_GET_FN(vtbl[14])(uia, ctypes.byref(walker)) == 0 and walker.value:
                self._walker = walker
            return True
        except Exception:
            self._init_failed = True
            return False

    def inspect_point(self, physical_x: int, physical_y: int) -> ClickTargetKind:
        """Inspect the control type at `(physical_x, physical_y)` without reading text/names."""
        if not self._ensure_uia() or not self._uia:
            return "none"

        elem = ctypes.c_void_p()
        try:
            vtbl = _vtable(self._uia)
            pt = wintypes.POINT(int(physical_x), int(physical_y))
            if _ELEM_FROM_PT_FN(vtbl[7])(self._uia, pt, ctypes.byref(elem)) != 0 or not elem.value:
                return "none"

            evtbl = _vtable(elem)
            pid = ctypes.c_int()
            if _INT_PROP_FN(evtbl[20])(elem, ctypes.byref(pid)) == 0 and pid.value == self._own_pid:
                return "none"

            ctype = ctypes.c_int()
            if _INT_PROP_FN(evtbl[21])(elem, ctypes.byref(ctype)) != 0:
                return "none"

            kind = classify_uia_control_type(int(ctype.value))
            if kind != "none":
                return kind

            # If cursor clicked a label/icon inside a <button> or <a> link, walk up at most 2 parents
            if int(ctype.value) in UIA_INLINE_LEAF_TYPES and self._walker and self._walker.value:
                wvtbl = _vtable(self._walker)
                current = elem
                owned_refs: list[ctypes.c_void_p] = []
                try:
                    for _ in range(2):
                        parent = ctypes.c_void_p()
                        if _PARENT_FN(wvtbl[3])(self._walker, current, ctypes.byref(parent)) != 0 or not parent.value:
                            break
                        owned_refs.append(parent)
                        pvtbl = _vtable(parent)
                        pct = ctypes.c_int()
                        if _INT_PROP_FN(pvtbl[21])(parent, ctypes.byref(pct)) == 0:
                            pkind = classify_uia_control_type(int(pct.value))
                            if pkind != "none":
                                return pkind
                            if int(pct.value) not in UIA_INLINE_LEAF_TYPES:
                                break
                        current = parent
                finally:
                    for ref in owned_refs:
                        _release_com(ref)

            return "none"
        except Exception:
            return "none"
        finally:
            _release_com(elem)

    def shutdown(self) -> None:
        _release_com(self._walker)
        self._walker = None
        _release_com(self._uia)
        self._uia = None
