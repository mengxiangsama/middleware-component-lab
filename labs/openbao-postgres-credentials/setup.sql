CREATE SCHEMA inventory;
CREATE TABLE inventory.shipments (
    order_id integer PRIMARY KEY,
    status text NOT NULL
);
INSERT INTO inventory.shipments VALUES (101, 'READY');

CREATE ROLE shipment_reader NOLOGIN;
REVOKE ALL ON DATABASE shipment FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE shipment TO shipment_reader;
GRANT USAGE ON SCHEMA inventory TO shipment_reader;
GRANT SELECT ON TABLE inventory.shipments TO shipment_reader;

CREATE ROLE bao_issuer LOGIN CREATEROLE PASSWORD '__GENERATED_ISSUER_PASSWORD__';
GRANT CONNECT ON DATABASE shipment TO bao_issuer;
GRANT shipment_reader TO bao_issuer WITH ADMIN TRUE;
GRANT shipment_reader TO bao_issuer WITH INHERIT FALSE;
GRANT shipment_reader TO bao_issuer WITH SET FALSE;
