"""Private file creation and durable publication primitives for policy backup."""

import os
import sys

_FILE_PERSISTENT_ACLS = 0x00000008


def _bind(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn


def create_private_backup(path):
    """Create a new private file and return its file descriptor to the caller."""
    if os.name != "nt":
        return os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    return _create_windows_backup(path)


def verify_backup_directory(path):
    """Reject a Windows directory without the required local volume capabilities."""
    if os.name == "nt":
        _windows_backup_directory(path, synchronize=False)


def sync_backup_name(path):
    """Persist the published name in an existing local backup directory."""
    if os.name == "nt":
        _windows_backup_directory(path.parent, synchronize=True)
        return
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    if sys.platform == "darwin":
        # macOS fsync does not ask the drive to flush its own cache.
        import fcntl

        with path.open("r+b") as backup:
            fcntl.fcntl(backup.fileno(), fcntl.F_FULLFSYNC)


def _windows_backup_directory(path, *, synchronize):
    import ctypes as c
    from ctypes import wintypes as w

    kernel = c.WinDLL("kernel32", use_last_error=True)
    dword_p = c.POINTER(w.DWORD)
    create = _bind(kernel, "CreateFileW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD,
                   c.c_void_p, w.DWORD, w.DWORD, w.HANDLE)
    volume = _bind(kernel, "GetVolumeInformationByHandleW", w.BOOL, w.HANDLE, w.LPWSTR,
                   w.DWORD, dword_p, dword_p, dword_p, w.LPWSTR, w.DWORD)
    final_path = _bind(kernel, "GetFinalPathNameByHandleW", w.DWORD, w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD)
    flush = _bind(kernel, "FlushFileBuffers", w.BOOL, w.HANDLE)
    close = _bind(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    write, share_all, open_existing, backup_semantics = 0x40000000, 7, 3, 0x02000000
    handle = create(os.fspath(path), write, share_all, None, open_existing, backup_semantics, None)
    if handle == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        # Directory flushing is documented for NTFS (MS-FSA 2.1.5.7, note 80).
        # A volume GUID for the opened directory also rules out SMB and mapped shares.
        filesystem, resolved = c.create_unicode_buffer(32), c.create_unicode_buffer(32768)
        file_name_opened_with_volume_guid = 0x00000009
        count = final_path(handle, resolved, len(resolved), file_name_opened_with_volume_guid)
        if not 0 < count < len(resolved) or not resolved.value.startswith("\\\\?\\Volume{"):
            raise OSError("The backup directory is not on a local volume.")
        flags = w.DWORD()
        if not volume(handle, None, 0, None, None, c.byref(flags), filesystem, len(filesystem)):
            raise c.WinError(c.get_last_error())
        if filesystem.value != "NTFS":
            raise OSError("The backup filesystem must support NTFS directory flushing.")
        if not flags.value & _FILE_PERSISTENT_ACLS:
            raise OSError("The backup filesystem does not enforce ACLs.")
        if synchronize and not flush(handle):
            raise c.WinError(c.get_last_error())
    finally:
        close(handle)


def _create_windows_backup(path):
    import ctypes as c
    from ctypes import wintypes as w
    import msvcrt

    kernel = c.WinDLL("kernel32", use_last_error=True)
    security = c.WinDLL("advapi32", use_last_error=True)
    ptr = c.c_void_p
    dword_p = c.POINTER(w.DWORD)

    def checked(ok):
        if not ok:
            raise c.WinError(c.get_last_error())

    class SecurityAttributes(c.Structure):
        _fields_ = [("length", w.DWORD), ("descriptor", ptr), ("inherit_handle", w.BOOL)]

    get_token = _bind(security, "GetTokenInformation", w.BOOL, w.HANDLE, c.c_int, ptr, w.DWORD, dword_p)
    sid_to_string = _bind(security, "ConvertSidToStringSidW", w.BOOL, ptr, c.POINTER(ptr))
    from_sddl = _bind(security, "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                     w.BOOL, w.LPCWSTR, w.DWORD, c.POINTER(ptr), dword_p)
    create_file = _bind(kernel, "CreateFileW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD,
                       c.POINTER(SecurityAttributes), w.DWORD, w.DWORD, w.HANDLE)
    volume_info = _bind(kernel, "GetVolumeInformationByHandleW", w.BOOL, w.HANDLE, w.LPWSTR, w.DWORD,
                       dword_p, dword_p, dword_p, w.LPWSTR, w.DWORD)
    set_file_info = _bind(kernel, "SetFileInformationByHandle", w.BOOL, w.HANDLE, c.c_int, ptr, w.DWORD)
    close_handle = _bind(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    free = _bind(kernel, "LocalFree", ptr, ptr)

    # GetCurrentThreadEffectiveToken is the Windows SDK's -6 pseudo-handle.
    # Use TokenUser rather than the token's default owner (which can be a group).
    effective_token, token_user = -6, 1
    needed = w.DWORD()
    get_token(effective_token, token_user, None, 0, c.byref(needed))
    if c.get_last_error() != 122:  # ERROR_INSUFFICIENT_BUFFER
        raise c.WinError(c.get_last_error())
    user = c.create_string_buffer(needed.value)
    checked(get_token(effective_token, token_user, user, len(user), c.byref(needed)))
    sid_text = ptr()
    checked(sid_to_string(c.cast(user, c.POINTER(ptr))[0], c.byref(sid_text)))  # TOKEN_USER starts with PSID
    try:
        sid = c.wstring_at(sid_text)
    finally:
        free(sid_text)

    descriptor = ptr()
    # P protects the DACL from inheritance; the only ACE grants this user file access.
    checked(from_sddl(f"O:{sid}D:P(A;;FA;;;{sid})", 1, c.byref(descriptor), None))
    try:
        attributes = SecurityAttributes(c.sizeof(SecurityAttributes), descriptor, False)
        generic_write, delete = 0x40000000, 0x00010000
        create_new, normal = 1, 0x80
        handle = create_file(os.fspath(path), generic_write | delete, 0, c.byref(attributes),
                             create_new, normal, None)
        if handle == ptr(-1).value:  # INVALID_HANDLE_VALUE
            raise c.WinError(c.get_last_error())
    finally:
        free(descriptor)

    try:
        # A filesystem such as FAT may ignore the DACL in SECURITY_ATTRIBUTES.
        flags = w.DWORD()
        checked(volume_info(handle, None, 0, None, None, c.byref(flags), None, 0))
        if not flags.value & _FILE_PERSISTENT_ACLS:
            raise OSError("The backup filesystem does not enforce ACLs.")
        return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY | os.O_NOINHERIT)
    except BaseException:
        # Discard only the empty file we created, by handle rather than by name.
        try:
            remove = w.BOOLEAN(True)  # FILE_DISPOSITION_INFO.DeleteFile
            set_file_info(handle, 4, c.byref(remove), c.sizeof(remove))  # FileDispositionInfo
        finally:
            close_handle(handle)
        raise
