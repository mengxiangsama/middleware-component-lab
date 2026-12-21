-- Fresh schema for the trade-aware path. Order IDs are global in this example.
CREATE TABLE sale_order (
    id text COLLATE "C" PRIMARY KEY,
    provider text COLLATE "C" NOT NULL,
    merchant text COLLATE "C" NOT NULL,
    cents bigint NOT NULL CHECK (cents > 0),
    currency text COLLATE "C" NOT NULL,
    status text NOT NULL CHECK (status IN ('PENDING', 'PAID', 'CLOSED'))
);

-- One immutable decision per actual charge. Review work is read from this table.
CREATE TABLE pay_trade (
    provider text COLLATE "C" NOT NULL,
    merchant text COLLATE "C" NOT NULL,
    trade_id text COLLATE "C" NOT NULL CHECK (trade_id <> ''),
    order_id text COLLATE "C" NOT NULL REFERENCES sale_order,
    cents bigint NOT NULL CHECK (cents > 0),
    currency text COLLATE "C" NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('ACCEPTED', 'REVIEW')),
    PRIMARY KEY (provider, merchant, trade_id)
);

CREATE UNIQUE INDEX one_accepted_trade ON pay_trade(order_id) WHERE outcome = 'ACCEPTED';

-- Each notification points to one immutable trade, which holds the order and amount.
CREATE TABLE pay_notice (
    provider text COLLATE "C" NOT NULL,
    merchant text COLLATE "C" NOT NULL,
    event_id text COLLATE "C" NOT NULL CHECK (event_id <> ''),
    trade_id text COLLATE "C" NOT NULL,
    PRIMARY KEY (provider, merchant, event_id),
    FOREIGN KEY (provider, merchant, trade_id) REFERENCES pay_trade
);

CREATE TABLE pay_outbox (
    order_id text COLLATE "C" PRIMARY KEY REFERENCES sale_order,
    provider text COLLATE "C" NOT NULL,
    merchant text COLLATE "C" NOT NULL,
    trade_id text COLLATE "C" NOT NULL,
    FOREIGN KEY (provider, merchant, trade_id) REFERENCES pay_trade
);
