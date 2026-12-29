"""Capture both channels, then show the strongest frequency on channel 1."""
import numpy as np
from u5303a import U5303A

with U5303A() as card:                      # U5303A(simulate=True) to try it without the card
    print(card.info())
    card.configure(range_v=1.0)
    c = card.capture(2_000_000)[1]

v = c.volts - c.volts.mean()
spectrum = np.abs(np.fft.rfft(v * np.hanning(len(v))))
print(f"strongest frequency: {np.argmax(spectrum) * c.rate / len(v) / 1e6:.4f} MHz, peak to peak {np.ptp(v) * 1e3:.2f} mV")
