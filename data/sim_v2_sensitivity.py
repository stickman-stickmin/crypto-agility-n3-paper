#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""sim_v2_sensitivity.py -- extended loss grid for the sim_v2 model.

WHAT THIS IS: the same discrete-event model as ``sim_v2.py``, run at two loss
levels outside the reported grid ($p=0.40$ and $p=0.50$), so that the paper can
report how the erasure rate and the silent-window distribution move when the
loss parameter is pushed beyond the range the main table covers.

WHAT THIS IS NOT: a new model, a change to ``sim_v2.py``, or a measurement.
``LOSS_LEVELS`` is a module-level constant that ``run_scenario_a`` reads at call
time, so overriding it before the call leaves the model, the seeding scheme and
every existing cell untouched.  Seeds are a function of
``(loss, msgs, run_idx)``, so the two new levels are independent draws with the
same per-run seed derivation the reported levels use; the levels already in
``refresh_v2.csv`` are not re-drawn and do not change.

Correlated loss, data-plane loss, and a distribution over crash durations are
*not* swept here; the paper states why (a new loss generator would change every
number, and the direction of the resulting bias is argued analytically instead).

Outputs, written under ``data/sensitivity_v2/``:
    refresh_v2_ext.csv      per-cycle rows, same schema as refresh_v2.csv
    ext_summary.json        the scenario-A summary the tables are built from
"""
import importlib.util
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
EXT_LOSS_LEVELS = [0.40, 0.50]


def load_sim():
    spec = importlib.util.spec_from_file_location("sim_v2", HERE / "sim_v2.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    mod = load_sim()
    out_dir = HERE / "sensitivity_v2"
    out_dir.mkdir(parents=True, exist_ok=True)

    mod.LOSS_LEVELS = list(EXT_LOSS_LEVELS)
    summary_a = mod.run_scenario_a(out_dir / "refresh_v2_ext.csv",
                                   mod.SCENARIO_A_RUNS)

    payload = {
        "title": "sim_v2 extended loss grid (sensitivity only)",
        "model_class": "abstract discrete-event model output; not a measurement",
        "generated_by": "data/sim_v2_sensitivity.py",
        "sim_v2_seed": mod.SEED,
        "runs_per_cell": mod.SCENARIO_A_RUNS,
        "loss_levels": list(EXT_LOSS_LEVELS),
        "scenario_a": summary_a,
        "note": ("Only the loss parameter is moved. The model, the constants "
                 "and the seeding scheme are those of sim_v2.py; the cells "
                 "already reported in refresh_v2.csv are unaffected."),
    }
    (out_dir / "ext_summary.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8", newline="\n")
    print("wrote: %s" % (out_dir / "refresh_v2_ext.csv"))
    print("wrote: %s" % (out_dir / "ext_summary.json"))


if __name__ == "__main__":
    main()
