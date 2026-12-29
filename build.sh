#!/bin/bash
# ./build.sh <unpacked LinuxMD2-2.5.1 folder>: makes the .deb files in dist/. No root needed, installs nothing.
set -euo pipefail
cd "$(dirname "$0")"
[ $# = 1 ] || { echo "usage: $0 <unpacked LinuxMD2-2.5.1-0.72847M folder>"; exit 2; }
V=$1/debian-10
MODULE=3.5.5.1 PYTHON=1.0.0
VENDOR=(ktvisa_2.2.4-0.72846_amd64.deb md2-driver_2.5.9-0.72851_amd64.deb md2-firmware_2.5.9-0.72851_all.deb)
sed "s#  #  $V/#" vendor.sha256 | sha256sum -c --quiet || { echo "STOP: these are not the expected vendor packages"; exit 1; }

T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
pack() { # <staging folder> <package> <version> <arch>, control fields on stdin
  { printf 'Package: %s\nVersion: %s\nArchitecture: %s\nMaintainer: %s\nInstalled-Size: %s\n' \
      "$2" "$3" "$4" "${DEB_MAINTAINER:-U5303A local build <root@localhost>}" "$(du -sk "$1" | cut -f1)"; cat; } > "$T/control"
  chmod -R u+rwX,go+rX,go-w "$1"
  mkdir -p "$1/DEBIAN"; cp "$T/control" "$1/DEBIAN/control"
  [ ! -d "$T/scripts-$2" ] || install -m 755 "$T/scripts-$2"/* "$1/DEBIAN/"
  dpkg-deb --root-owner-group --build "$1" "dist/$2_$3_$4.deb" >/dev/null
}
rm -rf dist; mkdir dist

# 1. The fixed kernel module, as DKMS source
dpkg-deb -x "$V/agmodinst-dkms_3.5.5_all.deb" "$T/vendor"
A=$T/module; S=$A/usr/src/agmodinst-$MODULE
python3 -I module/apply.py "$T/vendor/usr/src/agmodinst-3.5.5" "$S"
cp module/dkms.conf "$S/"
install -Dm644 "$T/vendor/usr/share/doc/agmodinst-dkms/copyright" "$A/usr/share/doc/agmodinst-dkms/copyright"
# u5303a-setup loads the module, after preparing the IOMMU: it must not load by itself at boot.
mkdir -p "$A/usr/lib/modprobe.d"; echo "blacklist agmodinst" > "$A/usr/lib/modprobe.d/agmodinst.conf"
mkdir "$T/scripts-agmodinst-dkms"
cat > "$T/scripts-agmodinst-dkms/postinst" <<X
#!/bin/sh
set -e
if [ "\$1" = configure ]; then /usr/lib/dkms/common.postinst agmodinst $MODULE /usr/share/agmodinst-dkms "" "\$2"; fi
X
cat > "$T/scripts-agmodinst-dkms/prerm" <<X
#!/bin/sh
set -e
case "\$1" in remove|upgrade|deconfigure)
  if [ -d /var/lib/dkms/agmodinst/$MODULE ]; then dkms remove -m agmodinst -v $MODULE --all; fi ;;
esac
X
pack "$A" agmodinst-dkms $MODULE all <<X
Depends: dkms (>= 3), linux-headers-amd64 | linux-headers
Section: non-free/kernel
Priority: optional
Description: Keysight agmodinst kernel module with fixes for Linux 6.12
 Vendor module 3.5.5 with DMA, locking and error handling fixes.
 Built locally from the vendor's package. Do not redistribute.
X

# 2. The Python driver, the write guard and the setup command
B=$T/python; mkdir -p "$B/usr/lib/python3/dist-packages/u5303a" "$B/usr/lib/u5303a"
install -m644 python/u5303a/*.py "$B/usr/lib/python3/dist-packages/u5303a/"
gcc -O2 -fPIC -shared -w guard/guard.c -o "$B/usr/lib/u5303a/guard.so"
install -Dm755 setup/u5303a-setup "$B/usr/sbin/u5303a-setup"
install -Dm644 python/example.py "$B/usr/share/doc/python3-u5303a/examples/example.py"
install -m644 README.md docs/FINDINGS.md "$B/usr/share/doc/python3-u5303a/"
mkdir -p "$B/usr/bin"; printf '#!/bin/sh\nexec /usr/bin/python3 -m u5303a "$@"\n' > "$B/usr/bin/u5303a"; chmod 755 "$B/usr/bin/u5303a"
pack "$B" python3-u5303a $PYTHON amd64 <<X
Depends: python3, python3-numpy, libc6, kmod, agmodinst-dkms (>= $MODULE), ktvisa (= 2.2.4-0.72846), md2-driver (= 2.5.9-0.72851), md2-firmware (= 2.5.9-0.72851)
Section: python
Priority: optional
Description: Python driver and setup command for the U5303A digitizer
 Capture from Python or the command line. Blocks the vendor library's
 flash and EEPROM write functions.
X

# 3. The three vendor packages they need, unchanged
for f in "${VENDOR[@]}"; do cp "$V/$f" dist/; done
echo "Built in dist/ (contains vendor software: do not publish these files):"; ls -1sh dist
