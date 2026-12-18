import json
import math
import shutil
import tempfile
import unittest
from pathlib import Path

from workflow import compare, expand, read_samples, render_case, run_workflow

ROOT = Path(__file__).resolve().parents[1]


def example(kind):
    return json.loads((ROOT / 'examples' / f'{kind}.json').read_text())


class WorkflowTests(unittest.TestCase):
    def test_cartesian_sweep(self):
        cases = expand(example('ac'))
        self.assertEqual(len(cases), 8)
        self.assertEqual(len({tuple(c['parameters'].values()) for c in cases}), 8)

    def test_validation(self):
        manifest = example('ac')
        manifest['sweep']['resistance_ohms'] = [0]
        with self.assertRaises(ValueError):
            expand(manifest)
        manifest = example('dc')
        manifest['analysis']['step_volts'] = 0
        with self.assertRaises(ValueError):
            expand(manifest)

    def test_prepare_checkpoints(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            report = run_workflow(example('ac'), output)
            self.assertEqual(len(report['cases']), 8)
            self.assertTrue(all(c['status'] == 'prepared' for c in report['cases']))
            self.assertTrue((output / 'case-0001' / 'checkpoint.json').exists())
            self.assertTrue((output / 'report.csv').exists())
            with self.assertRaises(ValueError):
                run_workflow(example('dc'), output)

    def test_netlist_commands(self):
        for kind, prefix in [('ac', 'ac dec'), ('dc', 'dc V1'), ('transient', 'tran ')]:
            self.assertIn(prefix, render_case(expand(example(kind))[0]))

    def test_reject_invalid_samples(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'samples.dat'
            for contents in ('1 0\n1 1\n', '1 nan\n2 1\n', '1 1\n', '1 1 1\n2 2 2\n'):
                path.write_text(contents)
                with self.assertRaises(ValueError):
                    read_samples(path, 'dc')

    @unittest.skipUnless(shutil.which('ngspice'), 'ngspice required')
    def test_simulations_and_regression(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for kind in ('ac', 'dc', 'transient'):
                with self.subTest(kind=kind):
                    reference = root / kind / 'reference'
                    candidate = root / kind / 'candidate'
                    manifest = example(kind)
                    report = run_workflow(manifest, reference, execute=True)
                    self.assertTrue(all(c['status'] == 'passed' for c in report['cases']), report)
                    case = report['cases'][0]
                    samples = reference / case['case_id'] / 'samples.dat'
                    rows = read_samples(samples, kind)
                    if kind == 'ac':
                        p = case['parameters']
                        for freq, magnitude, phase in rows:
                            omega_rc = 2 * math.pi * freq * p['resistance_ohms'] * p['capacitance_farads']
                            self.assertAlmostEqual(magnitude, p['voltage_volts'] / math.hypot(1, omega_rc), places=5)
                            self.assertAlmostEqual(phase, -math.atan(omega_rc), places=5)
                    elif kind == 'dc':
                        self.assertTrue(all(math.isclose(x, y, abs_tol=1e-8) for x, y in rows))
                    else:
                        self.assertAlmostEqual(rows[-1][1], 1, places=3)
                    self.assertEqual(run_workflow(manifest, reference, execute=True, resume=True)['cases'], report['cases'])
                    run_workflow(manifest, candidate, execute=True)
                    self.assertTrue(compare(reference, candidate)['passed'])
                    changed = candidate / case['case_id'] / 'samples.dat'
                    rows[0][1] += 1
                    changed.write_text('\n'.join(' '.join(map(str, row)) for row in rows))
                    self.assertFalse(compare(reference, candidate)['passed'])
