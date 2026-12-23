"""Fixed load layout shared by words, emit and audit.

Every format uses the same offsets from its image base, whatever the code size,
so an adrp/adr/rip displacement written by hand stays right while the code grows.
"""
CODE_OFF = 0x1000        # first code byte (headers live below it)
SLOT_OFF = 0x1000000     # import pointer table (GOT / IAT), 8 bytes per slot
DATA_OFF = 0x2000000     # --data bytes, then --bss zeros

FORMATS = {
    # name: (image base, arch, os)
    "macho-arm64": (0x100000000, "arm64", "darwin"),
    "macho-x86_64": (0x100000000, "x86_64", "darwin"),
    "elf-aarch64": (0x400000, "arm64", "linux"),
    "elf-x86_64": (0x400000, "x86_64", "linux"),
    "pe-x86_64": (0x140000000, "x86_64", "windows"),
}


def addresses(fmt):
    """-> dict(base, code, slots, data) of unslid virtual addresses."""
    base = FORMATS[fmt][0]
    return {"base": base, "code": base + CODE_OFF,
            "slots": base + SLOT_OFF, "data": base + DATA_OFF}



def align(n, a):
    return (n + a - 1) // a * a
