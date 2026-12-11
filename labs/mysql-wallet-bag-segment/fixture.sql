CREATE TABLE points_wallet (
 member_id BIGINT PRIMARY KEY,
 available_points BIGINT NOT NULL CHECK (available_points >= 0)
) ENGINE=InnoDB;
CREATE TABLE bag_item (
 item_id BIGINT PRIMARY KEY,
 member_id BIGINT NOT NULL,
 convertible_points BIGINT NOT NULL CHECK (convertible_points >= 0),
 state ENUM('AVAILABLE','CONVERTED','BLOCKED') NOT NULL,
 KEY ix_member_state (member_id,state)
) ENGINE=InnoDB;
INSERT INTO points_wallet VALUES (1,4000),(2,4001),(3,5001),(5,3000);
INSERT INTO bag_item VALUES
 (101,1,1000,'AVAILABLE'),(102,2,1000,'AVAILABLE'),
 (103,4,5001,'AVAILABLE'),
 (104,5,1000,'AVAILABLE'),(105,5,1000,'AVAILABLE'),
 (106,5,9000,'BLOCKED'),(107,5,7000,'CONVERTED'),(108,5,0,'AVAILABLE');
