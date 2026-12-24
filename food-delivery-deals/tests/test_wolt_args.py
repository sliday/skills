import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import wolt


class CoordinateArguments(unittest.TestCase):
    def test_latitude_stops_at_90_and_longitude_at_180(self):
        self.assertEqual(wolt.latitude('-90'), -90)
        self.assertEqual(wolt.coord('139.7'), 139.7)
        for parse, text in ((wolt.latitude, '139.7'), (wolt.latitude, 'nan'), (wolt.coord, '181')):
            with self.assertRaises(ValueError):
                parse(text)


if __name__ == '__main__':
    unittest.main()
