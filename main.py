"""Monitor da tela do gabinete (reimplementação do "1ST PC Monitoring").

Uso:
  python main.py               # UI + bandeja + envio HID a cada 200 ms
  python main.py --minimized   # começa só na bandeja
  python main.py --dry-run     # não abre o HID; imprime os payloads em hex
  python main.py --selftest    # confere tm1721.py contra docs/03-tm1721.md
"""

from __future__ import annotations

import argparse
import ctypes
import logging
import threading
import time
from dataclasses import dataclass

import config
import tm1721
from sensors import Readings, SensorService

SEND_PERIOD_S = 0.2  # Thread_Send: Sleep(200)

log = logging.getLogger("main")


class ModeController:
    """Equivalente a TimerAdd(): calcula NowShowMode (0=°C, 1=°F, 2=uso)."""

    def __init__(self):
        self.now_show_mode = 0
        self._dt = time.monotonic()

    def update(self, cfg: config.AppConfig, now: float) -> int:
        show, temp = cfg.show_mode, cfg.temp_show_mode
        if show == 0:
            self.now_show_mode = 0 if temp == 0 else 1
        elif show == 1:
            self.now_show_mode = 2
        else:
            if temp == 0 and self.now_show_mode == 1:
                self.now_show_mode = 0
            if temp == 1 and self.now_show_mode == 0:
                self.now_show_mode = 1
            if now - self._dt > cfg.alternate_interval_s:
                self._dt = now
                self.now_show_mode = temp if self.now_show_mode >= 2 else 2
        return self.now_show_mode


def _to_int(v: float | None) -> int:
    return -1 if v is None else int(round(v))


def _to_f(c: float | None) -> int:
    return -1 if c is None else int(round(c * 9 / 5 + 32))


def build_inputs(r: Readings, now_show_mode: int, show_mode: int) -> tm1721.Show4Inputs:
    return tm1721.Show4Inputs(
        cpu_temp_c=_to_int(r.cpu_temp_c), cpu_temp_f=_to_f(r.cpu_temp_c), cpu_util=_to_int(r.cpu_util),
        gpu_temp_c=_to_int(r.gpu_temp_c), gpu_temp_f=_to_f(r.gpu_temp_c), gpu_util=_to_int(r.gpu_util),
        now_show_mode=now_show_mode, show_mode=show_mode,
    )


@dataclass(frozen=True)
class Status:
    connected: bool = False
    readings: Readings = Readings()
    now_show_mode: int = 0


class DisplayLoop:
    """Equivalente a Thread_Send: monta e envia um payload a cada 200 ms."""

    def __init__(self, sensors: SensorService, get_config, sender=None):
        self.sensors, self.get_config, self.sender = sensors, get_config, sender
        self.modes = ModeController()
        self.status = Status()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="send", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=2)
        if self.sender is not None:
            self.sender.close()

    def _run(self):
        seq = 0
        next_t = time.monotonic()
        while not self._stop.wait(max(0.0, next_t - time.monotonic())):
            now = time.monotonic()
            next_t = max(next_t + SEND_PERIOD_S, now)
            try:
                cfg = self.get_config()
                mode = self.modes.update(cfg, now)
                r = self.sensors.snapshot()
                payload = tm1721.build_payload(seq, build_inputs(r, mode, cfg.show_mode))
                seq = (seq + 1) & 0xFF
                if self.sender is None:
                    print(payload.hex(" ").upper())
                    ok = False
                else:
                    ok = self.sender.send(payload)
                self.status = Status(ok, r, mode)
            except Exception:
                log.exception("erro no laço de envio")  # nunca derruba a thread


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--minimized", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if args.selftest:
        tm1721.self_test()
        return
    if not is_admin():
        log.warning("sem privilégio de administrador: a temperatura da CPU pode não aparecer")

    cfg_holder = {"cfg": config.load()}
    sensors = SensorService()
    sensors.start()
    sender = None
    if not args.dry_run:
        from hid_sender import HidSender
        sender = HidSender()
    loop = DisplayLoop(sensors, lambda: cfg_holder["cfg"], sender)
    loop.start()

    def on_config_change(new_cfg: config.AppConfig):
        new_cfg = new_cfg.validated()
        cfg_holder["cfg"] = new_cfg
        try:
            config.save(new_cfg)
        except OSError as exc:
            log.error("não foi possível salvar config.json: %s", exc)

    try:
        from ui import App
        App(cfg_holder["cfg"], on_config_change, lambda: loop.status,
            start_minimized=args.minimized).run()
    finally:
        loop.stop()
        sensors.stop()


if __name__ == "__main__":
    main()
