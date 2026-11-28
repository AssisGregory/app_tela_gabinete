# 02 — Spec do envio para a tela (Fase 2: Contrato e Regras)

Alvo: `../app-original/1ST PC Monitoring Setup/1ST PC Monitoring.exe` (classe `ComputereMonitor.frmMain`).

> **Método:** o MCP `rea` **não estava disponível** nesta sessão, e a instalação do `ilspycmd` foi bloqueada.
> Usei um leitor de IL próprio: carga *reflection-only* (`Assembly.ReflectionOnlyLoadFrom`, que não executa
> o código do alvo) + `MethodBody.GetILAsByteArray()` + `Module.ResolveMember`. Os nomes resolvidos de
> campos e métodos são exatos. O pseudocódigo abaixo foi reconstruído a partir do IL.

## 0. O que cada nome pedido é de fato

| Nome | Tipo real | Observação |
|---|---|---|
| `SendData(int NumCPUTemp, int Num2CPUZYL, int Num3NCZYL, int Num4CPUFre)` | método | **Não é chamado** pelo laço de envio (código legado) |
| `SendData2(int[] ValueArray)` | método | **É o que roda**, chamado por `Thread_Send` |
| `Thread_Send()` | método (thread) | Laço infinito de envio |
| `SendValue1..4` | campos `int` | Só **escritos** em `GetPCParam` (1=CPU temp °C, 2=GPU temp °C, 3=CPU uso %, 4=GPU uso %). **Nunca lidos** |
| `SendValueArray` | campo `int[20]` | Só alocado no construtor. **Nunca usado** |
| `AutoTimerMode` | campo `int` | **Nenhuma referência** no IL (morto). A rotação real fica em `TimerAdd()` |
| `ValueArray` | campo `int[20]` | Alocado com zeros. **Nenhum código escreve nele**, exceto `ValueArray[4]=99` em outro método (`TM1721_show2/3`, que não fazem parte do fluxo) |

**Consequência:** os dígitos que `SendData2` grava a partir de `ValueArray` saem sempre como `0`. O conteúdo
visível do LCD vem de `TM1721_show1` e `TM1721_show4`, que preenchem `lcd_buf`. Veja a seção 2.3.

## 1. Tamanho do report / buffer HID

- `SendData*` monta um `byte[64]` e chama `send_usb_data(buf, 64)`.
- `send_usb_data` copia para `myHidDevice.Outputs.DataBuf` (CyUSB `CyHidReport`):
  - `DataBuf[0] = Outputs.ID` (**report ID** do descritor HID do dispositivo, normalmente `0x00`)
  - `DataBuf[1..64] = buf[0..63]`
  - depois chama `myHidDevice.WriteOutput()`.
- **Output report = 1 byte de report ID + 64 bytes de payload = 65 bytes** na chamada `WriteFile`/`HidD_SetOutputReport`.
- Se ocorrer exceção, `myHidDevice = null` (passa a contar como desconectado). Se `myHidDevice == null`, nada é enviado.
- Não há `ReadInput` nesse caminho: o envio não espera ACK.

## 2. Estrutura do payload (64 bytes) — VID `0x5131` / PID `0x2007`

Os dígitos são enviados **um por byte** (valor 0–9). O valor `10` (`0x0A`) é **dígito apagado** (*blank*)
e `14` (`0x0E`) é **"E"** (erro).

### 2.1 Layout montado por `SendData2(v)` (idêntico a `SendData(a,b,c,d)` com `v=[a,b,c,d]`)

| Offset | Conteúdo |
|---|---|
| 0 | `sendi++` — contador de sequência (byte, faz wrap em 256) |
| 1 | `0x00` |
| 2 | `0x02` — tipo/comando (constante) |
| 3 | `0x00` |
| 4 | `0x00` |
| 5,6,7 | `v[0]` centena, dezena, unidade (temp. CPU) |
| 8 | `0x00` |
| 9,10,11 | `v[1]` centena, dezena, unidade |
| 12 | `0x00` |
| 13,14,15 | `v[2]` centena, dezena, unidade |
| 16,17,18,19 | `v[3]` milhar, centena, dezena, unidade (frequência) |
| 20–23 | `0x00` |
| 24–27 | `v[3]` milhar..unidade, com supressão de zeros à esquerda (24, depois 25, depois 26 → `10`) |
| 28 | `0x00` |
| 29–31 | `v[2]` centena..unidade (se [29]==0 e [30]==0 → [30]=`10`) |
| 32 | `0x00` |
| 33–35 | `v[1]` centena..unidade (se [33]==0 e [34]==0 → [34]=`10`) |
| 36 | `0x01` (vira `0x00` em caso de erro, veja abaixo) |
| 37–39 | `v[0]` centena..unidade (se [37]==0 → [37]=`10`) |
| 40–55 | (apenas `SendData2`) `lcd_buf[0..15]` de `TM1721_show4` |
| 56–63 | `0x00` |

**Erro/pisca da temperatura:** se `v[0] >= 1000`, então `error_shandeng++`. Quando o contador é par,
`[37]=[38]=14 ("E")` e `[39]=10`. Quando é ímpar, `[37..39]` recebem milhar/centena/dezena de `v[0]`.
Nos dois casos, `[36]=0`. A cada envio (200 ms) a tela alterna entre "EE" e o valor.

### 2.2 Sobrescrita pelo driver TM1721

Após a montagem acima, sempre:

1. `TM1721_show1(buf)` e depois `buf[24+i] = (byte)lcd_buf[i]` para `i=0..15`. **Os bytes 24–39 são substituídos**
   pelo mapa de segmentos gerado a partir dos dígitos (usa `tran_num` / `TM1721_CHAR`).
2. (só `SendData2`) `TM1721_show4(buf)` zera `lcd_buf` e o recalcula a partir de `ClsMain.CPUTempC`,
   `GPUTempC`, `NowShowMode`, `error_shandeng` e das tabelas `smg88_tab1` / `smg_tab3`. Depois,
   `buf[40+i] = (byte)lcd_buf[i]`.

> TM1721 é um driver de LCD de segmentos (Titan Micro). Portanto, os bytes 24–55 são **RAM de segmentos
> (2 × 16 bytes)**, não dígitos.

### 2.3 Resumo do que de fato vai para a tela

- `[0]` sequência, `[2]=0x02`, `[5..19]` = zeros (porque `ValueArray` nunca é preenchido), `[24..39]` = segmentos
  de `TM1721_show1` (sobre dígitos zerados ou apagados), `[40..55]` = segmentos de `TM1721_show4` (**dados reais**:
  temperatura de CPU/GPU ou uso, conforme `NowShowMode`).
- **Checksum: nenhum.** Não há soma, XOR ou CRC em nenhum dos métodos.
- Não há cabeçalho mágico além de `[2]=0x02`. O report ID é adicionado pela CyUSB em `DataBuf[0]`.

## 3. Temporização e modos de exibição

### 3.1 Threads (iniciadas em `frmMain_Load`)

| Thread | Período | Função |
|---|---|---|
| `Thread_GetPCParam` | `Sleep(100)` | `GetPCParam()`: lê sensores (CPUID SDK) e atualiza `ClsMain.CPUTempC/F`, `GPUTempC/F`, `CPUUtili`, `GPUUtili`, `SendValue1..4` e os labels da UI |
| `Thread_Send` | `Sleep(200)` + `DoEvents` | `ShowConnect()` + `SendData2(ValueArray)`; exceções são engolidas → **~5 reports/s** |
| `TimerAdd` | `Sleep(100)` | Calcula `ClsMain.NowShowMode` (rotação) |

### 3.2 `ShowMode`, `TempShowMode` e `NowShowMode`

Configuração persistida em `config.ini` `[system]` pelos combos `cmb_ShowMode` e `cmb_TempShowMode`
e por `nud_AutoChangeTime` (`AutoChangeModeTime`, em **segundos**, padrão no ini = 6).

- `TempShowMode`: `0` = °C, `1` = °F.
- `NowShowMode` (efetivo, consumido por `GetPCParam` e `TM1721_show4`):
  `0` = temperaturas em °C, `1` = temperaturas em °F, `2` = uso (%) de CPU/GPU.

Lógica de `TimerAdd()` (a cada 100 ms):

```
if ShowMode == 0:            NowShowMode = (TempShowMode == 0) ? 0 : 1      // fixo: temperatura
elif ShowMode == 1:          NowShowMode = 2                                 // fixo: uso %
else:                                                                         // ShowMode 2 = automático
    if TempShowMode == 0 and NowShowMode == 1: NowShowMode = 0               // corrige unidade
    if TempShowMode == 1 and NowShowMode == 0: NowShowMode = 1
    if |now - DT|.TotalSeconds > AutoChangeModeTime:
        DT = now
        NowShowMode = (NowShowMode >= 2) ? TempShowMode : 2                  // alterna temp <-> uso
```

## 4. Regras para a reimplementação

1. Abrir o HID `VID_5131&PID_2007` e enviar um output report de 65 bytes: `[reportId=0x00] + payload[64]`.
2. Payload: `[0]=seq++`, `[2]=0x02`, demais conforme a seção 2.1, sem checksum, a cada **200 ms**.
3. Para fidelidade visual, os bytes **24–55 (RAM de segmentos TM1721)** são obrigatórios. Eles dependem de
   `TM1721_show1`, `TM1721_show4`, `TM1721_CHAR`, `tran_num`, `smg88_tab1`, `smg_tab3` e das tabelas
   `kedu60duan` / `kedu60wei` (`int[60]` / `byte[60]` inicializadas a partir de dados estáticos no construtor).

## Pendências (fora do escopo desta inspeção)

- Descompilar `TM1721_show1`, `TM1721_show4`, `TM1721_CHAR`, `smg88_tab1`, `smg_tab3` e `tran_num` e extrair
  as tabelas `kedu60duan` e `kedu60wei`. Sem isso, não é possível gerar os bytes 24–55 corretamente.
- Confirmar o valor real de `Outputs.ID` no descritor do dispositivo (esperado `0x00`) e `OutputReportByteLength` (esperado 65).
- Validar com captura USB (USBPcap/Wireshark) um report real do app original.
