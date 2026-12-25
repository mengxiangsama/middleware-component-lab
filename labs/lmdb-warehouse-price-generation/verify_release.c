#include "publish.h"
#include <pthread.h>
#include <stdlib.h>

#define REQUIRE(x) do { if (!(x)) { fprintf(stderr, "failed: %s\n", #x); exit(1); } } while (0)

static MDB_env *env;
static MDB_dbi db;

static void open_catalog(const char *path) {
    MDB_txn *txn;
    REQUIRE(!mdb_env_create(&env));
    REQUIRE(!mdb_env_open(env, path, MDB_NOTLS, 0600));
    REQUIRE(!mdb_txn_begin(env, NULL, 0, &txn));
    REQUIRE(!mdb_dbi_open(txn, NULL, 0, &db));
    REQUIRE(!mdb_txn_commit(txn));
}

static void expect(MDB_txn *txn, const char *name, const char *text) {
    MDB_val key = bytes(name), value;
    int rc = mdb_get(txn, db, &key, &value);
    if (!text) {
        REQUIRE(rc == MDB_NOTFOUND);
        return;
    }
    REQUIRE(!rc && value.mv_size == strlen(text));
    REQUIRE(!memcmp(value.mv_data, text, value.mv_size));
}

static MDB_txn *reader(void) {
    MDB_txn *txn;
    REQUIRE(!mdb_txn_begin(env, NULL, MDB_RDONLY, &txn));
    return txn;
}

static enum decision send_batch(uint32_t version, const struct price_row *rows, size_t n) {
    enum decision result;
    REQUIRE(!publish(env, db, version, rows, n, &result));
    return result;
}

struct attempt {
    uint32_t version;
    const struct price_row *rows;
    enum decision result;
};

static void *send_one(void *arg) {
    struct attempt *a = arg;
    a->result = send_batch(a->version, a->rows, 2);
    return NULL;
}

int main(int argc, char **argv) {
    REQUIRE(argc == 3);
    open_catalog(argv[1]);
    const struct price_row first[] = {{"SKU-A", 1299}, {"SKU-B", 2099}};
    const struct price_row next[] = {{"SKU-B", 1899}, {"SKU-A", 1199}};
    const struct price_row same[] = {next[1], next[0]};
    const struct price_row duplicate[] = {first[0], first[0]};
    const struct price_row changed[] = {next[1], first[1]};
    REQUIRE(send_batch(9, first, 2) == ACTIVATED);
    REQUIRE(!mdb_env_copy(env, argv[2]));
    MDB_txn *old = reader();
    REQUIRE(send_batch(10, next, 1) == INVALID_PACKAGE);
    REQUIRE(send_batch(10, duplicate, 2) == INVALID_PACKAGE);
    MDB_txn *snapshot = reader();
    expect(snapshot, "active", "v9");
    expect(snapshot, "v10/SKU-A", NULL);
    mdb_txn_abort(snapshot);
    REQUIRE(send_batch(10, next, 2) == ACTIVATED);
    REQUIRE(send_batch(9, first, 2) == STALE);
    REQUIRE(send_batch(10, same, 2) == REPLAY);
    REQUIRE(send_batch(10, changed, 2) == CONFLICT);
    expect(old, "active", "v9");
    expect(old, "v9/SKU-A", "1299");
    expect(old, "v9/SKU-B", "2099");
    mdb_txn_abort(old);
    puts("missing/duplicate blocked; v9 stale, v10 reordered replay, changed B conflict");

    // Simulate a legacy importer that left a key in a future generation.
    MDB_txn *txn;
    REQUIRE(!mdb_txn_begin(env, NULL, 0, &txn));
    MDB_val k = bytes("v11/SKU-B"), v = bytes("777");
    REQUIRE(!mdb_put(txn, db, &k, &v, MDB_NOOVERWRITE));
    REQUIRE(!mdb_txn_commit(txn));
    enum decision result;
    REQUIRE(publish(env, db, 11, first, 2, &result) == MDB_KEYEXIST);
    snapshot = reader();
    expect(snapshot, "active", "v10");
    expect(snapshot, "v10/SKU-A", "1199");
    expect(snapshot, "v10/SKU-B", "1899");
    expect(snapshot, "v11/SKU-A", NULL);
    expect(snapshot, "v11/SKU-B", "777");
    mdb_txn_abort(snapshot);
    puts("v11 key collision: A rolled back, B preserved; active=v10 1199,1899");

    struct attempt a = {12, first, INVALID_PACKAGE}, b = {13, next, INVALID_PACKAGE};
    pthread_t t1, t2;
    REQUIRE(!pthread_create(&t1, NULL, send_one, &a));
    REQUIRE(!pthread_create(&t2, NULL, send_one, &b));
    REQUIRE(!pthread_join(t1, NULL));
    REQUIRE(!pthread_join(t2, NULL));
    REQUIRE((a.result == STALE || a.result == ACTIVATED) && b.result == ACTIVATED);
    mdb_env_close(env);
    open_catalog(argv[1]);
    REQUIRE(send_batch(12, first, 2) == STALE);
    snapshot = reader();
    expect(snapshot, "active", "v13");
    expect(snapshot, "v13/SKU-A", "1199");
    expect(snapshot, "v13/SKU-B", "1899");
    mdb_txn_abort(snapshot);
    mdb_env_close(env);
    puts("two writers v12/v13; reopened v13 1199,1899; late v12 refused");
    open_catalog(argv[1]);
    // Simulate a lost pointer in a copy that still has complete price rows.
    MDB_val active = bytes("active");
    REQUIRE(!mdb_txn_begin(env, NULL, 0, &txn));
    REQUIRE(!mdb_del(txn, db, &active, NULL));
    REQUIRE(!mdb_txn_commit(txn));
    mdb_env_close(env);
    open_catalog(argv[1]);

    // Neither an unseen old package nor a new arrival proves the approved version.
    REQUIRE(publish(env, db, 8, first, 2, &result) == MDB_NOTFOUND);
    REQUIRE(publish(env, db, 14, next, 2, &result) == MDB_NOTFOUND);
    snapshot = reader();
    expect(snapshot, "active", NULL);
    expect(snapshot, "v8/SKU-A", NULL);
    expect(snapshot, "v8/SKU-B", NULL);
    expect(snapshot, "v14/SKU-A", NULL);
    expect(snapshot, "v14/SKU-B", NULL);
    expect(snapshot, "v13/SKU-A", "1199");
    expect(snapshot, "v13/SKU-B", "1899");
    mdb_txn_abort(snapshot);
    puts("missing active: v8 and v14 blocked; v13 rows intact");

    // Lab-only offline repair: the independent fixture approves exactly these two prices.
    REQUIRE(!mdb_txn_begin(env, NULL, 0, &txn));
    expect(txn, "active", NULL);
    expect(txn, "v13/SKU-A", "1199");
    expect(txn, "v13/SKU-B", "1899");
    MDB_val approved_tag = bytes("v13");
    REQUIRE(!mdb_put(txn, db, &active, &approved_tag, MDB_NOOVERWRITE));
    REQUIRE(!mdb_txn_commit(txn));
    mdb_env_close(env);
    open_catalog(argv[1]);
    REQUIRE(send_batch(8, first, 2) == STALE);
    REQUIRE(send_batch(13, next, 2) == REPLAY);
    REQUIRE(send_batch(14, first, 2) == ACTIVATED);
    snapshot = reader();
    expect(snapshot, "active", "v14");
    expect(snapshot, "v14/SKU-A", "1299");
    expect(snapshot, "v14/SKU-B", "2099");
    mdb_txn_abort(snapshot);
    mdb_env_close(env);
    puts("verified repair: reopened v13, v8 stale, v13 replay, v14 activated");

    // Open the real v9 copy as a restored terminal. v14 happens to have identical prices.
    const struct approval approved = {14, 1299, 2099};
    const struct approval wrong = {14, 1299, 2100};
    int matches = 1;
    open_catalog(argv[2]);
    old = reader();
    expect(old, "active", "v9");
    expect(old, "v9/SKU-A", "1299");
    expect(old, "v9/SKU-B", "2099");
    REQUIRE(!approved_for_quote(old, db, &approved, &matches) && !matches);
    REQUIRE(send_batch(14, first, 2) == ACTIVATED);
    REQUIRE(!approved_for_quote(old, db, &approved, &matches) && !matches);
    mdb_txn_abort(old);
    mdb_env_close(env);
    puts("restored v9: same prices as v14, blocked before and during refresh");

    open_catalog(argv[2]);
    snapshot = reader();
    REQUIRE(!approved_for_quote(snapshot, db, &approved, &matches) && matches);
    expect(snapshot, "v14/SKU-A", "1299");
    expect(snapshot, "v14/SKU-B", "2099");
    REQUIRE(!approved_for_quote(snapshot, db, NULL, &matches) && !matches);
    REQUIRE(!approved_for_quote(snapshot, db, &wrong, &matches) && !matches);
    mdb_txn_abort(snapshot);
    REQUIRE(send_batch(14, first, 2) == REPLAY);
    REQUIRE(send_batch(15, next, 2) == ACTIVATED);
    snapshot = reader();
    REQUIRE(!approved_for_quote(snapshot, db, &approved, &matches) && !matches);
    mdb_txn_abort(snapshot);

    puts("reopened v14: approved 1299,2099; missing approval, wrong B and unapproved v15 blocked");

    // Even with a matching approved version, a missing row is a storage failure.
    const struct approval latest = {15, 1199, 1899};
    REQUIRE(!mdb_txn_begin(env, NULL, 0, &txn));
    MDB_val missing = bytes("v15/SKU-B");
    REQUIRE(!mdb_del(txn, db, &missing, NULL));
    REQUIRE(!mdb_txn_commit(txn));
    snapshot = reader();
    matches = 1;
    REQUIRE(approved_for_quote(snapshot, db, &latest, &matches) == MDB_NOTFOUND && !matches);
    mdb_txn_abort(snapshot);
    puts("approved v15 with missing SKU-B: MDB_NOTFOUND, no quote");
    mdb_env_close(env);
    return 0;
}
