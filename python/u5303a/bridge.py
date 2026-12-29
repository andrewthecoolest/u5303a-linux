#!/usr/bin/env python3
"""The two live fixes for the card's PLX PEX 8624 bridge, and reads of single registers.

  bridge.py status                  show the entries (reads only)
  bridge.py apply --host-bus 60     let requests from bus 60 (hex), device 0 in; send DMA out as function 0
  bridge.py undo  --host-bus 60     put the original entries back

Only live registers are written: everything is gone after a power-off or a card reset. Nothing is written
unless the entries have exactly the expected values. Do not run it while a program uses the card.
Registers: PEX 8624 data book v1.3, 15-49 (host table) and 14-84 / section 13.2.2 (card table).
"""
import argparse, ctypes, fcntl, struct, sys

DEVICE = "/dev/agmod0"
READ, READ_WRITE = ((0x8000 << 16) | (n << 2) for n in (0x840, 0x845))
READ_BAR0, WRITE_BAR0 = 0x40000000, 0x30000000
HOST31, CARD0, CARD7 = 0x11DF0, 0x10D94, 0x10DB0
HOST_ORIGINAL = 0x00F900F1                          # entries 30 and 31: 00:1e and 00:1f
CARD_ORIGINAL, CARD_SWAPPED = (0x80000400, 0x80000000), (0x80000000, 0x80000400)


def _call(f, code, words, out_size):
    inb = (ctypes.c_uint32 * len(words))(*words)
    outb = ctypes.create_string_buffer(max(out_size, 4))
    ret = ctypes.c_uint64(0)
    fcntl.ioctl(f, code, bytearray(struct.pack("=5Q2I", ctypes.addressof(inb), 4 * len(words), ctypes.addressof(outb),
                                               max(out_size, 4), ctypes.addressof(ret), 0, 0)))
    return outb.raw[:ret.value]


def read_card(f, offset):
    """One 32-bit register behind the bridge (BAR2)."""
    return struct.unpack("=I", _call(f, READ, [offset, 1], 4))[0]


def read_bridge(f, *offsets):
    words = [len(offsets), len(offsets)]
    for o in offsets:
        words += [READ_BAR0 | o, 0]
    return struct.unpack(f"={len(offsets)}I", _call(f, READ_WRITE, words, 4 * len(offsets)))


def _write_bridge(f, *pairs):
    words = [len(pairs), 0]
    for offset, value in pairs:
        words += [WRITE_BAR0 | offset, value]
    _call(f, READ_WRITE, words, 0)


def _change(f, name, offsets, old, new, writes):
    now = read_bridge(f, *offsets)
    show = lambda values: " ".join(f"{v:#010x}" for v in values)
    if now == new:
        print(f"{name}: already {show(new)}")
        return
    if now != old:
        sys.exit(f"REFUSED: {name} is {show(now)}, expected {show(old)}. Nothing written to it.")
    _write_bridge(f, *writes)
    now = read_bridge(f, *offsets)
    print(f"{name}: {show(old)} -> {show(now)}")
    if now != new:
        sys.exit(f"BAD: {name} did not keep the new value")


def main():
    ap = argparse.ArgumentParser(description="Live fixes for the U5303A's PCIe bridge")
    ap.add_argument("command", choices=["status", "apply", "undo"])
    ap.add_argument("--host-bus", type=lambda s: int(s, 16), help="PCI bus of the slot's root port, in hex")
    a = ap.parse_args()
    if a.command != "status" and (a.host_bus is None or not 0 <= a.host_bus <= 255):
        ap.error("--host-bus is needed (00 to ff)")
    with open(DEVICE, "r+b", buffering=0) as f:
        if a.command == "status":
            for name, offset in (("host entries 30/31", HOST31), ("card entry 0", CARD0), ("card entry 7", CARD7)):
                print(f"{name:19} {read_bridge(f, offset)[0]:#010x}")
            return
        undo = a.command == "undo"
        if a.host_bus == 0:
            print("host table: bus 00 is already allowed, nothing to do")
        else:
            allowed = ((a.host_bus << 8 | 1) << 16) | (HOST_ORIGINAL & 0xFFFF)
            old, new = (allowed, HOST_ORIGINAL) if undo else (HOST_ORIGINAL, allowed)
            _change(f, "host table", (HOST31,), (old,), (new,), [(HOST31, new)])
        old, new = (CARD_SWAPPED, CARD_ORIGINAL) if undo else (CARD_ORIGINAL, CARD_SWAPPED)
        # Entry 7 is disabled first, so that no sender is ever listed twice.
        _change(f, "card table", (CARD0, CARD7), old, new, [(CARD7, 0), (CARD0, new[0]), (CARD7, new[1])])
        if not undo and read_card(f, 0x280040) == 0xFFFFFFFF:
            sys.exit("BAD: the card still does not answer (all ones)")
    print("OK")


if __name__ == "__main__":
    main()
