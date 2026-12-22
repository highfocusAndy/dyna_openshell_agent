#!/usr/bin/env python3
"""Offline tests for ungated.py. No network, no Amazon, no keys: Amazon's answers are made up here."""
import unittest

import ungated

UNGATED = {"restrictions": []}
GATED = {"restrictions": [{"marketplaceId": "ATVPDKIKX0DER", "conditionType": "new_new", "reasons": [
    {"reasonCode": "APPROVAL_REQUIRED", "message": "You need approval to list this brand.",
     "links": [{"resource": "https://example.test/approve", "verb": "GET", "title": "Request approval"}]}]}]}
NOT_FOUND = {"restrictions": [{"reasons": [{"reasonCode": "ASIN_NOT_FOUND", "message": "not found"}]}]}


class Fresh(unittest.TestCase):
    def setUp(self):
        ungated._CACHE = {}          # an empty memory for every test; the real file is never touched

    def fetcher(self, answer):
        self.calls = 0

        def fetch(asin, token, seller):
            self.calls += 1
            return answer
        return fetch


class Parse(Fresh):
    def test_empty_list_is_ungated(self):
        self.assertIs(ungated.parse(UNGATED)["gated"], False)

    def test_reasons_mean_gated_and_keep_the_approval_link(self):
        v = ungated.parse(GATED)
        self.assertIs(v["gated"], True)
        self.assertEqual(v["codes"], ["APPROVAL_REQUIRED"])
        self.assertEqual(v["approval_url"], "https://example.test/approve")

    def test_asin_not_found_is_neither(self):
        self.assertIsNone(ungated.parse(NOT_FOUND)["gated"])

    def test_garbage_raises_instead_of_guessing(self):
        for bad in ({}, {"restrictions": "x"}, None, []):
            with self.assertRaises(ungated.UngatedError):
                ungated.parse(bad)


class Check(Fresh):
    def test_bad_asin_is_refused(self):
        with self.assertRaises(ungated.UngatedError):
            ungated.check("nope", "t", "S", fetch=self.fetcher(UNGATED))

    def test_second_ask_comes_from_memory(self):
        f = self.fetcher(UNGATED)
        first = ungated.check("B000000001", "t", "S", fetch=f, now=1000)
        second = ungated.check("B000000001", "t", "S", fetch=f, now=1000 + 3600)
        self.assertEqual(self.calls, 1)
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])

    def test_old_answer_is_asked_again_after_7_days(self):
        f = self.fetcher(UNGATED)
        ungated.check("B000000001", "t", "S", fetch=f, now=1000)
        ungated.check("B000000001", "t", "S", fetch=f, now=1000 + 8 * 86400)
        self.assertEqual(self.calls, 2)

    def test_failed_check_is_not_remembered(self):
        def boom(asin, token, seller):
            raise ungated.UngatedError("down")
        with self.assertRaises(ungated.UngatedError):
            ungated.check("B000000001", "t", "S", fetch=boom, now=1000)
        self.assertNotIn("B000000001", ungated._CACHE)

    def test_sentences(self):
        self.assertIn("Ungated", ungated.label(dict(ungated.parse(UNGATED))))
        self.assertIn("https://example.test/approve", ungated.label(dict(ungated.parse(GATED))))
        self.assertIn("Not sold", ungated.label(dict(ungated.parse(NOT_FOUND))))


if __name__ == "__main__":
    unittest.main(verbosity=2)
