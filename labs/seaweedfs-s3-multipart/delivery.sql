-- Keep grant rows and global job IDs. Never delete/recreate a grant at epoch 1.
CREATE TABLE shop_access (
    tenant TEXT NOT NULL, actor TEXT NOT NULL, shop TEXT NOT NULL,
    epoch INTEGER NOT NULL CHECK(epoch > 0),
    active INTEGER NOT NULL CHECK(active IN (0, 1)),
    PRIMARY KEY (tenant, actor, shop)
) STRICT;

CREATE TABLE export_task (
    job TEXT PRIMARY KEY,
    tenant TEXT NOT NULL, actor TEXT NOT NULL, shop TEXT NOT NULL,
    epoch INTEGER NOT NULL CHECK(epoch > 0),
    bucket TEXT NOT NULL CHECK(length(bucket) > 0),
    bytes INTEGER NOT NULL CHECK(bytes > 0),
    digest BLOB NOT NULL CHECK(length(digest) = 32),
    attempt INTEGER NOT NULL DEFAULT 1 CHECK(attempt > 0),
    published INTEGER NOT NULL DEFAULT 0 CHECK(published IN (0, 1)),
    FOREIGN KEY (tenant, actor, shop) REFERENCES shop_access(tenant, actor, shop)
) STRICT;

-- The same live scope must be visible on both reads around an object GET.
CREATE VIEW live_export AS
SELECT t.*
FROM export_task t JOIN shop_access a USING (tenant, actor, shop)
WHERE a.active = 1 AND a.epoch = t.epoch;
