CREATE TABLE t_order_0 (
    order_id BIGINT PRIMARY KEY,
    order_status VARCHAR(16) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE t_order_1 LIKE t_order_0;
