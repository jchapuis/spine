#!/usr/bin/env python3
"""kev_modal.py::validate without Modal: count the records of a split that Kev's training context cannot hold.

    HF_HUB_OFFLINE=1 ../../tools/kev/.venv/bin/python validate_local.py synthetic/split-v5

Same check as kev_modal.check_partitions (kev.model.fits under training_context(MAX_STATE_TOKENS)), with the base
model's tokenizer from the local Hugging Face cache. Writes <split>/validate.json.
"""
import json
import sys
from pathlib import Path

from kev.api import render
from kev.data import load_records, materialize
from kev.model import fits, load_tokenizer, training_context

MAX_STATE_TOKENS = 1536          # keep equal to kev_modal.MAX_STATE_TOKENS
BASE = "Qwen/Qwen3.5-4B-Base"


def tokenizer():
    """The base tokenizer; offline, from the cache's snapshot (the cache holds no refs/main, so the Hub id alone fails)."""
    try:
        return load_tokenizer(BASE)
    except OSError:
        cache = Path.home() / ".cache/huggingface/hub" / f"models--{BASE.replace('/', '--')}" / "snapshots"
        snapshots = sorted(d for d in cache.iterdir() if (d / "tokenizer.json").exists())
        if not snapshots:
            raise
        return load_tokenizer(str(snapshots[-1]))


def main(directory):
    tok = tokenizer()
    context = training_context(MAX_STATE_TOKENS)
    report = {"context": context}
    for part in ("train", "calibration", "development"):
        path = Path(directory) / f"{part}.jsonl"
        records = load_records(path)
        over = [r for r in records if not fits(materialize(r), tok, **context)]
        state_tokens = sorted(len(tok(render(r["state"]), add_special_tokens=False).input_ids) for r in records)
        over_questions = {}
        for r in over:
            for q in r["questions"]:
                over_questions[q] = over_questions.get(q, 0) + 1
        report[part] = {"records": len(records), "over_limit": len(over),
                        "over_limit_questions": dict(sorted(over_questions.items())),
                        "state_tokens": {"median": state_tokens[len(state_tokens) // 2],
                                         "p95": state_tokens[int(len(state_tokens) * 0.95)], "max": state_tokens[-1]}}
        print(part, json.dumps(report[part]), flush=True)
    (Path(directory) / "validate.json").write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
