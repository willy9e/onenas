"""Build step, only with PHOTO_CHIP=openvino (Dockerfile): Intel's OpenCL driver for its graphics chips,
which the OpenVINO runtime needs to reach one. Debian 13 doesn't carry it, so these are Intel's own
packages from its releases on GitHub (compute-runtime 26.27.39122.11 with the graphics compiler it names),
each checked against its checksum; the build stops if one ever differs.

To move to a newer release: take the four file names from the release's notes
(https://github.com/intel/compute-runtime/releases), and their sha256 sums.

Usage: python get_chip.py <folder>
"""
import hashlib
import sys
import urllib.request
from pathlib import Path

RT = "https://github.com/intel/compute-runtime/releases/download/26.27.39122.11/"
IGC = "https://github.com/intel/intel-graphics-compiler/releases/download/v2.38.2/"
FILES = [
    (IGC + "intel-igc-core-2_2.38.2+22051_amd64.deb", "3dbcbe4e716d62e9bd43a4a476d724cf772b4581dbcdd096d70df382e7ccad7e"),
    (IGC + "intel-igc-opencl-2_2.38.2+22051_amd64.deb", "e265d191590efd5491bfbbd148c144fdd40aea51e0b57f8651130d2da20b8186"),
    (RT + "libigdgmm12_22.10.0_amd64.deb", "6031a63d6e8a12ce61c14efc15f2c8e727061286e3820b8594e6d00615e04d54"),
    (RT + "intel-opencl-icd_26.27.39122.11-0_amd64.deb", "6e447a783c99fb5634df298c135a81165be07db98672df96cdf413d22f3e6ac4"),
]

if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for url, want in FILES:
        name = url.rsplit("/", 1)[1]
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=120) as r:
                    data = r.read()
                break
            except OSError as e:
                if attempt == 2:
                    sys.exit(f"couldn't download {name}: {e}")
        got = hashlib.sha256(data).hexdigest()
        if got != want:
            sys.exit(f"{name}: checksum {got}, expected {want}")
        (out / name).write_bytes(data)
        print(f"{name}: {len(data) / 1e6:.0f} MB, checksum right")
