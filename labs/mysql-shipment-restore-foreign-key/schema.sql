CREATE TABLE shipment (
    account INT NOT NULL, tracking VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    PRIMARY KEY(account,tracking)
) ENGINE=InnoDB;
CREATE TABLE package (
    id INT PRIMARY KEY, account INT NOT NULL,
    tracking VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    FOREIGN KEY (account,tracking) REFERENCES shipment(account,tracking)
) ENGINE=InnoDB;
CREATE TABLE restore_demo (
    id INT PRIMARY KEY, account INT NOT NULL,
    tracking VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    FOREIGN KEY (account,tracking) REFERENCES shipment(account,tracking)
) ENGINE=InnoDB;
CREATE TABLE staged_package (
    id INT PRIMARY KEY, account INT NOT NULL,
    tracking VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin NOT NULL
) ENGINE=InnoDB;
