import os
import unittest

import psycopg
from psycopg import errors, pq


INSERT_EVENT = "INSERT INTO shipment_events (shipment_id, status) VALUES (%s, %s)"


def connect():
    return psycopg.connect(
        host="127.0.0.1",
        port=os.environ["PIPELINE_PORT"],
        user="pipeline",
        password=os.environ["PIPELINE_PASSWORD"],
        dbname="pipeline_lab",
        autocommit=True,
        connect_timeout=3,
        options="-c statement_timeout=5000",
    )


class ShipmentPipelineTest(unittest.TestCase):
    def test_group_rollback_and_recovery(self):
        self.assertTrue(psycopg.capabilities.has_pipeline())
        with connect() as writer:
            print(f"PostgreSQL {writer.info.parameter_status('server_version')}, "
                  f"Psycopg {psycopg.__version__}, libpq {pq.version()}")
            writer.execute("""
                CREATE TABLE shipment_events (
                    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    shipment_id text NOT NULL UNIQUE,
                    status text NOT NULL
                )
            """)

            with writer.pipeline() as pipeline:
                writer.execute(INSERT_EVENT, ("shipment-101", "packed"))
                writer.execute(INSERT_EVENT, ("shipment-102", "dispatched"))
                pipeline.sync()

                with self.assertRaises(errors.UniqueViolation) as duplicate:
                    writer.execute(INSERT_EVENT, ("shipment-103", "packed"))
                    writer.execute(INSERT_EVENT, ("shipment-101", "duplicate"))
                    writer.execute(INSERT_EVENT, ("shipment-104", "packed"))
                    pipeline.sync()
                self.assertEqual(duplicate.exception.sqlstate, "23505")
                self.assertEqual(writer.info.transaction_status, pq.TransactionStatus.IDLE)

                writer.execute(INSERT_EVENT, ("shipment-105", "dispatched"))
                pipeline.sync()

            with connect() as reader:
                rows = reader.execute("""
                    SELECT event_id, shipment_id, status
                    FROM shipment_events
                    ORDER BY event_id
                """).fetchall()

        self.assertEqual(rows, [
            (1, "shipment-101", "packed"),
            (2, "shipment-102", "dispatched"),
            (5, "shipment-105", "dispatched"),
        ])
        print("failed batch: SQLSTATE 23505; shipment-103 rolled back; shipment-104 skipped")
        print(f"committed rows: {rows}")


if __name__ == "__main__":
    unittest.main()
