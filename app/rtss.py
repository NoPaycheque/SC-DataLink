"""Send text to the RivaTuner Statistics Server (RTSS) on-screen display.

RTSS (bundled with MSI Afterburner) already draws inside games - including exclusive fullscreen -
and lets other programs add a line through its documented shared memory ("RTSSSharedMemoryV2",
see RTSSSharedMemory.h in the RTSS SDK). This is how HWiNFO & co. show up in the RTSS overlay.
SC DataLink never touches the game itself; RTSS does the drawing.

Layout used (all DWORDs, little endian) at the start of the mapping:
  dwSignature ('RTSS'), dwVersion, dwAppEntrySize, dwAppArrOffset, dwAppArrSize,
  dwOSDEntrySize, dwOSDArrOffset, dwOSDArrSize, dwOSDFrame
OSD entry: char szOSD[256]; char szOSDOwner[256]; char szOSDEx[4096] (v2.7+)
Entry 0 belongs to RTSS itself; third parties claim a free entry by writing their owner name.
"""
from __future__ import annotations

import ctypes
try:
    import ctypes.wintypes as wt
except (ImportError, ValueError):  # not Windows
    wt = None
import struct

MAPPING = "RTSSSharedMemoryV2"
SIGNATURE = 0x52545353       # 'RTSS' as a little-endian DWORD
OWNER = b"SCDataLink"
FILE_MAP_ALL_ACCESS = 0xF001F
HEADER = struct.Struct("<9I")
OSD_OFF, OWNER_OFF, OSDEX_OFF = 0, 256, 512


class RtssOsd:
    def __init__(self):
        self.status = "off"
        self._k32 = ctypes.windll.kernel32
        self._k32.OpenFileMappingW.restype = wt.HANDLE
        self._k32.OpenFileMappingW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
        self._k32.MapViewOfFile.restype = ctypes.c_void_p
        self._k32.MapViewOfFile.argtypes = [wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.c_size_t]
        self._k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        self._k32.CloseHandle.argtypes = [wt.HANDLE]

    def _open(self):
        h = self._k32.OpenFileMappingW(FILE_MAP_ALL_ACCESS, False, MAPPING)
        if not h:
            return None, None
        base = self._k32.MapViewOfFile(h, FILE_MAP_ALL_ACCESS, 0, 0, 0)
        if not base:
            self._k32.CloseHandle(h)
            return None, None
        return h, base

    def _close(self, h, base):
        if base:
            self._k32.UnmapViewOfFile(base)
        if h:
            self._k32.CloseHandle(h)

    def _with_entry(self, fn, claim_ok: bool = True) -> bool:
        """Find (or, if claim_ok, claim) our OSD slot and call fn(base, entry_addr, version, entry_size)."""
        h, base = self._open()
        if not base:
            self.status = "RTSS not running"
            return False
        try:
            sig, ver, _ae, _ao, _as, entry_size, arr_off, arr_size, _frame = HEADER.unpack(ctypes.string_at(base, HEADER.size))
            if sig != SIGNATURE or ver < 0x00020000:
                self.status = "RTSS shared memory not recognised (old RTSS?)"
                return False
            # Sanity, not blind trust: a stale mapping or another build can hand out garbage sizes, and
            # iterating those would read millions of addresses outside the mapping (hang or crash).
            # Real values: entries are 512 B (older RTSS) to 4608 B (v2.7+), and the table holds far fewer
            # than these bounds.
            if not 0 < entry_size <= 65536 or not 0 < arr_size <= 4096:
                self.status = "RTSS shared memory has an unexpected layout"
                return False
            for claim in ((False, True) if claim_ok else (False,)):
                for i in range(1, arr_size):
                    entry = base + arr_off + i * entry_size
                    try:
                        owner = ctypes.string_at(entry + OWNER_OFF, 256).split(b"\0", 1)[0]
                    except OSError:
                        break                     # past the end of the mapping: no more entries to scan
                    if claim and not owner:
                        ctypes.memmove(entry + OWNER_OFF, OWNER + b"\0", len(OWNER) + 1)
                        owner = OWNER
                    if owner == OWNER:
                        fn(base, entry, ver, entry_size)
                        # bump dwOSDFrame (9th DWORD) so RTSS redraws
                        frame = ctypes.c_uint32.from_address(base + 32)
                        frame.value = (frame.value + 1) & 0xFFFFFFFF
                        self.status = "showing in RTSS"
                        return True
            self.status = "RTSS has no free overlay slot"
            return False
        finally:
            self._close(h, base)

    def update(self, text: str) -> bool:
        data = text.encode("ascii", "replace")

        def write(base, entry, ver, entry_size):
            if ver >= 0x00020007 and entry_size >= OSDEX_OFF + 4096:
                ctypes.memmove(entry + OSDEX_OFF, data[:4095] + b"\0", min(len(data), 4095) + 1)
            else:
                ctypes.memmove(entry + OSD_OFF, data[:255] + b"\0", min(len(data), 255) + 1)

        return self._with_entry(write)

    def release(self):
        """Give our slot back (empty it) so the RTSS overlay no longer shows our line."""
        def clear(base, entry, ver, entry_size):
            ctypes.memset(entry, 0, min(entry_size, OSDEX_OFF + 4096))

        self._with_entry(clear, claim_ok=False)
        self.status = "off"
