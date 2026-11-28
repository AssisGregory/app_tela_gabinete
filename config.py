"""Persistência das preferências em config.json (só as 3 opções do usuário)."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, replace

log = logging.getLogger(__name__)

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

# Equivalem a ShowMode 0/1/2 do app original (02-spec.md, seção 3.2)
DISPLAY_MODES = ("temperature", "usage", "alternate")
UNITS = ("C", "F")
INTERVAL_MIN, INTERVAL_MAX = 1, 3600


@dataclass(frozen=True)
class AppConfig:
    display_mode: str = "temperature"
    unit: str = "C"
    alternate_interval_s: int = 6

    @property
    def show_mode(self) -> int:
        return DISPLAY_MODES.index(self.display_mode)

    @property
    def temp_show_mode(self) -> int:
        return UNITS.index(self.unit)

    def validated(self) -> "AppConfig":
        mode = self.display_mode if self.display_mode in DISPLAY_MODES else "temperature"
        unit = self.unit if self.unit in UNITS else "C"
        try:
            interval = int(self.alternate_interval_s)
        except (TypeError, ValueError):
            interval = 6
        interval = max(INTERVAL_MIN, min(INTERVAL_MAX, interval))
        return replace(self, display_mode=mode, unit=unit, alternate_interval_s=interval)


def load(path: str = CONFIG_PATH) -> AppConfig:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        known = {k: data[k] for k in AppConfig.__dataclass_fields__ if k in data}
        return AppConfig(**known).validated()
    except FileNotFoundError:
        return AppConfig()
    except Exception as exc:  # arquivo corrompido: usa padrão
        log.warning("config.json inválido (%s); usando padrões", exc)
        return AppConfig()


def save(cfg: AppConfig, path: str = CONFIG_PATH) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(asdict(cfg.validated()), f, indent=2)
    os.replace(tmp, path)
