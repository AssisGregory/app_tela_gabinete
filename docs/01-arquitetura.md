# 01 — Arquitetura do app original (Fase 1: Descoberta)

Alvo: `../app-original/1ST PC Monitoring Setup/1ST PC Monitoring.exe` (build de 09/08/2024).

> Método: o MCP `rea` não estava disponível na sessão. Usei extração direcionada de strings
> (ASCII + UTF-16) do EXE/PDB/SYS, busca de constantes IL (`ldc.i4`) e listagem PnP dos
> dispositivos conectados. Nenhum código foi descompilado.

## 1. Tecnologia / linguagem

| Item | Evidência |
|---|---|
| **C# / .NET Framework 4.7.2**, WinForms, 32 bits (x86) | PE32 "Mono/.Net assembly"; `.exe.config` → `sku=".NETFramework,Version=v4.7.2"`; tipos `frmMain`, `CheckBox`, `ResumeLayout` |
| Namespace/projeto `ComputereMonitor` | PDB: `\1ST RT\ComputereMonitornew-LEDLCD\ComputereMonitor\` |
| Arquivos-fonte | `Program.cs`, `frmMain.cs` (UI + timers + envio), `ClsMain.cs`, `cpuidsdk.cs` (wrapper P/Invoke), `FunIni.cs` (INI) |
| Configuração | `config.ini` via `WritePrivateProfileString` (kernel32): `CPUSelectName`, `FANSSelectName`, `WatarSelectName`, `ShowMode`, `TempShowMode`, `AutoChangeModeTime`, `AutoStartEnable` |
| Flag relevante | `legacyCorruptedStateExceptionsPolicy=true` (captura crashes da DLL nativa) |
| Log | `LOG/<yyyyMMdd>/<yyyyMMdd>_HT.txt` (só timestamps + texto CJK corrompido) |

## 2. Leitura de sensores

**CPUID SDK** (o mesmo motor do HWMonitor/CPU-Z). Não usa WMI, LibreHardwareMonitor nem OpenHardwareMonitor.

- `cpuidsdk.dll` / `cpuidsdk64.dll` (nativas), chamadas via P/Invoke no wrapper `cpuidsdk.cs`.
- API: `CPUIDSDK_fp_CreateInstance`, `..._Init` com flags `CPUIDSDK_CONFIG_USE_*` (PROCESSOR, HWMONITORING, LPCIO, SMBUS, GRAPHICS, STORAGE, ACPI…), leitura por classe/sensor (`SENSOR_*`, por exemplo `SENSOR_VOLTAGE_CPU_VID`), `..._Close`, `..._DestroyInstance`.
- Acesso ao hardware em ring 0: `ComputereMonitor.sys` é na verdade o **WinRing0 1.2.0** renomeado (PDB `WinRing0.pdb`, device `\Device\WinRing0_1_2_0`, usa `MmMapIoSpace` e `HalGetBusDataByOffset`). Ele é carregado pelo SDK, não pelo C#.
- Sem `System.Management`, sem `Win32_*`, sem `PerformanceCounter` no EXE.
- A seleção de sensor é feita por nome (string), por exemplo `CPUSelectName=AMD Ryzen 7 Mobile 4800H_Package:65…`, `FANSSelectName=CPU:1070`.

## 3. Comunicação com a tela do gabinete

**USB HID** (vendor-defined), via **Cypress `CyUSB.dll`** (.NET, 2011). Não usa porta Serial/COM.

| Item | Evidência |
|---|---|
| Biblioteca | `CyUSB.dll`: `USBDeviceList`, `USBDevice`, `CyHidDevice`, `CyHidReport`, `CLASS_DEVICE_HID` |
| Dispositivo | **VID `0x5131`, PID `0x2007`**: par de constantes no IL; presente no PC como `HID\VID_5131&PID_2007` ("Dispositivo definido pelo fornecedor compatível com HID") |
| Hot-plug | `UsbDevices_DeviceAttached` / `UsbDevices_DeviceRemoved`, `USB_Init`, `Connect_Flag`, `ShowConnect` (ícones `UI_Connect.png` / `UI_DISConnect.png`) |
| Envio | `myHidDevice.Outputs` (`CyHidReport`) + `WriteOutput()`; métodos `SendData`, `SendData2`, `SendValue1..4`, `SendValueArray`, thread `Thread_Send`, `AutoTimerMode` |
| Leitura | `Inputs` + `ReadInput()` (provável ACK/estado) |

**Dados ou imagens?** Há indícios fortes de que o app envia **valores numéricos** (temperatura/uso/RPM),
não frames de imagem: o nome do projeto é "LEDLCD", existem `SendValue1..4`/`SendValueArray`, e
não aparece nenhuma rotina de conversão de pixels (RGB565, por exemplo). `Bitmap`/`LoadBGImage`/`BGImagePath`
parecem ser só o fundo da janela WinForms. *Hipótese a confirmar na Fase 2.*

## Pendências para a Fase 2 (`docs/02-spec.md`)
- Tamanho do output report e layout de bytes de `SendValue*`/`SendData*` (cabeçalho, report ID, checksum).
- Significado de `ShowMode` / `TempShowMode` e a rotação automática (`AutoChangeModeTime`).
- Período de envio e uso do `ReadInput`.
- Alternativa de sensores sem CPUID SDK (licença/redistribuição): avaliar LibreHardwareMonitor na reescrita.
