"""Windows Credential Manager and child process lifetime support."""

import ctypes as ct
from ctypes import wintypes as wt


class Credential(ct.Structure):
    _fields_ = [
        ("Flags", wt.DWORD), ("Type", wt.DWORD), ("TargetName", wt.LPWSTR),
        ("Comment", wt.LPWSTR), ("LastWritten", wt.FILETIME),
        ("BlobSize", wt.DWORD), ("Blob", ct.POINTER(ct.c_ubyte)),
        ("Persist", wt.DWORD), ("AttributeCount", wt.DWORD),
        ("Attributes", ct.c_void_p), ("TargetAlias", wt.LPWSTR),
        ("UserName", wt.LPWSTR),
    ]


class BasicJobLimits(ct.Structure):
    _fields_ = [
        ("ProcessTime", ct.c_longlong), ("JobTime", ct.c_longlong),
        ("Flags", wt.DWORD), ("MinWorkingSet", ct.c_size_t),
        ("MaxWorkingSet", ct.c_size_t), ("ProcessLimit", wt.DWORD),
        ("Affinity", ct.c_size_t), ("Priority", wt.DWORD),
        ("SchedulingClass", wt.DWORD),
    ]


class ExtendedJobLimits(ct.Structure):
    _fields_ = [
        ("BasicLimits", BasicJobLimits), ("IoCounters", ct.c_ulonglong * 6),
        ("ProcessMemoryLimit", ct.c_size_t), ("JobMemoryLimit", ct.c_size_t),
        ("PeakProcessMemory", ct.c_size_t), ("PeakJobMemory", ct.c_size_t),
    ]


def _api(library, name, result, *args):
    function = getattr(ct.WinDLL(library, use_last_error=True), name)
    function.restype = result
    function.argtypes = args
    return function


def read_legacy_runtime_key(tunnel_id):
    target = f"SerenaTunnel/{tunnel_id}"
    generic_credential = 1
    credential_not_found = 1168
    read = _api("advapi32", "CredReadW", wt.BOOL, wt.LPCWSTR, wt.DWORD,
                wt.DWORD, ct.POINTER(ct.POINTER(Credential)))
    free = _api("advapi32", "CredFree", None, ct.c_void_p)
    pointer = ct.POINTER(Credential)()
    if not read(target, generic_credential, 0, ct.byref(pointer)):
        error = ct.get_last_error()
        if error == credential_not_found:
            return None
        raise ct.WinError(error)
    try:
        credential = pointer.contents
        return ct.string_at(credential.Blob, credential.BlobSize).decode("utf-8")
    finally:
        free(pointer)


class ProcessJob:
    """Close the job to stop the process and any subprocesses it started."""

    def __init__(self):
        create = _api("kernel32", "CreateJobObjectW", wt.HANDLE, ct.c_void_p, wt.LPCWSTR)
        configure = _api("kernel32", "SetInformationJobObject", wt.BOOL,
                         wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD)
        self._close = _api("kernel32", "CloseHandle", wt.BOOL, wt.HANDLE)
        self._assign = _api("kernel32", "AssignProcessToJobObject", wt.BOOL,
                            wt.HANDLE, wt.HANDLE)
        self.handle = create(None, None)
        if not self.handle:
            raise ct.WinError(ct.get_last_error())
        limits = ExtendedJobLimits()
        limits.BasicLimits.Flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not configure(self.handle, 9, ct.byref(limits), ct.sizeof(limits)):
            error = ct.get_last_error()
            self.close()
            raise ct.WinError(error)

    def open_process(self, pid):
        open_process = _api("kernel32", "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
        # PROCESS_SET_QUOTA | PROCESS_TERMINATE, required by AssignProcessToJobObject.
        handle = open_process(0x101, False, pid)
        if not handle:
            raise ct.WinError(ct.get_last_error())
        try:
            if not self._assign(self.handle, handle):
                raise ct.WinError(ct.get_last_error())
        finally:
            self._close(handle)

    def close(self):
        if self.handle:
            self._close(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
