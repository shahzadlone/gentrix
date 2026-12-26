"""Win32 owner. Only the host ends of the ConPTY channels are CRT descriptors."""

import _winapi
import ctypes as c
from ctypes.wintypes import DWORD, HANDLE, SHORT, WORD
import msvcrt
import os
import subprocess
from contextlib import ExitStack, contextmanager


kernel = c.WinDLL('kernel32', use_last_error=True)
SIZE = c.c_size_t


class Coord(c.Structure):
    _fields_ = [('x', SHORT), ('y', SHORT)]


class StartupInfoEx(c.Structure):
    _fields_ = [
        ('cb', DWORD), ('reserved', c.c_void_p), ('desktop', c.c_wchar_p), ('title', c.c_wchar_p),
        ('x', DWORD), ('y', DWORD), ('width', DWORD), ('height', DWORD), ('cols', DWORD),
        ('rows', DWORD), ('fill', DWORD), ('flags', DWORD), ('show', WORD), ('reserved2_size', WORD),
        ('reserved2', c.c_void_p), ('stdin', HANDLE), ('stdout', HANDLE), ('stderr', HANDLE),
        ('attributes', c.c_void_p),
    ]


class ProcessInfo(c.Structure):
    _fields_ = [('process', HANDLE), ('thread', HANDLE), ('pid', DWORD), ('tid', DWORD)]


class JobLimits(c.Structure):
    _fields_ = [
        ('process_time', c.c_int64), ('job_time', c.c_int64), ('flags', DWORD),
        ('min_working_set', SIZE), ('max_working_set', SIZE), ('active', DWORD), ('affinity', SIZE),
        ('priority', DWORD), ('scheduling', DWORD), ('io', c.c_uint64 * 6), ('memory', SIZE * 4),
    ]


def check(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


def hresult(code):
    if code < 0:
        raise c.WinError(code)


def contain_worker():
    # The isolated worker is the sole handle owner. Even a watchdog TerminateProcess
    # closes that handle, killing this worker's descendants, never the runner.
    kernel.CreateJobObjectW.restype = HANDLE
    job = HANDLE(kernel.CreateJobObjectW(None, None))
    check(job)
    limits = JobLimits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    check(kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)))
    check(kernel.AssignProcessToJobObject(job, HANDLE(-1)))


def launch(console, argv):
    size = SIZE()
    kernel.InitializeProcThreadAttributeList(None, 1, 0, c.byref(size))
    attributes = c.create_string_buffer(size.value)
    check(kernel.InitializeProcThreadAttributeList(attributes, 1, 0, c.byref(size)))
    try:
        # PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE takes HPCON itself, not &HPCON.
        check(kernel.UpdateProcThreadAttribute(attributes, 0, SIZE(0x20016), console,
                                                SIZE(c.sizeof(console)), None, None))
        # The keeper has redirected pipes. Without explicit null standard
        # handles a new console child can still inherit the keeper's streams.
        # https://github.com/microsoft/terminal/discussions/15814
        start = StartupInfoEx(cb=c.sizeof(StartupInfoEx), flags=subprocess.STARTF_USESTDHANDLES,
                              attributes=c.addressof(attributes))
        info = ProcessInfo()
        command = c.create_unicode_buffer(subprocess.list2cmdline(argv))
        check(kernel.CreateProcessW(argv[0], command, None, None, False, 0x80000,
                                    None, None, c.byref(start), c.byref(info)))
    finally:
        kernel.DeleteProcThreadAttributeList(attributes)
    _winapi.CloseHandle(info.thread)
    return info.process


@contextmanager
def terminal(argv, columns, rows):
    with ExitStack() as cleanup:
        with ExitStack() as child:
            incoming, writer = os.pipe()
            child.callback(os.close, incoming)
            cleanup.callback(os.close, writer)
            reader, outgoing = os.pipe()
            child.callback(os.close, outgoing)
            cleanup.callback(os.close, reader)
            console = HANDLE()
            hresult(kernel.CreatePseudoConsole(Coord(columns, rows),
                                               HANDLE(msvcrt.get_osfhandle(incoming)),
                                               HANDLE(msvcrt.get_osfhandle(outgoing)), 0, c.byref(console)))
            cleanup.callback(kernel.ClosePseudoConsole, console)
            process = launch(console, argv)
            cleanup.callback(_winapi.CloseHandle, process)

        def wait(ms):
            if _winapi.WaitForSingleObject(process, ms) == _winapi.WAIT_OBJECT_0:
                return _winapi.GetExitCodeProcess(process)
            return None

        def resize(width, height):
            hresult(kernel.ResizePseudoConsole(console, Coord(width, height)))

        try:
            yield reader, writer, wait, resize
        finally:
            if wait(0) is None:
                _winapi.TerminateProcess(process, 1)
                wait(2000)
