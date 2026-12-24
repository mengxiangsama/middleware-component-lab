CREATE TABLE coupon_scope_catalog (
    coupon_id BIGINT NOT NULL PRIMARY KEY,
    scope_kind ENUM('ALL', 'LIMITED') NOT NULL,
    spu_ids JSON NULL,
    KEY by_scope_kind (scope_kind),
    KEY by_spu ((CAST(spu_ids AS UNSIGNED ARRAY))),
    CONSTRAINT valid_scope CHECK (
        (scope_kind = 'ALL' AND spu_ids IS NULL)
        OR (scope_kind = 'LIMITED' AND spu_ids IS NOT NULL
            AND JSON_SCHEMA_VALID(
                '{"type":"array","items":{"type":"integer","minimum":1,"maximum":9223372036854775807}}',
                spu_ids
            ) = 1)
    )
) ENGINE=InnoDB
