"""Janela tkinter + ícone na bandeja (pystray).

Fechar a janela só a esconde na bandeja; "Sair" no menu da bandeja encerra o app.
Os callbacks do pystray rodam em outra thread, então tudo passa por uma fila
consumida pela thread do tkinter.
"""

from __future__ import annotations

import logging
import queue
import tkinter as tk
from tkinter import ttk

import config

log = logging.getLogger(__name__)

MODE_LABELS = {
    "temperature": "Temperatura",
    "usage": "Uso (%)",
    "alternate": "Ambos (Alternando)",
}
UNIT_LABELS = {"C": "Celsius", "F": "Fahrenheit"}
NOW_MODE_TEXT = {0: "°C", 1: "°F", 2: "uso %"}


def _make_tray_image():
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 12, 60, 52), radius=8, fill=(30, 30, 30, 255), outline=(0, 200, 255, 255), width=3)
    for i, h in enumerate((10, 18, 26, 14)):
        x = 14 + i * 10
        d.rectangle((x, 44 - h, x + 6, 44), fill=(0, 200, 255, 255))
    return img


class App:
    def __init__(self, cfg: config.AppConfig, on_change, get_status, start_minimized: bool = False):
        self.cfg = cfg
        self.on_change = on_change
        self.get_status = get_status
        self._events: queue.Queue[str] = queue.Queue()
        self._tray = None

        self.root = tk.Tk()
        self.root.title("Tela do Gabinete")
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._build()
        self._start_tray()
        if start_minimized and self._tray is not None:
            self.root.withdraw()

    # ---------------------------------------------------------------- layout
    def _build(self):
        f = ttk.Frame(self.root, padding=12)
        f.grid(sticky="nsew")

        ttk.Label(f, text="Modo de exibição").grid(row=0, column=0, sticky="w", pady=4)
        self.mode_var = tk.StringVar(value=MODE_LABELS[self.cfg.display_mode])
        cb = ttk.Combobox(f, textvariable=self.mode_var, values=list(MODE_LABELS.values()),
                          state="readonly", width=20)
        cb.grid(row=0, column=1, sticky="ew", pady=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self._changed())

        ttk.Label(f, text="Unidade").grid(row=1, column=0, sticky="w", pady=4)
        self.unit_var = tk.StringVar(value=self.cfg.unit)
        uf = ttk.Frame(f)
        uf.grid(row=1, column=1, sticky="w")
        for code, label in UNIT_LABELS.items():
            ttk.Radiobutton(uf, text=label, value=code, variable=self.unit_var,
                            command=self._changed).pack(side="left", padx=(0, 8))

        ttk.Label(f, text="Alternar a cada (s)").grid(row=2, column=0, sticky="w", pady=4)
        self.interval_var = tk.StringVar(value=str(self.cfg.alternate_interval_s))
        self.interval_spin = ttk.Spinbox(f, from_=config.INTERVAL_MIN, to=config.INTERVAL_MAX,
                                         textvariable=self.interval_var, width=8, command=self._changed)
        self.interval_spin.grid(row=2, column=1, sticky="w", pady=4)
        self.interval_spin.bind("<Return>", lambda e: self._changed())
        self.interval_spin.bind("<FocusOut>", lambda e: self._changed())

        ttk.Separator(f).grid(row=3, column=0, columnspan=2, sticky="ew", pady=8)
        self.status_var = tk.StringVar(value="Iniciando…")
        ttk.Label(f, textvariable=self.status_var, justify="left").grid(row=4, column=0, columnspan=2, sticky="w")
        self._sync_interval_state()

    def _sync_interval_state(self):
        alt = self.cfg.display_mode == "alternate"
        self.interval_spin.configure(state="normal" if alt else "disabled")

    def _changed(self):
        mode = next(k for k, v in MODE_LABELS.items() if v == self.mode_var.get())
        try:
            interval = int(self.interval_var.get())
        except ValueError:
            interval = self.cfg.alternate_interval_s
        new = config.AppConfig(mode, self.unit_var.get(), interval).validated()
        self.interval_var.set(str(new.alternate_interval_s))
        if new != self.cfg:
            self.cfg = new
            self.on_change(new)
        self._sync_interval_state()

    # ---------------------------------------------------------------- status
    def _refresh_status(self):
        st = self.get_status()
        r = st.readings
        unit = self.cfg.unit

        def temp(c):
            if c is None:
                return "--"
            return f"{c:.0f} °C" if unit == "C" else f"{c * 9 / 5 + 32:.0f} °F"

        def pct(v):
            return "--" if v is None else f"{v:.0f} %"

        self.status_var.set(
            f"Tela: {'conectada' if st.connected else 'desconectada'}"
            f"   (mostrando {NOW_MODE_TEXT.get(st.now_show_mode, '?')})\n"
            f"CPU: {temp(r.cpu_temp_c)}  /  {pct(r.cpu_util)}\n"
            f"GPU: {temp(r.gpu_temp_c)}  /  {pct(r.gpu_util)}\n"
            f"Sensores: {r.source}"
        )
        self.root.after(500, self._refresh_status)

    # ---------------------------------------------------------------- bandeja
    def _start_tray(self):
        try:
            import pystray

            menu = pystray.Menu(
                pystray.MenuItem("Abrir", lambda: self._events.put("show"), default=True),
                pystray.MenuItem("Sair", lambda: self._events.put("quit")),
            )
            self._tray = pystray.Icon("tela_gabinete", _make_tray_image(), "Tela do Gabinete", menu)
            self._tray.run_detached()
        except Exception as exc:
            log.warning("bandeja indisponível (%s); fechar a janela encerra o app", exc)
            self._tray = None

    def _poll_events(self):
        try:
            while True:
                ev = self._events.get_nowait()
                if ev == "show":
                    self.root.deiconify()
                    self.root.lift()
                    self.root.focus_force()
                elif ev == "quit":
                    self._quit()
                    return
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def _on_close(self):
        if self._tray is not None:
            self.root.withdraw()
        else:
            self._quit()

    def _quit(self):
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
        self.root.destroy()

    def run(self):
        self.root.after(100, self._poll_events)
        self.root.after(200, self._refresh_status)
        self.root.mainloop()
