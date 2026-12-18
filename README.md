# qucs-workflow-replay

Reproducible, manifest-driven SPICE simulation experiments for Qucs-S workflows.

This tool generates a deterministic RC circuit experiment from a JSON manifest.
It writes an independent SPICE netlist, optionally invokes a locally installed
ngspice binary, and stores the simulator log. The generated netlist can also be
reviewed or imported in an appropriate Qucs-S workflow.

## Quick start

```sh
python3 tool.py example.json results
python3 tool.py example.json results --run
```

The first command works without a simulator. The second requires ngspice on PATH.
The circuit is original synthetic example data. The manifest contains R, C, and
an AC frequency sweep. Its canonical JSON SHA-256 identifies the inputs.

This independent implementation demonstrates explicit, auditable simulation replay.
It was created for the portfolio and is separate from the earlier deleted GUI replay.

## Development

Python 3.9+. Run `python3 -m unittest discover -s tests -v`.

This is a newly developed independent portfolio example using synthetic engineering data.
