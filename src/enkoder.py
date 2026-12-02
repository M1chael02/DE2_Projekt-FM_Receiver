# Rotary encoder KY-040 with button, interrupt driven - Raspberry Pi Pico W, MicroPython
#
#   enc = Encoder(clk=15, dt=14, sw=2)
#   enc.read()      # clicks since the last call (+ right, - left)
#   enc.button()    # SHORT, LONG or None; call often (e.g. every 20 ms)
#
# SHORT comes when the button is released before long_ms, LONG as soon as it
# has been held for long_ms (it does not have to be released). After LONG,
# a new press counts only once the button has been released.

from machine import Pin, disable_irq, enable_irq
from time import ticks_ms, ticks_diff

SHORT = 1
LONG = 2

# Transition (old state << 2 | new state) -> -1 / 0 / +1, state = (CLK << 1) | DT
_TABLE = (0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0)


class Encoder:
    def __init__(self, clk, dt, sw, steps_per_click=4, debounce_ms=50, long_ms=2000):
        self._clk = Pin(clk, Pin.IN, Pin.PULL_UP)
        self._dt = Pin(dt, Pin.IN, Pin.PULL_UP)
        self._sw = Pin(sw, Pin.IN, Pin.PULL_UP)
        self._spc = steps_per_click
        self._debounce = debounce_ms   # button counts as released after this quiet time
        self._long_ms = long_ms
        self._state = (self._clk() << 1) | self._dt()
        self._acc = 0                  # steps towards the next click
        self._delta = 0                # finished clicks
        self._down = False             # button held (since _down_at)
        self._down_at = 0
        self._low_at = 0               # last time the button was seen pressed
        self._long = False             # LONG already reported for this press
        edges = Pin.IRQ_FALLING | Pin.IRQ_RISING
        self._clk.irq(self._on_rotate, edges)
        self._dt.irq(self._on_rotate, edges)
        self._sw.irq(self._on_button, Pin.IRQ_FALLING)

    def _on_rotate(self, pin):
        new = (self._clk() << 1) | self._dt()
        self._acc += _TABLE[(self._state << 2) | new]
        self._state = new
        if self._acc >= self._spc:
            self._acc = 0
            self._delta += 1
        elif self._acc <= -self._spc:
            self._acc = 0
            self._delta -= 1

    def _on_button(self, pin):
        # The interrupt catches even a short tap made while the main loop is busy
        now = ticks_ms()
        if not self._down:             # new press; bounces while held are ignored
            self._down = True
            self._down_at = now
            self._long = False
        self._low_at = now

    def read(self):
        """Clicks since the last call (+ right, - left)."""
        irq = disable_irq()
        d = self._delta
        self._delta = 0
        enable_irq(irq)
        return d

    def button(self):
        """SHORT, LONG or None, see the top of the file."""
        now = ticks_ms()
        held = not self._sw()
        result = None
        irq = disable_irq()
        if held:
            self._low_at = now
        if self._down:
            if ticks_diff(now, self._low_at) >= self._debounce:    # released
                self._down = False
                if not self._long:
                    result = SHORT
            elif not self._long and ticks_diff(now, self._down_at) >= self._long_ms:
                self._long = True
                result = LONG
        enable_irq(irq)
        return result