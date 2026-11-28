"""Leitura de temperatura/uso de CPU e GPU via LibreHardwareMonitor.

Ordem de tentativa (a primeira que inicializar é usada):
  1. LibreHardwareMonitorLib.dll carregada via pythonnet (pasta ./lib). Precisa de admin
     para temperatura de CPU.
  2. WMI `root\\LibreHardwareMonitor` (exige o app LibreHardwareMonitor rodando).
  3. Só uso de CPU via psutil.

Qualquer sensor ausente vira None. Erros de leitura nunca derrubam a thread.
"""

from __future__ import annotations

import logging
import math
import os
import sys
import threading
from dataclasses import dataclass

log = logging.getLogger(__name__)

LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib")
LHM_DLL = "LibreHardwareMonitorLib.dll"

# Prioridade de nomes de sensores (comparação sem diferenciar maiúsculas)
CPU_TEMP_NAMES = ["Core (Tctl/Tdie)", "CPU Package", "Package", "Core (Tctl)", "Tctl/Tdie",
                  "Core (Tdie)", "Core Average", "Core Max"]
CPU_LOAD_NAMES = ["CPU Total"]
GPU_TEMP_NAMES = ["GPU Core", "GPU Hot Spot"]
GPU_LOAD_NAMES = ["GPU Core", "D3D 3D", "GPU"]
GPU_PRIORITY = ["GpuNvidia", "GpuAmd", "GpuIntel"]  # dedicada primeiro


@dataclass(frozen=True)
class Readings:
    cpu_temp_c: float | None = None
    cpu_util: float | None = None
    gpu_temp_c: float | None = None
    gpu_util: float | None = None
    source: str = "nenhuma"


# Cada backend devolve lista de (hardware_type, sensor_type, nome, valor)
SensorRow = tuple[str, str, str, float]


def _valid(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def _pick(rows: list[SensorRow], hw: str, stype: str, names: list[str]) -> float | None:
    cands = [(n, v) for h, t, n, v in rows if h == hw and t == stype]
    for want in names:
        for n, v in cands:
            if n.lower() == want.lower():
                return v
    if stype == "Temperature":
        cands = [(n, v) for n, v in cands if v > 0]
    return cands[0][1] if cands else None


def _readings_from_rows(rows: list[SensorRow], source: str) -> Readings:
    gpu_temp = gpu_load = None
    for hw in GPU_PRIORITY:
        if any(h == hw for h, *_ in rows):
            gpu_temp = _pick(rows, hw, "Temperature", GPU_TEMP_NAMES)
            gpu_load = _pick(rows, hw, "Load", GPU_LOAD_NAMES)
            break
    return Readings(
        cpu_temp_c=_pick(rows, "Cpu", "Temperature", CPU_TEMP_NAMES),
        cpu_util=_pick(rows, "Cpu", "Load", CPU_LOAD_NAMES),
        gpu_temp_c=gpu_temp,
        gpu_util=gpu_load,
        source=source,
    )


class LhmLibBackend:
    name = "LibreHardwareMonitorLib"

    def __init__(self, lib_dir: str = LIB_DIR):
        dll = os.path.join(lib_dir, LHM_DLL)
        if not os.path.isfile(dll):
            raise FileNotFoundError(dll)
        import clr  # pythonnet

        if lib_dir not in sys.path:
            sys.path.append(lib_dir)  # resolve dependências (HidSharp.dll etc.)
        clr.AddReference(dll)
        from LibreHardwareMonitor.Hardware import Computer  # type: ignore

        self._computer = Computer()
        self._computer.IsCpuEnabled = True
        self._computer.IsGpuEnabled = True
        self._computer.Open()

    def read_rows(self) -> list[SensorRow]:
        rows: list[SensorRow] = []

        def visit(hw, hw_type: str):
            hw.Update()
            for s in hw.Sensors:
                v = _valid(s.Value)
                if v is not None:
                    rows.append((hw_type, str(s.SensorType), str(s.Name), v))
            for sub in hw.SubHardware:
                visit(sub, hw_type)

        for hw in self._computer.Hardware:
            try:
                visit(hw, str(hw.HardwareType))
            except Exception as exc:
                log.debug("falha ao ler %s: %s", hw.Name, exc)
        return rows

    def close(self):
        try:
            self._computer.Close()
        except Exception:
            pass


class LhmWmiBackend:
    name = "WMI LibreHardwareMonitor"
    NAMESPACE = r"root\LibreHardwareMonitor"

    def __init__(self):
        import clr  # pythonnet

        clr.AddReference("System.Management")
        from System.Management import ManagementObjectSearcher  # type: ignore

        self._searcher = ManagementObjectSearcher
        if not self._hardware_types():
            raise RuntimeError("namespace WMI vazio (LibreHardwareMonitor não está rodando?)")

    def _query(self, wql: str):
        with self._searcher(self.NAMESPACE, wql) as s:
            return list(s.Get())

    def _hardware_types(self) -> dict[str, str]:
        return {str(m["Identifier"]): str(m["HardwareType"])
                for m in self._query("SELECT Identifier, HardwareType FROM Hardware")}

    def read_rows(self) -> list[SensorRow]:
        types = self._hardware_types()
        rows: list[SensorRow] = []
        for m in self._query("SELECT Name, SensorType, Value, Parent FROM Sensor"):
            v = _valid(m["Value"])
            parent = str(m["Parent"])
            hw_type = types.get(parent)
            if hw_type is None:  # subhardware: herda do pai mais próximo
                hw_type = next((t for ident, t in types.items() if parent.startswith(ident)), "")
            if v is not None:
                rows.append((hw_type, str(m["SensorType"]), str(m["Name"]), v))
        return rows

    def close(self):
        pass


class SensorService:
    """Thread que atualiza um snapshot de leituras a cada `period_s`."""

    def __init__(self, period_s: float = 1.0):
        self.period_s = period_s
        self._lock = threading.Lock()
        self._readings = Readings()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="sensors", daemon=True)
        self._backend = None
        self._psutil = None

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=3)

    def snapshot(self) -> Readings:
        with self._lock:
            return self._readings

    def _init_backend(self):
        for cls in (LhmLibBackend, LhmWmiBackend):
            try:
                self._backend = cls()
                log.info("sensores: usando %s", cls.name)
                return
            except Exception as exc:
                log.warning("sensores: %s indisponível (%s)", cls.name, exc)
        log.warning("sensores: sem LibreHardwareMonitor; só uso de CPU (psutil)")

    def _init_psutil(self):
        try:
            import psutil

            psutil.cpu_percent(interval=None)  # primeira chamada só inicializa
            self._psutil = psutil
        except Exception as exc:
            log.warning("psutil indisponível (%s)", exc)

    def _read_once(self) -> Readings:
        r = Readings()
        if self._backend is not None:
            try:
                r = _readings_from_rows(self._backend.read_rows(), self._backend.name)
            except Exception as exc:
                log.warning("sensores: erro de leitura (%s)", exc)
        if r.cpu_util is None and self._psutil is not None:
            try:
                r = Readings(r.cpu_temp_c, self._psutil.cpu_percent(interval=None),
                             r.gpu_temp_c, r.gpu_util,
                             r.source if self._backend else "psutil")
            except Exception:
                pass
        return r

    def _run(self):
        self._init_backend()
        self._init_psutil()
        try:
            while not self._stop.is_set():
                r = self._read_once()
                with self._lock:
                    self._readings = r
                self._stop.wait(self.period_s)
        finally:
            if self._backend is not None:
                self._backend.close()
