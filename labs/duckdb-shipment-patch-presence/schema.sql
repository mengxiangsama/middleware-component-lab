CREATE TABLE orders(order_id VARCHAR PRIMARY KEY);

CREATE TABLE patches(
    order_id VARCHAR REFERENCES orders(order_id),
    revision INTEGER NOT NULL CHECK (revision > 0),
    payload JSON NOT NULL CHECK (
        json_type(payload) = 'OBJECT' AND
        -- Check names before looking up a path that may have multiple values.
        len(json_keys(payload)) = list_unique(json_keys(payload)) AND
        (NOT json_exists(payload, '$.tracking') OR
         json_type(payload, '$.tracking') IN ('VARCHAR', 'NULL'))
    ),
    PRIMARY KEY (order_id, revision)
);
