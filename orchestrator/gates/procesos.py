"""Contener un script y todo lo que lanza (npm, node, docker) para que nada le sobreviva.

Matar solo a bash deja vivos a sus descendientes. En Linux y macOS basta con matar el grupo de
procesos (el script arranca en una sesión propia). En Windows no: Git Bash pierde el vínculo
padre-hijo entre procesos, así que `taskkill /T` no los alcanza; se meten en un Job Object, que
los hijos heredan.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager

log = logging.getLogger(__name__)


class SinContencion(OSError):
    """No se pudo asegurar que lo que lance el script se pueda detener."""


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _PERMISOS = 0x0100 | 0x0001  # PROCESS_SET_QUOTA | PROCESS_TERMINATE

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    def _agrupar(proceso: subprocess.Popen) -> int:
        grupo = _kernel32.CreateJobObjectW(None, None)
        manejador = _kernel32.OpenProcess(_PERMISOS, False, proceso.pid)
        agrupado = grupo and manejador and _kernel32.AssignProcessToJobObject(grupo, manejador)
        error = ctypes.get_last_error()
        if manejador:
            _kernel32.CloseHandle(manejador)
        if agrupado:
            return grupo
        if grupo:
            _kernel32.CloseHandle(grupo)
        log.error("No se pudo agrupar el script: error %s", error)
        raise SinContencion

    def _terminar(proceso: subprocess.Popen, grupo: int) -> None:
        if not _kernel32.TerminateJobObject(grupo, 1):
            log.error("No se pudo detener el grupo: error %s", ctypes.get_last_error())
        proceso.kill()
        _kernel32.CloseHandle(grupo)

else:

    def _agrupar(proceso: subprocess.Popen) -> int:
        return proceso.pid  # start_new_session=True: su pid es el del grupo

    def _terminar(proceso: subprocess.Popen, grupo: int) -> None:
        try:
            os.killpg(grupo, signal.SIGKILL)
        except ProcessLookupError:
            pass  # no quedaba nadie
        except OSError:
            log.exception("No se pudo detener el grupo del script")
        proceso.kill()


@contextmanager
def contener(proceso: subprocess.Popen) -> Iterator[None]:
    """Al salir del bloque, por lo que sea, mata lo que quede del proceso y sus descendientes.

    Hay que entrar nada más crear el proceso: lo que lance antes de agruparlo se escaparía.
    Lanza `SinContencion`, con el proceso ya detenido, si no puede agruparlo.
    """
    try:
        grupo = _agrupar(proceso)
    except SinContencion:
        proceso.kill()
        raise
    try:
        yield
    finally:
        _terminar(proceso, grupo)
