#include <stddef.h>
#include <stdint.h>
size_t json_scan_ref(const uint8_t *p, size_t n) {
    size_t i = 0;
    for (; i < n; i++)
        if (p[i] == '"' || p[i] == '\\' || p[i] < 0x20) break;
    return i;
}
