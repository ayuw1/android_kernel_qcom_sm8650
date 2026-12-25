#define _GNU_SOURCE
#include <stdlib.h>
#include <stdio.h>
#include <stdarg.h>
#include <inttypes.h>
#include <locale.h>
#include <string.h>

/* Wrappers for GLIBC_2.38 symbols needed by the vendored QEMU build
 * (qemu-portable-linux-x64) when run on this host's glibc 2.36.
 * Semantics differ from the real _isoc23 variants only for C23 "0b"
 * literals, which QEMU/glib do not exercise in this test. */

long __isoc23_strtol(const char *n, char **e, int b) { return strtol(n, e, b); }
long long __isoc23_strtoll(const char *n, char **e, int b) { return strtoll(n, e, b); }
unsigned long __isoc23_strtoul(const char *n, char **e, int b) { return strtoul(n, e, b); }
unsigned long long __isoc23_strtoull(const char *n, char **e, int b) { return strtoull(n, e, b); }
intmax_t __isoc23_strtoimax(const char *n, char **e, int b) { return strtoimax(n, e, b); }
uintmax_t __isoc23_strtoumax(const char *n, char **e, int b) { return strtoumax(n, e, b); }
long long __isoc23_strtoll_l(const char *n, char **e, int b, locale_t loc) { (void)loc; return strtoll(n, e, b); }
unsigned long long __isoc23_strtoull_l(const char *n, char **e, int b, locale_t loc) { (void)loc; return strtoull(n, e, b); }

int __isoc23_sscanf(const char *str, const char *fmt, ...) {
    va_list ap; va_start(ap, fmt);
    int r = vsscanf(str, fmt, ap);
    va_end(ap);
    return r;
}
int __isoc23_fscanf(FILE *fp, const char *fmt, ...) {
    va_list ap; va_start(ap, fmt);
    int r = vfscanf(fp, fmt, ap);
    va_end(ap);
    return r;
}
int __isoc23_vfscanf(FILE *fp, const char *fmt, va_list ap) {
    return vfscanf(fp, fmt, ap);
}

size_t strlcpy(char *dst, const char *src, size_t siz) {
    size_t n = strlen(src);
    if (siz) {
        size_t c = n < siz - 1 ? n : siz - 1;
        memcpy(dst, src, c);
        dst[c] = '\0';
    }
    return n;
}
size_t strlcat(char *dst, const char *src, size_t siz) {
    size_t dlen = 0;
    while (dlen < siz && dst[dlen]) dlen++;
    size_t n = strlen(src);
    if (dlen < siz) {
        size_t c = n < siz - dlen - 1 ? n : siz - dlen - 1;
        memcpy(dst + dlen, src, c);
        dst[dlen + c] = '\0';
    }
    return dlen + n;
}
