#include "publish.h"
#include <assert.h>

static void inspect(MDB_env *env, MDB_dbi db, uint32_t active, uint32_t failed) {
    MDB_txn *txn;
    assert(!mdb_txn_begin(env, NULL, MDB_RDONLY, &txn));
    struct approval expected = {active, active, active + 100};
    int matches;
    assert(!approved_for_quote(txn, db, &expected, &matches) && matches);
    if (failed) {
        struct approval next = {failed, failed, failed + 100};
        assert(!approved_for_quote(txn, db, &next, &matches) && !matches);
        for (char sku = 'A'; sku <= 'B'; ++sku) {
            char key[24];
            snprintf(key, sizeof key, "v%u/SKU-%c", failed, sku);
            MDB_val k = bytes(key), v;
            assert(mdb_get(txn, db, &k, &v) == MDB_NOTFOUND);
        }
    }
    mdb_txn_abort(txn);
}

static MDB_env *open_catalog(const char *dir, size_t size, MDB_dbi *db) {
    MDB_env *env;
    MDB_txn *txn;
    assert(!mdb_env_create(&env));
    assert(!mdb_env_set_mapsize(env, size));
    assert(!mdb_env_open(env, dir, 0, 0600));
    assert(!mdb_txn_begin(env, NULL, 0, &txn));
    assert(!mdb_dbi_open(txn, NULL, 0, db));
    assert(!mdb_txn_commit(txn));
    return env;
}

int main(int argc, char **argv) {
    assert(argc == 2);
    MDB_dbi db;
    MDB_env *env = open_catalog(argv[1], 256 * 1024, &db);
    enum decision result;
    struct price_row rows[] = {{"SKU-A", 0}, {"SKU-B", 0}};
    uint32_t version;
    for (version = 1; version <= 20000; ++version) {
        rows[0].cents = version;
        rows[1].cents = version + 100;
        int rc = publish(env, db, version, rows, 2, &result);
        if (rc == MDB_MAP_FULL) break;
        assert(!rc && result == ACTIVATED);
    }
    assert(version > 1 && version <= 20000);
    inspect(env, db, version - 1, version);
    printf("MDB_MAP_FULL v%u: v%u intact, both new rows absent, new quote blocked\n",
           version, version - 1);

    /* Sole process, single thread, all transactions finished. */
    size_t larger = 4 * 1024 * 1024;
    assert(!mdb_env_set_mapsize(env, larger));
    assert(!publish(env, db, version, rows, 2, &result) && result == ACTIVATED);
    assert(!publish(env, db, version, rows, 2, &result) && result == REPLAY);
    mdb_env_close(env);
    env = open_catalog(argv[1], larger, &db);
    inspect(env, db, version, 0);
    printf("4 MiB: activated once, replay, reopened v%u approved\n", version);
    mdb_env_close(env);
    return 0;
}
