"""Envio do output report HID (report ID + 64 bytes) para a tela VID 0x5131 / PID 0x2007.

Usa o pacote `hidapi` (módulo `hid`). Reconecta sozinho: se o dispositivo sumir ou a
escrita falhar, fecha e tenta abrir de novo no próximo envio (no máximo 1x por segundo).
"""

from __future__ import annotations

import logging
import time

import hid  # pip install hidapi

log = logging.getLogger(__name__)

VID = 0x5131
PID = 0x2007
REPORT_ID = 0x00          # Outputs.ID esperado (02-spec.md, seção 1)
PAYLOAD_LEN = 64
RETRY_INTERVAL_S = 1.0


class HidSender:
    def __init__(self, vid: int = VID, pid: int = PID, report_id: int = REPORT_ID):
        self.vid, self.pid, self.report_id = vid, pid, report_id
        self._dev = None
        self._path: bytes | None = None
        self._bad_paths: set[bytes] = set()
        self._last_attempt = 0.0

    @property
    def connected(self) -> bool:
        return self._dev is not None

    def _open(self) -> None:
        self._last_attempt = time.monotonic()
        try:
            infos = hid.enumerate(self.vid, self.pid)
        except Exception as exc:
            log.warning("hid.enumerate falhou: %s", exc)
            return
        paths = [i["path"] for i in infos]
        if not paths:
            return
        # Se uma interface/coleção já falhou na escrita, tenta as outras primeiro
        ordered = [p for p in paths if p not in self._bad_paths] or paths
        if all(p in self._bad_paths for p in paths):
            self._bad_paths.clear()
        for path in ordered:
            dev = hid.device()
            try:
                dev.open_path(path)
            except Exception as exc:
                log.debug("não abriu %r: %s", path, exc)
                continue
            self._dev, self._path = dev, path
            log.info("tela conectada (%r)", path)
            return

    def _close(self, mark_bad: bool = False) -> None:
        if self._dev is not None:
            try:
                self._dev.close()
            except Exception:
                pass
        if mark_bad and self._path is not None:
            self._bad_paths.add(self._path)
        self._dev = self._path = None

    def send(self, payload: bytes) -> bool:
        """Envia [report_id] + payload (65 bytes). Retorna True se escreveu."""
        if len(payload) != PAYLOAD_LEN:
            raise ValueError(f"payload deve ter {PAYLOAD_LEN} bytes")
        if self._dev is None:
            if time.monotonic() - self._last_attempt < RETRY_INTERVAL_S:
                return False
            self._open()
            if self._dev is None:
                return False
        try:
            n = self._dev.write(bytes([self.report_id]) + payload)
        except Exception as exc:
            log.warning("escrita HID falhou: %s", exc)
            n = -1
        if n is None or n < 0:
            self._close(mark_bad=True)
            return False
        return True

    def close(self) -> None:
        self._close()
