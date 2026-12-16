CREATE TABLE reward_order (
    id BIGINT PRIMARY KEY,
    member_id BIGINT NOT NULL,
    recorded_cash_cents BIGINT UNSIGNED NULL DEFAULT 0
) ENGINE=InnoDB;

CREATE TABLE settlement (
    order_id BIGINT PRIMARY KEY,
    outcome ENUM('PENDING','COMPLETED','REVERSED') NOT NULL,
    FOREIGN KEY (order_id) REFERENCES reward_order(id)
) ENGINE=InnoDB;

INSERT INTO reward_order (id,member_id,recorded_cash_cents) VALUES
 (1,42,NULL),(3,42,0),(4,42,199),(5,42,199),(6,42,NULL),(7,99,199),(9,42,NULL);
INSERT INTO reward_order (id,member_id) VALUES (2,42),(8,42);
INSERT INTO settlement VALUES
 (1,'PENDING'),(2,'PENDING'),(3,'COMPLETED'),(4,'COMPLETED'),(5,'REVERSED'),
 (7,'COMPLETED'),(9,'COMPLETED');
