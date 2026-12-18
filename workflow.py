"""Run validated RC experiments and compare simulator results."""

import argparse
import csv
import hashlib
import itertools
import json
import math
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


PARAMETERS = {"resistance_ohms", "capacitance_farads", "voltage_volts"}
ANALYSIS_FIELDS = {
    "ac": {"start_hz", "stop_hz", "points_per_decade"},
    "dc": {"start_volts", "stop_volts", "step_volts"},
    "transient": {"step_seconds", "stop_seconds"},
}
MAX_CASES = 1000
MAX_POINTS = 100000


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def number(value, name, minimum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if minimum is not None and value <= minimum:
        raise ValueError(f"{name} must exceed {minimum}")
    return value


def validate_parameters(parameters):
    if not isinstance(parameters, dict) or set(parameters) != PARAMETERS:
        raise ValueError(f"parameters must contain {', '.join(sorted(PARAMETERS))}")
    for key, value in parameters.items():
        number(value, key, 0 if key != "voltage_volts" else None)


def validate_analysis(analysis):
    if not isinstance(analysis, dict) or not isinstance(analysis.get("type"), str):
        raise ValueError("analysis must have a type")
    kind = analysis["type"]
    if kind not in ANALYSIS_FIELDS or set(analysis) != ANALYSIS_FIELDS[kind] | {"type"}:
        raise ValueError(f"invalid analysis fields for {kind}")
    if kind == "ac":
        start = number(analysis["start_hz"], "start_hz", 0)
        stop = number(analysis["stop_hz"], "stop_hz", start)
        density = analysis["points_per_decade"]
        if type(density) is not int or not 1 <= density <= 1000:
            raise ValueError("points_per_decade must be an integer from 1 to 1000")
        count = (math.log10(stop) - math.log10(start)) * density
    elif kind == "dc":
        start = number(analysis["start_volts"], "start_volts")
        stop = number(analysis["stop_volts"], "stop_volts", start)
        step = number(analysis["step_volts"], "step_volts", 0)
        count = (stop - start) / step
    else:
        step = number(analysis["step_seconds"], "step_seconds", 0)
        stop = number(analysis["stop_seconds"], "stop_seconds", step)
        count = stop / step
    if not 1 <= count <= MAX_POINTS:
        raise ValueError(f"analysis must request between 2 and {MAX_POINTS + 1} points")


def expand(manifest):
    if not isinstance(manifest, dict) or set(manifest) - {"version", "parameters", "analysis", "sweep"}:
        raise ValueError("invalid workflow manifest")
    if type(manifest.get("version")) is not int or manifest["version"] != 1:
        raise ValueError("workflow version must be 1")
    parameters = manifest.get("parameters")
    analysis = manifest.get("analysis")
    validate_parameters(parameters)
    validate_analysis(analysis)
    sweep = manifest.get("sweep", {})
    if not isinstance(sweep, dict) or set(sweep) - PARAMETERS:
        raise ValueError("sweep must contain supported parameter names")
    keys = sorted(sweep)
    for key in keys:
        values = sweep[key]
        if not isinstance(values, list) or not values:
            raise ValueError(f"{key} sweep must be a nonempty array")
        for value in values:
            number(value, key, 0 if key != "voltage_volts" else None)
    if math.prod(len(sweep[key]) for key in keys) > MAX_CASES:
        raise ValueError(f"sweep exceeds {MAX_CASES} cases")
    cases = []
    for values in itertools.product(*(sweep[key] for key in keys)):
        case = {"parameters": dict(parameters, **dict(zip(keys, values))), "analysis": analysis}
        cases.append(case)
    return cases


def render_case(case):
    p, a = case["parameters"], case["analysis"]
    voltage = p["voltage_volts"]
    kind = a["type"]
    if kind == "ac":
        source = f"V1 in 0 DC 0 AC {voltage:.17g}"
        command = f"ac dec {a['points_per_decade']} {a['start_hz']:.17g} {a['stop_hz']:.17g}"
        vectors = "mag(v(out)) ph(v(out))"
    elif kind == "dc":
        source = f"V1 in 0 DC {voltage:.17g}"
        command = f"dc V1 {a['start_volts']:.17g} {a['stop_volts']:.17g} {a['step_volts']:.17g}"
        vectors = "v(out)"
    else:
        source = f"V1 in 0 PULSE(0 {voltage:.17g} 0 1p 1p {a['stop_seconds']:.17g} {2*a['stop_seconds']:.17g})"
        command = f"tran {a['step_seconds']:.17g} {a['stop_seconds']:.17g}"
        vectors = "v(out)"
    return (f"RC workflow {kind}\n{source}\nR1 in out {p['resistance_ohms']:.17g}\n"
            f"C1 out 0 {p['capacitance_farads']:.17g}\n.control\nset wr_singlescale\n"
            f"set numdgt=17\n{command}\nwrdata samples.dat {vectors}\nquit\n.endc\n.end\n")


def columns(kind):
    return {"ac": ["frequency_hz", "magnitude_volts", "phase_radians"],
            "dc": ["source_volts", "output_volts"],
            "transient": ["time_seconds", "output_volts"]}[kind]


def read_samples(path, kind):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = [float(field) for field in line.split()]
        if len(row) != len(columns(kind)) or not all(math.isfinite(value) for value in row):
            raise ValueError("invalid simulator sample")
        if rows and row[0] <= rows[-1][0]:
            raise ValueError("simulator sample axis must be strictly increasing")
        rows.append(row)
    if len(rows) < 2:
        raise ValueError("simulator produced fewer than two samples")
    return rows


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def run_workflow(manifest, output, execute=False, resume=False):
    cases = expand(manifest)
    fingerprint = digest(canonical(manifest))
    output.mkdir(parents=True, exist_ok=True)
    previous_path = output / "report.json"
    if previous_path.exists():
        previous = json.loads(previous_path.read_text())
        if previous["manifest_sha256"] != fingerprint:
            raise ValueError("output contains a different workflow; choose a fresh directory")
    executable = shutil.which("ngspice") if execute else None
    if execute and executable is None:
        raise ValueError("ngspice was not found on PATH")
    version = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=15).stdout.strip() if execute else None
    report = {"schema_version": 1, "manifest_sha256": fingerprint,
              "generated_at": datetime.now(timezone.utc).isoformat(), "simulator_version": version, "cases": []}
    write_json(output / "manifest.json", manifest)
    for index, case in enumerate(cases, 1):
        folder = output / f"case-{index:04d}"
        folder.mkdir(exist_ok=True)
        netlist = render_case(case)
        record = {"case_id": folder.name, "input_sha256": digest(canonical(case)),
                  "netlist_sha256": digest(netlist), "analysis": case["analysis"]["type"],
                  "parameters": case["parameters"], "status": "prepared"}
        checkpoint = folder / "checkpoint.json"
        samples = folder / "samples.dat"
        saved = json.loads(checkpoint.read_text()) if resume and checkpoint.exists() else {}
        if (execute and saved.get("status") == "passed" and saved.get("netlist_sha256") == record["netlist_sha256"]
                and saved.get("input_sha256") == record["input_sha256"] and saved.get("simulator_version") == version
                and samples.exists() and saved.get("samples_sha256") == digest(samples.read_text())):
            rows = read_samples(samples, record["analysis"])
            record = saved
            write_csv(folder / "samples.csv", columns(record["analysis"]), rows)
        else:
            for stale in (samples, folder / "samples.csv", folder / "simulation.log"):
                stale.unlink(missing_ok=True)
            (folder / "circuit.cir").write_text(netlist, encoding="utf-8")
            write_json(checkpoint, record)
            if execute:
                try:
                    result = subprocess.run([executable, "-b", "circuit.cir"], cwd=folder,
                                            capture_output=True, text=True, timeout=120)
                    (folder / "simulation.log").write_text(result.stdout + result.stderr, encoding="utf-8")
                    record["exit_code"] = result.returncode
                    if result.returncode:
                        raise ValueError(f"simulator exited with code {result.returncode}")
                    rows = read_samples(samples, record["analysis"])
                    write_csv(folder / "samples.csv", columns(record["analysis"]), rows)
                    record.update(status="passed", sample_count=len(rows), simulator_version=version,
                                  samples_sha256=digest(samples.read_text()))
                except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                    record.update(status="failed", error=str(error))
            write_json(checkpoint, record)
        report["cases"].append(record)
        write_json(previous_path, report)
    write_csv(output / "report.csv", ["case_id", "analysis", "status", "sample_count", "input_sha256"],
              ([r["case_id"], r["analysis"], r["status"], r.get("sample_count", ""), r["input_sha256"]] for r in report["cases"]))
    return report


def compare(reference, candidate, absolute=1e-8, relative=1e-5):
    for value, name in ((absolute, "absolute tolerance"), (relative, "relative tolerance")):
        number(value, name)
        if value < 0:
            raise ValueError(f"{name} cannot be negative")
    ref = json.loads((reference / "report.json").read_text())
    cand = json.loads((candidate / "report.json").read_text())
    expected = {r["case_id"]: r for r in ref["cases"]}
    actual = {r["case_id"]: r for r in cand["cases"]}
    results = []
    for case_id in sorted(expected.keys() | actual.keys()):
        r, c = expected.get(case_id), actual.get(case_id)
        if not r or not c or r["status"] != "passed" or c["status"] != "passed" or r["input_sha256"] != c["input_sha256"]:
            results.append({"case_id": case_id, "passed": False, "reason": "missing, incomplete or different case"})
            continue
        kind = r["analysis"]
        a = read_samples(reference / case_id / "samples.dat", kind)
        b = read_samples(candidate / case_id / "samples.dat", kind)
        passed = len(a) == len(b) and all(math.isclose(x, y, rel_tol=relative, abs_tol=absolute)
                                         for row_a, row_b in zip(a, b) for x, y in zip(row_a, row_b))
        results.append({"case_id": case_id, "passed": passed, "reason": "within tolerance" if passed else "sample mismatch"})
    return {"passed": bool(results) and all(r["passed"] for r in results), "cases": results,
            "absolute_tolerance": absolute, "relative_tolerance": relative}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("manifest", type=Path)
    run.add_argument("output", type=Path)
    run.add_argument("--run", action="store_true", help="execute ngspice")
    run.add_argument("--resume", action="store_true", help="reuse verified completed cases")
    diff = commands.add_parser("compare")
    diff.add_argument("reference", type=Path)
    diff.add_argument("candidate", type=Path)
    diff.add_argument("output", type=Path)
    diff.add_argument("--absolute", type=float, default=1e-8)
    diff.add_argument("--relative", type=float, default=1e-5)
    args = parser.parse_args()
    try:
        if args.command == "run":
            report = run_workflow(json.loads(args.manifest.read_text()), args.output, args.run, args.resume)
            return int(any(r["status"] == "failed" for r in report["cases"]))
        report = compare(args.reference, args.candidate, args.absolute, args.relative)
        args.output.mkdir(parents=True, exist_ok=True)
        write_json(args.output / "comparison.json", report)
        write_csv(args.output / "comparison.csv", ["case_id", "passed", "reason"],
                  ([r["case_id"], r["passed"], r["reason"]] for r in report["cases"]))
        return int(not report["passed"])
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
