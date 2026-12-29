# U5303A digitizer on Debian 13

Use the Keysight / Acqiris U5303A PCIe digitizer (12 bit, two channels at 1.6 GS/s) on Debian 13 "trixie"
with kernel 6.12, from Python or the command line.

This project provides:

- fixes for the vendor's `agmodinst` 3.5.5 kernel module, packaged for DKMS
- a setup command that configures the card's PCIe bridge so that the card answers and DMA works
- a small Python driver that returns NumPy arrays
- a guard that blocks the vendor library's flash and EEPROM write functions

This is an unofficial project. It is not made, supported or endorsed by Keysight or Acqiris.

## Status

Experimental. Developed and tested with one card in one computer.

| Works | Not tested |
|---|---|
| Self-calibration, both channels at 1.6 GS/s | Measurements of a real input signal |
| DMA captures up to 100 million samples per channel, about 650 MB/s | Edge and external triggers |
| 1 V range | 2 V range, other sample rates |
| Simulation without a card | 3.2 GS/s interleaved mode, several cards, other kernels |

The packages have been built and their contents tested, but installing them with `apt` and running
`u5303a-setup` from the installed package have not been tested yet.

### Known issues

- Self-calibration can start to fail with `Invalid segment index for record #0` after a period of normal
  operation. The cause is not known yet.
- The card's bridge settings are lost at every power-off, so `u5303a-setup` is needed after each power-on.

See [docs/FINDINGS.md](docs/FINDINGS.md) for the technical details.

## Requirements

- Debian 13, amd64, kernel 6.12
- A U5303A with the IOMMU enabled in the BIOS
- Keysight's `LinuxMD2-2.5.1-0.72847M` software download

The vendor's library, kernel module and FPGA files are proprietary and are not included. The build script
takes them from your own copy of the download and checks them against known checksums.

## Build and install

```
sudo apt install build-essential python3 dkms linux-headers-amd64
./build.sh /path/to/LinuxMD2-2.5.1-0.72847M
sudo apt install ./dist/*.deb
```

If the vendor's own `agmodinst-dkms` package was installed before, remove it first with
`sudo apt purge agmodinst-dkms`. With Secure Boot, the DKMS signing key must be enrolled.

The packages in `dist/` contain vendor software and must not be redistributed.

| Package | Content |
|---|---|
| `agmodinst-dkms` | the vendor's kernel module with the fixes from this project |
| `python3-u5303a` | Python driver, write guard, `u5303a` and `u5303a-setup` |
| `ktvisa`, `md2-driver`, `md2-firmware` | the vendor's packages, unchanged |

## Usage

After each power-on, with no virtual machine using the card:

```
sudo u5303a-setup
```

It ends with `READY`. If it prints `STOP`, `REFUSED` or `BAD`, do not use the card.

From the command line:

```
u5303a info
u5303a capture -n 1000000 -o data.npz
```

From Python:

```python
from u5303a import U5303A

with U5303A() as card:                  # U5303A(simulate=True) needs no card
    card.configure(range_v=1.0)         # 1 V or 2 V full scale, DC coupled, 50 ohm
    data = card.capture(1_000_000)      # calibrates first when needed
    print(data[1].volts, data[1].rate)  # channel 1 in volts, samples per second
```

`sudo u5303a-setup --unload` unloads the kernel module.

After a DMA timeout, switch the computer off completely, including the power supply, and run the setup again.

## Safety

- **Input limit on the 1 V range: 3.6 V peak, 3 V rms, into 50 ohm.**
- The setup command changes two tables in the card's live bridge registers. Nothing is stored on the card, and
  nothing is written if the registers do not hold the expected values.
- The write guard protects only programs that use this Python driver, not other programs that use the vendor library.
- The vendor's `md2-updatefirmware` and `md2-loadeeprom` tools can rewrite the card's flash. They are not
  needed and are not installed by this project.
- Use at your own risk. There is no warranty.

## Repository layout

| Path | Content |
|---|---|
| `build.sh`, `vendor.sha256` | package build and checksums of the vendor files |
| `module/` | kernel module changes, as added lines and line numbers |
| `python/` | Python driver and example |
| `setup/` | setup command |
| `guard/` | flash and EEPROM write guard |
| `docs/` | technical findings |

## Trademarks

Keysight and Acqiris are trademarks of their owners. `agmodinst`, MD2 and the related files are copyright
Keysight Technologies. The changes in `module/changes/` apply to that code and repeat some of its lines.
