# FM radio - Raspberry Pi Pico W + Si4703 (RDS) + Nokia 5110 + KY-040, MicroPython
#
#   turn            volume, or frequency in 0.1 MHz steps
#   short press     switch between volume and frequency
#   hold 2 s        scan up the band at 1 MHz/s and stop on the next station
#                   (a press or a knob turn stops the scan)

from time import ticks_ms, ticks_diff, ticks_add, sleep_ms
import fm_receiver as fm
import display
from enkoder import Encoder, SHORT, LONG

# --- Pins and settings ---
PIN_CLK = 15
PIN_DT = 14
PIN_SW = 2

FREQ_MIN = 875          # tenths of MHz
FREQ_MAX = 1080
START_FREQ = 951
TUNE_DELAY_MS = 400     # tune only after the knob stops turning
SCAN_STEP_MS = 100      # 0.1 MHz per 100 ms = 1 MHz/s
LOOP_MS = 20            # RDS must be polled at least every ~40 ms

# --- State ---
enc = Encoder(PIN_CLK, PIN_DT, PIN_SW)
volume = fm.get_volume()
freq = START_FREQ
mode = display.MODE_VOL
tune_at = None          # time when the frequency picked by the knob gets tuned
scan_from = None        # frequency where the running scan started, None = no scan
scan_at = 0             # time of the next scan step
scan_best = None        # (freq, rssi) of the station found by the previous step
last_ps = last_rt = last_song = ""


# --- Tuning ---
def wrap(f):
    """Keep a frequency inside the band (wraps around its ends)."""
    return FREQ_MIN if f > FREQ_MAX else FREQ_MAX if f < FREQ_MIN else f

def show_freq(f):
    """Select and display a frequency; the old RDS is no longer valid."""
    global freq, last_ps, last_rt, last_song
    freq = f
    display.set_freq(f)
    display.clear_rds()
    last_ps = last_rt = last_song = ""

def tune():
    """Tune the selected frequency. Returns False on a chip timeout."""
    try:
        fm.set_freq(freq / 10)
        return True
    except OSError:     # the next knob turn tries again
        return False


# --- Scan ---
def start_scan():
    global scan_from, scan_at, scan_best, tune_at
    scan_from = freq
    scan_at = ticks_ms()
    scan_best = None
    tune_at = None          # the scan replaces a pending knob tuning
    fm.mute(True)           # no noise bursts while scanning
    display.set_scan(True)

def stop_scan(f=None):
    """End the scan on frequency f, or where it is now."""
    global scan_from
    scan_from = None
    if f is not None and f != freq:
        show_freq(f)
        tune()
    fm.mute(volume == 0)
    display.set_scan(False)

def scan_step():
    """Judge the channel tuned by the previous step, then move 0.1 MHz up.
    A strong station also shows on its neighbours, so the scan goes on
    while the signal grows and stops on its peak."""
    global scan_best
    if freq != scan_from:
        rssi, station = fm.get_signal()
        if scan_best and (not station or rssi <= scan_best[1]):
            stop_scan(scan_best[0])     # the previous channel was the peak
            return
        scan_best = (freq, rssi) if station else None
    f = wrap(freq + 1)
    if f == scan_from:                  # whole band done
        stop_scan(scan_best[0] if scan_best else f)
    else:
        show_freq(f)
        if not tune():
            stop_scan()


# --- Start ---
show_freq(START_FREQ)
tune()
display.set_volume(volume)
display.set_mode(mode)


# --- Main loop ---
while True:
    now = ticks_ms()

    # Button: short press switches the mode (or stops a scan), holding scans
    press = enc.button()
    if press == LONG:
        start_scan()
    elif press == SHORT:
        if scan_from is not None:
            stop_scan()
        else:
            mode = display.MODE_FREQ if mode == display.MODE_VOL else display.MODE_VOL
            display.set_mode(mode)

    # Knob (stops a scan first)
    step = enc.read()
    if step:
        if scan_from is not None:
            stop_scan()
        if mode == display.MODE_VOL:
            volume = max(0, min(15, volume + step))
            fm.set_volume(volume)
            fm.mute(volume == 0)    # volume 0 on the chip is not silent
            display.set_volume(volume)
        else:
            show_freq(wrap(freq + step))
            tune_at = ticks_add(now, TUNE_DELAY_MS)

    # Scan: one step every SCAN_STEP_MS
    if scan_from is not None and ticks_diff(now, scan_at) >= 0:
        scan_at = ticks_add(scan_at, SCAN_STEP_MS)
        scan_step()

    # Tune once the knob has stopped
    if tune_at is not None and ticks_diff(now, tune_at) >= 0:
        tune_at = None
        tune()

    # RDS (not while a tuning is pending or a scan runs)
    if tune_at is None and scan_from is None and fm.update_rds():
        rds = fm.get_rds()
        if rds["ps"] != last_ps:
            last_ps = rds["ps"]
            display.set_station(last_ps)
        # Song: "Artist - Title" from RT+ tags, otherwise the RadioText.
        # While the tags of a new text are on the way, the last song stays.
        song = None
        if rds["source"] == "rt+":
            song = " - ".join(t for t in (rds["artist"], rds["title"]) if t)
        if rds["rt"] != last_rt:
            last_rt = rds["rt"]
            song = song or last_rt
        if song is not None and song != last_song:
            last_song = song
            display.set_song(song)

    display.update()
    sleep_ms(LOOP_MS)