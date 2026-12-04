from base64 import b64encode
from unittest import TestCase

from quest_sync.utils.sync_tokens import decode_sync_token, encode_sync_token

MAX_POSTGRES_BIGINT = 2**63 - 1


class SyncTokenTests(TestCase):
    # Encodes the sync number as padded Base64.
    def test_encodes_the_sync_number_as_padded_base64(self):
        self.assertEqual(encode_sync_token(1842), "MTg0Mg==")

    # Decoding recovers the sync number.
    def test_decoding_recovers_the_sync_number(self):
        for number in (0, 100, 1842, MAX_POSTGRES_BIGINT):
            with self.subTest(number=number):
                token = encode_sync_token(number)
                self.assertEqual(decode_sync_token(token), number)

    # Rejects malformed or noncanonical Base64.
    def test_rejects_malformed_or_noncanonical_base64(self):
        for token in ("", "%%%", "MTAw\n", "MTg0Mg", "MTg0Mh=="):
            with self.subTest(token=token), self.assertRaises(ValueError):
                decode_sync_token(token)

    # Rejects Base64 that does not encode a sync number.
    def test_rejects_base64_that_does_not_encode_a_sync_number(self):
        for content in (b"001", b"1.0", b"full:0:100"):
            token = b64encode(content).decode("ascii")
            with self.subTest(content=content), self.assertRaises(ValueError):
                decode_sync_token(token)

    # Rejects decoded numbers outside the database range.
    def test_rejects_decoded_numbers_outside_the_database_range(self):
        for number in (-1, MAX_POSTGRES_BIGINT + 1, 10**19):
            token = b64encode(str(number).encode("ascii")).decode("ascii")
            with self.subTest(number=number), self.assertRaises(ValueError):
                decode_sync_token(token)

    # Does not encode numbers outside the database range.
    def test_does_not_encode_numbers_outside_the_database_range(self):
        for number in (-1, MAX_POSTGRES_BIGINT + 1):
            with self.subTest(number=number), self.assertRaises(ValueError):
                encode_sync_token(number)
