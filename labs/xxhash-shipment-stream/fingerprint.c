#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include "xxhash.h"

int main(int argc, char **argv) {
    unsigned char bytes[8192];
    char *end = NULL;
    long chunk = 0;
    if (argc == 2) {
        errno = 0;
        chunk = strtol(argv[1], &end, 10);
    }
    if (argc != 2 || errno || end == argv[1] || *end || chunk < 1 ||
        (unsigned long)chunk > sizeof bytes) {
        fputs("usage: fingerprint CHUNK_SIZE_1_TO_8192 < report.csv\n", stderr);
        return 2;
    }
    XXH3_state_t *state = XXH3_createState();
    if (!state) return 1;
    int status = 1;
    if (XXH3_128bits_reset(state) == XXH_OK) {
        size_t n;
        while ((n = fread(bytes, 1, (size_t)chunk, stdin)) != 0) {
            if (XXH3_128bits_update(state, bytes, n) != XXH_OK) goto release;
        }
        if (ferror(stdin)) goto release;
        XXH128_canonical_t canonical;
        XXH128_canonicalFromHash(&canonical, XXH3_128bits_digest(state));
        for (size_t i = 0; i < sizeof canonical.digest; ++i) {
            printf("%02x", (unsigned int)canonical.digest[i]);
        }
        putchar('\n');
        status = 0;
    }
release:
    XXH3_freeState(state);
    return status;
}
