# Tela do Gabinete (reimplementação em Python)

Envia o frame HID de 65 bytes (report ID `0x00` + 64 bytes) para a tela USB `VID 0x5131 / PID 0x2007`
a cada 200 ms, conforme `docs/02-spec.md` e `docs/03-tm1721.md`.

| Arquivo | Papel |
|---|---|
| `main.py` | Ponto de entrada; laço de envio (200 ms) e alternância de modo (`NowShowMode`) |
| `tm1721.py` | Payload e RAM de segmentos TM1721 (tabelas de dígitos, ícones e barras, para ajuste fino) |
| `sensors.py` | Temperatura e uso de CPU/GPU via LibreHardwareMonitor (DLL → WMI → psutil) |
| `hid_sender.py` | Abre o HID, envia e reconecta sozinho |
| `ui.py` | Janela tkinter + ícone na bandeja (pystray) |
| `config.py` | Lê e grava o `config.json` |

## Instalação

1. Instale o **Python 3.11 ou 3.12 (64 bits)** de python.org, marcando *Add python.exe to PATH*.
2. Na pasta do projeto, instale as dependências:
   ```
   py -m pip install -r requirements.txt
   ```
3. Baixe a release **net472** do LibreHardwareMonitor
   (<https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases>) e extraia **todos** os `.dll`
   (`LibreHardwareMonitorLib.dll`, `HidSharp.dll` etc.) em `lib\` dentro do projeto.
   Se a pasta não existir, o app tenta o WMI do LibreHardwareMonitor (com o app LHM aberto) e,
   em último caso, mostra só o uso de CPU (psutil).
4. Feche o "1ST PC Monitoring" original para que os dois apps não disputem a tela.

## Execução

Abra um terminal **como administrador**, porque o driver do LHM precisa disso para ler a temperatura da CPU:

```
py main.py               # janela + bandeja
py main.py --minimized   # inicia só na bandeja
py main.py --dry-run     # não usa o HID; imprime os payloads em hex
py main.py --selftest    # confere tm1721.py contra os frames da seção 6 de docs/03-tm1721.md
```

Fechar a janela só a esconde na bandeja. Para encerrar o app, use **Sair** no menu da bandeja.
As preferências ficam em `config.json`: `display_mode` (`temperature` | `usage` | `alternate`),
`unit` (`C` | `F`) e `alternate_interval_s`.
