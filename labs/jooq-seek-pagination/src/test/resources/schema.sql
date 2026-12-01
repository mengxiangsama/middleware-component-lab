CREATE TABLE "purchase_orders" (
    "id" BIGINT PRIMARY KEY,
    "created_at" TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE INDEX "purchase_orders_created_at_id_idx"
    ON "purchase_orders" ("created_at" DESC, "id" DESC);
