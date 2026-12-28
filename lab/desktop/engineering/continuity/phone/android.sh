#!/usr/bin/env bash
# Linux-only driver for an uninstalled Android-x86 live image. No route to the public network.
set -euo pipefail
umask 077
: "${Q:?QEMU prefix}" "${V:?private directory containing the extracted Android kit}"
cd "$V"
[[ $(stat -c %a .) == 700 && $(id -u) != 0 ]]
export HOME="$V" TMPDIR="$V" ADB_SERVER_SOCKET="localfilesystem:$V/adb.sock"
export PATH="$V/usr/bin:$Q/bin:/usr/bin" LD_LIBRARY_PATH="$V/usr/lib:$Q/lib"
exec unshare -Ucn --keep-caps -- bash -ec '
    ip link set lo up
    exec setpriv --ambient-caps=-all --inh-caps=-all bash -e -s
' <<'ISOLATED'
export ADB_MDNS=0
[[ ! -S adb.sock ]] || { echo 'Use a dedicated kit directory with no existing bridge' >&2; exit 2; }
qemu-system-x86_64 -L "$Q/share/qemu" -machine pc,accel=kvm -cpu host -smp 3 -m 2560 \
    -nodefaults -no-user-config -display none -no-reboot -serial unix:console,server=on,wait=off -monitor unix:monitor,server=on,wait=off \
    -device VGA -usb -device usb-tablet -nic user,model=virtio-net-pci,restrict=on,hostfwd=tcp:127.0.0.1:15555-:5555 \
    -cdrom android.iso -kernel kernel -initrd initrd.img -append 'root=/dev/ram0 console=ttyS0 nomodeset vga=0x344 SETUPWIZARD=0 SRC= DATA=' &
vm=$!
trap 'adb kill-server; rm -f adb.sock; kill "$vm" 2>/dev/null || true' EXIT
adb start-server
# Restricted SLIRP has no access to an upstream Wi-Fi network. Assign the guest NIC locally.
python3 - <<'PY'
import socket, time
start = time.monotonic()
while time.monotonic() - start < 60:
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(2)
        try:
            s.connect('console')
            s.sendall(b'\nif [ "$(getprop sys.logbootcomplete)" = 1 ] && [ "$(getprop sys.boot_completed)" = 1 ]; then ifconfig wifi_eth 10.0.2.15 netmask 255.255.255.0 up && ip rule add to 10.0.2.0/24 priority 30000 lookup main && echo nic-$(getprop init.svc.adbd); fi\n')
            data = b''
            while b'nic-running' not in data:
                part = s.recv(4096)
                if not part:
                    raise SystemExit('guest exited')
                data += part
            break
        except (FileNotFoundError, TimeoutError):
            time.sleep(1)
else:
    raise SystemExit('guest interface unavailable')
PY
# Finish first-run activity initialization over the independent console
# before opening a transport to adbd. No installer traffic during boot.
python3 - <<'PY'
import socket
with socket.socket(socket.AF_UNIX) as s:
    s.settimeout(20)
    s.connect('console')
    s.sendall(b'\nam start -W -a android.settings.SETTINGS && echo activity-$(getprop init.svc.adbd)\n')
    data = b''
    while b'activity-running' not in data:
        chunk = s.recv(4096)
        if not chunk:
            raise SystemExit('activity unavailable')
        data += chunk
PY
timeout 12 adb connect 127.0.0.1:15555
timeout 15 adb -s 127.0.0.1:15555 wait-for-device
# Avoid streamed install and check the registered package.
adb -s 127.0.0.1:15555 push browser.apk /data/local/tmp/reader.apk
adb -s 127.0.0.1:15555 shell -n pm install /data/local/tmp/reader.apk
adb -s 127.0.0.1:15555 shell -n pm path acr.browser.lightning | grep -q ^package:
echo "Android seat ready"
wait "$vm"
ISOLATED
