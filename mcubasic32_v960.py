#!/usr/bin/env python3
"""
MCUBASIC32 v9.60 — PID Live-Tuning Integrity (MONOLITHIC)
v9.60 CLOSES THE v9.59 AUDIT GAPS. LANGUAGE SURFACE UNCHANGED FROM v9.59.
P1.  NPidSP / NPidGains were missing from Codegen._scan. A program using
     only PIDSP or PIDGAINS emitted no PID state, no runtime and no
     declarations, so it failed to link.
P2.  The PID statement group now scans its argument expressions, so an
     inline ReadAd12 inside PIDPV / PIDSP / PIDSETUP / PIDGAINS /
     PIDMANOUT / PIDAUTOTUNE configures the ADC instead of emitting an
     undefined call.
P3.  PIDSP and PIDGAINS are documented in the language reference and --help.
v9.59 ADDED: PIDSP / PIDGAINS (live setpoint and gains, integral preserved),
sequential default pin assignment in the Snippet dialog, a PID snippet with
five analog inputs and a PWM actuator, and a reworked theme list.
v9.58 WAS A VERIFICATION RELEASE. It closed every defect found by static
audit of v9.47 through v9.53:
  V1.  F4 input pull configuration emitted invalid C — a dropped opening
       parenthesis produced "q|=1UL<<0);" instead of "q|=(1UL<<0);".
       Every F4 program with DIR ... IN failed to compile.
  V2a. ADC filter state globals were emitted before the sim early-return,
       duplicating the copies already present in SIM_HAL.
  V2b. The sim runtime path emitted adc_filter_ema / adc_filter_sma a second
       time, producing duplicate definitions at link time.
  V3.  Tests t178-t180 and t183 asserted GPIO_AF_F4 call strings that the
       code generator never emits for input pins.
  V4a. PID_Compute referenced at_compute() unconditionally while
       rt_pid_autotune() was emitted only when PIDAUTOTUNE was used, so every
       PID program without autotune failed to link.
  V4b. at_compute() had no forward declaration, so PID programs WITH autotune
       hit "static declaration follows non-static declaration".
  V5.  DIR pin IN plus ON INTERRUPT on the same pin was reported as a pin
       conflict, which made the shipped DEMO fail on first translate.
  V6a. The simulation HAL had no stubs for Watchdog, RTC or PWM commands.
  V6b. The simulation path had no mapping for IRQ_EnableAll / IRQ_DisableAll /
       IRQ_Reg_<src>, so F7 on the DEMO failed to link.
CARRIED FORWARD — LANGUAGE SURFACE (unchanged from v9.53):
  I1.  ReadAd12(channel, lo, hi, EMA|SMA|NONE [, param])
       EMA alpha 0.01..1.0 (default 0.1); SMA window 2..32 (default 8).
       Negative and signed-decimal range bounds supported.
  I2.  DIR pin IN [PULL_UP|PULL_DOWN|NONE]; bare IN means PULL_UP.
  H.   PIDAUTOTUNE / PIDTUNED / PIDTUNEKP / PIDTUNEKI / PIDTUNEKD
       Ziegler-Nichols relay-feedback autotune.
  G.   RTC system variables _hour _minute _second _day _month _year _dayofweek;
       RTC_SET_DATE; F4 calendar registers; F103 date-from-counter.
  F.   SPICS, I2CSEL, MODBUSRTUERROR, MODBUSRTUBLOCK, EPFLUSH, CLOCK_TRIM,
       F4 RTC shadow sync, optional LSE, keypad 20 ms debounce.
  E.   Float FOR dispatch, __ prefix reserved, -u _printf_float,
       SUPPORTED_MHZ validation, DWT delay on F103, SELECT CASE fallback,
       CLI chip-override revalidation, --verify.
  A/D. All fifteen A-fixes and ten D-fixes from v9.42 through v9.46.
LANGUAGE IDENTITY:
  The language is MCUBASIC32. Pin naming is STM32 style PA0..PC15.
  EEPROM access is EPWrite / EPRead / EPFlush.
  Stepper motion is STEPCW / STEPCCW / STEPHOLD / STEPMODE.
  SPI chip-select is SPICS. I2C bus selection is I2CSEL.
  Modbus status is MODBUSRTUERROR / MODBUSRTUBLOCK.
  Clock calibration is CLOCK_TRIM.
  ADC filtering is ReadAd12(channel, lo, hi, EMA|SMA|NONE [, param]).
  GPIO pull is DIR pin IN [PULL_UP|PULL_DOWN|NONE].
DEFERRED (roadmap, not discarded):
  DSP, DMA, RTOS, CAN, EtherCAT, Ethernet, USB, MODBUSTCP, TONE, ONEWIRE,
  SD Card, GD32, STM32L0/L1/WB/WL, GLCD designer, LCD designer, font editor,
  pin wizard, process-plant simulation, memory-bit syntax, TIM1 complementary
  outputs, EEPROM wear levelling, multi-USART ModbusRTU, automatic SPI CS
  framing, per-transfer I2C instance argument.
Targets: STM32F103C8, STM32F401RE, STM32F411RE, STM32F411CE
Author:  Samukelo Shezi
License: Free — for uplifting Yeshua ha Mashiach
"""
from __future__ import annotations
import sys, os, re, math, json, shutil, tempfile, subprocess, textwrap
from dataclasses import dataclass
from typing import List, Dict, Optional, Tuple, Any, Set
from enum import Enum, auto

# ============================================================================
# SECTION 1 — MCU DATABASE AND HARDWARE TABLES
# ============================================================================
@dataclass
class MCU:
    name: str
    cpu: str
    flash_kb: int
    ram_kb: int
    fpu: bool
    max_mhz: int
    uarts: Tuple[str, ...]
    spis: Tuple[str, ...]
    i2cs: Tuple[str, ...]
    timers: Tuple[str, ...]
    flash_origin: str
    flash_len: str
    ram_origin: str
    ram_len: str
    hse_mhz: int
    bsrr: str
    ep_base: int

MCUS: Dict[str, MCU] = {
    "STM32F103C8": MCU("STM32F103C8", "cortex-m3", 64, 20, False, 72,
        ("USART1", "USART2"), ("SPI1", "SPI2"), ("I2C1", "I2C2"),
        ("TIM1", "TIM2", "TIM3", "TIM4"),
        "0x08000000", "64K", "0x20000000", "20K", 8, "0x10", 0x0800FC00),
    "STM32F103": MCU("STM32F103C8", "cortex-m3", 64, 20, False, 72,
        ("USART1", "USART2"), ("SPI1", "SPI2"), ("I2C1", "I2C2"),
        ("TIM1", "TIM2", "TIM3", "TIM4"),
        "0x08000000", "64K", "0x20000000", "20K", 8, "0x10", 0x0800FC00),
    "STM32F401RE": MCU("STM32F401RE", "cortex-m4", 512, 96, True, 84,
        ("USART1", "USART2", "USART6"), ("SPI1", "SPI2", "SPI3", "SPI4"),
        ("I2C1", "I2C2", "I2C3"), ("TIM1", "TIM2", "TIM3", "TIM4", "TIM5"),
        "0x08000000", "512K", "0x20000000", "96K", 0, "0x18", 0x08060000),
    "STM32F411RE": MCU("STM32F411RE", "cortex-m4", 512, 128, True, 100,
        ("USART1", "USART2", "USART6"), ("SPI1", "SPI2", "SPI3", "SPI4"),
        ("I2C1", "I2C2", "I2C3"), ("TIM1", "TIM2", "TIM3", "TIM4", "TIM5"),
        "0x08000000", "512K", "0x20000000", "128K", 0, "0x18", 0x08060000),
    "STM32F411CE": MCU("STM32F411CE", "cortex-m4", 512, 128, True, 100,
        ("USART1", "USART2"), ("SPI1", "SPI2"), ("I2C1", "I2C2"),
        ("TIM1", "TIM2", "TIM3", "TIM4", "TIM5"),
        "0x08000000", "512K", "0x20000000", "128K", 0, "0x18", 0x08060000),
}

# ---- E4: the exact MHz values each target's PLL configuration produces ----
SUPPORTED_MHZ: Dict[str, Set[int]] = {
    "STM32F103C8": {72},
    "STM32F401RE": {84},
    "STM32F411RE": {84, 100},
    "STM32F411CE": {84, 100},
}

PIN_RE = re.compile(r"^P([ABC])(\d{1,2})$")
ADC_RE = re.compile(r"^ADC(\d+)_IN(\d+)$")
NUM_RE = re.compile(r"^-?(0x[0-9A-Fa-f]+|\d+(\.\d+)?)$")
SYM_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
GPIO_F103 = {"A": 0x40010800, "B": 0x40010C00, "C": 0x40011000}
GPIO_F4XX = {"A": 0x40020000, "B": 0x40020400, "C": 0x40020800}

def parse_pin(s: str) -> Tuple[str, int]:
    s = s.upper()
    m = PIN_RE.match(s)
    if not m:
        raise ValueError(f"Bad pin '{s}' — MCUBASIC32 uses PA0..PC15 (STM32 style)")
    port, n = m.group(1), int(m.group(2))
    if n > 15:
        raise ValueError(f"Pin number {n} out of range 0..15")
    return port, n

LCD_PINS = {"LCD_RS", "LCD_EN", "LCD_D4", "LCD_D5", "LCD_D6", "LCD_D7"}
GLCD_KS = {"GLCD_RS", "GLCD_RW", "GLCD_EN", "GLCD_CS1", "GLCD_CS2",
           "GLCD_D0", "GLCD_D1", "GLCD_D2", "GLCD_D3",
           "GLCD_D4", "GLCD_D5", "GLCD_D6", "GLCD_D7"}
GLCD_ST_SER = {"GLCD_CS", "GLCD_CLK", "GLCD_DAT"}
GLCD_ST_PAR = {"GLCD_RS", "GLCD_RW", "GLCD_EN", "GLCD_CS", "GLCD_PSB", "GLCD_RST",
               "GLCD_D0", "GLCD_D1", "GLCD_D2", "GLCD_D3",
               "GLCD_D4", "GLCD_D5", "GLCD_D6", "GLCD_D7"}
KEYPAD_ROWS = {"KEYPAD_R1", "KEYPAD_R2", "KEYPAD_R3", "KEYPAD_R4"}
KEYPAD_COLS = {"KEYPAD_C1", "KEYPAD_C2", "KEYPAD_C3", "KEYPAD_C4"}
STEPPER_COILS = {"STEPPER_A", "STEPPER_B", "STEPPER_C", "STEPPER_D"}
STEPPER_DRV = {"STEP_PIN", "DIR_PIN"}
STEPPER_MS = {"STEPPER_MS1", "STEPPER_MS2", "STEPPER_MS3"}
PORT_EXTI = {"A": 0, "B": 1, "C": 2}
STEPPER_MODES = ("FULL", "HALF", "MICRO")
STEPPER_DRIVERS = ("A4988", "DRV8825", "TB6600", "L298N")
MICROSTEPS_ALLOWED = (1, 2, 4, 8, 16, 32, 64, 128, 256)
A4988_MS = {1: (0, 0, 0), 2: (1, 0, 0), 4: (0, 1, 0), 8: (1, 1, 0), 16: (1, 1, 1)}
DRV8825_MS = {1: (0, 0, 0), 2: (1, 0, 0), 4: (0, 1, 0), 8: (1, 1, 0),
              16: (0, 0, 1), 32: (1, 0, 1)}
IRQ_F103 = {
    "EXTI0": 6, "EXTI1": 7, "EXTI2": 8, "EXTI3": 9, "EXTI4": 10,
    "EXTI9_5": 23, "EXTI15_10": 40, "ADC": 18,
    "TIM1_BRK": 24, "TIM1_UP": 25, "TIM1_TRG_COM": 26, "TIM1_CC": 27,
    "TIM2": 28, "TIM3": 29, "TIM4": 30,
    "I2C1_EV": 31, "I2C1_ER": 32, "I2C2_EV": 33, "I2C2_ER": 34,
    "SPI1": 35, "SPI2": 36, "USART1": 37, "USART2": 38, "USART3": 39,
}
IRQ_F4XX = {
    "EXTI0": 6, "EXTI1": 7, "EXTI2": 8, "EXTI3": 9, "EXTI4": 10,
    "EXTI9_5": 23, "EXTI15_10": 40, "ADC": 18,
    "TIM1_BRK_TIM9": 24, "TIM1_UP_TIM10": 25,
    "TIM1_TRG_COM_TIM11": 26, "TIM1_CC": 27,
    "TIM2": 28, "TIM3": 29, "TIM4": 30, "TIM5": 50,
    "I2C1_EV": 31, "I2C1_ER": 32, "I2C2_EV": 33, "I2C2_ER": 34,
    "I2C3_EV": 72, "I2C3_ER": 73,
    "SPI1": 35, "SPI2": 36, "SPI3": 51, "SPI4": 84,
    "USART1": 37, "USART2": 38, "USART3": 39, "USART6": 71,
}

def irq_number(src: str, mcu: MCU) -> Optional[int]:
    if PIN_RE.match(src):
        _, n = parse_pin(src)
        return 6 + n if n < 5 else (23 if n < 10 else 40)
    if src.startswith("EXTI") and src[4:].isdigit():
        n = int(src[4:])
        return 6 + n if n < 5 else (23 if n < 10 else 40)
    if src == "ADC1":
        src = "ADC"
    if src == "TIM1":
        src = "TIM1_UP" if mcu.cpu == "cortex-m3" else "TIM1_UP_TIM10"
    if src in ("I2C1", "I2C2", "I2C3"):
        src = f"{src}_EV"
    tbl = IRQ_F103 if mcu.cpu == "cortex-m3" else IRQ_F4XX
    return tbl.get(src)

def irq_handler_name(src: str, mcu: MCU) -> str:
    if PIN_RE.match(src):
        _, n = parse_pin(src)
        if n < 5:
            return f"EXTI{n}_IRQHandler"
        return "EXTI9_5_IRQHandler" if n < 10 else "EXTI15_10_IRQHandler"
    if src.startswith("EXTI") and src[4:].isdigit():
        n = int(src[4:])
        if n < 5:
            return f"EXTI{n}_IRQHandler"
        return "EXTI9_5_IRQHandler" if n < 10 else "EXTI15_10_IRQHandler"
    if src in ("ADC", "ADC1"):
        return "ADC_IRQHandler"
    if src == "TIM1":
        return "TIM1_UP_IRQHandler" if mcu.cpu == "cortex-m3" else "TIM1_UP_TIM10_IRQHandler"
    if src in ("I2C1", "I2C2", "I2C3"):
        return f"{src}_EV_IRQHandler"
    return f"{src}_IRQHandler"

def valid_irq(src: str, mcu: MCU) -> bool:
    if PIN_RE.match(src):
        _, n = parse_pin(src)
        return n <= 15
    if src.startswith("EXTI") and src[4:].isdigit():
        return int(src[4:]) <= 15
    if src.startswith("TIM"):
        return src in mcu.timers
    if src.startswith("USART"):
        return src in mcu.uarts
    if src in ("ADC", "ADC1"):
        return True
    if src.startswith("I2C"):
        return src.split("_")[0] in mcu.i2cs
    if src.startswith("SPI"):
        return src in mcu.spis
    return False

TIM_BASE_F103 = {"TIM1": "0x40012C00", "TIM2": "0x40000000",
                 "TIM3": "0x40000400", "TIM4": "0x40000800"}
TIM_BASE_F4XX = {"TIM1": "0x40010000", "TIM2": "0x40000000",
                 "TIM3": "0x40000400", "TIM4": "0x40000800",
                 "TIM5": "0x40000C00"}
PWM_PINS_F4 = {
    ("TIM1", 1): ("A", 8, 1), ("TIM1", 2): ("A", 9, 1),
    ("TIM1", 3): ("A", 10, 1), ("TIM1", 4): ("A", 11, 1),
    ("TIM2", 1): ("A", 0, 1), ("TIM2", 2): ("A", 1, 1),
    ("TIM2", 3): ("A", 2, 1), ("TIM2", 4): ("A", 3, 1),
    ("TIM3", 1): ("A", 6, 2), ("TIM3", 2): ("A", 7, 2),
    ("TIM3", 3): ("B", 0, 2), ("TIM3", 4): ("B", 1, 2),
    ("TIM4", 1): ("B", 6, 2), ("TIM4", 2): ("B", 7, 2),
    ("TIM4", 3): ("B", 8, 2), ("TIM4", 4): ("B", 9, 2),
    ("TIM5", 1): ("A", 0, 2), ("TIM5", 2): ("A", 1, 2),
    ("TIM5", 3): ("A", 2, 2), ("TIM5", 4): ("A", 3, 2),
}
PWM_PINS_F1 = {
    ("TIM1", 1): ("A", 8), ("TIM1", 2): ("A", 9),
    ("TIM1", 3): ("A", 10), ("TIM1", 4): ("A", 11),
    ("TIM2", 1): ("A", 0), ("TIM2", 2): ("A", 1),
    ("TIM2", 3): ("A", 2), ("TIM2", 4): ("A", 3),
    ("TIM3", 1): ("A", 6), ("TIM3", 2): ("A", 7),
    ("TIM3", 3): ("B", 0), ("TIM3", 4): ("B", 1),
    ("TIM4", 1): ("B", 6), ("TIM4", 2): ("B", 7),
    ("TIM4", 3): ("B", 8), ("TIM4", 4): ("B", 9),
}

def timer_pin_map(mcu: MCU) -> Dict[str, Tuple[str, int, int]]:
    src = PWM_PINS_F1 if mcu.cpu == "cortex-m3" else PWM_PINS_F4
    out: Dict[str, Tuple[str, int, int]] = {}
    for (t, ch) in sorted(src.keys()):
        if t not in mcu.timers:
            continue
        val = src[(t, ch)]
        if mcu.cpu == "cortex-m3":
            p, n = val
            af = 0
        else:
            p, n, af = val
        out.setdefault(f"P{p}{n}", (t, ch, af))
    return out

def timer_clock_expr(mcu: MCU, tim: str) -> str:
    if tim == "TIM1":
        return "SYSCLK_HZ" if mcu.cpu == "cortex-m4" else "72000000UL"
    return "(SYSCLK_HZ/2)" if mcu.cpu == "cortex-m4" else "72000000UL"

UART_PINS = {"USART1": (("A", 9), ("A", 10)),
             "USART2": (("A", 2), ("A", 3)),
             "USART6": (("C", 6), ("C", 7))}
SPI_PINS = {"SPI1": (("A", 5), ("A", 6), ("A", 7)),
            "SPI2": (("B", 13), ("B", 14), ("B", 15)),
            "SPI3": (("B", 3), ("B", 4), ("B", 5)),
            "SPI4": (("B", 13), ("B", 14), ("B", 15))}
I2C_PINS = {"I2C1": (("B", 6), ("B", 7)),
            "I2C2": (("B", 10), ("B", 11)),
            "I2C3": (("A", 8), ("C", 9))}

# ============================================================================
# SECTION 2 — PHYSICAL CONSTANTS
# ============================================================================
class PhysicalConstants:
    PI = 3.141592653589793
    E = 2.718281828459045
    BOLTZMANN = 1.380649e-23
    PLANCK = 6.62607015e-34
    AVOGADRO = 6.02214076e23
    GAS_CONSTANT = 8.314462618
    ELECTRON_CHARGE = 1.602176634e-19
    SPEED_OF_LIGHT = 299792458.0
    GRAVITATIONAL = 6.67430e-11
    REYNOLDS_CRITICAL = 2300.0
    STEFAN_BOLTZMANN = 5.670374419e-8
    FARADAY = 96485.33212
    ATMOSPHERE_PA = 101325.0

CONST_NAMES = {k: v for k, v in vars(PhysicalConstants).items()
               if not k.startswith("_") and isinstance(v, (int, float))}

# ============================================================================
# SECTION 3 — LEXER
# ============================================================================
class TT(Enum):
    KW = auto()
    ID = auto()
    NUM = auto()
    STR = auto()
    OP = auto()
    LP = auto()
    RP = auto()
    COMMA = auto()
    COLON = auto()
    NL = auto()
    DIR = auto()
    EOF_ = auto()

@dataclass
class Tok:
    t: TT
    v: str
    line: int
    col: int

KEYWORDS = {
    "DIM", "AS", "BYTE", "WORD", "LONG", "FLOAT", "STRING", "CONST",
    "IF", "THEN", "ELSE", "ELSEIF", "END", "ENDIF",
    "FOR", "TO", "STEP", "NEXT", "DO", "LOOP", "WHILE", "UNTIL",
    "SELECT", "CASE", "SUB", "FUNCTION", "RETURN", "CALL",
    "PRINT", "SERPRINT", "CLS", "LOCATE",
    "WAIT", "HIGH", "LOW", "SET", "DIR", "TOGGLE",
    "PIXEL", "LINE", "CIRCLE", "BOX",
    "GLCDPRINT", "GLCDCLS", "GLCDLOCATE",
    "READAD12", "PIDSETUP", "PIDCOMPUTE", "PIDPV", "PIDOUTPUT",
    "PIDAUTO", "PIDMAN", "PIDMANOUT", "PIDSP", "PIDGAINS",
    "UARTSEND", "UARTRECV", "UARTINIT",
    "SPISEND", "SPIRECV", "SPIINIT",
    "I2CSEND", "I2CRECV", "I2CINIT",
    "MODBUSRTUSEND", "MODBUSRTURECV", "MODBUSRTUSLAVE", "MODBUSRTUONREQUEST",
    "PWMINIT", "PWMSET",
    "MILLIS", "TRUE", "FALSE", "AND", "OR", "NOT", "MOD",
    "CHIP", "DEFINE", "OPTION", "INCLUDE",
    "ENABLE", "DISABLE", "INTERRUPTS", "INTERRUPT", "ON", "PRIORITY",
    "WATCHDOG_ENABLE", "WATCHDOG_FEED", "RTC_SET_TIME", "RTC_GET_TIME",
    "STEPCW", "STEPCCW", "STEPHOLD", "STEPMODE",
    "EPWRITE", "EPREAD", "SERVO", "PULSOUT", "KEYPADREAD",
    "OUT", "IN", "OFF", "FULL", "HALF", "MICRO",
    "LEDMATRIX", "SEVENSEG", "SCOPE", "LOGIC",
    # ---- F1-F7 (v9.49) ----
    "SPICS", "I2CSEL", "MODBUSRTUERROR", "MODBUSRTUBLOCK",
    "EPFLUSH", "CLOCK_TRIM",
    # ---- G1-G3 (v9.50) ----
    "_HOUR", "_MINUTE", "_SECOND", "_DAY", "_MONTH", "_YEAR", "_DAYOFWEEK",
    "RTC_SET_DATE",
    # ---- H1-H3 (v9.51) ----
    "PIDAUTOTUNE", "PIDTUNED", "PIDTUNEKP", "PIDTUNEKI", "PIDTUNEKD",
    # ---- I1 (v9.53): ADC filter types ----
    "EMA", "SMA", "NONE",
    # ---- I2 (v9.53): GPIO pull configuration ----
    "PULL_UP", "PULL_DOWN",
}

class Lexer:
    def __init__(self, src: str):
        self.s = src
        self.i = 0
        self.l = 1
        self.c = 1

    def peek(self):
        return self.s[self.i] if self.i < len(self.s) else ""

    def adv(self):
        ch = self.s[self.i]
        self.i += 1
        if ch == "\n":
            self.l += 1
            self.c = 1
        else:
            self.c += 1
        return ch

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\r":
            self.adv()

    def mk(self, t, v, l, c):
        return Tok(t, v, l, c)

    def r_str(self):
        l, c = self.l, self.c
        self.adv()
        buf = []
        while self.i < len(self.s) and self.s[self.i] != '"':
            buf.append(self.adv())
        if self.i < len(self.s):
            self.adv()
        return self.mk(TT.STR, "".join(buf), l, c)

    def r_num(self):
        l, c = self.l, self.c
        buf = []
        if self.s[self.i] == "0" and self.i + 1 < len(self.s) and self.s[self.i + 1] in "xX":
            buf.append(self.adv())
            buf.append(self.adv())
            while self.i < len(self.s) and self.s[self.i] in "0123456789abcdefABCDEF_":
                ch = self.adv()
                if ch != "_":
                    buf.append(ch)
        else:
            while self.i < len(self.s) and (self.s[self.i].isdigit() or self.s[self.i] in "._"):
                ch = self.adv()
                if ch != "_":
                    buf.append(ch)
        return self.mk(TT.NUM, "".join(buf), l, c)

    def r_id(self):
        l, c = self.l, self.c
        buf = []
        while self.i < len(self.s) and (self.s[self.i].isalnum() or self.s[self.i] == "_"):
            buf.append(self.adv())
        v = "".join(buf)
        up = v.upper()
        if up in KEYWORDS:
            return self.mk(TT.KW, up, l, c)
        return self.mk(TT.ID, v, l, c)

    def r_dir(self):
        l, c = self.l, self.c
        self.adv()
        buf = ["#"]
        while self.i < len(self.s) and (self.s[self.i].isalnum() or self.s[self.i] == "_"):
            buf.append(self.adv())
        return self.mk(TT.DIR, "".join(buf).upper(), l, c)

    def r_cmt(self):
        l, c = self.l, self.c
        while self.i < len(self.s) and self.s[self.i] != "\n":
            self.adv()
        return self.mk(TT.NL, "", l, c)

    def tokenize(self) -> List[Tok]:
        out: List[Tok] = []
        while self.i < len(self.s):
            self.ws()
            if self.i >= len(self.s):
                break
            ch = self.s[self.i]
            l, c = self.l, self.c
            if ch == "\n":
                out.append(self.mk(TT.NL, "\n", l, c))
                self.adv()
            elif ch == "'":
                out.append(self.r_cmt())
            elif ch == '"':
                out.append(self.r_str())
            elif ch == "#":
                out.append(self.r_dir())
            elif ch.isdigit():
                out.append(self.r_num())
            elif ch.isalpha() or ch == "_":
                out.append(self.r_id())
            elif ch == "(":
                out.append(self.mk(TT.LP, "(", l, c))
                self.adv()
            elif ch == ")":
                out.append(self.mk(TT.RP, ")", l, c))
                self.adv()
            elif ch == ",":
                out.append(self.mk(TT.COMMA, ",", l, c))
                self.adv()
            elif ch == ":":
                out.append(self.mk(TT.COLON, ":", l, c))
                self.adv()
            elif ch in "+-*/=<>&|^%":
                buf = [self.adv()]
                if self.i < len(self.s) and self.s[self.i] in "=<>":
                    buf.append(self.adv())
                out.append(self.mk(TT.OP, "".join(buf), l, c))
            else:
                self.adv()
        out.append(self.mk(TT.EOF_, "", self.l, self.c))
        return out

# ============================================================================
# SECTION 4 — ABSTRACT SYNTAX TREE
# ============================================================================
@dataclass
class N:
    pass

@dataclass
class NNum(N):
    v: Any

@dataclass
class NStr(N):
    v: str

@dataclass
class NVar(N):
    name: str

@dataclass
class NBin(N):
    op: str
    a: N
    b: N

@dataclass
class NUna(N):
    op: str
    a: N

@dataclass
class NCall(N):
    name: str
    args: List[N]

# ---- I1: filter_type / filter_param carried on the ADC node ----
@dataclass
class NReadAd12(N):
    channel: str
    lo: Optional[N]
    hi: Optional[N]
    typ: str
    filter_type: str = "NONE"
    filter_param: Optional[N] = None

@dataclass
class NDim(N):
    name: str
    typ: str

@dataclass
class NConst(N):
    name: str
    val: N

@dataclass
class NAssign(N):
    name: str
    val: N

@dataclass
class NPrint(N):
    items: List[N]
    to_lcd: bool

@dataclass
class NCls(N):
    target: str

@dataclass
class NLocate(N):
    col: N
    row: N

@dataclass
class NWait(N):
    val: N
    unit: str

# ---- I2: pull_type carried on the GPIO node ----
@dataclass
class NGpio(N):
    op: str
    pin: str
    port: str
    pin_n: int
    state: int
    pull_type: str = "PULL_UP"

@dataclass
class NIf(N):
    cond: N
    body: List[N]
    elseifs: List[Tuple[N, List[N]]]
    elseb: List[N]

@dataclass
class NFor(N):
    var: str
    start: N
    end: N
    step: N
    body: List[N]

@dataclass
class NDo(N):
    body: List[N]
    cond: Optional[N]
    kind: str

@dataclass
class NSelect(N):
    expr: N
    cases: List[Tuple[List[N], List[N]]]
    elseb: List[N]

@dataclass
class NPidSetup(N):
    kp: N
    ki: N
    kd: N
    sp: N
    pv: Optional[N]

@dataclass
class NPidPV(N):
    var: N

@dataclass
class NPidCompute(N):
    inst: int

@dataclass
class NPidAuto(N):
    pass

@dataclass
class NPidMan(N):
    pass

@dataclass
class NPidManOut(N):
    val: N

@dataclass
class NPidSP(N):
    val: N

@dataclass
class NPidGains(N):
    kp: N
    ki: N
    kd: N

@dataclass
class NProto(N):
    cmd: str
    args: List[N]

@dataclass
class NGPixel(N):
    x: N
    y: N
    c: N

@dataclass
class NGLine(N):
    x1: N
    y1: N
    x2: N
    y2: N
    c: N

@dataclass
class NGCircle(N):
    cx: N
    cy: N
    r: N
    c: N

@dataclass
class NGBox(N):
    x: N
    y: N
    w: N
    h: N
    c: N

@dataclass
class NGPrint(N):
    text: N

@dataclass
class NGLocate(N):
    x: N
    y: N

@dataclass
class NUartInit(N):
    id: str
    baud: N

@dataclass
class NSpiInit(N):
    id: str
    mode: int
    mhz: N

@dataclass
class NI2cInit(N):
    id: str
    khz: N

@dataclass
class NPwmInit(N):
    tim: str
    ch: int
    hz: N

@dataclass
class NPwmSet(N):
    tim: str
    ch: int
    duty: N

@dataclass
class NSub(N):
    name: str
    params: List[Tuple[str, str]]
    body: List[N]

@dataclass
class NFunc(N):
    name: str
    params: List[Tuple[str, str]]
    ret: str
    body: List[N]

@dataclass
class NCallStmt(N):
    name: str
    args: List[N]

@dataclass
class NReturn(N):
    val: Optional[N]

@dataclass
class NChip(N):
    chip: str
    mhz: int

@dataclass
class NDefine(N):
    name: str
    val: str

@dataclass
class NOption(N):
    name: str
    val: str

@dataclass
class NEnableInt(N):
    pass

@dataclass
class NDisableInt(N):
    pass

@dataclass
class NOnInt(N):
    src: str
    handler: str
    prio: int

@dataclass
class NWdgEn(N):
    ms: N

@dataclass
class NWdgFeed(N):
    pass

@dataclass
class NRtcSet(N):
    h: N
    m: N
    s: N

@dataclass
class NRtcGet(N):
    hv: str
    mv: str
    sv: str

@dataclass
class NStepCW(N):
    steps: N
    speed: N

@dataclass
class NStepCCW(N):
    steps: N
    speed: N

@dataclass
class NStepHold(N):
    pass

@dataclass
class NStepMode(N):
    mode: str

@dataclass
class NEPWrite(N):
    addr: N
    val: N

@dataclass
class NEPRead(N):
    addr: N
    dest: str

@dataclass
class NServo(N):
    pin: str
    angle: N

@dataclass
class NPulsOut(N):
    pin: str
    us: N

@dataclass
class NLedMatrix(N):
    row: N
    col: N
    state: N

@dataclass
class NSevenSeg(N):
    digit: N
    value: N

@dataclass
class NScope(N):
    channel: N
    value: N

@dataclass
class NLogic(N):
    channel: N
    value: N

@dataclass
class NSpics(N):
    pin: str
    state: N

@dataclass
class NI2cSel(N):
    inst: str

@dataclass
class NMBError(N):
    pass

@dataclass
class NMBBlock(N):
    idx: N

@dataclass
class NEPFlush(N):
    pass

@dataclass
class NClockTrim(N):
    val: N

@dataclass
class NRtcSetDate(N):
    day: N
    month: N
    year: N

@dataclass
class NPidAutotune(N):
    amplitude: N

@dataclass
class NProgram(N):
    stmts: List[N]
# ============================================================================
# SECTION 5 — PARSER
# ============================================================================
# ---- A8: argument-count table for every proto command ----
PROTO_ARITY = {
    "UARTSEND":           (1, 1),
    "UARTRECV":           (1, 1),
    "SPISEND":            (3, 3),
    "SPIRECV":            (3, 3),
    "I2CSEND":            (3, 3),
    "I2CRECV":            (3, 3),
    "MODBUSRTUSEND":      (3, 3),
    "MODBUSRTURECV":      (3, 4),
    "MODBUSRTUSLAVE":     (1, 1),
    "MODBUSRTUONREQUEST": (2, 2),
}

# ---- E2: identifiers the code generator owns ----
RESERVED_IDENT_PREFIX = "__"

class PErr(Exception):
    def __init__(self, msg, line, col):
        super().__init__(f"L{line}C{col}: {msg}")
        self.line = line
        self.col = col

class Parser:
    def __init__(self, toks: List[Tok]):
        self.t = toks
        self.p = 0
        self.vars: Dict[str, str] = {}
        self.consts: Dict[str, N] = {}
        self.chip: Optional[str] = None
        self.mhz = 72
        self.explicit = True
        self.defines: Dict[str, str] = {}
        self.def_locs: Dict[str, Tuple[int, int]] = {}
        self.subs: Dict[str, NSub] = {}
        self.funcs: Dict[str, NFunc] = {}
        self.used_pins: Dict[str, str] = {}
        self.lcd_pins: Optional[Dict[str, str]] = None
        self.glcd_cfg: Optional[Dict] = None
        self.keypad_pins: Optional[Dict[str, str]] = None
        self.stepper_pins: Dict[str, str] = {}
        self.servo_pins: Set[str] = set()
        self.pulsout_pins: Set[str] = set()
        self.uart_cfg: Dict[str, int] = {}
        self.uart_baud: Dict[str, int] = {}
        self.spi_cfg: Dict[str, int] = {}
        self.i2c_cfg: Dict[str, int] = {}
        self.modbus_slave: Optional[int] = None
        self.modbus_de: Optional[str] = None
        self.modbus_re: Optional[str] = None
        self.modbus_timeout_ms = 1000
        self.modbus_retries = 3
        self.modbus_baud_default = 9600
        self.errors: List[str] = []
        self.program: Optional[NProgram] = None
        self.irqs: Dict[str, Tuple[str, int]] = {}
        self.int_enabled = False
        self.wdg_used = False
        self.rtc_used = False
        self.ep_used = False
        self.stepper_used = False
        self.keypad_used = False
        self.ledmatrix_used = False
        self.sevenseg_used = False
        self.scope_used = False
        self.logic_used = False
        self.stepper_mode_define: Optional[str] = None
        self.stepper_driver = "A4988"
        self.stepper_microsteps = 16
        self.stepper_ms_pins: Dict[str, str] = {}
        self.servo_min_us = 500
        self.servo_max_us = 2500
        self.servo_frame_us = 20000
        self.enum_defines: Dict[str, str] = {}
        self.consts_used: Set[str] = set()
        # ---- F1-F7 parser state ----
        self.feat_modbus_status = False
        self.spi_cs_pins: Set[str] = set()
        # ---- G4: RTC LSE flag ----
        self.rtc_use_lse = False
        # ---- H1: ZN autotune flag. rt_pid guards at_compute() on this. ----
        self.pid_autotune_used = False
        # ---- I1: which channels use which filter, so codegen emits only
        #      the runtime helpers actually needed ----
        self.adc_filters_used: Dict[str, Set[int]] = {"ema": set(), "sma": set()}
        # ---- I2: pull configuration per pin, last declaration wins ----
        self.gpio_pulls: Dict[str, str] = {}

    def _check_ident(self, name: str, tok: Tok):
        """E2 — reject identifiers in the code generator's reserved namespace."""
        if name.startswith(RESERVED_IDENT_PREFIX):
            raise PErr(
                f"identifier '{name}' is reserved: names beginning with "
                f"'{RESERVED_IDENT_PREFIX}' belong to the code generator",
                tok.line, tok.col)

    def pk(self):
        return self.t[self.p] if self.p < len(self.t) else self.t[-1]

    def adv(self):
        tk = self.t[self.p]
        self.p += 1
        return tk

    def eat(self, tt=None, v=None):
        tk = self.pk()
        if tt is not None and tk.t != tt:
            raise PErr(f"expected {tt.name} got {tk.t.name}('{tk.v}')", tk.line, tk.col)
        if v is not None and tk.v.upper() != v.upper():
            raise PErr(f"expected '{v}' got '{tk.v}'", tk.line, tk.col)
        return self.adv()

    def skip_nl(self):
        while self.pk().t == TT.NL:
            self.adv()

    def at_end(self):
        return self.pk().t in (TT.NL, TT.EOF_)

    def to_nl(self):
        while self.pk().t not in (TT.NL, TT.EOF_):
            self.adv()

    def expr(self):
        return self.p_or()

    def p_or(self):
        n = self.p_and()
        while self.pk().t == TT.KW and self.pk().v == "OR":
            self.adv()
            n = NBin("||", n, self.p_and())
        return n

    def p_and(self):
        n = self.p_not()
        while self.pk().t == TT.KW and self.pk().v == "AND":
            self.adv()
            n = NBin("&&", n, self.p_not())
        return n

    def p_not(self):
        if self.pk().t == TT.KW and self.pk().v == "NOT":
            self.adv()
            return NUna("!", self.p_not())
        return self.p_cmp()

    def p_cmp(self):
        n = self.p_add()
        while self.pk().t == TT.OP and self.pk().v in ("<", ">", "<=", ">=", "=", "==", "<>", "!="):
            op = self.adv().v
            op = "==" if op == "=" else ("!=" if op == "<>" else op)
            n = NBin(op, n, self.p_add())
        return n

    def p_add(self):
        n = self.p_mul()
        while self.pk().t == TT.OP and self.pk().v in ("+", "-"):
            op = self.adv().v
            n = NBin(op, n, self.p_mul())
        return n

    def p_mul(self):
        n = self.p_una()
        while (self.pk().t == TT.OP and self.pk().v in ("*", "/", "%")) or \
              (self.pk().t == TT.KW and self.pk().v == "MOD"):
            op = "%" if self.pk().t == TT.KW else self.pk().v
            self.adv()
            n = NBin(op, n, self.p_una())
        return n

    def p_una(self):
        if self.pk().t == TT.OP and self.pk().v in ("+", "-"):
            op = self.adv().v
            return NUna(op, self.p_una())
        return self.p_atom()

    def p_atom(self):
        tk = self.pk()
        if tk.t == TT.NUM:
            self.adv()
            if "." in tk.v:
                return NNum(float(tk.v))
            if tk.v.startswith(("0x", "0X")):
                return NNum(int(tk.v, 16))
            return NNum(int(tk.v))
        if tk.t == TT.STR:
            self.adv()
            return NStr(tk.v)
        if tk.t == TT.KW and tk.v in ("TRUE", "FALSE"):
            self.adv()
            return NNum(1 if tk.v == "TRUE" else 0)
        if tk.t == TT.KW and tk.v == "PIDOUTPUT":
            self.adv()
            return NVar("PID_OUT")
        if tk.t == TT.KW and tk.v == "READAD12":
            return self.p_adc()
        if tk.t == TT.KW and tk.v == "MILLIS":
            self.adv()
            self.eat(TT.LP)
            self.eat(TT.RP)
            return NCall("millis", [])
        if tk.t == TT.KW and tk.v == "KEYPADREAD":
            self.adv()
            self.eat(TT.LP)
            self.eat(TT.RP)
            self.keypad_used = True
            return NCall("Keypad_Read", [])
        # ---- F3: Modbus status as expressions. Must precede the generic
        #      ID/NCall path or these would resolve as function calls. ----
        if tk.t == TT.KW and tk.v == "MODBUSRTUERROR":
            self.adv()
            self.feat_modbus_status = True
            return NMBError()
        if tk.t == TT.KW and tk.v == "MODBUSRTUBLOCK":
            self.adv()
            self.eat(TT.LP)
            idx = self.expr()
            self.eat(TT.RP)
            self.feat_modbus_status = True
            return NMBBlock(idx)
        # ---- G1+G2 with B1 fix: return NCall, never NVar. The generic NVar
        #      handler in ex() would emit "_hour", an undeclared C symbol. ----
        if tk.t == TT.KW and tk.v in ("_HOUR", "_MINUTE", "_SECOND",
                                       "_DAY", "_MONTH", "_YEAR", "_DAYOFWEEK"):
            self.adv()
            self.rtc_used = True
            fn = {"_HOUR": "RTC_GetHour", "_MINUTE": "RTC_GetMinute",
                  "_SECOND": "RTC_GetSecond", "_DAY": "RTC_GetDay",
                  "_MONTH": "RTC_GetMonth", "_YEAR": "RTC_GetYear",
                  "_DAYOFWEEK": "RTC_GetDayOfWeek"}[tk.v]
            return NCall(fn, [])
        # ---- H2+H3 with B3 fix: no dead self.feat reference (Parser has no
        #      feat set; Codegen owns it). Same NCall pattern as the RTC vars. ----
        if tk.t == TT.KW and tk.v == "PIDTUNED":
            self.adv()
            return NCall("PID_Tuned", [])
        if tk.t == TT.KW and tk.v == "PIDTUNEKP":
            self.adv()
            return NCall("PID_TuneKP", [])
        if tk.t == TT.KW and tk.v == "PIDTUNEKI":
            self.adv()
            return NCall("PID_TuneKI", [])
        if tk.t == TT.KW and tk.v == "PIDTUNEKD":
            self.adv()
            return NCall("PID_TuneKD", [])
        if tk.t == TT.ID:
            self.adv()
            up = tk.v.upper()
            if self.pk().t == TT.LP:
                self.adv()
                args = []
                while self.pk().t != TT.RP:
                    args.append(self.expr())
                    if self.pk().t == TT.COMMA:
                        self.adv()
                self.eat(TT.RP)
                return NCall(up, args)
            if up in CONST_NAMES:
                self.consts_used.add(up)
                return NNum(CONST_NAMES[up])
            if up in self.defines and NUM_RE.match(self.defines[up]):
                v = self.defines[up]
                return NNum(float(v) if "." in v else int(v, 0))
            return NVar(up)
        if tk.t == TT.LP:
            self.adv()
            n = self.expr()
            self.eat(TT.RP)
            return n
        raise PErr(f"bad expression near '{tk.v}'", tk.line, tk.col)

    def p_adc(self):
        """ReadAd12(channel [, lo, hi [, EMA|SMA|NONE [, param]]])

        I1: optional filter type and parameter after the range bounds.
          EMA  param = alpha,  0.01..1.0, default 0.1
          SMA  param = window, 2..32,     default 8
          NONE explicit no filter

        Negative and signed-decimal bounds arrive as NUna('-', NNum(...))
        via p_una(); the codegen fex() helper casts them correctly.

        NOTE: const_literal() is defined in Section 6 (Part 3). That forward
        reference is intentional and safe — it resolves at call time, after
        the whole module has loaded. No module-level code calls the parser.
        """
        self.eat(TT.KW, "READAD12")
        self.eat(TT.LP)
        ct = self.eat(TT.ID)
        ch = ct.v.upper()
        m = ADC_RE.match(ch)
        if not m:
            raise PErr(f"ADC channel must be ADC1_IN0..ADC1_IN15, got '{ch}'",
                       ct.line, ct.col)
        u = int(m.group(1))
        chnum = int(m.group(2))
        if u != 1:
            raise PErr(f"Only ADC1 exists on these targets; got ADC{u}. "
                       f"Use ADC1_INx.", ct.line, ct.col)
        if chnum > 15:
            raise PErr(f"ADC channel out of range: ADC1_IN0..ADC1_IN15, "
                       f"got ADC1_IN{chnum}", ct.line, ct.col)
        lo = hi = None
        typ = "WORD"
        filter_type = "NONE"
        filter_param = None
        if self.pk().t == TT.COMMA:
            self.adv()
            # ---- v9.59 m1: a filter keyword here means the user omitted the
            #      range bounds. Say so instead of "bad expression near 'EMA'". ----
            ft0 = self.pk()
            if ft0.t == TT.KW and ft0.v in ("EMA", "SMA", "NONE"):
                raise PErr(
                    f"ReadAd12 filter '{ft0.v}' requires range bounds: "
                    f"ReadAd12({ch}, lo, hi, {ft0.v})", ft0.line, ft0.col)
            lo = self.expr()
            self.eat(TT.COMMA)
            hi = self.expr()
            # ---- I1: optional filter type ----
            if self.pk().t == TT.COMMA:
                self.adv()
                ft = self.pk()
                if ft.t == TT.KW and ft.v in ("EMA", "SMA", "NONE"):
                    self.adv()
                    filter_type = ft.v
                    if self.pk().t == TT.COMMA:
                        self.adv()
                        filter_param = self.expr()
                        if filter_type == "EMA":
                            cv = const_literal(filter_param)
                            if cv is not None and not (0.01 <= cv <= 1.0):
                                raise PErr(
                                    f"EMA alpha must be 0.01..1.0, got {cv}",
                                    ft.line, ft.col)
                        elif filter_type == "SMA":
                            cv = const_literal(filter_param)
                            if cv is not None and not (2 <= int(cv) <= 32):
                                raise PErr(
                                    f"SMA window must be 2..32, got {int(cv)}",
                                    ft.line, ft.col)
                    if filter_type == "EMA":
                        self.adc_filters_used["ema"].add(chnum)
                    elif filter_type == "SMA":
                        self.adc_filters_used["sma"].add(chnum)
                else:
                    raise PErr(
                        f"ReadAd12 filter must be EMA/SMA/NONE, got '{ft.v}'",
                        ft.line, ft.col)
            # ---- A7 + E8: infer FLOAT from literal or FLOAT-typed variable ----
            def isf(n):
                if isinstance(n, NNum) and isinstance(n.v, float):
                    return True
                if isinstance(n, NVar) and self.vars.get(n.name) == "FLOAT":
                    return True
                return False
            if isf(lo) or isf(hi):
                typ = "FLOAT"
        self.eat(TT.RP)
        return NReadAd12(ch, lo, hi, typ, filter_type, filter_param)

    def parse_program(self):
        stmts = []
        self.skip_nl()
        while self.pk().t != TT.EOF_:
            try:
                s = self.stmt()
                if s is not None:
                    stmts.append(s)
            except PErr as e:
                self.errors.append(str(e))
                while self.pk().t not in (TT.NL, TT.EOF_):
                    self.adv()
            self.skip_nl()
        self.program = NProgram(stmts)
        return self.program

    def stmt(self):
        tk = self.pk()
        if tk.t == TT.DIR:
            return self.p_dir()
        if tk.t == TT.KW:
            v = tk.v
            M = {
                "DIM": self.p_dim, "CONST": self.p_const, "PRINT": self.p_print,
                "SERPRINT": self.p_serprint, "CLS": self.p_cls, "LOCATE": self.p_locate,
                "WAIT": self.p_wait, "IF": self.p_if, "FOR": self.p_for,
                "DO": self.p_do, "SELECT": self.p_select, "SUB": self.p_sub,
                "FUNCTION": self.p_func, "CALL": self.p_call, "RETURN": self.p_return,
                "PIDSETUP": self.p_pidsetup, "PIDPV": self.p_pidpv,
                "PIDCOMPUTE": self.p_pidcompute,
                "PIDAUTO": self.p_pidauto, "PIDMAN": self.p_pidman,
                "PIDMANOUT": self.p_pidmanout,
                "PIDSP": self.p_pidsp, "PIDGAINS": self.p_pidgains,
                "PIXEL": self.p_pixel,
                "LINE": self.p_line, "CIRCLE": self.p_circle, "BOX": self.p_box,
                "GLCDPRINT": self.p_glcdprint, "GLCDLOCATE": self.p_glcdlocate,
                "UARTINIT": self.p_uartinit, "SPIINIT": self.p_spiinit,
                "I2CINIT": self.p_i2cinit, "PWMINIT": self.p_pwminit,
                "PWMSET": self.p_pwmset, "ENABLE": self.p_enint,
                "DISABLE": self.p_disint, "ON": self.p_onint,
                "WATCHDOG_ENABLE": self.p_wdgen, "RTC_SET_TIME": self.p_rtcset,
                "RTC_GET_TIME": self.p_rtcget,
                "STEPCW": self.p_stepcw, "STEPCCW": self.p_stepccw,
                "STEPMODE": self.p_stepmode, "EPWRITE": self.p_epwrite,
                "EPREAD": self.p_epread, "SERVO": self.p_servo,
                "PULSOUT": self.p_pulsout, "LEDMATRIX": self.p_ledmatrix,
                "SEVENSEG": self.p_sevenseg, "SCOPE": self.p_scope,
                "LOGIC": self.p_logic,
                # ---- F1/F2/F5/F7 ----
                "SPICS": self.p_spics,
                "I2CSEL": self.p_i2csel,
                "EPFLUSH": self.p_epflush,
                "CLOCK_TRIM": self.p_clktrim,
                # ---- G3 ----
                "RTC_SET_DATE": self.p_rtcsetdate,
                # ---- H1 ----
                "PIDAUTOTUNE": self.p_pidautotune,
            }
            if v in M:
                return M[v]()
            if v in ("HIGH", "LOW", "SET", "DIR", "TOGGLE"):
                return self.p_gpio()
            if v == "GLCDCLS":
                self.adv()
                self.to_nl()
                return NCls("GLCD")
            if v == "STEPHOLD":
                self.adv()
                self.to_nl()
                self.stepper_used = True
                return NStepHold()
            if v == "WATCHDOG_FEED":
                self.adv()
                self.to_nl()
                self.wdg_used = True
                return NWdgFeed()
            if v in ("UARTSEND", "UARTRECV", "SPISEND", "SPIRECV", "I2CSEND", "I2CRECV",
                     "MODBUSRTUSEND", "MODBUSRTURECV", "MODBUSRTUSLAVE", "MODBUSRTUONREQUEST"):
                return self.p_proto(v)
            raise PErr(f"unhandled keyword '{v}'", tk.line, tk.col)
        if tk.t == TT.ID:
            return self.p_assign()
        raise PErr(f"unexpected '{tk.v}'", tk.line, tk.col)

    def p_dir(self):
        d = self.adv()
        if d.v == "#CHIP":
            name = self.eat(TT.ID).v.upper()
            self.eat(TT.COMMA)
            mhz = int(self.eat(TT.NUM).v)
            if name not in MCUS:
                raise PErr(f"unknown chip '{name}'", d.line, d.col)
            maxm = MCUS[name].max_mhz
            if not (1 <= mhz <= maxm):
                raise PErr(f"{name} supports 1..{maxm} MHz, got {mhz}",
                           d.line, d.col)
            canon = MCUS[name].name
            ok = SUPPORTED_MHZ.get(canon, SUPPORTED_MHZ.get(name, set()))
            if ok and mhz not in ok:
                raise PErr(
                    f"{name} PLL cannot produce {mhz} MHz. "
                    f"Supported: {', '.join(str(x) for x in sorted(ok))}",
                    d.line, d.col)
            self.chip = name
            self.mhz = mhz
            self.to_nl()
            return NChip(name, mhz)
        if d.v == "#DEFINE":
            nt = self.eat(TT.ID)
            name = nt.v.upper()
            self._check_ident(name, nt)
            parts = []
            while not self.at_end():
                parts.append(self.adv().v)
            val = " ".join(parts).strip()
            if name in self.defines:
                pl, pc = self.def_locs[name]
                raise PErr(f"double declaration of '{name}' — first defined at L{pl}C{pc}",
                           d.line, d.col)
            if ADC_RE.match(val.upper()):
                raise PErr("#DEFINE cannot alias ADC channels — use ADC1_INx directly",
                           d.line, d.col)
            self.defines[name] = val
            self.def_locs[name] = (d.line, d.col)
            self._autoconfig(name)
            return NDefine(name, val)
        if d.v == "#OPTION":
            name = self.eat(TT.ID).v.upper()
            val = "" if self.at_end() else self.adv().v.upper()
            if name == "EXPLICIT":
                self.explicit = (val != "OFF")
            self.to_nl()
            return NOption(name, val)
        self.to_nl()
        return None

    def _autoconfig(self, name):
        keys = set(self.defines.keys())
        val = self.defines[name]
        loc = self.def_locs[name]
        if name in LCD_PINS and LCD_PINS.issubset(keys):
            self.lcd_pins = {k: self.defines[k] for k in LCD_PINS}
            for k, v in self.lcd_pins.items():
                try:
                    parse_pin(v)
                except ValueError as e:
                    raise PErr(f"#DEFINE {k} {v}: {e}", *self.def_locs[k])
        if name.startswith("GLCD_"):
            if GLCD_ST_PAR.issubset(keys):
                self.glcd_cfg = {"kind": "ST7920_PARALLEL",
                                 "pins": {k: self.defines[k] for k in GLCD_ST_PAR}}
            elif GLCD_KS.issubset(keys):
                self.glcd_cfg = {"kind": "KS0108",
                                 "pins": {k: self.defines[k] for k in GLCD_KS}}
            elif GLCD_ST_SER.issubset(keys):
                self.glcd_cfg = {"kind": "ST7920_SERIAL",
                                 "pins": {k: self.defines[k] for k in GLCD_ST_SER}}
            if self.glcd_cfg:
                for k, v in self.glcd_cfg["pins"].items():
                    try:
                        parse_pin(v)
                    except ValueError as e:
                        raise PErr(f"#DEFINE {k} {v}: {e}", *self.def_locs[k])
        if (name in KEYPAD_ROWS or name in KEYPAD_COLS) and \
           (KEYPAD_ROWS | KEYPAD_COLS).issubset(keys):
            self.keypad_pins = {k: self.defines[k] for k in (KEYPAD_ROWS | KEYPAD_COLS)}
            for k, v in self.keypad_pins.items():
                try:
                    parse_pin(v)
                except ValueError as e:
                    raise PErr(f"#DEFINE {k} {v}: {e}", *self.def_locs[k])
        if name in STEPPER_COILS or name in STEPPER_DRV or name in STEPPER_MS:
            try:
                parse_pin(val)
            except ValueError as e:
                raise PErr(f"#DEFINE {name} {val}: {e}", *loc)
            if name in STEPPER_MS:
                self.stepper_ms_pins[name] = val
            else:
                self.stepper_pins[name] = val
            self.stepper_used = True
        if name == "STEPPER_MODE":
            mode = val.upper()
            if mode not in STEPPER_MODES:
                raise PErr(f"#DEFINE STEPPER_MODE must be FULL/HALF/MICRO, got '{val}'", *loc)
            self.stepper_mode_define = mode
            self.enum_defines[name] = mode
            self.stepper_used = True
        if name == "STEPPER_DRIVER":
            drv = val.upper()
            if drv not in STEPPER_DRIVERS:
                raise PErr(f"#DEFINE STEPPER_DRIVER must be one of {STEPPER_DRIVERS}", *loc)
            self.stepper_driver = drv
            self.enum_defines[name] = drv
        if name == "STEPPER_MICROSTEPS":
            try:
                n = int(val, 0)
            except ValueError:
                raise PErr(f"#DEFINE STEPPER_MICROSTEPS must be numeric, got '{val}'", *loc)
            if n not in MICROSTEPS_ALLOWED:
                raise PErr(f"#DEFINE STEPPER_MICROSTEPS must be one of {MICROSTEPS_ALLOWED}", *loc)
            self.stepper_microsteps = n
        if name in ("SERVO_MIN_US", "SERVO_MAX_US", "SERVO_FRAME_US"):
            try:
                n = int(val, 0)
            except ValueError:
                raise PErr(f"#DEFINE {name} must be numeric, got '{val}'", *loc)
            if name == "SERVO_MIN_US":
                self.servo_min_us = n
            elif name == "SERVO_MAX_US":
                self.servo_max_us = n
            else:
                self.servo_frame_us = n
        if name == "STEPPER_MICROSTEPS" or name in STEPPER_MS:
            mode = self.defines.get("STEPPER_MODE", "").upper()
            if mode != "MICRO":
                raise PErr(f"#DEFINE {name} requires '#DEFINE STEPPER_MODE MICRO' first", *loc)
        if name in ("MODBUS_DE", "MODBUS_RE"):
            try:
                parse_pin(val)
            except ValueError as e:
                raise PErr(f"#DEFINE {name} {val}: {e}", *loc)
            if val in ("PA9", "PA10"):
                raise PErr(f"#DEFINE {name} {val}: PA9/PA10 are USART1 TX/RX "
                           f"(the ModbusRTU channel) — the RS-485 direction pin "
                           f"cannot occupy them", *loc)
            if name == "MODBUS_DE":
                self.modbus_de = val
            else:
                self.modbus_re = val
        if name == "MODBUS_TIMEOUT_MS":
            try:
                n = int(val, 0)
            except ValueError:
                raise PErr(f"#DEFINE MODBUS_TIMEOUT_MS must be numeric, got '{val}'", *loc)
            if not 1 <= n <= 60000:
                raise PErr(f"#DEFINE MODBUS_TIMEOUT_MS must be 1..60000 ms, got {n}", *loc)
            self.modbus_timeout_ms = n
        if name == "MODBUS_RETRIES":
            try:
                n = int(val, 0)
            except ValueError:
                raise PErr(f"#DEFINE MODBUS_RETRIES must be numeric, got '{val}'", *loc)
            if not 0 <= n <= 10:
                raise PErr(f"#DEFINE MODBUS_RETRIES must be 0..10, got {n}", *loc)
            self.modbus_retries = n
        if name == "MODBUS_BAUD":
            try:
                n = int(val, 0)
            except ValueError:
                raise PErr(f"#DEFINE MODBUS_BAUD must be numeric, got '{val}'", *loc)
            if n not in (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200):
                raise PErr("#DEFINE MODBUS_BAUD must be one of "
                           "1200/2400/4800/9600/19200/38400/57600/115200", *loc)
            self.modbus_baud_default = n
        # ---- G4: external LSE for precision RTC ----
        if name == "RTC_LSE":
            if val.upper() not in ("1", "ON", "TRUE"):
                raise PErr("#DEFINE RTC_LSE must be 1/ON/TRUE", *loc)
            self.rtc_use_lse = True

    def resolve(self, p):
        return self.defines.get(p, p)

    def p_dim(self):
        self.eat(TT.KW, "DIM")
        nt = self.eat(TT.ID)
        name = nt.v.upper()
        self._check_ident(name, nt)
        if name in self.consts:
            raise PErr(f"'{name}' is already a CONST and cannot be DIMmed",
                       nt.line, nt.col)
        self.eat(TT.KW, "AS")
        tt = self.eat(TT.KW)
        if tt.v not in ("BYTE", "WORD", "LONG", "FLOAT", "STRING"):
            raise PErr(f"bad type '{tt.v}'", tt.line, tt.col)
        self.vars[name] = tt.v
        self.to_nl()
        return NDim(name, tt.v)

    def p_const(self):
        self.eat(TT.KW, "CONST")
        nt = self.eat(TT.ID)
        name = nt.v.upper()
        self._check_ident(name, nt)
        if name in self.vars and name not in self.consts:
            raise PErr(f"'{name}' is already declared as {self.vars[name]} "
                       f"and cannot be a CONST", nt.line, nt.col)
        if name in self.consts:
            raise PErr(f"double declaration of CONST '{name}'", nt.line, nt.col)
        self.eat(TT.OP, "=")
        val = self.expr()
        self.vars[name] = "CONST"
        self.consts[name] = val
        self.to_nl()
        return NConst(name, val)

    def p_assign(self):
        nt = self.eat(TT.ID)
        name = nt.v.upper()
        self._check_ident(name, nt)
        self.eat(TT.OP, "=")
        val = self.expr()
        if name in self.consts:
            raise PErr(f"cannot assign to CONST '{name}'", nt.line, nt.col)
        if name not in self.vars:
            if self.explicit:
                raise PErr(f"undeclared variable '{name}'", nt.line, nt.col)
            self.vars[name] = "WORD"
        self.to_nl()
        return NAssign(name, val)

    def p_print(self):
        self.eat(TT.KW, "PRINT")
        items = []
        if not self.at_end():
            items.append(self.expr())
            while self.pk().t == TT.COMMA:
                self.adv()
                items.append(self.expr())
        self.to_nl()
        return NPrint(items, self.lcd_pins is not None)

    def p_serprint(self):
        self.eat(TT.KW, "SERPRINT")
        items = []
        if not self.at_end():
            items.append(self.expr())
            while self.pk().t == TT.COMMA:
                self.adv()
                items.append(self.expr())
        self.to_nl()
        return NPrint(items, False)

    def p_cls(self):
        self.eat(TT.KW, "CLS")
        self.to_nl()
        return NCls("LCD" if self.lcd_pins else "NONE")

    def p_locate(self):
        self.eat(TT.KW, "LOCATE")
        c = self.expr()
        self.eat(TT.COMMA)
        r = self.expr()
        self.to_nl()
        return NLocate(c, r)

    def p_wait(self):
        self.eat(TT.KW, "WAIT")
        val = self.expr()
        ut = self.eat(TT.ID) if self.pk().t == TT.ID else self.eat(TT.KW)
        unit = ut.v.upper()
        if unit not in ("MS", "US", "S"):
            raise PErr(f"WAIT unit must be MS/US/S, got '{unit}'", ut.line, ut.col)
        self.to_nl()
        return NWait(val, unit)

    def p_gpio(self):
        """HIGH / LOW / SET / DIR / TOGGLE pin [state|direction]

        I2: DIR pin IN [PULL_UP|PULL_DOWN|NONE]
          bare IN  = PULL_UP (backward compatible with v9.47..v9.52)
          PULL_UP  idle high, switch to GND
          PULL_DOWN idle low, switch to VCC
          NONE     floating, external resistor required
        pull_type is ignored for outputs.
        """
        ot = self.adv()
        op = ot.v
        pt = self.eat(TT.ID)
        pin_s = self.resolve(pt.v.upper())
        try:
            port, pin_n = parse_pin(pin_s)
        except ValueError as e:
            raise PErr(str(e), pt.line, pt.col)
        state = 1
        pull_type = "PULL_UP"
        if op == "SET":
            if self.at_end():
                state = 1
            else:
                st = self.pk()
                if st.t == TT.KW and st.v in ("ON", "HIGH", "TRUE"):
                    self.adv()
                    state = 1
                elif st.t == TT.KW and st.v in ("OFF", "LOW", "FALSE"):
                    self.adv()
                    state = 0
                elif st.t == TT.NUM:
                    self.adv()
                    state = 1 if int(st.v, 0) != 0 else 0
                elif st.t == TT.ID and st.v.upper() in ("ON", "HIGH", "TRUE"):
                    self.adv()
                    state = 1
                elif st.t == TT.ID and st.v.upper() in ("OFF", "LOW", "FALSE"):
                    self.adv()
                    state = 0
                else:
                    raise PErr(f"SET state must be ON/OFF/HIGH/LOW/TRUE/FALSE/1/0, got '{st.v}'",
                               st.line, st.col)
        elif op == "DIR":
            if not self.at_end():
                dt = self.pk()
                if dt.t in (TT.KW, TT.ID) and dt.v.upper() in ("OUT", "IN"):
                    self.adv()
                    if dt.v.upper() == "IN":
                        op = "DIR_IN"
                        # ---- I2: optional pull configuration ----
                        if not self.at_end():
                            pt2 = self.pk()
                            if pt2.t == TT.KW and pt2.v in ("PULL_UP", "PULL_DOWN", "NONE"):
                                self.adv()
                                pull_type = pt2.v
                        self.gpio_pulls[pin_s] = pull_type
        elif op == "LOW":
            state = 0
        elif op == "TOGGLE":
            state = 2
        role = "IN" if op == "DIR_IN" else "OUT"
        prev = self.used_pins.get(pin_s)
        if prev == "ADC" and role == "OUT":
            raise PErr(f"{pin_s} already used as ADC input", pt.line, pt.col)
        if prev == "IN" and role == "OUT":
            raise PErr(f"{pin_s} was declared DIR IN — cannot also drive it OUT",
                       pt.line, pt.col)
        if prev == "OUT" and role == "IN":
            raise PErr(f"{pin_s} is already driven OUT — cannot declare DIR IN",
                       pt.line, pt.col)
        self.used_pins[pin_s] = role
        self.to_nl()
        return NGpio(op, pin_s, port, pin_n, state, pull_type)

    def p_if(self):
        self.eat(TT.KW, "IF")
        cond = self.expr()
        if self.pk().t == TT.KW and self.pk().v == "THEN":
            self.adv()
        self.skip_nl()
        body = self.block(("ELSE", "ELSEIF", "END", "ENDIF"))
        elseifs = []
        while self.pk().t == TT.KW and self.pk().v == "ELSEIF":
            self.adv()
            c2 = self.expr()
            if self.pk().t == TT.KW and self.pk().v == "THEN":
                self.adv()
            self.skip_nl()
            elseifs.append((c2, self.block(("ELSE", "ELSEIF", "END", "ENDIF"))))
        elseb = []
        if self.pk().t == TT.KW and self.pk().v == "ELSE":
            self.adv()
            self.skip_nl()
            elseb = self.block(("END", "ENDIF"))
        if self.pk().t == TT.KW and self.pk().v == "END":
            self.adv()
            if self.pk().t == TT.KW and self.pk().v == "IF":
                self.adv()
        elif self.pk().t == TT.KW and self.pk().v == "ENDIF":
            self.adv()
        self.to_nl()
        return NIf(cond, body, elseifs, elseb)

    def p_for(self):
        self.eat(TT.KW, "FOR")
        vt = self.eat(TT.ID)
        var = vt.v.upper()
        self._check_ident(var, vt)
        self.eat(TT.OP, "=")
        start = self.expr()
        self.eat(TT.KW, "TO")
        end = self.expr()
        step = NNum(1)
        if self.pk().t == TT.KW and self.pk().v == "STEP":
            self.adv()
            step = self.expr()
        # ---- E8: recognise FLOAT-typed variables, not just float literals ----
        def _isf(x):
            if isinstance(x, NNum) and isinstance(x.v, float):
                return True
            if isinstance(x, NVar) and self.vars.get(x.name) == "FLOAT":
                return True
            return False
        fractional = _isf(start) or _isf(end) or _isf(step)
        if var not in self.vars:
            self.vars[var] = "FLOAT" if fractional else "LONG"
        elif fractional and self.vars[var] in ("BYTE", "WORD", "LONG"):
            self.errors.append(str(PErr(
                f"FOR '{var}' has fractional bounds but '{var}' is "
                f"{self.vars[var]}. DIM {var} AS FLOAT, or use integer bounds.",
                vt.line, vt.col)))
        self.skip_nl()
        body = self.block(("NEXT",))
        self.eat(TT.KW, "NEXT")
        if self.pk().t == TT.ID and self.pk().v.upper() == var:
            self.adv()
        self.to_nl()
        return NFor(var, start, end, step, body)

    def p_do(self):
        self.eat(TT.KW, "DO")
        self.skip_nl()
        body = self.block(("LOOP",))
        self.eat(TT.KW, "LOOP")
        if self.pk().t == TT.KW and self.pk().v in ("WHILE", "UNTIL"):
            kind = self.adv().v
            cond = self.expr()
            self.to_nl()
            return NDo(body, cond, kind)
        self.to_nl()
        return NDo(body, None, "INFINITE")

    def p_select(self):
        self.eat(TT.KW, "SELECT")
        e = self.expr()
        self.skip_nl()
        cases = []
        elseb = []
        while True:
            self.skip_nl()
            if self.pk().t == TT.KW and self.pk().v == "CASE":
                self.adv()
                vals = [self.expr()]
                while self.pk().t == TT.COMMA:
                    self.adv()
                    vals.append(self.expr())
                self.skip_nl()
                cases.append((vals, self.block(("CASE", "END", "SELECT"))))
            else:
                break
        if self.pk().t == TT.KW and self.pk().v == "END":
            self.adv()
            if self.pk().t == TT.KW and self.pk().v == "SELECT":
                self.adv()
        self.to_nl()
        return NSelect(e, cases, elseb)

    def block(self, stops):
        out = []
        while True:
            self.skip_nl()
            if self.pk().t == TT.EOF_:
                break
            if self.pk().t == TT.KW and self.pk().v in stops:
                break
            try:
                s = self.stmt()
                if s is not None:
                    out.append(s)
            except PErr as e:
                self.errors.append(str(e))
                while self.pk().t not in (TT.NL, TT.EOF_):
                    self.adv()
        return out

    def p_sub(self):
        self.eat(TT.KW, "SUB")
        nt = self.eat(TT.ID)
        name = nt.v.upper()
        self._check_ident(name, nt)
        params = []
        if self.pk().t == TT.LP:
            self.adv()
            while self.pk().t != TT.RP:
                pt = self.eat(TT.ID)
                pn = pt.v.upper()
                self._check_ident(pn, pt)
                self.eat(TT.KW, "AS")
                pty = self.eat(TT.KW).v
                params.append((pn, pty))
                if self.pk().t == TT.COMMA:
                    self.adv()
            self.eat(TT.RP)
        self.skip_nl()
        body = self.block(("END",))
        self.eat(TT.KW, "END")
        self.eat(TT.KW, "SUB")
        self.to_nl()
        ns = NSub(name, params, body)
        self.subs[name] = ns
        return ns

    def p_func(self):
        self.eat(TT.KW, "FUNCTION")
        nt = self.eat(TT.ID)
        name = nt.v.upper()
        self._check_ident(name, nt)
        params = []
        if self.pk().t == TT.LP:
            self.adv()
            while self.pk().t != TT.RP:
                pt = self.eat(TT.ID)
                pn = pt.v.upper()
                self._check_ident(pn, pt)
                self.eat(TT.KW, "AS")
                pty = self.eat(TT.KW).v
                params.append((pn, pty))
                if self.pk().t == TT.COMMA:
                    self.adv()
            self.eat(TT.RP)
        self.eat(TT.KW, "AS")
        ret = self.eat(TT.KW).v
        self.skip_nl()
        body = self.block(("END",))
        self.eat(TT.KW, "END")
        self.eat(TT.KW, "FUNCTION")
        self.to_nl()
        nf = NFunc(name, params, ret, body)
        self.funcs[name] = nf
        return nf

    def p_call(self):
        self.eat(TT.KW, "CALL")
        name = self.eat(TT.ID).v.upper()
        args = []
        if self.pk().t == TT.LP:
            self.adv()
            while self.pk().t != TT.RP:
                args.append(self.expr())
                if self.pk().t == TT.COMMA:
                    self.adv()
            self.eat(TT.RP)
        self.to_nl()
        return NCallStmt(name, args)

    def p_return(self):
        self.eat(TT.KW, "RETURN")
        val = None if self.at_end() else self.expr()
        self.to_nl()
        return NReturn(val)

    def p_pidsetup(self):
        self.eat(TT.KW, "PIDSETUP")
        kp = self.expr()
        self.eat(TT.COMMA)
        ki = self.expr()
        self.eat(TT.COMMA)
        kd = self.expr()
        self.eat(TT.COMMA)
        sp = self.expr()
        pv = None
        if self.pk().t == TT.COMMA:
            self.adv()
            pv = self.expr()
        self.to_nl()
        return NPidSetup(kp, ki, kd, sp, pv)

    def p_pidpv(self):
        self.eat(TT.KW, "PIDPV")
        v = self.expr()
        self.to_nl()
        return NPidPV(v)

    def p_pidcompute(self):
        self.eat(TT.KW, "PIDCOMPUTE")
        inst = int(self.adv().v) if self.pk().t == TT.NUM else 1
        self.to_nl()
        return NPidCompute(inst)

    def p_pidauto(self):
        self.eat(TT.KW, "PIDAUTO")
        self.to_nl()
        return NPidAuto()

    def p_pidman(self):
        self.eat(TT.KW, "PIDMAN")
        self.to_nl()
        return NPidMan()

    def p_pidmanout(self):
        self.eat(TT.KW, "PIDMANOUT")
        v = self.expr()
        self.to_nl()
        return NPidManOut(v)

    def p_pidsp(self):
        self.eat(TT.KW, "PIDSP")
        v = self.expr()
        self.to_nl()
        return NPidSP(v)

    def p_pidgains(self):
        self.eat(TT.KW, "PIDGAINS")
        kp = self.expr()
        self.eat(TT.COMMA)
        ki = self.expr()
        self.eat(TT.COMMA)
        kd = self.expr()
        self.to_nl()
        return NPidGains(kp, ki, kd)

    def p_proto(self, cmd):
        self.eat(TT.KW, cmd)
        args = []
        if not self.at_end():
            args.append(self.expr())
            while self.pk().t == TT.COMMA:
                self.adv()
                args.append(self.expr())
        lo, hi = PROTO_ARITY.get(cmd, (0, 99))
        if not (lo <= len(args) <= hi):
            tk = self.pk()
            if lo == hi:
                msg = f"{cmd} expects {lo} argument(s), got {len(args)}"
            else:
                msg = f"{cmd} expects {lo}..{hi} arguments, got {len(args)}"
            raise PErr(msg, tk.line, tk.col)
        if cmd == "MODBUSRTUSLAVE":
            if args and isinstance(args[0], NNum):
                sid = int(args[0].v)
                if not 1 <= sid <= 247:
                    tk = self.pk()
                    raise PErr(f"Modbus slave address must be 1..247, got {sid}",
                               tk.line, tk.col)
                self.modbus_slave = sid
            else:
                self.modbus_slave = 1
        self.to_nl()
        return NProto(cmd, args)

    def p_uartinit(self):
        self.eat(TT.KW, "UARTINIT")
        uid = self.eat(TT.ID).v.upper()
        self.eat(TT.COMMA)
        baud = self.expr()
        self.uart_cfg[uid] = 1
        if isinstance(baud, NNum) and isinstance(baud.v, int) and baud.v > 0:
            self.uart_baud[uid] = baud.v
            if uid == "USART1":
                self.modbus_baud_default = baud.v
        self.to_nl()
        return NUartInit(uid, baud)

    def p_spiinit(self):
        self.eat(TT.KW, "SPIINIT")
        sid = self.eat(TT.ID).v.upper()
        self.eat(TT.COMMA)
        mode = int(self.eat(TT.NUM).v)
        self.eat(TT.COMMA)
        mhz = self.expr()
        if mode not in (0, 1, 2, 3):
            raise PErr(f"SPI mode 0..3, got {mode}", self.pk().line, self.pk().col)
        self.spi_cfg[sid] = mode
        self.to_nl()
        return NSpiInit(sid, mode, mhz)

    def p_i2cinit(self):
        self.eat(TT.KW, "I2CINIT")
        iid = self.eat(TT.ID).v.upper()
        self.eat(TT.COMMA)
        khz = self.expr()
        self.i2c_cfg[iid] = 1
        self.to_nl()
        return NI2cInit(iid, khz)

    def p_pixel(self):
        self.eat(TT.KW, "PIXEL")
        x = self.expr()
        self.eat(TT.COMMA)
        y = self.expr()
        self.eat(TT.COMMA)
        c = self.expr()
        self.to_nl()
        return NGPixel(x, y, c)

    def p_line(self):
        self.eat(TT.KW, "LINE")
        a = self.expr()
        self.eat(TT.COMMA)
        b = self.expr()
        self.eat(TT.COMMA)
        c = self.expr()
        self.eat(TT.COMMA)
        d = self.expr()
        self.eat(TT.COMMA)
        e = self.expr()
        self.to_nl()
        return NGLine(a, b, c, d, e)

    def p_circle(self):
        self.eat(TT.KW, "CIRCLE")
        a = self.expr()
        self.eat(TT.COMMA)
        b = self.expr()
        self.eat(TT.COMMA)
        c = self.expr()
        self.eat(TT.COMMA)
        d = self.expr()
        self.to_nl()
        return NGCircle(a, b, c, d)

    def p_box(self):
        self.eat(TT.KW, "BOX")
        a = self.expr()
        self.eat(TT.COMMA)
        b = self.expr()
        self.eat(TT.COMMA)
        c = self.expr()
        self.eat(TT.COMMA)
        d = self.expr()
        self.eat(TT.COMMA)
        e = self.expr()
        self.to_nl()
        return NGBox(a, b, c, d, e)

    def p_glcdprint(self):
        self.eat(TT.KW, "GLCDPRINT")
        t = self.expr()
        self.to_nl()
        return NGPrint(t)

    def p_glcdlocate(self):
        self.eat(TT.KW, "GLCDLOCATE")
        x = self.expr()
        self.eat(TT.COMMA)
        y = self.expr()
        self.to_nl()
        return NGLocate(x, y)

    def p_pwminit(self):
        self.eat(TT.KW, "PWMINIT")
        tim = self.eat(TT.ID).v.upper()
        self.eat(TT.COMMA)
        ch = int(self.eat(TT.NUM).v)
        self.eat(TT.COMMA)
        hz = self.expr()
        self.to_nl()
        return NPwmInit(tim, ch, hz)

    def p_pwmset(self):
        self.eat(TT.KW, "PWMSET")
        tim = self.eat(TT.ID).v.upper()
        self.eat(TT.COMMA)
        ch = int(self.eat(TT.NUM).v)
        self.eat(TT.COMMA)
        duty = self.expr()
        self.to_nl()
        return NPwmSet(tim, ch, duty)

    def p_enint(self):
        self.eat(TT.KW, "ENABLE")
        self.eat(TT.KW, "INTERRUPTS")
        self.int_enabled = True
        self.to_nl()
        return NEnableInt()

    def p_disint(self):
        self.eat(TT.KW, "DISABLE")
        self.eat(TT.KW, "INTERRUPTS")
        self.int_enabled = False
        self.to_nl()
        return NDisableInt()

    def p_onint(self):
        self.eat(TT.KW, "ON")
        self.eat(TT.KW, "INTERRUPT")
        st = self.eat(TT.ID)
        src = self.resolve(st.v.upper())
        mcu = MCUS.get(self.chip or "STM32F103C8")
        if not valid_irq(src, mcu):
            raise PErr(f"interrupt source '{src}' unavailable on {mcu.name}", st.line, st.col)
        self.eat(TT.KW, "CALL")
        handler = self.eat(TT.ID).v.upper()
        prio = 0
        if self.pk().t == TT.KW and self.pk().v == "PRIORITY":
            self.adv()
            prio = int(self.eat(TT.NUM).v)
            if not 0 <= prio <= 15:
                raise PErr(f"PRIORITY 0..15, got {prio}", st.line, st.col)
        self.irqs[src] = (handler, prio)
        self.to_nl()
        return NOnInt(src, handler, prio)

    def p_wdgen(self):
        self.eat(TT.KW, "WATCHDOG_ENABLE")
        ms = self.expr()
        self.wdg_used = True
        self.to_nl()
        return NWdgEn(ms)

    def p_rtcset(self):
        self.eat(TT.KW, "RTC_SET_TIME")
        h = self.expr()
        self.eat(TT.COMMA)
        m = self.expr()
        self.eat(TT.COMMA)
        s = self.expr()
        self.rtc_used = True
        self.to_nl()
        return NRtcSet(h, m, s)

    def p_rtcget(self):
        self.eat(TT.KW, "RTC_GET_TIME")
        ht = self.eat(TT.ID)
        hv = ht.v.upper()
        self._check_ident(hv, ht)
        self.eat(TT.COMMA)
        mt = self.eat(TT.ID)
        mv = mt.v.upper()
        self._check_ident(mv, mt)
        self.eat(TT.COMMA)
        stt = self.eat(TT.ID)
        sv = stt.v.upper()
        self._check_ident(sv, stt)
        for v in (hv, mv, sv):
            if v not in self.vars:
                if self.explicit:
                    raise PErr(f"undeclared variable '{v}'", self.pk().line, self.pk().col)
                self.vars[v] = "BYTE"
        self.rtc_used = True
        self.to_nl()
        return NRtcGet(hv, mv, sv)

    def p_stepcw(self):
        self.eat(TT.KW, "STEPCW")
        steps = self.expr()
        self.eat(TT.COMMA)
        speed = self.expr()
        self.stepper_used = True
        self.to_nl()
        return NStepCW(steps, speed)

    def p_stepccw(self):
        self.eat(TT.KW, "STEPCCW")
        steps = self.expr()
        self.eat(TT.COMMA)
        speed = self.expr()
        self.stepper_used = True
        self.to_nl()
        return NStepCCW(steps, speed)

    def p_stepmode(self):
        self.eat(TT.KW, "STEPMODE")
        mt = self.pk()
        if mt.t == TT.KW and mt.v in STEPPER_MODES:
            self.adv()
            mode = mt.v
        else:
            mt = self.eat(TT.ID)
            mode = mt.v.upper()
        if mode not in STEPPER_MODES:
            raise PErr(f"STEPMODE must be FULL/HALF/MICRO, got '{mode}'", mt.line, mt.col)
        if mode == "MICRO" and not self.stepper_mode_define:
            raise PErr("STEPMODE MICRO requires '#DEFINE STEPPER_MODE MICRO' in the header",
                       mt.line, mt.col)
        if self.stepper_mode_define and mode != self.stepper_mode_define:
            raise PErr(f"STEPMODE {mode} contradicts '#DEFINE STEPPER_MODE {self.stepper_mode_define}'",
                       mt.line, mt.col)
        self.stepper_used = True
        self.to_nl()
        return NStepMode(mode)

    def p_epwrite(self):
        self.eat(TT.KW, "EPWRITE")
        addr = self.expr()
        self.eat(TT.COMMA)
        val = self.expr()
        self.ep_used = True
        self.to_nl()
        return NEPWrite(addr, val)

    def p_epread(self):
        self.eat(TT.KW, "EPREAD")
        addr = self.expr()
        self.eat(TT.COMMA)
        dt = self.eat(TT.ID)
        dest = dt.v.upper()
        self._check_ident(dest, dt)
        if dest not in self.vars:
            if self.explicit:
                raise PErr(f"undeclared variable '{dest}'", dt.line, dt.col)
            self.vars[dest] = "BYTE"
        self.ep_used = True
        self.to_nl()
        return NEPRead(addr, dest)

    def p_servo(self):
        self.eat(TT.KW, "SERVO")
        pt = self.eat(TT.ID)
        pin = self.resolve(pt.v.upper())
        try:
            parse_pin(pin)
        except ValueError as e:
            raise PErr(str(e), pt.line, pt.col)
        mcu = MCUS.get(self.chip or "STM32F103C8")
        tmap = timer_pin_map(mcu)
        if pin not in tmap:
            raise PErr(f"SERVO needs a timer-capable pin on {mcu.name}. "
                       f"Valid: {', '.join(sorted(tmap))}", pt.line, pt.col)
        if pin in self.pulsout_pins:
            raise PErr(f"{pin} is already a PULSOUT pin — cannot also SERVO it",
                       pt.line, pt.col)
        self.eat(TT.COMMA)
        angle = self.expr()
        self.servo_pins.add(pin)
        self.to_nl()
        return NServo(pin, angle)

    def p_pulsout(self):
        self.eat(TT.KW, "PULSOUT")
        pt = self.eat(TT.ID)
        pin = self.resolve(pt.v.upper())
        try:
            parse_pin(pin)
        except ValueError as e:
            raise PErr(str(e), pt.line, pt.col)
        if pin in self.servo_pins:
            raise PErr(f"{pin} is already a SERVO output — cannot also PULSOUT it",
                       pt.line, pt.col)
        self.eat(TT.COMMA)
        us = self.expr()
        self.pulsout_pins.add(pin)
        self.to_nl()
        return NPulsOut(pin, us)

    def p_ledmatrix(self):
        self.eat(TT.KW, "LEDMATRIX")
        r = self.expr()
        self.eat(TT.COMMA)
        c = self.expr()
        self.eat(TT.COMMA)
        s = self.expr()
        self.ledmatrix_used = True
        self.to_nl()
        return NLedMatrix(r, c, s)

    def p_sevenseg(self):
        self.eat(TT.KW, "SEVENSEG")
        d = self.expr()
        self.eat(TT.COMMA)
        v = self.expr()
        self.sevenseg_used = True
        self.to_nl()
        return NSevenSeg(d, v)

    def p_scope(self):
        self.eat(TT.KW, "SCOPE")
        ch = self.expr()
        self.eat(TT.COMMA)
        v = self.expr()
        self.scope_used = True
        self.to_nl()
        return NScope(ch, v)

    def p_logic(self):
        self.eat(TT.KW, "LOGIC")
        ch = self.expr()
        self.eat(TT.COMMA)
        v = self.expr()
        self.logic_used = True
        self.to_nl()
        return NLogic(ch, v)

    # ========================================================================
    # F1 / F2 / F5 / F7 parser methods
    # ========================================================================
    def p_spics(self):
        """F1: SPICS pin, state — explicit SPI chip-select control."""
        self.eat(TT.KW, "SPICS")
        pt = self.eat(TT.ID)
        pin = self.resolve(pt.v.upper())
        try:
            parse_pin(pin)
        except ValueError as e:
            raise PErr(str(e), pt.line, pt.col)
        self.eat(TT.COMMA)
        st = self.pk()
        if st.t == TT.KW and st.v in ("ON", "HIGH", "TRUE"):
            self.adv(); state = NNum(1)
        elif st.t == TT.KW and st.v in ("OFF", "LOW", "FALSE"):
            self.adv(); state = NNum(0)
        elif st.t == TT.NUM:
            self.adv(); state = NNum(int(st.v, 0))
        else:
            state = self.expr()
        self.spi_cs_pins.add(pin)
        self.to_nl()
        return NSpics(pin, state)

    def p_i2csel(self):
        """F2: I2CSEL instance — switch the active I2C bus."""
        self.eat(TT.KW, "I2CSEL")
        inst = self.eat(TT.ID).v.upper()
        mcu = MCUS.get(self.chip or "STM32F103C8")
        if inst not in mcu.i2cs:
            raise PErr(f"{inst} not available on {mcu.name}",
                       self.pk().line, self.pk().col)
        self.i2c_cfg[inst] = 1
        self.to_nl()
        return NI2cSel(inst)

    def p_epflush(self):
        """F5: EPFLUSH — commit the buffered EPWrite cache to flash."""
        self.eat(TT.KW, "EPFLUSH")
        self.ep_used = True
        self.to_nl()
        return NEPFlush()

    def p_clktrim(self):
        """F7: CLOCK_TRIM value — runtime HSI trim."""
        self.eat(TT.KW, "CLOCK_TRIM")
        val = self.expr()
        self.to_nl()
        return NClockTrim(val)

    # ========================================================================
    # G3 / H1 parser methods
    # ========================================================================
    def p_rtcsetdate(self):
        """G3: RTC_SET_DATE day, month, year."""
        self.eat(TT.KW, "RTC_SET_DATE")
        day = self.expr()
        self.eat(TT.COMMA)
        month = self.expr()
        self.eat(TT.COMMA)
        year = self.expr()
        self.rtc_used = True
        self.to_nl()
        return NRtcSetDate(day, month, year)

    def p_pidautotune(self):
        """H1: PIDAUTOTUNE amplitude — start ZN relay-feedback autotune.

        Setting pid_autotune_used is what causes rt_pid to emit the
        pid_mode==2 branch and rt_pid_autotune to be generated (V4a/V4b).
        """
        self.eat(TT.KW, "PIDAUTOTUNE")
        amp = self.expr()
        self.pid_autotune_used = True
        self.to_nl()
        return NPidAutotune(amp)
# ============================================================================
# SECTION 6 — CODE GENERATOR
# ============================================================================
FONT5X7 = """static const uint8_t font5x7[95][5] = {
{0x00,0x00,0x00,0x00,0x00},{0x00,0x00,0x5F,0x00,0x00},{0x00,0x07,0x00,0x07,0x00},
{0x14,0x7F,0x14,0x7F,0x14},{0x24,0x2A,0x7F,0x2A,0x12},{0x23,0x13,0x08,0x64,0x62},
{0x36,0x49,0x55,0x22,0x50},{0x00,0x05,0x03,0x00,0x00},{0x00,0x1C,0x22,0x41,0x00},
{0x00,0x41,0x22,0x1C,0x00},{0x08,0x2A,0x1C,0x2A,0x08},{0x08,0x08,0x3E,0x08,0x08},
{0x00,0x50,0x30,0x00,0x00},{0x08,0x08,0x08,0x08,0x08},{0x00,0x60,0x60,0x00,0x00},
{0x20,0x10,0x08,0x04,0x02},{0x3E,0x51,0x49,0x45,0x3E},{0x00,0x42,0x7F,0x40,0x00},
{0x72,0x49,0x49,0x49,0x46},{0x21,0x41,0x45,0x4B,0x31},{0x18,0x14,0x12,0x7F,0x10},
{0x27,0x45,0x45,0x45,0x39},{0x3C,0x4A,0x49,0x49,0x30},{0x01,0x71,0x09,0x05,0x03},
{0x36,0x49,0x49,0x49,0x36},{0x06,0x49,0x49,0x29,0x1E},{0x00,0x36,0x36,0x00,0x00},
{0x00,0x56,0x36,0x00,0x00},{0x00,0x08,0x14,0x22,0x41},{0x14,0x14,0x14,0x14,0x14},
{0x41,0x22,0x14,0x08,0x00},{0x02,0x01,0x51,0x09,0x06},{0x32,0x49,0x79,0x41,0x3E},
{0x7E,0x11,0x11,0x11,0x7E},{0x7F,0x49,0x49,0x49,0x36},{0x3E,0x41,0x41,0x41,0x22},
{0x7F,0x41,0x41,0x22,0x1C},{0x7F,0x49,0x49,0x49,0x41},{0x7F,0x09,0x09,0x01,0x01},
{0x3E,0x41,0x41,0x51,0x32},{0x7F,0x08,0x08,0x08,0x7F},{0x00,0x41,0x7F,0x41,0x00},
{0x20,0x40,0x41,0x3F,0x01},{0x7F,0x08,0x14,0x22,0x41},{0x7F,0x40,0x40,0x40,0x40},
{0x7F,0x02,0x04,0x02,0x7F},{0x7F,0x04,0x08,0x10,0x7F},{0x3E,0x41,0x41,0x41,0x3E},
{0x7F,0x09,0x09,0x09,0x06},{0x3E,0x41,0x51,0x21,0x5E},{0x7F,0x09,0x19,0x29,0x46},
{0x26,0x49,0x49,0x49,0x32},{0x01,0x01,0x7F,0x01,0x01},{0x3F,0x40,0x40,0x40,0x3F},
{0x1F,0x20,0x40,0x20,0x1F},{0x7F,0x20,0x18,0x20,0x7F},{0x63,0x14,0x08,0x14,0x63},
{0x03,0x04,0x78,0x04,0x03},{0x61,0x51,0x49,0x45,0x43},{0x00,0x00,0x7F,0x41,0x41},
{0x02,0x04,0x08,0x10,0x20},{0x41,0x41,0x7F,0x00,0x00},{0x04,0x02,0x01,0x02,0x04},
{0x40,0x40,0x40,0x40,0x40},{0x00,0x01,0x02,0x04,0x00},{0x20,0x54,0x54,0x54,0x78},
{0x7F,0x48,0x44,0x44,0x38},{0x38,0x44,0x44,0x44,0x20},{0x38,0x44,0x44,0x48,0x7F},
{0x38,0x54,0x54,0x54,0x18},{0x08,0x7E,0x09,0x01,0x02},{0x08,0x14,0x54,0x54,0x3C},
{0x7F,0x08,0x04,0x04,0x78},{0x00,0x44,0x7D,0x40,0x00},{0x20,0x40,0x44,0x3D,0x00},
{0x00,0x7F,0x10,0x28,0x44},{0x00,0x41,0x7F,0x40,0x00},{0x7C,0x04,0x18,0x04,0x78},
{0x7C,0x08,0x04,0x04,0x78},{0x38,0x44,0x44,0x44,0x38},{0x7C,0x14,0x14,0x14,0x08},
{0x08,0x14,0x14,0x18,0x7C},{0x7C,0x08,0x04,0x04,0x08},{0x48,0x54,0x54,0x54,0x20},
{0x04,0x3F,0x44,0x40,0x20},{0x3C,0x40,0x40,0x20,0x7C},{0x1C,0x20,0x40,0x20,0x1C},
{0x3C,0x40,0x30,0x40,0x3C},{0x44,0x28,0x10,0x28,0x44},{0x0C,0x50,0x50,0x50,0x3C},
{0x44,0x64,0x54,0x4C,0x44},{0x00,0x08,0x36,0x41,0x00},{0x00,0x00,0x7F,0x00,0x00},
{0x00,0x41,0x36,0x08,0x00},{0x08,0x08,0x2A,0x1C,0x08}};"""
SEVEN_SEG_TABLE = """static const uint8_t seg7[16] = {
0x3F,0x06,0x5B,0x4F,0x66,0x6D,0x7D,0x07,0x7F,0x6F,0x77,0x7C,0x39,0x5E,0x79,0x71};"""

# ---- D10: channel-to-pin map, emitted natively ----
ADC_PINS: Dict[int, Tuple[str, int]] = {}
for _i in range(8):
    ADC_PINS[_i] = ("A", _i)
ADC_PINS[8] = ("B", 0)
ADC_PINS[9] = ("B", 1)
for _i in range(10, 16):
    ADC_PINS[_i] = ("C", _i - 10)

def const_literal(n) -> Optional[Any]:
    """Fold a sign-wrapped numeric literal to a Python value, else None."""
    if isinstance(n, NNum):
        return n.v
    if isinstance(n, NUna) and isinstance(n.a, NNum):
        if n.op == "-":
            return -n.a.v
        if n.op == "+":
            return n.a.v
    return None

class Codegen:
    def __init__(self, P: Parser, sim: bool = False):
        self.P = P
        self.L: List[str] = []
        self.ind = 0
        self.feat: Set[str] = set()
        self.sim = sim
        self.auto_out: Set[str] = set()
        self.auto_in: Set[str] = set()

    def em(self, s=""):
        self.L.append("    " * self.ind + s)

    def inc(self):
        self.ind += 1

    def dec(self):
        self.ind -= 1

    def prescan(self):
        if not self.P.program:
            return
        for s in self.P.program.stmts:
            self._scan(s)
        for sub in self.P.subs.values():
            for s in sub.body:
                self._scan(s)
        for fn in self.P.funcs.values():
            for s in fn.body:
                self._scan(s)
        if self.P.keypad_pins:
            self.feat.add("keypad")
            for k, v in self.P.keypad_pins.items():
                if k in KEYPAD_ROWS:
                    self.auto_out.add(v)
                else:
                    self.auto_in.add(v)
        if self.P.stepper_pins:
            self.feat.add("stepper")
            for v in self.P.stepper_pins.values():
                self.auto_out.add(v)
        for v in self.P.stepper_ms_pins.values():
            self.auto_out.add(v)
        for v in self.P.servo_pins:
            self.auto_out.add(v)
        for v in self.P.pulsout_pins:
            self.auto_out.add(v)
        if self.P.lcd_pins:
            for v in self.P.lcd_pins.values():
                self.auto_out.add(v)
        if self.P.glcd_cfg:
            for v in self.P.glcd_cfg["pins"].values():
                self.auto_out.add(v)
        # ---- F1: SPICS pins are explicit outputs ----
        for v in self.P.spi_cs_pins:
            self.auto_out.add(v)
        # ---- RS-485 direction pins are GPIO outputs ----
        if "modbus" in self.feat:
            if self.P.modbus_de:
                self.auto_out.add(self.P.modbus_de)
            if self.P.modbus_re:
                self.auto_out.add(self.P.modbus_re)
        self.auto_out -= self.auto_in

    def _scan(self, n):
        if isinstance(n, NGpio):
            self.feat.add("gpio")
            if n.op == "DIR_IN":
                self.auto_in.add(n.pin)
            else:
                self.auto_out.add(n.pin)
        elif isinstance(n, NPrint):
            self.feat.add("lcd" if n.to_lcd else "print")
            for it in n.items:
                self._scan_expr(it)
        elif isinstance(n, NAssign):
            self._scan_expr(n.val)
        elif isinstance(n, NCls):
            self.feat.add("lcd" if n.target == "LCD" else "glcd")
        elif isinstance(n, NLocate):
            self.feat.add("lcd")
        elif isinstance(n, NReadAd12):
            self.feat.add("adc")
        elif isinstance(n, (NGPixel, NGLine, NGCircle, NGBox, NGPrint, NGLocate)):
            self.feat.add("glcd")
        elif isinstance(n, (NPidSetup, NPidCompute, NPidPV,
                            NPidAuto, NPidMan, NPidManOut, NPidAutotune,
                            NPidSP, NPidGains)):   # v9.60 P1
            self.feat.add("pid")
            # ---- v9.60 P2: scan PID argument expressions so an inline
            #      ReadAd12 configures the ADC instead of linking undefined.
            for _fld in ("kp", "ki", "kd", "sp", "pv", "var", "val", "amplitude"):
                _a = getattr(n, _fld, None)
                if _a is not None:
                    self._scan_expr(_a)
        elif isinstance(n, NUartInit):
            self.feat.add("uart")
        elif isinstance(n, NSpiInit):
            self.feat.add("spi")
        elif isinstance(n, NI2cInit):
            self.feat.add("i2c")
        elif isinstance(n, (NPwmInit, NPwmSet)):
            self.feat.add("pwm")
        elif isinstance(n, NProto):
            self.feat.add("proto")
            if n.cmd.startswith("MODBUS"):
                self.feat.add("modbus")
        elif isinstance(n, (NEnableInt, NDisableInt, NOnInt)):
            self.feat.add("irq")
        elif isinstance(n, (NWdgEn, NWdgFeed)):
            self.feat.add("wdg")
        elif isinstance(n, (NRtcSet, NRtcGet, NRtcSetDate)):
            self.feat.add("rtc")
        elif isinstance(n, (NEPWrite, NEPRead, NEPFlush)):
            self.feat.add("ep")
        elif isinstance(n, (NStepCW, NStepCCW, NStepHold, NStepMode)):
            self.feat.add("stepper")
        elif isinstance(n, (NServo, NPulsOut)):
            self.feat.add("servo")
        elif isinstance(n, NLedMatrix):
            self.feat.add("ledmatrix")
        elif isinstance(n, NSevenSeg):
            self.feat.add("sevenseg")
        elif isinstance(n, NScope):
            self.feat.add("scope")
        elif isinstance(n, NLogic):
            self.feat.add("logic")
        elif isinstance(n, NSpics):
            self.feat.add("spi")
        elif isinstance(n, NI2cSel):
            self.feat.add("i2c")
        elif isinstance(n, (NMBError, NMBBlock)):
            self.feat.add("modbus")
        elif isinstance(n, NClockTrim):
            pass
        elif isinstance(n, NIf):
            for s in n.body:
                self._scan(s)
            for _, b in n.elseifs:
                for s in b:
                    self._scan(s)
            for s in n.elseb:
                self._scan(s)
        elif isinstance(n, (NFor, NDo)):
            for s in n.body:
                self._scan(s)
        elif isinstance(n, NSelect):
            for _, b in n.cases:
                for s in b:
                    self._scan(s)
            for s in n.elseb:
                self._scan(s)

    def _scan_expr(self, n):
        if n is None:
            return
        if isinstance(n, NReadAd12):
            self.feat.add("adc")
        elif isinstance(n, (NMBError, NMBBlock)):
            self.feat.add("modbus")
            if isinstance(n, NMBBlock):
                self._scan_expr(n.idx)
        elif isinstance(n, NCall):
            up = n.name.upper()
            if up in ("RTC_GETHOUR", "RTC_GETMINUTE", "RTC_GETSECOND", "RTC_GETDAY",
                      "RTC_GETMONTH", "RTC_GETYEAR", "RTC_GETDAYOFWEEK"):
                self.feat.add("rtc")
            elif up in ("PID_TUNED", "PID_TUNEKP", "PID_TUNEKI", "PID_TUNEKD"):
                self.feat.add("pid")
            elif up in ("KEYPADREAD", "KEYPAD_READ"):
                self.feat.add("keypad")
            for a in n.args:
                self._scan_expr(a)
        elif isinstance(n, NBin):
            self._scan_expr(n.a)
            self._scan_expr(n.b)
        elif isinstance(n, NUna):
            self._scan_expr(n.a)

    def ex(self, n) -> str:
        if isinstance(n, NNum):
            return f"{n.v!r}f" if isinstance(n.v, float) else str(n.v)
        if isinstance(n, NStr):
            return '"' + n.v.replace('"', '\\"') + '"'
        if isinstance(n, NVar):
            return n.name.lower()
        if isinstance(n, NBin):
            return f"({self.ex(n.a)} {n.op} {self.ex(n.b)})"
        if isinstance(n, NUna):
            return f"({n.op}{self.ex(n.a)})"
        # ---- F3: Modbus status expressions, checked BEFORE NCall ----
        if isinstance(n, NMBError):
            return "((uint8_t)mb_error)"
        if isinstance(n, NMBBlock):
            return f"mb_master_cache[(uint16_t)({self.ex(n.idx)}) & 31U]"
        if isinstance(n, NCall):
            up = n.name.upper()
            if up == "MILLIS":
                return "millis()"
            if up in ("KEYPADREAD", "KEYPAD_READ"):
                return "Keypad_Read()"
            # ---- G1+G2 (B1): RTC getters arrive as NCall from p_atom ----
            if up == "RTC_GETHOUR":
                return "RTC_GetHour()"
            if up == "RTC_GETMINUTE":
                return "RTC_GetMinute()"
            if up == "RTC_GETSECOND":
                return "RTC_GetSecond()"
            if up == "RTC_GETDAY":
                return "RTC_GetDay()"
            if up == "RTC_GETMONTH":
                return "RTC_GetMonth()"
            if up == "RTC_GETYEAR":
                return "RTC_GetYear()"
            if up == "RTC_GETDAYOFWEEK":
                return "RTC_GetDayOfWeek()"
            # ---- H2+H3: ZN autotune getters ----
            if up == "PID_TUNED":
                return "PID_Tuned()"
            if up == "PID_TUNEKP":
                return "PID_TuneKP()"
            if up == "PID_TUNEKI":
                return "PID_TuneKI()"
            if up == "PID_TUNEKD":
                return "PID_TuneKD()"
            return f"{n.name.lower()}({', '.join(self.ex(a) for a in n.args)})"
        if isinstance(n, NReadAd12):
            # ---- I1: ReadAd12 with optional EMA/SMA filter ----
            m = ADC_RE.match(n.channel)
            u, ch = int(m.group(1)), int(m.group(2))
            def fex(x):
                if isinstance(x, NNum) and isinstance(x.v, float):
                    s = self.ex(x)
                    return s if s.endswith("f") else s + "f"
                return f"(float)({self.ex(x)})"
            if self.sim:
                if n.lo is None:
                    base = f"sim_adc_read({u},{ch},0,0,0)"
                else:
                    base = f"sim_adc_read({u},{ch},1,{fex(n.lo)},{fex(n.hi)})"
            else:
                if n.lo is None:
                    if n.filter_type != "NONE":
                        base = f"(float)ReadAd12_Raw({u},{ch})"
                    else:
                        base = f"ReadAd12_Raw({u},{ch})"
                else:
                    base = f"ReadAd12_Scaled({u},{ch},{fex(n.lo)},{fex(n.hi)})"
            if n.filter_type == "EMA":
                if n.filter_param is not None:
                    alpha = self.ex(n.filter_param)
                    if isinstance(n.filter_param, NNum) and isinstance(n.filter_param.v, float):
                        if not alpha.endswith("f"):
                            alpha = alpha + "f"
                else:
                    alpha = "0.1f"
                return f"adc_filter_ema({ch},{base},{alpha})"
            elif n.filter_type == "SMA":
                if n.filter_param is not None:
                    window = self.ex(n.filter_param)
                else:
                    window = "8"
                return f"adc_filter_sma({ch},{base},{window})"
            else:
                return base
        return "0"

    def st(self, n):
        if isinstance(n, (NDim, NConst)):
            return
        if isinstance(n, NAssign):
            if self.P.vars.get(n.name) == "STRING":
                dst = n.name.lower()
                if isinstance(n.val, NStr):
                    self.em(f"strncpy({dst}, {self.ex(n.val)}, 63);")
                elif isinstance(n.val, NVar) and self.P.vars.get(n.val.name) == "STRING":
                    self.em(f"strncpy({dst}, {n.val.name.lower()}, 63);")
                elif isinstance(n.val, NVar) and self.P.vars.get(n.val.name) == "FLOAT":
                    self.em(f'snprintf({dst}, 64, "%f", (double)({self.ex(n.val)}));')
                else:
                    self.em(f'snprintf({dst}, 64, "%ld", (long)({self.ex(n.val)}));')
                self.em(f"{dst}[63] = 0;")
            else:
                self.em(f"{n.name.lower()} = {self.ex(n.val)};")
            return
        if isinstance(n, NPrint):
            for it in n.items:
                if n.to_lcd:
                    if isinstance(it, NStr):
                        f = "sim_lcd_print" if self.sim else "LCD_Print"
                        self.em(f'{f}("{it.v}");')
                    elif isinstance(it, NVar):
                        vt = self.P.vars.get(it.name, "WORD")
                        if vt == "FLOAT":
                            f = "sim_lcd_print_float" if self.sim else "LCD_PrintFloat"
                            self.em(f"{f}({it.name.lower()});")
                        elif vt == "STRING":
                            f = "sim_lcd_print" if self.sim else "LCD_Print"
                            self.em(f"{f}({it.name.lower()});")
                        else:
                            f = "sim_lcd_print_int" if self.sim else "LCD_PrintInt"
                            self.em(f"{f}((int32_t){it.name.lower()});")
                    else:
                        f = "sim_lcd_print_int" if self.sim else "LCD_PrintInt"
                        self.em(f"{f}((int32_t)({self.ex(it)}));")
                else:
                    if isinstance(it, NStr):
                        f = "sim_uart_print_str" if self.sim else "uart_print_str"
                        self.em(f'{f}("{it.v}");')
                    elif isinstance(it, NVar) and self.P.vars.get(it.name) == "FLOAT":
                        f = "sim_uart_print_float" if self.sim else "uart_print_float"
                        self.em(f"{f}({it.name.lower()});")
                    elif isinstance(it, NVar) and self.P.vars.get(it.name) == "STRING":
                        f = "sim_uart_print_str" if self.sim else "uart_print_str"
                        self.em(f"{f}({it.name.lower()});")
                    else:
                        f = "sim_uart_print_int" if self.sim else "uart_print_int"
                        self.em(f"{f}((int32_t)({self.ex(it)}));")
            if n.items and not n.to_lcd:
                f = "sim_uart_print_str" if self.sim else "uart_print_str"
                self.em(f'{f}("\\r\\n");')
            return
        if isinstance(n, NCls):
            if n.target == "LCD":
                self.em("sim_lcd_clear();" if self.sim else "LCD_Clear();")
            else:
                self.em("sim_glcd_clear();" if self.sim else "GLCD_Clear();")
            return
        if isinstance(n, NLocate):
            f = "sim_lcd_set_cursor" if self.sim else "LCD_SetCursor"
            self.em(f"{f}((uint8_t)({self.ex(n.col)}),(uint8_t)({self.ex(n.row)}));")
            return
        if isinstance(n, NWait):
            if self.sim:
                mul = {"MS": 1, "US": 0.001, "S": 1000}[n.unit]
                self.em(f"sim_delay_ms((uint32_t)(({self.ex(n.val)})*{mul}));")
            else:
                f = {"MS": "delay_ms", "US": "delay_us", "S": "delay_s"}[n.unit]
                self.em(f"{f}((uint32_t)({self.ex(n.val)}));")
            return
        if isinstance(n, NGpio):
            if self.sim:
                if n.op == "TOGGLE":
                    self.em(f'sim_gpio_toggle("{n.pin}");')
                elif n.op == "DIR_IN":
                    self.em(f'sim_gpio_dirin("{n.pin}"); /* pull={n.pull_type} */')
                elif n.op == "DIR":
                    self.em(f'sim_gpio_dir("{n.pin}");')
                else:
                    fn = "high" if n.state == 1 else "low"
                    self.em(f'sim_gpio_{fn}("{n.pin}");')
                return
            mcu = MCUS[self.P.chip or "STM32F103C8"]
            base = GPIO_F103[n.port] if mcu.cpu == "cortex-m3" else GPIO_F4XX[n.port]
            bit = 1 << n.pin_n
            if n.op == "HIGH" or (n.op == "SET" and n.state == 1):
                self.em(f"*(volatile uint32_t*)({base}+{mcu.bsrr}) = 0x{bit:08X}U;")
            elif n.op == "LOW" or (n.op == "SET" and n.state == 0):
                self.em(f"*(volatile uint32_t*)({base}+{mcu.bsrr}) = 0x{bit << 16:08X}U;")
            elif n.op == "TOGGLE":
                odr = "0x0C" if mcu.cpu == "cortex-m3" else "0x14"
                self.em(f"*(volatile uint32_t*)({base}+{odr}) ^= 0x{bit:08X}U;")
            return
        if isinstance(n, NIf):
            self.em(f"if ({self.ex(n.cond)}) {{")
            self.inc()
            for s in n.body:
                self.st(s)
            self.dec()
            self.em("}")
            for c, b in n.elseifs:
                self.em(f"else if ({self.ex(c)}) {{")
                self.inc()
                for s in b:
                    self.st(s)
                self.dec()
                self.em("}")
            if n.elseb:
                self.em("else {")
                self.inc()
                for s in n.elseb:
                    self.st(s)
                self.dec()
                self.em("}")
            return
        if isinstance(n, NFor):
            # ---- E1: dispatch on the declared type of the loop variable ----
            v = n.var.lower()
            vt = self.P.vars.get(n.var, "LONG")
            sv = const_literal(n.step)
            isfloat = (vt == "FLOAT")
            self.em("{")
            self.inc()
            if sv is not None and sv == 0:
                self.em("/* STEP 0 never terminates - loop body disabled */")
            if isfloat:
                self.em(f"float __for_end = (float)({self.ex(n.end)});")
                self.em(f"float __for_step = (float)({self.ex(n.step)});")
                self.em(f"{v} = (float)({self.ex(n.start)});")
                self.em("while (__for_step != 0.0f) {")
                self.inc()
                self.em("if (__for_step > 0.0f) {")
                self.inc()
                self.em(f"if ({v} > __for_end) break;")
                self.dec()
                self.em("} else {")
                self.inc()
                self.em(f"if ({v} < __for_end) break;")
                self.dec()
                self.em("}")
                for s in n.body:
                    self.st(s)
                self.em(f"float __for_next = {v} + __for_step;")
                self.em("if (__for_step > 0.0f) {")
                self.inc()
                self.em("if (__for_next > __for_end) break;")
                self.dec()
                self.em("} else {")
                self.inc()
                self.em("if (__for_next < __for_end) break;")
                self.dec()
                self.em("}")
                self.em(f"{v} = __for_next;")
                self.dec()
                self.em("}")
            else:
                self.em(f"int64_t __for_end = (int64_t)({self.ex(n.end)});")
                self.em(f"int64_t __for_step = (int64_t)({self.ex(n.step)});")
                self.em(f"{v} = {self.ex(n.start)};")
                self.em("while (__for_step != 0) {")
                self.inc()
                self.em("if (__for_step > 0) {")
                self.inc()
                self.em(f"if ((int64_t){v} > __for_end) break;")
                self.dec()
                self.em("} else {")
                self.inc()
                self.em(f"if ((int64_t){v} < __for_end) break;")
                self.dec()
                self.em("}")
                for s in n.body:
                    self.st(s)
                self.em(f"int64_t __for_next = (int64_t){v} + __for_step;")
                self.em("if (__for_step > 0) {")
                self.inc()
                self.em("if (__for_next > __for_end) break;")
                self.dec()
                self.em("} else {")
                self.inc()
                self.em("if (__for_next < __for_end) break;")
                self.dec()
                self.em("}")
                self.em(f"{v} = __for_next;")
                self.dec()
                self.em("}")
            self.dec()
            self.em("}")
            return
        if isinstance(n, NDo):
            self.em("do {")
            self.inc()
            for s in n.body:
                self.st(s)
            self.dec()
            if n.kind == "INFINITE":
                self.em("} while (1);")
            else:
                c = self.ex(n.cond)
                if n.kind == "UNTIL":
                    c = f"!{c}"
                self.em(f"}} while ({c});")
            return
        if isinstance(n, NSelect):
            # ---- E6: switch only when every case label is a constant ----
            lit = bool(n.cases)
            for vals, _b in n.cases:
                for vv in vals:
                    cv = const_literal(vv)
                    if cv is None or isinstance(cv, float):
                        lit = False
            if lit:
                self.em(f"switch ((int32_t)({self.ex(n.expr)})) {{")
                self.inc()
                for vals, body in n.cases:
                    for vv in vals:
                        self.em(f"case (int32_t)({self.ex(vv)}):")
                    self.inc()
                    for s in body:
                        self.st(s)
                    self.em("break;")
                    self.dec()
                if n.elseb:
                    self.em("default:")
                    self.inc()
                    for s in n.elseb:
                        self.st(s)
                    self.em("break;")
                    self.dec()
                self.dec()
                self.em("}")
                return
            self.em("{")
            self.inc()
            self.em(f"int32_t __sel = (int32_t)({self.ex(n.expr)});")
            first = True
            for vals, body in n.cases:
                cond = " || ".join(
                    f"(__sel == (int32_t)({self.ex(vv)}))" for vv in vals)
                if first:
                    self.em(f"if ({cond}) {{")
                    first = False
                else:
                    self.em(f"}} else if ({cond}) {{")
                self.inc()
                for s in body:
                    self.st(s)
                self.dec()
            if n.elseb:
                if first:
                    self.em("if (1) {")
                else:
                    self.em("} else {")
                self.inc()
                for s in n.elseb:
                    self.st(s)
                self.dec()
            if (not first) or n.elseb:
                self.em("}")
            self.dec()
            self.em("}")
            return
        if isinstance(n, NPidSetup):
            self.em(f"pid_kp=(float)({self.ex(n.kp)});")
            self.em(f"pid_ki=(float)({self.ex(n.ki)});")
            self.em(f"pid_kd=(float)({self.ex(n.kd)});")
            self.em(f"pid_sp=(float)({self.ex(n.sp)});")
            if n.pv:
                self.em(f"pid_pv=(float)({self.ex(n.pv)});")
            self.em("pid_int=0.0f; pid_prev=0.0f; pid_tm=millis();")
            return
        if isinstance(n, NPidPV):
            self.em(f"pid_pv=(float)({self.ex(n.var)});")
            return
        if isinstance(n, NPidCompute):
            self.em("PID_Compute();")
            return
        if isinstance(n, NPidAuto):
            self.em("PID_SetMode(1);")
            return
        if isinstance(n, NPidMan):
            self.em("PID_SetMode(0);")
            return
        if isinstance(n, NPidManOut):
            self.em(f"PID_ManOut((float)({self.ex(n.val)}));")
            return
        if isinstance(n, NPidSP):
            self.em(f"PID_SetSP((float)({self.ex(n.val)}));")
            return
        if isinstance(n, NPidGains):
            self.em(f"PID_Gains((float)({self.ex(n.kp)}),"
                    f"(float)({self.ex(n.ki)}),(float)({self.ex(n.kd)}));")
            return
        if isinstance(n, NPidAutotune):
            self.em("/* H1: PIDAUTOTUNE requires PIDSETUP first. Without it,")
            self.em("   the relay oscillates around an uninitialized setpoint. */")
            self.em(f"PID_Autotune((float)({self.ex(n.amplitude)}));")
            return
        if isinstance(n, NProto):
            self.proto(n)
            return
        if isinstance(n, NUartInit):
            if self.sim:
                self.em(f'sim_uart_init("{n.id.lower()}",(uint32_t)({self.ex(n.baud)}));')
            else:
                self.em(f"{n.id}_Init((uint32_t)({self.ex(n.baud)}));")
            return
        if isinstance(n, NSpiInit):
            if self.sim:
                self.em(f'sim_spi_init("{n.id.lower()}",{n.mode},(uint32_t)({self.ex(n.mhz)}));')
            else:
                self.em(f"{n.id}_Init({n.mode},(uint32_t)({self.ex(n.mhz)}));")
            return
        if isinstance(n, NI2cInit):
            if self.sim:
                self.em(f'sim_i2c_init("{n.id.lower()}",(uint32_t)({self.ex(n.khz)}));')
            else:
                self.em(f"{n.id}_Init((uint32_t)({self.ex(n.khz)}));")
            return
        if isinstance(n, NGPixel):
            f = "sim_glcd_pixel" if self.sim else "GLCD_Pixel"
            self.em(f"{f}((uint16_t)({self.ex(n.x)}),(uint16_t)({self.ex(n.y)}),(uint8_t)({self.ex(n.c)}));")
            return
        if isinstance(n, NGLine):
            f = "sim_glcd_line" if self.sim else "GLCD_Line"
            self.em(f"{f}({self.ex(n.x1)},{self.ex(n.y1)},{self.ex(n.x2)},{self.ex(n.y2)},{self.ex(n.c)});")
            return
        if isinstance(n, NGCircle):
            f = "sim_glcd_circle" if self.sim else "GLCD_Circle"
            self.em(f"{f}({self.ex(n.cx)},{self.ex(n.cy)},{self.ex(n.r)},{self.ex(n.c)});")
            return
        if isinstance(n, NGBox):
            f = "sim_glcd_box" if self.sim else "GLCD_Box"
            self.em(f"{f}({self.ex(n.x)},{self.ex(n.y)},{self.ex(n.w)},{self.ex(n.h)},{self.ex(n.c)});")
            return
        if isinstance(n, NGPrint):
            f = "sim_glcd_print" if self.sim else "GLCD_Print"
            self.em(f"{f}({self.ex(n.text)});")
            return
        if isinstance(n, NGLocate):
            f = "sim_glcd_locate" if self.sim else "GLCD_Locate"
            self.em(f"{f}({self.ex(n.x)},{self.ex(n.y)});")
            return
        if isinstance(n, NPwmInit):
            if self.sim:
                self.em(f'sim_pwm_init("{n.tim}",{n.ch},(uint32_t)({self.ex(n.hz)}));')
            else:
                self.em(f'PWM_Init("{n.tim}",{n.ch},(uint32_t)({self.ex(n.hz)}));')
            return
        if isinstance(n, NPwmSet):
            if self.sim:
                self.em(f'sim_pwm_set("{n.tim}",{n.ch},(uint16_t)({self.ex(n.duty)}));')
            else:
                self.em(f'PWM_Set("{n.tim}",{n.ch},(uint16_t)({self.ex(n.duty)}));')
            return
        if isinstance(n, NCallStmt):
            self.em(f"{n.name.lower()}({', '.join(self.ex(a) for a in n.args)});")
            return
        if isinstance(n, NReturn):
            self.em("return;" if n.val is None else f"return {self.ex(n.val)};")
            return
        if isinstance(n, NEnableInt):
            self.em("IRQ_EnableAll();" if not self.sim else "IRQ_EnableAll();")
            return
        if isinstance(n, NDisableInt):
            self.em("IRQ_DisableAll();")
            return
        if isinstance(n, NOnInt):
            self.em(f"IRQ_Reg_{n.src}({n.prio});")
            return
        if isinstance(n, NWdgEn):
            self.em(f"Watchdog_Enable((uint32_t)({self.ex(n.ms)}));")
            return
        if isinstance(n, NWdgFeed):
            self.em("Watchdog_Feed();")
            return
        if isinstance(n, NRtcSet):
            self.em(f"RTC_SetTime((uint8_t)({self.ex(n.h)}),(uint8_t)({self.ex(n.m)}),(uint8_t)({self.ex(n.s)}));")
            return
        if isinstance(n, NRtcGet):
            self.em(f"RTC_GetTime(&{n.hv.lower()},&{n.mv.lower()},&{n.sv.lower()});")
            return
        if isinstance(n, NRtcSetDate):
            self.em(f"RTC_SetDate((uint8_t)({self.ex(n.day)}),(uint8_t)({self.ex(n.month)}),(uint8_t)({self.ex(n.year)}));")
            return
        if isinstance(n, NStepCW):
            f = "sim_step_cw" if self.sim else "Stepper_CW"
            self.em(f"{f}((uint16_t)({self.ex(n.steps)}),(uint8_t)({self.ex(n.speed)}));")
            return
        if isinstance(n, NStepCCW):
            f = "sim_step_ccw" if self.sim else "Stepper_CCW"
            self.em(f"{f}((uint16_t)({self.ex(n.steps)}),(uint8_t)({self.ex(n.speed)}));")
            return
        if isinstance(n, NStepHold):
            self.em("sim_step_hold();" if self.sim else "Stepper_Hold();")
            return
        if isinstance(n, NStepMode):
            mv = {"FULL": 0, "HALF": 1, "MICRO": 2}[n.mode]
            f = "sim_step_mode" if self.sim else "Stepper_Mode"
            self.em(f"{f}({mv});")
            return
        if isinstance(n, NEPWrite):
            f = "sim_ep_write" if self.sim else "EPWrite"
            self.em(f"{f}((uint32_t)({self.ex(n.addr)}),(uint8_t)({self.ex(n.val)}));")
            return
        if isinstance(n, NEPRead):
            f = "sim_ep_read" if self.sim else "EPRead"
            self.em(f"{n.dest.lower()} = {f}((uint32_t)({self.ex(n.addr)}));")
            return
        if isinstance(n, NEPFlush):
            self.em("sim_ep_flush();" if self.sim else "EPFlush();")
            return
        if isinstance(n, NServo):
            if self.sim:
                self.em(f'sim_servo("{n.pin}",(uint16_t)({self.ex(n.angle)}));')
            else:
                self.em(f'Servo_Set("{n.pin}",(uint16_t)({self.ex(n.angle)}));')
            return
        if isinstance(n, NPulsOut):
            if self.sim:
                self.em(f'sim_pulsout("{n.pin}",(uint32_t)({self.ex(n.us)}));')
            else:
                self.em(f'PulsOut("{n.pin}",(uint32_t)({self.ex(n.us)}));')
            return
        if isinstance(n, NLedMatrix):
            f = "sim_ledmatrix" if self.sim else "LEDMatrix_Set"
            self.em(f"{f}((uint8_t)({self.ex(n.row)}),(uint8_t)({self.ex(n.col)}),(uint8_t)({self.ex(n.state)}));")
            return
        if isinstance(n, NSevenSeg):
            f = "sim_sevenseg" if self.sim else "SevenSeg_Set"
            self.em(f"{f}((uint8_t)({self.ex(n.digit)}),(uint8_t)({self.ex(n.value)}));")
            return
        if isinstance(n, NScope):
            self.em(f"sim_scope((uint8_t)({self.ex(n.channel)}),(float)({self.ex(n.value)}));")
            return
        if isinstance(n, NLogic):
            self.em(f"sim_logic((uint8_t)({self.ex(n.channel)}),(uint8_t)({self.ex(n.value)}));")
            return
        # ---- F1: SPICS — explicit SPI chip-select ----
        if isinstance(n, NSpics):
            port, pin_n = parse_pin(n.pin)
            mcu = MCUS[self.P.chip or "STM32F103C8"]
            base = GPIO_F103[port] if mcu.cpu == "cortex-m3" else GPIO_F4XX[port]
            bit = 1 << pin_n
            if self.sim:
                self.em(f"if (({self.ex(n.state)}) != 0) sim_gpio_high(\"{n.pin}\"); else sim_gpio_low(\"{n.pin}\");")
            else:
                self.em(f"if (({self.ex(n.state)}) != 0)")
                self.em(f"  *(volatile uint32_t*)({base}+{mcu.bsrr}) = 0x{bit:08X}U;")
                self.em("else")
                self.em(f"  *(volatile uint32_t*)({base}+{mcu.bsrr}) = 0x{bit << 16:08X}U;")
            return
        # ---- F2: I2CSEL — switch the active I2C bus ----
        if isinstance(n, NI2cSel):
            if self.sim:
                self.em(f'sim_i2c_sel("{n.inst.lower()}");')
            else:
                self.em(f"i2c_active_base = {n.inst}_BASE;")
            return
        # ---- F7: CLOCK_TRIM — runtime HSI trim. HSITRIM is RCC_CR bits [7:3]
        #      on BOTH F103 and F4 (not RCC_CSR). ----
        if isinstance(n, NClockTrim):
            if self.sim:
                self.em(f"sim_clock_trim((uint32_t)({self.ex(n.val)}));")
            else:
                self.em(f"{{ uint32_t _t = (uint32_t)({self.ex(n.val)}) & 0x1FUL;")
                self.em("  uint32_t _r = *(volatile uint32_t*)(RCC_BASE+0x00);")
                self.em("  _r = (_r & ~(0x1FUL<<3)) | (_t<<3);")
                self.em("  *(volatile uint32_t*)(RCC_BASE+0x00) = _r; }")
            return

    def proto(self, n):
        a = [self.ex(x) for x in n.args]
        c = n.cmd
        if c == "UARTSEND":
            f = "sim_uart_send" if self.sim else "UART1_SendByte"
            self.em(f"{f}((uint8_t)({a[0]}));")
        elif c == "UARTRECV":
            self.em(f"{a[0]} = UART1_RecvByte();")
        elif c == "SPISEND":
            f = "sim_spi_xfer" if self.sim else "SPI_Transfer"
            self.em(f"{f}({a[0]},{a[1]},{a[2]});")
        elif c == "SPIRECV":
            f = "sim_spi_xfer" if self.sim else "SPI_Transfer"
            self.em(f"{a[2]} = {f}({a[0]},{a[1]},0xFF);")
        elif c == "I2CSEND":
            f = "sim_i2c_write" if self.sim else "I2C_Write"
            self.em(f"{f}({a[0]},{a[1]},{a[2]});")
        elif c == "I2CRECV":
            f = "sim_i2c_read" if self.sim else "I2C_Read"
            self.em(f"{a[2]} = {f}({a[0]},{a[1]});")
        elif c == "MODBUSRTUSEND":
            self.em(f"MB_Write({a[0]},{a[1]},{a[2]});")
        elif c == "MODBUSRTURECV":
            qty = a[3] if len(a) > 3 else "1"
            self.em(f"{a[2]} = MB_Read({a[0]},{a[1]},(uint16_t)({qty}));")
        elif c == "MODBUSRTUSLAVE":
            self.em(f"MB_SlaveInit({a[0]});")
        elif c == "MODBUSRTUONREQUEST":
            self.em(f"MB_OnRequest({a[0]},{a[1]});")

    def generate(self) -> str:
        self.prescan()
        self.header()
        self.forward()
        self.globals()
        self.runtimes()
        self.main()
        self.subprograms()
        # ---- D1: vectors and interrupt glue are ARM-only ----
        if not self.sim:
            if "irq" in self.feat:
                self.irq_handlers()
            self.vectors()
        return "\n".join(self.L)

    def header(self):
        mcu = MCUS[self.P.chip or "STM32F103C8"]
        if self.sim:
            self.em(f"/* MCUBASIC32 v9.60 — SIMULATION for {mcu.name} */")
            self.em('#include "sim_hal.h"')
            for h in ("stdint", "stdbool", "string", "stdio", "math"):
                self.em(f"#include <{h}.h>")
        else:
            self.em(f"/* MCUBASIC32 v9.60 — {mcu.name} @ {self.P.mhz} MHz */")
            for h in ("stdint", "stdbool", "string", "stdio"):
                self.em(f"#include <{h}.h>")
        self.em("")
        self.em(f"#define SYSCLK_HZ ({self.P.mhz}000000UL)")
        for k in sorted(self.P.consts_used):
            self.em(f"#define {k} ({CONST_NAMES[k]!r})")
        self.em("")
        if not self.sim:
            if mcu.cpu == "cortex-m3":
                regs = (("RCC_BASE", "0x40021000"), ("RCC_APB2ENR", "0x40021018"),
                        ("RCC_APB1ENR", "0x4002101C"), ("RCC_CFGR", "0x40021004"),
                        ("RCC_CSR", "0x40021024"), ("FLASH_ACR", "0x40022000"),
                        ("FLASH_KEYR", "0x40022004"), ("FLASH_SR", "0x4002200C"),
                        ("FLASH_CR", "0x40022010"), ("FLASH_AR", "0x40022014"),
                        ("AFIO_BASE", "0x40010000"), ("EXTI_BASE", "0x40010400"),
                        ("NVIC_ISER", "0xE000E100"), ("NVIC_IPR", "0xE000E400"),
                        ("IWDG_BASE", "0x40003000"), ("RTC_BASE", "0x40002800"),
                        ("PWR_BASE", "0x40007000"), ("USART1_BASE", "0x40013800"),
                        ("USART2_BASE", "0x40004400"), ("SPI1_BASE", "0x40013000"),
                        ("SPI2_BASE", "0x40003800"), ("I2C1_BASE", "0x40005400"),
                        ("I2C2_BASE", "0x40005800"), ("ADC1_BASE", "0x40012400"))
            else:
                regs = (("RCC_BASE", "0x40023800"), ("RCC_AHB1ENR", "0x40023830"),
                        ("RCC_APB1ENR", "0x40023840"), ("RCC_APB2ENR", "0x40023844"),
                        ("RCC_PLLCFGR", "0x40023804"), ("RCC_CFGR", "0x40023808"), ("RCC_CSR", "0x40023874"),
                        ("FLASH_ACR", "0x40023C00"), ("FLASH_KEYR", "0x40023C04"),
                        ("FLASH_SR", "0x40023C0C"), ("FLASH_CR", "0x40023C10"),
                        ("SYSCFG_BASE", "0x40013800"), ("EXTI_BASE", "0x40013C00"),
                        ("NVIC_ISER", "0xE000E100"), ("NVIC_IPR", "0xE000E400"),
                        ("IWDG_BASE", "0x40003000"), ("RTC_BASE", "0x40002800"),
                        ("PWR_BASE", "0x40007000"), ("USART1_BASE", "0x40011000"),
                        ("USART2_BASE", "0x40004400"), ("USART6_BASE", "0x40011400"),
                        ("SPI1_BASE", "0x40013000"), ("SPI2_BASE", "0x40003800"),
                        ("SPI3_BASE", "0x40003C00"), ("SPI4_BASE", "0x40013400"),
                        ("I2C1_BASE", "0x40005400"), ("I2C2_BASE", "0x40005800"),
                        ("I2C3_BASE", "0x40005C00"), ("ADC1_BASE", "0x40012000"),
                        ("ADC_COMMON", "0x40012300"))
            for name, addr in regs:
                self.em(f"#define {name} ({addr}UL)")
            gm = GPIO_F103 if mcu.cpu == "cortex-m3" else GPIO_F4XX
            for p in "ABC":
                self.em(f"#define GPIO_BASE_{p} (0x{gm[p]:08X}UL)")
            tb = TIM_BASE_F103 if mcu.cpu == "cortex-m3" else TIM_BASE_F4XX
            for t, b in tb.items():
                if t in mcu.timers:
                    self.em(f"#define {t}_BASE ({b}UL)")
            self.em(f"#define EP_BASE (0x{mcu.ep_base:08X}UL)")
        self.em("")

    def forward(self):
        self.em("/* Forward declarations */")
        if not self.sim:
            self.em("void SystemClock_Config(void);")
            self.em("void delay_us(uint32_t us);")
            self.em("void delay_ms(uint32_t ms);")
            self.em("void delay_s(uint32_t s);")
            self.em("void GPIO_AutoInit(void);")
            mcu = MCUS[self.P.chip or "STM32F103C8"]
            if mcu.cpu == "cortex-m4":
                self.em("void GPIO_AF_F4(uint32_t port,uint8_t pin,uint8_t ot,uint8_t pu,uint8_t af);")
            else:
                self.em("void GPIO_AF_F1(uint32_t port,uint8_t pin,uint8_t cfg);")
            self.em("void GPIO_Out(uint32_t port,uint8_t pin,uint8_t v);")
            self.em("uint8_t GPIO_In(uint32_t port,uint8_t pin);")
            if any(f in self.feat for f in ("uart", "print", "proto", "modbus")):
                for u in mcu.uarts:
                    sfx = u.replace("USART", "UART")
                    self.em(f"void {u}_Init(uint32_t baud);")
                    self.em(f"void {sfx}_SendByte(uint8_t b);")
                    self.em(f"uint8_t {sfx}_RecvByte(void);")
                self.em("void uart_print_str(const char* s);")
                self.em("void uart_print_int(int32_t v);")
                self.em("void uart_print_float(float v);")
            if "adc" in self.feat:
                self.em("uint16_t ReadAd12_Raw(uint8_t u,uint8_t ch);")
                self.em("float ReadAd12_Scaled(uint8_t u,uint8_t ch,float lo,float hi);")
                # ---- I1: filter helper declarations (ARM only) ----
                if self.P.adc_filters_used["ema"]:
                    self.em("float adc_filter_ema(uint8_t ch, float raw, float alpha);")
                if self.P.adc_filters_used["sma"]:
                    self.em("float adc_filter_sma(uint8_t ch, float raw, uint8_t window);")
            if "lcd" in self.feat:
                for f in ("void LCD_Init(void)", "void LCD_Clear(void)",
                          "void LCD_SetCursor(uint8_t c,uint8_t r)",
                          "void LCD_Print(const char* s)",
                          "void LCD_PrintInt(int32_t v)",
                          "void LCD_PrintFloat(float v)"):
                    self.em(f + ";")
            if "glcd" in self.feat:
                for f in ("void GLCD_Init(void)", "void GLCD_Clear(void)",
                          "void GLCD_Pixel(uint16_t x,uint16_t y,uint8_t c)",
                          "void GLCD_Line(int16_t a,int16_t b,int16_t c,int16_t d,uint8_t e)",
                          "void GLCD_Circle(int16_t x,int16_t y,int16_t r,uint8_t c)",
                          "void GLCD_Box(int16_t x,int16_t y,int16_t w,int16_t h,uint8_t c)",
                          "void GLCD_Print(const char* s)",
                          "void GLCD_Locate(int16_t x,int16_t y)",
                          "void GLCD_Flush(void)"):
                    self.em(f + ";")
            if "pwm" in self.feat:
                self.em("void PWM_Init(const char* t,uint8_t ch,uint32_t hz);")
                self.em("void PWM_Set(const char* t,uint8_t ch,uint16_t duty);")
            if "spi" in self.feat:
                for s in mcu.spis:
                    self.em(f"void {s}_Init(uint8_t mode,uint32_t mhz);")
                self.em("uint8_t SPI_Transfer(uint8_t inst,uint8_t reg,uint8_t data);")
            if "i2c" in self.feat:
                for i in mcu.i2cs:
                    self.em(f"void {i}_Init(uint32_t khz);")
                self.em("void I2C_Write(uint8_t a,uint8_t r,uint8_t d);")
                self.em("uint8_t I2C_Read(uint8_t a,uint8_t r);")
            if "irq" in self.feat:
                self.em("void IRQ_EnableAll(void);")
                self.em("void IRQ_DisableAll(void);")
                for s in self.P.irqs:
                    self.em(f"void IRQ_Reg_{s}(uint8_t prio);")
            if "wdg" in self.feat:
                self.em("void Watchdog_Enable(uint32_t ms);")
                self.em("void Watchdog_Feed(void);")
            if "rtc" in self.feat:
                self.em("void RTC_Init(void);")
                self.em("void RTC_SetTime(uint8_t h,uint8_t m,uint8_t s);")
                self.em("void RTC_GetTime(uint8_t* h,uint8_t* m,uint8_t* s);")
                self.em("void RTC_SetDate(uint8_t d,uint8_t m,uint8_t y);")
                self.em("uint8_t RTC_GetHour(void);")
                self.em("uint8_t RTC_GetMinute(void);")
                self.em("uint8_t RTC_GetSecond(void);")
                self.em("uint8_t RTC_GetDay(void);")
                self.em("uint8_t RTC_GetMonth(void);")
                self.em("uint8_t RTC_GetYear(void);")
                self.em("uint8_t RTC_GetDayOfWeek(void);")
            if "ep" in self.feat:
                self.em("void EPInit(void);")
                self.em("void EPWrite(uint32_t a,uint8_t v);")
                self.em("void EPFlush(void);")
                self.em("uint8_t EPRead(uint32_t a);")
            if "stepper" in self.feat:
                self.em("void Stepper_Mode(uint8_t m);")
                self.em("void Stepper_CW(uint16_t n,uint8_t sp);")
                self.em("void Stepper_CCW(uint16_t n,uint8_t sp);")
                self.em("void Stepper_Hold(void);")
            if "servo" in self.feat:
                self.em("void Servo_Init(const char* pin);")
                self.em("void Servo_Set(const char* pin,uint16_t angle);")
                self.em("void PulsOut(const char* pin,uint32_t us);")
            if "keypad" in self.feat:
                self.em("uint8_t Keypad_Read(void);")
            if "ledmatrix" in self.feat:
                self.em("void LEDMatrix_Set(uint8_t r,uint8_t c,uint8_t s);")
            if "sevenseg" in self.feat:
                self.em("void SevenSeg_Set(uint8_t d,uint8_t v);")
            if "scope" in self.feat:
                self.em("void sim_scope(uint8_t ch,float v);")
            if "logic" in self.feat:
                self.em("void sim_logic(uint8_t ch,uint8_t v);")
        # ---- D9: PID and Modbus declarations appear on BOTH paths ----
        if "pid" in self.feat:
            self.em("void PID_Compute(void);")
            self.em("void PID_SetMode(uint8_t m);")
            self.em("void PID_ManOut(float v);")
            self.em("void PID_SetSP(float v);")
            self.em("void PID_Gains(float kp,float ki,float kd);")
            self.em("void PID_Autotune(float relay_amp);")
            self.em("uint8_t PID_Tuned(void);")
            self.em("float PID_TuneKP(void);")
            self.em("float PID_TuneKI(void);")
            self.em("float PID_TuneKD(void);")
            # ---- v9.59 V4b: forward-declare at_compute only when autotune is
            #      used, so the static definition and declaration both exist. ----
            if self.P.pid_autotune_used:
                self.em("static void at_compute(void);")
        if "modbus" in self.feat:
            for f in ("void MB_SlaveInit(uint8_t id)",
                      "void MB_OnRequest(uint16_t r,void(*cb)(void))",
                      "void MB_Write(uint8_t s,uint16_t r,uint16_t v)",
                      "uint16_t MB_Read(uint8_t s,uint16_t r,uint16_t qty)",
                      "void MB_SlavePoll(void)"):
                self.em(f + ";")
        self.em("uint32_t millis(void);")
        for name, sub in self.P.subs.items():
            ps = ", ".join(f"{self.ct(t)} {p.lower()}" for p, t in sub.params) or "void"
            self.em(f"void {name.lower()}({ps});")
        for name, fn in self.P.funcs.items():
            ps = ", ".join(f"{self.ct(t)} {p.lower()}" for p, t in fn.params) or "void"
            self.em(f"{self.ct(fn.ret)} {name.lower()}({ps});")
        self.em("")

    def ct(self, t):
        return {"BYTE": "uint8_t", "WORD": "uint16_t", "LONG": "uint32_t",
                "FLOAT": "float", "STRING": "const char*",
                "CONST": "int32_t"}.get(t, "int32_t")

    def globals(self):
        for k, v in self.P.defines.items():
            if PIN_RE.match(v):
                self.em(f"/* #DEFINE {k} {v} — pin, compile-time */")
            elif NUM_RE.match(v):
                self.em(f"#define {k} ({v})")
            elif SYM_RE.match(v):
                self.em(f"/* #DEFINE {k} {v} — symbolic, compile-time */")
            else:
                self.em(f"/* #DEFINE {k} {v} — not a C expression */")
        if self.P.defines:
            self.em("")
        for name, t in self.P.vars.items():
            if t == "CONST":
                continue
            if t == "STRING":
                self.em(f"static char {name.lower()}[64];")
            else:
                self.em(f"static {self.ct(t)} {name.lower()};")
        self.em("")
        for name, val in self.P.consts.items():
            cv = const_literal(val)
            if isinstance(cv, float):
                self.em(f"static const float {name.lower()} = {self.ex(val)};")
            else:
                self.em(f"static const int32_t {name.lower()} = {self.ex(val)};")
        if self.P.consts:
            self.em("")
        # ---- D9: PID state is needed on the sim path too ----
        if "pid" in self.feat:
            self.em("static float pid_kp=1.0f,pid_ki=0.0f,pid_kd=0.0f;")
            self.em("static float pid_sp=0.0f,pid_pv=0.0f,pid_out=0.0f;")
            self.em("static float pid_int=0.0f,pid_prev=0.0f;")
            self.em("static uint32_t pid_tm=0;")
            self.em("static uint8_t pid_mode=1;")
            self.em("")
        # ---- v9.59 V2a: SIM returns before ARM-only global blocks. ----
        if self.sim:
            return
        # ---- v9.59 V2a: ADC filter state is ARM-only; SIM_HAL supplies it ----
        if self.P.adc_filters_used["ema"] or self.P.adc_filters_used["sma"]:
            self.em("/* ADC filter state (ARM only) */")
            if self.P.adc_filters_used["ema"]:
                self.em("static float __adc_ema_filt[16] = {0};")
                self.em("static uint8_t __adc_ema_init[16] = {0};")
            if self.P.adc_filters_used["sma"]:
                self.em("static float __adc_sma_buf[16][32];")
                self.em("static uint8_t __adc_sma_idx[16] = {0};")
                self.em("static float __adc_sma_sum[16] = {0};")
                self.em("static uint8_t __adc_sma_init[16] = {0};")
            self.em("")
        if "modbus" in self.feat:
            self.em("static uint16_t mb_regs[32];")
            self.em("static uint8_t mb_id=1;")
            self.em("static void(*mb_cb)(void)=(void*)0;")
            self.em("static uint16_t mb_cb_reg=0;")
            self.em(f"static uint32_t mb_baud={self.P.modbus_baud_default}UL;")
            self.em(f"static uint32_t mb_timeout_ms={self.P.modbus_timeout_ms}UL;")
            self.em(f"static uint8_t mb_retries={self.P.modbus_retries};")
            self.em("static uint8_t mb_error=0;")
            self.em("static uint16_t mb_master_cache[32];")
            self.em("")
        if "ep" in self.feat:
            self.em("static uint8_t ep_cache[256];")
            self.em("static uint8_t ep_ready=0;")
            self.em("")
        if "stepper" in self.feat:
            mv = {"FULL": 0, "HALF": 1, "MICRO": 2}.get(
                self.P.stepper_mode_define or "FULL", 0)
            self.em(f"static uint8_t step_mode={mv};")
            self.em("static uint16_t step_idx=0;")
            self.em("")
        if "glcd" in self.feat:
            self.em("static uint8_t glcd_buf[1024];")
            self.em("static int16_t glcd_x=0,glcd_y=0;")
            self.em("")
        if "ledmatrix" in self.feat:
            self.em("static uint8_t ledm[8];")
            self.em("")
        if "sevenseg" in self.feat:
            self.em("static uint8_t seg_digits[4];")
            self.em("")

    def main(self):
        self.em("int main(void) {")
        self.inc()
        if self.sim:
            self.em("sim_init();")
        else:
            self.em("SystemClock_Config();")
            self.em("*(volatile uint32_t*)0xE000E010 = (SYSCLK_HZ/1000)-1;")
            self.em("*(volatile uint32_t*)0xE000E018 = 0;")
            self.em("*(volatile uint32_t*)0xE000E010 |= 7;")
            self.em("GPIO_AutoInit();")
            if any(f in self.feat for f in ("uart", "print", "proto", "modbus")) \
               and "USART1" not in self.P.uart_cfg:
                if "modbus" in self.feat:
                    self.em(f"USART1_Init({self.P.modbus_baud_default}UL);")
                else:
                    self.em("USART1_Init(9600);")
            if "lcd" in self.feat and self.P.lcd_pins:
                self.em("LCD_Init();")
            if "glcd" in self.feat and self.P.glcd_cfg:
                self.em("GLCD_Init();")
            if "rtc" in self.feat:
                self.em("RTC_Init();")
            if "ep" in self.feat:
                self.em("EPInit();")
            if "servo" in self.feat:
                for p in sorted(self.P.servo_pins):
                    self.em(f'Servo_Init("{p}");')
        self.em("")
        self.em("/* ---- user program ---- */")
        if self.P.program:
            for s in self.P.program.stmts:
                if isinstance(s, (NChip, NDefine, NOption)):
                    continue
                self.st(s)
        self.em("")
        # ---- F5: auto-flush EP cache before exit ----
        if "ep" in self.feat and not self.sim:
            self.em("EPFlush();")
        if self.sim:
            self.em("sim_shutdown();")
        elif "modbus" in self.feat and self.P.modbus_slave:
            self.em("while (1) { MB_SlavePoll(); }")
        else:
            self.em('while (1) { __asm volatile("wfi"); }')
        self.em("return 0;")
        self.dec()
        self.em("}")
        self.em("")

    def subprograms(self):
        for name, sub in self.P.subs.items():
            ps = ", ".join(f"{self.ct(t)} {p.lower()}" for p, t in sub.params) or "void"
            self.em(f"void {name.lower()}({ps}) {{")
            self.inc()
            for s in sub.body:
                self.st(s)
            self.dec()
            self.em("}")
            self.em("")
        for name, fn in self.P.funcs.items():
            ps = ", ".join(f"{self.ct(t)} {p.lower()}" for p, t in fn.params) or "void"
            self.em(f"{self.ct(fn.ret)} {name.lower()}({ps}) {{")
            self.inc()
            for s in fn.body:
                self.st(s)
            self.em(f"return ({self.ct(fn.ret)})0;")
            self.dec()
            self.em("}")
            self.em("")

    def runtimes(self):
        if self.sim:
            if "pid" in self.feat:
                self.rt_pid()
                if self.P.pid_autotune_used:
                    self.rt_pid_autotune()
            # ---- v9.59 V2b: SIM_HAL already defines adc_filter_ema /
            #      adc_filter_sma. Do not re-emit them here. ----
            # ---- v9.59 V6b: IRQ glue has no sim mapping. Emit per-source
            #      stubs; runtimes() precedes main() so these are defined
            #      before every call. EV() comes from sim_hal.h. ----
            if "irq" in self.feat:
                self.em('void IRQ_EnableAll(void){ EV("IRQ:EN"); }')
                self.em('void IRQ_DisableAll(void){ EV("IRQ:DIS"); }')
                for s in sorted(self.P.irqs):
                    self.em(f'void IRQ_Reg_{s}(uint8_t prio){{ (void)prio; '
                            f'EV("IRQ:REG:{s}:%u",(unsigned)prio); }}')
            return
        mcu = MCUS[self.P.chip or "STM32F103C8"]
        self.rt_clock(mcu)
        self.rt_delay(mcu)
        self.rt_millis()
        self.rt_gpio_helpers(mcu)
        self.rt_gpio_autoinit(mcu)
        if any(f in self.feat for f in ("uart", "print", "proto", "modbus")):
            self.rt_uart(mcu)
        if "adc" in self.feat:
            self.rt_adc(mcu)
            # ---- I1: emit filter helpers on ARM only when filters are used ----
            if self.P.adc_filters_used["ema"] or self.P.adc_filters_used["sma"]:
                self.rt_adc_filters()
        if "pid" in self.feat:
            self.rt_pid()
            if self.P.pid_autotune_used:
                self.rt_pid_autotune()
        if "lcd" in self.feat:
            self.rt_lcd(mcu)
        if "glcd" in self.feat:
            self.rt_glcd(mcu)
        if "pwm" in self.feat:
            self.rt_pwm(mcu)
        if "spi" in self.feat:
            self.rt_spi(mcu)
        if "i2c" in self.feat:
            self.rt_i2c(mcu)
        if "modbus" in self.feat:
            self.rt_modbus(mcu)
        if "irq" in self.feat:
            self.rt_irq(mcu)
        if "wdg" in self.feat:
            self.rt_wdg()
        if "rtc" in self.feat:
            self.rt_rtc(mcu)
        if "ep" in self.feat:
            self.rt_ep(mcu)
        if "stepper" in self.feat:
            self.rt_stepper(mcu)
        if "servo" in self.feat:
            self.rt_servo(mcu)
        if "keypad" in self.feat:
            self.rt_keypad()
        if "ledmatrix" in self.feat:
            self.rt_ledmatrix()
        if "sevenseg" in self.feat:
            self.rt_sevenseg()
        if "scope" in self.feat:
            self.em("void sim_scope(uint8_t ch,float v){(void)ch;(void)v;}")
        if "logic" in self.feat:
            self.em("void sim_logic(uint8_t ch,uint8_t v){(void)ch;(void)v;}")

    def rt_clock(self, mcu):
        self.em("static volatile uint32_t clk_error = 0;")
        self.em("static uint8_t clk_done = 0;")
        self.em("void SystemClock_Config(void) {")
        self.inc()
        self.em("if (clk_done) return;")
        self.em("clk_done = 1;")
        self.em("*(volatile uint32_t*)RCC_BASE |= 1U;")
        self.em("while (!(*(volatile uint32_t*)RCC_BASE & 2U));")
        self.em("{ uint32_t c = *(volatile uint32_t*)RCC_BASE; c &= ~3U;")
        self.em("  *(volatile uint32_t*)RCC_BASE = c; }")
        self.em("while ((*(volatile uint32_t*)RCC_CFGR & 0xCU) != 0U);")
        self.em("*(volatile uint32_t*)RCC_BASE &= ~(1U<<24);")
        self.em("{ uint32_t t=0; while ((*(volatile uint32_t*)RCC_BASE & (1U<<25)) && ++t<100000UL); }")
        if mcu.cpu == "cortex-m3":
            self.em("{ uint32_t t=0;")
            self.em("  *(volatile uint32_t*)RCC_BASE |= (1U<<16);")
            self.em("  while (!(*(volatile uint32_t*)RCC_BASE & (1U<<17))) {")
            self.em("    if (++t > 100000UL) { clk_error = 1; break; } } }")
            self.em("if (clk_error) {")
            self.inc()
            self.em("*(volatile uint32_t*)FLASH_ACR = (*(volatile uint32_t*)FLASH_ACR & ~7U) | (1U<<4);")
            self.em("return;")
            self.dec()
            self.em("}")
            self.em("*(volatile uint32_t*)FLASH_ACR = (*(volatile uint32_t*)FLASH_ACR & ~7U) | 2U | (1U<<4);")
            self.em("{ uint32_t c = *(volatile uint32_t*)RCC_CFGR;")
            self.em("  c &= ~(0x3FU<<16);")
            self.em("  c |= (1U<<16);")
            self.em("  c |= (0x7U<<18);")
            self.em("  c &= ~(0xFU<<4);")
            self.em("  c &= ~(0x7U<<8);  c |= (0x4U<<8);")
            self.em("  c &= ~(0x7U<<11);")
            self.em("  *(volatile uint32_t*)RCC_CFGR = c; }")
        else:
            lat = 3 if self.P.mhz >= 90 else 2
            self.em(f"*(volatile uint32_t*)FLASH_ACR = (*(volatile uint32_t*)FLASH_ACR & ~0xFU) | {lat}U | 0x700U;")
            if self.P.mhz >= 100:
                self.em("{ uint32_t p = (16U<<0)|(200U<<6)|(0U<<16)|(0U<<22)|(4U<<24);")
            else:
                self.em("{ uint32_t p = (16U<<0)|(336U<<6)|(1U<<16)|(0U<<22)|(7U<<24);")
            self.em("  *(volatile uint32_t*)RCC_PLLCFGR = p; }")
            self.em("{ uint32_t c = *(volatile uint32_t*)RCC_CFGR;")
            self.em("  c &= ~0xFCF0U;")
            self.em("  c |= (0x5U<<10);")
            self.em("  c |= (0x4U<<13);")
            self.em("  *(volatile uint32_t*)RCC_CFGR = c; }")
        self.em("*(volatile uint32_t*)RCC_BASE |= (1U<<24);")
        self.em("{ uint32_t t=0; while (!(*(volatile uint32_t*)RCC_BASE & (1U<<25))) { if (++t>200000UL) { clk_error=1; break; } } }")
        self.em("if (clk_error) return;")
        self.em("{ uint32_t c = *(volatile uint32_t*)RCC_BASE;")
        self.em("  c = (c & ~3U) | 2U; *(volatile uint32_t*)RCC_BASE = c; }")
        self.em("{ uint32_t t=0; while (((*(volatile uint32_t*)RCC_CFGR & 0xCU) != 0x8U) && ++t<100000UL); }")
        self.dec()
        self.em("}")
        self.em("")

    def rt_delay(self, mcu):
        # ---- E5: DWT cycle-counter delay on BOTH Cortex-M3 and Cortex-M4 ----
        self.em("/* E5: DWT cycle-counter delay, identical on Cortex-M3 and M4. */")
        self.em("void delay_us(uint32_t us) {")
        self.inc()
        self.em("*(volatile uint32_t*)0xE000EDFC |= (1UL<<24);")
        self.em("*(volatile uint32_t*)0xE0001000 |= 1UL;")
        self.em("uint32_t start = *(volatile uint32_t*)0xE0001004;")
        self.em("uint32_t ticks = (SYSCLK_HZ/1000000UL)*us;")
        self.em("while ((*(volatile uint32_t*)0xE0001004 - start) < ticks);")
        self.dec()
        self.em("}")
        self.em("void delay_ms(uint32_t ms) { while (ms--) delay_us(1000); }")
        self.em("void delay_s(uint32_t s) { while (s--) delay_ms(1000); }")
        self.em("")

    def rt_millis(self):
        self.em("static volatile uint32_t _ms = 0;")
        self.em("void SysTick_Handler(void) { _ms++; }")
        self.em("uint32_t millis(void) { return _ms; }")
        self.em("")

    def rt_gpio_helpers(self, mcu):
        bs = mcu.bsrr
        if mcu.cpu == "cortex-m3":
            self.em("void GPIO_AF_F1(uint32_t port,uint8_t pin,uint8_t cfg) {")
            self.inc()
            self.em("uint32_t off = (pin<8)?0x00:0x04;")
            self.em("uint32_t sh = (pin&7)*4;")
            self.em("uint32_t r = *(volatile uint32_t*)(port+off);")
            self.em("r &= ~(0xFUL<<sh); r |= ((uint32_t)cfg<<sh);")
            self.em("*(volatile uint32_t*)(port+off) = r;")
            self.dec()
            self.em("}")
        else:
            self.em("void GPIO_AF_F4(uint32_t port,uint8_t pin,uint8_t ot,uint8_t pu,uint8_t af) {")
            self.inc()
            self.em("uint32_t s2 = pin*2;")
            self.em("{ uint32_t r=*(volatile uint32_t*)(port+0x00); r&=~(3UL<<s2); r|=(2UL<<s2); *(volatile uint32_t*)(port+0x00)=r; }")
            self.em("{ uint32_t r=*(volatile uint32_t*)(port+0x04); if(ot) r|=(1UL<<pin); else r&=~(1UL<<pin); *(volatile uint32_t*)(port+0x04)=r; }")
            self.em("{ uint32_t r=*(volatile uint32_t*)(port+0x08); r&=~(3UL<<s2); r|=(2UL<<s2); *(volatile uint32_t*)(port+0x08)=r; }")
            self.em("{ uint32_t r=*(volatile uint32_t*)(port+0x0C); r&=~(3UL<<s2); r|=((uint32_t)pu<<s2); *(volatile uint32_t*)(port+0x0C)=r; }")
            self.em("{ uint32_t off=(pin<8)?0x20:0x24; uint32_t sh=(pin&7)*4;")
            self.em("  uint32_t r=*(volatile uint32_t*)(port+off); r&=~(0xFUL<<sh); r|=((uint32_t)af<<sh);")
            self.em("  *(volatile uint32_t*)(port+off)=r; }")
            self.dec()
            self.em("}")
        self.em("")
        self.em(f"#define PIN_HI(port,pin) (*(volatile uint32_t*)((port)+{bs}) = (1UL<<(pin)))")
        self.em(f"#define PIN_LO(port,pin) (*(volatile uint32_t*)((port)+{bs}) = (1UL<<((pin)+16)))")
        self.em("void GPIO_Out(uint32_t port,uint8_t pin,uint8_t v) {")
        self.inc()
        self.em("if (v) PIN_HI(port,pin); else PIN_LO(port,pin);")
        self.dec()
        self.em("}")
        idr = "0x08" if mcu.cpu == "cortex-m3" else "0x10"
        self.em("uint8_t GPIO_In(uint32_t port,uint8_t pin) {")
        self.inc()
        self.em(f"return (*(volatile uint32_t*)(port+{idr}) >> pin) & 1U;")
        self.dec()
        self.em("}")
        self.em("")

    def rt_gpio_autoinit(self, mcu):
        self.em("void GPIO_AutoInit(void) {")
        self.inc()
        ports = set()
        for p in list(self.auto_out) + list(self.auto_in):
            try:
                ports.add(parse_pin(p)[0])
            except ValueError:
                pass
        m = MCUS[self.P.chip or "STM32F103C8"]
        if any(f in self.feat for f in ("uart", "print", "proto", "modbus")):
            for u in m.uarts:
                if u in UART_PINS:
                    ports.add(UART_PINS[u][0][0])
                    ports.add(UART_PINS[u][1][0])
        if "spi" in self.feat:
            for s in m.spis:
                if s in SPI_PINS:
                    for pp, _ in SPI_PINS[s]:
                        ports.add(pp)
        if "i2c" in self.feat:
            for i in m.i2cs:
                if i in I2C_PINS:
                    for pp, _ in I2C_PINS[i]:
                        ports.add(pp)
        if "pwm" in self.feat or "servo" in self.feat:
            ports.add("A")
            ports.add("B")
        if ports:
            if mcu.cpu == "cortex-m3":
                bits = sum(1 << (2 + "ABC".index(p)) for p in sorted(ports) if p in "ABC")
                self.em(f"*(volatile uint32_t*)RCC_APB2ENR |= 0x{bits:08X}U;")
            else:
                bits = sum(1 << "ABC".index(p) for p in sorted(ports) if p in "ABC")
                self.em(f"*(volatile uint32_t*)RCC_AHB1ENR |= 0x{bits:08X}U;")
            self.em("delay_us(2);")
        for pin in sorted(self.auto_out):
            try:
                port, n = parse_pin(pin)
            except ValueError:
                continue
            if mcu.cpu == "cortex-m3":
                self.em(f"GPIO_AF_F1(GPIO_BASE_{port},{n},0x2);")
            else:
                self.em(f"{{ uint32_t r=*(volatile uint32_t*)(GPIO_BASE_{port}+0x00);")
                self.em(f"  r&=~(3UL<<{n*2}); r|=(1UL<<{n*2});")
                self.em(f"  *(volatile uint32_t*)(GPIO_BASE_{port}+0x00)=r; }}")
        if self.auto_in:
            self.em("/* AUTO INPUT pins: honor pull configuration */")
        # ---- I2 + V1: per-pin pull configuration ----
        for pin in sorted(self.auto_in):
            try:
                port, n = parse_pin(pin)
            except ValueError:
                continue
            pull = self.P.gpio_pulls.get(pin, "PULL_UP")
            if mcu.cpu == "cortex-m3":
                # F103 input modes via CRL/CRH:
                #   PULL_UP   CNF=10 MODE=00 ODR=1  -> cfg 0x8, then PIN_HI
                #   PULL_DOWN CNF=10 MODE=00 ODR=0  -> cfg 0x8, then PIN_LO
                #   NONE      CNF=01 MODE=00        -> cfg 0x4 (floating)
                if pull == "PULL_UP":
                    self.em(f"GPIO_AF_F1(GPIO_BASE_{port},{n},0x8);")
                    self.em(f"PIN_HI(GPIO_BASE_{port},{n});")
                elif pull == "PULL_DOWN":
                    self.em(f"GPIO_AF_F1(GPIO_BASE_{port},{n},0x8);")
                    self.em(f"PIN_LO(GPIO_BASE_{port},{n});")
                else:
                    self.em(f"GPIO_AF_F1(GPIO_BASE_{port},{n},0x4);")
            else:
                # F4: MODER=00 (input); PUPDR selects the pull.
                #   PULL_UP=01, PULL_DOWN=10, NONE=00
                pupdr = {"PULL_UP": 1, "PULL_DOWN": 2, "NONE": 0}[pull]
                self.em(f"{{ uint32_t r=*(volatile uint32_t*)(GPIO_BASE_{port}+0x00);")
                self.em(f"  r&=~(3UL<<{n*2}); *(volatile uint32_t*)(GPIO_BASE_{port}+0x00)=r;")
                self.em(f"  uint32_t q=*(volatile uint32_t*)(GPIO_BASE_{port}+0x0C);")
                # ---- v9.59 V1: balanced parentheses ----
                self.em(f"  q&=~(3UL<<{n*2}); q|=({pupdr}UL<<{n*2});")
                self.em(f"  *(volatile uint32_t*)(GPIO_BASE_{port}+0x0C)=q; }}")
        if not self.auto_out and not self.auto_in:
            self.em("/* no GPIO pins used */")
        self.dec()
        self.em("}")
        self.em("")

    def rt_uart(self, mcu):
        for u in mcu.uarts:
            if u not in UART_PINS:
                continue
            (tp, tn), (rp, rn) = UART_PINS[u]
            base = f"{u}_BASE"
            if u in ("USART1", "USART6"):
                rcc = "RCC_APB2ENR"
                if u == "USART1" and mcu.cpu == "cortex-m3":
                    bit = 14
                elif u == "USART1":
                    bit = 4
                else:
                    bit = 5
                pclk = "SYSCLK_HZ" if mcu.cpu == "cortex-m4" else "72000000UL"
            else:
                rcc, bit = "RCC_APB1ENR", 17
                pclk = "(SYSCLK_HZ/2)" if mcu.cpu == "cortex-m4" else "36000000UL"
            self.em(f"void {u}_Init(uint32_t baud) {{")
            self.inc()
            if mcu.cpu == "cortex-m3":
                for p in sorted({tp, rp}):
                    self.em(f"*(volatile uint32_t*)RCC_APB2ENR |= (1<<{2+'ABC'.index(p)});")
                self.em(f"GPIO_AF_F1(GPIO_BASE_{tp},{tn},0xB);")
                self.em(f"GPIO_AF_F1(GPIO_BASE_{rp},{rn},0x4);")
            else:
                for p in sorted({tp, rp}):
                    self.em(f"*(volatile uint32_t*)RCC_AHB1ENR |= (1<<{'ABC'.index(p)});")
                self.em(f"GPIO_AF_F4(GPIO_BASE_{tp},{tn},0,0,7);")
                self.em(f"GPIO_AF_F4(GPIO_BASE_{rp},{rn},0,1,7);")
            self.em(f"*(volatile uint32_t*){rcc} |= (1<<{bit});")
            self.em(f"*(volatile uint32_t*)({base}+0x08) = ({pclk} + baud/2)/baud;")
            self.em(f"*(volatile uint32_t*)({base}+0x0C) |= (1<<13)|(1<<3)|(1<<2);")
            if u == "USART1" and "modbus" in self.feat:
                self.em("mb_baud = baud;")
            self.dec()
            self.em("}")
            sfx = u.replace("USART", "UART")
            # ---- D4: SR=0x00, DR=0x04 on every family ----
            sr = "0x00"
            dr = "0x04"
            self.em(f"void {sfx}_SendByte(uint8_t b) {{")
            self.inc()
            self.em(f"while (!(*(volatile uint32_t*)({base}+{sr}) & (1<<7)));")
            self.em(f"*(volatile uint32_t*)({base}+{dr}) = b;")
            self.dec()
            self.em("}")
            self.em(f"uint8_t {sfx}_RecvByte(void) {{")
            self.inc()
            self.em(f"while (!(*(volatile uint32_t*)({base}+{sr}) & (1<<5)));")
            self.em(f"return (uint8_t)(*(volatile uint32_t*)({base}+{dr}) & 0xFF);")
            self.dec()
            self.em("}")
            self.em("")
        self.em("void uart_print_str(const char* s) { while (*s) UART1_SendByte((uint8_t)*s++); }")
        self.em("void uart_print_int(int32_t v) {")
        self.inc()
        self.em("char b[12]; int i=0;")
        self.em("if (v<0) { UART1_SendByte('-'); v=-v; }")
        self.em("if (v==0) { UART1_SendByte('0'); return; }")
        self.em("while (v>0) { b[i++]='0'+(v%10); v/=10; }")
        self.em("while (i--) UART1_SendByte(b[i]);")
        self.dec()
        self.em("}")
        self.em("void uart_print_float(float v) {")
        self.inc()
        self.em("if (v<0) { UART1_SendByte('-'); v=-v; }")
        self.em("int32_t ip=(int32_t)v; uart_print_int(ip); UART1_SendByte('.');")
        self.em("int32_t fp=(int32_t)((v-ip)*100.0f); if (fp<0) fp=-fp;")
        self.em("if (fp<10) UART1_SendByte('0'); uart_print_int(fp);")
        self.dec()
        self.em("}")
        self.em("")

    def rt_adc(self, mcu):
        self.em("static uint8_t adc_ready=0;")
        # ---- D10: configure only the requested channel's pin ----
        self.em("static void adc_pin(uint8_t ch) {")
        self.inc()
        self.em("switch (ch) {")
        self.inc()
        for ch in sorted(ADC_PINS):
            port, pin = ADC_PINS[ch]
            pidx = "ABC".index(port)
            self.em(f"case {ch}:")
            self.inc()
            if mcu.cpu == "cortex-m3":
                self.em(f"*(volatile uint32_t*)RCC_APB2ENR |= (1UL<<{2+pidx});")
                self.em("delay_us(2);")
                self.em(f"GPIO_AF_F1(GPIO_BASE_{port},{pin},0x0);")
            else:
                self.em(f"*(volatile uint32_t*)RCC_AHB1ENR |= (1UL<<{pidx});")
                self.em("delay_us(2);")
                self.em(f"{{ uint32_t r=*(volatile uint32_t*)(GPIO_BASE_{port}+0x00);")
                self.em(f"  r |= (3UL<<{pin*2});")
                self.em(f"  *(volatile uint32_t*)(GPIO_BASE_{port}+0x00)=r; }}")
            self.em("break;")
            self.dec()
        self.em("default: break;")
        self.dec()
        self.em("}")
        self.dec()
        self.em("}")
        self.em("static void ADC1_Setup(void) {")
        self.inc()
        if mcu.cpu == "cortex-m3":
            self.em("*(volatile uint32_t*)RCC_APB2ENR |= (1<<9);")
            self.em("*(volatile uint32_t*)RCC_CFGR = (*(volatile uint32_t*)RCC_CFGR & ~(3UL<<14)) | (3UL<<14);")
        else:
            self.em("*(volatile uint32_t*)RCC_APB2ENR |= (1<<8);")
            self.em("*(volatile uint32_t*)(ADC_COMMON+0x04) = (*(volatile uint32_t*)(ADC_COMMON+0x04) & ~(3UL<<16)) | (1UL<<16);")
        self.em("*(volatile uint32_t*)(ADC1_BASE+0x04)=0;")
        self.em("*(volatile uint32_t*)(ADC1_BASE+0x08)=0;")
        self.em("*(volatile uint32_t*)(ADC1_BASE+0x0C)=0x07FFFFFFUL;")
        self.em("*(volatile uint32_t*)(ADC1_BASE+0x10)=0x07FFFFFFUL;")
        self.em("*(volatile uint32_t*)(ADC1_BASE+0x2C)=0;")
        self.em("*(volatile uint32_t*)(ADC1_BASE+0x08) |= 1UL;")
        self.em("delay_us(20);")
        if mcu.cpu == "cortex-m3":
            self.em("*(volatile uint32_t*)(ADC1_BASE+0x08) |= (1UL<<3);")
            self.em("delay_us(2);")
            self.em("*(volatile uint32_t*)(ADC1_BASE+0x08) |= (1UL<<2);")
            self.em("while (*(volatile uint32_t*)(ADC1_BASE+0x08) & (1UL<<2));")
        self.dec()
        self.em("}")
        self.em("uint16_t ReadAd12_Raw(uint8_t u,uint8_t ch) {")
        self.inc()
        self.em("(void)u;")
        self.em("if (ch>15) return 0;")
        self.em("if (!adc_ready) { ADC1_Setup(); adc_ready=1; }")
        self.em("adc_pin(ch);")
        self.em("*(volatile uint32_t*)(ADC1_BASE+0x34) = ch & 0x1FUL;")
        sw = "(1UL<<20)" if mcu.cpu == "cortex-m3" else "(1UL<<30)"
        self.em(f"*(volatile uint32_t*)(ADC1_BASE+0x08) |= {sw};")
        self.em("while (!(*(volatile uint32_t*)(ADC1_BASE+0x00) & (1UL<<1)));")
        self.em("*(volatile uint32_t*)(ADC1_BASE+0x00) &= ~(1UL<<1);")
        self.em("return (uint16_t)(*(volatile uint32_t*)(ADC1_BASE+0x4C) & 0xFFFUL);")
        self.dec()
        self.em("}")
        self.em("float ReadAd12_Scaled(uint8_t u,uint8_t ch,float lo,float hi) {")
        self.inc()
        self.em("uint16_t r = ReadAd12_Raw(u,ch);")
        self.em("return lo + (hi-lo)*((float)r/4095.0f);")
        self.dec()
        self.em("}")
        self.em("")

    # ========================================================================
    # I1: ADC filter runtime helpers (ARM only; SIM_HAL provides the sim copy)
    # ========================================================================
    def rt_adc_filters(self):
        if self.P.adc_filters_used["ema"]:
            self.em("/* I1: EMA — exponential moving average */")
            self.em("float adc_filter_ema(uint8_t ch, float raw, float alpha) {")
            self.inc()
            self.em("if (ch >= 16) return raw;")
            self.em("if (!__adc_ema_init[ch]) {")
            self.inc()
            self.em("__adc_ema_filt[ch] = raw;")
            self.em("__adc_ema_init[ch] = 1;")
            self.em("return raw;")
            self.dec()
            self.em("}")
            self.em("__adc_ema_filt[ch] = (alpha * raw) + ((1.0f - alpha) * __adc_ema_filt[ch]);")
            self.em("return __adc_ema_filt[ch];")
            self.dec()
            self.em("}")
            self.em("")
        if self.P.adc_filters_used["sma"]:
            self.em("/* I1: SMA — simple moving average, circular buffer */")
            self.em("float adc_filter_sma(uint8_t ch, float raw, uint8_t window) {")
            self.inc()
            self.em("if (ch >= 16 || window < 1 || window > 32) return raw;")
            self.em("if (!__adc_sma_init[ch]) {")
            self.inc()
            self.em("for (uint8_t i = 0; i < window; i++) __adc_sma_buf[ch][i] = raw;")
            self.em("__adc_sma_sum[ch] = raw * (float)window;")
            self.em("__adc_sma_init[ch] = 1;")
            self.em("return raw;")
            self.dec()
            self.em("}")
            self.em("__adc_sma_sum[ch] -= __adc_sma_buf[ch][__adc_sma_idx[ch]];")
            self.em("__adc_sma_buf[ch][__adc_sma_idx[ch]] = raw;")
            self.em("__adc_sma_sum[ch] += raw;")
            self.em("__adc_sma_idx[ch] = (__adc_sma_idx[ch] + 1) % window;")
            self.em("return __adc_sma_sum[ch] / (float)window;")
            self.dec()
            self.em("}")
            self.em("")

    def rt_pid(self):
        self.em("void PID_SetMode(uint8_t m) {")
        self.inc()
        self.em("if (m == pid_mode) return;")
        self.em("if (m == 1) {")
        self.inc()
        self.em("float e = pid_sp - pid_pv;")
        self.em("pid_prev = e;")
        self.dec()
        self.em("}")
        self.em("pid_mode = m;")
        self.dec()
        self.em("}")
        self.em("void PID_ManOut(float v) {")
        self.inc()
        self.em("if (v > 100.0f) v = 100.0f;")
        self.em("if (v < 0.0f) v = 0.0f;")
        self.em("pid_out = v;")
        self.dec()
        self.em("}")
        self.em("/* Live setpoint: does NOT reset the integral. */")
        self.em("void PID_SetSP(float v) { pid_sp = v; }")
        self.em("/* Live gains: does NOT reset the integral. */")
        self.em("void PID_Gains(float kp,float ki,float kd) {")
        self.inc()
        self.em("pid_kp = kp; pid_ki = ki; pid_kd = kd;")
        self.dec()
        self.em("}")
        self.em("void PID_Compute(void) {")
        self.inc()
        self.em("uint32_t now = millis();")
        self.em("float dt = (now - pid_tm)*0.001f; pid_tm = now;")
        self.em("if (dt <= 0.0f) dt = 0.001f;")
        self.em("float e = pid_sp - pid_pv;")
        # ---- v9.59 V4a: at_compute() exists only when autotune is used.
        #      Emitting the call unconditionally broke every PID program. ----
        if self.P.pid_autotune_used:
            self.em("if (pid_mode == 2) { at_compute(); return; }")
        self.em("if (pid_mode == 0) {")
        self.inc()
        self.em("pid_prev = e;")
        self.em("if (pid_ki != 0.0f) pid_int = (pid_out - pid_kp*e)/pid_ki;")
        self.em("return;")
        self.dec()
        self.em("}")
        self.em("float P = pid_kp*e;")
        self.em("pid_int += e*dt;")
        self.em("if (pid_int > 1000.0f) pid_int = 1000.0f;")
        self.em("if (pid_int < -1000.0f) pid_int = -1000.0f;")
        self.em("float I = pid_ki*pid_int;")
        self.em("float D = pid_kd*((e-pid_prev)/dt); pid_prev = e;")
        self.em("pid_out = P+I+D;")
        self.em("if (pid_out > 100.0f) pid_out = 100.0f;")
        self.em("if (pid_out < 0.0f) pid_out = 0.0f;")
        self.dec()
        self.em("}")
        self.em("")

    def rt_pid_autotune(self):
        self.em("/* H4: Ziegler-Nichols autotune via relay feedback */")
        self.em("static uint8_t at_state = 0;")
        self.em("static uint32_t at_last_ms = 0;")
        self.em("static uint32_t at_start_ms = 0;")
        self.em("static float at_relay_d = 0.0f;")
        self.em("static float at_prev_err = 0.0f;")
        self.em("static uint32_t at_last_cross_ms = 0;")
        self.em("static float at_half_periods[8];")
        self.em("static uint8_t at_cross_count = 0;")
        self.em("static float at_peak_max = -1e30f;")
        self.em("static float at_peak_min = 1e30f;")
        self.em("static float at_ku = 0.0f;")
        self.em("static float at_tu = 0.0f;")
        self.em("static float at_kp_t = 0.0f;")
        self.em("static float at_ki_t = 0.0f;")
        self.em("static float at_kd_t = 0.0f;")
        self.em("")
        self.em("void PID_Autotune(float relay_amp) {")
        self.inc()
        self.em("at_state = 1;")
        self.em("at_relay_d = relay_amp;")
        self.em("at_start_ms = millis();")
        self.em("at_last_ms = at_start_ms;")
        self.em("at_prev_err = pid_sp - pid_pv;")
        self.em("at_last_cross_ms = 0;")
        self.em("at_cross_count = 0;")
        self.em("at_peak_max = -1e30f;")
        self.em("at_peak_min = 1e30f;")
        self.em("pid_mode = 2;")
        self.dec()
        self.em("}")
        self.em("")
        self.em("uint8_t PID_Tuned(void) {")
        self.inc()
        self.em("if (at_state == 2) return 1;")
        self.em("if (at_state == 3) return 255;")
        self.em("return 0;")
        self.dec()
        self.em("}")
        self.em("")
        self.em("float PID_TuneKP(void) { return at_kp_t; }")
        self.em("float PID_TuneKI(void) { return at_ki_t; }")
        self.em("float PID_TuneKD(void) { return at_kd_t; }")
        self.em("")
        self.em("static void at_compute(void) {")
        self.inc()
        self.em("uint32_t now = millis();")
        self.em("if (now == at_last_ms) return;")
        self.em("at_last_ms = now;")
        self.em("float err = pid_sp - pid_pv;")
        self.em("if (pid_pv > at_peak_max) at_peak_max = pid_pv;")
        self.em("if (pid_pv < at_peak_min) at_peak_min = pid_pv;")
        self.em("if ((at_prev_err > 0.0f && err <= 0.0f) || (at_prev_err < 0.0f && err >= 0.0f)) {")
        self.inc()
        self.em("if (at_last_cross_ms > 0 && at_cross_count < 8) {")
        self.inc()
        self.em("at_half_periods[at_cross_count] = (float)(now - at_last_cross_ms);")
        self.em("at_cross_count++;")
        self.dec()
        self.em("}")
        self.em("at_last_cross_ms = now;")
        self.dec()
        self.em("}")
        self.em("at_prev_err = err;")
        self.em("pid_out = (err > 0.0f) ? at_relay_d : -at_relay_d;")
        self.em("if (at_cross_count >= 8) {")
        self.inc()
        self.em("float tu_sum = 0.0f;")
        self.em("for (uint8_t i = 4; i < 8; i++) tu_sum += at_half_periods[i];")
        self.em("at_tu = tu_sum / 2.0f / 1000.0f;")
        self.em("float a = (at_peak_max - at_peak_min) / 2.0f;")
        self.em("if (a < 0.001f) { at_state = 3; pid_mode = 1; return; }")
        self.em("at_ku = (4.0f * at_relay_d) / (3.14159265f * a);")
        self.em("at_kp_t = 0.6f * at_ku;")
        self.em("at_ki_t = at_kp_t / (0.5f * at_tu);")
        self.em("at_kd_t = at_kp_t * 0.125f * at_tu;")
        self.em("if (at_kp_t > 1000.0f) at_kp_t = 1000.0f;")
        self.em("if (at_ki_t > 1000.0f) at_ki_t = 1000.0f;")
        self.em("if (at_kd_t > 1000.0f) at_kd_t = 1000.0f;")
        self.em("if (at_kp_t < 0.0f) at_kp_t = 0.0f;")
        self.em("if (at_ki_t < 0.0f) at_ki_t = 0.0f;")
        self.em("if (at_kd_t < 0.0f) at_kd_t = 0.0f;")
        self.em("pid_kp = at_kp_t;")
        self.em("pid_ki = at_ki_t;")
        self.em("pid_kd = at_kd_t;")
        self.em("at_state = 2;")
        self.em("pid_mode = 1;")
        self.em("pid_int = 0.0f;")
        self.em("pid_prev = 0.0f;")
        self.dec()
        self.em("}")
        self.em("if ((now - at_start_ms) > 120000UL && at_cross_count < 8) {")
        self.inc()
        self.em("at_state = 3;")
        self.em("pid_mode = 1;")
        self.dec()
        self.em("}")
        self.dec()
        self.em("}")
        self.em("")

    def rt_lcd(self, mcu):
        lp = self.P.lcd_pins or {}
        sm = {"LCD_RS": "RS", "LCD_EN": "EN", "LCD_D4": "D4",
              "LCD_D5": "D5", "LCD_D6": "D6", "LCD_D7": "D7"}
        for k, s in sm.items():
            port, n = parse_pin(lp.get(k, "PB0"))
            self.em(f"#define LCD_{s}_PORT GPIO_BASE_{port}")
            self.em(f"#define LCD_{s}_PIN {n}")
        self.em("static void LCD_W4(uint8_t d) {")
        self.inc()
        for i, s in enumerate(("D4", "D5", "D6", "D7")):
            self.em(f"GPIO_Out(LCD_{s}_PORT,LCD_{s}_PIN,(d>>{4+i})&1);")
        self.em("GPIO_Out(LCD_EN_PORT,LCD_EN_PIN,1); delay_us(2);")
        self.em("GPIO_Out(LCD_EN_PORT,LCD_EN_PIN,0); delay_us(50);")
        self.dec()
        self.em("}")
        self.em("static void LCD_Cmd(uint8_t c) {")
        self.inc()
        self.em("GPIO_Out(LCD_RS_PORT,LCD_RS_PIN,0); LCD_W4(c); LCD_W4(c<<4); delay_us(2000);")
        self.dec()
        self.em("}")
        self.em("static void LCD_Dat(uint8_t d) {")
        self.inc()
        self.em("GPIO_Out(LCD_RS_PORT,LCD_RS_PIN,1); LCD_W4(d); LCD_W4(d<<4); delay_us(50);")
        self.dec()
        self.em("}")
        self.em("void LCD_Init(void) {")
        self.inc()
        self.em("delay_ms(50); LCD_Cmd(0x33); LCD_Cmd(0x32);")
        self.em("LCD_Cmd(0x28); LCD_Cmd(0x0C); LCD_Cmd(0x06); LCD_Cmd(0x01); delay_ms(2);")
        self.dec()
        self.em("}")
        self.em("void LCD_Clear(void) { LCD_Cmd(0x01); delay_ms(2); }")
        self.em("void LCD_SetCursor(uint8_t c,uint8_t r) { LCD_Cmd(0x80|(r?0x40:0)|c); }")
        self.em("void LCD_Print(const char* s) { while (*s) LCD_Dat((uint8_t)*s++); }")
        self.em("void LCD_PrintInt(int32_t v) {")
        self.inc()
        self.em("char b[12]; int i=0;")
        self.em("if (v<0) { LCD_Dat('-'); v=-v; }")
        self.em("if (v==0) { LCD_Dat('0'); return; }")
        self.em("while (v>0) { b[i++]='0'+(v%10); v/=10; }")
        self.em("while (i--) LCD_Dat(b[i]);")
        self.dec()
        self.em("}")
        self.em("void LCD_PrintFloat(float v) {")
        self.inc()
        self.em("if (v<0) { LCD_Dat('-'); v=-v; }")
        self.em("int32_t ip=(int32_t)v; LCD_PrintInt(ip); LCD_Dat('.');")
        self.em("int32_t fp=(int32_t)((v-ip)*100.0f); if (fp<0) fp=-fp;")
        self.em("if (fp<10) LCD_Dat('0'); LCD_PrintInt(fp);")
        self.dec()
        self.em("}")
        self.em("")
    def rt_glcd(self, mcu):
        cfg = self.P.glcd_cfg or {"kind": "KS0108", "pins": {}}
        kind = cfg["kind"]
        pins = cfg["pins"]
        for k, v in pins.items():
            port, n = parse_pin(v)
            short = k.replace("GLCD_", "")
            self.em(f"#define G_{short}_PORT GPIO_BASE_{port}")
            self.em(f"#define G_{short}_PIN {n}")
        self.em("")
        self.em(FONT5X7)
        self.em("")
        if kind == "KS0108":
            self.em("static void KS_W(uint8_t d,uint8_t chip) {")
            self.inc()
            for i in range(8):
                self.em(f"GPIO_Out(G_D{i}_PORT,G_D{i}_PIN,(d>>{i})&1);")
            self.em("if (chip==0) { GPIO_Out(G_CS1_PORT,G_CS1_PIN,1); GPIO_Out(G_CS2_PORT,G_CS2_PIN,0); }")
            self.em("else { GPIO_Out(G_CS1_PORT,G_CS1_PIN,0); GPIO_Out(G_CS2_PORT,G_CS2_PIN,1); }")
            self.em("GPIO_Out(G_EN_PORT,G_EN_PIN,1); delay_us(2);")
            self.em("GPIO_Out(G_EN_PORT,G_EN_PIN,0); delay_us(2);")
            self.dec()
            self.em("}")
            self.em("static void KS_Cmd(uint8_t c,uint8_t chip) {")
            self.inc()
            self.em("GPIO_Out(G_RS_PORT,G_RS_PIN,0); GPIO_Out(G_RW_PORT,G_RW_PIN,0); KS_W(c,chip);")
            self.dec()
            self.em("}")
            self.em("static void KS_Dat(uint8_t d,uint8_t chip) {")
            self.inc()
            self.em("GPIO_Out(G_RS_PORT,G_RS_PIN,1); GPIO_Out(G_RW_PORT,G_RW_PIN,0); KS_W(d,chip);")
            self.dec()
            self.em("}")
            self.em("void GLCD_Init(void) {")
            self.inc()
            self.em("memset(glcd_buf,0,sizeof(glcd_buf)); glcd_x=0; glcd_y=0; delay_ms(50);")
            self.em("for (uint8_t ch=0; ch<2; ch++) {")
            self.inc()
            self.em("KS_Cmd(0x3F,ch); KS_Cmd(0xC0,ch); KS_Cmd(0xB8,ch); KS_Cmd(0x40,ch);")
            self.dec()
            self.em("}")
            self.em("GLCD_Flush();")
            self.dec()
            self.em("}")
            self.em("void GLCD_Flush(void) {")
            self.inc()
            self.em("for (uint8_t page=0; page<8; page++) {")
            self.inc()
            self.em("for (uint8_t ch=0; ch<2; ch++) {")
            self.inc()
            self.em("KS_Cmd(0xB8|page,ch); KS_Cmd(0x40,ch);")
            self.em("for (uint8_t col=0; col<64; col++) KS_Dat(glcd_buf[page*128+ch*64+col],ch);")
            self.dec()
            self.em("}")
            self.dec()
            self.em("}")
            self.dec()
            self.em("}")
        elif kind == "ST7920_SERIAL":
            self.em("static void ST_Bit(uint8_t b) {")
            self.inc()
            self.em("GPIO_Out(G_DAT_PORT,G_DAT_PIN,b);")
            self.em("GPIO_Out(G_CLK_PORT,G_CLK_PIN,1); delay_us(1);")
            self.em("GPIO_Out(G_CLK_PORT,G_CLK_PIN,0); delay_us(1);")
            self.dec()
            self.em("}")
            self.em("static void ST_Byte(uint8_t b,uint8_t rw,uint8_t rs) {")
            self.inc()
            self.em("for (int i=0;i<5;i++) ST_Bit(1);")
            self.em("ST_Bit(rw&1); ST_Bit(rs&1); ST_Bit(0);")
            self.em("for (int i=7;i>=4;i--) ST_Bit((b>>i)&1);")
            self.em("for (int i=0;i<4;i++) ST_Bit(0);")
            self.em("for (int i=3;i>=0;i--) ST_Bit((b>>i)&1);")
            self.em("for (int i=0;i<4;i++) ST_Bit(0);")
            self.dec()
            self.em("}")
            self.em("static void ST_Cmd(uint8_t c) {")
            self.inc()
            self.em("GPIO_Out(G_CS_PORT,G_CS_PIN,1); ST_Byte(c,0,0);")
            self.em("GPIO_Out(G_CS_PORT,G_CS_PIN,0); delay_us(72);")
            self.dec()
            self.em("}")
            self.em("static void ST_Dat(uint8_t d) {")
            self.inc()
            self.em("GPIO_Out(G_CS_PORT,G_CS_PIN,1); ST_Byte(d,0,1);")
            self.em("GPIO_Out(G_CS_PORT,G_CS_PIN,0); delay_us(72);")
            self.dec()
            self.em("}")
            self.em("void GLCD_Init(void) {")
            self.inc()
            self.em("memset(glcd_buf,0,sizeof(glcd_buf)); glcd_x=0; glcd_y=0; delay_ms(50);")
            self.em("ST_Cmd(0x30); delay_us(120); ST_Cmd(0x30); delay_us(120);")
            self.em("ST_Cmd(0x01); delay_ms(10); ST_Cmd(0x06); ST_Cmd(0x0C);")
            self.em("ST_Cmd(0x34); ST_Cmd(0x36);")
            self.dec()
            self.em("}")
            self.em("void GLCD_Flush(void) {")
            self.inc()
            # ---- A12: ST7920 GDRAM covers two 32-line halves ----
            self.em("for (uint8_t row=0; row<32; row++) {")
            self.inc()
            self.em("ST_Cmd(0x80|row); ST_Cmd(0x80);")
            self.em("for (uint8_t col=0; col<16; col++) {")
            self.inc()
            self.em("uint8_t hi=0, lo=0;")
            self.em("for (uint8_t b=0;b<8;b++) if (glcd_buf[(row/8)*128+col*8+b] & (1<<(row%8))) hi |= (0x80>>b);")
            self.em("for (uint8_t b=0;b<8;b++) if (glcd_buf[((row+32)/8)*128+col*8+b] & (1<<((row+32)%8))) lo |= (0x80>>b);")
            self.em("ST_Dat(hi); ST_Dat(lo);")
            self.dec()
            self.em("}")
            self.dec()
            self.em("}")
            self.dec()
            self.em("}")
        else:
            self.em("static void SP_W(uint8_t d) {")
            self.inc()
            for i in range(8):
                self.em(f"GPIO_Out(G_D{i}_PORT,G_D{i}_PIN,(d>>{i})&1);")
            self.em("GPIO_Out(G_EN_PORT,G_EN_PIN,1); delay_us(2);")
            self.em("GPIO_Out(G_EN_PORT,G_EN_PIN,0); delay_us(50);")
            self.dec()
            self.em("}")
            self.em("static void SP_Cmd(uint8_t c) {")
            self.inc()
            self.em("GPIO_Out(G_RS_PORT,G_RS_PIN,0); GPIO_Out(G_RW_PORT,G_RW_PIN,0);")
            self.em("GPIO_Out(G_CS_PORT,G_CS_PIN,1); SP_W(c); GPIO_Out(G_CS_PORT,G_CS_PIN,0);")
            self.dec()
            self.em("}")
            self.em("static void SP_Dat(uint8_t d) {")
            self.inc()
            self.em("GPIO_Out(G_RS_PORT,G_RS_PIN,1); GPIO_Out(G_RW_PORT,G_RW_PIN,0);")
            self.em("GPIO_Out(G_CS_PORT,G_CS_PIN,1); SP_W(d); GPIO_Out(G_CS_PORT,G_CS_PIN,0);")
            self.dec()
            self.em("}")
            self.em("void GLCD_Init(void) {")
            self.inc()
            self.em("memset(glcd_buf,0,sizeof(glcd_buf)); glcd_x=0; glcd_y=0;")
            self.em("GPIO_Out(G_PSB_PORT,G_PSB_PIN,1);")
            self.em("GPIO_Out(G_RST_PORT,G_RST_PIN,1); delay_ms(1);")
            self.em("GPIO_Out(G_RST_PORT,G_RST_PIN,0); delay_ms(5);")
            self.em("GPIO_Out(G_RST_PORT,G_RST_PIN,1); delay_ms(50);")
            self.em("SP_Cmd(0x30); delay_us(120); SP_Cmd(0x30); delay_us(120);")
            self.em("SP_Cmd(0x01); delay_ms(10); SP_Cmd(0x06); SP_Cmd(0x0C);")
            self.em("SP_Cmd(0x34); SP_Cmd(0x36);")
            self.dec()
            self.em("}")
            self.em("void GLCD_Flush(void) {")
            self.inc()
            # ---- A12 again: same row+32 correction for parallel ST7920 ----
            self.em("for (uint8_t row=0; row<32; row++) {")
            self.inc()
            self.em("SP_Cmd(0x80|row); SP_Cmd(0x80);")
            self.em("for (uint8_t col=0; col<16; col++) {")
            self.inc()
            self.em("uint8_t hi=0, lo=0;")
            self.em("for (uint8_t b=0;b<8;b++) if (glcd_buf[(row/8)*128+col*8+b] & (1<<(row%8))) hi |= (0x80>>b);")
            self.em("for (uint8_t b=0;b<8;b++) if (glcd_buf[((row+32)/8)*128+col*8+b] & (1<<((row+32)%8))) lo |= (0x80>>b);")
            self.em("SP_Dat(hi); SP_Dat(lo);")
            self.dec()
            self.em("}")
            self.dec()
            self.em("}")
            self.dec()
            self.em("}")
        self.em("")
        self.em("void GLCD_Clear(void) { memset(glcd_buf,0,sizeof(glcd_buf)); GLCD_Flush(); }")
        self.em("void GLCD_Pixel(uint16_t x,uint16_t y,uint8_t c) {")
        self.inc()
        self.em("if (x>=128||y>=64) return;")
        self.em("uint16_t i = x + (y/8)*128; uint8_t b = 1U<<(y&7);")
        self.em("if (c) glcd_buf[i]|=b; else glcd_buf[i]&=~b;")
        self.dec()
        self.em("}")
        self.em("void GLCD_Line(int16_t x0,int16_t y0,int16_t x1,int16_t y1,uint8_t c) {")
        self.inc()
        self.em("int16_t dx=(x1>x0)?x1-x0:x0-x1, dy=(y1>y0)?y1-y0:y0-y1;")
        self.em("int16_t sx=(x0<x1)?1:-1, sy=(y0<y1)?1:-1, err=dx-dy, e2;")
        self.em("for (;;) { GLCD_Pixel(x0,y0,c); if (x0==x1&&y0==y1) break;")
        self.em("  e2=2*err; if (e2>-dy) { err-=dy; x0+=sx; } if (e2<dx) { err+=dx; y0+=sy; } }")
        self.em("GLCD_Flush();")
        self.dec()
        self.em("}")
        self.em("void GLCD_Circle(int16_t cx,int16_t cy,int16_t r,uint8_t c) {")
        self.inc()
        self.em("int16_t x=0,y=r,d=1-r;")
        self.em("while (x<=y) {")
        self.inc()
        self.em("GLCD_Pixel(cx+x,cy+y,c); GLCD_Pixel(cx-x,cy+y,c);")
        self.em("GLCD_Pixel(cx+x,cy-y,c); GLCD_Pixel(cx-x,cy-y,c);")
        self.em("GLCD_Pixel(cx+y,cy+x,c); GLCD_Pixel(cx-y,cy+x,c);")
        self.em("GLCD_Pixel(cx+y,cy-x,c); GLCD_Pixel(cx-y,cy-x,c);")
        self.em("if (d<0) d+=2*x+3; else { d+=2*(x-y)+5; y--; } x++;")
        self.dec()
        self.em("}")
        self.em("GLCD_Flush();")
        self.dec()
        self.em("}")
        self.em("void GLCD_Box(int16_t x,int16_t y,int16_t w,int16_t h,uint8_t c) {")
        self.inc()
        self.em("GLCD_Line(x,y,x+w-1,y,c); GLCD_Line(x+w-1,y,x+w-1,y+h-1,c);")
        self.em("GLCD_Line(x+w-1,y+h-1,x,y+h-1,c); GLCD_Line(x,y+h-1,x,y,c);")
        self.dec()
        self.em("}")
        self.em("void GLCD_Locate(int16_t x,int16_t y) { glcd_x=x; glcd_y=y; }")
        self.em("void GLCD_Print(const char* s) {")
        self.inc()
        self.em("while (*s) {")
        self.inc()
        self.em("if (*s>=32 && *s<=126) {")
        self.inc()
        self.em("const uint8_t* g = font5x7[*s-32];")
        self.em("for (int c=0;c<5;c++) for (int r=0;r<7;r++)")
        self.em("  if (g[c] & (1<<r)) GLCD_Pixel(glcd_x+c, glcd_y+r, 1);")
        self.dec()
        self.em("}")
        self.em("glcd_x += 6; s++;")
        self.dec()
        self.em("}")
        self.em("GLCD_Flush();")
        self.dec()
        self.em("}")
        self.em("")

    # ========================================================================
    # A13 — PWM with correct timer clock and per-mille duty
    # ========================================================================
    def rt_pwm(self, mcu):
        tb = TIM_BASE_F103 if mcu.cpu == "cortex-m3" else TIM_BASE_F4XX
        self.em("static uint32_t pwm_base(const char* t) {")
        self.inc()
        for t in tb:
            if t in mcu.timers:
                self.em(f'if (strcmp(t,"{t}")==0) return {t}_BASE;')
        self.em("return 0;")
        self.dec()
        self.em("}")
        self.em("static uint32_t pwm_tclk(const char* t) {")
        self.inc()
        self.em('if (strcmp(t,"TIM1")==0) return SYSCLK_HZ;')
        if mcu.cpu == "cortex-m4":
            self.em("return (SYSCLK_HZ/2);")
        else:
            self.em("return 72000000UL;")
        self.dec()
        self.em("}")
        self.em("void PWM_Init(const char* t,uint8_t ch,uint32_t hz) {")
        self.inc()
        self.em("uint32_t base = pwm_base(t);")
        self.em("if (!base || ch<1 || ch>4 || hz==0) return;")
        self.em('if (strcmp(t,"TIM1")==0) *(volatile uint32_t*)RCC_APB2ENR |= (1<<11);')
        self.em('else if (strcmp(t,"TIM2")==0) *(volatile uint32_t*)RCC_APB1ENR |= (1<<0);')
        self.em('else if (strcmp(t,"TIM3")==0) *(volatile uint32_t*)RCC_APB1ENR |= (1<<1);')
        self.em('else if (strcmp(t,"TIM4")==0) *(volatile uint32_t*)RCC_APB1ENR |= (1<<2);')
        self.em('else if (strcmp(t,"TIM5")==0) *(volatile uint32_t*)RCC_APB1ENR |= (1<<3);')
        pm = PWM_PINS_F1 if mcu.cpu == "cortex-m3" else PWM_PINS_F4
        for (t, ch), val in pm.items():
            if t not in mcu.timers:
                continue
            if mcu.cpu == "cortex-m3":
                p, n = val
                self.em(f'if (strcmp(t,"{t}")==0 && ch=={ch}) GPIO_AF_F1(GPIO_BASE_{p},{n},0xB);')
            else:
                p, n, af = val
                self.em(f'if (strcmp(t,"{t}")==0 && ch=={ch}) GPIO_AF_F4(GPIO_BASE_{p},{n},0,0,{af});')
        self.em("uint32_t tclk = pwm_tclk(t);")
        self.em("uint32_t div = hz * 1000UL;")
        self.em("uint32_t psc = 0;")
        self.em("if (tclk > div) psc = (tclk / div) - 1;")
        self.em("if (psc > 0xFFFFUL) psc = 0xFFFFUL;")
        self.em("*(volatile uint32_t*)(base+0x28) = 999;")
        self.em("*(volatile uint32_t*)(base+0x2C) = psc;")
        self.em("uint32_t ccmr_off = 0x18 + ((ch-1)/2)*4;")
        self.em("uint32_t sh = ((ch-1)&1)?8:0;")
        self.em("uint32_t m = *(volatile uint32_t*)(base+ccmr_off);")
        self.em("m &= ~(0xFFUL<<sh); m |= (0x68UL<<sh);")
        self.em("*(volatile uint32_t*)(base+ccmr_off) = m;")
        self.em("*(volatile uint32_t*)(base+0x20) |= (1UL<<((ch-1)*4));")
        self.em("*(volatile uint32_t*)(base+0x34+(ch-1)*4) = 0;")
        self.em('if (strcmp(t,"TIM1")==0) *(volatile uint32_t*)(base+0x44) |= (1UL<<15);')
        self.em("*(volatile uint32_t*)(base+0x00) |= 1UL;")
        self.dec()
        self.em("}")
        self.em("void PWM_Set(const char* t,uint8_t ch,uint16_t duty) {")
        self.inc()
        self.em("uint32_t base = pwm_base(t);")
        self.em("if (!base || ch<1 || ch>4) return;")
        self.em("/* Duty is per-mille: 0=off, 500=50%, 1000=fully on. */")
        self.em("if (duty > 1000) duty = 1000;")
        self.em("*(volatile uint32_t*)(base+0x34+(ch-1)*4) = duty;")
        self.dec()
        self.em("}")
        self.em("")

    # ========================================================================
    # A4 — SPI register/command byte is transmitted, not discarded
    # ========================================================================
    def rt_spi(self, mcu):
        self.em("static uint8_t spi_br(uint32_t base,uint32_t mhz) {")
        self.inc()
        if mcu.cpu == "cortex-m3":
            self.em("uint32_t pclk = (base==SPI1_BASE)?72000000UL:36000000UL;")
        else:
            self.em("uint32_t pclk = (base==SPI1_BASE||base==SPI4_BASE)?SYSCLK_HZ:(SYSCLK_HZ/2);")
        self.em("uint32_t d = pclk/(mhz*1000000UL);")
        for i, thr in enumerate((2, 4, 8, 16, 32, 64, 128)):
            self.em(f"if (d<={thr}) return {i};")
        self.em("return 7;")
        self.dec()
        self.em("}")
        self.em("static void spi_setup(uint32_t base,uint8_t mode,uint32_t mhz) {")
        self.inc()
        self.em("uint32_t c = (1UL<<2)|(1UL<<8)|(1UL<<9);")
        self.em("if (mode&2) c |= (1UL<<1);")
        self.em("if (mode&1) c |= 1UL;")
        self.em("c |= ((uint32_t)spi_br(base,mhz)<<3);")
        self.em("*(volatile uint32_t*)(base+0x00) = c;")
        self.em("*(volatile uint32_t*)(base+0x00) |= (1UL<<6);")
        self.dec()
        self.em("}")
        self.em("static uint8_t spi_xfer(uint32_t base,uint8_t tx) {")
        self.inc()
        self.em("while (!(*(volatile uint32_t*)(base+0x08) & (1UL<<1)));")
        self.em("*(volatile uint32_t*)(base+0x0C) = tx;")
        self.em("while (!(*(volatile uint32_t*)(base+0x08) & 1UL));")
        self.em("return (uint8_t)(*(volatile uint32_t*)(base+0x0C) & 0xFF);")
        self.dec()
        self.em("}")
        self.em("static uint32_t spi_base_of(uint8_t inst) {")
        self.inc()
        for i, s in enumerate(mcu.spis):
            self.em(f"if (inst=={i+1}) return {s}_BASE;")
        self.em("return 0;")
        self.dec()
        self.em("}")
        rccbits = {"SPI1": ("RCC_APB2ENR", 12), "SPI2": ("RCC_APB1ENR", 14),
                   "SPI3": ("RCC_APB1ENR", 15), "SPI4": ("RCC_APB2ENR", 13)}
        afs = {"SPI1": 5, "SPI2": 5, "SPI3": 5, "SPI4": 6}
        for s in mcu.spis:
            if s not in SPI_PINS:
                continue
            (cp, cn), (ip, inn), (op, on) = SPI_PINS[s]
            rcc, bit = rccbits[s]
            self.em(f"void {s}_Init(uint8_t mode,uint32_t mhz) {{")
            self.inc()
            ports = sorted({cp, ip, op})
            if mcu.cpu == "cortex-m3":
                for p in ports:
                    self.em(f"*(volatile uint32_t*)RCC_APB2ENR |= (1<<{2+'ABC'.index(p)});")
                self.em(f"GPIO_AF_F1(GPIO_BASE_{cp},{cn},0xB);")
                self.em(f"GPIO_AF_F1(GPIO_BASE_{ip},{inn},0x4);")
                self.em(f"GPIO_AF_F1(GPIO_BASE_{op},{on},0xB);")
            else:
                for p in ports:
                    self.em(f"*(volatile uint32_t*)RCC_AHB1ENR |= (1<<{'ABC'.index(p)});")
                af = afs[s]
                self.em(f"GPIO_AF_F4(GPIO_BASE_{cp},{cn},0,0,{af});")
                self.em(f"GPIO_AF_F4(GPIO_BASE_{ip},{inn},0,0,{af});")
                self.em(f"GPIO_AF_F4(GPIO_BASE_{op},{on},0,0,{af});")
            self.em(f"*(volatile uint32_t*){rcc} |= (1<<{bit});")
            self.em(f"spi_setup({s}_BASE,mode,mhz);")
            self.dec()
            self.em("}")
        self.em("uint8_t SPI_Transfer(uint8_t inst,uint8_t reg,uint8_t data) {")
        self.inc()
        self.em("uint32_t base = spi_base_of(inst);")
        self.em("if (!base) return 0;")
        self.em("(void)spi_xfer(base, reg);")
        self.em("return spi_xfer(base, data);")
        self.dec()
        self.em("}")
        self.em("")

    # ========================================================================
    # A5 — I2C instance tracking
    # ========================================================================
    def rt_i2c(self, mcu):
        self.em("/* A5: the last I2CINIT selects the active bus for I2CSEND/I2CRECV. */")
        self.em("static uint32_t i2c_active_base = 0;")
        self.em("static void i2c_setup(uint32_t base,uint32_t khz) {")
        self.inc()
        self.em("*(volatile uint32_t*)(base+0x00) = 0;")
        pclk = "36" if mcu.cpu == "cortex-m3" else "((SYSCLK_HZ/4)/1000000UL)"
        self.em(f"uint32_t fm = {pclk};")
        self.em("*(volatile uint32_t*)(base+0x04) = fm;")
        self.em("if (khz<=100) {")
        self.inc()
        self.em("uint32_t c = (fm*1000000UL)/(2*100000UL); if (c<4) c=4;")
        self.em("*(volatile uint32_t*)(base+0x1C) = c;")
        self.em("*(volatile uint32_t*)(base+0x20) = fm+1;")
        self.dec()
        self.em("} else {")
        self.inc()
        self.em("uint32_t c = (fm*1000000UL)/(3*400000UL); if (c<1) c=1;")
        self.em("*(volatile uint32_t*)(base+0x1C) = (1UL<<15)|c;")
        self.em("*(volatile uint32_t*)(base+0x20) = (fm*300)/1000+1;")
        self.dec()
        self.em("}")
        self.em("*(volatile uint32_t*)(base+0x00) |= 1UL;")
        self.em("*(volatile uint32_t*)(base+0x00) |= (1UL<<10);")
        self.dec()
        self.em("}")
        self.em("static uint8_t i2c_wait(uint32_t base,uint32_t flag) {")
        self.inc()
        self.em("uint32_t to=200000;")
        self.em("while (to--) { if (*(volatile uint32_t*)(base+0x14) & flag) return 1; }")
        self.em("return 0;")
        self.dec()
        self.em("}")
        self.em("static uint8_t i2c_start(uint32_t base) {")
        self.inc()
        self.em("*(volatile uint32_t*)(base+0x00) |= (1UL<<8);")
        self.em("return i2c_wait(base,1UL);")
        self.dec()
        self.em("}")
        self.em("static void i2c_stop(uint32_t base) { *(volatile uint32_t*)(base+0x00) |= (1UL<<9); }")
        self.em("static uint8_t i2c_addr(uint32_t base,uint8_t a,uint8_t w) {")
        self.inc()
        self.em("*(volatile uint32_t*)(base+0x10) = w?(a<<1):((a<<1)|1);")
        self.em("if (!i2c_wait(base,2UL)) return 0;")
        self.em("(void)*(volatile uint32_t*)(base+0x18);")
        self.em("return 1;")
        self.dec()
        self.em("}")
        rccbits = {"I2C1": 21, "I2C2": 22, "I2C3": 23}
        for i in mcu.i2cs:
            if i not in I2C_PINS:
                continue
            (cp, cn), (dp, dn) = I2C_PINS[i]
            self.em(f"void {i}_Init(uint32_t khz) {{")
            self.inc()
            ports = sorted({cp, dp})
            if mcu.cpu == "cortex-m3":
                for p in ports:
                    self.em(f"*(volatile uint32_t*)RCC_APB2ENR |= (1<<{2+'ABC'.index(p)});")
                self.em(f"GPIO_AF_F1(GPIO_BASE_{cp},{cn},0xF);")
                self.em(f"GPIO_AF_F1(GPIO_BASE_{dp},{dn},0xF);")
            else:
                for p in ports:
                    self.em(f"*(volatile uint32_t*)RCC_AHB1ENR |= (1<<{'ABC'.index(p)});")
                self.em(f"GPIO_AF_F4(GPIO_BASE_{cp},{cn},1,0,4);")
                self.em(f"GPIO_AF_F4(GPIO_BASE_{dp},{dn},1,0,4);")
            self.em(f"*(volatile uint32_t*)RCC_APB1ENR |= (1<<{rccbits[i]});")
            self.em(f"i2c_setup({i}_BASE,khz);")
            self.em(f"i2c_active_base = {i}_BASE;")
            self.dec()
            self.em("}")
        self.em("void I2C_Write(uint8_t a,uint8_t r,uint8_t d) {")
        self.inc()
        self.em("uint32_t base = i2c_active_base ? i2c_active_base : I2C1_BASE;")
        self.em("if (!i2c_start(base)) return;")
        self.em("if (!i2c_addr(base,a,1)) { i2c_stop(base); return; }")
        self.em("i2c_wait(base,0x80); *(volatile uint32_t*)(base+0x10)=r;")
        self.em("i2c_wait(base,0x80); *(volatile uint32_t*)(base+0x10)=d;")
        self.em("i2c_wait(base,0x80); i2c_stop(base);")
        self.dec()
        self.em("}")
        self.em("uint8_t I2C_Read(uint8_t a,uint8_t r) {")
        self.inc()
        self.em("uint32_t base = i2c_active_base ? i2c_active_base : I2C1_BASE;")
        self.em("uint8_t v=0;")
        self.em("if (!i2c_start(base)) return 0;")
        self.em("if (!i2c_addr(base,a,1)) { i2c_stop(base); return 0; }")
        self.em("i2c_wait(base,0x80); *(volatile uint32_t*)(base+0x10)=r;")
        self.em("i2c_wait(base,0x80);")
        self.em("if (!i2c_start(base)) return 0;")
        self.em("if (!i2c_addr(base,a,0)) { i2c_stop(base); return 0; }")
        self.em("*(volatile uint32_t*)(base+0x00) &= ~(1UL<<10);")
        self.em("i2c_wait(base,0x40);")
        self.em("v = (uint8_t)(*(volatile uint32_t*)(base+0x10)&0xFF);")
        self.em("i2c_stop(base);")
        self.em("*(volatile uint32_t*)(base+0x00) |= (1UL<<10);")
        self.em("return v;")
        self.dec()
        self.em("}")
        self.em("")

    # ========================================================================
    # ModbusRTU master + slave, USART1 only, industrial RS-485
    # ========================================================================
    def rt_modbus(self, mcu):
        P = self.P
        self.em("/* ---- ModbusRTU on USART1 (RM0008 27.6 / RM0383 19.6) ---- */")
        self.em("#define MB_SR (*(volatile uint32_t*)(USART1_BASE+0x00))")
        self.em("#define MB_DR (*(volatile uint32_t*)(USART1_BASE+0x04))")
        self.em("#define MB_RXNE (1UL<<5)")
        self.em("#define MB_TXE  (1UL<<7)")
        self.em("#define MB_TC   (1UL<<6)")
        self.em("#define MB_BUF_MAX 256")
        self.em("")
        self.em("static uint16_t mb_crc(const uint8_t* d,uint16_t n) {")
        self.inc()
        self.em("uint16_t c=0xFFFF;")
        self.em("for (uint16_t i=0;i<n;i++) { c ^= d[i];")
        self.em("  for (uint8_t j=0;j<8;j++) c = (c&1)?((c>>1)^0xA001):(c>>1); }")
        self.em("return c;")
        self.dec()
        self.em("}")
        self.em("")
        self.em("static void mb_dwt_init(void) {")
        self.inc()
        self.em("*(volatile uint32_t*)0xE000EDFC |= (1UL<<24);")
        self.em("*(volatile uint32_t*)0xE0001000 |= 1UL;")
        self.dec()
        self.em("}")
        self.em("static uint32_t mb_micros(void) {")
        self.inc()
        self.em("return *(volatile uint32_t*)0xE0001004 / (SYSCLK_HZ/1000000UL);")
        self.dec()
        self.em("}")
        self.em("")
        self.em("static uint32_t mb_char_us(uint32_t baud) {")
        self.inc()
        self.em("if (baud==0) return 1146UL;")
        self.em("return 11000000UL/baud;")
        self.dec()
        self.em("}")
        self.em("static uint32_t mb_t15_us(uint32_t baud) {")
        self.inc()
        self.em("if (baud==0) return 1720UL;")
        self.em("if (baud>19200UL) return 750UL;")
        self.em("return 16500000UL/baud;")
        self.dec()
        self.em("}")
        self.em("static uint32_t mb_t35_us(uint32_t baud) {")
        self.inc()
        self.em("if (baud==0) return 4010UL;")
        self.em("if (baud>19200UL) return 1750UL;")
        self.em("return 38500000UL/baud;")
        self.dec()
        self.em("}")
        self.em("")
        if P.modbus_de:
            dp, dn = parse_pin(P.modbus_de)
            self.em(f"#define MB_DE_PORT GPIO_BASE_{dp}")
            self.em(f"#define MB_DE_PIN {dn}")
            self.em("static void mb_de_high(void) { PIN_HI(MB_DE_PORT,MB_DE_PIN); }")
            self.em("static void mb_de_low(void)  { PIN_LO(MB_DE_PORT,MB_DE_PIN); }")
        else:
            self.em("static void mb_de_high(void) { }")
            self.em("static void mb_de_low(void)  { }")
        if P.modbus_re:
            rp, rn = parse_pin(P.modbus_re)
            self.em(f"#define MB_RE_PORT GPIO_BASE_{rp}")
            self.em(f"#define MB_RE_PIN {rn}")
            self.em("static void mb_rx_enable(void) { PIN_LO(MB_RE_PORT,MB_RE_PIN); }")
            self.em("static void mb_rx_mute(void)   { PIN_HI(MB_RE_PORT,MB_RE_PIN); }")
        else:
            self.em("static void mb_rx_enable(void) { }")
            self.em("static void mb_rx_mute(void)   { }")
        if P.modbus_de and P.modbus_re and P.modbus_de == P.modbus_re:
            self.em(f"/* DE and /RE are tied to {P.modbus_de} — standard single-pin")
            self.em("   half-duplex wiring. Both helpers drive the same BSRR bit. */")
        self.em("")
        self.em("static uint8_t mb_ready=0;")
        self.em("static void mb_init_once(void) {")
        self.inc()
        self.em("if (mb_ready) return;")
        self.em("mb_ready=1;")
        self.em("mb_dwt_init();")
        self.em("mb_de_low();")
        self.em("mb_rx_enable();")
        self.dec()
        self.em("}")
        self.em("")
        self.em("static uint8_t mb_putc(uint8_t b) {")
        self.inc()
        self.em("uint32_t t0=mb_micros();")
        self.em("uint32_t lim=mb_char_us(mb_baud)+500UL;")
        self.em("while (!(MB_SR & MB_TXE)) {")
        self.inc()
        self.em("if ((mb_micros()-t0)>lim) { mb_error=5; return 0; }")
        self.dec()
        self.em("}")
        self.em("MB_DR = b;")
        self.em("return 1;")
        self.dec()
        self.em("}")
        self.em("static void mb_flush_rx(void) {")
        self.inc()
        self.em("uint32_t guard=0;")
        self.em("while ((MB_SR & MB_RXNE) && ++guard<MB_BUF_MAX) (void)MB_DR;")
        self.dec()
        self.em("}")
        self.em("static void mb_tx_begin(void) {")
        self.inc()
        self.em("mb_rx_mute();")
        self.em("mb_de_high();")
        self.em("MB_SR = MB_SR & ~MB_TC;")
        self.em("delay_us(2);")
        self.dec()
        self.em("}")
        self.em("static void mb_tx_end(void) {")
        self.inc()
        self.em("uint32_t t0=mb_micros();")
        self.em("uint32_t lim=mb_char_us(mb_baud)+200UL;")
        self.em("while (!(MB_SR & MB_TC)) {")
        self.inc()
        self.em("if ((mb_micros()-t0)>lim) { mb_error=5; break; }")
        self.dec()
        self.em("}")
        self.em("delay_us(2);")
        self.em("mb_de_low();")
        self.em("mb_rx_enable();")
        self.dec()
        self.em("}")
        self.em("static void mb_send(uint8_t* f,uint16_t n) {")
        self.inc()
        self.em("mb_flush_rx();")
        self.em("mb_tx_begin();")
        self.em("for (uint16_t i=0;i<n;i++) if (!mb_putc(f[i])) break;")
        self.em("mb_tx_end();")
        self.dec()
        self.em("}")
        self.em("")
        self.em("static uint16_t mb_recv(uint8_t* buf,uint16_t want,uint32_t timeout_ms) {")
        self.inc()
        self.em("uint16_t n=0;")
        self.em("uint32_t t0=millis();")
        self.em("uint32_t last=mb_micros();")
        self.em("uint32_t t35=mb_t35_us(mb_baud);")
        self.em("while ((millis()-t0)<timeout_ms) {")
        self.inc()
        self.em("if (MB_SR & MB_RXNE) {")
        self.inc()
        self.em("uint8_t b=(uint8_t)(MB_DR & 0xFF);")
        self.em("if (n<MB_BUF_MAX) buf[n++]=b; else { mb_error=7; return n; }")
        self.em("last=mb_micros();")
        self.em("if (n>=want) {")
        self.inc()
        self.em("uint32_t g0=mb_micros();")
        self.em("while ((mb_micros()-last)<t35) {")
        self.inc()
        self.em("if (MB_SR & MB_RXNE) { (void)MB_DR; n++; last=mb_micros(); }")
        self.em("if ((mb_micros()-g0)>(t35*8UL)) break;")
        self.dec()
        self.em("}")
        self.em("return n;")
        self.dec()
        self.em("}")
        self.dec()
        self.em("} else if (n && (mb_micros()-last)>t35) {")
        self.inc()
        self.em("return n;")
        self.dec()
        self.em("}")
        self.dec()
        self.em("}")
        self.em("return n;")
        self.dec()
        self.em("}")
        self.em("")
        self.em("void MB_SlaveInit(uint8_t id) {")
        self.inc()
        self.em("mb_init_once();")
        self.em("mb_id=id;")
        self.em("memset(mb_regs,0,sizeof(mb_regs));")
        self.em("memset(mb_master_cache,0,sizeof(mb_master_cache));")
        self.em("mb_error=0;")
        self.em("mb_de_low(); mb_rx_enable();")
        self.dec()
        self.em("}")
        self.em("void MB_OnRequest(uint16_t r,void(*cb)(void)) { mb_cb_reg=r; mb_cb=cb; }")
        self.em("")
        self.em("static void mb_exception(const uint8_t* f,uint8_t code) {")
        self.inc()
        self.em("uint8_t r[5];")
        self.em("r[0]=f[0]; r[1]=(uint8_t)(f[1]|0x80); r[2]=code;")
        self.em("uint16_t c=mb_crc(r,3); r[3]=(uint8_t)(c&0xFF); r[4]=(uint8_t)(c>>8);")
        self.em("delay_us(mb_t35_us(mb_baud));")
        self.em("mb_send(r,5);")
        self.dec()
        self.em("}")
        self.em("")
        self.em("static void mb_dispatch(uint8_t* f,uint16_t len) {")
        self.inc()
        self.em("static uint8_t rsp[MB_BUF_MAX];")
        self.em("uint8_t fc=f[1];")
        self.em("uint8_t bcast=(f[0]==0);")
        self.em("/* A6: defensive guard only. The parser enforces slave id 1..247. */")
        self.em("if (mb_id==0) { if (!bcast) mb_exception(f,4); return; }")
        self.em("if (fc==0x03 || fc==0x04) {")
        self.inc()
        self.em("if (len!=8) { if (!bcast) mb_exception(f,3); return; }")
        self.em("uint16_t addr=((uint16_t)f[2]<<8)|f[3];")
        self.em("uint16_t qty=((uint16_t)f[4]<<8)|f[5];")
        self.em("if (qty==0 || qty>125) { if (!bcast) mb_exception(f,3); return; }")
        self.em("if (addr>=32 || ((uint32_t)addr+qty)>32) { if (!bcast) mb_exception(f,2); return; }")
        self.em("if (bcast) return;")
        self.em("rsp[0]=f[0]; rsp[1]=fc; rsp[2]=(uint8_t)(qty*2);")
        self.em("for (uint16_t i=0;i<qty;i++) {")
        self.inc()
        self.em("uint16_t v=mb_regs[addr+i];")
        self.em("rsp[3+i*2]=(uint8_t)(v>>8); rsp[4+i*2]=(uint8_t)(v&0xFF);")
        self.dec()
        self.em("}")
        self.em("uint16_t n=(uint16_t)(3+qty*2);")
        self.em("uint16_t c=mb_crc(rsp,n);")
        self.em("rsp[n]=(uint8_t)(c&0xFF); rsp[n+1]=(uint8_t)(c>>8);")
        self.em("delay_us(mb_t35_us(mb_baud));")
        self.em("mb_send(rsp,(uint16_t)(n+2));")
        self.em("return;")
        self.dec()
        self.em("}")
        self.em("if (fc==0x06) {")
        self.inc()
        self.em("if (len!=8) { if (!bcast) mb_exception(f,3); return; }")
        self.em("uint16_t addr=((uint16_t)f[2]<<8)|f[3];")
        self.em("uint16_t val=((uint16_t)f[4]<<8)|f[5];")
        self.em("if (addr>=32) { if (!bcast) mb_exception(f,2); return; }")
        self.em("mb_regs[addr]=val;")
        self.em("if (mb_cb && addr==mb_cb_reg) mb_cb();")
        self.em("if (bcast) return;")
        self.em("delay_us(mb_t35_us(mb_baud));")
        self.em("mb_send(f,8);")
        self.em("return;")
        self.dec()
        self.em("}")
        self.em("if (fc==0x10) {")
        self.inc()
        self.em("if (len<9) { if (!bcast) mb_exception(f,3); return; }")
        self.em("uint16_t addr=((uint16_t)f[2]<<8)|f[3];")
        self.em("uint16_t qty=((uint16_t)f[4]<<8)|f[5];")
        self.em("uint8_t bc=f[6];")
        self.em("if (qty==0 || qty>123 || bc!=(uint8_t)(qty*2) || len!=(uint16_t)(9+bc)) {")
        self.inc()
        self.em("if (!bcast) mb_exception(f,3); return;")
        self.dec()
        self.em("}")
        self.em("if (addr>=32 || ((uint32_t)addr+qty)>32) { if (!bcast) mb_exception(f,2); return; }")
        self.em("for (uint16_t i=0;i<qty;i++)")
        self.em("  mb_regs[addr+i]=((uint16_t)f[7+i*2]<<8)|f[8+i*2];")
        self.em("if (mb_cb && addr<=mb_cb_reg && mb_cb_reg<(uint16_t)(addr+qty)) mb_cb();")
        self.em("if (bcast) return;")
        self.em("rsp[0]=f[0]; rsp[1]=0x10;")
        self.em("rsp[2]=f[2]; rsp[3]=f[3]; rsp[4]=f[4]; rsp[5]=f[5];")
        self.em("uint16_t c=mb_crc(rsp,6);")
        self.em("rsp[6]=(uint8_t)(c&0xFF); rsp[7]=(uint8_t)(c>>8);")
        self.em("delay_us(mb_t35_us(mb_baud));")
        self.em("mb_send(rsp,8);")
        self.em("return;")
        self.dec()
        self.em("}")
        self.em("if (!bcast) mb_exception(f,1);")
        self.dec()
        self.em("}")
        self.em("")
        self.em("void MB_Write(uint8_t s,uint16_t r,uint16_t v) {")
        self.inc()
        self.em("uint8_t f[8]; uint8_t rp[MB_BUF_MAX];")
        self.em("mb_init_once();")
        self.em("mb_error=0;")
        self.em("f[0]=s; f[1]=0x06;")
        self.em("f[2]=(uint8_t)((r>>8)&0xFF); f[3]=(uint8_t)(r&0xFF);")
        self.em("f[4]=(uint8_t)((v>>8)&0xFF); f[5]=(uint8_t)(v&0xFF);")
        self.em("uint16_t c=mb_crc(f,6);")
        self.em("f[6]=(uint8_t)(c&0xFF); f[7]=(uint8_t)(c>>8);")
        self.em("uint16_t tries=(uint16_t)mb_retries+1;")
        self.em("for (uint16_t a=0;a<tries;a++) {")
        self.inc()
        self.em("delay_us(mb_t35_us(mb_baud));")
        self.em("mb_send(f,8);")
        self.em("if (mb_error==5) return;")
        self.em("if (s==0) return;")
        self.em("uint16_t n=mb_recv(rp,8,mb_timeout_ms);")
        self.em("if (n==8 && rp[0]==s && rp[1]==0x06")
        self.em("    && rp[2]==f[2] && rp[3]==f[3] && rp[4]==f[4] && rp[5]==f[5]")
        self.em("    && mb_crc(rp,6)==((uint16_t)rp[6]|((uint16_t)rp[7]<<8))) {")
        self.inc()
        self.em("mb_error=0; return;")
        self.dec()
        self.em("}")
        self.em("if (n>=5 && rp[0]==s && (rp[1]&0x80)) { mb_error=rp[2]; return; }")
        self.em("mb_error=6;")
        self.dec()
        self.em("}")
        self.dec()
        self.em("}")
        self.em("")
        self.em("uint16_t MB_Read(uint8_t s,uint16_t r,uint16_t qty) {")
        self.inc()
        self.em("uint8_t q[8]; static uint8_t rp[MB_BUF_MAX];")
        self.em("mb_init_once();")
        self.em("mb_error=0;")
        self.em("if (qty==0 || qty>32) { mb_error=3; return 0; }")
        self.em("q[0]=s; q[1]=0x03;")
        self.em("q[2]=(uint8_t)((r>>8)&0xFF); q[3]=(uint8_t)(r&0xFF);")
        self.em("q[4]=(uint8_t)((qty>>8)&0xFF); q[5]=(uint8_t)(qty&0xFF);")
        self.em("uint16_t c=mb_crc(q,6);")
        self.em("q[6]=(uint8_t)(c&0xFF); q[7]=(uint8_t)(c>>8);")
        self.em("uint16_t want=(uint16_t)(3+qty*2+2);")
        self.em("uint16_t tries=(uint16_t)mb_retries+1;")
        self.em("for (uint16_t a=0;a<tries;a++) {")
        self.inc()
        self.em("delay_us(mb_t35_us(mb_baud));")
        self.em("mb_send(q,8);")
        self.em("if (mb_error==5) return 0;")
        self.em("uint16_t n=mb_recv(rp,want,mb_timeout_ms);")
        self.em("if (n==want && rp[0]==s && rp[1]==0x03 && rp[2]==(uint8_t)(qty*2)")
        self.em("    && mb_crc(rp,(uint16_t)(n-2))==((uint16_t)rp[n-2]|((uint16_t)rp[n-1]<<8))) {")
        self.inc()
        self.em("for (uint16_t i=0;i<qty;i++)")
        self.em("  mb_master_cache[i]=((uint16_t)rp[3+i*2]<<8)|rp[4+i*2];")
        self.em("mb_error=0;")
        self.em("return mb_master_cache[0];")
        self.dec()
        self.em("}")
        self.em("if (n>=5 && rp[0]==s && (rp[1]&0x80)) { mb_error=rp[2]; return 0; }")
        self.em("mb_error=6;")
        self.dec()
        self.em("}")
        self.em("return 0;")
        self.dec()
        self.em("}")
        self.em("")
        self.em("void MB_SlavePoll(void) {")
        self.inc()
        self.em("static uint8_t buf[MB_BUF_MAX];")
        self.em("static uint16_t n=0;")
        self.em("static uint32_t last=0;")
        self.em("static uint8_t in_frame=0;")
        self.em("mb_init_once();")
        self.em("uint32_t t35=mb_t35_us(mb_baud);")
        self.em("uint32_t t15=mb_t15_us(mb_baud);")
        self.em("if (MB_SR & MB_RXNE) {")
        self.inc()
        self.em("uint8_t b=(uint8_t)(MB_DR & 0xFF);")
        self.em("uint32_t now=mb_micros();")
        self.em("if (in_frame && n && (now-last)>t15) n=0;")
        self.em("if (n<MB_BUF_MAX) buf[n++]=b; else n=0;")
        self.em("last=now; in_frame=1;")
        self.em("return;")
        self.dec()
        self.em("}")
        self.em("if (!in_frame || n==0) return;")
        self.em("if ((mb_micros()-last)<t35) return;")
        self.em("in_frame=0;")
        self.em("uint16_t len=n; n=0;")
        self.em("if (len<4) return;")
        self.em("uint16_t crc=mb_crc(buf,(uint16_t)(len-2));")
        self.em("uint16_t rc=(uint16_t)buf[len-2]|((uint16_t)buf[len-1]<<8);")
        self.em("if (crc!=rc) return;")
        self.em("if (buf[0]!=mb_id && buf[0]!=0) return;")
        self.em("mb_dispatch(buf,len);")
        self.dec()
        self.em("}")
        self.em("")

    def rt_irq(self, mcu):
        self.em("void IRQ_EnableAll(void) { __asm volatile(\"cpsie i\"); }")
        self.em("void IRQ_DisableAll(void) { __asm volatile(\"cpsid i\"); }")
        self.em("static void nvic_en(uint8_t n) { *(volatile uint32_t*)(NVIC_ISER+(n/32)*4) = (1UL<<(n%32)); }")
        self.em("static void nvic_prio(uint8_t n,uint8_t p) { *(volatile uint8_t*)(NVIC_IPR+n) = (p&0xF)<<4; }")
        self.em("")
        tb = TIM_BASE_F103 if mcu.cpu == "cortex-m3" else TIM_BASE_F4XX
        for src, (handler, prio) in self.P.irqs.items():
            n = irq_number(src, mcu)
            if n is None:
                continue
            self.em(f"void IRQ_Reg_{src}(uint8_t prio) {{")
            self.inc()
            if PIN_RE.match(src) or src.startswith("EXTI"):
                if PIN_RE.match(src):
                    port, pn = parse_pin(src)
                else:
                    port, pn = "A", int(src[4:])
                pv = PORT_EXTI[port]
                if mcu.cpu == "cortex-m3":
                    self.em(f"*(volatile uint32_t*)RCC_APB2ENR |= (1<<{2+'ABC'.index(port)});")
                    self.em(f"GPIO_AF_F1(GPIO_BASE_{port},{pn},0x8);")
                    self.em("*(volatile uint32_t*)RCC_APB2ENR |= 1UL;")
                else:
                    self.em(f"*(volatile uint32_t*)RCC_AHB1ENR |= (1<<{'ABC'.index(port)});")
                    self.em(f"{{ uint32_t r=*(volatile uint32_t*)(GPIO_BASE_{port}+0x00);")
                    self.em(f"  r&=~(3UL<<{pn*2}); *(volatile uint32_t*)(GPIO_BASE_{port}+0x00)=r;")
                    self.em(f"  uint32_t q=*(volatile uint32_t*)(GPIO_BASE_{port}+0x0C);")
                    self.em(f"  q&=~(3UL<<{pn*2}); q|=(1UL<<{pn*2});")
                    self.em(f"  *(volatile uint32_t*)(GPIO_BASE_{port}+0x0C)=q; }}")
                    self.em("*(volatile uint32_t*)RCC_APB2ENR |= (1<<14);")
                base = "AFIO_BASE" if mcu.cpu == "cortex-m3" else "SYSCFG_BASE"
                off = 0x08 + (pn // 4) * 4
                sh = (pn % 4) * 4
                self.em(f"{{ uint32_t r=*(volatile uint32_t*)({base}+0x{off:02X});")
                self.em(f"  r&=~(0xFUL<<{sh}); r|=({pv}UL<<{sh});")
                self.em(f"  *(volatile uint32_t*)({base}+0x{off:02X})=r; }}")
                self.em(f"*(volatile uint32_t*)(EXTI_BASE+0x08) |= (1UL<<{pn});")
                self.em(f"*(volatile uint32_t*)(EXTI_BASE+0x00) |= (1UL<<{pn});")
            elif src.startswith("TIM"):
                b = tb.get(src)
                if b:
                    self.em(f"*(volatile uint32_t*)({b}UL+0x0C) |= 1UL;")
                    self.em(f"*(volatile uint32_t*)({b}UL+0x10) = 0;")
            elif src.startswith("USART"):
                self.em(f"*(volatile uint32_t*)({src}_BASE+0x0C) |= (1UL<<5);")
            elif src in ("ADC", "ADC1"):
                self.em("*(volatile uint32_t*)(ADC1_BASE+0x04) |= (1UL<<5);")
            elif src.startswith("I2C"):
                b = src.split("_")[0]
                self.em(f"*(volatile uint32_t*)({b}_BASE+0x04) |= (1UL<<15);")
            elif src.startswith("SPI"):
                self.em(f"*(volatile uint32_t*)({src}_BASE+0x04) |= (1UL<<6);")
            self.em(f"nvic_en({n}); nvic_prio({n},prio);")
            self.dec()
            self.em("}")
        self.em("")

    def rt_wdg(self):
        # ---- D6: family-aware IWDG tick period ----
        mcu = MCUS[self.P.chip or "STM32F103C8"]
        lsi = 40000 if mcu.cpu == "cortex-m3" else 32000
        tick_us = (64 * 1000000) // lsi
        max_ms = (0xFFF * tick_us) // 1000
        self.em(f"/* IWDG: LSI {lsi} Hz nominal, prescaler /64 -> {tick_us} us per tick.")
        self.em(f"   WATCHDOG_ENABLE ms is converted to ticks; range 1..{max_ms} ms.")
        self.em("   The LSI is untrimmed and drifts over voltage and temperature.")
        self.em("   Size your feed interval well inside the minimum timeout. */")
        self.em("void Watchdog_Enable(uint32_t ms) {")
        self.inc()
        self.em("*(volatile uint32_t*)(IWDG_BASE+0x00) = 0x5555;")
        self.em("*(volatile uint32_t*)(IWDG_BASE+0x04) = 4;")
        self.em(f"uint32_t r = (ms*1000UL)/{tick_us}UL;")
        self.em("if (r < 1) r = 1;")
        self.em("if (r > 0xFFF) r = 0xFFF;")
        self.em("*(volatile uint32_t*)(IWDG_BASE+0x08) = r;")
        self.em("{ uint32_t g=0;")
        self.em("  while ((*(volatile uint32_t*)(IWDG_BASE+0x0C) & 3UL) && ++g<100000UL); }")
        self.em("*(volatile uint32_t*)(IWDG_BASE+0x00) = 0xCCCC;")
        self.em("*(volatile uint32_t*)(IWDG_BASE+0x00) = 0xAAAA;")
        self.dec()
        self.em("}")
        self.em("void Watchdog_Feed(void) { *(volatile uint32_t*)(IWDG_BASE+0x00) = 0xAAAA; }")
        self.em("")

    # ========================================================================
    # RTC — A11 + G3/G4/G5 + B2 + M2/M3 + F103 register corrections
    # ========================================================================
    def rt_rtc(self, mcu):
        self.em("static uint8_t rtc_ready=0;")
        if mcu.cpu != "cortex-m3":
            self.em("/* A11 / RM0383: backup-domain control is RCC_BDCR at 0x40023870. */")
            self.em("#define RCC_BDCR (0x40023870UL)")
        if mcu.cpu == "cortex-m3":
            self.em("/* F103 RTC registers are 16-bit at 32-bit-aligned addresses:")
            self.em("   CRL=0x04 PRLH=0x08 PRLL=0x0C CNTH=0x18 CNTL=0x1C.")
            self.em("   Counter reads use the RM0008 double-read procedure so a tick")
            self.em("   between the two halves cannot produce a torn value. */")
            self.em("static uint32_t rtc_read_counter(void) {")
            self.inc()
            self.em("uint32_t lo1, hi, lo2;")
            self.em("do {")
            self.em("  lo1 = *(volatile uint16_t*)(RTC_BASE+0x1C);")
            self.em("  hi  = *(volatile uint16_t*)(RTC_BASE+0x18);")
            self.em("  lo2 = *(volatile uint16_t*)(RTC_BASE+0x1C);")
            self.em("} while (lo1 != lo2);")
            self.em("return (hi << 16) | lo1;")
            self.dec()
            self.em("}")
            self.em("static void rtc_write_counter(uint32_t cnt) {")
            self.inc()
            self.em("*(volatile uint16_t*)(RTC_BASE+0x18) = (uint16_t)(cnt >> 16);")
            self.em("*(volatile uint16_t*)(RTC_BASE+0x1C) = (uint16_t)(cnt & 0xFFFF);")
            self.dec()
            self.em("}")
            # ---- M2: calendar date derived from the seconds counter ----
            self.em("/* M2: compute calendar date from seconds-since-2000-01-01. */")
            self.em("static void rtc_date_from_counter(uint32_t cnt,uint8_t* y,uint8_t* m,uint8_t* d) {")
            self.inc()
            self.em("uint32_t days = cnt / 86400UL;")
            self.em("uint16_t yr = 2000;")
            self.em("for (;;) {")
            self.inc()
            self.em("uint8_t leap = ((yr%4==0 && yr%100!=0) || yr%400==0) ? 1 : 0;")
            self.em("uint32_t ylen = 365UL + (uint32_t)leap;")
            self.em("if (days < ylen) break;")
            self.em("days -= ylen; yr++;")
            self.dec()
            self.em("}")
            self.em("static const uint8_t mdays[12]={31,28,31,30,31,30,31,31,30,31,30,31};")
            self.em("uint8_t leap2 = ((yr%4==0 && yr%100!=0) || yr%400==0) ? 1 : 0;")
            self.em("uint8_t mo;")
            self.em("for (mo=0; mo<12; mo++) {")
            self.inc()
            self.em("uint8_t dim = mdays[mo] + (mo==1 ? leap2 : 0);")
            self.em("if (days < dim) break;")
            self.em("days -= dim;")
            self.dec()
            self.em("}")
            self.em("*y = (uint8_t)(yr % 100);")
            self.em("*m = mo + 1;")
            self.em("*d = (uint8_t)(days + 1);")
            self.dec()
            self.em("}")
        self.em("void RTC_Init(void) {")
        self.inc()
        self.em("if (rtc_ready) return;")
        if mcu.cpu == "cortex-m3":
            self.em("*(volatile uint32_t*)RCC_APB1ENR |= (1UL<<28)|(1UL<<27);")
            self.em("*(volatile uint32_t*)(PWR_BASE+0x00) |= (1UL<<8);")
            self.em("*(volatile uint32_t*)RCC_CSR |= 1UL;")
            self.em("{ uint32_t _g=0; while (!(*(volatile uint32_t*)RCC_CSR & 2UL) && ++_g<200000UL); }")
            self.em("*(volatile uint32_t*)RCC_CSR = (*(volatile uint32_t*)RCC_CSR & ~(3UL<<8)) | (2UL<<8);")
            self.em("*(volatile uint32_t*)RCC_CSR |= (1UL<<15);")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x04) |= (1UL<<4);  /* CNF=1 */")
            self.em("/* 40 kHz LSI, prescaler 39999 -> 1 Hz tick. */")
            self.em("*(volatile uint16_t*)(RTC_BASE+0x08) = 0;       /* PRLH */")
            self.em("*(volatile uint16_t*)(RTC_BASE+0x0C) = 39999;   /* PRLL */")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x04) &= ~(1UL<<4); /* CNF=0 */")
        else:
            self.em("*(volatile uint32_t*)RCC_APB1ENR |= (1UL<<28);")
            self.em("*(volatile uint32_t*)(PWR_BASE+0x00) |= (1UL<<8);")
            self.em("*(volatile uint32_t*)RCC_CSR |= 1UL;")
            self.em("{ uint32_t _g=0; while (!(*(volatile uint32_t*)RCC_CSR & 2UL) && ++_g<200000UL); }")
            self.em("uint8_t _lse_ok = 0;")
            if self.P.rtc_use_lse:
                self.em("*(volatile uint32_t*)RCC_BDCR |= 1UL;  /* LSEON */")
                self.em("{ uint32_t _g=0; while (!(*(volatile uint32_t*)RCC_BDCR & 2UL) && ++_g<500000UL); }")
                self.em("_lse_ok = (*(volatile uint32_t*)RCC_BDCR & 2UL) ? 1U : 0U;")
            self.em("if (_lse_ok) {")
            self.inc()
            self.em("*(volatile uint32_t*)RCC_BDCR = (*(volatile uint32_t*)RCC_BDCR & ~(3UL<<8)) | (1UL<<8);")
            self.dec()
            self.em("} else {")
            self.inc()
            self.em("*(volatile uint32_t*)RCC_BDCR = (*(volatile uint32_t*)RCC_BDCR & ~(3UL<<8)) | (2UL<<8);")
            self.dec()
            self.em("}")
            self.em("*(volatile uint32_t*)RCC_BDCR |= (1UL<<15);  /* RTCEN */")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x24) = 0xCA;")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x24) = 0x53;")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x0C) |= (1UL<<7);  /* INIT */")
            self.em("{ uint32_t _g=0; while (!(*(volatile uint32_t*)(RTC_BASE+0x0C) & (1UL<<6)) && ++_g<200000UL); }")
            self.em("if (_lse_ok) *(volatile uint32_t*)(RTC_BASE+0x10) = (127UL<<16)|255UL;")
            self.em("else         *(volatile uint32_t*)(RTC_BASE+0x10) = (124UL<<16)|255UL;")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x00) = 0;")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x04) = 0x00010001UL; /* d=1 m=1 wd=1 y=0 */")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x0C) &= ~(1UL<<7);")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x24) = 0xFF;")
        self.em("rtc_ready=1;")
        self.dec()
        self.em("}")
        self.em("void RTC_SetTime(uint8_t h,uint8_t m,uint8_t s) {")
        self.inc()
        self.em("RTC_Init();")
        if mcu.cpu == "cortex-m3":
            self.em("uint32_t old = rtc_read_counter();")
            self.em("uint32_t date_part = (old / 86400UL) * 86400UL;")
            self.em("uint32_t cnt = date_part + (uint32_t)h*3600 + (uint32_t)m*60 + s;")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x04) |= (1UL<<4);  /* CNF=1 */")
            self.em("rtc_write_counter(cnt);")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x04) &= ~(1UL<<4); /* CNF=0 */")
        else:
            self.em("uint32_t tr = ((uint32_t)(h/10)<<20)|((uint32_t)(h%10)<<16)")
            self.em("            | ((uint32_t)(m/10)<<12)|((uint32_t)(m%10)<<8)")
            self.em("            | ((uint32_t)(s/10)<<4) | (uint32_t)(s%10);")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x24) = 0xCA;")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x24) = 0x53;")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x0C) |= (1UL<<7);")
            self.em("{ uint32_t _g=0; while (!(*(volatile uint32_t*)(RTC_BASE+0x0C) & (1UL<<6)) && ++_g<200000UL); }")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x00) = tr;")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x0C) &= ~(1UL<<7);")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x24) = 0xFF;")
        self.dec()
        self.em("}")
        # ---- G3: RTC_SetDate ----
        self.em("void RTC_SetDate(uint8_t d,uint8_t m,uint8_t y) {")
        self.inc()
        self.em("RTC_Init();")
        if mcu.cpu == "cortex-m3":
            # ---- M3: compute the counter from the date, keep time-of-day ----
            self.em("uint32_t days = 0;")
            self.em("{ uint16_t yr; for (yr=2000; yr<(uint16_t)(2000+y); yr++) {")
            self.em("  uint8_t lp = ((yr%4==0 && yr%100!=0) || yr%400==0) ? 1 : 0;")
            self.em("  days += 365UL + (uint32_t)lp; } }")
            self.em("{ static const uint16_t cum[12]={0,31,59,90,120,151,181,212,243,273,304,334};")
            self.em("  days += cum[m-1];")
            self.em("  uint8_t lp2 = (((2000+y)%4==0 && (2000+y)%100!=0) || (2000+y)%400==0) ? 1 : 0;")
            self.em("  if (m>2 && lp2) days++; }")
            self.em("days += (uint32_t)(d - 1);")
            self.em("uint32_t cnt = days * 86400UL;")
            self.em("{ uint32_t old = rtc_read_counter();")
            self.em("  cnt += old % 86400UL; }")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x04) |= (1UL<<4);  /* CNF=1 */")
            self.em("rtc_write_counter(cnt);")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x04) &= ~(1UL<<4); /* CNF=0 */")
        else:
            self.em("uint8_t wd = 1; /* default Monday */")
            self.em("uint32_t dr = ((uint32_t)(y/10)<<20)|((uint32_t)(y%10)<<16)")
            self.em("            | ((uint32_t)wd<<13)")
            self.em("            | ((uint32_t)(m/10)<<12)|((uint32_t)(m%10)<<8)")
            self.em("            | ((uint32_t)(d/10)<<4) | (uint32_t)(d%10);")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x24) = 0xCA;")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x24) = 0x53;")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x0C) |= (1UL<<7);")
            self.em("{ uint32_t _g=0; while (!(*(volatile uint32_t*)(RTC_BASE+0x0C) & (1UL<<6)) && ++_g<200000UL); }")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x04) = dr;")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x0C) &= ~(1UL<<7);")
            self.em("*(volatile uint32_t*)(RTC_BASE+0x24) = 0xFF;")
        self.dec()
        self.em("}")
        self.em("void RTC_GetTime(uint8_t* h,uint8_t* m,uint8_t* s) {")
        self.inc()
        self.em("RTC_Init();")
        if mcu.cpu == "cortex-m3":
            self.em("uint32_t c = rtc_read_counter();")
            self.em("*h=(uint8_t)((c/3600)%24); *m=(uint8_t)((c/60)%60); *s=(uint8_t)(c%60);")
        else:
            # ---- G4: reading TR freezes the shadow; reading DR releases it ----
            self.em("uint32_t t = *(volatile uint32_t*)(RTC_BASE+0x00);")
            self.em("(void)*(volatile uint32_t*)(RTC_BASE+0x04); /* release shadow */")
            self.em("*h=(uint8_t)(((t>>20)&7)*10+((t>>16)&0xF));")
            self.em("*m=(uint8_t)(((t>>12)&7)*10+((t>>8)&0xF));")
            self.em("*s=(uint8_t)(((t>>4)&7)*10+(t&0xF));")
        self.dec()
        self.em("}")
        # ---- G1+G2: system-variable accessors ----
        self.em("uint8_t RTC_GetHour(void) {")
        self.inc()
        self.em("RTC_Init();")
        if mcu.cpu == "cortex-m3":
            self.em("uint32_t c = rtc_read_counter();")
            self.em("return (uint8_t)((c/3600)%24);")
        else:
            self.em("uint32_t t = *(volatile uint32_t*)(RTC_BASE+0x00);")
            self.em("(void)*(volatile uint32_t*)(RTC_BASE+0x04);")
            self.em("return (uint8_t)(((t>>20)&7)*10+((t>>16)&0xF));")
        self.dec()
        self.em("}")
        self.em("uint8_t RTC_GetMinute(void) {")
        self.inc()
        self.em("RTC_Init();")
        if mcu.cpu == "cortex-m3":
            self.em("uint32_t c = rtc_read_counter();")
            self.em("return (uint8_t)((c/60)%60);")
        else:
            self.em("uint32_t t = *(volatile uint32_t*)(RTC_BASE+0x00);")
            self.em("(void)*(volatile uint32_t*)(RTC_BASE+0x04);")
            self.em("return (uint8_t)(((t>>12)&7)*10+((t>>8)&0xF));")
        self.dec()
        self.em("}")
        self.em("uint8_t RTC_GetSecond(void) {")
        self.inc()
        self.em("RTC_Init();")
        if mcu.cpu == "cortex-m3":
            self.em("uint32_t c = rtc_read_counter();")
            self.em("return (uint8_t)(c%60);")
        else:
            self.em("uint32_t t = *(volatile uint32_t*)(RTC_BASE+0x00);")
            self.em("(void)*(volatile uint32_t*)(RTC_BASE+0x04);")
            self.em("return (uint8_t)(((t>>4)&7)*10+(t&0xF));")
        self.dec()
        self.em("}")
        self.em("uint8_t RTC_GetDay(void) {")
        self.inc()
        self.em("RTC_Init();")
        if mcu.cpu == "cortex-m3":
            self.em("uint8_t _y,_m,_d;")
            self.em("rtc_date_from_counter(rtc_read_counter(),&_y,&_m,&_d);")
            self.em("return _d;")
        else:
            self.em("(void)*(volatile uint32_t*)(RTC_BASE+0x00); /* freeze shadow */")
            self.em("uint32_t d = *(volatile uint32_t*)(RTC_BASE+0x04);")
            self.em("return (uint8_t)(((d>>4)&3)*10+(d&0xF));")
        self.dec()
        self.em("}")
        self.em("uint8_t RTC_GetMonth(void) {")
        self.inc()
        self.em("RTC_Init();")
        if mcu.cpu == "cortex-m3":
            self.em("uint8_t _y,_m,_d;")
            self.em("rtc_date_from_counter(rtc_read_counter(),&_y,&_m,&_d);")
            self.em("return _m;")
        else:
            # ---- B2: BCD-to-binary. Raw 0x12 must read as 12, not 18. ----
            self.em("(void)*(volatile uint32_t*)(RTC_BASE+0x00);")
            self.em("uint32_t d = *(volatile uint32_t*)(RTC_BASE+0x04);")
            self.em("uint8_t raw = (uint8_t)((d>>8)&0x1F);")
            self.em("return (uint8_t)(((raw>>4)&3)*10 + (raw&0xF));")
        self.dec()
        self.em("}")
        self.em("uint8_t RTC_GetYear(void) {")
        self.inc()
        self.em("RTC_Init();")
        if mcu.cpu == "cortex-m3":
            self.em("uint8_t _y,_m,_d;")
            self.em("rtc_date_from_counter(rtc_read_counter(),&_y,&_m,&_d);")
            self.em("return _y;")
        else:
            self.em("(void)*(volatile uint32_t*)(RTC_BASE+0x00);")
            self.em("uint32_t d = *(volatile uint32_t*)(RTC_BASE+0x04);")
            self.em("return (uint8_t)(((d>>20)&7)*10+((d>>16)&0xF));")
        self.dec()
        self.em("}")
        self.em("uint8_t RTC_GetDayOfWeek(void) {")
        self.inc()
        self.em("RTC_Init();")
        if mcu.cpu == "cortex-m3":
            self.em("uint32_t days = rtc_read_counter() / 86400UL;")
            self.em("return (uint8_t)((days + 6) % 7) + 1; /* 2000-01-01 was Saturday=6 */")
        else:
            self.em("(void)*(volatile uint32_t*)(RTC_BASE+0x00);")
            self.em("uint32_t d = *(volatile uint32_t*)(RTC_BASE+0x04);")
            self.em("return (uint8_t)((d>>13)&0x07);")
        self.dec()
        self.em("}")
        self.em("")

    # ========================================================================
    # F5 — EPWrite is cache-only; EPFlush commits
    # ========================================================================
    def rt_ep(self, mcu):
        self.em("static void ep_unlock(void) {")
        self.inc()
        self.em("*(volatile uint32_t*)FLASH_KEYR = 0x45670123UL;")
        self.em("*(volatile uint32_t*)FLASH_KEYR = 0xCDEF89ABUL;")
        self.dec()
        self.em("}")
        self.em("static void ep_lock(void) {")
        self.inc()
        if mcu.cpu == "cortex-m3":
            self.em("*(volatile uint32_t*)FLASH_CR |= (1UL<<7);")
        else:
            self.em("*(volatile uint32_t*)FLASH_CR |= (1UL<<31);")
        self.dec()
        self.em("}")
        self.em("static void ep_erase(void) {")
        self.inc()
        if mcu.cpu == "cortex-m3":
            self.em("while (*(volatile uint32_t*)FLASH_SR & 1UL);")
            self.em("*(volatile uint32_t*)FLASH_CR |= (1UL<<1);")
            self.em("*(volatile uint32_t*)FLASH_AR = EP_BASE;")
            self.em("*(volatile uint32_t*)FLASH_CR |= (1UL<<6);")
            self.em("while (*(volatile uint32_t*)FLASH_SR & 1UL);")
            self.em("*(volatile uint32_t*)FLASH_CR &= ~(1UL<<1);")
        else:
            self.em("while (*(volatile uint32_t*)FLASH_SR & (1UL<<16));")
            self.em("{ uint32_t c = *(volatile uint32_t*)FLASH_CR;")
            self.em("  c &= ~((0xFUL<<3) | (3UL<<8) | (1UL<<0) | (1UL<<2));")
            self.em("  c |= (7UL<<3) | (1UL<<8) | (1UL<<1);")
            self.em("  *(volatile uint32_t*)FLASH_CR = c; }")
            self.em("*(volatile uint32_t*)FLASH_CR |= (1UL<<16);")
            self.em("while (*(volatile uint32_t*)FLASH_SR & (1UL<<16));")
            self.em("*(volatile uint32_t*)FLASH_CR &= ~(1UL<<1);")
        self.dec()
        self.em("}")
        self.em("static void ep_prog(uint32_t a,uint16_t d) {")
        self.inc()
        if mcu.cpu == "cortex-m3":
            self.em("while (*(volatile uint32_t*)FLASH_SR & 1UL);")
            self.em("*(volatile uint32_t*)FLASH_CR |= 1UL;")
            self.em("*(volatile uint16_t*)a = d;")
            self.em("while (*(volatile uint32_t*)FLASH_SR & 1UL);")
            self.em("*(volatile uint32_t*)FLASH_CR &= ~1UL;")
        else:
            self.em("while (*(volatile uint32_t*)FLASH_SR & (1UL<<16));")
            self.em("{ uint32_t c = *(volatile uint32_t*)FLASH_CR;")
            self.em("  c &= ~((3UL<<8) | (1UL<<1) | (1UL<<2));")
            self.em("  c |= (1UL<<8) | 1UL;")
            self.em("  *(volatile uint32_t*)FLASH_CR = c; }")
            self.em("*(volatile uint16_t*)a = d;")
            self.em("while (*(volatile uint32_t*)FLASH_SR & (1UL<<16));")
            self.em("*(volatile uint32_t*)FLASH_CR &= ~1UL;")
        self.dec()
        self.em("}")
        self.em("void EPInit(void) {")
        self.inc()
        self.em("if (ep_ready) return;")
        self.em("for (uint32_t i=0;i<256;i++) ep_cache[i] = *(volatile uint8_t*)(EP_BASE+i);")
        self.em("ep_ready=1;")
        self.dec()
        self.em("}")
        self.em("static uint8_t ep_dirty=0;")
        self.em("void EPWrite(uint32_t a,uint8_t v) {")
        self.inc()
        self.em("if (a>=256) return;")
        self.em("if (!ep_ready) EPInit();")
        self.em("if (ep_cache[a]==v) return;")
        self.em("ep_cache[a]=v;")
        self.em("ep_dirty=1;")
        self.dec()
        self.em("}")
        self.em("void EPFlush(void) {")
        self.inc()
        self.em("if (!ep_dirty) return;")
        self.em("if (!ep_ready) EPInit();")
        self.em("ep_unlock(); ep_erase();")
        self.em("for (uint32_t i=0;i<256;i+=2) ep_prog(EP_BASE+i,(uint16_t)ep_cache[i]|((uint16_t)ep_cache[i+1]<<8));")
        self.em("ep_lock();")
        self.em("ep_dirty=0;")
        self.dec()
        self.em("}")
        self.em("uint8_t EPRead(uint32_t a) {")
        self.inc()
        self.em("if (a>=256) return 0xFF;")
        self.em("if (!ep_ready) EPInit();")
        self.em("return ep_cache[a];")
        self.dec()
        self.em("}")
        self.em("")

    def rt_stepper(self, mcu):
        P = self.P
        sp = P.stepper_pins
        micro = (P.stepper_mode_define == "MICRO")
        usteps = P.stepper_microsteps if micro else 1
        driver = ("STEP_PIN" in sp and "DIR_PIN" in sp)
        tmap = timer_pin_map(mcu)
        self.em("static const uint8_t seq_full[4][4] = {{1,0,0,0},{0,1,0,0},{0,0,1,0},{0,0,0,1}};")
        self.em("static const uint8_t seq_half[8][4] = {{1,0,0,0},{1,1,0,0},{0,1,0,0},{0,1,1,0},")
        self.em("                                        {0,0,1,0},{0,0,1,1},{0,0,0,1},{1,0,0,1}};")
        pwm_ok = False
        if micro and not driver:
            n = 4 * usteps
            self.em(f"static const uint16_t seq_micro[{n}][4] = {{")
            self.inc()
            for i in range(n):
                th = 2.0 * math.pi * i / n
                ca, sb = math.cos(th), math.sin(th)
                vals = (max(ca, 0.0), max(sb, 0.0), max(-ca, 0.0), max(-sb, 0.0))
                self.em("{" + ",".join(str(int(round(v * 1000))) for v in vals) + "},")
            self.dec()
            self.em("};")
            coil_pins = [sp.get(k) for k in ("STEPPER_A", "STEPPER_B", "STEPPER_C", "STEPPER_D")]
            pwm_ok = all(p in tmap for p in coil_pins if p) and len([p for p in coil_pins if p]) == 4
            if pwm_ok:
                for k in ("STEPPER_A", "STEPPER_B", "STEPPER_C", "STEPPER_D"):
                    t, ch, af = tmap[sp[k]]
                    self.em(f"#define ST_{k}_CCR (*(volatile uint32_t*)({t}_BASE+0x{0x34+(ch-1)*4:02X}))")
                self.em("static void step_pwm_init(void) {")
                self.inc()
                for k in ("STEPPER_A", "STEPPER_B", "STEPPER_C", "STEPPER_D"):
                    t, ch, af = tmap[sp[k]]
                    port, nn = parse_pin(sp[k])
                    if t == "TIM1":
                        self.em("*(volatile uint32_t*)RCC_APB2ENR |= (1<<11);")
                    else:
                        bit = {"TIM2": 0, "TIM3": 1, "TIM4": 2, "TIM5": 3}[t]
                        self.em(f"*(volatile uint32_t*)RCC_APB1ENR |= (1<<{bit});")
                    if mcu.cpu == "cortex-m3":
                        self.em(f"GPIO_AF_F1(GPIO_BASE_{port},{nn},0xB);")
                    else:
                        self.em(f"GPIO_AF_F4(GPIO_BASE_{port},{nn},0,0,{af});")
                    clk = timer_clock_expr(mcu, t)
                    self.em(f"*(volatile uint32_t*)({t}_BASE+0x28) = 999;")
                    self.em(f"*(volatile uint32_t*)({t}_BASE+0x2C) = ({clk}/1000000UL)-1;")
                    off = 0x18 + ((ch - 1) // 2) * 4
                    sh = 8 if ((ch - 1) & 1) else 0
                    self.em(f"{{ uint32_t m=*(volatile uint32_t*)({t}_BASE+0x{off:02X});")
                    self.em(f"  m&=~(0xFFUL<<{sh}); m|=(0x68UL<<{sh});")
                    self.em(f"  *(volatile uint32_t*)({t}_BASE+0x{off:02X})=m; }}")
                    self.em(f"*(volatile uint32_t*)({t}_BASE+0x20) |= (1UL<<{(ch-1)*4});")
                    if t == "TIM1":
                        self.em(f"*(volatile uint32_t*)({t}_BASE+0x44) |= (1UL<<15);")
                    self.em(f"*(volatile uint32_t*)({t}_BASE+0x00) |= 1UL;")
                self.dec()
                self.em("}")
                self.em("static void step_coils(uint16_t a,uint16_t b,uint16_t c,uint16_t d) {")
                self.inc()
                self.em("ST_STEPPER_A_CCR=a; ST_STEPPER_B_CCR=b; ST_STEPPER_C_CCR=c; ST_STEPPER_D_CCR=d;")
                self.dec()
                self.em("}")
                self.em("static uint8_t step_pwm_ready=0;")
            else:
                self.em("static void step_coils(uint16_t a,uint16_t b,uint16_t c,uint16_t d) {")
                self.inc()
                for k, arg in zip(("STEPPER_A", "STEPPER_B", "STEPPER_C", "STEPPER_D"), "abcd"):
                    if sp.get(k):
                        port, nn = parse_pin(sp[k])
                        self.em(f"GPIO_Out(GPIO_BASE_{port},{nn},{arg}>500);")
                self.dec()
                self.em("}")
        elif not driver:
            self.em("static void step_coils(uint16_t a,uint16_t b,uint16_t c,uint16_t d) {")
            self.inc()
            for k, arg in zip(("STEPPER_A", "STEPPER_B", "STEPPER_C", "STEPPER_D"), "abcd"):
                if sp.get(k):
                    port, nn = parse_pin(sp[k])
                    self.em(f"GPIO_Out(GPIO_BASE_{port},{nn},{arg});")
            self.dec()
            self.em("}")
        self.em("void Stepper_Mode(uint8_t m) {")
        self.inc()
        self.em("step_mode=m; step_idx=0;")
        if micro and not driver and pwm_ok:
            self.em("if (!step_pwm_ready) { step_pwm_init(); step_pwm_ready=1; }")
        self.dec()
        self.em("}")
        if driver:
            dp, dn = parse_pin(sp["DIR_PIN"])
            cp, cn = parse_pin(sp["STEP_PIN"])
            if micro and P.stepper_ms_pins:
                table = DRV8825_MS if P.stepper_driver == "DRV8825" else A4988_MS
                bits = table.get(usteps, (0, 0, 0))
                self.em("static void step_ms_init(void) {")
                self.inc()
                for i, key in enumerate(("STEPPER_MS1", "STEPPER_MS2", "STEPPER_MS3")):
                    if key in P.stepper_ms_pins:
                        mp, mn = parse_pin(P.stepper_ms_pins[key])
                        self.em(f"GPIO_Out(GPIO_BASE_{mp},{mn},{bits[i]});")
                self.dec()
                self.em("}")
            self.em("static void step_pulse(uint8_t dir) {")
            self.inc()
            self.em(f"GPIO_Out(GPIO_BASE_{dp},{dn},dir); delay_us(2);")
            self.em(f"GPIO_Out(GPIO_BASE_{cp},{cn},1); delay_us(3);")
            self.em(f"GPIO_Out(GPIO_BASE_{cp},{cn},0);")
            self.dec()
            self.em("}")
            for fname, d in (("Stepper_CW", 1), ("Stepper_CCW", 0)):
                self.em(f"void {fname}(uint16_t n,uint8_t sp) {{")
                self.inc()
                if micro and P.stepper_ms_pins:
                    self.em("static uint8_t ms_done=0;")
                    self.em("if (!ms_done) { step_ms_init(); ms_done=1; }")
                self.em(f"uint32_t mul = (step_mode==2)?{usteps}UL:((step_mode==1)?2UL:1UL);")
                self.em("uint32_t total = (uint32_t)n*mul;")
                self.em("uint32_t d = sp ? (1000000UL/((uint32_t)sp*mul)) : 1000UL;")
                self.em(f"for (uint32_t i=0;i<total;i++) {{ step_pulse({d}); delay_us(d); }}")
                self.dec()
                self.em("}")
            self.em("void Stepper_Hold(void) { }")
        else:
            self.em("static void step_apply(uint8_t rev) {")
            self.inc()
            if micro:
                self.em(f"uint16_t n = (step_mode==2)?{4*usteps}:((step_mode==1)?8:4);")
            else:
                self.em("uint16_t n = (step_mode==1)?8:4;")
            self.em("uint16_t i = rev ? ((n - (step_idx % n)) % n) : (step_idx % n);")
            if micro:
                self.em("if (step_mode==2) step_coils(seq_micro[i][0],seq_micro[i][1],seq_micro[i][2],seq_micro[i][3]);")
                self.em("else if (step_mode==1) step_coils(seq_half[i][0],seq_half[i][1],seq_half[i][2],seq_half[i][3]);")
            else:
                self.em("if (step_mode==1) step_coils(seq_half[i][0],seq_half[i][1],seq_half[i][2],seq_half[i][3]);")
            self.em("else step_coils(seq_full[i][0],seq_full[i][1],seq_full[i][2],seq_full[i][3]);")
            self.em("step_idx++;")
            self.dec()
            self.em("}")
            for fname, rev in (("Stepper_CW", 0), ("Stepper_CCW", 1)):
                self.em(f"void {fname}(uint16_t n,uint8_t sp) {{")
                self.inc()
                self.em("uint32_t d = sp ? (1000UL/sp) : 10UL;")
                self.em(f"for (uint16_t i=0;i<n;i++) {{ step_apply({rev}); delay_ms(d); }}")
                self.dec()
                self.em("}")
            self.em("void Stepper_Hold(void) { step_apply(0); }")
        self.em("")

    def rt_servo(self, mcu):
        P = self.P
        tmap = timer_pin_map(mcu)
        used = sorted(p for p in P.servo_pins if p in tmap)
        allpins = sorted(set(P.servo_pins) | set(P.pulsout_pins))
        for pin in used:
            t, ch, af = tmap[pin]
            self.em(f"#define SV_{pin}_CCR (*(volatile uint32_t*)({t}_BASE+0x{0x34+(ch-1)*4:02X}))")
        self.em("")
        self.em("static void servo_pin_out(const char* pin,uint8_t v) {")
        self.inc()
        first = True
        for p in allpins:
            port, n = parse_pin(p)
            kw = "if" if first else "else if"
            self.em(f'{kw} (strcmp(pin,"{p}")==0) GPIO_Out(GPIO_BASE_{port},{n},v);')
            first = False
        if first:
            self.em("(void)pin; (void)v;")
        self.dec()
        self.em("}")
        self.em("void Servo_Init(const char* pin) {")
        self.inc()
        for pin in used:
            t, ch, af = tmap[pin]
            port, n = parse_pin(pin)
            self.em(f'if (strcmp(pin,"{pin}")==0) {{')
            self.inc()
            if t == "TIM1":
                self.em("*(volatile uint32_t*)RCC_APB2ENR |= (1<<11);")
            else:
                bit = {"TIM2": 0, "TIM3": 1, "TIM4": 2, "TIM5": 3}[t]
                self.em(f"*(volatile uint32_t*)RCC_APB1ENR |= (1<<{bit});")
            if mcu.cpu == "cortex-m3":
                self.em(f"GPIO_AF_F1(GPIO_BASE_{port},{n},0xB);")
            else:
                self.em(f"GPIO_AF_F4(GPIO_BASE_{port},{n},0,0,{af});")
            clk = timer_clock_expr(mcu, t)
            self.em(f"*(volatile uint32_t*)({t}_BASE+0x28) = {P.servo_frame_us}-1;")
            self.em(f"*(volatile uint32_t*)({t}_BASE+0x2C) = ({clk}/1000000UL)-1;")
            off = 0x18 + ((ch - 1) // 2) * 4
            sh = 8 if ((ch - 1) & 1) else 0
            self.em(f"{{ uint32_t m=*(volatile uint32_t*)({t}_BASE+0x{off:02X});")
            self.em(f"  m&=~(0xFFUL<<{sh}); m|=(0x68UL<<{sh});")
            self.em(f"  *(volatile uint32_t*)({t}_BASE+0x{off:02X})=m; }}")
            self.em(f"*(volatile uint32_t*)({t}_BASE+0x20) |= (1UL<<{(ch-1)*4});")
            self.em(f"SV_{pin}_CCR = {P.servo_min_us + (P.servo_max_us-P.servo_min_us)//2};")
            if t == "TIM1":
                self.em(f"*(volatile uint32_t*)({t}_BASE+0x44) |= (1UL<<15);")
            self.em(f"*(volatile uint32_t*)({t}_BASE+0x00) |= 1UL;")
            self.dec()
            self.em("}")
        if not used:
            self.em("(void)pin;")
        self.dec()
        self.em("}")
        self.em("void Servo_Set(const char* pin,uint16_t angle) {")
        self.inc()
        self.em("if (angle>180) angle=180;")
        self.em(f"uint32_t us = {P.servo_min_us}UL + ((uint32_t)angle*{P.servo_max_us-P.servo_min_us}UL)/180UL;")
        for pin in used:
            self.em(f'if (strcmp(pin,"{pin}")==0) {{ SV_{pin}_CCR = us; return; }}')
        self.em("(void)us;")
        self.dec()
        self.em("}")
        self.em("void PulsOut(const char* pin,uint32_t us) {")
        self.inc()
        self.em("servo_pin_out(pin,1); delay_us(us); servo_pin_out(pin,0);")
        self.dec()
        self.em("}")
        self.em("")

    # ========================================================================
    # F6 — Keypad 20 ms debounce with re-sampling
    # ========================================================================
    def rt_keypad(self):
        kp = self.P.keypad_pins or {}
        rows = [kp.get(f"KEYPAD_R{i}") for i in range(1, 5)]
        cols = [kp.get(f"KEYPAD_C{i}") for i in range(1, 5)]
        self.em("static const char keymap[4][4] = {{'1','2','3','A'},{'4','5','6','B'},")
        self.em("                                   {'7','8','9','C'},{'*','0','#','D'}};")
        self.em("uint8_t Keypad_Read(void) {")
        self.inc()
        for r in rows:
            if r:
                p, n = parse_pin(r)
                self.em(f"GPIO_Out(GPIO_BASE_{p},{n},1);")
        self.em("for (uint8_t r=0;r<4;r++) {")
        self.inc()
        for i, rr in enumerate(rows):
            if rr:
                p, n = parse_pin(rr)
                kw = "if" if i == 0 else "else if"
                self.em(f"{kw} (r=={i}) GPIO_Out(GPIO_BASE_{p},{n},0);")
        self.em("delay_us(10);")
        self.em("for (uint8_t c=0;c<4;c++) {")
        self.inc()
        self.em("uint8_t v=1;")
        for i, cc in enumerate(cols):
            if cc:
                p, n = parse_pin(cc)
                kw = "if" if i == 0 else "else if"
                self.em(f"{kw} (c=={i}) v = GPIO_In(GPIO_BASE_{p},{n});")
        self.em("if (!v) {")
        self.inc()
        # ---- F6: wait out the bounce window, then re-sample the same column ----
        self.em("delay_ms(20);")
        self.em("uint8_t v2=1;")
        for i, cc in enumerate(cols):
            if cc:
                p, n = parse_pin(cc)
                kw = "if" if i == 0 else "else if"
                self.em(f"{kw} (c=={i}) v2 = GPIO_In(GPIO_BASE_{p},{n});")
        self.em("if (!v2) {")
        self.inc()
        for rr in rows:
            if rr:
                p, n = parse_pin(rr)
                self.em(f"GPIO_Out(GPIO_BASE_{p},{n},1);")
        self.em("return (uint8_t)keymap[r][c];")
        self.dec()
        self.em("}")
        self.dec()
        self.em("}")
        self.dec()
        self.em("}")
        for rr in rows:
            if rr:
                p, n = parse_pin(rr)
                self.em(f"GPIO_Out(GPIO_BASE_{p},{n},1);")
        self.dec()
        self.em("}")
        self.em("return 0;")
        self.dec()
        self.em("}")
        self.em("")

    def rt_ledmatrix(self):
        self.em("void LEDMatrix_Set(uint8_t r,uint8_t c,uint8_t s) {")
        self.inc()
        self.em("if (r>=8||c>=8) return;")
        self.em("if (s) ledm[r] |= (1U<<c); else ledm[r] &= ~(1U<<c);")
        self.dec()
        self.em("}")
        self.em("")

    def rt_sevenseg(self):
        self.em(SEVEN_SEG_TABLE)
        self.em("void SevenSeg_Set(uint8_t d,uint8_t v) {")
        self.inc()
        self.em("if (d>=4) return;")
        self.em("seg_digits[d] = seg7[v & 0x0F];")
        self.dec()
        self.em("}")
        self.em("")

    def irq_handlers(self):
        mcu = MCUS[self.P.chip or "STM32F103C8"]
        tb = TIM_BASE_F103 if mcu.cpu == "cortex-m3" else TIM_BASE_F4XX
        done = set()
        for src in self.P.irqs:
            name = irq_handler_name(src, mcu)
            if name in done:
                continue
            done.add(name)
            self.em(f"void {name}(void) {{")
            self.inc()
            group = [s for s in self.P.irqs if irq_handler_name(s, mcu) == name]
            for s in group:
                h = self.P.irqs[s][0]
                if PIN_RE.match(s) or s.startswith("EXTI"):
                    pn = parse_pin(s)[1] if PIN_RE.match(s) else int(s[4:])
                    self.em(f"if (*(volatile uint32_t*)(EXTI_BASE+0x14) & (1UL<<{pn})) {{")
                    self.inc()
                    self.em(f"*(volatile uint32_t*)(EXTI_BASE+0x14) = (1UL<<{pn});")
                    self.em(f"{h.lower()}();")
                    self.dec()
                    self.em("}")
                elif s.startswith("TIM"):
                    b = tb.get(s)
                    if b:
                        self.em(f"if (*(volatile uint32_t*)({b}UL+0x10) & 1UL) {{")
                        self.inc()
                        self.em(f"*(volatile uint32_t*)({b}UL+0x10) = ~1UL;")
                        self.em(f"{h.lower()}();")
                        self.dec()
                        self.em("}")
                elif s.startswith("USART"):
                    # ---- D4: USART_SR = 0x00, USART_DR = 0x04 ----
                    sr = "0x00"
                    dr = "0x04"
                    self.em(f"if (*(volatile uint32_t*)({s}_BASE+{sr}) & (1UL<<5)) {{")
                    self.inc()
                    self.em(f"(void)*(volatile uint32_t*)({s}_BASE+{dr});")
                    self.em(f"{h.lower()}();")
                    self.dec()
                    self.em("}")
                elif s in ("ADC", "ADC1"):
                    self.em("if (*(volatile uint32_t*)(ADC1_BASE+0x00) & (1UL<<1)) {")
                    self.inc()
                    self.em("*(volatile uint32_t*)(ADC1_BASE+0x00) &= ~(1UL<<1);")
                    self.em(f"{h.lower()}();")
                    self.dec()
                    self.em("}")
                elif s.startswith("I2C"):
                    b = s.split("_")[0]
                    self.em(f"if (*(volatile uint32_t*)({b}_BASE+0x14) & (1UL<<1)) {{ {h.lower()}(); }}")
                elif s.startswith("SPI"):
                    self.em(f"if (*(volatile uint32_t*)({s}_BASE+0x08) & 1UL) {{")
                    self.inc()
                    self.em(f"(void)*(volatile uint32_t*)({s}_BASE+0x0C);")
                    self.em(f"{h.lower()}();")
                    self.dec()
                    self.em("}")
            self.dec()
            self.em("}")
        self.em("")

    def vectors(self):
        mcu = MCUS[self.P.chip or "STM32F103C8"]
        ih: Dict[int, str] = {}
        for src in self.P.irqs:
            n = irq_number(src, mcu)
            if n is not None:
                ih[n] = irq_handler_name(src, mcu)
        self.em("extern uint32_t _sidata,_sdata,_edata,_sbss,_ebss,_estack;")
        self.em("void Reset_Handler(void);")
        for h in ("NMI_Handler", "HardFault_Handler", "MemManage_Handler",
                  "BusFault_Handler", "UsageFault_Handler", "SVC_Handler",
                  "DebugMon_Handler", "PendSV_Handler", "Default_Handler"):
            self.em(f"void {h}(void) __attribute__((weak));")
        self.em("")
        for h in ("Default_Handler", "NMI_Handler", "HardFault_Handler",
                  "MemManage_Handler", "BusFault_Handler", "UsageFault_Handler",
                  "SVC_Handler", "DebugMon_Handler", "PendSV_Handler"):
            self.em(f"void {h}(void) {{ for(;;); }}")
        self.em("")
        mx = max(ih.keys()) if ih else -1
        total = max(mx + 1, 60 if mcu.cpu == "cortex-m3" else 90)
        self.em('__attribute__((section(".vectors"),used))')
        self.em(f"void (* const vectors[{16+total}])(void) = {{")
        self.inc()
        self.em("(void(*)(void))(&_estack),")
        self.em("Reset_Handler,")
        self.em("NMI_Handler,")
        self.em("HardFault_Handler,")
        self.em("MemManage_Handler,")
        self.em("BusFault_Handler,")
        self.em("UsageFault_Handler,")
        self.em("0, 0, 0, 0,")
        self.em("SVC_Handler,")
        self.em("DebugMon_Handler,")
        self.em("0,")
        self.em("PendSV_Handler,")
        self.em("SysTick_Handler,")
        for i in range(total):
            self.em(f"{ih.get(i,'Default_Handler')},")
        self.dec()
        self.em("};")
        self.em("")
        self.em("void Reset_Handler(void) {")
        self.inc()
        self.em("uint32_t* s=&_sidata; uint32_t* d=&_sdata;")
        self.em("while (d<&_edata) *d++=*s++;")
        self.em("d=&_sbss; while (d<&_ebss) *d++=0;")
        self.em("SystemClock_Config();")
        self.em("main();")
        self.em("for(;;);")
        self.dec()
        self.em("}")
# ============================================================================
# SECTION 7 — SIMULATION HAL
# ============================================================================
# NOTE: no PID stubs here. rt_pid() is emitted on the sim path too, because it
# is plain C over millis(). Defining PID_Compute here would duplicate it.
# Likewise IRQ glue is generated per-source by Codegen.runtimes() (V6b), so it
# must NOT appear here.
SIM_HAL_TOP = r"""
#ifndef SIM_HAL_H
#define SIM_HAL_H
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <math.h>
#define EV(fmt,...) do{printf(fmt "\n",##__VA_ARGS__);fflush(stdout);}while(0)
static uint64_t _t=0;
void sim_init(void){ setvbuf(stdout,NULL,_IOLBF,0); EV("SIM:INIT"); }
void sim_shutdown(void){ EV("SIM:SHUTDOWN"); }
uint32_t millis(void){ return (uint32_t)(_t & 0xFFFFFFFF); }
void sim_delay_ms(uint32_t ms){
    _t+=ms; EV("DELAY:%u",(unsigned)ms);
    uint32_t s = ms>1000?1000:ms;
    while(s--) usleep(1000);
}
void sim_gpio_high(const char* p){ EV("GPIO:%s:1",p); }
void sim_gpio_low(const char* p){ EV("GPIO:%s:0",p); }
void sim_gpio_toggle(const char* p){ EV("GPIO:%s:T",p); }
void sim_gpio_dir(const char* p){ EV("GPIO:%s:OUT",p); }
void sim_gpio_dirin(const char* p){ EV("GPIO:%s:IN",p); }
void sim_uart_init(const char* i,uint32_t b){ EV("UART:INIT:%s:%u",i,(unsigned)b); }
void sim_uart_send(uint8_t b){ EV("UART:TX:%u",b); }
void sim_uart_print_str(const char* s){ EV("UART:STR:%s",s); }
void sim_uart_print_int(int32_t v){ EV("UART:INT:%d",(int)v); }
void sim_uart_print_float(float v){ EV("UART:FLT:%.4f",v); }
void sim_spi_init(const char* i,uint8_t m,uint32_t s){ EV("SPI:INIT:%s:%u:%u",i,m,(unsigned)s); }
uint8_t sim_spi_xfer(uint8_t i,uint8_t r,uint8_t d){ EV("SPI:XFER:%u:%u:%u",i,r,d); return 0; }
void sim_i2c_init(const char* i,uint32_t k){ EV("I2C:INIT:%s:%u",i,(unsigned)k); }
void sim_i2c_sel(const char* i){ EV("I2C:SEL:%s",i); }
void sim_i2c_write(uint8_t a,uint8_t r,uint8_t d){ EV("I2C:W:%u:%u:%u",a,r,d); }
uint8_t sim_i2c_read(uint8_t a,uint8_t r){ EV("I2C:R:%u:%u",a,r); return 0; }
void sim_clock_trim(uint32_t v){ EV("CLOCK:TRIM:%u",(unsigned)v); }
/* ---- v9.59 V6a: PWM stubs. Codegen emits sim_pwm_* on the sim path. ---- */
void sim_pwm_init(const char* t,uint8_t ch,uint32_t hz){
    EV("PWM:INIT:%s:%u:%u",t,ch,(unsigned)hz);
}
void sim_pwm_set(const char* t,uint8_t ch,uint16_t duty){
    EV("PWM:SET:%s:%u:%u",t,ch,(unsigned)duty);
}
static char _lcd[2][17]; static int _lr=0,_lc=0;
void sim_lcd_init(void){ memset(_lcd,' ',32); _lcd[0][16]=0; _lcd[1][16]=0; EV("LCD:INIT"); }
void sim_lcd_clear(void){ memset(_lcd,' ',32); _lcd[0][16]=0; _lcd[1][16]=0; _lr=0; _lc=0; EV("LCD:CLEAR"); }
void sim_lcd_set_cursor(uint8_t c,uint8_t r){ _lr=r&1; _lc=c&15; EV("LCD:CURSOR:%u:%u",c,r); }
void sim_lcd_print(const char* s){
    while(*s){ if(_lc<16){ _lcd[_lr][_lc++]=*s; _lcd[_lr][16]=0; } s++; }
    EV("LCD:LINE:%d:%s",_lr,_lcd[_lr]);
}
void sim_lcd_print_int(int32_t v){ char b[16]; snprintf(b,16,"%d",(int)v); sim_lcd_print(b); }
void sim_lcd_print_float(float v){ char b[24]; snprintf(b,24,"%.2f",v); sim_lcd_print(b); }
static uint8_t _gl[1024]; static int16_t _gx=0,_gy=0;
"""
SIM_HAL_BOTTOM = r"""
void sim_glcd_init(void){ memset(_gl,0,sizeof(_gl)); EV("GLCD:INIT"); }
void sim_glcd_clear(void){ memset(_gl,0,sizeof(_gl)); EV("GLCD:CLEAR"); }
void sim_glcd_pixel(uint16_t x,uint16_t y,uint8_t c){
    if(x>=128||y>=64) return;
    uint16_t i=x+(y/8)*128; uint8_t b=1U<<(y&7);
    if(c) _gl[i]|=b; else _gl[i]&=~b;
    EV("GLCD:PIXEL:%u:%u:%u",x,y,c);
}
void sim_glcd_line(int16_t x0,int16_t y0,int16_t x1,int16_t y1,uint8_t c){
    int16_t dx=(x1>x0)?x1-x0:x0-x1, dy=(y1>y0)?y1-y0:y0-y1;
    int16_t sx=(x0<x1)?1:-1, sy=(y0<y1)?1:-1, e=dx-dy,e2;
    for(;;){ sim_glcd_pixel(x0,y0,c); if(x0==x1&&y0==y1)break;
        e2=2*e; if(e2>-dy){e-=dy;x0+=sx;} if(e2<dx){e+=dx;y0+=sy;} }
}
void sim_glcd_circle(int16_t cx,int16_t cy,int16_t r,uint8_t c){
    int16_t x=0,y=r,d=1-r;
    while(x<=y){
        sim_glcd_pixel(cx+x,cy+y,c); sim_glcd_pixel(cx-x,cy+y,c);
        sim_glcd_pixel(cx+x,cy-y,c); sim_glcd_pixel(cx-x,cy-y,c);
        sim_glcd_pixel(cx+y,cy+x,c); sim_glcd_pixel(cx-y,cy+x,c);
        sim_glcd_pixel(cx+y,cy-x,c); sim_glcd_pixel(cx-y,cy-x,c);
        if(d<0)d+=2*x+3; else{d+=2*(x-y)+5;y--;} x++;
    }
}
void sim_glcd_box(int16_t x,int16_t y,int16_t w,int16_t h,uint8_t c){
    sim_glcd_line(x,y,x+w-1,y,c); sim_glcd_line(x+w-1,y,x+w-1,y+h-1,c);
    sim_glcd_line(x+w-1,y+h-1,x,y+h-1,c); sim_glcd_line(x,y+h-1,x,y,c);
}
void sim_glcd_locate(int16_t x,int16_t y){ _gx=x; _gy=y; }
void sim_glcd_print(const char* s){
    while(*s){
        if(*s>=32 && *s<=126){ const uint8_t* g=sim_font[*s-32];
            for(int c=0;c<5;c++) for(int r=0;r<7;r++)
                if(g[c]&(1<<r)) sim_glcd_pixel(_gx+c,_gy+r,1); }
        _gx+=6; s++;
    }
}
static float _av[2][16]; static int _ai[2][16];
void sim_adc_inject(uint8_t u,uint8_t c,float v){ if(u<2&&c<16){_av[u][c]=v;_ai[u][c]=1;} }
float sim_adc_read(uint8_t u,uint8_t c,int sc,float lo,float hi){
    float raw=2048.0f;
    if(u<2&&c<16&&_ai[u][c]) raw=_av[u][c];
    return sc ? (lo+(hi-lo)*(raw/4095.0f)) : raw;
}
/* ---- I1: ADC filter state and helpers for the simulation path.
        Codegen.globals() emits these only for ARM (V2a), and
        Codegen.runtimes() does not re-emit the helpers here (V2b). ---- */
static float __adc_ema_filt[16] = {0};
static uint8_t __adc_ema_init[16] = {0};
static float __adc_sma_buf[16][32];
static uint8_t __adc_sma_idx[16] = {0};
static float __adc_sma_sum[16] = {0};
static uint8_t __adc_sma_init[16] = {0};
float adc_filter_ema(uint8_t ch, float raw, float alpha) {
    if (ch >= 16) return raw;
    if (alpha < 0.0f) alpha = 0.0f;
    if (alpha > 1.0f) alpha = 1.0f;
    if (!__adc_ema_init[ch]) {
        __adc_ema_filt[ch] = raw;
        __adc_ema_init[ch] = 1;
        return raw;
    }
    __adc_ema_filt[ch] = (alpha * raw) + ((1.0f - alpha) * __adc_ema_filt[ch]);
    return __adc_ema_filt[ch];
}
float adc_filter_sma(uint8_t ch, float raw, uint8_t window) {
    if (ch >= 16 || window < 1 || window > 32) return raw;
    if (!__adc_sma_init[ch]) {
        for (uint8_t i = 0; i < window; i++) __adc_sma_buf[ch][i] = raw;
        __adc_sma_sum[ch] = raw * (float)window;
        __adc_sma_init[ch] = 1;
        return raw;
    }
    __adc_sma_sum[ch] -= __adc_sma_buf[ch][__adc_sma_idx[ch]];
    __adc_sma_buf[ch][__adc_sma_idx[ch]] = raw;
    __adc_sma_sum[ch] += raw;
    __adc_sma_idx[ch] = (__adc_sma_idx[ch] + 1) % window;
    return __adc_sma_sum[ch] / (float)window;
}
static uint8_t _sm=0; static int32_t _sp=0;
void sim_step_mode(uint8_t m){ _sm=m; EV("STEPPER:MODE:%u",m); }
void sim_step_cw(uint16_t n,uint8_t s){ _sp+=n; EV("STEPPER:CW:%u:%u:%d",n,s,(int)_sp); }
void sim_step_ccw(uint16_t n,uint8_t s){ _sp-=n; EV("STEPPER:CCW:%u:%u:%d",n,s,(int)_sp); }
void sim_step_hold(void){ EV("STEPPER:HOLD:%d",(int)_sp); }
void sim_servo(const char* p,uint16_t a){ EV("SERVO:%s:%u",p,a); }
void sim_pulsout(const char* p,uint32_t us){ EV("PULSOUT:%s:%u",p,(unsigned)us); }
static uint8_t _ep[256]; static uint8_t _ep_dirty=0;
void sim_ep_write(uint32_t a,uint8_t v){ if(a<256){_ep[a]=v; _ep_dirty=1; EV("EP:W:%u:%u",(unsigned)a,v);} }
uint8_t sim_ep_read(uint32_t a){ return (a<256)?_ep[a]:0xFF; }
void sim_ep_flush(void){ if(_ep_dirty){ EV("EP:FLUSH"); _ep_dirty=0; } }
void EPFlush(void){ sim_ep_flush(); }
static uint8_t _kp_row=0,_kp_col=0,_kp_valid=0;
void sim_keypad_press(uint8_t r,uint8_t c){ _kp_row=r; _kp_col=c; _kp_valid=1; }
uint8_t Keypad_Read(void){
    static const char km[4][4]={{'1','2','3','A'},{'4','5','6','B'},
                                {'7','8','9','C'},{'*','0','#','D'}};
    if(!_kp_valid) return 0;
    _kp_valid=0;
    return (uint8_t)km[_kp_row&3][_kp_col&3];
}
void sim_ledmatrix(uint8_t r,uint8_t c,uint8_t s){ EV("LEDMATRIX:%u:%u:%u",r,c,s); }
void sim_sevenseg(uint8_t d,uint8_t v){ EV("SEVENSEG:%u:%u",d,v); }
void sim_scope(uint8_t ch,float v){ EV("SCOPE:%u:%.4f",ch,v); }
void sim_logic(uint8_t ch,uint8_t v){ EV("LOGIC:%u:%u",ch,v); }
/* ---- v9.59 V6a: Watchdog stubs. Codegen emits the ARM names on both paths. ---- */
void Watchdog_Enable(uint32_t ms){ EV("WDG:EN:%u",(unsigned)ms); }
void Watchdog_Feed(void){ EV("WDG:FEED"); }
/* ---- v9.59 V6a: RTC stubs. State is held so the system variables read back
        what RTC_SET_TIME / RTC_SET_DATE wrote. ---- */
static uint8_t _rtc_h=0,_rtc_m=0,_rtc_s=0,_rtc_d=1,_rtc_mo=1,_rtc_y=0,_rtc_wd=1;
void RTC_Init(void){ EV("RTC:INIT"); }
void RTC_SetTime(uint8_t h,uint8_t m,uint8_t s){
    _rtc_h=h; _rtc_m=m; _rtc_s=s; EV("RTC:TIME:%u:%u:%u",h,m,s);
}
void RTC_SetDate(uint8_t d,uint8_t m,uint8_t y){
    _rtc_d=d; _rtc_mo=m; _rtc_y=y; EV("RTC:DATE:%u:%u:%u",d,m,y);
}
void RTC_GetTime(uint8_t* h,uint8_t* m,uint8_t* s){
    *h=_rtc_h; *m=_rtc_m; *s=_rtc_s; EV("RTC:GET");
}
uint8_t RTC_GetHour(void){ return _rtc_h; }
uint8_t RTC_GetMinute(void){ return _rtc_m; }
uint8_t RTC_GetSecond(void){ return _rtc_s; }
uint8_t RTC_GetDay(void){ return _rtc_d; }
uint8_t RTC_GetMonth(void){ return _rtc_mo; }
uint8_t RTC_GetYear(void){ return _rtc_y; }
uint8_t RTC_GetDayOfWeek(void){ return _rtc_wd; }
/* ---- ModbusRTU simulation stubs (USART1 only) ---- */
static uint16_t sim_mb_regs[32];
static uint8_t sim_mb_id=1;
static void (*sim_mb_cb)(void)=(void*)0;
static uint16_t sim_mb_cb_reg=0;
/* F3: MODBUSRTUERROR / MODBUSRTUBLOCK reference these names in sim. */
static uint8_t mb_error=0;
static uint16_t mb_master_cache[32];
void MB_SlaveInit(uint8_t id){
    sim_mb_id=id;
    memset(sim_mb_regs,0,sizeof(sim_mb_regs));
    memset(mb_master_cache,0,sizeof(mb_master_cache));
    mb_error=0;
    EV("MODBUS:INIT:%u",id);
}
void MB_OnRequest(uint16_t r,void(*cb)(void)){
    sim_mb_cb_reg=r; sim_mb_cb=cb;
    EV("MODBUS:ONREQUEST:%u",r);
}
void MB_Write(uint8_t s,uint16_t r,uint16_t v){
    mb_error=0;
    if(r<32){
        sim_mb_regs[r]=v;
        if(sim_mb_cb && r==sim_mb_cb_reg) sim_mb_cb();
    } else mb_error=2;
    EV("MODBUS:WRITE:%u:%u:%u",s,r,v);
}
uint16_t MB_Read(uint8_t s,uint16_t r,uint16_t qty){
    mb_error=0;
    if(qty==0) qty=1;
    if(qty>32) qty=32;
    if(r>=32 || (r+qty)>32){ mb_error=2; EV("MODBUS:READ:%u:%u:%u",s,r,qty); return 0; }
    for(uint16_t i=0;i<qty;i++) mb_master_cache[i]=sim_mb_regs[r+i];
    EV("MODBUS:READ:%u:%u:%u",s,r,qty);
    return mb_master_cache[0];
}
void MB_SlavePoll(void){ EV("MODBUS:POLL"); }
#endif
"""
SIM_HAL = SIM_HAL_TOP + FONT5X7.replace("font5x7", "sim_font") + SIM_HAL_BOTTOM

# ============================================================================
# SECTION 8 — RENODE, LINKER, BUILD PIPELINE
# ============================================================================
def renode_repl(chip: str) -> str:
    m = MCUS.get(chip, MCUS["STM32F103C8"])
    ubase = "0x40013800" if m.cpu == "cortex-m3" else "0x40011000"
    model = "UART.STM32_UART" if m.cpu == "cortex-m3" else "UART.STM32F4_USART"
    cpu_cls = "CortexM3" if m.cpu == "cortex-m3" else "CortexM4"
    return textwrap.dedent(f"""\
    // MCUBASIC32 v9.60 — Renode platform for {m.name}
    cpu: CPU.{cpu_cls} @ sysbus
        cpuType: "{m.cpu}"
        PerformanceInMips: {m.max_mhz}
    flash: Memory.MappedMemory @ sysbus {m.flash_origin}
        size: 0x{m.flash_kb*1024:x}
    sram: Memory.MappedMemory @ sysbus {m.ram_origin}
        size: 0x{m.ram_kb*1024:x}
    uart1: {model} @ sysbus {ubase}
        -> cpu@0
    """)

def renode_resc(chip: str, elf: str) -> str:
    return textwrap.dedent(f"""\
    mach create "{chip}"
    machine LoadPlatformDescription @platform.repl
    sysbus LoadELF @{elf}
    showAnalyzer uart1
    start
    """)

def run_renode(d: str, chip: str) -> Tuple[bool, str]:
    elf = os.path.join(d, "firmware.elf")
    if not os.path.exists(elf):
        return False, "firmware.elf missing — build first"
    open(os.path.join(d, "platform.repl"), "w").write(renode_repl(chip))
    open(os.path.join(d, "run.resc"), "w").write(renode_resc(chip, "firmware.elf"))
    exe = shutil.which("renode")
    if not exe:
        return False, "renode not in PATH"
    try:
        subprocess.Popen([exe, "run.resc"], cwd=d)
        return True, f"Renode launched in {d}"
    except Exception as e:
        return False, f"Renode launch failed: {e}"

def linker(m: MCU) -> str:
    return textwrap.dedent(f"""\
    /* MCUBASIC32 v9.60 linker — {m.name} */
    ENTRY(Reset_Handler)
    MEMORY {{
        FLASH (rx)  : ORIGIN = {m.flash_origin}, LENGTH = {m.flash_len}
        RAM   (rwx) : ORIGIN = {m.ram_origin},   LENGTH = {m.ram_len}
    }}
    _estack = ORIGIN(RAM) + LENGTH(RAM);
    SECTIONS {{
        .vectors : {{ KEEP(*(.vectors)) }} > FLASH
        .text    : {{ *(.text*) *(.rodata*) *(.glue_7) *(.glue_7t) }} > FLASH
        .ARM.extab : {{ *(.ARM.extab*) }} > FLASH
        .ARM : {{ __exidx_start = .; *(.ARM.exidx*) __exidx_end = .; }} > FLASH
        _sidata = LOADADDR(.data);
        .data : {{ . = ALIGN(4); _sdata = .; *(.data*) . = ALIGN(4); _edata = .; }} > RAM AT> FLASH
        .bss  : {{ . = ALIGN(4); _sbss = .; *(.bss*) *(COMMON) . = ALIGN(4); _ebss = .; }} > RAM
        ._heap : {{ . = ALIGN(8); PROVIDE(end = .); PROVIDE(_end = .); PROVIDE(__end__ = .); }} > RAM
        /DISCARD/ : {{ *(.comment) *(.note*) }}
    }}
    """)

def _walk_expr(e):
    """Yield every node in an expression tree, depth first."""
    if e is None:
        return
    yield e
    if isinstance(e, NBin):
        yield from _walk_expr(e.a)
        yield from _walk_expr(e.b)
    elif isinstance(e, NUna):
        yield from _walk_expr(e.a)
    elif isinstance(e, NCall):
        for a in e.args:
            yield from _walk_expr(a)
    elif isinstance(e, NReadAd12):
        if e.lo:
            yield from _walk_expr(e.lo)
        if e.hi:
            yield from _walk_expr(e.hi)
    elif isinstance(e, NMBBlock):
        yield from _walk_expr(e.idx)


def _walk(n):
    """Yield every AST node in a statement tree, depth first."""
    yield n
    if isinstance(n, NIf):
        for s in n.body:
            yield from _walk(s)
        for _, b in n.elseifs:
            for s in b:
                yield from _walk(s)
        for s in n.elseb:
            yield from _walk(s)
    elif isinstance(n, (NFor, NDo)):
        for s in n.body:
            yield from _walk(s)
    elif isinstance(n, NSelect):
        for _, b in n.cases:
            for s in b:
                yield from _walk(s)
        for s in n.elseb:
            yield from _walk(s)
    # v9.59: descend into expressions so nested NReadAd12 is found
    if isinstance(n, NAssign):
        yield from _walk_expr(n.val)
    elif isinstance(n, NPrint):
        for it in n.items:
            yield from _walk_expr(it)

def _all_stmts(P: Parser):
    if P.program:
        for s in P.program.stmts:
            yield from _walk(s)
    for sub in P.subs.values():
        for s in sub.body:
            yield from _walk(s)
    for fn in P.funcs.values():
        for s in fn.body:
            yield from _walk(s)

def _pwm_pin(mcu: MCU, tim: str, ch: int) -> Optional[str]:
    tbl = PWM_PINS_F1 if mcu.cpu == "cortex-m3" else PWM_PINS_F4
    val = tbl.get((tim, ch))
    if not val:
        return None
    if mcu.cpu == "cortex-m3":
        p, n = val
    else:
        p, n, _af = val
    return f"P{p}{n}"

def _pin_claims(P: Parser, mcu: MCU) -> Dict[str, List[str]]:
    """D7 + A14 + F1 + I2 — map every physical pin to the roles claiming it."""
    claims: Dict[str, List[str]] = {}
    def claim(pin: Optional[str], role: str):
        if pin and PIN_RE.match(pin):
            claims.setdefault(pin, []).append(role)
    if P.lcd_pins:
        for k, v in P.lcd_pins.items():
            claim(v, f"LCD.{k}")
    if P.glcd_cfg:
        for k, v in P.glcd_cfg["pins"].items():
            claim(v, f"GLCD.{k}")
    if P.keypad_pins:
        for k, v in P.keypad_pins.items():
            claim(v, f"KEYPAD.{k}")
    for k, v in P.stepper_pins.items():
        claim(v, f"STEPPER.{k}")
    for k, v in P.stepper_ms_pins.items():
        claim(v, f"STEPPER.{k}")
    for p in sorted(P.servo_pins):
        claim(p, f"SERVO({p})")
    for p in sorted(P.pulsout_pins):
        claim(p, f"PULSOUT({p})")
    for p in sorted(P.spi_cs_pins):
        claim(p, "SPI.CS")
    claim(P.modbus_de, "MODBUS_DE")
    claim(P.modbus_re, "MODBUS_RE")
    for u in sorted(P.uart_cfg):
        if u in UART_PINS:
            (tp, tn), (rp, rn) = UART_PINS[u]
            claim(f"P{tp}{tn}", f"{u}.TX")
            claim(f"P{rp}{rn}", f"{u}.RX")
    for s in sorted(P.spi_cfg):
        if s in SPI_PINS:
            (cp, cn), (ip, inn), (op, on) = SPI_PINS[s]
            claim(f"P{cp}{cn}", f"{s}.SCK")
            claim(f"P{ip}{inn}", f"{s}.MISO")
            claim(f"P{op}{on}", f"{s}.MOSI")
    for i in sorted(P.i2c_cfg):
        if i in I2C_PINS:
            (cp, cn), (dp, dn) = I2C_PINS[i]
            claim(f"P{cp}{cn}", f"{i}.SCL")
            claim(f"P{dp}{dn}", f"{i}.SDA")
    for src in sorted(P.irqs):
        if PIN_RE.match(src):
            claim(src, f"IRQ({src})")
    # ---- A14 + I2: GPIO claims carry the pull configuration ----
    for pin, role in sorted(P.used_pins.items()):
        pull = P.gpio_pulls.get(pin, "PULL_UP")
        claim(pin, f"GPIO.{role}.{pull}")
    for n in _all_stmts(P):
        if isinstance(n, NReadAd12):
            m = ADC_RE.match(n.channel)
            if m:
                ch = int(m.group(2))
                if ch in ADC_PINS:
                    pp, pn = ADC_PINS[ch]
                    claim(f"P{pp}{pn}", f"ADC1_IN{ch}")
        elif isinstance(n, (NPwmInit, NPwmSet)):
            claim(_pwm_pin(mcu, n.tim, n.ch), f"PWM({n.tim}_CH{n.ch})")
    return claims

def translate(src: str, chip: Optional[str] = None, sim: bool = False) -> Tuple[str, Parser, List[str]]:
    P = Parser(Lexer(src).tokenize())
    P.parse_program()
    if chip:
        if chip not in MCUS:
            P.errors.append(f"unknown chip override '{chip}'")
        else:
            P.chip = chip
            # ---- E7: revalidate MHz after a CLI chip override ----
            canon = MCUS[chip].name
            ok = SUPPORTED_MHZ.get(canon, SUPPORTED_MHZ.get(chip, set()))
            if ok and P.mhz not in ok:
                P.errors.append(
                    f"{chip} PLL cannot produce {P.mhz} MHz. "
                    f"Supported: {', '.join(str(x) for x in sorted(ok))}")
    if not P.chip:
        P.chip = "STM32F103C8"
    mcu = MCUS.get(P.chip, MCUS["STM32F103C8"])
    for uid in P.uart_cfg:
        if uid not in mcu.uarts:
            P.errors.append(f"{uid} not available on {mcu.name}")
    for sid in P.spi_cfg:
        if sid not in mcu.spis:
            P.errors.append(f"{sid} not available on {mcu.name}")
    for iid in P.i2c_cfg:
        if iid not in mcu.i2cs:
            P.errors.append(f"{iid} not available on {mcu.name}")
    claims = _pin_claims(P, mcu)
    for pin in sorted(claims):
        roles = claims[pin]
        if len(roles) < 2:
            continue
        uniq = sorted(set(roles))
        if len(uniq) < 2:
            continue
        # Tied DE//RE half-duplex wiring is legal.
        if set(uniq) == {"MODBUS_DE", "MODBUS_RE"}:
            continue
        # F1: an SPI CS pin driven as a normal GPIO output is the same
        # electrical role; allow init-high then SPICS on the same pin.
        if set(uniq) <= {"SPI.CS", "GPIO.OUT.PULL_UP"}:
            continue
        # I2: the same pin declared IN twice with different pulls is a
        # deliberate re-configuration; last declaration wins.
        if all(r.startswith("GPIO.IN.") for r in uniq):
            continue
        # ---- v9.59 V5: DIR pin IN plus ON INTERRUPT on the same pin is legal.
        #      EXTI needs the pin as an input; saying so explicitly is good
        #      practice, not a conflict. GPIO.OUT + IRQ still conflicts. ----
        if all(r.startswith("GPIO.IN.") or r.startswith("IRQ(") for r in uniq):
            continue
        P.errors.append(
            f"pin conflict on {pin}: {', '.join(uniq)} — "
            f"one pin cannot serve two roles")
    if P.errors:
        return "", P, P.errors
    return Codegen(P, sim).generate(), P, P.errors

def build(d: str, chip: str) -> Tuple[bool, str]:
    m = MCUS.get(chip, MCUS["STM32F103C8"])
    ld = os.path.join(d, f"{chip.lower()}.ld")
    c = os.path.join(d, "main.c")
    elf = os.path.join(d, "firmware.elf")
    binf = os.path.join(d, "firmware.bin")
    hexf = os.path.join(d, "firmware.hex")
    mapf = os.path.join(d, "firmware.map")
    asmf = os.path.join(d, "firmware.asm")
    open(ld, "w").write(linker(m))
    cmd = ["arm-none-eabi-gcc", f"-mcpu={m.cpu}", "-mthumb"]
    if m.fpu:
        cmd += ["-mfloat-abi=hard", "-mfpu=fpv4-sp-d16"]
    # ---- E3: newlib-nano omits float formatting unless forced ----
    cmd += ["-O2", "-Wall", "-ffunction-sections", "-fdata-sections",
            "-specs=nano.specs", "-specs=nosys.specs",
            "-u", "_printf_float",
            f"-Wl,-Map,{mapf}", "-Wl,--gc-sections", "-nostartfiles",
            c, "-T", ld, "-o", elf, "-lc", "-lm", "-lgcc"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=d)
        if r.returncode != 0:
            return False, "GCC failed:\n" + r.stderr
    except FileNotFoundError:
        return False, "arm-none-eabi-gcc not found in PATH"
    for args in (["-O", "binary", elf, binf], ["-O", "ihex", elf, hexf]):
        rr = subprocess.run(["arm-none-eabi-objcopy"] + args,
                            capture_output=True, text=True, cwd=d)
        if rr.returncode != 0:
            return False, "objcopy failed:\n" + rr.stderr
    subprocess.run(["arm-none-eabi-objdump", "-d", elf],
                   stdout=open(asmf, "w"), cwd=d)
    sz = subprocess.run(["arm-none-eabi-size", "-A", "-d", elf],
                        capture_output=True, text=True, cwd=d)
    kb = os.path.getsize(binf) / 1024.0
    return True, (f"Build OK — {m.name}\n"
                  f"  ELF : {elf}\n"
                  f"  BIN : {binf} ({kb:.2f} KB)\n"
                  f"  HEX : {hexf}\n"
                  f"  MAP : {mapf}\n"
                  f"  ASM : {asmf}\n\n{sz.stdout}")

def build_sim(d: str) -> Tuple[bool, str, str]:
    c = os.path.join(d, "main_sim.c")
    h = os.path.join(d, "sim_hal.h")
    exe = os.path.join(d, "sim_binary")
    open(h, "w").write(SIM_HAL)
    if not os.path.exists(c):
        return False, "", "main_sim.c missing"
    try:
        r = subprocess.run(["gcc", "-O1", "-Wall", c, "-o", exe, "-lm"],
                           capture_output=True, text=True, cwd=d)
        if r.returncode != 0:
            return False, "", "host gcc failed:\n" + r.stderr
        return True, exe, ""
    except FileNotFoundError:
        return False, "", "host gcc not found"

def flash_stlink(binf: str) -> Tuple[bool, str]:
    try:
        r = subprocess.run(["st-flash", "write", binf, "0x08000000"],
                           capture_output=True, text=True)
        return r.returncode == 0, r.stdout + r.stderr
    except FileNotFoundError:
        return False, "st-flash not found in PATH"

# ============================================================================
# SECTION 9 — TEST SUITE (196 checks + 3 naming audits)
# ============================================================================
def run_tests() -> int:
    print("=" * 76)
    print("MCUBASIC32 v9.60 — Regression Test Suite")
    print("=" * 76)
    passed = 0
    failed = 0
    HAS_ARM = shutil.which("arm-none-eabi-gcc") is not None
    HAS_GCC = shutil.which("gcc") is not None
    # ---- v9.59 V7: build the legacy tokens at runtime so this source file
    #      does not itself contain them. Otherwise the naming audit below
    #      would match its own assertions and fail on every run. ----
    LEGACY_W = "EEPROM" + "_WRITE"
    LEGACY_R = "EEPROM" + "_READ"
    def T(name, fn):
        nonlocal passed, failed
        try:
            fn()
            print(f"  PASS  {name}")
            passed += 1
        except AssertionError as e:
            print(f"  FAIL  {name}: {e}")
            failed += 1
        except Exception as e:
            print(f"  ERR   {name}: {type(e).__name__}: {e}")
            failed += 1
    def tr(src, sim=False):
        return translate(src, None, sim)
    def simrun(src):
        c, p, e = tr(src, True)
        assert not e, e
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "main_sim.c"), "w").write(c)
            ok, exe, err = build_sim(d)
            assert ok, err
            r = subprocess.run([exe], capture_output=True, text=True, timeout=20)
            return r.stdout
    def armbuild(src):
        c, p, e = tr(src, False)
        assert not e, e
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "main.c"), "w").write(c)
            ok, msg = build(d, p.chip)
            assert ok, msg
    HDR = "#CHIP STM32F411CE, 100\n"
    HDR_RE = "#CHIP STM32F411RE, 100\n"
    HDR_401 = "#CHIP STM32F401RE, 84\n"
    HDR_103 = "#CHIP STM32F103C8, 72\n"
    LCD = ("#DEFINE LCD_RS PA0\n#DEFINE LCD_EN PA1\n#DEFINE LCD_D4 PA2\n"
           "#DEFINE LCD_D5 PA3\n#DEFINE LCD_D6 PA4\n#DEFINE LCD_D7 PA5\n")
    KS = ("#DEFINE GLCD_RS PC0\n#DEFINE GLCD_RW PC1\n#DEFINE GLCD_EN PC2\n"
          "#DEFINE GLCD_CS1 PC3\n#DEFINE GLCD_CS2 PC4\n"
          "#DEFINE GLCD_D0 PA0\n#DEFINE GLCD_D1 PA1\n#DEFINE GLCD_D2 PA2\n"
          "#DEFINE GLCD_D3 PA3\n#DEFINE GLCD_D4 PA4\n#DEFINE GLCD_D5 PA5\n"
          "#DEFINE GLCD_D6 PA6\n#DEFINE GLCD_D7 PA7\n")
    KS2 = ("#DEFINE GLCD_RS PC0\n#DEFINE GLCD_RW PC1\n#DEFINE GLCD_EN PC2\n"
           "#DEFINE GLCD_CS1 PC3\n#DEFINE GLCD_CS2 PC4\n"
           "#DEFINE GLCD_D0 PB0\n#DEFINE GLCD_D1 PB1\n#DEFINE GLCD_D2 PB2\n"
           "#DEFINE GLCD_D3 PB3\n#DEFINE GLCD_D4 PB4\n#DEFINE GLCD_D5 PB5\n"
           "#DEFINE GLCD_D6 PB6\n#DEFINE GLCD_D7 PB7\n")
    ST_SER = "#DEFINE GLCD_CS PC0\n#DEFINE GLCD_CLK PC1\n#DEFINE GLCD_DAT PC2\n"
    ST_PAR = ("#DEFINE GLCD_RS PC0\n#DEFINE GLCD_RW PC1\n#DEFINE GLCD_EN PC2\n"
              "#DEFINE GLCD_CS PC3\n#DEFINE GLCD_PSB PC4\n#DEFINE GLCD_RST PC5\n"
              "#DEFINE GLCD_D0 PA0\n#DEFINE GLCD_D1 PA1\n#DEFINE GLCD_D2 PA2\n"
              "#DEFINE GLCD_D3 PA3\n#DEFINE GLCD_D4 PA4\n#DEFINE GLCD_D5 PA5\n"
              "#DEFINE GLCD_D6 PA6\n#DEFINE GLCD_D7 PA7\n")
    KP = ("#DEFINE KEYPAD_R1 PB0\n#DEFINE KEYPAD_R2 PB1\n#DEFINE KEYPAD_R3 PB2\n"
          "#DEFINE KEYPAD_R4 PB3\n#DEFINE KEYPAD_C1 PB4\n#DEFINE KEYPAD_C2 PB5\n"
          "#DEFINE KEYPAD_C3 PB6\n#DEFINE KEYPAD_C4 PB7\n")
    S4 = ("#DEFINE STEPPER_A PA0\n#DEFINE STEPPER_B PA1\n"
          "#DEFINE STEPPER_C PA2\n#DEFINE STEPPER_D PA3\n")
    SD = "#DEFINE STEP_PIN PB0\n#DEFINE DIR_PIN PB1\n"
    MICRO = "#DEFINE STEPPER_MODE MICRO\n"
    # ---- t001-t153: v9.47 base suite ----
    def t001():
        c, _, e = tr(HDR + "DIM x AS WORD\nx = 42\n")
        assert not e and "x = 42;" in c
    T("001 basic assignment", t001)
    def t002():
        _, _, e = tr(HDR + "x = 1\n")
        assert len(e) == 1 and "undeclared" in e[0]
    T("002 EXPLICIT enforced", t002)
    def t003():
        _, _, e = tr(HDR + "#DEFINE A PA0\n#DEFINE A PA1\n")
        assert len(e) == 1 and "double declaration" in e[0]
    T("003 double #DEFINE rejected", t003)
    def t004():
        _, _, e = tr(HDR + "#DEFINE X ADC1_IN0\n")
        assert len(e) == 1 and "ADC" in e[0]
    T("004 ADC alias define rejected", t004)
    def t005():
        c, _, e = tr(HDR + "#DEFINE LED PC13\nHIGH LED\n")
        assert not e and "0x40020800" in c
    T("005 define pin expansion", t005)
    def t006():
        c, _, e = tr(HDR + "DIM i AS WORD\nFOR i = 0 TO 5\nNEXT\n")
        assert not e
        assert "int64_t __for_end = (int64_t)(5);" in c
        assert "int64_t __for_step = (int64_t)(1);" in c
        assert "while (__for_step != 0)" in c
    T("006 FOR NEXT guarded emission", t006)
    def t007():
        c, _, e = tr(HDR + "DO\nLOOP\n")
        assert not e and "} while (1);" in c
    T("007 bare DO LOOP", t007)
    def t008():
        c, _, e = tr(HDR + "DIM x AS WORD\nDO\nLOOP UNTIL x > 5\n")
        assert not e and "while (!(x > 5));" in c
    T("008 LOOP UNTIL", t008)
    def t009():
        c, _, e = tr(HDR + "DIM x AS WORD\nIF x > 1 THEN\nELSEIF x > 0 THEN\nELSE\nEND IF\n")
        assert not e and "else if" in c
    T("009 IF ELSEIF ELSE", t009)
    def t010():
        c, _, e = tr(HDR + "SUB f\nEND SUB\nCALL f\n")
        assert not e and "f();" in c
    T("010 SUB CALL", t010)
    def t011():
        c, _, e = tr(HDR + "FUNCTION f(x AS WORD) AS WORD\nRETURN x\nEND FUNCTION\nDIM y AS WORD\ny = f(3)\n")
        assert not e and "uint16_t f(uint16_t x)" in c
    T("011 FUNCTION RETURN", t011)
    def t012():
        c, _, e = tr(HDR + "DIM x AS WORD\nSELECT x\nCASE 1\nCASE 2\nEND SELECT\n")
        assert not e and "switch ((int32_t)(x))" in c
    T("012 SELECT CASE literal switch", t012)
    def t013():
        c, _, e = tr(HDR + "CONST K = 5\nDIM x AS WORD\nx = K\n")
        assert not e
        assert "static const int32_t k = 5;" in c
        assert "x = k;" in c
    T("013 CONST emits a definition", t013)
    def t014():
        c, _, e = tr(HDR + 'DIM s AS STRING\ns = "hi"\n')
        assert not e and "static char s[64];" in c
        assert 'strncpy(s, "hi", 63);' in c
        assert "s[63] = 0;" in c
    T("014 STRING assignment uses strncpy", t014)
    def t015():
        _, _, e = tr(HDR + "WAIT 5 FOO\n")
        assert len(e) == 1 and "MS/US/S" in e[0]
    T("015 WAIT bad unit rejected", t015)
    def t016():
        c, _, e = tr(HDR + "HIGH PA0\n")
        assert not e and "GPIO_AutoInit" in c and "r|=(1UL<<0)" in c
    T("016 HIGH auto output", t016)
    def t017():
        c, _, e = tr(HDR + "LOW PB5\n")
        assert not e and "r|=(1UL<<10)" in c
    T("017 LOW auto output", t017)
    def t018():
        c, _, e = tr(HDR + "TOGGLE PC13\n")
        assert not e and "r|=(1UL<<26)" in c
    T("018 TOGGLE auto output", t018)
    def t019():
        c, _, e = tr(HDR + "SET PA0 ON\n")
        assert not e and "r|=(1UL<<0)" in c
    T("019 SET ON", t019)
    def t020():
        c, _, e = tr(HDR + "SET PA0 OFF\n")
        assert not e and "0x00010000U" in c
    T("020 SET OFF", t020)
    def t021():
        for st in ("HIGH", "LOW", "TRUE", "FALSE", "1", "0"):
            _, _, e = tr(HDR + f"SET PA0 {st}\n")
            assert not e, st
    T("021 SET all states", t021)
    def t022():
        _, _, e = tr(HDR + "SET PA0\n")
        assert not e
    T("022 bare SET defaults ON", t022)
    def t023():
        _, _, e = tr(HDR + "SET PA0 MAYBE\n")
        assert len(e) == 1
    T("023 invalid SET state rejected", t023)
    def t024():
        c, _, e = tr(HDR + "DIR PA0 OUT\n")
        assert not e and "GPIO_AutoInit" in c
    T("024 DIR OUT", t024)
    def t025():
        c, _, e = tr(HDR + "DIR PA0 IN\n")
        assert not e
        assert "q&=~(3UL<<0); q|=(1UL<<0);" in c
    T("025 DIR IN pull-up register bits", t025)
    def t026():
        c, _, e = tr(HDR_103 + "HIGH PA0\n")
        assert not e and "GPIO_AF_F1(GPIO_BASE_A,0,0x2)" in c
    T("026 F103 auto direction", t026)
    def t027():
        _, _, e = tr(HDR + "DIR PA0 IN\nHIGH PA0\n")
        assert len(e) == 1 and "cannot also drive" in e[0]
    T("027 IN then OUT conflict", t027)
    def t028():
        _, _, e = tr(HDR + "HIGH PA0\nDIR PA0 IN\n")
        assert len(e) == 1 and "cannot declare DIR IN" in e[0]
    T("028 OUT then IN conflict", t028)
    def t029():
        c, p, e = tr(HDR + LCD + 'PRINT "Hi"\n')
        assert not e and p.lcd_pins is not None and "LCD_Print" in c
    T("029 LCD auto config", t029)
    def t030():
        c, _, e = tr(HDR + LCD + "CLS\nLOCATE 3,1\n")
        assert not e and "LCD_Clear" in c and "LCD_SetCursor" in c
    T("030 CLS LOCATE", t030)
    def t031():
        c, _, e = tr(HDR + LCD + 'SERPRINT "Hi"\n')
        assert not e and "uart_print_str" in c
    T("031 SERPRINT UART", t031)
    def t032():
        c, p, e = tr(HDR + KS + "GLCDCLS\n")
        assert not e and p.glcd_cfg["kind"] == "KS0108"
    T("032 KS0108 detect", t032)
    def t033():
        c, _, e = tr(HDR + KS + "GLCDCLS\n")
        for cmd in ("0x3F", "0xC0", "0xB8", "0x40"):
            assert f"KS_Cmd({cmd}" in c
    T("033 KS0108 init sequence", t033)
    def t034():
        c, p, e = tr(HDR + ST_SER + "GLCDCLS\n")
        assert not e and p.glcd_cfg["kind"] == "ST7920_SERIAL"
    T("034 ST7920 serial detect", t034)
    def t035():
        c, p, e = tr(HDR + ST_PAR + "GLCDCLS\n")
        assert not e and p.glcd_cfg["kind"] == "ST7920_PARALLEL"
    T("035 ST7920 parallel detect", t035)
    def t036():
        c, _, e = tr(HDR + "PIXEL 1,2,1\nLINE 0,0,9,9,1\nCIRCLE 5,5,3,1\nBOX 0,0,4,4,1\n")
        assert not e and all(x in c for x in ("GLCD_Pixel", "GLCD_Line", "GLCD_Circle", "GLCD_Box"))
    T("036 graphics primitives", t036)
    def t037():
        c, _, e = tr(HDR + 'GLCDLOCATE 1,2\nGLCDPRINT "A"\n')
        assert not e and "GLCD_Locate" in c and "GLCD_Print" in c
    T("037 GLCD text", t037)
    def t038():
        c, _, e = tr(HDR + "DIM r AS WORD\nr = ReadAd12(ADC1_IN0)\n")
        assert not e and "ReadAd12_Raw(1,0)" in c
    T("038 ReadAd12 raw", t038)
    def t039():
        c, _, e = tr(HDR + "DIM t AS FLOAT\nt = ReadAd12(ADC1_IN0,0.0,100.0)\n")
        assert not e and "ReadAd12_Scaled(1,0,0.0f,100.0f)" in c
        assert "0.0ff" not in c and "100.0ff" not in c
    T("039 ReadAd12 float suffix exactly once", t039)
    def t040():
        c, _, e = tr(HDR + "DIM t AS WORD\nt = ReadAd12(ADC1_IN0,-30,120)\n")
        assert not e
        assert "(float)((-30))" in c
        assert "(float)(120)" in c
        assert "-30f" not in c
    T("040 ReadAd12 int bounds cast", t040)
    def t041():
        _, _, e = tr(HDR + "DIM x AS WORD\nx = ReadAd12(ADC_CH0)\n")
        assert len(e) == 1 and "ADC1_IN" in e[0]
    T("041 bad ADC channel", t041)
    def t042():
        c, _, e = tr(HDR + "DIM x AS WORD\nx = ReadAd12(ADC1_IN0)\n")
        assert not e and "+0x0C)=0x07FFFFFFUL" in c and "+0x10)=0x07FFFFFFUL" in c
    T("042 F4 ADC SMPR offsets", t042)
    def t043():
        c, _, e = tr(HDR + "DIM x AS WORD\nx = ReadAd12(ADC1_IN0)\n")
        assert not e and "(1UL<<30)" in c
    T("043 F4 ADC SWSTART", t043)
    def t044():
        c, _, e = tr(HDR_103 + "DIM x AS WORD\nx = ReadAd12(ADC1_IN0)\n")
        assert not e and "while (*(volatile uint32_t*)(ADC1_BASE+0x08) & (1UL<<3));" not in c
    T("044 F103 no RSTCAL poll", t044)
    def t045():
        src = HDR + ("DIM kp AS FLOAT\nDIM ki AS FLOAT\nDIM kd AS FLOAT\nDIM sp AS FLOAT\nDIM pv AS FLOAT\n"
                     "kp = 2.0\npv = ReadAd12(ADC1_IN0,0.0,100.0)\n"
                     "PIDSETUP kp,ki,kd,sp,pv\nPIDCOMPUTE\n")
        c, _, e = tr(src)
        assert not e and "pid_pv=(float)(pv);" in c and "PID_Compute();" in c
    T("045 PID five arg", t045)
    def t046():
        c, _, e = tr(HDR + "DIM pv AS FLOAT\nPIDPV pv\n")
        assert not e and "pid_pv=(float)(pv);" in c
    T("046 PIDPV", t046)
    def t047():
        c, _, e = tr(HDR + "DIM y AS FLOAT\ny = PIDOUTPUT\n")
        assert not e and "y = pid_out;" in c
    T("047 PIDOUTPUT", t047)
    def t048():
        c, _, e = tr(HDR + "UARTINIT USART1, 115200\n")
        assert not e and "GPIO_AF_F4(GPIO_BASE_A,9,0,0,7)" in c and "GPIO_AF_F4(GPIO_BASE_A,10,0,1,7)" in c
    T("048 UART1 AF pins", t048)
    def t049():
        c, _, e = tr(HDR_RE + "UARTINIT USART6, 9600\n")
        assert not e and "USART6_Init" in c
    T("049 USART6 on RE", t049)
    def t050():
        _, _, e = tr(HDR + "UARTINIT USART6, 9600\n")
        assert len(e) == 1 and "not available" in e[0]
    T("050 USART6 rejected on CE", t050)
    def t051():
        c, _, e = tr(HDR + "SPIINIT SPI1, 0, 1\n")
        assert not e and "GPIO_AF_F4(GPIO_BASE_A,5,0,0,5)" in c
    T("051 SPI1 AF", t051)
    def t052():
        c, _, e = tr(HDR_RE + "SPIINIT SPI3, 0, 1\n")
        assert not e and "SPI3_Init" in c
    T("052 SPI3 on RE", t052)
    def t053():
        _, _, e = tr(HDR + "SPIINIT SPI3, 0, 1\n")
        assert len(e) == 1 and "not available" in e[0]
    T("053 SPI3 rejected on CE", t053)
    def t054():
        c, _, e = tr(HDR + "I2CINIT I2C1, 100\n")
        assert not e and "GPIO_AF_F4(GPIO_BASE_B,6,1,0,4)" in c
    T("054 I2C1 open drain", t054)
    def t055():
        c, _, e = tr(HDR_RE + "I2CINIT I2C3, 400\n")
        assert not e and "I2C3_Init" in c
    T("055 I2C3 on RE", t055)
    def t056():
        _, _, e = tr(HDR + "I2CINIT I2C3, 100\n")
        assert len(e) == 1 and "not available" in e[0]
    T("056 I2C3 rejected on CE", t056)
    def t057():
        c, _, e = tr(HDR + "SPISEND 1,0x20,0x55\n")
        assert not e and "SPI_Transfer(1,32,85)" in c
    T("057 SPISEND", t057)
    def t058():
        c, _, e = tr(HDR + "DIM d AS BYTE\nI2CRECV 0x50,0x00,d\n")
        assert not e and "d = I2C_Read(80,0)" in c
    T("058 I2CRECV", t058)
    def t059():
        c, _, e = tr(HDR + "MODBUSRTUSEND 1,100,500\n")
        assert not e and "0xA001" in c and "MB_Write" in c
    T("059 Modbus master write", t059)
    def t060():
        c, _, e = tr(HDR + "MODBUSRTUSLAVE 7\n")
        assert not e and "MB_SlavePoll" in c
    T("060 Modbus slave poll loop", t060)
    def t061():
        c, _, e = tr(HDR + "PWMINIT TIM2, 1, 1000\n")
        assert not e and "GPIO_AF_F4(GPIO_BASE_A,0,0,0,1)" in c
    T("061 PWM AF", t061)
    def t062():
        c, _, e = tr(HDR + "PWMINIT TIM1, 1, 1000\n")
        assert not e and "+0x44) |= (1UL<<15)" in c
    T("062 TIM1 BDTR MOE", t062)
    def t063():
        c, _, e = tr(HDR_103 + "PWMINIT TIM1, 1, 1000\n")
        assert not e and "GPIO_AF_F1(GPIO_BASE_A,8,0xB)" in c
    T("063 F103 TIM1 pin", t063)
    def t064():
        c, _, e = tr(HDR + "SERVO PA8, 90\n")
        assert not e and "SV_PA8_CCR" in c and 'Servo_Init("PA8")' in c
    T("064 SERVO timer PWM", t064)
    def t065():
        c, _, e = tr(HDR + "SERVO PA8, 90\n")
        assert "for (uint8_t f=0; f<20; f++)" not in c
    T("065 SERVO non-blocking", t065)
    def t066():
        _, _, e = tr(HDR + "SERVO PB12, 90\n")
        assert len(e) == 1 and "timer-capable" in e[0]
    T("066 SERVO invalid pin", t066)
    def t067():
        c, _, e = tr(HDR + "#DEFINE SERVO_MIN_US 1000\n#DEFINE SERVO_MAX_US 2000\nSERVO PA8, 0\n")
        assert not e
        assert "#define SERVO_MIN_US (1000)" in c
        assert "#define SERVO_MAX_US (2000)" in c
        assert "uint32_t us = 1000UL + ((uint32_t)angle*1000UL)/180UL;" in c
    T("067 servo range defines respected", t067)
    def t068():
        c, _, e = tr(HDR + "PULSOUT PA1, 1500\n")
        assert not e and 'PulsOut("PA1"' in c
        assert "SV_PA1_CCR" not in c and 'Servo_Init("PA1")' not in c
    T("068 PULSOUT plain GPIO", t068)
    def t069():
        _, _, e = tr(HDR + "SERVO PA8, 90\nPULSOUT PA8, 100\n")
        assert len(e) == 1 and "already a SERVO" in e[0]
    T("069 SERVO PULSOUT conflict", t069)
    def t070():
        _, _, e = tr(HDR + "PULSOUT PA8, 100\nSERVO PA8, 90\n")
        assert len(e) == 1 and "already a PULSOUT" in e[0]
    T("070 PULSOUT SERVO conflict", t070)
    def t071():
        c, _, e = tr(HDR + "ENABLE INTERRUPTS\nDISABLE INTERRUPTS\n")
        assert not e and "cpsie i" in c and "cpsid i" in c
    T("071 global IRQ enable disable", t071)
    def t072():
        c, _, e = tr(HDR + "SUB h\nEND SUB\nON INTERRUPT PB5 CALL h PRIORITY 5\nENABLE INTERRUPTS\n")
        assert not e and "IRQ_Reg_PB5(5)" in c and "EXTI9_5_IRQHandler" in c
    T("072 EXTI PB5 priority", t072)
    def t073():
        c, _, e = tr(HDR + "SUB h\nEND SUB\nON INTERRUPT PC13 CALL h\nENABLE INTERRUPTS\n")
        assert not e and "EXTI15_10_IRQHandler" in c
    T("073 EXTI PC13", t073)
    def t074():
        assert irq_number("ADC1", MCUS["STM32F411CE"]) == 18
    T("074 ADC1 IRQ 18", t074)
    def t075():
        assert irq_number("TIM1", MCUS["STM32F411CE"]) == 25
    T("075 TIM1 IRQ 25", t075)
    def t076():
        assert irq_number("I2C1", MCUS["STM32F411CE"]) == 31
    T("076 I2C1 IRQ 31", t076)
    def t077():
        assert irq_number("USART1", MCUS["STM32F411CE"]) == 37
    T("077 USART1 IRQ 37", t077)
    def t078():
        assert irq_number("TIM5", MCUS["STM32F411CE"]) == 50
    T("078 TIM5 IRQ 50", t078)
    def t079():
        _, _, e = tr(HDR + "SUB h\nEND SUB\nON INTERRUPT BAD CALL h\n")
        assert len(e) == 1
    T("079 invalid IRQ source", t079)
    def t080():
        c, _, e = tr(HDR + "SUB h\nEND SUB\nON INTERRUPT PB5 CALL h\nENABLE INTERRUPTS\n")
        assert not e and 'alias("Default_Handler")' not in c
    T("080 no alias collision", t080)
    def t081():
        c, _, e = tr(HDR + S4 + "STEPCW 200, 5\nSTEPCCW 330, 5\nSTEPHOLD\n")
        assert not e
        assert "Stepper_CW((uint16_t)(200),(uint8_t)(5));" in c
        assert "Stepper_CCW((uint16_t)(330),(uint8_t)(5));" in c
        assert "Stepper_Hold();" in c
    T("081 stepper motion syntax", t081)
    def t082():
        c, _, e = tr(HDR + MICRO + S4 + "STEPCW 200, 5\n")
        assert not e and "seq_micro[64][4]" in c
    T("082 MICRO sine table", t082)
    def t083():
        c, _, e = tr(HDR + S4 + "STEPMODE HALF\nSTEPCW 100, 5\n")
        assert not e and "seq_half[8][4]" in c
    T("083 HALF table", t083)
    def t084():
        c, _, e = tr(HDR + S4 + "STEPCW 10, 5\n")
        assert not e
        for n in (0, 2, 4, 6):
            assert f"r|=(1UL<<{n})" in c
    T("084 stepper pins auto out", t084)
    def t085():
        src = HDR + MICRO + "#DEFINE STEPPER_MICROSTEPS 32\n#DEFINE STEPPER_DRIVER DRV8825\n" + SD + \
              "#DEFINE STEPPER_MS1 PA4\n#DEFINE STEPPER_MS2 PA5\n#DEFINE STEPPER_MS3 PA6\nSTEPCW 200,5\n"
        c, _, e = tr(src)
        assert not e and "step_ms_init" in c and "32UL" in c
    T("085 driver microstepping", t085)
    def t086():
        _, _, e = tr(HDR + "#DEFINE STEPPER_MICROSTEPS 16\n" + SD + "STEPCW 10,5\n")
        assert len(e) == 1 and "STEPPER_MODE MICRO" in e[0]
    T("086 microsteps gated", t086)
    def t087():
        _, _, e = tr(HDR + S4 + "STEPMODE MICRO\n")
        assert len(e) == 1 and "STEPPER_MODE MICRO" in e[0]
    T("087 STEPMODE MICRO gated", t087)
    def t088():
        _, _, e = tr(HDR + "#DEFINE STEPPER_MODE FULL\n" + S4 + "STEPMODE MICRO\n")
        assert len(e) == 1 and "contradicts" in e[0]
    T("088 STEPMODE contradiction", t088)
    def t089():
        c, _, e = tr(HDR + KP + "DIM k AS BYTE\nk = KEYPADREAD()\n")
        assert not e and "Keypad_Read()" in c
        assert "keypad_read()" not in c
        for n in (8, 10, 12, 14):
            assert f"q|=(1UL<<{n})" in c
    T("089 keypad rows out cols in pull-up", t089)
    def t090():
        c, _, e = tr(HDR + "DIM v AS BYTE\nEPWrite 10, 0x55\nEPRead 10, v\nEPFLUSH\n")
        assert not e
        assert "EPWrite((uint32_t)(10),(uint8_t)(85));" in c
        assert "v = EPRead((uint32_t)(10));" in c
        # V7: tokens built at runtime so this file does not contain them
        assert LEGACY_W not in c and LEGACY_R not in c
    T("090 EPWrite EPRead EPFlush names", t090)
    def t091():
        c, _, e = tr(HDR + "WATCHDOG_ENABLE 2000\nWATCHDOG_FEED\n")
        assert not e and "0xCCCC" in c and "0xAAAA" in c
    T("091 watchdog", t091)
    def t092():
        c, _, e = tr(HDR + "DIM h AS BYTE\nDIM m AS BYTE\nDIM s AS BYTE\nRTC_SET_TIME 12,30,0\nRTC_GET_TIME h,m,s\n")
        assert not e and "RTC_SetTime" in c and "RTC_GetTime" in c
    T("092 RTC", t092)
    def t093():
        c, _, e = tr(HDR + "LEDMATRIX 0,0,1\nSEVENSEG 0,9\nSCOPE 1,2.5\nLOGIC 0,1\n")
        assert not e and "LEDMatrix_Set" in c and "SevenSeg_Set" in c
    T("093 instrumentation commands", t093)
    def t094():
        c, _, e = tr(HDR + "DIM x AS FLOAT\nx = PI * 2.0\n")
        assert not e and "#define PI" in c
    T("094 physical constants", t094)
    def t095():
        c, _, e = tr(HDR + "HIGH PA0\n")
        assert not e
        assert "static uint8_t clk_done = 0;" in c
        assert "if (clk_done) return;" in c
    T("095 clock guard present", t095)
    def t096():
        c, _, e = tr(HDR + "HIGH PA0\n")
        assert not e
        assert "*(volatile uint32_t*)RCC_BASE |= 1U;" in c
        assert "while ((*(volatile uint32_t*)RCC_CFGR & 0xCU) != 0U);" in c
        assert "*(volatile uint32_t*)RCC_BASE &= ~(1U<<24);" in c
    T("096 HSI first before PLL", t096)
    def t097():
        c, _, e = tr(HDR + "DIM v AS BYTE\nEPWrite 0, 1\nEPFLUSH\n")
        assert not e and "EP_BASE (0x08060000UL)" in c
        assert "(7UL<<3) | (1UL<<8) | (1UL<<1)" in c
    T("097 F4 EP sector 7 PSIZE x16", t097)
    def t098():
        c, _, e = tr(HDR + "DIM v AS BYTE\nEPWrite 0, 1\nEPFLUSH\n")
        assert not e
        assert "c &= ~((3UL<<8) | (1UL<<1) | (1UL<<2));" in c
        assert "c |= (1UL<<8) | 1UL;" in c
    T("098 EP prog clears SER MER", t098)
    def t099():
        c, _, e = tr(HDR + "WAIT 500 MS\n")
        assert not e
        body = c.split("void delay_us(uint32_t us) {", 1)[1].split("}", 1)[0]
        assert "0xE0001004" in body
        assert "0xE000E018" not in body
    T("099 DWT delay body on F4", t099)
    def t100():
        c, _, e = tr(HDR_103 + "HIGH PC13\n")
        assert not e and "(1U<<16)" in c and "(0x7U<<18)" in c
    T("100 F103 PLL SRC HSE x9", t100)
    def t101():
        c, _, e = tr(HDR + "HIGH PC13\n")
        assert not e and "(&_estack)" in c
    T("101 vector SP estack", t101)
    def t102():
        c, _, e = tr(HDR + "#DEFINE STEPPER_MODE MICRO\n")
        assert not e and "#define STEPPER_MODE (MICRO)" not in c
        assert "/* #DEFINE STEPPER_MODE MICRO — symbolic, compile-time */" in c
    T("102 symbolic define safe", t102)
    def t103():
        if not HAS_GCC:
            return
        out = simrun(HDR + LCD + 'PRINT "Hi"\n')
        assert "LCD:LINE:0:Hi" in out
    T("103 LCD sim run", t103)
    def t104():
        if not HAS_GCC:
            return
        out = simrun(HDR + "DIM v AS BYTE\nEPWrite 5,42\nEPRead 5,v\nEPFLUSH\n")
        assert "EP:W:5:42" in out
    T("104 EP sim run", t104)
    def t105():
        if not HAS_GCC:
            return
        out = simrun(HDR + MICRO + S4 + "STEPCW 200,5\n")
        assert "STEPPER:CW:200:5" in out
    T("105 stepper sim run", t105)
    def t106():
        if not HAS_GCC:
            return
        out = simrun(HDR + "SERVO PA8, 90\n")
        assert "SERVO:PA8:90" in out
    T("106 servo sim run", t106)
    def t107():
        if not HAS_GCC:
            return
        out = simrun(HDR + "LEDMATRIX 1,2,1\nSEVENSEG 0,9\n")
        assert "LEDMATRIX:1:2:1" in out and "SEVENSEG:0:9" in out
    T("107 instrumentation sim run", t107)
    def t108():
        if not HAS_ARM:
            return
        armbuild(HDR + "SUB h\nEND SUB\nON INTERRUPT PB5 CALL h PRIORITY 5\nENABLE INTERRUPTS\n")
    T("108 interrupt program ARM build", t108)
    def t109():
        if not HAS_ARM:
            return
        armbuild(HDR + MICRO + S4 + "STEPCW 200,5\nSTEPHOLD\n")
    T("109 micro stepper ARM build", t109)
    def t110():
        if not HAS_ARM:
            return
        armbuild(HDR + LCD + 'PRINT "OK"\n' + KS2 + "GLCDCLS\n")
    T("110 LCD GLCD ARM build (non-overlapping pins)", t110)
    def t111():
        c, _, e = tr(HDR + "#DEFINE BTN PB13\nSUB h\nEND SUB\nON INTERRUPT BTN CALL h\nENABLE INTERRUPTS\n")
        assert not e and "EXTI15_10_IRQHandler" in c
    T("111 ON INTERRUPT resolves #DEFINE alias", t111)
    def t112():
        c, _, e = tr(HDR + MICRO + S4 + "STEPCW 200,5\n")
        assert not e and "static uint8_t step_mode=2;" in c
    T("112 STEPPER_MODE MICRO sets runtime mode", t112)
    def t113():
        c, _, e = tr(HDR_103 + "HIGH PC13\n")
        assert not e and "clk_error" in c
        assert "while (!(*(volatile uint32_t*)RCC_BASE & (1U<<17)));" not in c
    T("113 F103 HSE wait is bounded", t113)
    def t114():
        c, _, e = tr(HDR + "PIDMAN\nPIDMANOUT 50\nPIDAUTO\n")
        assert not e and "PID_SetMode(0)" in c and "PID_ManOut((float)(50))" in c and "PID_SetMode(1)" in c
    T("114 PIDAUTO/PIDMAN/PIDMANOUT", t114)
    def t115():
        c, _, e = tr(HDR + "PIDMAN\nPIDCOMPUTE\n")
        assert not e and "pid_mode == 0" in c and "(pid_out - pid_kp*e)/pid_ki" in c
    T("115 PID manual tracking / bumpless", t115)
    def t116():
        c, _, e = tr(HDR + "PIDAUTO\n")
        assert not e and "static uint8_t pid_mode=1;" in c
    T("116 PID defaults to AUTO", t116)
    def t117():
        src = HDR + ("#DEFINE MODBUS_DE PA4\n#DEFINE MODBUS_RE PA5\n"
                     "UARTINIT USART1,19200\nMODBUSRTUSEND 1,0,123\n")
        c, _, e = tr(src)
        assert not e
        assert "#define MB_DE_PORT GPIO_BASE_A" in c and "#define MB_DE_PIN 4" in c
        assert "#define MB_RE_PORT GPIO_BASE_A" in c and "#define MB_RE_PIN 5" in c
        assert "while (!(MB_SR & MB_TC))" in c
        assert "mb_rx_mute();" in c and "mb_de_high();" in c
        assert "mb_de_low();" in c and "mb_rx_enable();" in c
    T("117 Modbus DE/RE pins and TC release", t117)
    def t118():
        src = HDR + "UARTINIT USART1,9600\nMODBUSRTUSLAVE 7\n"
        c, _, e = tr(src)
        assert not e
        assert "38500000UL/baud" in c
        assert "16500000UL/baud" in c
        assert "1750UL" in c and "750UL" in c
        assert "delay_ms(4)" not in c
        assert "mb_baud = baud;" in c
        assert "static uint32_t mb_baud=9600UL;" in c
    T("118 Modbus t3.5/t1.5 from live baud", t118)
    def t119():
        src = HDR + "SUB cb\nEND SUB\nMODBUSRTUSLAVE 7\nMODBUSRTUONREQUEST 3,cb\n"
        c, _, e = tr(src)
        assert not e
        assert "if (fc==0x03 || fc==0x04)" in c
        assert "if (fc==0x06)" in c
        assert "if (fc==0x10)" in c
        for code in (1, 2, 3):
            assert f"mb_exception(f,{code})" in c
        assert "if (crc!=rc) return;" in c
        assert "if ((mb_micros()-last)<t35) return;" in c
        assert "(now-last)>t15" in c
    T("119 Modbus slave framing FC16 exceptions", t119)
    def t120():
        src = HDR + ("#DEFINE MODBUS_TIMEOUT_MS 250\n#DEFINE MODBUS_RETRIES 2\n"
                     "UARTINIT USART1,115200\nDIM v AS WORD\nMODBUSRTURECV 1,0,v,4\n")
        c, _, e = tr(src)
        assert not e
        assert "static uint32_t mb_timeout_ms=250UL;" in c
        assert "static uint8_t mb_retries=2;" in c
        assert "v = MB_Read(1,0,(uint16_t)(4));" in c
        assert "uint16_t tries=(uint16_t)mb_retries+1;" in c
        assert "#define MB_SR (*(volatile uint32_t*)(USART1_BASE+0x00))" in c
        assert "#define MB_DR (*(volatile uint32_t*)(USART1_BASE+0x04))" in c
        assert "mb_master_cache[i]" in c
    T("120 Modbus master quantity retries timeout", t120)
    def t121():
        _, _, e = tr(HDR + "#DEFINE MODBUS_DE PA9\nMODBUSRTUSEND 1,0,1\n")
        assert len(e) == 1 and "USART1 TX/RX" in e[0]
        c, _, e2 = tr(HDR + "#DEFINE MODBUS_DE PA4\n#DEFINE MODBUS_RE PA4\nMODBUSRTUSEND 1,0,1\n")
        assert not e2
        assert "#define MB_DE_PIN 4" in c and "#define MB_RE_PIN 4" in c
        _, _, e3 = tr(HDR + "#DEFINE MODBUS_DE PA4\nDIR PA4 IN\nMODBUSRTUSEND 1,0,1\n")
        assert e3 and any("pin conflict on PA4" in x for x in e3)
    T("121 DE/RE validation and tied wiring", t121)
    def t122():
        if not HAS_GCC:
            return
        out = simrun(HDR + "MODBUSRTUSEND 1,3,777\nDIM v AS WORD\nMODBUSRTURECV 1,3,v,2\n")
        assert "MODBUS:WRITE:1:3:777" in out
        assert "MODBUS:READ:1:3:2" in out
    T("122 Modbus simulation stubs run", t122)
    def t123():
        c, _, e = tr(HDR + "HIGH PC13\nWAIT 10 MS\n", True)
        assert not e
        assert "SysTick_Handler" not in c
        assert "SystemClock_Config" not in c
        assert "Reset_Handler" not in c
        assert "vectors[" not in c
        if HAS_GCC:
            out = simrun(HDR + "TOGGLE PC13\nWAIT 10 MS\n")
            assert "GPIO:PC13:T" in out
    T("123 D1 simulation emits no ARM vectors and compiles", t123)
    def t124():
        c, _, e = tr(HDR + 'DIM s AS STRING\ns = "hello"\nSERPRINT s\n')
        assert not e
        assert 'strncpy(s, "hello", 63);' in c
        assert 's = "hello";' not in c
        if HAS_ARM:
            armbuild(HDR + 'DIM s AS STRING\ns = "hello"\nSERPRINT s\n')
    T("124 D2 STRING assignment compiles", t124)
    def t125():
        c, _, e = tr(HDR + "CONST K = 5\nCONST R = 1.5\nDIM x AS WORD\nx = K\n")
        assert not e
        assert "static const int32_t k = 5;" in c
        assert "static const float r = 1.5f;" in c
        _, _, e2 = tr(HDR + "CONST K = 5\nCONST K = 6\n")
        assert len(e2) == 1 and "double declaration of CONST" in e2[0]
        _, _, e3 = tr(HDR + "CONST K = 5\nK = 9\n")
        assert len(e3) == 1 and "cannot assign to CONST" in e3[0]
        if HAS_ARM:
            armbuild(HDR + "CONST K = 5\nDIM x AS WORD\nx = K\n")
    T("125 D3 CONST defined, duplicates and writes rejected", t125)
    def t126():
        for hdr in (HDR, HDR_103, HDR_401):
            c, _, e = tr(hdr + "UARTINIT USART1,9600\n")
            assert not e
            body = c.split("void UART1_SendByte(uint8_t b) {", 1)[1].split("}", 1)[0]
            assert "USART1_BASE+0x00" in body
            assert "USART1_BASE+0x04" in body
            assert "USART1_BASE+0x10" not in body
            assert "USART1_BASE+0x1C" not in body
    T("126 D4 USART SR/DR offsets correct on every target", t126)
    def t127():
        c, _, e = tr(HDR_103 + "WATCHDOG_ENABLE 2000\n")
        assert not e
        assert "uint32_t r = (ms*1000UL)/1600UL;" in c
        assert "LSI 40000 Hz nominal" in c
        assert "uint32_t r = ms;" not in c
    T("127 D6 watchdog reload F103 1600us tick", t127)
    def t128():
        c, _, e = tr(HDR + "WATCHDOG_ENABLE 2000\n")
        assert not e
        assert "uint32_t r = (ms*1000UL)/2000UL;" in c
        assert "LSI 32000 Hz nominal" in c
        assert "if (r < 1) r = 1;" in c
        assert "if (r > 0xFFF) r = 0xFFF;" in c
    T("128 D6 watchdog reload F4 2000us tick", t128)
    def t129():
        _, _, e = tr(HDR + LCD + KS + "GLCDCLS\n")
        assert e and any("pin conflict on PA0" in x for x in e)
        _, _, e2 = tr(HDR + LCD + KS2 + "GLCDCLS\n")
        assert not e2
        _, _, e3 = tr(HDR + "DIM x AS WORD\nx = ReadAd12(ADC1_IN0)\n" + LCD + 'PRINT "A"\n')
        assert e3 and any("ADC1_IN0" in x and "pin conflict" in x for x in e3)
    T("129 D7 cross-role pin conflicts detected", t129)
    def t130():
        c, _, e = tr(HDR + "DIM i AS LONG\nFOR i = 10 TO 1 STEP -1\nNEXT\n")
        assert not e
        assert "int64_t __for_end = (int64_t)(1);" in c
        assert "int64_t __for_step = (int64_t)((-1));" in c
        assert "while (__for_step != 0)" in c
        assert "if (__for_next < __for_end) break;" in c
        c3, _, e3 = tr(HDR + "DIM i AS LONG\nFOR i = 0 TO 9 STEP 0\nNEXT\n")
        assert not e3 and "STEP 0 never terminates" in c3
    T("130 D8/E1 descending FOR guarded, STEP 0 neutralised", t130)
    def t131():
        src = HDR + "DIM pv AS FLOAT\nPIDSETUP 2.0,0.1,0.05,50.0,pv\nPIDMAN\nPIDMANOUT 25\nPIDCOMPUTE\n"
        c, _, e = tr(src, True)
        assert not e
        assert "static uint8_t pid_mode=1;" in c
        assert "void PID_Compute(void) {" in c
        assert "PID_ManOut" in c
        if HAS_GCC:
            out = simrun(src)
            assert "SIM:INIT" in out and "SIM:SHUTDOWN" in out
    T("131 D9 PID state and runtime present under simulation", t131)
    def t132():
        c, _, e = tr(HDR + "DIM x AS WORD\nx = ReadAd12(ADC1_IN7)\n")
        assert not e
        assert "static void adc_pin(uint8_t ch)" in c
        assert "case 7:" in c
        assert "r |= (3UL<<14);" in c
        assert "for (int p=0;p<8;p++)" not in c
        c2, _, e2 = tr(HDR + "DIM x AS WORD\nx = ReadAd12(ADC1_IN12)\n")
        assert not e2 and "GPIO_BASE_C" in c2 and "case 12:" in c2
        c3, _, e3 = tr(HDR_103 + "DIM x AS WORD\nx = ReadAd12(ADC1_IN9)\n")
        assert not e3 and "GPIO_AF_F1(GPIO_BASE_B,1,0x0)" in c3
    T("132 D10 ADC configures only the requested channel pin", t132)
    def t133():
        if not HAS_GCC:
            return
        out = simrun(HDR + "DIM i AS WORD\nDIM c AS WORD\nc = 0\n"
                           "FOR i = 5 TO 0 STEP -1\nc = c + 1\nNEXT\nSERPRINT c\n")
        assert "UART:INT:6" in out
    T("133 A1 descending FOR to 0 terminates", t133)
    def t134():
        _, _, e = tr(HDR + "DIM x AS WORD\nx = ReadAd12(ADC1_IN99)\n")
        assert len(e) == 1 and "out of range" in e[0]
        _, _, e2 = tr(HDR + "DIM x AS WORD\nx = ReadAd12(ADC2_IN0)\n")
        assert len(e2) == 1 and "Only ADC1" in e2[0]
        _, _, e3 = tr(HDR + "DIM x AS WORD\nx = ReadAd12(ADC1_IN16)\n")
        assert len(e3) == 1 and "out of range" in e3[0]
    T("134 A3 ADC channel and instance validated", t134)
    def t135():
        c, _, e = tr(HDR + "DIM lo AS FLOAT\nDIM hi AS FLOAT\nDIM x AS WORD\n"
                           "lo = 0.0\nhi = 100.0\nx = ReadAd12(ADC1_IN0, lo, hi)\n")
        assert not e
        assert "(float)(lo)" in c and "(float)(hi)" in c
        assert "lof" not in c and "hif" not in c
    T("135 A7 variable ADC bounds use float cast", t135)
    def t136():
        _, _, e = tr(HDR + "MODBUSRTUSEND 1, 0\n")
        assert len(e) == 1 and "expects 3" in e[0]
        _, _, e2 = tr(HDR + "UARTSEND\n")
        assert len(e2) == 1 and "expects 1" in e2[0]
        _, _, e3 = tr(HDR + "I2CSEND 0x50, 0\n")
        assert len(e3) == 1 and "expects 3" in e3[0]
        c, _, e4 = tr(HDR + "DIM v AS WORD\nMODBUSRTURECV 1, 0, v, 4\n")
        assert not e4
    T("136 A8 proto arity enforced", t136)
    def t137():
        _, _, e = tr("#CHIP STM32F411CE, 0\nHIGH PA0\n")
        assert len(e) == 1 and "supports 1..100" in e[0]
        _, _, e2 = tr("#CHIP STM32F411CE, 200\nHIGH PA0\n")
        assert len(e2) == 1 and "supports 1..100" in e2[0]
        _, _, e3 = tr("#CHIP STM32F103C8, 80\nHIGH PA0\n")
        assert len(e3) == 1 and "supports 1..72" in e3[0]
        c, _, e4 = tr("#CHIP STM32F411CE, 100\nHIGH PA0\n")
        assert not e4
    T("137 A9 #CHIP MHz ceiling validated", t137)
    def t138():
        _, _, e = tr(HDR + "CONST K = 5\nDIM K AS WORD\n")
        assert len(e) == 1 and "already a CONST" in e[0]
        _, _, e2 = tr(HDR + "DIM K AS WORD\nCONST K = 5\n")
        assert len(e2) == 1 and "cannot be a CONST" in e2[0]
    T("138 A10 CONST/DIM collision rejected", t138)
    def t139():
        c, _, e = tr(HDR + "SPIINIT SPI1, 0, 1\nSPISEND 1, 0x20, 0x55\n")
        assert not e
        assert "(void)spi_xfer(base, reg);" in c
        assert "return spi_xfer(base, data);" in c
        assert "(void)reg;" not in c
    T("139 A4 SPI register byte transmitted", t139)
    def t140():
        c, _, e = tr(HDR_RE + "I2CINIT I2C2, 100\nI2CSEND 0x50, 0, 1\n")
        assert not e
        assert "static uint32_t i2c_active_base = 0;" in c
        assert "i2c_active_base = I2C2_BASE;" in c
        assert "uint32_t base = i2c_active_base ? i2c_active_base : I2C1_BASE;" in c
    T("140 A5 I2C active instance tracked", t140)
    def t141():
        c, _, e = tr(HDR + "RTC_SET_TIME 12,0,0\n")
        assert not e
        assert "#define RCC_BDCR (0x40023870UL)" in c
        assert "(*(volatile uint32_t*)RCC_BDCR & ~(3UL<<8)) | (2UL<<8)" in c
        assert "*(volatile uint32_t*)RCC_BDCR |= (1UL<<15);" in c
        assert "(124UL<<16)|255UL" in c
        c2, _, e2 = tr(HDR_103 + "RTC_SET_TIME 12,0,0\n")
        assert not e2 and "RCC_BDCR" not in c2
    T("141 A11 F4 RTC uses RCC_BDCR", t141)
    def t142():
        c, _, e = tr(HDR + ST_SER + "GLCDCLS\n")
        assert not e
        assert "row+32" in c
        assert "row+8" not in c
        c2, _, e2 = tr(HDR + ST_PAR + "GLCDCLS\n")
        assert not e2 and "row+32" in c2
    T("142 A12 ST7920 flush addresses all 64 rows", t142)
    def t143():
        c, _, e = tr(HDR + "PWMINIT TIM2, 1, 1000\nPWMSET TIM2, 1, 500\n")
        assert not e
        assert "static uint32_t pwm_tclk(const char* t)" in c
        assert "return (SYSCLK_HZ/2);" in c
        assert "*(volatile uint32_t*)(base+0x28) = 999;" in c
        assert "if (duty > 1000) duty = 1000;" in c
        c2, _, e2 = tr(HDR_103 + "PWMINIT TIM3, 2, 1000\n")
        assert not e2 and "return 72000000UL;" in c2
    T("143 A13 PWM correct frequency and per-mille duty", t143)
    def t144():
        _, _, e = tr(HDR + LCD + "HIGH PA0\nPRINT \"x\"\n")
        assert e and any("pin conflict on PA0" in x for x in e)
        _, _, e2 = tr(HDR + "#DEFINE LED PC13\nHIGH LED\n")
        assert not e2
        _, _, e3 = tr(HDR + KP + "HIGH PB4\nDIM k AS BYTE\nk = KEYPADREAD()\n")
        assert e3 and any("pin conflict on PB4" in x for x in e3)
    T("144 A14 explicit GPIO claims detected", t144)
    def t145():
        c, _, e = tr(HDR + "MODBUSRTUSLAVE 7\n")
        assert not e
        assert "if (mb_id==0)" in c
    T("145 A6 Modbus exception 04 is defensive only", t145)
    def t146():
        src = (HDR + LCD + ST_SER
               + "#DEFINE MODBUS_DE PA6\n#DEFINE MODBUS_RE PA6\n"
               + "UARTINIT USART1,19200\n"
               + "MODBUSRTUSEND 1,0,500\n"
               + "DIM pv AS FLOAT\n"
               + "PIDSETUP 2.0,0.1,0.05,50.0,pv\n"
               + "PIDMAN\nPIDMANOUT 25\nPIDCOMPUTE\n"
               + "SERVO PA8,90\n")
        c, _, e = tr(src)
        assert not e, e
        if HAS_GCC:
            out = simrun(src)
            assert "SIM:INIT" in out and "SIM:SHUTDOWN" in out
            assert "MODBUS:WRITE:1:0:500" in out
            assert "SERVO:PA8:90" in out
    T("146 integration: mixed program translates and simulates", t146)
    def t147():
        c, _, e = tr(HDR + "DIM t AS FLOAT\nFOR t = 0.0 TO 1.0 STEP 0.5\nNEXT\n")
        assert not e
        assert "float __for_end" in c
        assert "float __for_step" in c
        assert "int64_t __for_end" not in c
        c2, _, e2 = tr(HDR + "DIM i AS WORD\nFOR i = 0 TO 5\nNEXT\n")
        assert not e2 and "int64_t __for_end" in c2
        _, _, e3 = tr(HDR + "DIM i AS WORD\nFOR i = 0 TO 1.5 STEP 0.5\nNEXT\n")
        assert len(e3) == 1 and "FLOAT" in e3[0]
        if HAS_GCC:
            out = simrun(HDR + "DIM t AS FLOAT\nDIM c AS WORD\nc = 0\n"
                               "FOR t = 0.0 TO 1.0 STEP 0.5\nc = c + 1\nNEXT\nSERPRINT c\n")
            assert "UART:INT:3" in out
    T("147 E1 float FOR loops are not truncated", t147)
    def t148():
        _, _, e = tr(HDR + "DIM __x AS WORD\n")
        assert len(e) == 1 and "reserved" in e[0]
        _, _, e2 = tr(HDR + "DIM x AS WORD\nFOR __i = 0 TO 5\nNEXT\n")
        assert e2 and any("reserved" in x for x in e2)
        _, _, e3 = tr(HDR + "CONST __K = 5\n")
        assert len(e3) == 1 and "reserved" in e3[0]
        _, _, e4 = tr(HDR + "#DEFINE __FOO PA0\n")
        assert len(e4) == 1 and "reserved" in e4[0]
        c, _, e5 = tr(HDR + "DIM _x AS WORD\n_x = 1\n")
        assert not e5
    T("148 E2 __ prefix reserved, single underscore allowed", t148)
    def t149():
        import inspect
        c, _, e = tr(HDR + "DIM s AS STRING\nDIM f AS FLOAT\nf = 1.5\ns = f\n")
        assert not e
        assert 'snprintf(s, 64, "%f"' in c
        src = inspect.getsource(build)
        assert "_printf_float" in src
    T("149 E3 snprintf %f emitted and linked", t149)
    def t150():
        _, _, e = tr("#CHIP STM32F411CE, 50\nHIGH PA0\n")
        assert len(e) == 1 and "cannot produce 50 MHz" in e[0]
        _, _, e2 = tr("#CHIP STM32F411CE, 90\nHIGH PA0\n")
        assert len(e2) == 1 and "cannot produce 90 MHz" in e2[0]
        _, _, e3 = tr("#CHIP STM32F103C8, 48\nHIGH PA0\n")
        assert len(e3) == 1 and "cannot produce 48 MHz" in e3[0]
        c, _, e4 = tr("#CHIP STM32F411CE, 84\nHIGH PA0\n")
        assert not e4
        c2, _, e5 = tr("#CHIP STM32F401RE, 84\nHIGH PA0\n")
        assert not e5
        _, _, e6 = tr("#CHIP STM32F401RE, 100\nHIGH PA0\n")
        assert len(e6) == 1
    T("150 E4 #CHIP MHz validated against PLL capability", t150)
    def t151():
        c, _, e = tr(HDR_103 + "WAIT 500 MS\n")
        assert not e
        body = c.split("void delay_us(uint32_t us) {", 1)[1].split("}", 1)[0]
        assert "0xE0001004" in body
        assert "nop" not in body
        assert "6000000UL" not in body
    T("151 E5 F103 delay uses DWT cycle counter", t151)
    def t152():
        c, _, e = tr(HDR + "DIM x AS WORD\nSELECT x\nCASE 1\nCASE 2\nEND SELECT\n")
        assert not e and "switch ((int32_t)(x))" in c
        c2, _, e2 = tr(HDR + "DIM x AS WORD\nDIM lim AS WORD\nlim = 7\n"
                             "SELECT x\nCASE 1\nCASE lim\nEND SELECT\n")
        assert not e2
        assert "switch" not in c2
        assert "int32_t __sel = (int32_t)(x);" in c2
        assert "else if" in c2
        c3, _, e3 = tr(HDR + "DIM x AS WORD\nCONST K = 3\nSELECT x\nCASE K\nEND SELECT\n")
        assert not e3 and "switch" not in c3 and "__sel" in c3
    T("152 E6 SELECT CASE falls back for non-literals", t152)
    def t153():
        src = (HDR + "DIM i AS WORD\nDIM t AS FLOAT\nDIM c AS WORD\nDIM lim AS WORD\n"
               "c = 0\nlim = 2\n"
               "FOR i = 3 TO 0 STEP -1\nc = c + 1\nNEXT\n"
               "FOR t = 0.0 TO 1.0 STEP 0.5\nc = c + 1\nNEXT\n"
               "SELECT c\nCASE 1\nCASE lim\nCASE 7\nSERPRINT c\nEND SELECT\n")
        c, _, e = tr(src)
        assert not e, e
        assert "switch" not in c
        if HAS_GCC:
            out = simrun(src)
            assert "UART:INT:7" in out
    T("153 integration: E1+E2+E6 together under simulation", t153)
    def t154():
        src = "#CHIP STM32F411CE, 100\nHIGH PA0\n"
        _, _, e2 = translate(src, "STM32F401RE", False)
        assert e2 and any("cannot produce 100 MHz" in x for x in e2)
        _, _, e3 = translate(src, "STM32F103C8", False)
        assert e3 and any("cannot produce 100 MHz" in x for x in e3)
        c4, P4, e4 = translate(src, "STM32F411RE", False)
        assert not e4
    T("154 E7 CLI chip override revalidated", t154)
    def t155():
        src = (HDR + "DIM lo AS FLOAT\nDIM hi AS FLOAT\n"
               "lo = 0.0\nhi = 1.0\n"
               "FOR t = lo TO hi STEP 0.5\nNEXT\n")
        c, _, e = tr(src)
        assert not e
        assert "float __for_end" in c
        assert "float __for_step" in c
        assert "int64_t __for_end" not in c
        if HAS_GCC:
            out = simrun(HDR + "DIM lo AS FLOAT\nDIM hi AS FLOAT\n"
                               "DIM c AS WORD\nlo = 0.0\nhi = 1.0\nc = 0\n"
                               "FOR t = lo TO hi STEP 0.5\nc = c + 1\nNEXT\n"
                               "SERPRINT c\n")
            assert "UART:INT:3" in out
    T("155 E8 float-variable FOR bounds recognised", t155)
    def t156():
        c, p, e = tr(HDR + "SPIINIT SPI1, 0, 1\nSPICS PA4, LOW\nSPICS PA4, HIGH\n")
        assert not e
        assert "PA4" in p.spi_cs_pins
        assert "0x40020000" in c
        if HAS_GCC:
            out = simrun(HDR + "SPIINIT SPI1, 0, 1\nSPICS PA4, LOW\nSPICS PA4, HIGH\n")
            assert "GPIO:PA4:0" in out and "GPIO:PA4:1" in out
    T("156 F1 SPICS command", t156)
    def t157():
        c, _, e = tr(HDR_RE + "I2CINIT I2C1, 100\nI2CINIT I2C2, 100\nI2CSEL I2C2\nI2CSEND 0x50, 0, 1\n")
        assert not e
        assert "i2c_active_base = I2C2_BASE;" in c
        _, _, e2 = tr(HDR + "I2CSEL I2C3\n")
        assert e2 and any("not available" in x for x in e2)
        if HAS_GCC:
            out = simrun(HDR_RE + "I2CINIT I2C1, 100\nI2CINIT I2C2, 100\nI2CSEL I2C2\n")
            assert "I2C:SEL:i2c2" in out
    T("157 F2 I2CSEL switches active bus", t157)
    def t158():
        src = (HDR + "UARTINIT USART1, 19200\nDIM e AS BYTE\nDIM v AS WORD\n"
               "e = MODBUSRTUERROR\nv = MODBUSRTUBLOCK(3)\n")
        c, _, e = tr(src)
        assert not e
        assert "static uint8_t mb_error=0;" in c
        assert "static uint16_t mb_master_cache[32];" in c
        assert "e = ((uint8_t)mb_error);" in c
        assert "mb_master_cache[(uint16_t)(3) & 31U]" in c
        if HAS_GCC:
            out = simrun(src)
            assert "SIM:INIT" in out and "SIM:SHUTDOWN" in out
    T("158 F3 Modbus status exposure", t158)
    def t159():
        c, _, e = tr(HDR + "DIM h AS BYTE\nDIM m AS BYTE\nDIM s AS BYTE\nRTC_GET_TIME h,m,s\n")
        assert not e
        assert "RTC_BASE+0x00" in c
        assert "RTC_BASE+0x04" in c
        c2, _, e2 = tr(HDR + "#DEFINE RTC_LSE 1\nRTC_SET_TIME 12,0,0\n")
        assert not e2
        assert "RCC_BDCR |= 1UL;" in c2
        assert "(127UL<<16)|255UL" in c2
        assert "(124UL<<16)|255UL" in c2
        c3, _, e3 = tr(HDR_103 + "RTC_SET_TIME 12,0,0\n")
        assert not e3 and "RCC_BDCR" not in c3
    T("159 F4 RTC snapshot and optional LSE", t159)
    def t160():
        c, _, e = tr(HDR + "EPWrite 0, 1\nEPWrite 1, 2\nEPFLUSH\n")
        assert not e
        assert "ep_dirty=1;" in c
        assert "void EPFlush(void)" in c
        assert "if (!ep_dirty) return;" in c
        assert "EPFlush();" in c
        if HAS_GCC:
            out = simrun(HDR + "EPWrite 0, 1\nEPWrite 1, 2\nEPFLUSH\n")
            assert "EP:W:0:1" in out and "EP:W:1:2" in out and "EP:FLUSH" in out
    T("160 F5 EPWrite cache + EPFlush commit", t160)
    def t161():
        c, _, e = tr(HDR + KP + "DIM k AS BYTE\nk = KEYPADREAD()\n")
        assert not e
        assert "delay_ms(20);" in c
        assert "uint8_t v2=1;" in c
        assert "if (!v2)" in c
    T("161 F6 Keypad 20 ms debounce", t161)
    def t162():
        c, _, e = tr(HDR + "CLOCK_TRIM 16\n")
        assert not e
        assert "(0x1FUL<<3)" in c
        assert "RCC_BASE+0x00" in c
        c2, _, e2 = tr(HDR_103 + "CLOCK_TRIM 16\n")
        assert not e2
        assert "(0x1FUL<<3)" in c2
        if HAS_GCC:
            out = simrun(HDR + "CLOCK_TRIM 16\n")
            assert "CLOCK:TRIM:16" in out
    T("162 F7 CLOCK_TRIM targets RCC_CR HSITRIM", t162)
    def t163():
        src = (HDR + "SPIINIT SPI1, 0, 1\nSPICS PA4, LOW\nSPISEND 1, 0x20, 0x55\nSPICS PA4, HIGH\n"
               "I2CINIT I2C1, 100\nI2CSEL I2C1\n"
               "EPWrite 0, 7\nEPFLUSH\n"
               "CLOCK_TRIM 16\n"
               "UARTINIT USART1, 19200\nMODBUSRTUSEND 1, 0, 500\n"
               "DIM err AS BYTE\nerr = MODBUSRTUERROR\n")
        c, _, e = tr(src)
        assert not e, e
        if HAS_GCC:
            out = simrun(src)
            assert "SPI:XFER:1:32:85" in out
            assert "I2C:SEL:i2c1" in out
            assert "EP:FLUSH" in out
            assert "CLOCK:TRIM:16" in out
            assert "MODBUS:WRITE:1:0:500" in out
    T("163 integration: v9.49 commands under simulation", t163)
    def t164():
        c, _, e = tr(HDR + "PIDSETUP 2.0,0.1,0.05,50.0\nPIDAUTOTUNE 25\n")
        assert not e
        assert "PID_Autotune((float)(25));" in c
        assert "pid_mode = 2;" in c
    T("164 H1 PIDAUTOTUNE starts relay mode", t164)
    def t165():
        c, _, e = tr(HDR + "DIM s AS BYTE\nPIDSETUP 2.0,0.1,0.05,50.0\nPIDAUTOTUNE 25\ns = PIDTUNED\n")
        assert not e
        assert "PID_Tuned()" in c
    T("165 H2 PIDTUNED status expression", t165)
    def t166():
        c, _, e = tr(HDR + "DIM kp AS FLOAT\nDIM ki AS FLOAT\nDIM kd AS FLOAT\n"
                           "PIDSETUP 2.0,0.1,0.05,50.0\nPIDAUTOTUNE 25\n"
                           "kp = PIDTUNEKP\nki = PIDTUNEKI\nkd = PIDTUNEKD\n")
        assert not e
        assert "PID_TuneKP()" in c
        assert "PID_TuneKI()" in c
        assert "PID_TuneKD()" in c
    T("166 H3 Tune gain expressions", t166)
    def t167():
        c, _, e = tr(HDR + "PIDSETUP 2.0,0.1,0.05,50.0\nPIDAUTOTUNE 25\nPIDCOMPUTE\n")
        assert not e
        assert "at_compute()" in c
        assert "at_relay_d" in c
        assert "at_ku" in c
        assert "0.6f * at_ku" in c
        assert "at_tu" in c
    T("167 H4 Autotune runtime relay logic", t167)
    def t168():
        c, _, e = tr(HDR + "PIDSETUP 2.0,0.1,0.05,50.0\nPIDAUTOTUNE 25\nPIDCOMPUTE\n")
        assert not e
        assert "if (pid_mode == 2) { at_compute(); return; }" in c
        assert "static void at_compute(void);" in c
    T("168 H4/V4 PID_Compute intercepts autotune, forward-declared", t168)
    def t169():
        c, _, e = tr(HDR + "DIM h AS BYTE\nDIM m AS BYTE\nh = _hour\nm = _minute\n")
        assert not e
        assert "RTC_GetHour()" in c
        assert "RTC_GetMinute()" in c
    T("169 G1+G2+B1 RTC system variables via NCall", t169)
    def t170():
        c, _, e = tr(HDR + "RTC_SET_DATE 11, 12, 26\n")
        assert not e
        assert "RTC_SetDate((uint8_t)(11),(uint8_t)(12),(uint8_t)(26));" in c
        c2, _, e2 = tr(HDR_103 + "RTC_SET_DATE 11, 12, 26\n")
        assert not e2 and "RTC_SetDate" in c2
    T("170 G3 RTC_SET_DATE on F4 and F103", t170)
    def t171():
        c, _, e = tr(HDR + "DIM mo AS BYTE\nmo = _month\n")
        assert not e
        assert "RTC_GetMonth()" in c
        assert "(((raw>>4)&3)*10 + (raw&0xF))" in c
    T("171 B2 RTC_GetMonth BCD-to-binary", t171)
    def t172():
        c, _, e = tr(HDR_103 + "DIM d AS BYTE\nDIM mo AS BYTE\nDIM y AS BYTE\n"
                               "RTC_SET_DATE 15, 6, 25\n"
                               "d = _day\nmo = _month\ny = _year\n")
        assert not e
        assert "rtc_date_from_counter" in c
        assert "rtc_write_counter" in c
        assert "RTC_BASE+0x18" in c and "RTC_BASE+0x1C" in c
    T("172 M2+M3 F103 date-from-counter and RTC_SetDate", t172)
    def t173():
        c, _, e = tr(HDR + "DIM x AS FLOAT\nx = ReadAd12(ADC1_IN0, 0.0, 100.0, EMA)\n")
        assert not e
        assert "adc_filter_ema(0," in c
        assert "ReadAd12_Scaled(1,0,0.0f,100.0f)" in c
        assert "0.1f" in c
    T("173 I1 EMA filter with default alpha", t173)
    def t174():
        c, _, e = tr(HDR + "DIM x AS FLOAT\nx = ReadAd12(ADC1_IN0, 0.0, 100.0, EMA, 0.25)\n")
        assert not e
        assert "adc_filter_ema(0," in c
        assert "0.25f" in c
    T("174 I1 EMA filter with custom alpha", t174)
    def t175():
        c, _, e = tr(HDR + "DIM x AS FLOAT\nx = ReadAd12(ADC1_IN0, 0.0, 100.0, SMA, 16)\n")
        assert not e
        assert "adc_filter_sma(0," in c
        assert ",16)" in c
    T("175 I1 SMA filter with window", t175)
    def t176():
        c, _, e = tr(HDR + "DIM x AS FLOAT\nx = ReadAd12(ADC1_IN0, 0.0, 100.0, NONE)\n")
        assert not e
        assert "ReadAd12_Scaled(1,0,0.0f,100.0f)" in c
        assert "adc_filter" not in c
    T("176 I1 NONE filter (explicit no-filter)", t176)
    def t177():
        c, _, e = tr(HDR + "DIM x AS FLOAT\nx = ReadAd12(ADC1_IN0, -10.0, 10.0, EMA, 0.15)\n")
        assert not e
        assert "adc_filter_ema(0," in c
        assert "-10.0f" in c
        assert "0.15f" in c
        _, _, e2 = tr(HDR + "DIM x AS FLOAT\nx = ReadAd12(ADC1_IN0, EMA)\n")
        assert e2 and any("requires range bounds" in x for x in e2)
        _, _, e3 = tr(HDR + "DIM x AS FLOAT\nx = ReadAd12(ADC1_IN0, 0.0, 1.0, EMA, 2.0)\n")
        assert e3 and any("alpha must be" in x for x in e3)
        _, _, e4 = tr(HDR + "DIM x AS FLOAT\nx = ReadAd12(ADC1_IN0, 0.0, 1.0, SMA, 64)\n")
        assert e4 and any("window must be" in x for x in e4)
    T("177 I1 negative bounds, m1 message, parameter validation", t177)
    def t178():
        c, _, e = tr(HDR + "DIR PA0 IN\n")
        assert not e and "q|=(1UL<<0);" in c
    T("178 I2 DIR pin IN defaults to PULL_UP", t178)
    def t179():
        c, _, e = tr(HDR + "DIR PA0 IN PULL_DOWN\n")
        assert not e and "q|=(2UL<<0);" in c
    T("179 I2 DIR pin IN PULL_DOWN", t179)
    def t180():
        c, _, e = tr(HDR + "DIR PA0 IN NONE\n")
        assert not e and "q|=(0UL<<0);" in c
    T("180 I2 DIR pin IN NONE (floating)", t180)
    def t181():
        c, _, e = tr(HDR_103 + "DIR PA0 IN PULL_DOWN\n")
        assert not e
        assert "GPIO_AF_F1(GPIO_BASE_A,0,0x8)" in c
        assert "PIN_LO(GPIO_BASE_A,0)" in c
    T("181 I2 F103 pull-down register bits", t181)
    def t182():
        c, _, e = tr(HDR_103 + "DIR PA0 IN NONE\n")
        assert not e and "GPIO_AF_F1(GPIO_BASE_A,0,0x4)" in c
    T("182 I2 F103 floating input", t182)
    def t183():
        c, _, e = tr(HDR + "DIR PA0 IN PULL_UP\nDIR PA1 IN PULL_DOWN\nDIR PA2 IN NONE\n")
        assert not e
        assert "q|=(1UL<<0);" in c
        assert "q|=(2UL<<2);" in c
        assert "q|=(0UL<<4);" in c
    T("183 I2 integration: multiple pull configs", t183)
    # ---- v9.59: the tests that would have caught V4 and V5 ----
    def t184():
        if not HAS_ARM:
            return
        armbuild(HDR + "DIM pv AS FLOAT\npv = 0.0\nPIDSETUP 2.0,0.1,0.05,50.0,pv\nPIDCOMPUTE\n")
    T("184 V4 PID program ARM build (no autotune)", t184)
    def t185():
        if not HAS_ARM:
            return
        armbuild(HDR + "DIM pv AS FLOAT\npv = 0.0\nPIDSETUP 2.0,0.1,0.05,50.0,pv\n"
                       "PIDAUTOTUNE 25\nPIDCOMPUTE\n")
    T("185 V4 PID autotune ARM build", t185)
    def t186():
        c, _, e = tr(DEMO)
        assert not e, e
    T("186 V5 DEMO translates without conflict", t186)
    def t187():
        if not HAS_GCC:
            return
        out = simrun(HDR + "WATCHDOG_ENABLE 2000\nWATCHDOG_FEED\n")
        assert "WDG:EN:2000" in out and "WDG:FEED" in out
    T("187 V6 watchdog sim build", t187)
    def t188():
        if not HAS_GCC:
            return
        out = simrun(HDR + "DIM h AS BYTE\nRTC_SET_DATE 11,12,26\n"
                           "RTC_SET_TIME 14,30,0\nh = _hour\nSERPRINT h\n")
        assert "RTC:DATE:11:12:26" in out and "UART:INT:14" in out
    T("188 V6 RTC sim build and system vars", t188)
    def t189():
        if not HAS_GCC:
            return
        out = simrun(HDR + "SUB h\nEND SUB\nON INTERRUPT PB5 CALL h PRIORITY 5\n"
                           "ENABLE INTERRUPTS\nDISABLE INTERRUPTS\n")
        assert "IRQ:REG:PB5:5" in out and "IRQ:EN" in out
    T("189 V6 IRQ sim build", t189)
    def t190():
        if not HAS_GCC:
            return
        out = simrun(HDR + "PWMINIT TIM2, 1, 1000\nPWMSET TIM2, 1, 500\n")
        assert "PWM:INIT:TIM2:1:1000" in out and "PWM:SET:TIM2:1:500" in out
    T("190 V6 PWM sim build", t190)
    def t191():
        if not HAS_GCC:
            return
        # The shipped DEMO ends in an endless DO..LOOP. Keep every peripheral
        # initialisation and drop the loop so the sim terminates.
        head = DEMO.rsplit("\nDO\n", 1)[0]
        out = simrun(head)
        assert "SIM:INIT" in out and "SIM:SHUTDOWN" in out
        assert "WDG:EN:2000" in out
        assert "RTC:DATE:11:12:26" in out
        assert "EP:FLUSH" in out
    T("191 V6 DEMO initialisation simulates end-to-end", t191)
    # ---- v9.60 P1/P2: PID live-tuning reachability ----
    def t192():
        c, _, e = tr(HDR + "PIDSETUP 2.0,0.1,0.05,50.0\nPIDSP 60.0\n")
        assert not e, e
        assert "PID_SetSP((float)(60.0f));" in c
        assert "void PID_SetSP(float v);" in c
        assert "void PID_SetSP(float v) { pid_sp = v; }" in c
    T("192 P1 PIDSP emits PID_SetSP, integral preserved", t192)

    def t193():
        c, _, e = tr(HDR + "PIDSETUP 2.0,0.1,0.05,50.0\nPIDGAINS 3.0, 0.2, 0.01\n")
        assert not e, e
        assert "PID_Gains((float)(3.0f),(float)(0.2f),(float)(0.01f));" in c
        assert "void PID_Gains(float kp,float ki,float kd);" in c
    T("193 P1 PIDGAINS emits PID_Gains, integral preserved", t193)

    def t194():
        c, _, e = tr(HDR + "PIDSP 42.0\n")
        assert not e, e
        assert "static float pid_kp=1.0f" in c
        assert "void PID_Compute(void) {" in c
        assert "void PID_SetSP(float v) { pid_sp = v; }" in c
        if HAS_ARM:
            armbuild(HDR + "PIDSP 42.0\n")
    T("194 P1 standalone PIDSP links (scan gap closed)", t194)

    def t195():
        c, _, e = tr(HDR + "PIDGAINS 1.0, 0.0, 0.0\n")
        assert not e, e
        assert "static uint8_t pid_mode=1;" in c
        if HAS_ARM:
            armbuild(HDR + "PIDGAINS 1.0, 0.0, 0.0\n")
    T("195 P1 standalone PIDGAINS links", t195)

    def t196():
        src = HDR + "PIDPV ReadAd12(ADC1_IN7, 0.0, 100.0)\n"
        c, _, e = tr(src)
        assert not e, e
        assert "ReadAd12_Scaled(1,7,0.0f,100.0f)" in c
        assert "uint16_t ReadAd12_Raw(uint8_t u,uint8_t ch);" in c
        if HAS_ARM:
            armbuild(src)
    T("196 P2 inline ReadAd12 in PID args configures ADC", t196)


    # ---- Naming audit ----
    print("\n  --- Naming audit ---")
    try:
        code = open(__file__, "r", encoding="utf-8").read()
    except Exception:
        code = ""
    if code:
        bad_port = re.findall(r"\bPort[ABC]\b|\bPORT[ABC]\b", code)
        if bad_port:
            print(f"  FAIL  naming: legacy port names {set(bad_port)}")
            failed += 1
        else:
            print("  PASS  naming: STM32 PA0..PC15 only")
            passed += 1
        # ---- v9.59 V7: assemble the token at runtime. Written literally, the
        #      pattern text would match itself and this audit would always fail. ----
        _bl = "BA" + "SIC"
        bad_lang = re.findall(r"(?<![A-Z0-9_])" + _bl + r"(?![A-Z0-9_])", code)
        if bad_lang:
            print("  FAIL  naming: standalone language name found")
            failed += 1
        else:
            print("  PASS  naming: MCUBASIC32 identity preserved")
            passed += 1
        if LEGACY_W in code or LEGACY_R in code:
            print("  FAIL  naming: legacy EEPROM accessors present")
            failed += 1
        else:
            print("  PASS  naming: EPWrite/EPRead/EPFlush only")
            passed += 1
    else:
        print("  SKIP  naming audit: source file not readable")
    print("\n" + "=" * 76)
    print(f"RESULT: {passed} passed, {failed} failed")
    if not HAS_ARM:
        print("NOTE: arm-none-eabi-gcc absent — ARM compile checks skipped")
    if not HAS_GCC:
        print("NOTE: host gcc absent — simulation run checks skipped")
    print("=" * 76)
    return 0 if failed == 0 else 1
# ============================================================================
# SECTION 10 — PySide6 GUI
# ============================================================================
try:
    from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
        QHBoxLayout, QSplitter, QPlainTextEdit, QStatusBar, QFileDialog,
        QMessageBox, QTabWidget, QLabel, QToolBar, QListWidget, QListWidgetItem,
        QTreeWidget, QTreeWidgetItem, QDialog, QLineEdit, QPushButton, QCheckBox,
        QFormLayout, QGroupBox, QComboBox, QDialogButtonBox, QSpinBox,
        QDoubleSpinBox, QScrollArea, QSlider, QGridLayout, QProgressBar,
        QInputDialog)
    from PySide6.QtCore import Qt, QThread, Signal, QRect, QSize
    # ---- D5: QTextDocument is required for Find Previous ----
    from PySide6.QtGui import (QFont, QColor, QSyntaxHighlighter, QTextCharFormat,
                               QPainter, QTextCursor, QPen, QKeySequence,
                               QTextDocument)
    try:
        from PySide6.QtGui import QAction
    except ImportError:
        from PySide6.QtWidgets import QAction
    HAS_QT = True
except Exception:
    HAS_QT = False

if HAS_QT:
    THEMES = {
        "Dark Classic": ("#1E1E1E", "#D4D4D4", "#252526", "#569CD6"),
        "Monokai": ("#272822", "#F8F8F2", "#1E1F1C", "#F92672"),
        "Solarized Light": ("#FDF6E3", "#657B83", "#EEE8D5", "#268BD2"),
        "High Contrast": ("#000000", "#FFFFFF", "#101010", "#FFFF00"),
        "Forest": ("#1B2A1B", "#D0E8D0", "#243524", "#7CB342"),
        "Arctic": ("#FFFFFF", "#2C3E50", "#ECF0F1", "#3498DB"),
        "Paper": ("#F5F5DC", "#5D4037", "#E8E0D0", "#8D6E63"),
        "Cream": ("#FFFDD0", "#8B4513", "#FFF8DC", "#A0522D"),
        "Cyberpunk": ("#1A0033", "#00FFFF", "#2D0052", "#FF00FF"),
        "Midnight": ("#0D0D0D", "#FFD700", "#1A1A1A", "#FFA500"),
        "Neon": ("#000000", "#00FF00", "#0A0A0A", "#FF0000"),
        "Sunset": ("#2C1810", "#FF8C42", "#3D2419", "#FF6B35"),
    }
    SHORTCUTS = [
        ("File", "New",                 "Ctrl+N"),
        ("File", "Open",                "Ctrl+O"),
        ("File", "Save",                "Ctrl+S"),
        ("File", "Save As",             "Ctrl+Shift+S"),
        ("File", "Export HEX",          "Ctrl+E"),
        ("File", "Export ASM",          "Ctrl+Shift+E"),
        ("File", "Exit",                "Ctrl+Q"),
        ("Edit", "Undo",                "Ctrl+Z"),
        ("Edit", "Redo",                "Ctrl+Y"),
        ("Edit", "Cut",                 "Ctrl+X"),
        ("Edit", "Copy",                "Ctrl+C"),
        ("Edit", "Paste",               "Ctrl+V"),
        ("Edit", "Select All",          "Ctrl+A"),
        ("Edit", "Find",                "Ctrl+F"),
        ("Edit", "Find Next",           "F3"),
        ("Edit", "Find Previous",       "Shift+F3"),
        ("Edit", "Replace",             "Ctrl+H"),
        ("Edit", "Replace All",         "Ctrl+Shift+H"),
        ("Edit", "Go To Line",          "Ctrl+G"),
        ("Edit", "Toggle Comment",      "Ctrl+/"),
        ("Build", "Translate to C",     "F5"),
        ("Build", "Build ELF/BIN/HEX",  "F6"),
        ("Build", "Run Simulation",     "F7"),
        ("Build", "Stop Simulation",    "F8"),
        ("Build", "Flash via ST-Link",  "F9"),
        ("Build", "Run Renode",         "F10"),
        ("Tools", "Configure Tools",    "Ctrl+Shift+T"),
        ("Tools", "Live Monitor",       "Ctrl+M"),
        ("Tools", "Bootloader sketch",  "Ctrl+Shift+B"),
        ("Help", "About MCUBASIC32",    "F1"),
        ("Help", "Keyboard Shortcuts",  "Ctrl+F1"),
    ]

    class Highlighter(QSyntaxHighlighter):
        KW = ("DIM|AS|BYTE|WORD|LONG|FLOAT|STRING|CONST|IF|THEN|ELSE|ELSEIF|END|ENDIF|"
              "FOR|TO|STEP|NEXT|DO|LOOP|WHILE|UNTIL|SELECT|CASE|SUB|FUNCTION|RETURN|CALL|"
              "PRINT|SERPRINT|CLS|LOCATE|WAIT|HIGH|LOW|SET|DIR|TOGGLE|OUT|IN|ON|OFF|"
              "PIXEL|LINE|CIRCLE|BOX|GLCDPRINT|GLCDCLS|GLCDLOCATE|READAD12|"
              "PIDSETUP|PIDCOMPUTE|PIDPV|PIDOUTPUT|PIDAUTO|PIDMAN|PIDMANOUT|"
              "PIDAUTOTUNE|PIDTUNED|PIDTUNEKP|PIDTUNEKI|PIDTUNEKD|PIDSP|PIDGAINS|"
              "UARTINIT|UARTSEND|UARTRECV|"
              "SPIINIT|SPISEND|SPIRECV|SPICS|"
              "I2CINIT|I2CSEND|I2CRECV|I2CSEL|"
              "MODBUSRTUSEND|MODBUSRTURECV|MODBUSRTUSLAVE|MODBUSRTUONREQUEST|"
              "MODBUSRTUERROR|MODBUSRTUBLOCK|"
              "PWMINIT|PWMSET|MILLIS|TRUE|FALSE|AND|OR|NOT|MOD|ENABLE|DISABLE|"
              "INTERRUPTS|INTERRUPT|PRIORITY|WATCHDOG_ENABLE|WATCHDOG_FEED|"
              "RTC_SET_TIME|RTC_GET_TIME|RTC_SET_DATE|"
              "_HOUR|_MINUTE|_SECOND|_DAY|_MONTH|_YEAR|_DAYOFWEEK|"
              "STEPCW|STEPCCW|STEPHOLD|STEPMODE|"
              "FULL|HALF|MICRO|EPWRITE|EPREAD|EPFLUSH|SERVO|PULSOUT|KEYPADREAD|"
              "CLOCK_TRIM|EMA|SMA|NONE|PULL_UP|PULL_DOWN|"
              "LEDMATRIX|SEVENSEG|SCOPE|LOGIC")
        CFG = ("MODBUS_DE|MODBUS_RE|MODBUS_BAUD|MODBUS_TIMEOUT_MS|MODBUS_RETRIES|"
               "STEPPER_MODE|STEPPER_DRIVER|STEPPER_MICROSTEPS|"
               "SERVO_MIN_US|SERVO_MAX_US|SERVO_FRAME_US|RTC_LSE")
        def __init__(self, doc, theme="Dark Classic"):
            super().__init__(doc)
            self.theme = theme
            self.rules = []
            self.rebuild()
        def rebuild(self):
            self.rules = []
            def add(pat, color, bold=False, italic=False):
                f = QTextCharFormat()
                f.setForeground(QColor(color))
                if bold:
                    f.setFontWeight(QFont.Bold)
                if italic:
                    f.setFontItalic(True)
                self.rules.append((re.compile(pat, re.IGNORECASE), f))
            add(r"\b(" + self.KW + r")\b", THEMES[self.theme][3], True)
            add(r"\b(" + self.CFG + r")\b", "#FFB74D", True)
            add(r"\bP[ABC]\d{1,2}\b", "#CE9178", True)
            add(r"\bADC\d+_IN\d+\b", "#4EC9B0")
            add(r"\bTIM\d+\b", "#4EC9B0")
            add(r"\bUSART\d+\b", "#4EC9B0")
            add(r"\bSPI\d+\b", "#4EC9B0")
            add(r"\bI2C\d+\b", "#4EC9B0")
            add(r"\b0x[0-9A-Fa-f]+\b", "#B5CEA8")
            add(r"\b\d+\.\d+\b", "#B5CEA8")
            add(r"\b\d+\b", "#B5CEA8")
            add(r"'[^\n]*", "#6A9955", False, True)
            add(r'"[^"\n]*"', "#CE9178")
            add(r"#[A-Z_]+", "#C586C0", True)
        def highlightBlock(self, text):
            for pat, fmt in self.rules:
                for m in pat.finditer(text):
                    self.setFormat(m.start(), m.end() - m.start(), fmt)

    class LineArea(QWidget):
        def __init__(self, ed):
            super().__init__(ed)
            self.ed = ed
            self._w = 52
            self.setFixedWidth(self._w)
            self.setCursor(Qt.SplitHCursor)
            self._drag = False
        def sizeHint(self):
            return QSize(self._w, 0)
        def mousePressEvent(self, e):
            if e.position().x() > self._w - 10:
                self._drag = True
        def mouseMoveEvent(self, e):
            if self._drag:
                self._w = max(32, min(120, int(e.position().x())))
                self.setFixedWidth(self._w)
                self.ed.margins()
        def mouseReleaseEvent(self, e):
            self._drag = False
        def paintEvent(self, e):
            p = QPainter(self)
            th = self.ed.theme
            p.fillRect(e.rect(), QColor(THEMES[th][2]))
            p.setFont(self.ed.font())
            blk = self.ed.firstVisibleBlock()
            n = blk.blockNumber()
            top = self.ed.blockBoundingGeometry(blk).translated(self.ed.contentOffset()).top()
            bot = top + self.ed.blockBoundingRect(blk).height()
            fm = self.ed.fontMetrics()
            cur = self.ed.textCursor().blockNumber()
            while blk.isValid() and top <= e.rect().bottom():
                if blk.isVisible() and bot >= e.rect().top():
                    s = str(n + 1)
                    p.setPen(QColor(THEMES[th][3] if n == cur else THEMES[th][1]))
                    p.drawText(self._w - 8 - fm.horizontalAdvance(s), int(top),
                               fm.horizontalAdvance(s), fm.height(), Qt.AlignRight, s)
                blk = blk.next()
                top = bot
                bot = top + self.ed.blockBoundingRect(blk).height()
                n += 1

    class Editor(QPlainTextEdit):
        def __init__(self, theme="Dark Classic"):
            super().__init__()
            self.theme = theme
            self.area = LineArea(self)
            self.setFont(QFont("Monospace", 11))
            self.setLineWrapMode(QPlainTextEdit.NoWrap)
            self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
            self.blockCountChanged.connect(lambda _: self.margins())
            self.updateRequest.connect(self._upd)
            self.cursorPositionChanged.connect(lambda: self.area.update())
            self.margins()
        def margins(self):
            self.setViewportMargins(self.area.width(), 0, 0, 0)
        def _upd(self, rect, dy):
            if dy:
                self.area.scroll(0, dy)
            else:
                self.area.update(0, rect.y(), self.area.width(), rect.height())
        def resizeEvent(self, e):
            super().resizeEvent(e)
            cr = self.contentsRect()
            self.area.setGeometry(QRect(cr.left(), cr.top(), self.area.width(), cr.height()))

    class LCDWidget(QWidget):
        def __init__(self):
            super().__init__()
            self.buf = [[" "] * 16 for _ in range(2)]
            self.setMinimumSize(360, 96)
            self.setMaximumHeight(96)
        def clear(self):
            self.buf = [[" "] * 16 for _ in range(2)]
            self.update()
        def event_in(self, sub, args):
            if sub in ("INIT", "CLEAR"):
                self.clear()
            elif sub == "LINE" and len(args) >= 2:
                try:
                    r = int(args[0])
                except ValueError:
                    return
                txt = args[1]
                if 0 <= r < 2:
                    for i in range(16):
                        self.buf[r][i] = txt[i] if i < len(txt) else " "
                self.update()
        def paintEvent(self, e):
            p = QPainter(self)
            p.fillRect(self.rect(), QColor("#101010"))
            sr = self.rect().adjusted(8, 8, -8, -8)
            p.fillRect(sr, QColor("#7FB07F"))
            p.setPen(QColor("#0A200A"))
            p.setFont(QFont("Courier New", 15, QFont.Bold))
            cw = sr.width() / 16.0
            chh = sr.height() / 2.0
            for r in range(2):
                for c in range(16):
                    p.drawText(int(sr.x() + c * cw + 2),
                               int(sr.y() + (r + 1) * chh - 4), self.buf[r][c])

    class GLCDWidget(QWidget):
        def __init__(self):
            super().__init__()
            self.px = [[0] * 128 for _ in range(64)]
            self.setMinimumSize(404, 212)
            self.setMaximumSize(404, 212)
        def clear(self):
            self.px = [[0] * 128 for _ in range(64)]
            self.update()
        def event_in(self, sub, args):
            if sub in ("INIT", "CLEAR"):
                self.clear()
            elif sub == "PIXEL" and len(args) >= 3:
                try:
                    x, y, c = int(args[0]), int(args[1]), int(args[2])
                except ValueError:
                    return
                if 0 <= x < 128 and 0 <= y < 64:
                    self.px[y][x] = 1 if c else 0
                    self.update()
        def paintEvent(self, e):
            p = QPainter(self)
            p.fillRect(self.rect(), QColor("#101010"))
            sr = self.rect().adjusted(10, 10, -10, -10)
            p.fillRect(sr, QColor("#061420"))
            cw = sr.width() / 128.0
            chh = sr.height() / 64.0
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#4FC3F7"))
            for y in range(64):
                for x in range(128):
                    if self.px[y][x]:
                        p.drawRect(int(sr.x() + x * cw), int(sr.y() + y * chh),
                                   max(1, int(cw)), max(1, int(chh)))

    class StepperWidget(QWidget):
        def __init__(self):
            super().__init__()
            self.angle = 0.0
            self.steps = 0
            self.mode = "FULL"
            self.dir = "CW"
            self.setMinimumSize(210, 210)
            self.setMaximumSize(250, 250)
        def clear(self):
            self.angle = 0.0
            self.steps = 0
            self.mode = "FULL"
            self.dir = "CW"
            self.update()
        def event_in(self, sub, args):
            if sub == "MODE" and args:
                try:
                    self.mode = ["FULL", "HALF", "MICRO"][int(args[0]) % 3]
                except ValueError:
                    pass
            elif sub in ("CW", "CCW") and args:
                try:
                    n = int(args[0])
                except ValueError:
                    return
                div = {"FULL": 1, "HALF": 2, "MICRO": 16}[self.mode]
                if sub == "CW":
                    self.steps += n
                    self.dir = "CW"
                    self.angle = (self.angle + n * 1.8 / div) % 360
                else:
                    self.steps -= n
                    self.dir = "CCW"
                    self.angle = (self.angle - n * 1.8 / div) % 360
            self.update()
        def paintEvent(self, e):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            w, h = self.width(), self.height()
            cx, cy = w // 2, h // 2 + 10
            rad = min(w, h) // 2 - 34
            p.fillRect(self.rect(), QColor("#181818"))
            for nm, ang, col in (("A", 45, "#E53935"), ("B", 135, "#43A047"),
                                 ("C", 225, "#1E88E5"), ("D", 315, "#FDD835")):
                r = math.radians(ang + self.angle)
                x = cx + rad * 0.78 * math.cos(r)
                y = cy + rad * 0.78 * math.sin(r)
                p.setBrush(QColor(col))
                p.setPen(QPen(QColor("#555"), 1))
                p.drawEllipse(int(x) - 9, int(y) - 9, 18, 18)
                p.setPen(QColor("#FFF"))
                p.drawText(int(x) - 4, int(y) + 4, nm)
            p.setBrush(QColor("#3A3A3A"))
            p.setPen(QPen(QColor("#666"), 2))
            p.drawEllipse(cx - rad // 2, cy - rad // 2, rad, rad)
            r = math.radians(self.angle)
            p.setPen(QPen(QColor("#00E5FF"), 3))
            p.drawLine(cx, cy, int(cx + (rad // 2 - 8) * math.cos(r)),
                       int(cy + (rad // 2 - 8) * math.sin(r)))
            p.setBrush(QColor("#FFF"))
            p.setPen(Qt.NoPen)
            p.drawEllipse(cx - 4, cy - 4, 8, 8)
            p.setPen(QColor("#CCC"))
            p.setFont(QFont("Monospace", 8))
            p.drawText(6, 14, f"Angle {self.angle:.1f}")
            p.drawText(6, 26, f"Steps {self.steps}")
            p.drawText(6, 38, f"{self.mode} {self.dir}")

    class ServoWidget(QWidget):
        def __init__(self):
            super().__init__()
            self.angle = 90
            self.pin = "-"
            self.setMinimumSize(210, 130)
            self.setMaximumHeight(140)
        def clear(self):
            self.angle = 90
            self.pin = "-"
            self.update()
        def event_in(self, pin, angle):
            self.pin = pin
            self.angle = max(0, min(180, angle))
            self.update()
        def paintEvent(self, e):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            w, h = self.width(), self.height()
            cx, cy = w // 2, h - 26
            rad = min(w // 2 - 20, h - 46)
            p.fillRect(self.rect(), QColor("#181818"))
            p.setPen(QPen(QColor("#444"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawArc(cx - rad, cy - rad, rad * 2, rad * 2, 0, 180 * 16)
            r = math.radians(180 - self.angle)
            ex, ey = cx + rad * 0.74 * math.cos(r), cy - rad * 0.74 * math.sin(r)
            p.setPen(QPen(QColor("#00E676"), 4))
            p.drawLine(cx, cy, int(ex), int(ey))
            p.setBrush(QColor("#00E676"))
            p.setPen(Qt.NoPen)
            p.drawEllipse(int(ex) - 5, int(ey) - 5, 10, 10)
            p.setBrush(QColor("#888"))
            p.drawEllipse(cx - 7, cy - 7, 14, 14)
            p.setPen(QColor("#CCC"))
            p.setFont(QFont("Monospace", 8))
            p.drawText(6, 14, f"{self.pin} {self.angle}deg")
            p.drawText(6, 26, f"{500 + self.angle * 2000 // 180}us")

    class LEDMatrixWidget(QWidget):
        def __init__(self):
            super().__init__()
            self.m = [[0] * 8 for _ in range(8)]
            self.setMinimumSize(150, 150)
            self.setMaximumSize(170, 170)
        def clear(self):
            self.m = [[0] * 8 for _ in range(8)]
            self.update()
        def event_in(self, r, c, s):
            if 0 <= r < 8 and 0 <= c < 8:
                self.m[r][c] = 1 if s else 0
                self.update()
        def paintEvent(self, e):
            p = QPainter(self)
            p.fillRect(self.rect(), QColor("#141414"))
            cw = (self.width() - 16) / 8.0
            chh = (self.height() - 16) / 8.0
            for r in range(8):
                for c in range(8):
                    col = QColor("#FFD54F") if self.m[r][c] else QColor("#333")
                    p.setBrush(col)
                    p.setPen(QPen(QColor("#222"), 1))
                    p.drawEllipse(int(8 + c * cw + 2), int(8 + r * chh + 2),
                                  int(cw - 4), int(chh - 4))

    class SevenSegWidget(QWidget):
        SEG = {'0': [1,1,1,1,1,1,0], '1': [0,1,1,0,0,0,0], '2': [1,1,0,1,1,0,1],
               '3': [1,1,1,1,0,0,1], '4': [0,1,1,0,0,1,1], '5': [1,0,1,1,0,1,1],
               '6': [1,0,1,1,1,1,1], '7': [1,1,1,0,0,0,0], '8': [1,1,1,1,1,1,1],
               '9': [1,1,1,1,0,1,1], 'A': [1,1,1,0,1,1,1], 'B': [0,0,1,1,1,1,1],
               'C': [1,0,0,1,1,1,0], 'D': [0,1,1,1,1,0,1], 'E': [1,0,0,1,1,1,1],
               'F': [1,0,0,0,1,1,1]}
        def __init__(self):
            super().__init__()
            self.vals = ['0', '0', '0', '0']
            self.setMinimumSize(200, 80)
            self.setMaximumHeight(90)
        def clear(self):
            self.vals = ['0', '0', '0', '0']
            self.update()
        def event_in(self, d, v):
            if 0 <= d < 4:
                self.vals[d] = "0123456789ABCDEF"[v & 15]
                self.update()
        def paintEvent(self, e):
            p = QPainter(self)
            p.fillRect(self.rect(), QColor("#141414"))
            w = (self.width() - 20) / 4.0
            sz = min(w - 8, (self.height() - 20) * 0.6)
            for d in range(4):
                x = 10 + d * w
                y = 10
                s = self.SEG.get(self.vals[d], [0] * 7)
                on = QColor("#FF1744")
                off = QColor("#330000")
                rects = [(x + sz * 0.1, y, sz * 0.8, sz * 0.08),
                         (x + sz * 0.92, y + sz * 0.1, sz * 0.08, sz * 0.3),
                         (x + sz * 0.92, y + sz * 0.5, sz * 0.08, sz * 0.3),
                         (x + sz * 0.1, y + sz * 0.9, sz * 0.8, sz * 0.08),
                         (x, y + sz * 0.5, sz * 0.08, sz * 0.3),
                         (x, y + sz * 0.1, sz * 0.08, sz * 0.3),
                         (x + sz * 0.1, y + sz * 0.46, sz * 0.8, sz * 0.08)]
                for i, (rx, ry, rw, rh) in enumerate(rects):
                    p.fillRect(int(rx), int(ry), max(1, int(rw)), max(1, int(rh)),
                               on if s[i] else off)

    class KeypadWidget(QWidget):
        pressed = Signal(int, int)
        def __init__(self):
            super().__init__()
            lay = QGridLayout(self)
            keys = [['1', '2', '3', 'A'], ['4', '5', '6', 'B'],
                    ['7', '8', '9', 'C'], ['*', '0', '#', 'D']]
            for r in range(4):
                for c in range(4):
                    b = QPushButton(keys[r][c])
                    b.setFixedSize(36, 32)
                    b.clicked.connect(lambda _, rr=r, cc=c: self.pressed.emit(rr, cc))
                    lay.addWidget(b, r, c)
            self.setMaximumWidth(170)

    class ScopeWidget(QWidget):
        def __init__(self):
            super().__init__()
            self.ch = [[] for _ in range(4)]
            self.colors = ["#00E676", "#FF5252", "#FFEA00", "#00E5FF"]
            self.setMinimumSize(300, 140)
            self.setMaximumHeight(150)
        def clear(self):
            self.ch = [[] for _ in range(4)]
            self.update()
        def event_in(self, c, v):
            if 0 <= c < 4:
                self.ch[c].append(v)
                if len(self.ch[c]) > 256:
                    self.ch[c].pop(0)
                self.update()
        def paintEvent(self, e):
            p = QPainter(self)
            p.fillRect(self.rect(), QColor("#0A0A0A"))
            p.setPen(QPen(QColor("#222"), 1))
            for i in range(1, 8):
                p.drawLine(int(self.width() * i / 8), 0,
                           int(self.width() * i / 8), self.height())
            for i in range(1, 4):
                p.drawLine(0, int(self.height() * i / 4),
                           self.width(), int(self.height() * i / 4))
            for c in range(4):
                if not self.ch[c]:
                    continue
                p.setPen(QPen(QColor(self.colors[c]), 1.5))
                data = self.ch[c]
                n = len(data)
                pts = []
                for i, v in enumerate(data):
                    x = self.width() * i / max(1, n - 1)
                    y = self.height() * (1.0 - (max(0.0, min(5.0, v)) / 5.0))
                    pts.append((int(x), int(y)))
                for i in range(1, len(pts)):
                    p.drawLine(pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1])

    class LogicWidget(QWidget):
        def __init__(self):
            super().__init__()
            self.ch = [[] for _ in range(8)]
            self.setMinimumSize(300, 180)
            self.setMaximumHeight(190)
        def clear(self):
            self.ch = [[] for _ in range(8)]
            self.update()
        def event_in(self, c, v):
            if 0 <= c < 8:
                self.ch[c].append(1 if v else 0)
                if len(self.ch[c]) > 256:
                    self.ch[c].pop(0)
                self.update()
        def paintEvent(self, e):
            p = QPainter(self)
            p.fillRect(self.rect(), QColor("#0A0A0A"))
            rowh = self.height() / 8.0
            p.setFont(QFont("Monospace", 7))
            for c in range(8):
                y0 = int(c * rowh)
                p.setPen(QColor("#888"))
                p.drawText(2, y0 + 10, f"D{c}")
                if not self.ch[c]:
                    continue
                p.setPen(QPen(QColor("#00E5FF"), 1.2))
                data = self.ch[c]
                n = len(data)
                w = self.width() - 24
                hi = y0 + 3
                lo = y0 + int(rowh) - 3
                prev = None
                for i, v in enumerate(data):
                    x = 24 + int(w * i / max(1, n - 1))
                    y = hi if v else lo
                    if prev is not None:
                        p.drawLine(prev[0], prev[1], x, prev[1])
                        p.drawLine(x, prev[1], x, y)
                    prev = (x, y)

    class ModbusWidget(QWidget):
        """RS-485 / ModbusRTU transaction monitor. Shows the transactions the
        simulation emits; it does not show DE/RE timing or CRC bytes."""
        def __init__(self):
            super().__init__()
            self.rows = []
            self.regs = {}
            self.slave_id = None
            self.cb_reg = None
            self.writes = 0
            self.reads = 0
            self.polls = 0
            self.setMinimumSize(300, 180)
            self.setMaximumHeight(190)
        def clear(self):
            self.rows = []
            self.regs = {}
            self.slave_id = None
            self.cb_reg = None
            self.writes = 0
            self.reads = 0
            self.polls = 0
            self.update()
        def _push(self, s):
            self.rows.append(s)
            if len(self.rows) > 64:
                self.rows.pop(0)
            self.update()
        def event_in(self, sub, args):
            if sub == "INIT" and args:
                self.slave_id = args[0]
                self._push(f"SLAVE INIT  id={args[0]}")
            elif sub == "ONREQUEST" and args:
                self.cb_reg = args[0]
                self._push(f"CALLBACK    reg={args[0]}")
            elif sub == "WRITE" and len(args) >= 3:
                self.writes += 1
                try:
                    self.regs[int(args[1])] = int(args[2])
                except ValueError:
                    pass
                self._push(f"FC06 WRITE  slave={args[0]} reg={args[1]} val={args[2]}")
            elif sub == "READ" and len(args) >= 3:
                self.reads += 1
                self._push(f"FC03 READ   slave={args[0]} reg={args[1]} qty={args[2]}")
            elif sub == "POLL":
                self.polls += 1
                if self.polls % 32 == 1:
                    self._push(f"SLAVE POLL  n={self.polls}")
            else:
                self._push(f"{sub} {args}")
        def paintEvent(self, e):
            p = QPainter(self)
            p.fillRect(self.rect(), QColor("#0A0A0A"))
            p.setFont(QFont("Monospace", 8))
            p.setPen(QColor("#FFB74D"))
            p.drawText(6, 13, f"USART1 / RS-485   W:{self.writes} R:{self.reads} "
                              f"POLL:{self.polls}")
            p.setPen(QColor("#666"))
            p.drawText(6, 25, "SIM: C-logic only. No DE/RE timing, no CRC bytes.")
            p.setPen(QPen(QColor("#222"), 1))
            p.drawLine(0, 30, self.width(), 30)
            y = 43
            for row in self.rows[-9:]:
                if row.startswith("FC06"):
                    p.setPen(QColor("#00E676"))
                elif row.startswith("FC03"):
                    p.setPen(QColor("#00E5FF"))
                elif row.startswith("SLAVE"):
                    p.setPen(QColor("#FFEA00"))
                else:
                    p.setPen(QColor("#AAA"))
                p.drawText(6, y, row)
                y += 15
            if self.regs:
                p.setPen(QColor("#888"))
                regs = " ".join(f"[{k}]={v}" for k, v in sorted(self.regs.items())[:8])
                p.drawText(6, self.height() - 6, regs)

    class Terminal(QPlainTextEdit):
        def __init__(self):
            super().__init__()
            self.setReadOnly(True)
            self.setFont(QFont("Courier New", 10))
            self.setStyleSheet("background:#080808;color:#00E676;")
            self.setMaximumHeight(160)
        def event_in(self, sub, args):
            if sub == "STR" and args:
                self.insertPlainText(args[0].replace("\\r\\n", "\n"))
            elif sub == "INT" and args:
                self.insertPlainText(str(args[0]))
            elif sub == "FLT" and args:
                try:
                    self.insertPlainText(f"{float(args[0]):.4f}")
                except ValueError:
                    pass
            elif sub == "TX" and args:
                try:
                    b = int(args[0])
                    self.insertPlainText(chr(b) if 32 <= b < 127 else f"[{b:02X}]")
                except Exception:
                    pass
            self.ensureCursorVisible()

    class SimThread(QThread):
        evt = Signal(str, list)
        done = Signal(int)
        def __init__(self, exe):
            super().__init__()
            self.exe = exe
            self.proc = None
            self._stop = False
        def run(self):
            try:
                self.proc = subprocess.Popen([self.exe], stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL,
                                             text=True, bufsize=1)
                for line in self.proc.stdout:
                    if self._stop:
                        break
                    line = line.rstrip("\n")
                    if not line:
                        continue
                    parts = line.split(":")
                    if len(parts) >= 2:
                        self.evt.emit(parts[0] + ":" + parts[1], parts[2:])
                self.done.emit(self.proc.wait())
            except Exception:
                self.done.emit(-1)
        def stop(self):
            self._stop = True
            if self.proc:
                try:
                    self.proc.terminate()
                except Exception:
                    pass

    class ClickLabel(QLabel):
        clicked = Signal()
        def __init__(self, text=""):
            super().__init__(text)
            self.setCursor(Qt.PointingHandCursor)
            self.setMargin(2)
        def mousePressEvent(self, e):
            if e.button() == Qt.LeftButton:
                self.clicked.emit()
            super().mousePressEvent(e)

    class ToolDialog(QDialog):
        def __init__(self, parent, tools):
            super().__init__(parent)
            self.setWindowTitle("Configure Tools")
            lay = QFormLayout(self)
            self.edits = {}
            for k, v in tools.items():
                le = QLineEdit(v)
                btn = QPushButton("Browse")
                btn.clicked.connect(lambda _, e=le: self._browse(e))
                row = QHBoxLayout()
                row.addWidget(le)
                row.addWidget(btn)
                lay.addRow(k, row)
                self.edits[k] = le
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.accepted.connect(self.accept)
            bb.rejected.connect(self.reject)
            lay.addRow(bb)
        def _browse(self, le):
            p, _ = QFileDialog.getOpenFileName(self, "Select tool")
            if p:
                le.setText(p)
        def values(self):
            return {k: v.text() for k, v in self.edits.items()}

    class ChipDialog(QDialog):
        def __init__(self, parent, chip, mhz):
            super().__init__(parent)
            self.setWindowTitle(f"Configure {chip}")
            self._initial_mhz = mhz
            lay = QVBoxLayout(self)
            g = QGroupBox("Clock")
            f = QFormLayout(g)
            self.mcu = QComboBox()
            self.mcu.addItems([k for k in MCUS if k != "STM32F103"])
            self.mcu.setCurrentText(chip)
            # ---- E4: only offer frequencies the PLL can actually produce ----
            self.freq = QComboBox()
            self.mcu.currentTextChanged.connect(lambda _: self._fill_freq())
            self._fill_freq()
            f.addRow("MCU", self.mcu)
            f.addRow("MHz", self.freq)
            lay.addWidget(g)
            g2 = QGroupBox("PLL / Prescalers (reference values)")
            f2 = QFormLayout(g2)
            self.pllm = QSpinBox(); self.pllm.setRange(2, 63); self.pllm.setValue(16)
            self.plln = QSpinBox(); self.plln.setRange(50, 432); self.plln.setValue(200)
            self.pllp = QComboBox(); self.pllp.addItems(["2", "4", "6", "8"])
            self.pllq = QSpinBox(); self.pllq.setRange(2, 15); self.pllq.setValue(4)
            self.hpre = QComboBox(); self.hpre.addItems(["1", "2", "4", "8", "16", "64", "128", "256", "512"])
            self.ppre1 = QComboBox(); self.ppre1.addItems(["1", "2", "4", "8", "16"]); self.ppre1.setCurrentText("4")
            self.ppre2 = QComboBox(); self.ppre2.addItems(["1", "2", "4", "8", "16"]); self.ppre2.setCurrentText("2")
            self.latency = QSpinBox(); self.latency.setRange(0, 7); self.latency.setValue(3)
            for lbl, w in (("PLLM", self.pllm), ("PLLN", self.plln), ("PLLP", self.pllp),
                           ("PLLQ", self.pllq), ("HPRE", self.hpre), ("PPRE1", self.ppre1),
                           ("PPRE2", self.ppre2), ("FLASH_LATENCY", self.latency)):
                f2.addRow(lbl, w)
            lay.addWidget(g2)
            note = QLabel("These PLL fields emit reference comments only.\n"
                          "The clock generator uses the MHz value above.")
            note.setStyleSheet("color:#FFB74D;")
            lay.addWidget(note)
            self.expl = QCheckBox("#OPTION EXPLICIT (require DIM)")
            self.expl.setChecked(True)
            lay.addWidget(self.expl)
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.accepted.connect(self.accept)
            bb.rejected.connect(self.reject)
            lay.addWidget(bb)
        def _fill_freq(self):
            chip = self.mcu.currentText()
            canon = MCUS[chip].name
            vals = sorted(SUPPORTED_MHZ.get(canon, SUPPORTED_MHZ.get(chip, {MCUS[chip].max_mhz})))
            self.freq.clear()
            self.freq.addItems([str(v) for v in vals])
            want = str(self._initial_mhz)
            if want in [str(v) for v in vals]:
                self.freq.setCurrentText(want)
            else:
                self.freq.setCurrentText(str(vals[-1]))
        def code(self):
            s = f"#CHIP {self.mcu.currentText()}, {self.freq.currentText()}\n"
            if self.expl.isChecked():
                s += "#OPTION EXPLICIT\n"
            s += (f"' PLL reference: M={self.pllm.value()} N={self.plln.value()} "
                  f"P={self.pllp.currentText()} Q={self.pllq.value()}\n")
            s += (f"' Prescalers: HPRE={self.hpre.currentText()} "
                  f"PPRE1={self.ppre1.currentText()} PPRE2={self.ppre2.currentText()} "
                  f"latency={self.latency.value()}\n")
            return s

    class SnippetDialog(QDialog):
        PINS = [f"P{p}{i}" for p in "ABC" for i in range(16)]
        FORMS = {
            "LCD": [("LCD_RS", "P"), ("LCD_EN", "P"), ("LCD_D4", "P"),
                    ("LCD_D5", "P"), ("LCD_D6", "P"), ("LCD_D7", "P")],
            "GLCD KS0108": [("GLCD_RS", "P"), ("GLCD_RW", "P"), ("GLCD_EN", "P"),
                            ("GLCD_CS1", "P"), ("GLCD_CS2", "P")] +
                           [(f"GLCD_D{i}", "P") for i in range(8)],
            "GLCD ST7920 serial": [("GLCD_CS", "P"), ("GLCD_CLK", "P"), ("GLCD_DAT", "P")],
            "KEYPAD": [(f"KEYPAD_R{i}", "P") for i in range(1, 5)] +
                      [(f"KEYPAD_C{i}", "P") for i in range(1, 5)],
            "STEPPER 4-coil": [("STEPPER_A", "P"), ("STEPPER_B", "P"),
                               ("STEPPER_C", "P"), ("STEPPER_D", "P")],
            "STEPPER driver": [("STEP_PIN", "P"), ("DIR_PIN", "P")],
            "ADC": [("channel", "A")],
            "UART": [("instance", "U")],
            "SPI": [("instance", "S")],
            "I2C": [("instance", "I")],
            "PWM": [("timer", "T")],
            "SERVO": [("pin", "T")],
            "INTERRUPT": [("pin", "P")],
            "PID": [("feedback (PV)", "A"), ("setpoint (SP)", "A"),
                    ("Kp pot", "A"), ("Ki pot", "A"), ("Kd pot", "A")],
            "MODBUSRTU master": [("MODBUS_DE", "P"), ("MODBUS_RE", "P")],
            "MODBUSRTU slave": [("MODBUS_DE", "P"), ("MODBUS_RE", "P")],
            "LED": [("LED1", "P"), ("LED2", "P"), ("LED3", "P"), ("LED4", "P")],
            "SWITCH": [("SW1", "P"), ("SW2", "P"), ("SW3", "P"), ("SW4", "P")],
            "RTC": [],
            "EP": [],
            "WATCHDOG": [],
            "LEDMATRIX": [],
            "SEVENSEG": [],
        }
        def __init__(self, parent, kind, chip, used):
            super().__init__(parent)
            self.kind = kind
            self.chip = chip
            self.used = used
            self.setWindowTitle(f"Insert {kind}")
            lay = QVBoxLayout(self)
            g = QGroupBox("Configuration")
            f = QFormLayout(g)
            self.w = {}
            m = MCUS.get(chip, MCUS["STM32F103C8"])
            tmap = timer_pin_map(m)
            claimed = set()
            for label, ty in self.FORMS.get(kind, []):
                cb = QComboBox()
                if ty == "P":
                    for p in self.PINS:
                        blocked = p in used or p in claimed or p in ("PA9", "PA10")
                        suffix = ""
                        if p in ("PA9", "PA10"):
                            suffix = " [USART1 TX/RX]"
                        elif p in used:
                            suffix = " [IN USE]"
                        elif p in claimed:
                            suffix = " [taken above]"
                        cb.addItem(p + suffix)
                        if blocked:
                            cb.model().item(cb.count() - 1).setEnabled(False)
                    for i in range(cb.count()):
                        if cb.model().item(i).isEnabled():
                            cb.setCurrentIndex(i); claimed.add(self.PINS[i]); break
                elif ty == "A":
                    for ch in range(16):
                        pp, pn = ADC_PINS[ch]
                        pin = f"P{pp}{pn}"
                        blocked = pin in used or pin in claimed
                        suffix = ""
                        if pin in used:
                            suffix = " [IN USE]"
                        elif pin in claimed:
                            suffix = " [taken above]"
                        cb.addItem(f"ADC1_IN{ch} [{pin}]" + suffix)
                        if blocked:
                            cb.model().item(cb.count() - 1).setEnabled(False)
                    for i in range(cb.count()):
                        if cb.model().item(i).isEnabled():
                            cb.setCurrentIndex(i)
                            pp, pn = ADC_PINS[i]; claimed.add(f"P{pp}{pn}"); break
                elif ty == "U":
                    cb.addItems(list(m.uarts))
                elif ty == "S":
                    cb.addItems(list(m.spis))
                elif ty == "I":
                    cb.addItems(list(m.i2cs))
                elif ty == "T":
                    if kind == "SERVO":
                        avail = [p for p in sorted(tmap.keys()) if p not in used]
                        cb.addItems(avail or sorted(tmap.keys()))
                    else:
                        cb.addItems(list(m.timers))
                f.addRow(label, cb)
                self.w[label] = cb
            lay.addWidget(g)
            if kind.startswith("STEPPER"):
                self.mode = QComboBox()
                self.mode.addItems(["FULL", "HALF", "MICRO"])
                self.micro = QSpinBox()
                self.micro.setRange(1, 256)
                self.micro.setValue(16)
                f2 = QFormLayout()
                f2.addRow("Mode", self.mode)
                f2.addRow("Microsteps", self.micro)
                lay.addLayout(f2)
            if kind == "INTERRUPT":
                self.prio = QSpinBox()
                self.prio.setRange(0, 15)
                self.prio.setValue(5)
                f3 = QFormLayout()
                f3.addRow("Priority", self.prio)
                lay.addLayout(f3)
            if kind == "WATCHDOG":
                mcu = MCUS.get(chip, MCUS["STM32F103C8"])
                tick_us = 1600 if mcu.cpu == "cortex-m3" else 2000
                maxms = (0xFFF * tick_us) // 1000
                self.ms = QSpinBox()
                self.ms.setRange(1, maxms)
                self.ms.setValue(min(2000, maxms))
                f4 = QFormLayout()
                f4.addRow("Timeout ms", self.ms)
                lay.addLayout(f4)
                wn = QLabel(f"IWDG on this target: 1..{maxms} ms "
                            f"({tick_us} us per tick, LSI nominal).")
                wn.setStyleSheet("color:#FFB74D;")
                lay.addWidget(wn)
            # ---- I1: ADC input filter, offered for ADC and PID snippets ----
            if kind in ("ADC", "PID"):
                gf = QGroupBox("ADC Input Filter")
                ff = QFormLayout(gf)
                self.filter_type = QComboBox()
                self.filter_type.addItems(["NONE", "EMA", "SMA"])
                self.filter_type.setCurrentText("EMA" if kind == "PID" else "NONE")
                self.filter_type.currentTextChanged.connect(self._update_filter_ui)
                self.ema_alpha = QDoubleSpinBox()
                self.ema_alpha.setRange(0.01, 1.0)
                self.ema_alpha.setDecimals(2)
                self.ema_alpha.setValue(0.10)
                self.ema_alpha.setSingleStep(0.05)
                self.sma_window = QSpinBox()
                self.sma_window.setRange(2, 32)
                self.sma_window.setValue(8)
                ff.addRow("Filter type", self.filter_type)
                ff.addRow("EMA alpha", self.ema_alpha)
                ff.addRow("SMA window", self.sma_window)
                lay.addWidget(gf)
                fn = QLabel("EMA: less lag, moderate smoothing (alpha 0.01-1.0)\n"
                            "SMA: more lag, heavy smoothing (window 2-32 samples)\n"
                            "NONE: raw ADC, no filtering")
                fn.setStyleSheet("color:#FFB74D;")
                lay.addWidget(fn)
                self._update_filter_ui(self.filter_type.currentText())
            # ---- I2: input pull configuration for the SWITCH snippet ----
            if kind == "SWITCH":
                gp = QGroupBox("Input Pull Configuration")
                fp = QFormLayout(gp)
                self.pull_type = QComboBox()
                self.pull_type.addItems(["PULL_UP", "PULL_DOWN", "NONE"])
                self.pull_type.setCurrentText("PULL_UP")
                fp.addRow("Pull resistor", self.pull_type)
                lay.addWidget(gp)
                pn = QLabel("PULL_UP: idle high, switch to GND (most common)\n"
                            "PULL_DOWN: idle low, switch to VCC\n"
                            "NONE: floating — requires an external resistor")
                pn.setStyleSheet("color:#FFB74D;")
                lay.addWidget(pn)
            if kind == "PID":
                gsrc = QGroupBox("Gain source and output actuator")
                fsrc = QFormLayout(gsrc)
                self.gain_pots = QCheckBox("Read Kp/Ki/Kd from potentiometers")
                self.gain_pots.setChecked(True)
                self.gain_pots.toggled.connect(self._update_gain_ui)
                self.kp_max = QDoubleSpinBox(); self.kp_max.setRange(0.1, 1000.0)
                self.kp_max.setDecimals(2); self.kp_max.setValue(10.0)
                self.ki_max = QDoubleSpinBox(); self.ki_max.setRange(0.1, 1000.0)
                self.ki_max.setDecimals(2); self.ki_max.setValue(5.0)
                self.kd_max = QDoubleSpinBox(); self.kd_max.setRange(0.1, 1000.0)
                self.kd_max.setDecimals(2); self.kd_max.setValue(5.0)
                self.out_pwm = QCheckBox("Drive output to PWM (no DAC on these targets)")
                self.out_pwm.setChecked(True)
                self.out_tim = QComboBox(); self.out_tim.addItems(list(m.timers))
                self.out_ch = QSpinBox(); self.out_ch.setRange(1, 4); self.out_ch.setValue(1)
                self.pwm_hz = QSpinBox(); self.pwm_hz.setRange(1, 100000); self.pwm_hz.setValue(1000)
                self.sample_ms = QSpinBox(); self.sample_ms.setRange(1, 10000); self.sample_ms.setValue(50)
                self.out_pin_lbl = QLabel("")
                fsrc.addRow("", self.gain_pots)
                fsrc.addRow("Kp pot full-scale", self.kp_max)
                fsrc.addRow("Ki pot full-scale", self.ki_max)
                fsrc.addRow("Kd pot full-scale", self.kd_max)
                fsrc.addRow("", self.out_pwm)
                fsrc.addRow("PWM timer", self.out_tim)
                fsrc.addRow("PWM channel", self.out_ch)
                fsrc.addRow("PWM Hz", self.pwm_hz)
                fsrc.addRow("Sample time ms", self.sample_ms)
                fsrc.addRow("", self.out_pin_lbl)
                lay.addWidget(gsrc)
                def _upd_out_pin():
                    pin = _pwm_pin(m, self.out_tim.currentText(), self.out_ch.value())
                    self.out_pin_lbl.setText(f"Output pin: {pin or '(invalid timer/channel)'}")
                self.out_tim.currentTextChanged.connect(lambda _: _upd_out_pin())
                self.out_ch.valueChanged.connect(lambda _: _upd_out_pin())
                self.out_pwm.toggled.connect(lambda on: (self.out_tim.setEnabled(on),
                    self.out_ch.setEnabled(on), self.pwm_hz.setEnabled(on), _upd_out_pin()))
                _upd_out_pin()
                gp = QGroupBox("Gains")
                fg = QFormLayout(gp)
                self.kp = QDoubleSpinBox(); self.kp.setRange(0.0, 1000.0)
                self.kp.setDecimals(4); self.kp.setValue(2.0)
                self.ki = QDoubleSpinBox(); self.ki.setRange(0.0, 1000.0)
                self.ki.setDecimals(4); self.ki.setValue(0.1)
                self.kd = QDoubleSpinBox(); self.kd.setRange(0.0, 1000.0)
                self.kd.setDecimals(4); self.kd.setValue(0.05)
                self.sp = QDoubleSpinBox(); self.sp.setRange(0.0, 100.0)
                self.sp.setDecimals(2); self.sp.setValue(50.0)
                self.man = QCheckBox("Start in MAN (safe commissioning)")
                self.man.setChecked(True)
                self.manout = QDoubleSpinBox(); self.manout.setRange(0.0, 100.0)
                self.manout.setDecimals(1); self.manout.setValue(0.0)
                fg.addRow("Kp", self.kp)
                fg.addRow("Ki", self.ki)
                fg.addRow("Kd", self.kd)
                fg.addRow("Setpoint %", self.sp)
                fg.addRow("", self.man)
                fg.addRow("Manual out %", self.manout)
                lay.addWidget(gp)
                gz = QGroupBox("Ziegler-Nichols Autotune (optional)")
                fz = QFormLayout(gz)
                self.zn = QCheckBox("Enable ZN autotune at startup")
                self.zn.setChecked(False)
                self.zn_amp = QDoubleSpinBox()
                self.zn_amp.setRange(1.0, 100.0)
                self.zn_amp.setDecimals(1)
                self.zn_amp.setValue(25.0)
                self.zn_amp.setSingleStep(5.0)
                fz.addRow("", self.zn)
                fz.addRow("Relay amplitude %", self.zn_amp)
                lay.addWidget(gz)
            if kind.startswith("MODBUSRTU"):
                gb = QGroupBox("RS-485 / ModbusRTU — USART1 only")
                fm = QFormLayout(gb)
                self.mb_baud = QComboBox()
                self.mb_baud.addItems(["1200", "2400", "4800", "9600",
                                       "19200", "38400", "57600", "115200"])
                self.mb_baud.setCurrentText("19200")
                self.mb_tmo = QSpinBox()
                self.mb_tmo.setRange(1, 60000)
                self.mb_tmo.setValue(1000)
                self.mb_retry = QSpinBox()
                self.mb_retry.setRange(0, 10)
                self.mb_retry.setValue(3)
                self.mb_tie = QCheckBox("Tie DE to /RE (single-pin half-duplex)")
                self.mb_tie.setChecked(True)
                self.mb_id = QSpinBox()
                self.mb_id.setRange(1, 247)
                self.mb_id.setValue(1)
                self.mb_reg = QSpinBox()
                self.mb_reg.setRange(0, 31)
                self.mb_reg.setValue(0)
                self.mb_qty = QSpinBox()
                self.mb_qty.setRange(1, 32)
                self.mb_qty.setValue(4)
                fm.addRow("Baud", self.mb_baud)
                fm.addRow("Timeout ms", self.mb_tmo)
                fm.addRow("Retries", self.mb_retry)
                fm.addRow("", self.mb_tie)
                if kind.endswith("slave"):
                    fm.addRow("Slave address", self.mb_id)
                    fm.addRow("Callback reg", self.mb_reg)
                else:
                    fm.addRow("Register", self.mb_reg)
                    fm.addRow("Quantity", self.mb_qty)
                lay.addWidget(gb)
                hint = QLabel("DE asserts before the first byte and releases on TC,\n"
                              "never on TXE — TXE truncates the CRC byte.")
                hint.setStyleSheet("color:#FFB74D;")
                lay.addWidget(hint)
            if kind == "PID" and hasattr(self, "gain_pots"):
                self._update_gain_ui(self.gain_pots.isChecked())
            self.warn = QLabel("")
            self.warn.setStyleSheet("color:#FF5252;")
            lay.addWidget(self.warn)
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.accepted.connect(self._check)
            bb.rejected.connect(self.reject)
            lay.addWidget(bb)
        def _update_gain_ui(self, on):
            for k in ("Kp pot", "Ki pot", "Kd pot"):
                if k in self.w:
                    self.w[k].setEnabled(on)
            for w in (getattr(self, "kp_max", None), getattr(self, "ki_max", None),
                      getattr(self, "kd_max", None)):
                if w is not None:
                    w.setEnabled(on)

        def _update_filter_ui(self, filter_type):
            if hasattr(self, "ema_alpha"):
                self.ema_alpha.setEnabled(filter_type == "EMA")
            if hasattr(self, "sma_window"):
                self.sma_window.setEnabled(filter_type == "SMA")
        def _filter_suffix(self):
            """Build the ReadAd12 filter argument suffix."""
            if not hasattr(self, "filter_type"):
                return ""
            ft = self.filter_type.currentText()
            if ft == "EMA":
                return f", EMA, {self.ema_alpha.value()}"
            if ft == "SMA":
                return f", SMA, {self.sma_window.value()}"
            return ", NONE"
        def _vals(self):
            return {k: w.currentText().split(" ")[0]
                    for k, w in self.w.items() if w.isEnabled()}
        def _check(self):
            v = self._vals()
            pins = [x for x in v.values() if PIN_RE.match(x)]
            if self.kind.startswith("MODBUSRTU") and self.mb_tie.isChecked():
                if v.get("MODBUS_DE") and v.get("MODBUS_RE") == v.get("MODBUS_DE"):
                    pins = [v["MODBUS_DE"]]
            for key, val in v.items():
                mm = ADC_RE.match(val)
                if mm:
                    ch = int(mm.group(2))
                    if ch in ADC_PINS:
                        pp, pn = ADC_PINS[ch]
                        pins.append(f"P{pp}{pn}")
            if self.kind == "PID" and hasattr(self, "out_pwm") and self.out_pwm.isChecked():
                _op = _pwm_pin(MCUS.get(self.chip, MCUS["STM32F103C8"]),
                               self.out_tim.currentText(), self.out_ch.value())
                if _op:
                    pins.append(_op)
            dup = [p for p in set(pins) if pins.count(p) > 1]
            conflict = [p for p in pins if p in self.used]
            reserved = [p for p in pins if p in ("PA9", "PA10")]
            if reserved:
                self.warn.setText(f"PA9/PA10 are USART1 TX/RX: {', '.join(sorted(set(reserved)))}")
                return
            if dup:
                self.warn.setText(f"Pin conflict inside snippet: {', '.join(sorted(dup))}")
                return
            if conflict:
                self.warn.setText(f"Already used elsewhere: {', '.join(sorted(set(conflict)))}")
                return
            self.accept()
        def code(self):
            v = self._vals()
            k = self.kind
            if k in ("LCD", "GLCD KS0108", "GLCD ST7920 serial", "KEYPAD",
                     "STEPPER 4-coil", "STEPPER driver"):
                s = f"' --- {k} ---\n"
                for name, val in v.items():
                    s += f"#DEFINE {name} {val}\n"
                if k == "LCD":
                    s += '\nCLS\nLOCATE 0,0\nPRINT "MCUBASIC32"\n'
                elif k.startswith("GLCD"):
                    s += '\nGLCDCLS\nGLCDLOCATE 0,0\nGLCDPRINT "MCUBASIC32"\n'
                elif k == "KEYPAD":
                    s += '\nDIM key AS BYTE\nkey = KEYPADREAD()\n'
                elif k.startswith("STEPPER"):
                    mode = self.mode.currentText() if hasattr(self, "mode") else "FULL"
                    if mode == "MICRO":
                        s += "#DEFINE STEPPER_MODE MICRO\n"
                        s += f"#DEFINE STEPPER_MICROSTEPS {self.micro.value()}\n"
                    s += f"\nSTEPMODE {mode}\nSTEPCW 200, 5\nSTEPCCW 330, 5\nSTEPHOLD\n"
                return s
            if k.startswith("MODBUSRTU"):
                de = v.get("MODBUS_DE", "PA6")
                re_ = de if self.mb_tie.isChecked() else v.get("MODBUS_RE", de)
                baud = self.mb_baud.currentText()
                s = f"' --- {k} — RS-485 on USART1 ---\n"
                s += f"#DEFINE MODBUS_DE {de}\n"
                s += f"#DEFINE MODBUS_RE {re_}\n"
                s += f"#DEFINE MODBUS_BAUD {baud}\n"
                s += f"#DEFINE MODBUS_TIMEOUT_MS {self.mb_tmo.value()}\n"
                s += f"#DEFINE MODBUS_RETRIES {self.mb_retry.value()}\n"
                s += f"\nUARTINIT USART1, {baud}\n"
                reg = self.mb_reg.value()
                if k.endswith("slave"):
                    s += f"MODBUSRTUSLAVE {self.mb_id.value()}\n"
                    s += "SUB on_mb_write\n    TOGGLE PC13\nEND SUB\n"
                    s += f"MODBUSRTUONREQUEST {reg}, on_mb_write\n"
                else:
                    s += "DIM mbval AS WORD\n"
                    s += "DIM mberr AS BYTE\n"
                    s += f"MODBUSRTUSEND 1, {reg}, 500\n"
                    s += f"MODBUSRTURECV 1, {reg}, mbval, {self.mb_qty.value()}\n"
                    s += "mberr = MODBUSRTUERROR\n"
                return s
            if k == "ADC":
                ch = v.get('channel', 'ADC1_IN0')
                fs = self._filter_suffix()
                return (f"DIM sensor AS FLOAT\n"
                        f"sensor = ReadAd12({ch}, 0.0, 100.0{fs})\n")
            if k == "UART":
                return f"UARTINIT {v.get('instance','USART1')}, 115200\n"
            if k == "SPI":
                return f"SPIINIT {v.get('instance','SPI1')}, 0, 1\n"
            if k == "I2C":
                return f"I2CINIT {v.get('instance','I2C1')}, 100\n"
            if k == "PWM":
                t = v.get("timer", "TIM2")
                return f"PWMINIT {t}, 1, 1000\nPWMSET {t}, 1, 500\n"
            if k == "SERVO":
                return f"SERVO {v.get('pin','PA8')}, 90\n"
            if k == "INTERRUPT":
                pin = v.get("pin", "PB13")
                prio = self.prio.value() if hasattr(self, "prio") else 5
                return (f"DIR {pin} IN PULL_UP\n"
                        f"SUB on_irq\n    TOGGLE PC13\nEND SUB\n\n"
                        f"ON INTERRUPT {pin} CALL on_irq PRIORITY {prio}\n"
                        f"ENABLE INTERRUPTS\n")
            if k == "PID":
                v = self._vals()
                pv_ch = v.get("feedback (PV)", "ADC1_IN7")
                sp_ch = v.get("setpoint (SP)", "ADC1_IN6")
                fs = self._filter_suffix()
                pots = hasattr(self, "gain_pots") and self.gain_pots.isChecked()
                zn = hasattr(self, "zn") and self.zn.isChecked()
                live_gains = pots and not zn
                kp_ch = v.get("Kp pot", "ADC1_IN13")
                ki_ch = v.get("Ki pot", "ADC1_IN14")
                kd_ch = v.get("Kd pot", "ADC1_IN15")
                kpm = self.kp_max.value() if pots else self.kp.value()
                kim = self.ki_max.value() if pots else self.ki.value()
                kdm = self.kd_max.value() if pots else self.kd.value()
                pwm = hasattr(self, "out_pwm") and self.out_pwm.isChecked()
                tim = self.out_tim.currentText() if pwm else "TIM2"
                ch = self.out_ch.value() if pwm else 1
                hz = self.pwm_hz.value() if pwm else 1000
                dt = self.sample_ms.value() if hasattr(self, "sample_ms") else 50
                rd = lambda chx, hi: f"ReadAd12({chx}, 0.0, {hi}{fs})"
                s = ("' --- PID: 5 analog inputs + PWM actuator, all pins pre-assigned ---\n"
                     "DIM kp AS FLOAT\nDIM ki AS FLOAT\nDIM kd AS FLOAT\n"
                     "DIM sp AS FLOAT\nDIM pv AS FLOAT\nDIM out AS FLOAT\n")
                if pwm:
                    s += f"PWMINIT {tim}, {ch}, {hz}\n"
                s += f"pv = {rd(pv_ch, '100.0')}\n"
                s += f"sp = {rd(sp_ch, '100.0')}\n"
                if pots:
                    s += f"kp = {rd(kp_ch, kpm)}\n"
                    s += f"ki = {rd(ki_ch, kim)}\n"
                    s += f"kd = {rd(kd_ch, kdm)}\n"
                else:
                    s += f"kp = {kpm}\nki = {kim}\nkd = {kdm}\n"
                s += "PIDSETUP kp, ki, kd, sp, pv\n"
                if self.man.isChecked():
                    s += "PIDMAN\n" + f"PIDMANOUT {self.manout.value()}\n"
                else:
                    s += "PIDAUTO\n"
                if zn:
                    s += (f"\n' --- ZN autotune: relay amplitude {self.zn_amp.value()}% ---\n"
                          f"PIDAUTOTUNE {self.zn_amp.value()}\n"
                          "DIM tstat AS BYTE\ntstat = 0\nDO\n")
                    s += f"    pv = {rd(pv_ch, '100.0')}\n"
                    s += "    PIDPV pv\n    PIDCOMPUTE\n    out = PIDOUTPUT\n"
                    if pwm:
                        s += f"    PWMSET {tim}, {ch}, out * 10\n"
                    s += "    tstat = PIDTUNED\n"
                    s += f"    WAIT {dt} MS\nLOOP UNTIL tstat > 0\n"
                    s += ("IF tstat = 1 THEN\n"
                          "    kp = PIDTUNEKP\n    ki = PIDTUNEKI\n    kd = PIDTUNEKD\n"
                          "    PIDGAINS kp, ki, kd\n    PIDAUTO\n"
                          '    SERPRINT "autotune complete"\n'
                          "ELSE\n"
                          '    SERPRINT "autotune failed"\nEND IF\n')
                s += "\n' --- control loop: every analog input refreshed ---\nDO\n"
                s += f"    pv = {rd(pv_ch, '100.0')}\n"
                s += f"    sp = {rd(sp_ch, '100.0')}\n"
                s += "    PIDSP sp\n"
                if live_gains:
                    s += f"    kp = {rd(kp_ch, kpm)}\n"
                    s += f"    ki = {rd(ki_ch, kim)}\n"
                    s += f"    kd = {rd(kd_ch, kdm)}\n"
                    s += "    PIDGAINS kp, ki, kd\n"
                s += "    PIDPV pv\n    PIDCOMPUTE\n    out = PIDOUTPUT\n"
                if pwm:
                    s += f"    PWMSET {tim}, {ch}, out * 10   ' 0-100% -> 0-1000 permille\n"
                s += f"    WAIT {dt} MS\nLOOP\n"
                return s
            if k == "LED":
                s = ""
                for name, val in v.items():
                    s += f"#DEFINE {name} {val}\n"
                for name in v:
                    s += f"SET {name} OFF\n"
                return s
            if k == "SWITCH":
                pull = self.pull_type.currentText() if hasattr(self, "pull_type") else "PULL_UP"
                s = ""
                for name, val in v.items():
                    s += f"#DEFINE {name} {val}\n"
                for name in v:
                    s += f"DIR {name} IN {pull}\n"
                return s
            if k == "RTC":
                return ("DIM h AS BYTE\nDIM m AS BYTE\nDIM s AS BYTE\n"
                        "DIM d AS BYTE\nDIM mo AS BYTE\nDIM y AS BYTE\n"
                        "RTC_SET_TIME 12, 0, 0\n"
                        "RTC_SET_DATE 11, 12, 26\n"
                        "RTC_GET_TIME h, m, s\n"
                        "d = _day\nmo = _month\ny = _year\n")
            if k == "EP":
                return ("DIM boot AS BYTE\nEPRead 0, boot\n"
                        "boot = boot + 1\nEPWrite 0, boot\nEPFLUSH\n")
            if k == "WATCHDOG":
                ms = self.ms.value() if hasattr(self, "ms") else 2000
                return f"WATCHDOG_ENABLE {ms}\n' in your loop:\nWATCHDOG_FEED\n"
            if k == "LEDMATRIX":
                return "LEDMATRIX 0, 0, 1\nLEDMATRIX 3, 4, 1\n"
            if k == "SEVENSEG":
                return "SEVENSEG 0, 1\nSEVENSEG 1, 2\nSEVENSEG 2, 3\nSEVENSEG 3, 4\n"
            return ""

    class LiveMonitor(QDialog):
        adcChanged = Signal(int, int)
        def __init__(self, parent):
            super().__init__(parent)
            self.setWindowTitle("Live Monitor — ADC injection")
            self.resize(470, 460)
            lay = QVBoxLayout(self)
            note = QLabel("Values apply on the next Translate (F5), not during a running sim.")
            note.setStyleSheet("color:#FFB74D;")
            lay.addWidget(note)
            sc = QScrollArea()
            inner = QWidget()
            f = QFormLayout(inner)
            self.sl = {}
            for ch in range(16):
                pp, pn = ADC_PINS[ch]
                s = QSlider(Qt.Horizontal)
                s.setRange(0, 4095)
                s.setValue(2048)
                lb = QLabel("2048 (1.650 V)")
                s.valueChanged.connect(lambda v, l=lb: l.setText(f"{v} ({v/4095*3.3:.3f} V)"))
                s.valueChanged.connect(lambda v, c=ch: self.adcChanged.emit(c, v))
                row = QWidget()
                rl = QHBoxLayout(row)
                rl.addWidget(s)
                rl.addWidget(lb)
                f.addRow(f"ADC1_IN{ch} (P{pp}{pn})", row)
                self.sl[ch] = s
            sc.setWidget(inner)
            sc.setWidgetResizable(True)
            lay.addWidget(sc)
            b = QPushButton("Close")
            b.clicked.connect(self.close)
            lay.addWidget(b)

    class BootloaderDialog(QDialog):
        def __init__(self, parent):
            super().__init__(parent)
            self.setWindowTitle("Bootloader sketch")
            lay = QVBoxLayout(self)
            f = QFormLayout()
            self.kind = QComboBox()
            self.kind.addItems(["Serial", "DFU", "HID"])
            self.timeout = QSpinBox()
            self.timeout.setRange(1, 60)
            self.timeout.setValue(5)
            self.start = QLineEdit("0x08002000")
            f.addRow("Type", self.kind)
            f.addRow("Timeout s", self.timeout)
            f.addRow("App start", self.start)
            lay.addLayout(f)
            note = QLabel("Emits a sketch only. No bootloader is generated or linked.")
            note.setStyleSheet("color:#FFB74D;")
            lay.addWidget(note)
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.accepted.connect(self.accept)
            bb.rejected.connect(self.reject)
            lay.addWidget(bb)
        def code(self):
            return (f"' Bootloader sketch — {self.kind.currentText()}\n"
                    f"' timeout {self.timeout.value()}s, app at {self.start.text()}\n"
                    f"' Reserve flash: set linker FLASH ORIGIN to {self.start.text()}\n"
                    f"#DEFINE BOOT_TIMEOUT {self.timeout.value()}\n")

    class ShortcutDialog(QDialog):
        def __init__(self, parent):
            super().__init__(parent)
            self.setWindowTitle("Keyboard Shortcuts")
            self.resize(470, 640)
            lay = QVBoxLayout(self)
            tree = QTreeWidget()
            tree.setHeaderLabels(["Menu / Action", "Shortcut"])
            groups = {}
            for menu, action, key in SHORTCUTS:
                if menu not in groups:
                    groups[menu] = QTreeWidgetItem(tree, [menu])
                it = QTreeWidgetItem(groups[menu], [action, key])
                it.setTextAlignment(1, Qt.AlignLeft)
            tree.expandAll()
            tree.resizeColumnToContents(0)
            lay.addWidget(tree)
            b = QPushButton("Close")
            b.clicked.connect(self.close)
            lay.addWidget(b)

    class IDE(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("MCUBASIC32 v9.60 — PID Live-Tuning Integrity")
            self.resize(1720, 1040)
            self.file = None
            self.chip = "STM32F411CE"
            self.mhz = 100
            self.theme = "Dark Classic"
            self.tools = {"arm-none-eabi-gcc": "arm-none-eabi-gcc",
                          "st-flash": "st-flash", "renode": "renode"}
            self.bd = tempfile.mkdtemp(prefix="mcb32_v960_")
            self.thread = None
            self.monitor = None
            self.shortcuts_dlg = None
            self._pending_adc = {}
            self._pending_key = None
            self._last_find = ""
            self._ui()
            self._menu()
            self._status()
            self._theme()
            self._load_settings()
            self.ed.setPlainText(DEMO)
        def _ui(self):
            cw = QWidget()
            self.setCentralWidget(cw)
            lay = QVBoxLayout(cw)
            tb = QToolBar()
            tb.setMovable(False)
            self.addToolBar(tb)
            for lbl, fn, tip in (
                    ("New", self._new, "New (Ctrl+N)"),
                    ("Open", self._open, "Open (Ctrl+O)"),
                    ("Save", self._save_file, "Save (Ctrl+S)"),
                    ("Translate", self._translate, "Translate to C (F5)"),
                    ("Build", self._build, "Build ELF/BIN/HEX (F6)"),
                    ("Simulate", self._sim, "Run simulation (F7)"),
                    ("Stop", self._stop, "Stop simulation (F8)"),
                    ("Flash", self._flash, "Flash via ST-Link (F9)"),
                    ("Renode", self._renode, "Run Renode (F10)")):
                a = QAction(lbl, self)
                a.setToolTip(tip)
                a.triggered.connect(fn)
                tb.addAction(a)
            main = QSplitter(Qt.Horizontal)
            lay.addWidget(main)
            self.tree = QTreeWidget()
            self.tree.setHeaderLabels(["Project"])
            self.tree.setMaximumWidth(200)
            self.tree.itemDoubleClicked.connect(self._tree_open)
            main.addWidget(self.tree)
            left = QSplitter(Qt.Vertical)
            self.ed = Editor(self.theme)
            self.hl = Highlighter(self.ed.document(), self.theme)
            left.addWidget(self.ed)
            self.tabs = QTabWidget()
            self.log = QPlainTextEdit()
            self.log.setReadOnly(True)
            self.log.setFont(QFont("Monospace", 9))
            self.tabs.addTab(self.log, "Output")
            self.cview = QPlainTextEdit()
            self.cview.setReadOnly(True)
            self.cview.setFont(QFont("Monospace", 9))
            self.tabs.addTab(self.cview, "Generated C")
            self.errs = QListWidget()
            self.errs.setFont(QFont("Monospace", 9))
            self.errs.itemDoubleClicked.connect(self._err_jump)
            self.tabs.addTab(self.errs, "Errors")
            self.pinmap = QPlainTextEdit()
            self.pinmap.setReadOnly(True)
            self.pinmap.setFont(QFont("Monospace", 9))
            self.tabs.addTab(self.pinmap, "Pin Map")
            left.addWidget(self.tabs)
            left.setSizes([640, 330])
            main.addWidget(left)
            right = QSplitter(Qt.Vertical)
            top = QWidget()
            tl = QVBoxLayout(top)
            tl.addWidget(QLabel("LCD 16x2"))
            self.lcd = LCDWidget()
            tl.addWidget(self.lcd)
            tl.addWidget(QLabel("GLCD 128x64"))
            self.glcd = GLCDWidget()
            tl.addWidget(self.glcd)
            row = QHBoxLayout()
            c1 = QVBoxLayout(); c1.addWidget(QLabel("Stepper"))
            self.step = StepperWidget(); c1.addWidget(self.step)
            c2 = QVBoxLayout(); c2.addWidget(QLabel("Servo"))
            self.servo = ServoWidget(); c2.addWidget(self.servo)
            c3 = QVBoxLayout(); c3.addWidget(QLabel("LED Matrix"))
            self.ledm = LEDMatrixWidget(); c3.addWidget(self.ledm)
            c4 = QVBoxLayout(); c4.addWidget(QLabel("7-Segment"))
            self.seg = SevenSegWidget(); c4.addWidget(self.seg)
            c5 = QVBoxLayout(); c5.addWidget(QLabel("Keypad"))
            self.keypad = KeypadWidget(); c5.addWidget(self.keypad)
            self.keypad.pressed.connect(self._keypad_press)
            for c in (c1, c2, c3, c4, c5):
                row.addLayout(c)
            tl.addLayout(row)
            right.addWidget(top)
            bot = QTabWidget()
            self.term = Terminal()
            bot.addTab(self.term, "UART")
            self.modbus = ModbusWidget()
            bot.addTab(self.modbus, "Modbus / RS-485")
            self.scope = ScopeWidget()
            bot.addTab(self.scope, "Oscilloscope")
            self.logic = LogicWidget()
            bot.addTab(self.logic, "Logic Analyzer")
            right.addWidget(bot)
            right.setSizes([620, 240])
            main.addWidget(right)
            main.setSizes([200, 940, 560])
            self.rightbot = bot
        def _act(self, menu, text, slot, key=None):
            a = QAction(text, self)
            if key:
                a.setShortcut(QKeySequence(key))
                a.setShortcutContext(Qt.ApplicationShortcut)
            a.triggered.connect(slot)
            menu.addAction(a)
            return a
        def _menu(self):
            mb = self.menuBar()
            fm = mb.addMenu("&File")
            self._act(fm, "New", self._new, "Ctrl+N")
            self._act(fm, "Open", self._open, "Ctrl+O")
            self._act(fm, "Save", self._save_file, "Ctrl+S")
            self._act(fm, "Save As", self._saveas, "Ctrl+Shift+S")
            fm.addSeparator()
            self._act(fm, "Export HEX", self._export_hex, "Ctrl+E")
            self._act(fm, "Export ASM", self._export_asm, "Ctrl+Shift+E")
            fm.addSeparator()
            self._act(fm, "Exit", self.close, "Ctrl+Q")
            em = mb.addMenu("&Edit")
            self._act(em, "Undo", self.ed.undo, "Ctrl+Z")
            self._act(em, "Redo", self.ed.redo, "Ctrl+Y")
            em.addSeparator()
            self._act(em, "Cut", self.ed.cut, "Ctrl+X")
            self._act(em, "Copy", self.ed.copy, "Ctrl+C")
            self._act(em, "Paste", self.ed.paste, "Ctrl+V")
            self._act(em, "Select All", self.ed.selectAll, "Ctrl+A")
            em.addSeparator()
            self._act(em, "Find", self._find, "Ctrl+F")
            self._act(em, "Find Next", self._find_next, "F3")
            self._act(em, "Find Previous", self._find_prev, "Shift+F3")
            self._act(em, "Replace", self._replace, "Ctrl+H")
            self._act(em, "Replace All", self._replace_all, "Ctrl+Shift+H")
            em.addSeparator()
            self._act(em, "Go To Line", self._goto_line, "Ctrl+G")
            self._act(em, "Toggle Comment", self._toggle_comment, "Ctrl+/")
            bm = mb.addMenu("&Build")
            self._act(bm, "Translate to C", self._translate, "F5")
            self._act(bm, "Build ELF/BIN/HEX", self._build, "F6")
            bm.addSeparator()
            self._act(bm, "Run Simulation", self._sim, "F7")
            self._act(bm, "Stop Simulation", self._stop, "F8")
            bm.addSeparator()
            self._act(bm, "Flash via ST-Link", self._flash, "F9")
            self._act(bm, "Run Renode", self._renode, "F10")
            bm.addSeparator()
            self._act(bm, "Run Self-Test Suite", self._selftest)
            sm = mb.addMenu("&Simulation")
            self._act(sm, "Start Simulation", self._sim)
            self._act(sm, "Stop Simulation", self._stop)
            sm.addSeparator()
            self._act(sm, "Clear All Displays", self._clear_displays)
            self._act(sm, "Show UART Terminal", lambda: self.rightbot.setCurrentIndex(0))
            self._act(sm, "Show Modbus Monitor", lambda: self.rightbot.setCurrentIndex(1))
            self._act(sm, "Show Oscilloscope", lambda: self.rightbot.setCurrentIndex(2))
            self._act(sm, "Show Logic Analyzer", lambda: self.rightbot.setCurrentIndex(3))
            tm = mb.addMenu("&Target")
            for c in MCUS:
                if c == "STM32F103":
                    continue
                a = QAction(c, self)
                a.triggered.connect(lambda _, x=c: self._setchip(x))
                tm.addAction(a)
            tm.addSeparator()
            self._act(tm, "Configure Chip / PLL...", self._chipdlg)
            sn = mb.addMenu("&Snippets")
            for k in SnippetDialog.FORMS:
                a = QAction(k, self)
                a.triggered.connect(lambda _, x=k: self._snippet(x))
                sn.addAction(a)
            om = mb.addMenu("&Tools")
            self._act(om, "Configure Tools...", self._tooldlg, "Ctrl+Shift+T")
            self._act(om, "Live Monitor...", self._monitor, "Ctrl+M")
            self._act(om, "Bootloader sketch...", self._boot, "Ctrl+Shift+B")
            om.addSeparator()
            self._act(om, "Open Build Directory", self._open_bd)
            vm = mb.addMenu("&View")
            th = vm.addMenu("Theme")
            for t in THEMES:
                a = QAction(t, self)
                a.triggered.connect(lambda _, x=t: self._settheme(x))
                th.addAction(a)
            vm.addSeparator()
            self._act(vm, "Show Output", lambda: self.tabs.setCurrentWidget(self.log))
            self._act(vm, "Show Generated C", lambda: self.tabs.setCurrentWidget(self.cview))
            self._act(vm, "Show Errors", lambda: self.tabs.setCurrentWidget(self.errs))
            self._act(vm, "Show Pin Map", lambda: self.tabs.setCurrentWidget(self.pinmap))
            hm = mb.addMenu("&Help")
            self._act(hm, "About MCUBASIC32", self._about, "F1")
            self._act(hm, "Keyboard Shortcuts", self._shortcut_help, "Ctrl+F1")
            hm.addSeparator()
            self._act(hm, "Language Reference", self._lang_ref)
        def _status(self):
            sb = QStatusBar()
            self.setStatusBar(sb)
            self.prog = QProgressBar()
            self.prog.setMaximumWidth(160)
            self.prog.setVisible(False)
            sb.addWidget(self.prog)
            self.lchip = ClickLabel(f"Target: {self.chip} @ {self.mhz} MHz")
            self.lchip.setToolTip("Click to configure chip / PLL")
            self.lchip.clicked.connect(self._chipdlg)
            self.lsim = ClickLabel("Sim: idle")
            self.lsim.setToolTip("Click to stop the running simulation")
            self.lsim.clicked.connect(self._stop)
            self.lcur = ClickLabel("Ln 1, Col 1")
            self.lcur.setToolTip("Click to go to line (Ctrl+G)")
            self.lcur.clicked.connect(self._goto_line)
            sb.addPermanentWidget(self.lchip)
            sb.addPermanentWidget(self.lsim)
            sb.addPermanentWidget(self.lcur)
            self.ed.cursorPositionChanged.connect(self._cursor)
        def _cursor(self):
            c = self.ed.textCursor()
            self.lcur.setText(f"Ln {c.blockNumber()+1}, Col {c.columnNumber()+1}")
        def _setchip(self, c):
            self.chip = c
            canon = MCUS[c].name
            vals = sorted(SUPPORTED_MHZ.get(canon, SUPPORTED_MHZ.get(c, {MCUS[c].max_mhz})))
            self.mhz = vals[-1]
            self.lchip.setText(f"Target: {c} @ {self.mhz} MHz")
            self._save_settings()
        def _settheme(self, t):
            self.theme = t
            self.ed.theme = t
            self._theme()
            self._save_settings()
        def _theme(self):
            bg, fg, pane, acc = THEMES[self.theme]
            ss = f"QPlainTextEdit{{background:{bg};color:{fg};}}"
            for w in (self.ed, self.log, self.cview, self.pinmap):
                w.setStyleSheet(ss)
            self.hl.theme = self.theme
            self.hl.rebuild()
            self.hl.rehighlight()
            self.ed.area.update()
            self.setStyleSheet(
                f"QMainWindow,QWidget{{background:{pane};color:{fg};}}"
                f"QTabBar::tab{{background:{pane};color:{fg};padding:6px;}}"
                f"QTabBar::tab:selected{{background:{acc};}}"
                f"QToolBar{{background:{pane};}}"
                f"QMenuBar{{background:{pane};color:{fg};}}"
                f"QMenuBar::item:selected{{background:{acc};}}"
                f"QMenu{{background:{pane};color:{fg};}}"
                f"QMenu::item:selected{{background:{acc};}}"
                f"QStatusBar{{background:{pane};color:{fg};}}")
        def _say(self, m):
            self.log.appendPlainText(m)
        def _new(self):
            self.ed.clear()
            self.file = None
            self.tree.clear()
        def _open(self):
            f, _ = QFileDialog.getOpenFileName(self, "Open", "",
                                               "MCUBASIC32 (*.mcb);;All (*)")
            if f:
                try:
                    self.ed.setPlainText(open(f, encoding="utf-8").read())
                except Exception as e:
                    QMessageBox.critical(self, "Open failed", str(e))
                    return
                self.file = f
                self._tree()
                self._detect()
        def _save_file(self):
            if not self.file:
                return self._saveas()
            try:
                open(self.file, "w", encoding="utf-8").write(self.ed.toPlainText())
            except Exception as e:
                QMessageBox.critical(self, "Save failed", str(e))
                return
            self._say(f"Saved {self.file}")
        def _saveas(self):
            f, _ = QFileDialog.getSaveFileName(self, "Save As", "",
                                               "MCUBASIC32 (*.mcb)")
            if f:
                self.file = f
                self._save_file()
                self._tree()
        def _export_hex(self):
            src = os.path.join(self.bd, "firmware.hex")
            if not os.path.exists(src):
                self._say("Build first (F6).")
                return
            d, _ = QFileDialog.getSaveFileName(self, "Export HEX", "", "HEX (*.hex)")
            if d:
                shutil.copy(src, d)
                self._say(f"Exported {d}")
        def _export_asm(self):
            src = os.path.join(self.bd, "firmware.asm")
            if not os.path.exists(src):
                self._say("Build first (F6).")
                return
            d, _ = QFileDialog.getSaveFileName(self, "Export ASM", "", "ASM (*.asm)")
            if d:
                shutil.copy(src, d)
                self._say(f"Exported {d}")
        def _open_bd(self):
            self._say(f"Build directory: {self.bd}")
            try:
                subprocess.Popen(["xdg-open", self.bd])
            except Exception:
                pass
        def _tree(self):
            self.tree.clear()
            if not self.file:
                return
            root = QTreeWidgetItem(self.tree, [os.path.basename(self.file)])
            root.setData(0, Qt.UserRole, self.file)
            d = os.path.dirname(self.file)
            try:
                for fn in sorted(os.listdir(d)):
                    if fn.endswith(".mcb") and fn != os.path.basename(self.file):
                        it = QTreeWidgetItem(root, [fn])
                        it.setData(0, Qt.UserRole, os.path.join(d, fn))
            except OSError:
                pass
            self.tree.expandAll()
        def _tree_open(self, it, _):
            p = it.data(0, Qt.UserRole)
            if p and os.path.exists(p):
                self.ed.setPlainText(open(p, encoding="utf-8").read())
                self.file = p
                self._detect()
        def _detect(self):
            m = re.search(r"#CHIP\s+(\w+)\s*,\s*(\d+)", self.ed.toPlainText(), re.I)
            if m and m.group(1).upper() in MCUS:
                self.chip = m.group(1).upper()
                self.mhz = int(m.group(2))
                self.lchip.setText(f"Target: {self.chip} @ {self.mhz} MHz")
        def _find(self):
            t, ok = QInputDialog.getText(self, "Find", "Text:", text=self._last_find)
            if not ok or not t:
                return
            self._last_find = t
            if not self.ed.find(t):
                c = self.ed.textCursor()
                c.movePosition(QTextCursor.Start)
                self.ed.setTextCursor(c)
                if not self.ed.find(t):
                    self._say(f"Not found: {t}")
        def _find_next(self):
            if not self._last_find:
                return self._find()
            if not self.ed.find(self._last_find):
                c = self.ed.textCursor()
                c.movePosition(QTextCursor.Start)
                self.ed.setTextCursor(c)
                if not self.ed.find(self._last_find):
                    self._say(f"Not found: {self._last_find}")
        def _find_prev(self):
            if not self._last_find:
                return self._find()
            if not self.ed.find(self._last_find, QTextDocument.FindBackward):
                c = self.ed.textCursor()
                c.movePosition(QTextCursor.End)
                self.ed.setTextCursor(c)
                if not self.ed.find(self._last_find, QTextDocument.FindBackward):
                    self._say(f"Not found: {self._last_find}")
        def _replace(self):
            a, ok1 = QInputDialog.getText(self, "Replace", "Find:", text=self._last_find)
            if not ok1 or not a:
                return
            self._last_find = a
            b, ok2 = QInputDialog.getText(self, "Replace", "With:")
            if not ok2:
                return
            c = self.ed.textCursor()
            if c.hasSelection() and c.selectedText() == a:
                c.insertText(b)
                self.ed.setTextCursor(c)
            self._find_next()
        def _replace_all(self):
            a, ok1 = QInputDialog.getText(self, "Replace All", "Find:", text=self._last_find)
            if not ok1 or not a:
                return
            self._last_find = a
            b, ok2 = QInputDialog.getText(self, "Replace All", "With:")
            if not ok2:
                return
            src = self.ed.toPlainText()
            n = src.count(a)
            self.ed.setPlainText(src.replace(a, b))
            self._say(f"Replaced {n} occurrence(s) of '{a}'")
        def _goto_line(self):
            n, ok = QInputDialog.getInt(self, "Go To Line", "Line:",
                                        self.ed.textCursor().blockNumber() + 1,
                                        1, max(1, self.ed.blockCount()))
            if ok:
                c = self.ed.textCursor()
                c.movePosition(QTextCursor.Start)
                c.movePosition(QTextCursor.Down, QTextCursor.MoveAnchor, n - 1)
                self.ed.setTextCursor(c)
                self.ed.setFocus()
        def _toggle_comment(self):
            c = self.ed.textCursor()
            start = c.selectionStart()
            end = c.selectionEnd()
            c.setPosition(start)
            first = c.blockNumber()
            c.setPosition(end)
            last = c.blockNumber()
            c.beginEditBlock()
            for bn in range(first, last + 1):
                blk = self.ed.document().findBlockByNumber(bn)
                cur = QTextCursor(blk)
                cur.movePosition(QTextCursor.StartOfBlock)
                txt = blk.text()
                if txt.lstrip().startswith("'"):
                    idx = txt.index("'")
                    cur.movePosition(QTextCursor.Right, QTextCursor.MoveAnchor, idx)
                    cur.deleteChar()
                else:
                    cur.insertText("' ")
            c.endEditBlock()
            self.ed.setFocus()
        def _chipdlg(self):
            d = ChipDialog(self, self.chip, self.mhz)
            if d.exec():
                self.chip = d.mcu.currentText()
                self.mhz = int(d.freq.currentText())
                self.lchip.setText(f"Target: {self.chip} @ {self.mhz} MHz")
                c = self.ed.textCursor()
                c.movePosition(QTextCursor.Start)
                c.insertText(d.code())
                self.ed.setTextCursor(c)
                self._save_settings()
        def _tooldlg(self):
            d = ToolDialog(self, self.tools)
            if d.exec():
                self.tools = d.values()
                self._save_settings()
        def _boot(self):
            d = BootloaderDialog(self)
            if d.exec():
                self.ed.insertPlainText("\n" + d.code())
        def _about(self):
            QMessageBox.about(
                self, "About MCUBASIC32",
                "<h3>MCUBASIC32 v9.60 &mdash; PID Live-Tuning Integrity</h3><p><b>v9.60:</b> PIDSP and PIDGAINS now reach the feature scan, so a standalone live-tuning program links. Inline ReadAd12 inside PID arguments now configures the ADC. Both commands are tested and documented.</p>"
                "<p>A compiler from MCUBASIC32 to C for STM32F microcontrollers.</p>"
                "<p><b>Targets:</b> STM32F103C8, STM32F401RE, STM32F411RE, STM32F411CE</p>"
                "<p><b>v9.58 was a verification release.</b> "
                "It closes every defect found by static audit of v9.47 through v9.53:</p>"
                "<p>"
                "&bull; V1: F4 input pull emitted invalid C (dropped parenthesis)<br>"
                "&bull; V2: ADC filter symbols duplicated in the simulation build<br>"
                "&bull; V3: four tests asserted text the code generator never emits<br>"
                "&bull; V4: at_compute referenced unconditionally, defined conditionally<br>"
                "&bull; V5: DIR pin IN plus ON INTERRUPT wrongly flagged as a conflict<br>"
                "&bull; V6: no simulation mapping for Watchdog, RTC, IRQ or PWM<br>"
                "&bull; V7: both naming audits matched their own source text</p>"
                "<p><b>Language surface:</b> ReadAd12 with EMA/SMA/NONE filtering, "
                "DIR pin IN with PULL_UP/PULL_DOWN/NONE, Ziegler-Nichols autotune, "
                "RTC calendar and system variables, ModbusRTU on RS-485, buffered "
                "EEPROM writes, and the full peripheral set.</p>"
                "<p><b>Author:</b> Samukelo Shezi<br>"
                "<b>License:</b> Free &mdash; for uplifting Yeshua ha Mashiach</p>"
                "<p><i>Nothing here has been verified on silicon. Measure before trusting.</i></p>")
        def _shortcut_help(self):
            if self.shortcuts_dlg is None:
                self.shortcuts_dlg = ShortcutDialog(self)
            self.shortcuts_dlg.show()
            self.shortcuts_dlg.raise_()
        def _lang_ref(self):
            txt = (
                "MCUBASIC32 v9.60 quick reference\n"
                "================================\n\n"
                "Declarations\n"
                "  #CHIP STM32F411CE, 100\n"
                "  #OPTION EXPLICIT\n"
                "  #DEFINE LED PC13\n"
                "  #DEFINE RTC_LSE 1       ' optional external 32.768 kHz RTC crystal\n"
                "  DIM x AS WORD | BYTE | LONG | FLOAT | STRING\n"
                "  CONST K = 5             ' emits static const, cannot be assigned\n"
                "  ' identifiers starting with __ are reserved\n\n"
                "GPIO\n"
                "  HIGH LED | LOW LED | TOGGLE LED | SET LED ON|OFF\n"
                "  DIR PA0 OUT\n"
                "  DIR PA0 IN              ' defaults to PULL_UP\n"
                "  DIR PA0 IN PULL_UP      ' idle high, switch to GND\n"
                "  DIR PA0 IN PULL_DOWN    ' idle low, switch to VCC\n"
                "  DIR PA0 IN NONE         ' floating, external resistor required\n\n"
                "Timing\n"
                "  WAIT 500 MS | WAIT 10 US | WAIT 1 S\n"
                "  t = MILLIS()\n"
                "  CLOCK_TRIM value        ' runtime HSI trim\n\n"
                "Flow\n"
                "  IF ... THEN / ELSEIF / ELSE / END IF\n"
                "  FOR i = 0 TO 9 STEP 1 ... NEXT\n"
                "  FOR i = 10 TO 1 STEP -1 ... NEXT\n"
                "  FOR t = 0.0 TO 1.0 STEP 0.5 ... NEXT\n"
                "  DO ... LOOP [WHILE|UNTIL cond]\n"
                "  SELECT expr / CASE n / CASE var / END SELECT\n"
                "  SUB name ... END SUB | CALL name\n"
                "  FUNCTION f(x AS WORD) AS WORD ... END FUNCTION\n\n"
                "Analog input with filtering\n"
                "  x = ReadAd12(ADC1_IN7)                    ' raw 0..4095\n"
                "  t = ReadAd12(ADC1_IN7, 0.0, 100.0)        ' scaled, no filter\n"
                "  t = ReadAd12(ADC1_IN7, 0.0, 100.0, NONE)  ' explicit no filter\n"
                "  t = ReadAd12(ADC1_IN7, 0.0, 100.0, EMA)   ' alpha defaults to 0.1\n"
                "  t = ReadAd12(ADC1_IN7, 0.0, 100.0, EMA, 0.25)\n"
                "  t = ReadAd12(ADC1_IN7, 0.0, 100.0, SMA)   ' window defaults to 8\n"
                "  t = ReadAd12(ADC1_IN7, 0.0, 100.0, SMA, 16)\n"
                "  t = ReadAd12(ADC1_IN7, -10.0, 10.0, EMA, 0.15)\n"
                "  EMA alpha range 0.01..1.0; lower = more smoothing, more lag\n"
                "  SMA window range 2..32 samples; larger = more smoothing, more lag\n"
                "  Filter state is per-channel and persists across calls.\n"
                "  A filter requires range bounds. Only the requested pin is configured.\n\n"
                "SPI / I2C\n"
                "  SPIINIT SPI1, 0, 1\n"
                "  SPICS PA4, LOW          ' assert chip select\n"
                "  SPISEND 1, 0x20, 0x55\n"
                "  SPICS PA4, HIGH         ' release chip select\n"
                "  I2CINIT I2C1, 100\n"
                "  I2CSEL I2C1             ' select the active I2C bus\n\n"
                "PID with AUTO/MAN\n"
                "  PIDSETUP kp, ki, kd, sp, pv\n"
                "  PIDPV pv\n"
                "  PIDCOMPUTE\n"
                "  PIDAUTO | PIDMAN | PIDMANOUT 45\n"
                "  y = PIDOUTPUT\n"
                "  PIDSP 60.0              ' live setpoint, integral NOT reset\n"
                "  PIDGAINS kp, ki, kd     ' live gains, integral NOT reset\n"
                "\n"
                "Ziegler-Nichols autotune\n"
                "  PIDAUTOTUNE 25          ' relay amplitude, percent of output\n"
                "  s = PIDTUNED            ' 0=running, 1=done, 255=failed\n"
                "  kp = PIDTUNEKP\n"
                "  ki = PIDTUNEKI\n"
                "  kd = PIDTUNEKD\n"
                "  Call PIDSETUP first, then loop PIDCOMPUTE until PIDTUNED is nonzero.\n\n"
                "ModbusRTU (USART1 only, RS-485)\n"
                "  #DEFINE MODBUS_DE PA6\n"
                "  #DEFINE MODBUS_RE PA6   ' may equal DE (tied wiring)\n"
                "  #DEFINE MODBUS_BAUD 19200\n"
                "  #DEFINE MODBUS_TIMEOUT_MS 1000\n"
                "  #DEFINE MODBUS_RETRIES 3\n"
                "  UARTINIT USART1, 19200\n"
                "  MODBUSRTUSEND slave, reg, value\n"
                "  MODBUSRTURECV slave, reg, dest[, qty]\n"
                "  MODBUSRTUSLAVE id\n"
                "  MODBUSRTUONREQUEST reg, callback\n"
                "  err = MODBUSRTUERROR\n"
                "  v = MODBUSRTUBLOCK(i)\n\n"
                "Motion\n"
                "  STEPCW n, speed | STEPCCW n, speed | STEPHOLD\n"
                "  STEPMODE FULL|HALF|MICRO\n"
                "  SERVO PA8, angle | PULSOUT PA1, us\n\n"
                "PWM (duty is per-mille: 0..1000)\n"
                "  PWMINIT TIM2, 1, 1000   ' 1 kHz\n"
                "  PWMSET  TIM2, 1, 500    ' 50 percent\n\n"
                "Storage / system\n"
                "  EPWrite addr, val       ' buffered\n"
                "  EPFlush                 ' commits buffered writes to flash\n"
                "  EPRead addr, dest\n"
                "  WATCHDOG_ENABLE ms | WATCHDOG_FEED\n"
                "  RTC_SET_TIME h,m,s | RTC_GET_TIME h,m,s\n"
                "  RTC_SET_DATE d,m,y\n"
                "  ON INTERRUPT pin CALL sub PRIORITY n | ENABLE INTERRUPTS\n\n"
                "RTC system variables\n"
                "  h = _hour               ' 0-23\n"
                "  m = _minute             ' 0-59\n"
                "  s = _second             ' 0-59\n"
                "  d = _day                ' 1-31\n"
                "  mo = _month             ' 1-12\n"
                "  y = _year               ' 0-99 (2000+_year)\n"
                "  wd = _dayofweek         ' 1=Mon, 7=Sun\n\n"
                "Pin rules\n"
                "  One pin cannot serve two roles. The translator names both roles\n"
                "  when it rejects a conflict. PA9/PA10 are reserved for USART1.\n"
                "  MODBUS_DE may equal MODBUS_RE (tied half-duplex wiring).\n"
                "  SPICS and GPIO OUT on the same pin are allowed for CS init.\n"
                "  DIR pin IN plus ON INTERRUPT on the same pin is allowed.\n"
                "  The same pin declared IN twice with different pulls: last wins.\n")
            dlg = QDialog(self)
            dlg.setWindowTitle("Language Reference")
            dlg.resize(720, 780)
            lay = QVBoxLayout(dlg)
            view = QPlainTextEdit()
            view.setReadOnly(True)
            view.setFont(QFont("Monospace", 10))
            view.setPlainText(txt)
            lay.addWidget(view)
            b = QPushButton("Close")
            b.clicked.connect(dlg.close)
            lay.addWidget(b)
            dlg.exec()
        def _used_pins(self):
            try:
                P = Parser(Lexer(self.ed.toPlainText()).tokenize())
                P.parse_program()
                mcu = MCUS.get(P.chip or self.chip, MCUS["STM32F103C8"])
                used = set(_pin_claims(P, mcu).keys())
                used.update(P.used_pins.keys())
                if P.modbus_de:
                    used.add(P.modbus_de)
                if P.modbus_re:
                    used.add(P.modbus_re)
                return used
            except Exception:
                return set()
        def _snippet(self, kind):
            d = SnippetDialog(self, kind, self.chip, self._used_pins())
            if d.exec():
                code = d.code()
                if code.lstrip().startswith("#DEFINE") or code.lstrip().startswith("' ---"):
                    c = self.ed.textCursor()
                    c.movePosition(QTextCursor.Start)
                    c.movePosition(QTextCursor.Down, QTextCursor.MoveAnchor, 2)
                    c.insertText("\n" + code)
                    self.ed.setTextCursor(c)
                else:
                    self.ed.insertPlainText("\n" + code)
        def _monitor(self):
            if self.monitor is None:
                self.monitor = LiveMonitor(self)
                self.monitor.adcChanged.connect(self._adc_inject)
            self.monitor.show()
            self.monitor.raise_()
        def _adc_inject(self, ch, val):
            self._pending_adc[ch] = val
            self._say(f"[ADC queued] ADC1_IN{ch} = {val} (applies on next Translate)")
        def _keypad_press(self, r, c):
            self._pending_key = (r, c)
            self._say(f"[Keypad queued] row {r} col {c} (applies on next Translate)")
        def _translate(self):
            self.errs.clear()
            src = self.ed.toPlainText()
            try:
                c, P, errs = translate(src, None, False)
                if errs:
                    self._say("Errors:")
                    for e in errs:
                        self._say("  " + e)
                        m = re.match(r"L(\d+)C(\d+): (.*)", e)
                        if m:
                            it = QListWidgetItem(f"L{m.group(1)}: {m.group(3)}")
                            it.setData(Qt.UserRole, int(m.group(1)))
                            self.errs.addItem(it)
                        else:
                            it = QListWidgetItem(e)
                            it.setData(Qt.UserRole, 0)
                            self.errs.addItem(it)
                    self.tabs.setCurrentWidget(self.errs)
                    return
                self.chip = P.chip
                self.mhz = P.mhz
                self.lchip.setText(f"Target: {self.chip} @ {self.mhz} MHz")
                open(os.path.join(self.bd, "main.c"), "w").write(c)
                cs, _, _ = translate(src, None, True)
                if self._pending_adc or self._pending_key:
                    lines = cs.split("\n")
                    for i, l in enumerate(lines):
                        if "sim_init();" in l:
                            extra = "".join(
                                f" sim_adc_inject(1,{ch},{v}.0f);"
                                for ch, v in sorted(self._pending_adc.items()))
                            if self._pending_key:
                                r, cc = self._pending_key
                                extra += f" sim_keypad_press({r},{cc});"
                            lines[i] = l + extra
                            break
                    cs = "\n".join(lines)
                open(os.path.join(self.bd, "main_sim.c"), "w").write(cs)
                self.cview.setPlainText(c)
                self.tabs.setCurrentWidget(self.cview)
                self._say(f"Translated -> {self.bd}")
                self._pins(P)
            except Exception as e:
                self._say(f"Translation error: {type(e).__name__}: {e}")
        def _pins(self, P):
            L = ["MCUBASIC32 v9.60 pin map (STM32 PA0..PC15)", ""]
            cg = Codegen(P, False)
            cg.prescan()
            mcu = MCUS.get(P.chip, MCUS["STM32F103C8"])
            if cg.auto_out:
                L.append("AUTO OUTPUT:")
                L += [f"  {p}" for p in sorted(cg.auto_out)]
            if cg.auto_in:
                L.append("")
                L.append("AUTO INPUT (with pull configuration):")
                for p in sorted(cg.auto_in):
                    pull = P.gpio_pulls.get(p, "PULL_UP")
                    L.append(f"  {p}  [{pull}]")
            if P.lcd_pins:
                L.append("")
                L.append("LCD:")
                L += [f"  {k} = {v}" for k, v in P.lcd_pins.items()]
            if P.glcd_cfg:
                L.append("")
                L.append(f"GLCD {P.glcd_cfg['kind']}:")
                L += [f"  {k} = {v}" for k, v in P.glcd_cfg["pins"].items()]
            if P.keypad_pins:
                L.append("")
                L.append("Keypad:")
                L += [f"  {k} = {v}" for k, v in P.keypad_pins.items()]
            if P.stepper_pins:
                L.append("")
                L.append("Stepper:")
                L += [f"  {k} = {v}" for k, v in P.stepper_pins.items()]
                if P.stepper_mode_define:
                    L.append(f"  mode = {P.stepper_mode_define}")
                    if P.stepper_mode_define == "MICRO":
                        L.append(f"  microsteps = {P.stepper_microsteps}")
                        L.append(f"  driver = {P.stepper_driver}")
            if P.servo_pins:
                L.append("")
                L.append("Servo: " + ", ".join(sorted(P.servo_pins)))
            if P.pulsout_pins:
                L.append("")
                L.append("PulsOut: " + ", ".join(sorted(P.pulsout_pins)))
            if P.spi_cs_pins:
                L.append("")
                L.append("SPI CS: " + ", ".join(sorted(P.spi_cs_pins)))
            adc_nodes = [n for n in _all_stmts(P)
                         if isinstance(n, NReadAd12) and ADC_RE.match(n.channel)]
            if adc_nodes:
                L.append("")
                L.append("ADC channels (only these pins are configured):")
                seen = {}
                for n in adc_nodes:
                    ch = int(ADC_RE.match(n.channel).group(2))
                    pp, pn = ADC_PINS[ch]
                    ft = n.filter_type
                    if ft == "EMA":
                        cv = const_literal(n.filter_param) if n.filter_param is not None else None
                        desc = f"EMA alpha={cv if cv is not None else 0.1}"
                    elif ft == "SMA":
                        cv = const_literal(n.filter_param) if n.filter_param is not None else None
                        desc = f"SMA window={int(cv) if cv is not None else 8}"
                    else:
                        desc = "no filter"
                    seen[ch] = (f"P{pp}{pn}", desc)
                for ch in sorted(seen):
                    pin, desc = seen[ch]
                    L.append(f"  ADC1_IN{ch} = {pin}  [{desc}]")
            if "modbus" in cg.feat:
                L.append("")
                L.append("ModbusRTU — USART1 (PA9 TX / PA10 RX):")
                L.append(f"  DE       = {P.modbus_de or '(none — auto-direction transceiver)'}")
                L.append(f"  /RE      = {P.modbus_re or '(none)'}")
                if P.modbus_de and P.modbus_de == P.modbus_re:
                    L.append("  wiring   = DE tied to /RE (single-pin half duplex)")
                L.append(f"  baud     = {P.modbus_baud_default}")
                L.append(f"  timeout  = {P.modbus_timeout_ms} ms")
                L.append(f"  retries  = {P.modbus_retries}")
                t35 = 1750 if P.modbus_baud_default > 19200 else 38500000 // max(1, P.modbus_baud_default)
                L.append(f"  t3.5     = {t35} us")
                L.append(f"  role     = {'slave id ' + str(P.modbus_slave) if P.modbus_slave else 'master'}")
                L.append("  status   = MODBUSRTUERROR / MODBUSRTUBLOCK(i)")
            if "wdg" in cg.feat:
                tick_us = 1600 if mcu.cpu == "cortex-m3" else 2000
                lsi = 40000 if mcu.cpu == "cortex-m3" else 32000
                L.append("")
                L.append(f"Watchdog: LSI {lsi} Hz nominal, /64 -> {tick_us} us/tick, "
                         f"max {(0xFFF*tick_us)//1000} ms")
            if "pwm" in cg.feat:
                L.append("")
                L.append("PWM: duty is per-mille (0..1000), ARR=999, PSC from timer clock")
            if "ep" in cg.feat:
                L.append("")
                L.append("EEPROM: EPWrite is buffered; use EPFlush to commit")
            if "rtc" in cg.feat:
                L.append("")
                if P.rtc_use_lse:
                    L.append("RTC: LSE requested (32.768 kHz external); falls back to LSI")
                else:
                    L.append("RTC: LSI nominal; drifts with voltage and temperature")
            if "pid" in cg.feat and P.pid_autotune_used:
                L.append("")
                L.append("PID: Ziegler-Nichols autotune active (relay feedback)")
            if P.irqs:
                L.append("")
                L.append("Interrupts:")
                L += [f"  {s} -> {h} (prio {pr})" for s, (h, pr) in P.irqs.items()]
            claims = _pin_claims(P, mcu)
            L.append("")
            L.append("Full pin claim table:")
            for pin in sorted(claims):
                L.append(f"  {pin}: {', '.join(sorted(set(claims[pin])))}")
            self.pinmap.setPlainText("\n".join(L))
        def _err_jump(self, it):
            ln = it.data(Qt.UserRole)
            if ln:
                c = self.ed.textCursor()
                c.movePosition(QTextCursor.Start)
                c.movePosition(QTextCursor.Down, QTextCursor.MoveAnchor, ln - 1)
                self.ed.setTextCursor(c)
                self.ed.setFocus()
        def _build(self):
            if not os.path.exists(os.path.join(self.bd, "main.c")):
                self._say("Translate first (F5).")
                return
            self.prog.setVisible(True)
            self.prog.setValue(20)
            ok, msg = build(self.bd, self.chip)
            self.prog.setValue(100)
            self._say(msg)
            self.prog.setVisible(False)
            self.tabs.setCurrentWidget(self.log)
        def _selftest(self):
            self._say("Running self-test suite in-process...")
            self.tabs.setCurrentWidget(self.log)
            try:
                rc = run_tests()
                self._say(f"Self-test exit code: {rc}")
            except Exception as e:
                self._say(f"Self-test error: {type(e).__name__}: {e}")
        def _clear_displays(self):
            self.lcd.clear()
            self.glcd.clear()
            self.term.clear()
            self.scope.clear()
            self.logic.clear()
            self.modbus.clear()
            self.step.clear()
            self.servo.clear()
            self.ledm.clear()
            self.seg.clear()
            self._say("Displays cleared.")
        def _sim(self):
            sc = os.path.join(self.bd, "main_sim.c")
            if not os.path.exists(sc):
                self._translate()
                if not os.path.exists(sc):
                    return
            ok, exe, err = build_sim(self.bd)
            if not ok:
                self._say("Sim build failed:\n" + err)
                self.tabs.setCurrentWidget(self.log)
                return
            self._clear_displays()
            self.thread = SimThread(exe)
            self.thread.evt.connect(self._onevt)
            self.thread.done.connect(self._ondone)
            self.thread.start()
            self.lsim.setText("Sim: RUNNING")
        def _stop(self):
            if self.thread:
                self.thread.stop()
                self.lsim.setText("Sim: stopped")
        def _onevt(self, evt, args):
            p = evt.split(":")
            if len(p) < 2:
                return
            dev, sub = p[0], p[1]
            if dev == "LCD":
                self.lcd.event_in(sub, args)
            elif dev == "GLCD":
                self.glcd.event_in(sub, args)
            elif dev == "UART":
                self.term.event_in(sub, args)
            elif dev == "MODBUS":
                self.modbus.event_in(sub, args)
            elif dev == "STEPPER":
                self.step.event_in(sub, args)
            elif dev == "SERVO" and args:
                try:
                    self.servo.event_in(sub, int(args[0]))
                except Exception:
                    pass
            elif dev == "LEDMATRIX" and len(args) >= 2:
                try:
                    self.ledm.event_in(int(sub), int(args[0]), int(args[1]))
                except Exception:
                    pass
            elif dev == "SEVENSEG" and args:
                try:
                    self.seg.event_in(int(sub), int(args[0]))
                except Exception:
                    pass
            elif dev == "SCOPE" and args:
                try:
                    self.scope.event_in(int(sub), float(args[0]))
                except Exception:
                    pass
            elif dev == "LOGIC" and args:
                try:
                    self.logic.event_in(int(sub), int(args[0]))
                except Exception:
                    pass
            elif dev == "GPIO":
                self._say(f"[GPIO] {sub} = {args[0] if args else '?'}")
            elif dev == "CLOCK":
                self._say(f"[CLOCK] {sub} = {args[0] if args else '?'}")
            elif dev in ("EP", "PULSOUT", "I2C", "SPI", "WDG", "RTC", "IRQ", "PWM"):
                self._say(f"[{dev}] {sub} {args}")
        def _ondone(self, rc):
            self.lsim.setText(f"Sim: exit {rc}")
        def _flash(self):
            b = os.path.join(self.bd, "firmware.bin")
            if not os.path.exists(b):
                self._say("Build first (F6).")
                return
            ok, msg = flash_stlink(b)
            self._say("Flash " + ("OK" if ok else "FAILED"))
            self._say(msg)
            self.tabs.setCurrentWidget(self.log)
        def _renode(self):
            if not os.path.exists(os.path.join(self.bd, "firmware.elf")):
                self._say("Build first (F6).")
                return
            ok, msg = run_renode(self.bd, self.chip)
            self._say(msg)
        def _save_settings(self):
            try:
                json.dump({"chip": self.chip, "mhz": self.mhz,
                           "theme": self.theme, "tools": self.tools},
                          open(os.path.expanduser("~/.mcubasic32.json"), "w"))
            except Exception:
                pass
        def _load_settings(self):
            p = os.path.expanduser("~/.mcubasic32.json")
            if os.path.exists(p):
                try:
                    s = json.load(open(p))
                    self.chip = s.get("chip", self.chip)
                    self.mhz = s.get("mhz", self.mhz)
                    self.theme = s.get("theme", self.theme)
                    if self.theme not in THEMES:
                        self.theme = "Dark Classic"
                    self.tools.update(s.get("tools", {}))
                    self.ed.theme = self.theme
                    self.lchip.setText(f"Target: {self.chip} @ {self.mhz} MHz")
                    self._theme()
                except Exception:
                    pass
        def closeEvent(self, e):
            if self.thread:
                self.thread.stop()
                self.thread.wait(1500)
            self._save_settings()
            super().closeEvent(e)

# ============================================================================
# DEMO — MCUBASIC32 v9.59
# ============================================================================
# Pin budget: PA0-PA5 LCD, PA6 tied DE//RE, PA7 ADC1_IN7, PA8 servo,
# PA9/PA10 USART1, PB0-PB4 stepper, PB5-PB12 keypad, PB13 button (input+EXTI),
# PB14 active-high switch (pull-down), PC0-PC2 GLCD, PC13 LED. No collisions.
#
# Demonstrates: DIR IN with explicit pulls, ReadAd12 with EMA filtering,
# buffered EEPROM writes with EPFlush, RTC calendar and system variables,
# ModbusRTU status readback, and the watchdog.
# ============================================================================
DEMO = """#CHIP STM32F411CE, 100
#OPTION EXPLICIT
' --- LCD (auto-configured, no DIR needed) ---
#DEFINE LCD_RS PA0
#DEFINE LCD_EN PA1
#DEFINE LCD_D4 PA2
#DEFINE LCD_D5 PA3
#DEFINE LCD_D6 PA4
#DEFINE LCD_D7 PA5
' --- GLCD ST7920 serial on PC0..PC2 ---
#DEFINE GLCD_CS PC0
#DEFINE GLCD_CLK PC1
#DEFINE GLCD_DAT PC2
' --- ModbusRTU master on USART1, DE tied to /RE on PA6 ---
#DEFINE MODBUS_DE PA6
#DEFINE MODBUS_RE PA6
#DEFINE MODBUS_BAUD 19200
#DEFINE MODBUS_TIMEOUT_MS 1000
#DEFINE MODBUS_RETRIES 3
' --- Stepper driver, microstepping enabled ---
#DEFINE STEPPER_MODE MICRO
#DEFINE STEPPER_DRIVER DRV8825
#DEFINE STEPPER_MICROSTEPS 16
#DEFINE STEP_PIN PB0
#DEFINE DIR_PIN PB1
#DEFINE STEPPER_MS1 PB2
#DEFINE STEPPER_MS2 PB3
#DEFINE STEPPER_MS3 PB4
' --- Keypad rows PB5..PB8, cols PB9..PB12 ---
#DEFINE KEYPAD_R1 PB5
#DEFINE KEYPAD_R2 PB6
#DEFINE KEYPAD_R3 PB7
#DEFINE KEYPAD_R4 PB8
#DEFINE KEYPAD_C1 PB9
#DEFINE KEYPAD_C2 PB10
#DEFINE KEYPAD_C3 PB11
#DEFINE KEYPAD_C4 PB12
#DEFINE LED_PIN PC13
#DEFINE BUTTON_PIN PB13
#DEFINE ACTIVE_HIGH_SW PB14
UARTINIT USART1, 19200
CLS
LOCATE 0, 0
PRINT "MCUBASIC32 v9.60"
LOCATE 0, 1
PRINT "EMA + PULLDOWN"
GLCDCLS
GLCDLOCATE 0, 0
GLCDPRINT "MCUBASIC32"
BOX 0, 10, 128, 54, 1
CIRCLE 64, 36, 18, 1
SET LED_PIN ON
WAIT 200 MS
SET LED_PIN OFF
STEPCW 200, 5
STEPCCW 330, 5
STEPHOLD
SERVO PA8, 90
LEDMATRIX 0, 0, 1
LEDMATRIX 3, 4, 1
SEVENSEG 0, 9
SEVENSEG 1, 4
SEVENSEG 2, 1
DIM key AS BYTE
DIM boot AS BYTE
DIM mbval AS WORD
DIM mberr AS BYTE
DIM kp AS FLOAT
DIM ki AS FLOAT
DIM kd AS FLOAT
DIM sp AS FLOAT
DIM pv AS FLOAT
DIM pout AS FLOAT
DIM h AS BYTE
DIM mo AS BYTE
DIM y AS BYTE
' --- explicit input pull configuration ---
DIR BUTTON_PIN IN PULL_UP
DIR ACTIVE_HIGH_SW IN PULL_DOWN
EPRead 0, boot
boot = boot + 1
EPWrite 0, boot
EPFLUSH
MODBUSRTUSEND 1, 0, 500
MODBUSRTURECV 1, 0, mbval, 4
mberr = MODBUSRTUERROR
kp = 2.0
ki = 0.1
kd = 0.05
sp = 50.0
' --- EMA-filtered analog input, alpha = 0.1 ---
pv = ReadAd12(ADC1_IN7, 0.0, 100.0, EMA, 0.1)
PIDSETUP kp, ki, kd, sp, pv
PIDMAN
PIDMANOUT 0
PIDCOMPUTE
RTC_SET_DATE 11, 12, 26
RTC_SET_TIME 14, 30, 0
h = _hour
mo = _month
y = _year
WATCHDOG_ENABLE 2000
SUB on_button
    TOGGLE LED_PIN
END SUB
ON INTERRUPT BUTTON_PIN CALL on_button PRIORITY 5
ENABLE INTERRUPTS
DO
    key = KEYPADREAD()
    pv = ReadAd12(ADC1_IN7, 0.0, 100.0, EMA, 0.1)
    PIDPV pv
    PIDCOMPUTE
    pout = PIDOUTPUT
    SCOPE 1, pv
    SCOPE 2, pout
    LOGIC 0, 1
    TOGGLE LED_PIN
    SERPRINT "tick"
    WATCHDOG_FEED
    WAIT 500 MS
LOOP
"""

# ============================================================================
# SECTION 11 — CLI ENTRY POINT
# ============================================================================
def main():
    if "--verify" in sys.argv:
        try:
            import ast
            src = open(__file__, encoding="utf-8").read()
            ast.parse(src)
            print(f"SYNTAX OK — {len(src.splitlines())} lines")
            sys.exit(0)
        except SyntaxError as e:
            print(f"SYNTAX ERROR: {e}")
            sys.exit(1)
        except Exception as e:
            print(f"VERIFY ERROR: {type(e).__name__}: {e}")
            sys.exit(1)
    if "--test" in sys.argv:
        sys.exit(run_tests())
    if "--help" in sys.argv or "-h" in sys.argv:
        print("MCUBASIC32 v9.60 — compiler from MCUBASIC32 to C for STM32F")
        print()
        print("Usage:")
        print("  mcubasic32_v960.py                     launch the IDE")
        print("  mcubasic32_v960.py file.mcb            translate to C")
        print("  mcubasic32_v960.py file.mcb --build    translate + ARM build")
        print("  mcubasic32_v960.py file.mcb --sim      translate + host simulation")
        print("  mcubasic32_v960.py file.mcb --renode   build + launch Renode")
        print("  mcubasic32_v960.py file.mcb CHIP       override the #CHIP directive")
        print("  mcubasic32_v960.py --verify            check Python syntax (ast.parse)")
        print("  mcubasic32_v960.py --test              run the regression suite")
        print()
        print("Targets: " + ", ".join(k for k in MCUS if k != "STM32F103"))
        print("Supported MHz: F103C8=72, F401RE=84, F411RE/CE=84 or 100")
        print()
        print("Analog input with filtering:")
        print("  ReadAd12(ch, lo, hi, EMA [, alpha])   ' alpha 0.01..1.0, default 0.1")
        print("  ReadAd12(ch, lo, hi, SMA [, window])  ' window 2..32, default 8")
        print("  ReadAd12(ch, lo, hi, NONE)            ' explicit no filter")
        print()
        print("GPIO pull configuration:")
        print("  DIR pin IN PULL_UP                    ' default, idle high")
        print("  DIR pin IN PULL_DOWN                  ' idle low")
        print("  DIR pin IN NONE                       ' floating")
        print()
        print("PID and autotune:")
        print("  PIDSETUP kp,ki,kd,sp,pv | PIDPV pv | PIDCOMPUTE | y = PIDOUTPUT")
        print("  PIDAUTO | PIDMAN | PIDMANOUT percent")
        print("  PIDSP value | PIDGAINS kp,ki,kd       ' live, integral preserved")
        print("  PIDAUTOTUNE amplitude | s = PIDTUNED")
        print("  kp = PIDTUNEKP | ki = PIDTUNEKI | kd = PIDTUNEKD")
        print()
        print("Other commands:")
        print("  SPICS pin, HIGH|LOW | I2CSEL instance")
        print("  err = MODBUSRTUERROR | v = MODBUSRTUBLOCK(index)")
        print("  EPWrite a,v | EPFlush | EPRead a,dest")
        print("  CLOCK_TRIM value | WATCHDOG_ENABLE ms | WATCHDOG_FEED")
        print("  RTC_SET_TIME h,m,s | RTC_SET_DATE d,m,y | RTC_GET_TIME h,m,s")
        print("  h = _hour | m = _minute | s = _second")
        print("  d = _day | mo = _month | y = _year | wd = _dayofweek")
        return
    if len(sys.argv) > 1 and sys.argv[1].endswith(".mcb"):
        path = sys.argv[1]
        chip = None
        for a in sys.argv[2:]:
            if not a.startswith("--") and a.upper() in MCUS:
                chip = a.upper()
        try:
            src = open(path, encoding="utf-8").read()
        except Exception as e:
            print(f"Cannot read {path}: {e}")
            sys.exit(1)
        m = re.search(r"#CHIP\s+(\w+)", src, re.I)
        det = m.group(1).upper() if m and m.group(1).upper() in MCUS else None
        try:
            c, P, errs = translate(src, chip or det, False)
        except Exception as e:
            print(f"Translation error: {type(e).__name__}: {e}")
            sys.exit(1)
        if errs:
            print("Errors:")
            for e in errs:
                print("  " + e)
            sys.exit(1)
        d = os.path.dirname(os.path.abspath(path)) or "."
        open(os.path.join(d, "main.c"), "w").write(c)
        cs, _, _ = translate(src, chip or det, True)
        open(os.path.join(d, "main_sim.c"), "w").write(cs)
        cg = Codegen(P, False)
        cg.prescan()
        mcu = MCUS.get(P.chip, MCUS["STM32F103C8"])
        print(f"MCUBASIC32 v9.60 — {P.chip} @ {P.mhz} MHz")
        print(f"  auto OUTPUT : {', '.join(sorted(cg.auto_out)) or '(none)'}")
        if cg.auto_in:
            pulls = [f"{p}[{P.gpio_pulls.get(p,'PULL_UP')}]" for p in sorted(cg.auto_in)]
            print(f"  auto INPUT  : {', '.join(pulls)}")
        else:
            print("  auto INPUT  : (none)")
        print(f"  LCD         : {'yes' if P.lcd_pins else 'no'}")
        print(f"  GLCD        : {P.glcd_cfg['kind'] if P.glcd_cfg else 'no'}")
        print(f"  Keypad      : {'yes' if P.keypad_pins else 'no'}")
        print(f"  Stepper     : {P.stepper_mode_define or ('yes' if P.stepper_pins else 'no')}")
        if P.stepper_mode_define == "MICRO":
            print(f"  Microsteps  : {P.stepper_microsteps} ({P.stepper_driver})")
        print(f"  Servo pins  : {', '.join(sorted(P.servo_pins)) or '(none)'}")
        print(f"  PulsOut pins: {', '.join(sorted(P.pulsout_pins)) or '(none)'}")
        print(f"  SPI CS pins : {', '.join(sorted(P.spi_cs_pins)) or '(none)'}")
        print(f"  Interrupts  : {len(P.irqs)}")
        adc_nodes = [n for n in _all_stmts(P)
                     if isinstance(n, NReadAd12) and ADC_RE.match(n.channel)]
        if adc_nodes:
            seen = {}
            for n in adc_nodes:
                ch = int(ADC_RE.match(n.channel).group(2))
                pp, pn = ADC_PINS[ch]
                ft = n.filter_type
                if ft == "EMA":
                    cv = const_literal(n.filter_param) if n.filter_param is not None else None
                    desc = f"EMA a={cv if cv is not None else 0.1}"
                elif ft == "SMA":
                    cv = const_literal(n.filter_param) if n.filter_param is not None else None
                    desc = f"SMA w={int(cv) if cv is not None else 8}"
                else:
                    desc = "raw"
                seen[ch] = (f"P{pp}{pn}", desc)
            print("  ADC         : " + ", ".join(
                f"IN{ch}={seen[ch][0]}({seen[ch][1]})" for ch in sorted(seen)))
        if "modbus" in cg.feat:
            t35 = 1750 if P.modbus_baud_default > 19200 else 38500000 // max(1, P.modbus_baud_default)
            print("  ModbusRTU   : USART1 (PA9 TX / PA10 RX)")
            print(f"    DE        : {P.modbus_de or '(none)'}")
            print(f"    /RE       : {P.modbus_re or '(none)'}")
            if P.modbus_de and P.modbus_de == P.modbus_re:
                print("    wiring    : DE tied to /RE (single-pin half duplex)")
            print(f"    baud      : {P.modbus_baud_default}")
            print(f"    t3.5      : {t35} us")
            print(f"    timeout   : {P.modbus_timeout_ms} ms")
            print(f"    retries   : {P.modbus_retries}")
            print(f"    role      : {'slave id ' + str(P.modbus_slave) if P.modbus_slave else 'master'}")
            print("    status    : MODBUSRTUERROR / MODBUSRTUBLOCK(i)")
        if "wdg" in cg.feat:
            tick_us = 1600 if mcu.cpu == "cortex-m3" else 2000
            print(f"  Watchdog    : {tick_us} us/tick, max {(0xFFF*tick_us)//1000} ms")
        if "pwm" in cg.feat:
            print("  PWM         : duty per-mille (0..1000), ARR=999")
        if "ep" in cg.feat:
            print("  EEPROM      : buffered writes; EPFlush commits")
        if "rtc" in cg.feat:
            if P.rtc_use_lse:
                print("  RTC         : LSE requested; falls back to LSI if not ready")
            else:
                print("  RTC         : LSI nominal")
        if "pid" in cg.feat and P.pid_autotune_used:
            print("  PID         : ZN autotune (relay feedback)")
        print(f"  wrote       : {d}/main.c, main_sim.c")
        if "--build" in sys.argv:
            ok, msg = build(d, P.chip)
            print(msg)
            if ok and "--renode" in sys.argv:
                o2, m2 = run_renode(d, P.chip)
                print(m2)
        if "--sim" in sys.argv:
            ok, exe, err = build_sim(d)
            if ok:
                print("Running simulation...")
                subprocess.run([exe])
            else:
                print("Sim build failed:\n" + err)
        return
    if not HAS_QT:
        print("PySide6 not installed — GUI unavailable.")
        print("CLI:   python3 mcubasic32_v960.py file.mcb [--build] [--sim] [--renode]")
        print("Tests: python3 mcubasic32_v960.py --test")
        print("Check: python3 mcubasic32_v960.py --verify")
        print("Help:  python3 mcubasic32_v960.py --help")
        sys.exit(1)
    app = QApplication(sys.argv)
    w = IDE()
    w.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()

# VERSION 9.60 ENDS HERE!
