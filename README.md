# QUCS Workflow Replay

Reproducible, manifest-driven SPICE simulation experiments for Qucs-S workflows. The original RC low-pass examples use synthetic data and a standalone ngspice backend. A generated netlist can be reviewed and used as a starting point for a Qucs-S experiment.

## Installation

Use Python 3.9 or later. No third-party Python packages are needed. To execute simulations, install ngspice and make it available on PATH (for example, `sudo apt install ngspice` on Ubuntu or `brew install ngspice` on macOS with Homebrew). Check with `ngspice --version`.

## Replay an experiment

```sh
python3 workflow.py run examples/ac.json results/ac --run
python3 workflow.py run examples/dc.json results/dc --run
python3 workflow.py run examples/transient.json results/transient --run
```

Omit `--run` to generate netlists and manifests without a simulator. Add `--resume` alongside `--run` to reuse completed cases with matching inputs, simulator version and sample hash. Use a fresh output directory for a different manifest.

The manifest specifies the circuit parameters, analysis settings and optional parameter sweep. Sweeps form a Cartesian product in sorted parameter-name order. Example files cover AC magnitude and phase, a DC source sweep, and transient RC charging after a voltage step. Voltage amplitude applies to AC and transient; the DC analysis sweeps its own source voltage range.

| Analysis | Settings | CSV columns |
| --- | --- | --- |
| AC | `start_hz`, `stop_hz`, `points_per_decade` | Frequency (Hz), magnitude (V), phase (rad) |
| DC | `start_volts`, `stop_volts`, `step_volts` | Source and output (V) |
| Transient | `step_seconds`, `stop_seconds` | Time (s), output (V) |

All circuit parameters use SI units. Resistances and capacitances must be finite and positive, and voltage must be finite. Sweeps can include `resistance_ohms`, `capacitance_farads` and `voltage_volts`. A workflow is limited to 1,000 cases and a requested analysis grid of at most 100,001 points per case. Actual transient sample times may vary due to the simulator's adaptive stepping.

## Architecture and artifacts

1. Validate the JSON manifest and expand the parameter combinations.
2. Render one deterministic independent netlist per case and record SHA-256 hashes of the case and manifest.
3. Execute ngspice in each case directory with a timeout. Capture the simulator output, verify the sample columns, finite values and increasing independent variable, and update the checkpoint.
4. Emit a JSON report, CSV case summary and CSV waveform data. A failed case is marked in the report and the CLI returns nonzero.

```text
results/ac/
  manifest.json
  report.json
  report.csv
  case-0001/
    circuit.cir
    checkpoint.json
    simulation.log
    samples.dat
    samples.csv
```

Prepared cases contain the netlist and checkpoint. Executed cases include logs, exit status, simulator version and output hash. The report also includes the execution timestamp. Use separate output folders for separate concurrent runs.

## Regression comparison

```sh
python3 workflow.py run examples/ac.json results/reference --run
python3 workflow.py run examples/ac.json results/candidate --run
python3 workflow.py compare results/reference results/candidate results/comparison
```

Comparison checks matching case inputs, successful execution, sample counts, independent variables and waveform values. Each numeric value is compared using relative and absolute tolerances (defaults `1e-5` and `1e-8`). Set `--relative` and `--absolute` to change them. Comparison requires matching sample grids and writes `comparison.json` and `comparison.csv`. The CLI returns nonzero for mismatches. To study adaptive time-grid differences, configure the same simulator version and analysis settings for the reference and candidate runs.

## Original example

The existing AC-only manifest and CLI remain available:

```sh
python3 tool.py example.json results/legacy
python3 tool.py example.json results/legacy --run
```

## Development

```sh
python3 -m unittest discover -s tests -v
```

The integration test executes all three analyses when ngspice is installed and checks the AC response against the analytical RC transfer function, DC against its expected output, and transient against the final charging voltage. GitHub Actions installs ngspice for the test matrix.

This independent project uses original synthetic engineering examples and is distributed under the MIT license.
