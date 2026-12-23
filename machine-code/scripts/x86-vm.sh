#!/bin/sh
# Run static x86-64 Linux programs on a real x86-64 kernel (qemu TCG) from an Apple Silicon Mac. Rosetta hides bugs
# that this shows: rcx and r11 after a syscall, the red zone under a signal, strict ELF loading, missing CPU features.
# Right for results, wrong for speed. Needs Apple `container` started (container system start) and the network.
#   scripts/x86-vm.sh [-cpu Nehalem] 'echo hi | /w/prog; echo rc $?' prog [more files]
# The files are in /w in the VM, with busybox tools. Output is the console; the exit code is that of the command.
set -e
cpu=Haswell; [ "$1" = -cpu ] && { cpu=$2; shift 2; }
[ $# -ge 2 ] || { sed -n '2,7s/^# *//p' "$0" >&2; exit 2; }
command -v container >/dev/null || { echo "x86-vm: needs Apple container (or run the steps in this file on any Linux)" >&2; exit 3; }
d=$(mktemp -d); trap 'rm -r "$d"' EXIT
printf '%s\n' "$1" > "$d/cmd"; shift
mkdir "$d/f"; cp "$@" "$d/f/"
cat > "$d/init" <<'I'
#!/bin/busybox sh
/bin/busybox --install -s /bin; export PATH=/bin
mount -t proc p /proc; mount -t devtmpfs d /dev; mount -t tmpfs t /tmp
echo; echo VM-BEGIN; sh /cmd 2>&1; echo "VM-END $?"; poweroff -f
I
chmod +x "$d/init"
container run --rm -c 4 -m 3G --dns 1.1.1.1 --platform linux/arm64 -e CPU="$cpu" -v "$d:/d" alpine:3.22 sh -c '
set -e
apk add -q --no-cache qemu-system-x86_64 cpio
mkdir -p /r /i/bin /i/proc /i/dev /i/tmp /i/w
apk --arch x86_64 -q --allow-untrusted --initdb --root /r --no-scripts -X https://dl-cdn.alpinelinux.org/alpine/v3.22/main add linux-virt busybox-static
cp /r/bin/busybox.static /i/bin/busybox; cp /d/f/* /i/w/; cp /d/cmd /d/init /i/
cd /i; find . | cpio -o -H newc 2>/dev/null | gzip > /tmp/i.gz
timeout 280 qemu-system-x86_64 -cpu $CPU -m 1G -nographic -no-reboot -kernel /r/boot/vmlinuz-virt -initrd /tmp/i.gz -append "console=ttyS0 quiet panic=-1"' > "$d/log" 2>&1 || true
tr -d '\r' < "$d/log" | sed -n '/^VM-BEGIN/,/^VM-END/p' | sed '/^VM-/d'
rc=$(tr -d '\r' < "$d/log" | sed -n 's/^VM-END //p')
[ -n "$rc" ] || { echo "x86-vm: no result, last lines:" >&2; tail -5 "$d/log" >&2; exit 4; }
exit "$rc"
