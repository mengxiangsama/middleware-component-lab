CREATE TABLE exact_price (
    event_id INT PRIMARY KEY,
    old_price DECIMAL(12,4) NOT NULL,
    new_price DECIMAL(12,4) NOT NULL,
    price_change DECIMAL(10,4) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE mixed_price (
    event_id INT PRIMARY KEY,
    old_price DECIMAL(10,2) NOT NULL,
    new_price DECIMAL(10,2) NOT NULL,
    price_change DECIMAL(10,4) NOT NULL
) ENGINE=InnoDB;
