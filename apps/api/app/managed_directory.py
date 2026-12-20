"""Private canonical directories for new, server-owned project snapshots."""

import os
from pathlib import Path


def create_private_directory(path: Path) -> None:
    if os.name != "nt":
        path.mkdir(mode=0o700)
        return

    # On Windows mkdir(0700) can use OWNER RIGHTS instead of an explicit user
    # SID. A restricted CLI can then lose access even to its assigned files.
    # Create with a protected DACL in one operation. Do not alter parents,
    # existing worktrees, sandbox policy, or the CLI's own capability grants.
    import ctypes as c
    from ctypes import wintypes as w

    class SecurityAttributes(c.Structure):
        _fields_ = [("length", w.DWORD), ("descriptor", w.LPVOID), ("inheritHandle", w.BOOL)]

    security = c.WinDLL("advapi32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [w.LPVOID]
    kernel.LocalFree.restype = w.LPVOID
    kernel.CreateDirectoryW.argtypes = [w.LPCWSTR, c.POINTER(SecurityAttributes)]
    token_info = security.GetTokenInformation
    token_info.argtypes = [w.HANDLE, c.c_int, w.LPVOID, w.DWORD, c.POINTER(w.DWORD)]
    sid_text = security.ConvertSidToStringSidW
    sid_text.argtypes = [w.LPVOID, c.POINTER(w.LPWSTR)]
    to_descriptor = security.ConvertStringSecurityDescriptorToSecurityDescriptorW
    to_descriptor.argtypes = [w.LPCWSTR, w.DWORD, c.POINTER(w.LPVOID), c.POINTER(w.DWORD)]

    # GetCurrentProcessToken() is a query-only pseudo-handle on Windows 8+.
    process_token, token_user = w.HANDLE(-4), 1
    size = w.DWORD()
    token_info(process_token, token_user, None, 0, c.byref(size))
    if not size.value:
        raise c.WinError(c.get_last_error())
    user = c.create_string_buffer(size.value)
    if not token_info(process_token, token_user, user, size, c.byref(size)):
        raise c.WinError(c.get_last_error())
    # TOKEN_USER starts with SID_AND_ATTRIBUTES.Sid.
    sid, descriptor = w.LPWSTR(), w.LPVOID()
    if not sid_text(w.LPVOID.from_buffer(user), c.byref(sid)):
        raise c.WinError(c.get_last_error())
    try:
        dacl = f"D:P(A;OICI;FA;;;{sid.value})(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"
        if not to_descriptor(dacl, 1, c.byref(descriptor), None):
            raise c.WinError(c.get_last_error())
        attributes = SecurityAttributes(c.sizeof(SecurityAttributes), descriptor, False)
        if not kernel.CreateDirectoryW(str(path), c.byref(attributes)):
            raise c.WinError(c.get_last_error())
    finally:
        if descriptor:
            kernel.LocalFree(descriptor)
        kernel.LocalFree(sid)
