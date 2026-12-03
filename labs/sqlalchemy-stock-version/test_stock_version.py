import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from stock import Base, Stock


class StockVersionTest(unittest.TestCase):
    def test_an_old_inventory_snapshot_cannot_overwrite_a_committed_reservation(self):
        with TemporaryDirectory(prefix="sqlalchemy-stock-") as directory:
            database = Path(directory) / "stock.sqlite3"
            engine = create_engine(f"sqlite:///{database}")
            try:
                Base.metadata.create_all(engine)
                with Session(engine) as setup:
                    setup.add(Stock(sku="SKU-101", available=10))
                    setup.commit()

                with Session(engine, expire_on_commit=False) as east, Session(
                    engine, expire_on_commit=False
                ) as west:
                    first = east.get(Stock, "SKU-101")
                    stale = west.get(Stock, "SKU-101")
                    self.assertEqual((10, 1), (first.available, first.version))
                    self.assertEqual((10, 1), (stale.available, stale.version))
                    east.commit()
                    west.commit()

                    first.available -= 3
                    east.commit()
                    self.assertEqual((7, 2), (first.available, first.version))

                    stale.available -= 4
                    with self.assertRaises(StaleDataError):
                        west.commit()
                    west.rollback()
                    self.assert_stock(engine, (7, 2))

                    current = west.get(Stock, "SKU-101")
                    self.assertEqual((7, 2), (current.available, current.version))
                    current.available -= 4
                    west.commit()

                self.assert_stock(engine, (3, 3))
                print("stock/version: 10/1 -> 7/2 -> stale update rejected -> 3/3 after reread")
            finally:
                engine.dispose()

    def assert_stock(self, engine, expected):
        with Session(engine) as reader:
            current = reader.get(Stock, "SKU-101")
            self.assertEqual(expected, (current.available, current.version))
