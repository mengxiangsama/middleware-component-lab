CREATE TABLE draw_round (
    round_id BIGINT PRIMARY KEY,
    final_seq INT NULL CHECK (final_seq >= 0)
) ENGINE=InnoDB;

CREATE TABLE draw_event (
    round_id BIGINT NOT NULL,
    draw_seq INT NOT NULL CHECK (draw_seq > 0),
    event_id VARBINARY(40) NOT NULL,
    member_id BIGINT NOT NULL,
    PRIMARY KEY (round_id, draw_seq),
    UNIQUE KEY event_once (round_id, event_id),
    FOREIGN KEY (round_id) REFERENCES draw_round (round_id)
) ENGINE=InnoDB;

CREATE TABLE draw_cancelled (
    round_id BIGINT NOT NULL,
    draw_seq INT NOT NULL,
    PRIMARY KEY (round_id, draw_seq),
    FOREIGN KEY (round_id, draw_seq) REFERENCES draw_event (round_id, draw_seq)
) ENGINE=InnoDB;
