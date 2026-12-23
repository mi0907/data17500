import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from update_history import parse_archive  # noqa: E402


class ParseArchiveTests(unittest.TestCase):
    def test_parses_k8_and_ignores_prize_columns(self):
        line = "2026342 2026-12-22 05 10 14 17 20 25 28 43 49 51 54 59 61 64 67 72 74 75 76 77 111,119,398 0 0"
        result = parse_archive("k8", line)
        self.assertEqual(result["records"][0]["main"], [5, 10, 14, 17, 20, 25, 28, 43, 49, 51, 54, 59, 61, 64, 67, 72, 74, 75, 76, 77])
        self.assertEqual(result["records"][0]["bonus"], [])

    def test_parses_ssq_main_and_bonus(self):
        result = parse_archive("ssq", "2026147 2026-12-22 09 10 17 19 29 33 12 100 200")
        self.assertEqual(result["records"][0]["main"], [9, 10, 17, 19, 29, 33])
        self.assertEqual(result["records"][0]["bonus"], [12])

    def test_parses_dlt_main_and_bonus(self):
        result = parse_archive("dlt", "26146 2026-12-21 02 11 15 21 25 02 12 100 200")
        self.assertEqual(result["records"][0]["main"], [2, 11, 15, 21, 25])
        self.assertEqual(result["records"][0]["bonus"], [2, 12])

    def test_preserves_p5_zero_digits(self):
        result = parse_archive("p5", "2026342 2026-12-22 0 8 9 3 4 12345")
        self.assertEqual(result["records"][0]["main"], [0, 8, 9, 3, 4])

    def test_rejects_invalid_number_and_duplicate_period(self):
        with self.assertRaises(ValueError):
            parse_archive("ssq", "2026147 2026-12-22 09 10 17 19 29 34 12")
        with self.assertRaises(ValueError):
            parse_archive("p5", "2026342 2026-12-22 0 8 9 3 4\n2026342 2026-12-23 1 2 3 4 5")


if __name__ == "__main__":
    unittest.main()
