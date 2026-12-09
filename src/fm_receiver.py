"""Si4703 FM radio receiver driver with RDS and RT+ support for Raspberry Pi Pico W.

Example::

    import fm_receiver as fm

    fm.set_freq(95.1)       # MHz
    fm.set_volume(8)        # 0-15
    fm.get_signal()         # (rssi, True if a station is tuned)
    fm.update_rds()         # call often (at least every ~40 ms)
    data = fm.get_rds()     # {"ps": ..., "rt": ..., "artist": ..., ...}
"""

from machine import Pin, I2C
from struct import pack, unpack
from time import ticks_ms, ticks_diff, ticks_add, sleep_ms

# --- Pins and settings ---
PIN_SDA = 18
PIN_SCL = 19
PIN_RST = 6
I2C_ID = 1
INITIAL_VOLUME = 8
SEEK_RSSI_THRESHOLD = 0x1D  # weakest station (chip seek and get_signal)
MAX_RDS_BLOCK_ERRORS = 1    # per block: 0 = none, 1 = 1-2 corrected, 2 = 3-5 corrected

# --- Chip constants ---
_ADDR = 0x10
_CHIP_ID = 0x1242

# Power config (register 0x02)
_DMUTE = 0x4000          # 1 = unmuted
_MONO = 0x2000           # forces mono output
_RDSM = 0x0800           # RDS verbose mode: reports block errors and sync
_DISABLE = 0x0040
_ENABLE = 0x0001

# Channel (register 0x03)
_TUNE = 0x8000

# System config 1 (register 0x04)
_RDS = 0x1000
_DE = 0x0800             # 50 us de-emphasis (Europe)

# Status (register 0x0A)
_RDSR = 0x8000
_STC = 0x4000
_AFCRL = 0x1000          # AFC railed = not a valid channel
_RDSS = 0x0800
_ST = 0x0100

# Band: 87.5-108 MHz (CCIR), 100 kHz step
_BAND = 0 << 6
_SPACE = 1 << 4
_LO = 87.5
_HI = 108.0
_STEP = 0.1

_RTPLUS_AID = 0x4BD7     # application ID of RadioText Plus
_CT_TITLE = 1
_CT_ARTIST = 4

_i2c = None


# --- Low level ---
def _read():
    """Read all 16 registers; returns a list indexed by register number."""
    r = list(unpack(">16H", _i2c.readfrom(_ADDR, 32)))
    return r[6:] + r[:6]          # chip sends 0x0A first, wraps to 0x00


def _read_head(n):
    """Read only the first n registers the chip sends (0x0A, 0x0B, ...)."""
    return unpack(">%dH" % n, _i2c.readfrom(_ADDR, 2 * n))


def _write(r):
    """Write registers 0x02..0x07 (the chip always starts writing at 0x02)."""
    _i2c.writeto(_ADDR, pack(">6H", *r[2:8]))


def _modify(reg, mask, value):
    """Read-modify-write: replace the bits of mask in register reg by value."""
    r = _read()
    r[reg] = (r[reg] & ~mask) | value
    _write(r)


def _wait_stc(want_set, timeout_ms):
    """Wait until the STC flag equals want_set."""
    t0 = ticks_ms()
    while bool(_read_head(1)[0] & _STC) != want_set:
        if ticks_diff(ticks_ms(), t0) > timeout_ms:
            raise OSError("Si4703: timeout waiting for STC")
        sleep_ms(5)


def _reset_into_i2c():
    """SDIO low while RST rises (with SEN high) selects 2-wire mode."""
    global _i2c
    Pin(PIN_SDA, Pin.OUT, value=0)
    rst = Pin(PIN_RST, Pin.OUT, value=0)
    sleep_ms(10)
    rst.value(1)
    sleep_ms(10)
    _i2c = I2C(I2C_ID, sda=Pin(PIN_SDA), scl=Pin(PIN_SCL), freq=100000)


def _chan_to_freq(chan):
    return round(_LO + (chan & 0x03FF) * _STEP, 1)


# --- Control ---
def init():
    """Initialize or reset the Si4703 FM tuner over I2C.

    Configures 2-wire I2C mode, verifies the chip ID, starts the crystal
    oscillator, enables RDS (verbose mode) with 50 us European de-emphasis, and
    sets initial volume. Called automatically when imported on hardware.

    :raises OSError: If the Si4703 is not detected on the I2C bus or returns an unexpected chip ID.
    """
    _reset_into_i2c()
    if _ADDR not in _i2c.scan():
        raise OSError("Si4703 not found on I2C (check wiring, SEN high)")
    r = _read()
    if r[0x00] != _CHIP_ID:
        raise OSError("Unexpected chip ID 0x%04X" % r[0x00])

    r[0x07] = 0x8100                  # XOSCEN: start the crystal oscillator
    _write(r)
    sleep_ms(500)

    r = _read()
    r[0x02] = _DMUTE | _RDSM | _ENABLE  # power up, unmute, RDS verbose mode
    r[0x04] |= _RDS | _DE             # enable RDS and de-emphasis
    r[0x05] = (SEEK_RSSI_THRESHOLD << 8) | _BAND | _SPACE | (INITIAL_VOLUME & 0xF)
    _write(r)
    sleep_ms(110)
    _rds.reset()


def power_down():
    """Put the Si4703 receiver into low-power shutdown mode."""
    _modify(0x02, 0xFFFF, _DISABLE | _ENABLE)   # both bits set = power down


def set_freq(mhz, timeout_ms=2000):
    """Tune the receiver to a specific FM frequency and reset the RDS decoder.

    :param mhz: Target frequency in MHz (must be within ``87.5`` to ``108.0`` MHz).
    :type mhz: float
    :param timeout_ms: Maximum time in milliseconds to wait for tuning completion.
    :type timeout_ms: int
    :return: Actual tuned frequency in MHz read back from the chip.
    :rtype: float
    :raises ValueError: If ``mhz`` is outside the supported FM band.
    :raises OSError: If tuning times out waiting for the STC flag.
    """
    if not _LO <= mhz <= _HI:
        raise ValueError("%.1f MHz outside %.1f-%.1f" % (mhz, _LO, _HI))
    r = _read()
    r[0x03] = _TUNE | int(round((mhz - _LO) / _STEP))
    _write(r)
    try:
        _wait_stc(True, timeout_ms)
    finally:
        r[0x03] &= ~_TUNE             # end the tuning, also after a timeout
        _write(r)                     # (0x02..0x07 change only by our writes)
    _wait_stc(False, timeout_ms)
    _rds.reset()
    return get_freq()


def get_freq():
    """Read the currently tuned FM frequency from the chip.

    :return: Current frequency in MHz.
    :rtype: float
    """
    return _chan_to_freq(_read_head(2)[1])   # READCHAN


def get_signal():
    """Read the signal quality of the tuned channel and decide whether it is a station.

    A station is reported if the RSSI is at least ``SEEK_RSSI_THRESHOLD`` and
    the AFC is not railed (a railed AFC means no valid channel).

    :return: Tuple ``(rssi, station)`` with the signal strength and whether a station is tuned.
    :rtype: tuple[int, bool]
    """
    s = _read_head(1)[0]
    rssi = s & 0xFF
    return rssi, rssi >= SEEK_RSSI_THRESHOLD and not s & _AFCRL


def set_volume(vol):
    """Set the audio output volume level.

    :param vol: Volume level clamped to the range ``0`` (minimum) to ``15`` (maximum).
    :type vol: int
    """
    _modify(0x05, 0x000F, max(0, min(15, int(vol))))


def get_volume():
    """Read the current volume setting from the chip.

    :return: Current volume level (``0``–``15``).
    :rtype: int
    """
    return _read()[0x05] & 0xF


def mute(state=True):
    """Mute or unmute the audio output.

    :param state: ``True`` to mute audio, ``False`` to unmute.
    :type state: bool
    """
    _modify(0x02, _DMUTE, 0 if state else _DMUTE)


def set_mono(state=True):
    """Force mono reception or allow automatic stereo decoding.

    :param state: ``True`` to force mono output, ``False`` for stereo.
    :type state: bool
    """
    _modify(0x02, _MONO, _MONO if state else 0)


def get_status():
    """Retrieve a snapshot of the receiver's current operational status.

    :return: Dictionary containing ``freq`` (float), ``rssi`` (int),
             ``stereo`` (bool), ``rds_sync`` (bool), and ``volume`` (int).
    :rtype: dict
    """
    r = _read()
    s = r[0x0A]
    return {
        "freq": _chan_to_freq(r[0x0B]),
        "rssi": s & 0xFF,
        "stereo": bool(s & _ST),
        "rds_sync": bool(s & _RDSS),
        "volume": r[0x05] & 0xF,
    }


def scan_band(min_rssi=15):
    """Sweep the entire FM band (87.5–108.0 MHz) and list strong stations.

    :param min_rssi: Minimum signal strength (RSSI) threshold to include a frequency.
    :type min_rssi: int
    :return: List of ``(freq, rssi)`` tuples for stations meeting the threshold.
    :rtype: list[tuple[float, int]]
    """
    found = []
    n = int(round((_HI - _LO) / _STEP))
    for i in range(n + 1):
        f = round(_LO + i * _STEP, 1)
        set_freq(f)
        rssi = get_signal()[0]
        if rssi >= min_rssi:
            found.append((f, rssi))
    return found


# --- RDS ---
# RDS character set 0x80-0xFF without accents (the display font is ASCII only),
# e.g. "Právě hraje" -> "Prave hraje" instead of "Pr v  hraje"
_PLAIN = ("aaeeiioouuNCSb!I"    # 0x80  á à é è í ì ó ò ú ù Ñ Ç Ş β ¡ Ĳ
          "aaeeiioouuncsgii"    # 0x90  â ä ê ë î ï ô ö û ü ñ ç ş ğ ı ĳ
          "aac%GenopEL$<^>v"    # 0xA0  ª α © ‰ Ğ ě ň ő π € £ $ ← ↑ → ↓
          "o123+Inuu?/o   S"    # 0xB0  º ¹ ² ³ ± İ ń ű µ ¿ ÷ ° ¼ ½ ¾ §
          "AAEEIIOOUURCSZDL"    # 0xC0  Á À É È Í Ì Ó Ò Ú Ù Ř Č Š Ž Ð Ŀ
          "AAEEIIOOUUrcszdl"    # 0xD0  Â Ä Ê Ë Î Ï Ô Ö Û Ü ř č š ž đ ŀ
          "AAAOyYOOTNRCSZTd"    # 0xE0  Ã Å Æ Œ ŷ Ý Õ Ø Þ Ŋ Ŕ Ć Ś Ź Ŧ ð
          "aaaowyootnrcszt ")   # 0xF0  ã å æ œ ŵ ý õ ø þ ŋ ŕ ć ś ź ŧ


def _ch(code):
    """RDS character -> ASCII; CR (end of RadioText) is kept, other control codes -> space."""
    if code >= 0x80:
        return _PLAIN[code - 0x80]
    return chr(code) if 0x20 <= code < 0x7F or code == 0x0D else " "


def _chars(word):
    """The two characters of a 16-bit RDS block."""
    return _ch(word >> 8) + _ch(word & 0xFF)


class _RdsDecoder:
    """Collects RDS groups into PS name, RadioText and RT+ tags.

    PS and RadioText are published only once complete, so a half-received
    or mixed-up text never shows; until then the previous one stays.
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self.last = None            # last group (the chip reports each one a few times)
        self.pi = None
        self.pty = None
        self.tp = False
        self.ps = ""                # station name
        self.rt = ""                # RadioText
        self.rtp_run = False        # RT+: an item (song) is running
        self._rtp_group = None      # group type (5 bits) that carries RT+ tags
        self._rtp_toggle = None
        self._ps_seen = [None] * 4  # last received block of each PS segment
        self._ps_buf = [""] * 4     # PS segments confirmed by a repeat
        self._ps_mask = 0           # segments of the current name confirmed
        self._rt_ab = None
        self._rt_n = 4              # characters per RadioText segment (2A: 4, 2B: 2)
        self._rt_new()

    def _rt_new(self):
        """Start collecting a new RadioText (its RT+ tags start over too)."""
        self._rt_seg = [None] * 16  # received segments, None = missing
        self._rt_prev = 0           # number of the previous segment
        self.tags = {}              # RT+: content type -> (start, length)

    def feed(self, a, b, c, d):
        """Decode one group; a, c, d are None if that block had too many errors."""
        if a is not None:
            self.pi = a
        self.pty = (b >> 5) & 0x1F
        self.tp = bool(b & 0x0400)
        group = b >> 11                         # type (4 bits) + version B (1 bit)

        if group <= 1:                          # 0A/0B: Programme Service name
            if d is not None:
                self._add_ps(b & 3, d)

        elif group == 4:                        # 2A: RadioText, 4 characters
            if c is not None and d is not None:
                self._add_rt(b, _chars(c) + _chars(d))

        elif group == 5:                        # 2B: RadioText, 2 characters
            if d is not None:
                self._add_rt(b, _chars(d))

        elif group == 6:                        # 3A: announces the group used by RT+
            if d == _RTPLUS_AID:                # the application ID is in block D
                self._rtp_group = b & 0x1F

        elif group == self._rtp_group:          # RT+ tags
            if c is not None and d is not None:
                self._add_rtplus(b, c, d)

    def _add_ps(self, seg, word):
        # A segment counts only when received twice the same (filters errors).
        # A changed segment starts a new name (some stations scroll text in PS).
        if self._ps_seen[seg] != word:
            self._ps_seen[seg] = word
            return
        pair = _chars(word)
        if pair != self._ps_buf[seg]:
            self._ps_buf[seg] = pair
            self._ps_mask = 0
        self._ps_mask |= 1 << seg
        if self._ps_mask == 0xF:
            self.ps = "".join(self._ps_buf).strip()

    def _add_rt(self, b, text):
        seg = b & 0xF
        ab = (b >> 4) & 1
        # A new text starts when the A/B flag flips or a segment changes
        # (some stations change the text without flipping the flag)
        old = self._rt_seg[seg]
        if ab != self._rt_ab or (old is not None and old != text):
            self._rt_ab = ab
            self._rt_new()
        self._rt_seg[seg] = text
        self._rt_n = len(text)
        wrapped = seg < self._rt_prev           # the station started over
        self._rt_prev = seg

        # Complete = every segment up to the end (CR or the last segment).
        # A station that never sends the rest is complete once it starts over.
        out = ""
        for i, t in enumerate(self._rt_seg):
            if t is None:
                if not wrapped or any(self._rt_seg[i:]):
                    return
                break
            out += t
            if "\r" in t:
                break
        self.rt = out.split("\r")[0].strip()

    def _add_rtplus(self, b, c, d):
        toggle = (b >> 4) & 1                   # flips when a new item starts
        if toggle != self._rtp_toggle:
            self._rtp_toggle = toggle
            self.tags = {}
        self.rtp_run = bool(b & 0x08)
        ct1 = ((b & 0x07) << 3) | (c >> 13)
        st1 = (c >> 7) & 0x3F
        ln1 = ((c >> 1) & 0x3F) + 1
        ct2 = ((c & 1) << 5) | (d >> 11)
        st2 = (d >> 5) & 0x3F
        ln2 = (d & 0x1F) + 1
        if ct1:
            self.tags[ct1] = (st1, ln1)
        if ct2:
            self.tags[ct2] = (st2, ln2)

    def tag(self, ct):
        """Text of the RT+ tag ct, None until its part of the RadioText is received."""
        t = self.tags.get(ct)
        if not t or not self.rtp_run:
            return None
        gap = "\0" * self._rt_n
        text = "".join(s or gap for s in self._rt_seg)[t[0]:t[0] + t[1]]
        if "\0" in text:
            return None
        return text.split("\r")[0].strip() or None


_rds = _RdsDecoder()


def update_rds():
    """Poll the chip once for a new RDS data group.

    Should be called frequently in the main loop (at least every ~40 ms) to avoid
    missing incoming RDS groups. Nothing is decoded while RDS is not in sync,
    and a group that repeats the previous one is ignored (the chip keeps
    reporting a group for ~40 ms). Groups with an erroneous block B are
    discarded; blocks A, C and D with more than ``MAX_RDS_BLOCK_ERRORS`` errors
    are skipped individually.

    :return: ``True`` if a new, acceptable RDS group was decoded, ``False`` otherwise.
    :rtype: bool
    """
    s, rb, a, b, c, d = _read_head(6)   # registers 0x0A..0x0F only
    if (s & (_RDSR | _RDSS)) != (_RDSR | _RDSS):
        return False                    # no new group, or RDS not in sync
    group = (a, b, c, d)
    if group == _rds.last:              # RDSR stays set for ~40 ms: same group
        return False
    _rds.last = group
    ok = MAX_RDS_BLOCK_ERRORS
    if (rb >> 14) & 3 > ok:             # BLERB: block B (group type) is always needed
        return False
    _rds.feed(a if (s >> 9) & 3 <= ok else None, b,     # BLERA
              c if (rb >> 12) & 3 <= ok else None,      # BLERC
              d if (rb >> 10) & 3 <= ok else None)      # BLERD
    return True


def listen(ms=5000, interval_ms=20):
    """Block and poll RDS data continuously for a given duration.

    :param ms: Total listening duration in milliseconds.
    :type ms: int
    :param interval_ms: Polling interval between register reads in milliseconds.
    :type interval_ms: int
    """
    end = ticks_add(ticks_ms(), ms)
    while ticks_diff(end, ticks_ms()) > 0:
        update_rds()
        sleep_ms(interval_ms)


def get_rds():
    """Return the currently decoded RDS metadata.

    The station name and RadioText are only reported once received complete;
    until then they are empty strings (or the previous text). Extracts
    ``artist`` and ``title`` from RT+ tags if broadcast by the station
    (``source="rt+"``), or falls back to splitting RadioText on ``" - "``
    (``source="rt"``).

    :return: Dictionary with keys ``pi`` (str or None), ``ps`` (station name, up to 8 chars),
             ``rt`` (RadioText, up to 64 chars), ``artist`` (str or None),
             ``title`` (str or None), ``source`` (``"rt+"``, ``"rt"``, or None),
             and ``pty`` (int or None).
    :rtype: dict
    """
    rt = _rds.rt
    artist = _rds.tag(_CT_ARTIST)
    title = _rds.tag(_CT_TITLE)
    source = "rt+" if (artist or title) else None
    if source is None and " - " in rt:
        a, t = rt.split(" - ", 1)
        artist, title, source = a.strip() or None, t.strip() or None, "rt"
    return {
        "pi": None if _rds.pi is None else "%04X" % _rds.pi,
        "ps": _rds.ps,
        "rt": rt,
        "artist": artist,
        "title": title,
        "source": source,
        "pty": _rds.pty,
    }


# Skip automatic hardware initialization when imported by Sphinx on a PC
import sys
if "sphinx" not in sys.modules:
    init()