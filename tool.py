import argparse
import hashlib
import json
import math
import shutil
import subprocess
from pathlib import Path

def positive(spec, name):
    value = spec[name]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a positive number")
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return value

def render(spec):
    resistance = positive(spec, "resistance_ohms")
    capacitance = positive(spec, "capacitance_farads")
    start = positive(spec, "start_hz")
    stop = positive(spec, "stop_hz")
    points = spec["points_per_decade"]
    if isinstance(points, bool) or not isinstance(points, int) or not 1 <= points <= 1000:
        raise ValueError("points_per_decade must be an integer from 1 to 1000")
    if stop <= start:
        raise ValueError("stop_hz must exceed start_hz")
    return (
        "RC low-pass reproducibility example\n"
        "V1 in 0 AC 1\n"
        f"R1 in out {resistance:.12g}\n"
        f"C1 out 0 {capacitance:.12g}\n"
        f".ac dec {points} {start:.12g} {stop:.12g}\n"
        ".print ac vm(out) vp(out)\n.end\n"
    )

def prepare(spec, output):
    netlist = render(spec)
    output.mkdir(parents=True, exist_ok=True)
    (output / "circuit.cir").write_text(netlist, encoding="utf-8")
    canonical = json.dumps(spec, sort_keys=True, separators=(",", ":"), allow_nan=False)
    audit = {"manifest_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
             "netlist_sha256": hashlib.sha256(netlist.encode()).hexdigest(),
             "simulation_executed": False}
    (output / "manifest.json").write_text(canonical + "\n")
    return audit

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    audit = prepare(json.loads(args.manifest.read_text()), args.output)
    if args.run:
        executable = shutil.which("ngspice")
        if executable is None:
            parser.error("ngspice was not found on PATH")
        result = subprocess.run([executable, "-b", "circuit.cir"],
                                cwd=args.output, capture_output=True, text=True, timeout=120)
        (args.output / "simulation.log").write_text(result.stdout + result.stderr)
        audit.update(simulation_executed=True, exit_code=result.returncode)
    (args.output / "audit.json").write_text(json.dumps(audit, indent=2) + "\n")
    print(json.dumps(audit, indent=2))
    return audit.get("exit_code", 0)

if __name__ == "__main__":
    raise SystemExit(main())
