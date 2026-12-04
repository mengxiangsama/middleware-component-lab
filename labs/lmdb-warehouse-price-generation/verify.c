#include <lmdb.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void check(int rc, const char *what) {
    if (rc != MDB_SUCCESS) {
        fprintf(stderr, "%s: %s\n", what, mdb_strerror(rc));
        exit(EXIT_FAILURE);
    }
}
#define CHECK(call) check((call), #call)

static MDB_val val(const char *s) {
    return (MDB_val){strlen(s), (void *)s};
}

static void put(MDB_txn *txn, MDB_dbi db, const char *key, const char *text) {
    MDB_val k = val(key), v = val(text);
    CHECK(mdb_put(txn, db, &k, &v, 0));
}

static void expect(MDB_txn *txn, MDB_dbi db, const char *key, const char *expected) {
    MDB_val k = val(key), result;
    CHECK(mdb_get(txn, db, &k, &result));
    size_t n = strlen(expected);
    if (result.mv_size != n || memcmp(result.mv_data, expected, n) != 0) {
        fprintf(stderr, "%s does not match %s\n", key, expected);
        exit(EXIT_FAILURE);
    }
}

static void active(MDB_txn *read, MDB_dbi db, const char *generation,
                   const char *key_a, const char *price_a, const char *key_b, const char *price_b) {
    expect(read, db, "active", generation);
    expect(read, db, key_a, price_a);
    expect(read, db, key_b, price_b);
}

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "usage: %s empty-directory\n", argv[0]);
        return EXIT_FAILURE;
    }
    puts(mdb_version(NULL, NULL, NULL));
    MDB_env *env;
    MDB_dbi db;
    MDB_txn *write, *old, *fresh;
    CHECK(mdb_env_create(&env));
    CHECK(mdb_env_set_mapsize(env, 16U * 1024U * 1024U));
    CHECK(mdb_env_open(env, argv[1], MDB_NOTLS, 0600));
    CHECK(mdb_txn_begin(env, NULL, 0, &write));
    CHECK(mdb_dbi_open(write, NULL, 0, &db));
    put(write, db, "active", "v1");
    put(write, db, "v1/SKU-A", "1299");
    put(write, db, "v1/SKU-B", "2099");
    CHECK(mdb_txn_commit(write));

    CHECK(mdb_txn_begin(env, NULL, MDB_RDONLY, &old));
    active(old, db, "v1", "v1/SKU-A", "1299", "v1/SKU-B", "2099");

    /* Simulate a failed first import after its first SKU. */
    CHECK(mdb_txn_begin(env, NULL, 0, &write));
    put(write, db, "v2/SKU-A", "1199");
    mdb_txn_abort(write);
    CHECK(mdb_txn_begin(env, NULL, MDB_RDONLY, &fresh));
    MDB_val k = val("v2/SKU-A"), ignored;
    if (mdb_get(fresh, db, &k, &ignored) != MDB_NOTFOUND) {
        fputs("aborted import leaked a row\n", stderr);
        return EXIT_FAILURE;
    }
    active(fresh, db, "v1", "v1/SKU-A", "1299", "v1/SKU-B", "2099");
    puts("aborted import: active=v1, v2/SKU-A absent");
    mdb_txn_abort(fresh);

    /* Store the complete version and make it active in one write transaction. */
    CHECK(mdb_txn_begin(env, NULL, 0, &write));
    put(write, db, "v2/SKU-A", "1199");
    put(write, db, "v2/SKU-B", "1899");
    put(write, db, "active", "v2");
    CHECK(mdb_txn_commit(write));
    CHECK(mdb_txn_begin(env, NULL, MDB_RDONLY, &fresh));
    active(old, db, "v1", "v1/SKU-A", "1299", "v1/SKU-B", "2099");
    active(fresh, db, "v2", "v2/SKU-A", "1199", "v2/SKU-B", "1899");
    puts("same old read: v1=1299,2099; fresh read: v2=1199,1899");
    mdb_txn_abort(fresh);
    mdb_txn_abort(old);
    mdb_env_close(env);

    CHECK(mdb_env_create(&env));
    CHECK(mdb_env_open(env, argv[1], MDB_NOTLS, 0600));
    CHECK(mdb_txn_begin(env, NULL, MDB_RDONLY, &fresh));
    CHECK(mdb_dbi_open(fresh, NULL, 0, &db));
    active(fresh, db, "v2", "v2/SKU-A", "1199", "v2/SKU-B", "1899");
    puts("reopened database: v2=1199,1899");
    mdb_txn_abort(fresh);
    mdb_env_close(env);
    return EXIT_SUCCESS;
}
