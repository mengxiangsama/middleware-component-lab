#include "publish.h"
#include <assert.h>
#include <sys/wait.h>
#include <unistd.h>

static MDB_env *catalog(const char *dir, MDB_dbi *db) {
    MDB_env *env;
    MDB_txn *txn;
    assert(!mdb_env_create(&env));
    assert(!mdb_env_set_mapsize(env, 256 * 1024));
    assert(!mdb_env_open(env, dir, 0, 0600));
    assert(!mdb_txn_begin(env, NULL, MDB_RDONLY, &txn));
    assert(!mdb_dbi_open(txn, NULL, 0, db));
    assert(!mdb_txn_commit(txn));
    return env;
}

static void install(MDB_env *env, MDB_dbi db, uint32_t v) {
    struct price_row rows[] = {{"SKU-A", v}, {"SKU-B", v + 100}};
    enum decision result;
    assert(!publish(env, db, v, rows, 2, &result) && result == ACTIVATED);
}

/* Dedicated single-thread reader. No live transactions or borrowed values. */
static int quote(MDB_env *env, MDB_dbi db, const struct approval *expected,
                 int *allowed, int *resized) {
    MDB_txn *txn;
    *allowed = *resized = 0;
    int rc = mdb_txn_begin(env, NULL, MDB_RDONLY, &txn);
    if (rc == MDB_MAP_RESIZED) {
        *resized = 1;
        rc = mdb_env_set_mapsize(env, 0);
        if (rc) return rc;
        rc = mdb_txn_begin(env, NULL, MDB_RDONLY, &txn);
    }
    if (rc) return rc;
    int matches = 0;
    rc = approved_for_quote(txn, db, expected, &matches);
    mdb_txn_abort(txn);
    if (!rc) *allowed = matches;
    return rc;
}

int main(int argc, char **argv) {
    assert(argc == 2);
    MDB_dbi db;
    MDB_env *env = catalog(argv[1], &db);
    install(env, db, 1);
    mdb_env_close(env);

    /* Fork with no open LMDB handles. Start importer after reader is ready. */
    int ready[2];
    assert(!pipe(ready));
    pid_t pid = fork();
    assert(pid >= 0);
    if (!pid) {
        close(ready[1]);
        char signal;
        assert(read(ready[0], &signal, 1) == 1);
        close(ready[0]);
        env = catalog(argv[1], &db);
        assert(!mdb_env_set_mapsize(env, 4 * 1024 * 1024));
        for (uint32_t v = 2; v <= 3000; ++v) install(env, db, v);
        mdb_env_close(env);
        _exit(0);
    }
    close(ready[0]);
    env = catalog(argv[1], &db);
    struct approval latest = {3000, 3000, 3100}, old = {1, 1, 101};
    int allowed, resized;
    assert(!quote(env, db, &latest, &allowed, &resized) && !allowed && !resized);
    assert(write(ready[1], "x", 1) == 1);
    close(ready[1]);
    int status;
    assert(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && !WEXITSTATUS(status));
    assert(!quote(env, db, &old, &allowed, &resized) && resized && !allowed);
    puts("reader: MDB_MAP_RESIZED, adopted map, v1 blocked");
    assert(!quote(env, db, &latest, &allowed, &resized) && allowed && !resized);
    latest.sku_b++;
    assert(!quote(env, db, &latest, &allowed, &resized) && !allowed && !resized);
    puts("v3000: 3000+3100 approved, one-cent mismatch blocked");
    mdb_env_close(env);
    return 0;
}
