import hashlib
import subprocess
import sys
import unittest
from pathlib import Path

from seed import generate


class SeedTest(unittest.TestCase):
    def generate(self, seed):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("seed.py")), "--seed", str(seed)],
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr[:300])
        self.assertTrue(result.stdout)
        self.assertEqual(result.stderr.strip().decode(), hashlib.sha256(result.stdout).hexdigest())
        return result.stdout

    def test_repeatable_bytes_and_seed_change(self):
        first = self.generate(42)
        self.assertEqual(first, self.generate(42))
        self.assertNotEqual(first, self.generate(43))

    def test_seed_changes_business_data(self):
        for left, right in zip(generate(42), generate(43)):
            self.assertNotEqual([row[:3] for row in left], [row[:3] for row in right])

    def test_references_and_limits_across_seeds(self):
        for seed in (0, 28, 98765):
            accounts, orders, requests = generate(seed)
            caps = {"sme": 400_000_000, "mid": 2_000_000_000, "enterprise": 10_000_000_000}
            limits = {row[0]: caps[row[3]] for row in accounts}
            self.assertEqual(len(limits), 200)
            self.assertEqual(len({row[5] for row in requests}), 300)
            for row in accounts:
                self.assertTrue(0 <= row[5] <= limits[row[0]])
            for row in orders + requests:
                self.assertIn(row[1], limits)
                self.assertGreater(row[2], 0)
                self.assertEqual(row[2] % 1_000_000, 0)
            for row in requests:
                self.assertLessEqual(row[2], min(5_000_000_000, limits[row[1]]))
