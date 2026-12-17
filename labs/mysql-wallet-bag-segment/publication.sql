-- Trusted conversion plans, per-account contiguous sequence starting from baseline.
CREATE TABLE conversion_plan (
    member_id BIGINT NOT NULL,
    seq BIGINT NOT NULL CHECK (seq > 0),
    conversion_ref VARBINARY(64) NOT NULL,
    units INT NOT NULL CHECK (units > 0),
    PRIMARY KEY (member_id,seq),
    UNIQUE KEY (member_id,conversion_ref)
) ENGINE=InnoDB;
-- Fixture inbox: only authoritative completed leg facts, never pending callbacks.
CREATE TABLE conversion_leg (
    member_id BIGINT NOT NULL,
    seq BIGINT NOT NULL,
    side ENUM('WALLET','BAG') NOT NULL,
    units INT NOT NULL CHECK (units > 0),
    PRIMARY KEY (member_id,seq,side),
    FOREIGN KEY (member_id,seq) REFERENCES conversion_plan (member_id,seq)
) ENGINE=InnoDB;
-- A changed replay holds the conversion or quarantines an already released member.
CREATE TABLE conversion_dispute (
    member_id BIGINT NOT NULL,
    seq BIGINT NOT NULL,
    side ENUM('WALLET','BAG') NOT NULL,
    conflicting_units INT NOT NULL CHECK (conflicting_units > 0),
    PRIMARY KEY (member_id,seq,side,conflicting_units),
    FOREIGN KEY (member_id,seq) REFERENCES conversion_plan (member_id,seq)
) ENGINE=InnoDB;
CREATE TABLE conversion_review (
    member_id BIGINT NOT NULL,
    seq BIGINT NOT NULL,
    side ENUM('WALLET','BAG') NOT NULL,
    conflicting_units INT NOT NULL,
    original_units INT NOT NULL,
    review_ref VARBINARY(64) NOT NULL UNIQUE,
    PRIMARY KEY (member_id,seq,side,conflicting_units),
    FOREIGN KEY (member_id,seq,side,conflicting_units)
      REFERENCES conversion_dispute (member_id,seq,side,conflicting_units)
) ENGINE=InnoDB;
-- Authoritative reporting snapshot; not the spendable wallet.
CREATE TABLE released_segment (
    member_id BIGINT PRIMARY KEY,
    last_seq BIGINT NOT NULL CHECK (last_seq >= 0),
    wallet_units BIGINT NOT NULL CHECK (wallet_units >= 0),
    bag_units BIGINT NOT NULL CHECK (bag_units >= 0)
) ENGINE=InnoDB;
