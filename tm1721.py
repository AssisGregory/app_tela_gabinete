"""Protocolo da tela do gabinete: payload HID de 64 bytes + RAM de segmentos TM1721.

Fonte: docs/02-spec.md (layout do payload) e docs/03-tm1721.md (segmentos).
Todas as tabelas que dependem do hardware real (posição de segmentos, bits de
ícones, barras) ficam no topo deste arquivo para ajuste fino.

Auto-teste (frames da seção 6 de 03-tm1721.md):  python tm1721.py
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Cabeçalho do payload (02-spec.md, seção 2.1)
# ---------------------------------------------------------------------------
PAYLOAD_LEN = 64
CMD_OFFSET = 2
CMD_VALUE = 0x02          # tipo/comando constante
SHOW1_OFFSET = 24         # buf[24..39] <- TM1721_show1
SHOW4_OFFSET = 40         # buf[40..55] <- TM1721_show4
LCD_BUF_LEN = 16

# ---------------------------------------------------------------------------
# TM1721_CHAR / tran_num (usados apenas por show1)
# ---------------------------------------------------------------------------
TM1721_CHAR = {
    0: 0x5F, 1: 0x50, 2: 0x3D, 3: 0x79, 4: 0x72, 5: 0x6B, 6: 0x6F, 7: 0x51,
    8: 0x7F, 9: 0x7B, 10: 0x80, 11: 0x00, 12: 0x00, 13: 0x00, 14: 0x2F,
}
BLANK = 10  # dígito apagado

# Ícones fixos aplicados por fuhao_in_buf() no bloco show1: (índice, bits)
SHOW1_FIXED_ICONS = [(0, 0x08), (1, 0x08), (3, 0x08), (4, 0x08), (6, 0x8D), (8, 0x80), (10, 0x80)]

# Resultado conhecido de show1 sobre a entrada zerada (ValueArray nunca é preenchido).
SHOW1_CONSTANT = bytes.fromhex("FD 08 08 08 FD 08 DD 0F D0 DF 8F 00 00 00 00 00")

# ---------------------------------------------------------------------------
# Dígitos de 7 segmentos do bloco show4 (03-tm1721.md, seção 5)
# ---------------------------------------------------------------------------
SEGMENTS = "abcdefg"
DIGIT_SEGMENTS = {
    0: "abcdef", 1: "bc", 2: "abdeg", 3: "abcdg", 4: "bcfg",
    5: "acdfg", 6: "acdefg", 7: "abc", 8: "abcdefg", 9: "abcdfg",
}

# Posição -> (bit, índices de lcd_buf para os segmentos a,b,c,d,e,f,g)
DIGIT_POSITIONS = {
    "cpu_100": (0x01, (0, 2, 12, 10, 8, 4, 6)),    # smgl3
    "cpu_10":  (0x02, (12, 4, 2, 6, 0, 10, 8)),    # smgl2
    "cpu_1":   (0x04, (2, 10, 4, 12, 8, 0, 6)),    # smgl1
    "gpu_100": (0x08, (10, 0, 6, 8, 4, 12, 2)),    # smgr3
    "gpu_10":  (0x10, (4, 2, 12, 8, 10, 0, 6)),    # smgr2
    "gpu_1":   (0x20, (8, 10, 2, 4, 0, 12, 6)),    # smgr1
}

# Ícones por painel e NowShowMode (0=°C, 1=°F, 2=uso %): lista de (índice, bits).
# Nomes deduzidos pelo modo em que acendem -- confirmar visualmente no hardware.
ICONS = {
    "cpu": {
        0: [(1, 0x04), (5, 0x02)],                          # CPU + °C
        1: [(1, 0x04), (3, 0x02)],                          # CPU + °F
        2: [(1, 0x04), (5, 0x04), (3, 0x04), (1, 0x02)],    # uso %
    },
    "gpu": {
        0: [(11, 0x04), (7, 0x02)],
        1: [(11, 0x04), (9, 0x02)],
        2: [(11, 0x04), (9, 0x04), (7, 0x04), (11, 0x02)],
    },
}

# Barras de 10 níveis (cumulativos): nível k acende o k-ésimo par (índice, bits).
BARS = {
    "cpu": [(6, 0x40), (8, 0x40), (10, 0x40), (12, 0x40), (1, 0x01),
            (5, 0x01), (3, 0x01), (2, 0x40), (4, 0x40), (0, 0x40)],
    "gpu": [(9, 0x01), (11, 0x01), (0, 0x80), (2, 0x80), (4, 0x80),
            (7, 0x01), (12, 0x80), (10, 0x80), (8, 0x80), (6, 0x80)],
}

VALUE_MAX = 999


# ---------------------------------------------------------------------------
# show1 (bloco legado/constante, bytes 24..39)
# ---------------------------------------------------------------------------
def _ch(c: int) -> int:
    return TM1721_CHAR.get(c, 0x00)


def _tn(c: int) -> int:
    v = _ch(c)
    return ((v >> 4) & 0x0F) | ((v << 4) & 0xF0)


def legacy_digit_block() -> list[int]:
    """Entrada que SendData2 grava em buf[24..39] com ValueArray zerado."""
    b = [0] * 16  # índice i corresponde a buf[24+i]
    b[0] = b[1] = b[2] = BLANK          # 24..26: supressão de zeros do milhar..dezena
    b[6] = BLANK                        # 30: [29]==0 e [30]==0
    b[10] = BLANK                       # 34: [33]==0 e [34]==0
    b[12] = 0x01                        # 36
    b[13] = BLANK                       # 37: [37]==0
    return b


def show1(digits: list[int]) -> bytes:
    """TM1721_show1: digits = buf[24..39] (16 valores). Retorna 16 bytes."""
    d = lambda off: digits[off - 24]  # noqa: E731
    L = [0] * LCD_BUF_LEN
    L[0], L[1], L[2], L[3] = _tn(d(27)), _tn(d(26)), _tn(d(25)), _tn(d(24))
    L[4], L[5] = _tn(d(31)), _tn(d(30))
    if d(29) != 0:
        L[6] = 0x02
    L[6] |= _ch(d(35)) & 0xF0
    L[7] |= _ch(d(35)) & 0x0F
    L[7] |= (_tn(d(34)) << 4) & 0xF0
    L[8] |= (_tn(d(34)) >> 4) & 0x0F
    if d(33) != 0:
        L[7] |= 0x80
    else:
        L[7] &= ~0x80
    L[8] |= _ch(d(39)) & 0xF0
    L[9] |= _ch(d(39)) & 0x0F
    L[9] |= _ch(d(38)) & 0xF0
    L[10] |= _ch(d(38)) & 0x0F
    L[10] |= _ch(d(37)) & 0xF0
    L[11] |= _ch(d(37)) & 0x0F
    if d(36) != 0:
        L[9] |= 0x80
    for idx, bits in SHOW1_FIXED_ICONS:
        L[idx] |= bits
    return bytes(v & 0xFF for v in L)


# ---------------------------------------------------------------------------
# show4 (conteúdo real, bytes 40..55)
# ---------------------------------------------------------------------------
@dataclass
class Show4Inputs:
    """Valores inteiros como em ClsMain. Use -1 para sensor ausente (não acende nada)."""
    cpu_temp_c: int = -1
    cpu_temp_f: int = -1
    cpu_util: int = -1
    gpu_temp_c: int = -1
    gpu_temp_f: int = -1
    gpu_util: int = -1
    now_show_mode: int = 0   # 0=°C, 1=°F, 2=uso %
    show_mode: int = 0       # 0=temperatura, 1=uso, 2=alternando


def _draw_digit(L: list[int], position: str, digit: int) -> None:
    if not 0 <= digit <= 9:
        return
    bit, idxs = DIGIT_POSITIONS[position]
    for seg in DIGIT_SEGMENTS[digit]:
        L[idxs[SEGMENTS.index(seg)]] |= bit


def _draw_panel(L: list[int], panel: str, inp: Show4Inputs) -> None:
    mode = inp.now_show_mode
    temp_c = getattr(inp, f"{panel}_temp_c")
    if mode == 0:
        v = temp_c
    elif mode == 1:
        v = getattr(inp, f"{panel}_temp_f")
    else:
        v = getattr(inp, f"{panel}_util")
    for idx, bits in ICONS[panel].get(mode, ICONS[panel][2]):
        L[idx] |= bits

    if v > VALUE_MAX:
        v = VALUE_MAX
    # sem zero à esquerda; negativos não acendem nada
    if v >= 100:
        _draw_digit(L, f"{panel}_100", v // 100 % 10)
    if v >= 10:
        _draw_digit(L, f"{panel}_10", v // 10 % 10)
    if v >= 0:
        _draw_digit(L, f"{panel}_1", v % 10)

    # barra: temperatura °C, exceto no modo uso (que usa o próprio %)
    if inp.show_mode == 0:
        v = temp_c
    if mode != 2:
        v = temp_c
    n = math.ceil(v / 10.0)
    for k, (idx, bits) in enumerate(BARS[panel], start=1):
        if n >= k:
            L[idx] |= bits


def show4(inp: Show4Inputs) -> bytes:
    L = [0] * LCD_BUF_LEN
    _draw_panel(L, "cpu", inp)
    _draw_panel(L, "gpu", inp)
    return bytes(v & 0xFF for v in L)


# ---------------------------------------------------------------------------
# Payload completo
# ---------------------------------------------------------------------------
def build_payload(seq: int, inp: Show4Inputs) -> bytes:
    """Monta os 64 bytes (sem report ID)."""
    buf = bytearray(PAYLOAD_LEN)
    buf[0] = seq & 0xFF
    buf[CMD_OFFSET] = CMD_VALUE
    buf[SHOW1_OFFSET:SHOW1_OFFSET + LCD_BUF_LEN] = show1(legacy_digit_block())
    buf[SHOW4_OFFSET:SHOW4_OFFSET + LCD_BUF_LEN] = show4(inp)
    return bytes(buf)


# ---------------------------------------------------------------------------
# Auto-teste contra docs/03-tm1721.md, seção 6
# ---------------------------------------------------------------------------
def self_test() -> None:
    assert show1(legacy_digit_block()) == SHOW1_CONSTANT, show1(legacy_digit_block()).hex(" ")
    base = dict(cpu_temp_c=45, cpu_temp_f=113, cpu_util=12,
                gpu_temp_c=52, gpu_temp_f=125, gpu_util=30, show_mode=2)
    expected = {
        0: "B4 05 86 00 B6 02 74 03 72 01 62 05 54 00 00 00",
        1: "88 05 B7 02 B6 00 7C 01 70 03 54 05 65 00 00 00",
        2: "A0 06 36 04 32 04 54 04 74 05 24 07 34 00 00 00",
    }
    for mode, hexstr in expected.items():
        got = show4(Show4Inputs(now_show_mode=mode, **base))
        assert got == bytes.fromhex(hexstr), f"modo {mode}: {got.hex(' ').upper()}"
    p = build_payload(0, Show4Inputs(now_show_mode=0, **base))
    assert len(p) == PAYLOAD_LEN and p[2] == 0x02 and p[56:] == bytes(8)
    print("tm1721: auto-teste OK (seção 6 de docs/03-tm1721.md)")


if __name__ == "__main__":
    self_test()
