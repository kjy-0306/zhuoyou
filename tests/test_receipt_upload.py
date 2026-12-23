import unittest

import store
import views


class ReceiptUploadTests(unittest.TestCase):
    def test_payment_form_uses_server_upload_limit(self):
        payment = {"id": "synthetic-payment", "amount": 100}
        booking = {"id": "synthetic-order", "checked_out": None}
        form = views.payment_form(payment, booking, 1800000000)
        self.assertIn(f'data-max-proof="{store.MAX_PROOF}"', form)
        self.assertIn('data-proof-error role="alert" hidden', form)

    def test_upload_size_boundary_is_enforced_on_server(self):
        signature = b"\x89PNG\r\n\x1a\n"
        proof = signature + bytes(store.MAX_PROOF - len(signature))
        self.assertEqual(store.image_type(proof), "image/png")
        for invalid in (b"", proof + b"\x00"):
            with self.subTest(size=len(invalid)), self.assertRaises(ValueError):
                store.image_type(invalid)
