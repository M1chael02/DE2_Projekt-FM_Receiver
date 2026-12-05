"""Interrupt-driven driver module for a KY-040 rotary encoder with push-button.

Rotation is counted by pin interrupts, the button is caught by an interrupt
and evaluated by polling :meth:`Encoder.button`.

``SHORT`` is reported when the button is released before ``long_ms``, ``LONG``
as soon as it has been held for ``long_ms`` (it does not have to be released).
After ``LONG``, a new press counts only once the button has been released.
"""

from machine import Pin, disable_irq, enable_irq
from time import ticks_ms, ticks_diff

#: Returned by :meth:`Encoder.button` when the button was released before ``long_ms``.
SHORT = 1
#: Returned by :meth:`Encoder.button` once when the button has been held for ``long_ms``.
LONG = 2

# Transition (old state << 2 | new state) -> -1 / 0 / +1, state = (CLK << 1) | DT
_TABLE = (0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0)


class Encoder:
    """Rotary encoder KY-040 with button, driven by hardware interrupts.

    Example::

        enc = Encoder(clk=15, dt=14, sw=2)
        clicks = enc.read()     # clicks since the last call (+ right, - left)
        press = enc.button()    # SHORT, LONG or None; call often (e.g. every 20 ms)
    """

    def __init__(self, clk, dt, sw, steps_per_click=4, debounce_ms=50, long_ms=2000):
        """Initialize the encoder GPIO pins with pull-ups and attach interrupts.

        :param clk: GPIO pin number connected to the CLK output.
        :type clk: int
        :param dt: GPIO pin number connected to the DT output.
        :type dt: int
        :param sw: GPIO pin number connected to the push-button switch (SW).
        :type sw: int
        :param steps_per_click: Number of quadrature transitions per mechanical detent.
        :type steps_per_click: int
        :param debounce_ms: Quiet time in milliseconds after which the button counts as released.
        :type debounce_ms: int
        :param long_ms: Time in milliseconds the button must be held to count as a long press.
        :type long_ms: int
        """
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
        """Return net rotation clicks since the last call and reset the counter.

        :return: Number of clicks (positive for clockwise, negative for counter-clockwise).
        :rtype: int
        """
        irq = disable_irq()
        d = self._delta
        self._delta = 0
        enable_irq(irq)
        return d

    def button(self):
        """Poll the push-button and report short and long presses.

        Must be called often (e.g. every 20 ms). A short press is reported on
        release, a long press once as soon as the button has been held for
        ``long_ms``; the release after a long press is silent. The press itself
        is caught by an interrupt, so even a short tap made while the main loop
        is busy is not lost.

        :return: :data:`SHORT`, :data:`LONG` or ``None`` if nothing happened.
        :rtype: int or None
        """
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