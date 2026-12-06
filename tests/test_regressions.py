import json
import os
import tempfile
import unittest
from unittest.mock import patch

import app as admin
from hijack import dns, inject


class RegressionTests(unittest.TestCase):
    def test_secret_is_persisted_before_flask_configuration(self):
        self.assertEqual(admin.app.secret_key, admin._secret_key())

    def test_dns_a_and_aaaa_with_additional_record(self):
        question = b'\x03www\x07example\x03com\x00'
        for qtype in (1, 28):
            packet = (b'\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x01'
                      + question + qtype.to_bytes(2, 'big') + b'\x00\x01'
                      + b'\x00\x00\x29\x10\x00\x00\x00\x00\x00\x00\x00')
            query = dns.DNSQuery(packet)
            response = query.build_response('192.168.1.1')
            self.assertEqual(response[6:8], (1 if qtype == 1 else 0).to_bytes(2, 'big'))
            self.assertEqual(response[10:12], b'\x00\x00')
            self.assertEqual(len(response), query.question_end + (16 if qtype == 1 else 0))

    def test_invalid_settings_type(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'inject.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump([], f)
            with patch.object(inject, 'INJECT_PATH', path), patch.object(inject, 'ensure'), patch.dict(inject._cache, {'mtime': 0, 'data': None}):
                self.assertEqual(inject.settings()['ids']['topic'], 990001)

    def test_duplicate_ids_and_page_limit(self):
        base = dict(admin.DEFAULT_INJECT, extra_cols=[{'id': 990010, 'name': 'a', 'pages': [{'id': 990011, 'title': 'p'}]}])
        with patch.object(admin, '_inject', return_value=base):
            cols, error = admin._validate_extras([base['extra_cols'][0], base['extra_cols'][0]])
            self.assertIsNone(error)
            ids = [col['id'] for col in cols] + [page['id'] for col in cols for page in col['pages']]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertIsNotNone(admin._validate_extras([{'name': 'x', 'pages': [{}] * 31}])[1])

    def test_non_object_request_is_rejected(self):
        client = admin.app.test_client()
        with client.session_transaction() as session:
            session['ok'] = True
        for endpoint in ('inject', 'extras', 'password', 'attach'):
            self.assertEqual(client.post('/api/' + endpoint, json=[1]).status_code, 400)


if __name__ == '__main__':
    unittest.main()
