"""Files only their owner reads: the folders an app's secrets go in are made so (``private_dir``), and a secret file
another account on this machine could read is found (``exposed``) before the app uses it.

Standard library only.

On macOS and Linux that is the mode: a private folder is 0700, and a secret file gives its group and others nothing.
On Windows it is the access control list: a private folder keeps none of its parent's entries and grants only its
owner, this account and SYSTEM (its files inherit that), and a secret file is exposed when an entry lets anyone read
it but its owner (or OWNER RIGHTS), this account, SYSTEM or the Administrators (Everyone, Users, Authenticated Users,
another account), or when it has no list at all. Accounts are told apart by their security ids, through the system's
own security calls (no command is run).
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _advapi32.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
                                                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                                ctypes.POINTER(ctypes.c_void_p)]
    _advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.SetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
                                                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    _advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    _advapi32.GetAce.restype = wintypes.BOOL
    _advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    _advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG)]
    _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    _advapi32.GetSecurityDescriptorDacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL),
                                                    ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
    _advapi32.GetSecurityDescriptorDacl.restype = wintypes.BOOL
    _advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    _advapi32.OpenProcessToken.restype = wintypes.BOOL
    _advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                              ctypes.POINTER(wintypes.DWORD)]
    _advapi32.GetTokenInformation.restype = wintypes.BOOL
    _advapi32.LookupAccountSidW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, wintypes.LPWSTR,
                                            ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR,
                                            ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(ctypes.c_int)]
    _advapi32.LookupAccountSidW.restype = wintypes.BOOL
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p

SE_FILE_OBJECT = 1
OWNER_SECURITY_INFORMATION = 0x1
DACL_SECURITY_INFORMATION = 0x4
PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
ACCESS_ALLOWED_ACE_TYPES = (0x0, 0x9)  # allowed, allowed with a condition
INHERIT_ONLY_ACE = 0x08  # an entry for what is made inside, not for the folder or file itself
READ_RIGHTS = 0x0001 | 0x80000000 | 0x10000000  # FILE_READ_DATA, GENERIC_READ, GENERIC_ALL
SYSTEM, ADMINISTRATORS, OWNER_RIGHTS = "S-1-5-18", "S-1-5-32-544", "S-1-3-4"


def _sid(psid) -> str:
    s = wintypes.LPWSTR()
    if not _advapi32.ConvertSidToStringSidW(psid, ctypes.byref(s)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return s.value
    finally:
        _kernel32.LocalFree(s)


def _account(psid) -> str:
    """The account or group a security id names (DOMAIN\\name), for messages; its id when the system knows no name."""
    name, domain = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
    n, d, use = wintypes.DWORD(256), wintypes.DWORD(256), ctypes.c_int()
    if _advapi32.LookupAccountSidW(None, psid, name, ctypes.byref(n), domain, ctypes.byref(d), ctypes.byref(use)):
        return f"{domain.value}\\{name.value}" if domain.value else name.value
    return _sid(psid)


def current_sid() -> str:
    """This account's security id (Windows)."""
    token = wintypes.HANDLE()
    if not _advapi32.OpenProcessToken(_kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = wintypes.DWORD()
        _advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser: its size first
        buf = ctypes.create_string_buffer(size.value)
        if not _advapi32.GetTokenInformation(token, 1, buf, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return _sid(ctypes.c_void_p.from_buffer(buf).value)  # TOKEN_USER.User.Sid
    finally:
        _kernel32.CloseHandle(token)


def _readers(path: Path) -> tuple[str, dict[str, str] | None]:
    """(the owner's security id, the security id and account of every entry that lets someone read ``path`` itself;
    None: it has no list, which lets everyone)."""
    owner, dacl, sd = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    err = _advapi32.GetNamedSecurityInfoW(str(path), SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
                                          ctypes.byref(owner), None, ctypes.byref(dacl), None, ctypes.byref(sd))
    if err:
        raise ctypes.WinError(err)
    try:
        who = _sid(owner)
        if not dacl.value:
            return who, None
        out = {}
        for i in range(ctypes.c_ushort.from_address(dacl.value + 4).value):  # ACL.AceCount
            ace = ctypes.c_void_p()
            if not _advapi32.GetAce(dacl, i, ctypes.byref(ace)):
                raise ctypes.WinError(ctypes.get_last_error())
            kind, flags = ctypes.c_ubyte.from_address(ace.value).value, ctypes.c_ubyte.from_address(ace.value + 1).value
            mask = ctypes.c_uint32.from_address(ace.value + 4).value
            if kind in ACCESS_ALLOWED_ACE_TYPES and not flags & INHERIT_ONLY_ACE and mask & READ_RIGHTS:
                psid = ace.value + 8  # the entry's security id follows its header and mask
                out[_sid(psid)] = _account(psid)
        return who, out
    finally:
        _kernel32.LocalFree(sd)


def exposed(path: Path) -> str | None:
    """Why another account on this machine could read the file ``path`` (None: only its owner does). OSError when it
    cannot be read."""
    path = Path(path)
    if os.name != "nt":
        mode = stat.S_IMODE(path.stat().st_mode)
        return f"mode {mode:04o}: its group or others may read or change it" if mode & 0o077 else None
    owner, readers = _readers(path)
    if readers is None:
        return "it has no access control list, so every account may read it"
    mine = (owner, current_sid(), SYSTEM, ADMINISTRATORS, OWNER_RIGHTS)
    others = sorted(name for sid, name in readers.items() if sid not in mine)
    if not others:
        return None
    more = f" and {len(others) - 3} more" if len(others) > 3 else ""
    return f"its access control list lets {', '.join(others[:3])}{more} read it"


def private_dir(path: Path) -> Path:
    """The folder ``path`` (made with its parents) open to its owner only: 0700 on macOS and Linux; on Windows none of
    its parent's entries, full control for its owner, this account and SYSTEM, inherited by what is made in it (and by
    what it holds already). OSError when the system refuses (a drive without access control lists, say)."""
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.chmod(0o700)
        return path
    owner, _ = _readers(path)
    entries = "".join(f"(A;OICI;FA;;;{s})" for s in dict.fromkeys((owner, current_sid(), "SY")))
    sd = ctypes.c_void_p()
    if not _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(f"D:P{entries}", 1, ctypes.byref(sd), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        present, dacl, defaulted = wintypes.BOOL(), ctypes.c_void_p(), wintypes.BOOL()
        if not _advapi32.GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)):
            raise ctypes.WinError(ctypes.get_last_error())
        err = _advapi32.SetNamedSecurityInfoW(str(path), SE_FILE_OBJECT,
                                              DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                                              None, None, dacl, None)
        if err:
            raise ctypes.WinError(err)
    finally:
        _kernel32.LocalFree(sd)
    return path
