"""Blokada międzyprocesowa dla wielosesyjnego trenowania głosu."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

LOCK_PARENT_PID_ENV = "PIPER_MAT_LOCK_PARENT_PID"
LOCK_PARENT_DIR_ENV = "PIPER_MAT_LOCK_PARENT_DIR"


def locked_subprocess_environment(state_dir: Path) -> dict[str, str]:
    """Przekaż podprocesowi identyfikator właściciela aktywnej blokady."""
    environment = dict(os.environ)
    environment[LOCK_PARENT_PID_ENV] = str(os.getpid())
    environment[LOCK_PARENT_DIR_ENV] = str(state_dir.resolve())
    return environment


def _windows_process_parents() -> dict[int, tuple[int, str]]:
    """Pobierz identyfikatory rodziców i nazwy plików wykonywalnych."""
    import ctypes
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel32.CreateToolhelp32Snapshot
    snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    snapshot.restype = wintypes.HANDLE
    first = kernel32.Process32FirstW
    following = kernel32.Process32NextW
    for function in (first, following):
        function.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
        function.restype = wintypes.BOOL
    close = kernel32.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL

    handle = snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if handle in (None, ctypes.c_void_p(-1).value):
        return {}

    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        processes = {}
        success = first(handle, ctypes.byref(entry))
        while success:
            processes[entry.th32ProcessID] = (
                entry.th32ParentProcessID,
                entry.szExeFile,
            )
            success = following(handle, ctypes.byref(entry))
        return processes
    finally:
        close(handle)


def _is_delegating_parent(parent_pid: str | None) -> bool:
    """Uznaj rodzica lub pojedynczy proces pośredniczący Windows venv."""
    immediate_parent = os.getppid()
    if parent_pid == str(immediate_parent):
        return True

    if (
        not parent_pid
        or os.name != "nt"
        or sys.prefix == sys.base_prefix
        or not parent_pid.isascii()
        or not parent_pid.isdecimal()
        or len(parent_pid) > 10
    ):
        return False

    # Windows venv uruchamia interpreter bazowy przez proces python.exe.
    # Akceptuj wyłącznie jeden taki proces pośredniczący, nie dowolnego przodka.
    processes = _windows_process_parents()
    launcher = processes.get(immediate_parent)
    owner_pid = int(parent_pid)
    return (
        launcher is not None
        and launcher[0] == owner_pid
        and launcher[1].casefold() == Path(sys.executable).name.casefold()
        and owner_pid in processes
    )


def delegated_lock_directory() -> Path | None:
    """Rozpoznaj podproces uruchomiony przez właściciela blokady."""
    parent_pid = os.environ.get(LOCK_PARENT_PID_ENV)
    parent_dir = os.environ.get(LOCK_PARENT_DIR_ENV)
    if not parent_dir or not _is_delegating_parent(parent_pid):
        return None

    state_dir = Path(parent_dir)
    if not (state_dir / ".train_sessions.lock").is_file():
        return None
    try:
        with _file_lock(state_dir, ".train_sessions.lock"):
            pass
    except RuntimeError as exc:
        if "Nie można uzyskać blokady treningu" not in str(exc):
            raise
        return state_dir
    return None


@contextmanager
def _file_lock(state_dir: Path, name: str) -> Iterator[None]:
    """Zajmij pojedynczą, nieusuwaną blokadę systemową."""
    state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = state_dir / name
    with lock_path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            # Windows blokuje także odczyt zajętego zakresu przez inny proces.
            # msvcrt.locking pozwala blokować bajt poza końcem pustego pliku,
            # więc nie trzeba go odczytywać ani inicjalizować.
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError(
                    f"Nie można uzyskać blokady treningu: {lock_path}. "
                    "Sprawdź, czy nie działa już inna sesja."
                ) from exc
        else:
            import fcntl

            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError(
                    f"Nie można uzyskać blokady treningu: {lock_path}. "
                    "Sprawdź, czy nie działa już inna sesja."
                ) from exc

        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def training_worker_lock(state_dir: Path) -> Iterator[None]:
    """Chroń aktywny proces uczenia także po utracie procesu nadrzędnego."""
    with _file_lock(state_dir, ".train_worker.lock"):
        yield


@contextmanager
def training_session_lock(state_dir: Path) -> Iterator[None]:
    """Wyklucz sesje i sprawdź, czy nie pozostał osierocony trener."""
    with _file_lock(state_dir, ".train_sessions.lock"):
        # Sprawdzaj osierocony proces przed uruchomieniem nowej sesji.
        with training_worker_lock(state_dir):
            pass
        yield
