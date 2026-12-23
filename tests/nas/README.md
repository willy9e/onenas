Real NAS layouts, as tests (tests/test_volumes.py).

Each is what a NAS reports about its mounts and devices: `<name>.mountinfo` is `/proc/1/mountinfo`, and
`<name>.lsblk.json` its devices. Settings → Drives & folders → Copy details gives both for any NAS.
They hold mount points, device names, sizes and labels: no file names, serial numbers or addresses.

- `ugreen-dxp8800`: UGOS Pro, four pools (ext4 and btrfs on LVM on RAID 1), three USB drives, the main
  folder in /home (which is /volume2/@home). Before 0.23.1 OneNAS left out /volume1, /volume3 and /volume4,
  called /volume2 "not indexed", and listed eight system volumes.
