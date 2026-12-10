CREATE TABLE lab_reward.progress (
  member_id BIGINT UNSIGNED NOT NULL,
  task_run_id BIGINT UNSIGNED NOT NULL,
  accrued INT UNSIGNED NOT NULL,
  next_round INT UNSIGNED NOT NULL,
  PRIMARY KEY (member_id, task_run_id)
) ENGINE=InnoDB;

CREATE TABLE lab_reward.grant_ledger (
  member_id BIGINT UNSIGNED NOT NULL,
  task_run_id BIGINT UNSIGNED NOT NULL,
  round_no INT UNSIGNED NOT NULL,
  reward_code VARCHAR(16) NOT NULL,
  units INT UNSIGNED NOT NULL,
  PRIMARY KEY (member_id, task_run_id, round_no, reward_code)
) ENGINE=InnoDB;

CREATE TABLE lab_reward.claim_receipt (
  member_id BIGINT UNSIGNED NOT NULL,
  task_run_id BIGINT UNSIGNED NOT NULL,
  request_id VARBINARY(64) NOT NULL,
  round_no INT UNSIGNED NOT NULL,
  reply_progress INT UNSIGNED NOT NULL,
  reply_next_target INT UNSIGNED NOT NULL,
  PRIMARY KEY (member_id, task_run_id, request_id)
) ENGINE=InnoDB;
