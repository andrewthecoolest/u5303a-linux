"""Simple Python driver for the U5303A digitizer, on top of the vendor library (libAgMD2).

    from u5303a import U5303A
    with U5303A() as card:                       # U5303A(simulate=True) needs no card
        card.configure(range_v=1.0, offset_v=0.0)
        data = card.capture(100_000)             # {1: Capture, 2: Capture}
        print(data[1].volts, data[1].rate)

After every power-on run `sudo u5303a-setup` first.
Flash and EEPROM writes are blocked by /usr/lib/u5303a/guard.so: it ends Python with exit code 99.
"""
import argparse, contextlib, ctypes as C, fcntl, os, sys, warnings
from dataclasses import dataclass, field
import numpy as np

ROOT = os.environ.get("U5303A_ROOT", "/")     # another folder with usr/lib/..., for tests without installing
RESOURCE = "PXI97::0::0::INSTR"
INHERENT, CLASS, SPECIFIC = 1050000, 1250000, 1150000
MODEL, FIRMWARE, SIMULATE = INHERENT + 512, INHERENT + 510, INHERENT + 5
SERIAL, OPTIONS = SPECIFIC + 8, SPECIFIC + 23
RECORDS, RECORD_SIZE, SAMPLE_RATE = CLASS + 13, CLASS + 14, CLASS + 15
NODMA = "/sys/module/agmodinst/parameters/nodma"     # 0 = DMA, 2 = slow reads without DMA
LANES, LANE_LIMIT = 16, 1000        # samples per group; codes a lane may differ from the others


class CardError(RuntimeError):
    """The card, the library or the setup reported a problem."""


@dataclass
class Capture:
    raw: np.ndarray                 # int16 codes
    rate: float                     # samples per second
    scale: float                    # volts = raw * scale + offset
    offset: float
    lanes: np.ndarray = field(repr=False, default=None)  # mean of each of the 16 lanes minus their median

    @property
    def volts(self):
        return self.raw * np.float32(self.scale) + np.float32(self.offset)

    @property
    def time(self):
        return np.arange(len(self.raw)) / self.rate

    @property
    def lanes_ok(self):
        return bool(np.all(np.abs(self.lanes) < LANE_LIMIT))


def _lane_offsets(raw):
    n = min(len(raw), 1_600_000) // LANES * LANES
    if n == 0:
        return np.zeros(LANES)
    m = raw[:n].reshape(-1, LANES).mean(axis=0)
    return m - np.median(m)


def _find(path):
    full = os.path.join(ROOT, path)
    if not os.path.exists(full):
        raise CardError(f"{full} is missing: are all the packages installed?")
    return full


def _load_library():
    """Load the write guard first, so that its functions replace the library's, then the vendor libraries."""
    mode = os.RTLD_NOW | os.RTLD_GLOBAL
    guard = C.CDLL(_find("usr/lib/u5303a/guard.so"), mode=mode)
    C.CDLL(_find("usr/lib/libKtVisa.so"), mode=mode)
    lib = C.CDLL(_find("usr/lib/libAgMD2.so"), mode=mode)
    # The EEPROM "write enable" slot (0x50) in the library's own function table must lead to the guard.
    name = "_ZN3HWC6Summit18EepromDriverM95M0115EnableWriteDataEv"
    table = C.c_void_p.in_dll(lib, "_ZTVN3HWC6Summit18EepromDriverM95M01E")
    slot = C.c_void_p.from_address(C.addressof(table) + 16 + 0x50).value
    if slot != C.cast(getattr(guard, name), C.c_void_p).value:
        raise CardError("the write guard is not active, not opening the card")
    i32, i64, f64, s, b = C.c_int32, C.c_int64, C.c_double, C.c_char_p, C.c_uint16
    ses, attr, p = C.c_uint32, C.c_uint32, C.POINTER
    for fn, args in {
        "InitWithOptions": [s, b, b, s, p(ses)], "close": [ses], "GetError": [ses, p(i32), i32, s],
        "SelfCalibrate": [ses], "InitiateAcquisition": [ses], "SendSoftwareTrigger": [ses], "Abort": [ses],
        "WaitForAcquisitionComplete": [ses, i32], "ConfigureChannel": [ses, s, f64, f64, i32, b],
        "ConfigureEdgeTriggerSource": [ses, s, f64, i32],
        "SetAttributeViInt64": [ses, s, attr, i64], "SetAttributeViReal64": [ses, s, attr, f64],
        "GetAttributeViReal64": [ses, s, attr, p(f64)], "GetAttributeViBoolean": [ses, s, attr, p(b)],
        "GetAttributeViString": [ses, s, attr, i32, s], "SetAttributeViString": [ses, s, attr, s],
        "QueryMinWaveformMemory": [ses, i32, i64, i64, i64, p(i64)],
        "FetchWaveformInt16": [ses, s, i64, p(C.c_int16)] + [p(i64)] * 2 + [p(f64)] * 6,
    }.items():
        f = getattr(lib, "AgMD2_" + fn)
        f.argtypes, f.restype = args, i32
    return lib


def check_setup():
    """Catch the known setup problems before the library opens the card."""
    from . import bridge
    hint = "run `sudo u5303a-setup` first"
    if not (os.path.exists("/dev/agmod0") and os.path.exists("/dev/agmodinst")):
        raise CardError("the card's device files do not exist: " + hint)
    with open(NODMA) as f:
        nodma = int(f.read())
    if nodma == 1:
        raise CardError("the module has nodma=1, which returns scrambled data: use 0 (DMA) or 2 (no DMA)")
    with open(bridge.DEVICE, "r+b", buffering=0) as f:
        status, entry0 = bridge.read_card(f, 0x280040), bridge.read_bridge(f, bridge.CARD0)[0]
    if status == 0xFFFFFFFF:
        raise CardError("the card does not answer, the bridge fix is missing: " + hint)
    if nodma == 0 and entry0 != 0x80000000:
        raise CardError("the bridge's DMA fix is missing: " + hint)


def _lock_card():
    """Only one program at a time may use the card. The lock ends with the process."""
    f = open(NODMA)
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        raise CardError("another program or notebook has the card open: close it there first") from None
    return f


@contextlib.contextmanager
def _without_dma():
    """Self-calibration by DMA sometimes hangs the card's DMA engine, so it runs with slow reads."""
    with open(NODMA) as f:
        dma = int(f.read()) == 0
    if dma:
        try:
            with open(NODMA, "w") as f:
                f.write("2")
        except PermissionError:
            raise CardError("no permission to switch DMA off for the calibration: run the newest u5303a-setup") from None
    try:
        yield
    finally:
        if dma:
            with open(NODMA, "w") as f:
                f.write("0")


class U5303A:
    def __init__(self, resource=RESOURCE, simulate=False):
        self._s = C.c_uint32(0)
        self._open = False
        self._lock = None
        self._channels = {}
        self._size = None
        self._calibrated_for = None
        if not simulate:
            if not os.path.exists(NODMA):
                raise CardError("the kernel module is not loaded: run `sudo u5303a-setup` first")
            self._lock = _lock_card()
        try:
            self._start(resource, simulate)
        except BaseException:
            self._unlock()
            raise

    def _unlock(self):
        if self._lock:
            self._lock.close()
            self._lock = None

    def _start(self, resource, simulate):
        if not simulate:
            check_setup()
        self._lib = _load_library()
        options = f"Simulate={'true' if simulate else 'false'}, DriverSetup= Model=U5303A"
        old = os.getcwd()
        os.chdir(_find("usr/lib/firmware/md2"))  # the library looks for the FPGA file here
        try:
            self._do("InitWithOptions", resource.encode(), 0, 0, options.encode(), C.byref(self._s), session=False)
        finally:
            os.chdir(old)
        self._open = True
        try:
            flag = C.c_uint16()
            self._do("GetAttributeViBoolean", b"", SIMULATE, C.byref(flag))
            self.simulated = bool(flag.value)
            if self.simulated != bool(simulate):
                raise CardError("the library did not open the card in the requested mode")
            self._do("SetAttributeViInt64", b"", RECORDS, 1)
            self.configure()
        except BaseException:
            self.close()
            raise

    def _do(self, name, *args, session=True):
        r = getattr(self._lib, "AgMD2_" + name)(*((self._s,) if session else ()), *args)
        if r == 0:
            return
        code, text = C.c_int32(), C.create_string_buffer(2048)
        self._lib.AgMD2_GetError(self._s, C.byref(code), len(text), text)
        message = f"{name}: {r & 0xFFFFFFFF:#010x} {text.value.decode(errors='replace').strip()}"
        if r < 0:
            raise CardError(message)
        warnings.warn(message, stacklevel=3)

    def _text(self, attribute):
        buf = C.create_string_buffer(512)
        self._do("GetAttributeViString", b"", attribute, len(buf), buf)
        return buf.value.decode(errors="replace")

    def info(self):
        return {"model": self._text(MODEL), "serial": self._text(SERIAL), "options": self._text(OPTIONS),
                "firmware": self._text(FIRMWARE), "sample_rate": self.sample_rate, "simulated": self.simulated}

    @property
    def sample_rate(self):
        v = C.c_double()
        self._do("GetAttributeViReal64", b"", SAMPLE_RATE, C.byref(v))
        return v.value

    @sample_rate.setter
    def sample_rate(self, value):
        self._do("SetAttributeViReal64", b"", SAMPLE_RATE, float(value))
        self._calibrated_for = None

    def _channel(self, ch, range_v, offset_v):
        self._do("ConfigureChannel", b"Channel%d" % ch, range_v, offset_v, 1, 1)     # 1 = DC, enabled

    def configure(self, channel=None, range_v=1.0, offset_v=0.0):
        """Set one channel (1 or 2) or both (None). range_v is the full scale: 1.0 or 2.0 V. Inputs are 50 ohm."""
        if range_v not in (1.0, 2.0):
            raise ValueError("range_v must be 1.0 or 2.0")
        if abs(offset_v) > 2 * range_v:
            raise ValueError("offset_v must be within 2 x range_v")
        if channel not in (None, 1, 2):
            raise ValueError("channel must be 1, 2 or None")
        for ch in (1, 2) if channel is None else (channel,):
            self._channel(ch, float(range_v), float(offset_v))
            self._channels[ch] = (float(range_v), float(offset_v))

    def _ranges(self):
        return tuple(self._channels[ch][0] for ch in (1, 2))

    def calibrate(self):
        """Self-calibration, then clear the -2048 shift: change the offset once, go back, check the lanes."""
        self._size_to(160_000)
        with contextlib.nullcontext() if self.simulated else _without_dma():
            self._do("SelfCalibrate")
        self._calibrated_for = self._ranges()
        for _ in range(3):
            for ch, (r, o) in self._channels.items():
                self._channel(ch, r, o + 0.1 * r if o <= 0 else o - 0.1 * r)
            self._acquire(None, 2.0)
            for ch, (r, o) in self._channels.items():
                self._channel(ch, r, o)
            self._acquire(None, 2.0)
            if all(self._fetch(ch).lanes_ok for ch in (1, 2)):
                return
        warnings.warn("some samples are still shifted after 3 tries: check Capture.lanes", stacklevel=2)

    def _size_to(self, samples):
        if samples != self._size:
            self._do("SetAttributeViInt64", b"", RECORD_SIZE, samples)
            self._size = samples

    def _acquire(self, trigger, timeout_s):
        self._do("InitiateAcquisition")
        try:
            if trigger is None:
                self._do("SendSoftwareTrigger")
            self._do("WaitForAcquisitionComplete", int(timeout_s * 1000))
        except BaseException:
            self._lib.AgMD2_Abort(self._s)
            raise

    def _fetch(self, ch):
        need, points, first = C.c_int64(), C.c_int64(), C.c_int64()
        self._do("QueryMinWaveformMemory", 16, 1, 0, self._size, C.byref(need))
        buf = np.zeros(need.value, dtype=np.int16)
        x0, xs, xf, dx, scale, offset = (C.c_double() for _ in range(6))
        self._do("FetchWaveformInt16", b"Channel%d" % ch, buf.size, buf.ctypes.data_as(C.POINTER(C.c_int16)),
                 *map(C.byref, (points, first, x0, xs, xf, dx, scale, offset)))
        raw = buf[first.value:first.value + points.value]
        if len(raw) != self._size:
            raise CardError(f"asked for {self._size} samples, got {len(raw)}")
        return Capture(raw, 1 / dx.value, scale.value, offset.value, _lane_offsets(raw))

    def capture(self, samples=100_000, channels=(1, 2), trigger=None, level_v=0.0, rising=True, timeout_s=2.0):
        """Capture one record; returns {channel: Capture}.

        trigger: None starts at once; "Internal1" / "Internal2" wait for an edge on that input,
        "External1" for one on the trigger input. Calibrates first when needed.
        """
        if self._calibrated_for != self._ranges():
            self.calibrate()
        self._size_to(int(samples))
        if trigger is not None:
            self._do("ConfigureEdgeTriggerSource", trigger.encode(), float(level_v), 1 if rising else 0)
            self._do("SetAttributeViString", b"", CLASS + 1, trigger.encode())
        self._acquire(trigger, timeout_s)
        data = {ch: self._fetch(ch) for ch in channels}
        for ch, c in data.items():
            if not c.lanes_ok:
                warnings.warn(f"channel {ch}: some of the 16 lanes are shifted, call calibrate() again", stacklevel=2)
        return data

    def close(self):
        if self._open:
            self._open = False
            try:
                self._do("close")
            finally:
                self._unlock()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def main():
    ap = argparse.ArgumentParser(prog="u5303a", description="U5303A: show the card, or capture both channels to a .npz file")
    ap.add_argument("command", choices=["info", "capture"])
    ap.add_argument("-n", "--samples", type=int, default=100_000)
    ap.add_argument("-r", "--range", type=float, default=1.0, choices=[1.0, 2.0])
    ap.add_argument("-t", "--trigger", help="Internal1, Internal2 or External1 (default: start at once)")
    ap.add_argument("-l", "--level", type=float, default=0.0, help="trigger level in volts")
    ap.add_argument("-o", "--output", help="file to save, for example data.npz")
    ap.add_argument("--simulate", action="store_true")
    a = ap.parse_args()
    try:
        _run(a)
    except CardError as e:
        sys.exit(f"ERROR: {e}")


def _run(a):
    with U5303A(simulate=a.simulate) as card:
        if a.command == "info":
            for k, v in card.info().items():
                print(f"{k:12} {v}")
            return
        card.configure(range_v=a.range)
        data = card.capture(a.samples, trigger=a.trigger, level_v=a.level)
    for ch, c in data.items():
        v = c.volts
        print(f"channel {ch}: {len(v)} samples at {c.rate / 1e9:.3g} GS/s, mean {v.mean() * 1e3:.3f} mV, "
              f"rms noise/signal {v.std() * 1e3:.3f} mV, min {v.min() * 1e3:.2f}, max {v.max() * 1e3:.2f} mV, "
              f"lanes {'OK' if c.lanes_ok else 'SHIFTED'}")
    if a.output:
        np.savez(a.output, ch1=data[1].volts, ch2=data[2].volts, rate=data[1].rate)
        print("saved", a.output)
