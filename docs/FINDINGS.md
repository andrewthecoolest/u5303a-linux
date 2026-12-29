# What was found on the U5303A

Tested on one card (options CH2, LX2, F10, DGT, INT, M40, SR2) in one computer: Threadripper PRO 3995WX,
Debian 13, kernel 6.12.122, vendor library MD2 2.5.9.

| # | Problem | Cause | Solution |
|---|---|---|---|
| 1 | The vendor's kernel module could corrupt memory or crash | failed or timed-out DMA was not handled, missing checks and locking | `module/changes/` |
| 2 | The card reads as all ones, as if dead | its PLX PEX 8624 bridge accepts requests only from PCI bus 00 | entry 31 of the live host table is set to the slot's root bus |
| 3 | IOMMU page fault from function 7 of the card, DMA times out | the bridge uses the index of the matching table entry as the function number of the card's requests | entries 0 and 7 of the live card table are swapped |
| 4 | DMA still times out after a failed DMA | probably a stuck DMA engine | full power cycle, then setup before the first DMA |
| 5 | Self-calibration fails with `nodma=1` | that mode returns scrambled data | use `nodma=0` (DMA) or `nodma=2` (slow, no DMA) |
| 6 | Up to 4 of every 16 samples are 2048 codes (31 mV on the 1 V range) too low after opening | probably lane timing between converter and FPGA (not proven) | change the input offset once and go back; `calibrate()` does this and checks the lanes |
| 7 | A DMA transfer never finished (`ReadBurst failed`), or returned wrong data (`Invalid segment index for record #0`) | the DMA engine sometimes ran with the size of the previous transfer: a new setting had not taken effect. Why is not proven, probably the settings were written too fast after the previous transfer | since module 3.5.5.7 every setting is read back, and written again if needed, before the engine is started |

The bridge changes are in live registers only. A power-off or a card reset removes them.

## Results

- Self-calibration and captures on both channels at 1.6 GS/s, inputs open.
- 1, 10 and 100 million samples per channel by DMA at 600 to 650 MB/s, no missing or repeated 4 KB pages.
- Noise with open inputs: 0.30 mV rms (channel 1) and 0.35 mV rms (channel 2) on the 1 V range.
- 30 rounds of self-calibration without DMA, each followed by a 2 million sample DMA capture, all passed. Before
  that change, one run of sessions failed at the 8th calibration.
- Generator set to 500 mVpp: 496.7 mVpp measured for a 1 MHz sine, 502.2 mVpp for a 10 kHz pulse.

## DMA modes

The module parameter `dma_mode` selects how data reaches the program: 1 (default) uses a fixed buffer and one
descriptor, 2 a fixed buffer without a descriptor, 0 the original way, straight into the program's memory.

| Test of module 3.5.5.7, every capture read twice and compared | Mode 1 | Mode 2 |
|---|---|---|
| 1 minute with 56 calibrations by DMA | 280 captures, no error | 280 captures, no error |
| 15 minutes with 5 calibrations by DMA | 48,310 captures, no error | not run |

Before this version the same kind of test failed within seconds, at best after 55 captures. In the passed tests no setting
had to be written twice (`dma_reg_retries` stayed 0), so reading it back seems to be enough. Mode 0 was not tested
with this version. Other counters: `dma_short`, `dma_restarts`, `dma_recoveries`.

A DMA engine that is stuck can also be reset without a power cycle: reload the module with `u5303a-setup`, then open
the card with the `reset` argument of `AgMD2_InitWithOptions` set. This reloads the FPGA that contains the engine.
Tested once.

## Not tested

Edge and external triggers, other sample rates, 3.2 GS/s interleaving, `autostart=1` with module 3.5.5.7, more than one card, other
computers and other kernel series.
