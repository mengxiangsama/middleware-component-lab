import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pydantic import ValidationError

from worker_settings import WorkerSettings


class WorkerSettingsTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.env_file = root / "shipment.env"
        self.env_file.write_text(
            "SHIP_QUEUE=shipment-dev\n"
            "SHIP_POLLER__BATCH_SIZE=20\n"
            "SHIP_POLLER__POLL_SECONDS=8\n",
            encoding="utf-8",
        )
        self.secrets_dir = root / "secrets"
        self.secrets_dir.mkdir()
        self.token_file = self.secrets_dir / "SHIP_ACCESS_TOKEN"
        self.token_file.write_text("fixture-only-value\n", encoding="utf-8")
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def load_settings(self):
        return WorkerSettings(_env_file=self.env_file, _secrets_dir=self.secrets_dir)

    def test_container_environment_overrides_only_specified_values(self):
        local = self.load_settings()
        self.assertEqual((local.queue, local.poller.batch_size, local.poller.poll_seconds),
                         ("shipment-dev", 20, 8))

        os.environ.update(SHIP_QUEUE="shipment-east", SHIP_POLLER__BATCH_SIZE="50")
        deployed = self.load_settings()
        self.assertEqual((deployed.queue, deployed.poller.batch_size, deployed.poller.poll_seconds),
                         ("shipment-east", 50, 8))
        self.assertEqual(deployed.access_token.get_secret_value(), "fixture-only-value")
        self.assertNotIn("fixture-only-value", deployed.model_dump_json())
        print("local shipment-dev/20/8; deployed shipment-east/50/8")

    def test_invalid_override_fails_startup_instead_of_silently_using_dotenv(self):
        os.environ["SHIP_POLLER__BATCH_SIZE"] = "0"
        with self.assertRaises(ValidationError) as raised:
            self.load_settings()
        problems = raised.exception.errors(include_input=False)
        self.assertEqual([(problem["loc"], problem["type"]) for problem in problems],
                         [(("poller", "batch_size"), "greater_than_equal")])
        print("invalid batch size: poller.batch_size / greater_than_equal")

    def test_missing_mounted_credential_fails_startup(self):
        self.token_file.unlink()
        with self.assertRaises(ValidationError) as raised:
            self.load_settings()
        problems = raised.exception.errors(include_input=False)
        self.assertEqual([(problem["loc"], problem["type"]) for problem in problems],
                         [(("access_token",), "missing")])
        print("missing credential: access_token / missing")
