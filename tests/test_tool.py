import tempfile
import unittest
from pathlib import Path
from tool import render, prepare
SPEC = dict(resistance_ohms=1000, capacitance_farads=1e-9, start_hz=100, stop_hz=1e6, points_per_decade=20)

class ReplayTests(unittest.TestCase):
    def test_valid_netlist(self):
        self.assertIn('.ac dec 20 100 1000000', render(SPEC))
    def test_invalid_sweep(self):
        with self.assertRaises(ValueError):
            render(dict(SPEC, stop_hz=10))
    def test_injection_rejected(self):
        with self.assertRaises(ValueError):
            render(dict(SPEC, resistance_ohms='1k\n.end'))
    def test_reproducibility(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.assertEqual(prepare(SPEC, Path(a)), prepare(SPEC, Path(b)))
            self.assertTrue((Path(a) / 'circuit.cir').exists())
