import datetime as dt
import unittest

import jwt
from cryptography.hazmat.primitives.asymmetric import ec

ISSUER = "https://issuer.example.invalid"
AUDIENCE = "warehouse-query"
ALGORITHM = "ES256"


def authorize_order_read(encoded, trusted_keys):
    # The unverified header is only a selector within an out-of-band trust set.
    key_id = jwt.get_unverified_header(encoded).get("kid")
    if not isinstance(key_id, str) or key_id not in trusted_keys:
        raise jwt.InvalidTokenError("unknown signing key")
    claims = jwt.decode(
        encoded, key=trusted_keys[key_id], algorithms=[ALGORITHM],
        issuer=ISSUER, audience=AUDIENCE,
        options={"require": ["sub", "exp", "iss", "aud", "scope"]},
    )
    scope = claims["scope"]
    if not isinstance(scope, str) or "order.read" not in scope.split():
        raise PermissionError("order.read required")
    return claims["sub"]


class RotationTest(unittest.TestCase):
    def setUp(self):
        self.old = ec.generate_private_key(ec.SECP256R1())
        self.new = ec.generate_private_key(ec.SECP256R1())
        self.before = {"v1": self.old.public_key()}
        self.overlap = {**self.before, "v2": self.new.public_key()}
        self.after = {"v2": self.new.public_key()}

    def issue(self, kid, key, **overrides):
        now = dt.datetime.now(dt.timezone.utc)
        claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": "warehouse-HZ-01",
                  "exp": now + dt.timedelta(minutes=5), "scope": "order.read"}
        return jwt.encode(claims | overrides, key, algorithm=ALGORITHM, headers={"kid": kid})

    def test_verifiers_receive_new_public_key_before_issuer_switches(self):
        old = self.issue("v1", self.old)
        new = self.issue("v2", self.new)
        self.assertEqual(authorize_order_read(old, self.before), "warehouse-HZ-01")
        with self.assertRaises(jwt.InvalidTokenError):
            authorize_order_read(new, self.before)
        self.assertEqual(authorize_order_read(old, self.overlap), "warehouse-HZ-01")
        self.assertEqual(authorize_order_read(new, self.overlap), "warehouse-HZ-01")
        self.assertEqual(authorize_order_read(new, self.after), "warehouse-HZ-01")
        with self.assertRaises(jwt.InvalidTokenError):
            authorize_order_read(old, self.after)

    def test_retaining_old_key_does_not_override_normal_token_checks(self):
        expired = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)
        with self.assertRaises(jwt.ExpiredSignatureError):
            authorize_order_read(self.issue("v1", self.old, exp=expired), self.overlap)
        with self.assertRaises(jwt.InvalidAudienceError):
            authorize_order_read(self.issue("v2", self.new, aud="billing"), self.overlap)
        with self.assertRaises(PermissionError):
            authorize_order_read(self.issue("v2", self.new, scope="order.list"), self.overlap)


if __name__ == "__main__":
    unittest.main(verbosity=2)
