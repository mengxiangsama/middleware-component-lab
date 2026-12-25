#ifndef WAREHOUSE_PUBLISH_H
#define WAREHOUSE_PUBLISH_H

#include <lmdb.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* This catalog has exactly two required SKUs. Inputs are already typed cents. */
struct price_row {
    const char *sku;
    uint32_t cents;
};

enum decision { ACTIVATED, REPLAY, STALE, CONFLICT, INVALID_PACKAGE };

static MDB_val bytes(const char *text) {
    return (MDB_val){strlen(text), (void *)text};
}

/* Read the canonical v1 ... v4294967295 format. Never treat corruption as v0. */
static int current_version(MDB_txn *txn, MDB_dbi db, uint32_t *version) {
    MDB_val key = bytes("active"), value;
    int rc = mdb_get(txn, db, &key, &value);
    if (rc == MDB_NOTFOUND) {
        // Only an empty dedicated catalog can bootstrap. A missing pointer
        // with retained rows must not reset the version floor.
        MDB_stat stat;
        rc = mdb_stat(txn, db, &stat);
        if (rc) return rc;
        if (stat.ms_entries != 0) return MDB_NOTFOUND;
        *version = 0;
        return 0;
    }
    if (rc) return rc;
    const unsigned char *p = value.mv_data;
    if (value.mv_size < 2 || value.mv_size > 11 || p[0] != 'v' || p[1] == '0')
        return MDB_CORRUPTED;
    uint64_t n = 0;
    for (size_t i = 1; i < value.mv_size; ++i) {
        if (p[i] < '0' || p[i] > '9') return MDB_CORRUPTED;
        n = n * 10 + (p[i] - '0');
    }
    if (n > UINT32_MAX) return MDB_CORRUPTED;
    *version = (uint32_t)n;
    return 0;
}

/* Supplied separately from the restored catalog, for the same store and currency. */
struct approval {
    uint32_t version, sku_a, sku_b;
};

/* Check once per quote, using its existing read transaction. Never cache this verdict. */
static int approved_for_quote(MDB_txn *txn, MDB_dbi db,
                              const struct approval *approved, int *matches) {
    *matches = 0;
    if (!approved || !approved->version) return 0;
    uint32_t current;
    int rc = current_version(txn, db, &current);
    if (rc || current != approved->version) return rc;

    const uint32_t cents[] = {approved->sku_a, approved->sku_b};
    for (int i = 0; i < 2; ++i) {
        char key[24], amount[11];
        snprintf(key, sizeof key, "v%lu/SKU-%c", (unsigned long)current, 'A' + i);
        snprintf(amount, sizeof amount, "%lu", (unsigned long)cents[i]);
        MDB_val k = bytes(key), stored;
        rc = mdb_get(txn, db, &k, &stored);
        if (rc) return rc;
        if (stored.mv_size != strlen(amount) || memcmp(stored.mv_data, amount, stored.mv_size))
            return 0;
    }
    *matches = 1;
    return 0;
}

/* Only inspect decision when the return code is zero. */
static int publish(MDB_env *env, MDB_dbi db, uint32_t version,
                   const struct price_row *rows, size_t count, enum decision *out) {
    const char *names[] = {"SKU-A", "SKU-B"};
    char amounts[2][11], tag[12];
    int seen[2] = {0, 0};
    *out = INVALID_PACKAGE;
    if (!version || !rows || count != 2) return 0;
    for (size_t i = 0; i < count; ++i) {
        if (!rows[i].sku) return 0;
        int j = !strcmp(rows[i].sku, names[0]) ? 0 :
                !strcmp(rows[i].sku, names[1]) ? 1 : -1;
        if (j < 0 || seen[j]) return 0;
        seen[j] = 1;
        snprintf(amounts[j], sizeof amounts[j], "%lu", (unsigned long)rows[i].cents);
    }
    snprintf(tag, sizeof tag, "v%lu", (unsigned long)version);

    MDB_txn *txn;
    int rc = mdb_txn_begin(env, NULL, 0, &txn);
    if (rc) return rc;
    uint32_t current;
    rc = current_version(txn, db, &current);
    if (rc) goto abort;
    if (version < current) {
        *out = STALE;
        goto abort;
    }
    for (int i = 0; i < 2; ++i) {
        char key[24];
        snprintf(key, sizeof key, "%s/%s", tag, names[i]);
        MDB_val k = bytes(key), v = bytes(amounts[i]);
        if (version == current) {
            MDB_val stored;
            rc = mdb_get(txn, db, &k, &stored);
            if (rc) goto abort;
            if (stored.mv_size != v.mv_size || memcmp(stored.mv_data, v.mv_data, v.mv_size)) {
                *out = CONFLICT;
                goto abort;
            }
        } else {
            rc = mdb_put(txn, db, &k, &v, MDB_NOOVERWRITE);
            if (rc) goto abort;
        }
    }
    if (version == current) {
        *out = REPLAY;
        goto abort;
    }
    MDB_val key = bytes("active"), value = bytes(tag);
    rc = mdb_put(txn, db, &key, &value, 0);
    if (rc) goto abort;
    rc = mdb_txn_commit(txn);
    if (!rc) *out = ACTIVATED;
    return rc;

abort:
    mdb_txn_abort(txn);
    return rc;
}
#endif
