"""elf_text.py IN.o OUT: copy .text of an ELF64 object to OUT (mode 755). The .text already holds a hand-written ELF header."""
import os, struct, sys
d = open(sys.argv[1], 'rb').read()
shoff, = struct.unpack_from('<Q', d, 0x28)
shentsize, shnum, shstr = struct.unpack_from('<HHH', d, 0x3A)
sec = [struct.unpack_from('<IIQQQQIIQQ', d, shoff + i * shentsize) for i in range(shnum)]
name = lambda s: d[sec[shstr][4] + s[0]:].split(b'\0')[0]
if any(name(s) in (b'.rela.text', b'.rel.text') and s[5] for s in sec):
    sys.exit('relocations left in .text: use only local pc-relative references')
t = next(s for s in sec if name(s) == b'.text')
open(sys.argv[2], 'wb').write(d[t[4]:t[4] + t[5]])
os.chmod(sys.argv[2], 0o755)
