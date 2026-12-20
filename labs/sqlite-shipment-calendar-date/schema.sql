CREATE TABLE shipment_intake (
  shipment_ref TEXT PRIMARY KEY NOT NULL,
  ship_day TEXT NOT NULL CHECK (
    ship_day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
    AND ship_day >= '0001-01-01'
    AND date(ship_day, '+0 days') IS ship_day
  )
) STRICT;
