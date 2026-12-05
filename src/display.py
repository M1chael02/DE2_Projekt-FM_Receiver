"""Nokia 5110 (PCD8544) display module for the FM radio on Raspberry Pi Pico W.

Layout, top to bottom: frequency, RDS (station / radiotext), volume bar.

The module keeps the state to show; call :func:`update` often to redraw the
screen. A long RDS text scrolls, station and song take turns.

Example::

    import display
    display.set_freq(1001)                # 100.1 MHz (tenths of MHz)
    display.set_station("RADIO 1")
    display.set_song("Artist - Song")
    display.set_volume(7)                 # 0-15, bar shows for 3 s
    display.show_volume()                 # show the bar again without a change
    display.set_mode(display.MODE_FREQ)   # underlines the frequency
    display.set_scan(True)                # "SCANNING" instead of RDS
    display.clear_rds()                   # e.g. after retuning
    display.update()                      # call often (e.g. every 20 ms)
"""

from machine import Pin, SPI
import framebuf
from time import ticks_ms, ticks_diff, ticks_add, sleep_ms

# --- Pins and settings ---
PIN_SCK = 10
PIN_MOSI = 11
PIN_CE = 13
PIN_DC = 3
PIN_RST = 4
SPI_ID = 1
CONTRAST = 0x32         # 0x00-0x7F

#: Mode in which the knob controls the volume (the volume bar is shown).
MODE_VOL = 0
#: Mode in which the knob controls the frequency (the frequency is underlined).
MODE_FREQ = 1

VOLUME_SHOW_MS = 3000   # how long the volume bar stays visible
RDS_SHOW_MS = 5000      # time for a short RDS text
SCROLL_PAUSE_MS = 1000  # pause before and after scrolling a long text
SCROLL_MS_PER_PX = 40

WIDTH = 84
HEIGHT = 48


# --- LCD driver ---
class LCD(framebuf.FrameBuffer):
    """Nokia 5110 (PCD8544) LCD on SPI, drawn through a 84x48 monochrome framebuffer.

    Draw with the usual :class:`framebuf.FrameBuffer` methods (``fill``,
    ``text``, ``rect`` ...) and send the result to the display with :meth:`show`.
    """

    def __init__(self):
        """Set up SPI and the control pins, reset the display and send its init commands.

        The pins and the contrast come from the module constants ``PIN_*`` and ``CONTRAST``.
        """
        self.spi = SPI(SPI_ID, baudrate=4_000_000, sck=Pin(PIN_SCK), mosi=Pin(PIN_MOSI))
        self.ce = Pin(PIN_CE, Pin.OUT, value=1)
        self.dc = Pin(PIN_DC, Pin.OUT)
        rst = Pin(PIN_RST, Pin.OUT, value=0)    # hardware reset
        self.buf = bytearray(WIDTH * HEIGHT // 8)
        super().__init__(self.buf, WIDTH, HEIGHT, framebuf.MONO_VLSB)
        sleep_ms(10)
        rst(1)
        # extended commands, contrast, temperature coefficient, bias 1:48,
        # basic commands, normal display
        self.send(0, bytes((0x21, 0x80 | CONTRAST, 0x04, 0x14, 0x20, 0x0C)))

    def send(self, data_mode, data):
        """Send bytes to the display controller.

        :param data_mode: ``0`` for commands, ``1`` for display data.
        :type data_mode: int
        :param data: Bytes to send.
        :type data: bytes
        """
        self.dc(data_mode)
        self.ce(0)
        self.spi.write(data)
        self.ce(1)

    def show(self):
        """Copy the framebuffer to the display (from x=0, y=0)."""
        self.send(0, b"\x40\x80")                # go to x=0, y=0
        self.send(1, self.buf)


# --- Big 7-segment digits for the frequency ---
SEGS = {"0": 0x3F, "1": 0x06, "2": 0x5B, "3": 0x4F, "4": 0x66,
        "5": 0x6D, "6": 0x7D, "7": 0x07, "8": 0x7F, "9": 0x6F, "-": 0x40}

def big_text(d, s, x, y):
    """Draw digits 10x16 px (12 px apart) and a 2 px dot as 7-segment characters.

    :param d: Framebuffer to draw into.
    :type d: framebuf.FrameBuffer
    :param s: Text to draw: digits, ``"-"`` and ``"."``.
    :type s: str
    :param x: X coordinate of the left edge.
    :type x: int
    :param y: Y coordinate of the top edge.
    :type y: int
    :return: X coordinate where the text ends.
    :rtype: int
    """
    for c in s:
        if c == ".":
            d.fill_rect(x, y + 14, 2, 2, 1)
            x += 4
            continue
        b = SEGS[c]
        if b & 1:  d.fill_rect(x + 2, y,      6, 2, 1)  # top
        if b & 2:  d.fill_rect(x + 8, y + 2,  2, 6, 1)  # top right
        if b & 4:  d.fill_rect(x + 8, y + 8,  2, 6, 1)  # bottom right
        if b & 8:  d.fill_rect(x + 2, y + 14, 6, 2, 1)  # bottom
        if b & 16: d.fill_rect(x,     y + 8,  2, 6, 1)  # bottom left
        if b & 32: d.fill_rect(x,     y + 2,  2, 6, 1)  # top left
        if b & 64: d.fill_rect(x + 2, y + 7,  6, 2, 1)  # middle
        x += 12
    return x


# --- State ---
lcd = LCD()
freq = None        # tenths of MHz
station = ""
song = ""
volume = 0
mode = MODE_VOL
scanning = False
volume_until = 0   # time when the volume bar hides
show_song = False  # which RDS text is shown now
rds_start = 0      # when the current RDS text started


# --- Setters ---
def set_freq(f):
    """Set the frequency to display.

    :param f: Frequency in tenths of MHz (e.g. ``1001`` for 100.1 MHz).
    :type f: int
    """
    global freq
    freq = f

def set_station(text):
    """Set the station name (RDS PS) to display.

    :param text: Station name; surrounding whitespace is removed.
    :type text: str
    """
    global station
    station = text.strip()

def set_song(text):
    """Set the song or RadioText to display.

    :param text: Text to show; surrounding whitespace is removed.
    :type text: str
    """
    global song
    song = text.strip()

def show_volume():
    """Show the volume bar for ``VOLUME_SHOW_MS`` milliseconds, without changing the volume."""
    global volume_until
    volume_until = ticks_add(ticks_ms(), VOLUME_SHOW_MS)

def set_volume(v):
    """Set the volume shown by the bar and display the bar.

    :param v: Volume level, clamped to ``0``–``15``.
    :type v: int
    """
    global volume
    volume = max(0, min(v, 15))
    show_volume()

def set_mode(m):
    """Set the active mode; the frequency is underlined in frequency mode.

    Switching to volume mode shows the volume bar to make the switch visible.

    :param m: :data:`MODE_VOL` or :data:`MODE_FREQ`.
    :type m: int
    """
    global mode
    mode = m
    if m == MODE_VOL:
        show_volume()  # make the switch visible

def set_scan(on):
    """Show or hide the "SCANNING" text instead of the RDS texts.

    :param on: ``True`` while a band scan is running.
    :type on: bool
    """
    global scanning
    scanning = on

def clear_rds():
    """Forget the station name and song (e.g. after retuning) and restart the RDS timing."""
    global station, song, show_song, rds_start
    station = ""
    song = ""
    show_song = False
    rds_start = ticks_ms()


# --- Drawing ---
def _rds_line(now):
    """Station and song take turns, a long text scrolls. Returns (text, x)."""
    global show_song, rds_start
    text = song if (show_song and song) or not station else station
    over = len(text) * 8 - WIDTH                  # pixels that don't fit
    t = ticks_diff(now, rds_start)
    # short text: fixed time, long text: pause + scroll to the end + pause
    duration = RDS_SHOW_MS if over <= 0 else 2 * SCROLL_PAUSE_MS + over * SCROLL_MS_PER_PX
    if t > duration:
        if station and song:
            show_song = not show_song             # swap station <-> song
        rds_start = now                           # restart (also repeats the scroll)
        t = 0
    if over <= 0:
        return text, -over // 2                   # centered
    return text, -min(max(t - SCROLL_PAUSE_MS, 0) // SCROLL_MS_PER_PX, over)

def update():
    """Redraw the whole screen from the current state.

    Draws the frequency (underlined in frequency mode), the RDS line
    (station and song alternate, long texts scroll, or "SCANNING" during a scan)
    and, shortly after a volume change, the volume bar. Call it often,
    e.g. every 20 ms.
    """
    d = lcd
    now = ticks_ms()
    d.fill(0)

    # Frequency (biggest)
    f = "---.-" if freq is None else "%d.%d" % (freq // 10, freq % 10)
    width = len(f.replace(".", "")) * 12 + 4 + 25  # digits + dot + " MHz"
    x0 = (WIDTH - width) // 2
    x = big_text(d, f, x0, 0)
    d.text("MHz", x + 1, 8, 1)
    if mode == MODE_FREQ:
        d.hline(x0, 18, x - 2 - x0, 1)            # underline = frequency is active

    # RDS (medium), "SCANNING" during a scan
    text, x = ("SCANNING", (WIDTH - 64) // 2) if scanning else _rds_line(now)
    d.text(text, x, 22, 1)

    # Volume bar (smallest), only shortly after a change
    if ticks_diff(volume_until, now) > 0:
        d.rect(3, 38, 77, 10, 1)
        for i in range(15):
            if i < volume:
                d.fill_rect(5 + i * 5, 40, 3, 6, 1)   # filled tick
            else:
                d.pixel(6 + i * 5, 45, 1)             # empty tick

    d.show()