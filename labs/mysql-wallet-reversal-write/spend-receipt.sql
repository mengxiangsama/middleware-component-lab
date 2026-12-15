CREATE TABLE spend_receipt (
    wallet_id BIGINT NOT NULL,
    request_id VARBINARY(40) NOT NULL,
    units BIGINT NOT NULL CHECK (units > 0),
    result ENUM('SPENT','INSUFFICIENT') NOT NULL,
    PRIMARY KEY(wallet_id, request_id),
    FOREIGN KEY (wallet_id) REFERENCES wallet(wallet_id)
) ENGINE=InnoDB;
