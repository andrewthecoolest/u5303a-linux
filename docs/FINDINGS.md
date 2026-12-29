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
| 7 | After a period of normal operation, every self-calibration failed with `Invalid segment index for record #0` | **open**: DMA completes without a timeout, but the library receives wrong data | none yet |

The bridge changes are in live registers only. A power-off or a card reset removes them.

## Results

- Self-calibration and captures on both channels at 1.6 GS/s, inputs open.
- 1, 10 and 100 million samples per channel by DMA at 600 to 650 MB/s, no missing or repeated 4 KB pages.
- Noise with open inputs: 0.30 mV rms (channel 1) and 0.35 mV rms (channel 2) on the 1 V range.

## Not tested

A real input signal, edge and external triggers, the 2 V range, other sample rates, 3.2 GS/s interleaving,
`autostart=1`, more than one card, other computers and other kernel series.
