CREATE TABLE "shipments" (
    "id" BIGINT PRIMARY KEY,
    "warehouse" VARCHAR(16) NOT NULL
);

CREATE TABLE "shipment_lines" (
    "id" BIGINT PRIMARY KEY,
    "shipment_id" BIGINT NOT NULL REFERENCES "shipments" ("id"),
    "sort_order" INTEGER NOT NULL,
    "sku" VARCHAR(24) NOT NULL,
    "quantity" INTEGER NOT NULL
);

INSERT INTO "shipments" ("id", "warehouse") VALUES
    (103, 'east'),
    (101, 'east'),
    (102, 'west');

INSERT INTO "shipment_lines" ("id", "shipment_id", "sort_order", "sku", "quantity") VALUES
    (909, 101, 20, 'PAD', 1),
    (925, 101, 10, 'BOX', 2),
    (920, 101, 10, 'TAPE', 3),
    (930, 102, 10, 'LABEL', 1),
    (915, 101, 10, 'TAPE', 3);
