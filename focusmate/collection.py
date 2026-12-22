# -*- coding: utf-8 -*-
"""Privacy-preserving labeled data collection for real ultrasonic/IMU sessions.

The recorder writes append-only JSONL. Real human annotations are local research
data, not demo content; the repository ignores the default `annotations/` folder.
"""
from __future__ import annotations

import argparse
import json
import math
import select
import sys
import termios
import time
import tty
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .serial_gateway import SerialGateway


def parse_schedule(text: str) -> List[Tuple[float, str]]:
    """Parse `0=away,20=present` into sorted label transitions."""
    result: List[Tuple[float, str]] = []
    for part in str(text or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise ValueError("schedule entries must look like 20=present")
        left, label = part.split("=", 1)
        ts = float(left.strip())
        label = label.strip()
        if ts < 0 or not label:
            raise ValueError("schedule timestamps must be >= 0 and labels non-empty")
        result.append((ts, label))
    result.sort()
    return result


def label_at(schedule: List[Tuple[float, str]], elapsed: float, default: str = "unlabeled") -> str:
    label = default
    for ts, candidate in schedule:
        if elapsed >= ts:
            label = candidate
        else:
            break
    return label


def parse_label_list(text: str) -> List[str]:
    labels = [part.strip() for part in str(text or "").split(",") if part.strip()]
    if not labels:
        raise ValueError("at least one label is required")
    if len(labels) > 9:
        raise ValueError("interactive collection supports at most 9 numeric-key labels")
    return labels


def is_momentary_event_label(label: str) -> bool:
    """Event-suffix labels annotate a point in time rather than a state interval."""
    return str(label or "").strip().lower().replace("-", "_").replace(" ", "_").endswith("_event")


class TerminalKeyReader:
    """Minimal nonblocking single-key reader for macOS/Linux terminals."""

    def __init__(self, enabled: bool):
        self.enabled = enabled and sys.stdin.isatty()
        self._old_settings = None

    def __enter__(self) -> "TerminalKeyReader":
        if self.enabled:
            self._old_settings = termios.tcgetattr(sys.stdin.fileno())
            tty.setcbreak(sys.stdin.fileno())
        return self

    def __exit__(self, *_exc: Any) -> None:
        if self.enabled and self._old_settings is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._old_settings)

    def keys(self) -> List[str]:
        if not self.enabled:
            return []
        result = []
        while select.select([sys.stdin], [], [], 0)[0]:
            ch = sys.stdin.read(1)
            if ch:
                result.append(ch)
            else:
                break
        return result


def write_jsonl(fh: Any, row: Dict[str, Any]) -> None:
    fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    fh.flush()


def summarize_rows(rows: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    rows = list(rows)
    samples = [row for row in rows if row.get("type") == "sample"]
    distances = []
    labels: Dict[str, int] = {}
    for row in samples:
        labels[str(row.get("label") or "unlabeled")] = labels.get(str(row.get("label") or "unlabeled"), 0) + 1
        distance = ((row.get("sample") or {}).get("distance"))
        if isinstance(distance, (int, float)) and math.isfinite(distance):
            distances.append(float(distance))
    return {
        "samples": len(samples),
        "label_counts": labels,
        "valid_distance_ratio": round(len(distances) / max(1, len(samples)), 4),
        "distance_min_cm": round(min(distances), 3) if distances else None,
        "distance_max_cm": round(max(distances), 3) if distances else None,
    }


def collect(args: argparse.Namespace) -> int:
    output = Path(args.output).expanduser()
    if output.exists() and not args.overwrite:
        raise FileExistsError("output exists; choose a new file or pass --overwrite: %s" % output)
    output.parent.mkdir(parents=True, exist_ok=True)

    schedule = parse_schedule(args.schedule) if args.schedule else []
    labels = parse_label_list(args.labels) if args.interactive else []
    current_label = labels[0] if labels else "unlabeled"
    rate_hz = max(0.5, min(8.0, float(args.rate_hz)))
    period = 1.0 / rate_hz

    serial = SerialGateway(port=args.port, baud=int(args.baud))
    opened = serial.open()
    started_wall = time.time()
    started = time.monotonic()
    sample_count = 0
    stop_requested = False

    with output.open("w", encoding="utf-8") as fh, TerminalKeyReader(args.interactive) as keys:
        write_jsonl(fh, {
            "type": "metadata",
            "schema_version": 1,
            "created_at": started_wall,
            "profile": args.profile,
            "operator": args.operator,
            "mount": args.mount,
            "notes": args.notes,
            "rate_hz": rate_hz,
            "port": opened,
            "privacy_boundary": "Ultrasonic range and board-attitude only; no image, audio, identity, or skeleton data.",
        })
        if schedule:
            write_jsonl(fh, {"type": "label_event", "ts": started_wall, "elapsed_seconds": 0.0, "label": label_at(schedule, 0.0), "source": "schedule"})
            current_label = label_at(schedule, 0.0)
        print("recording to %s on %s at %.2f Hz" % (output, opened, rate_hz))
        if args.interactive:
            print("interactive labels: " + ", ".join("%d=%s" % (idx + 1, label) for idx, label in enumerate(labels)) + "; q=quit")
        last_label = current_label
        while not stop_requested:
            loop_started = time.monotonic()
            elapsed = loop_started - started
            if elapsed >= float(args.duration):
                break
            for key in keys.keys():
                if key == "q":
                    stop_requested = True
                elif key.isdigit() and labels:
                    index = int(key) - 1
                    if 0 <= index < len(labels):
                        selected_label = labels[index]
                        write_jsonl(fh, {"type": "label_event", "ts": time.time(), "elapsed_seconds": round(elapsed, 3), "label": selected_label, "source": "operator_key"})
                        if is_momentary_event_label(selected_label):
                            print("\nevent marker -> %s at %.1fs (state label remains %s)" % (selected_label, elapsed, current_label))
                        else:
                            current_label = selected_label
                            print("\nlabel -> %s at %.1fs" % (current_label, elapsed))
            if schedule:
                scheduled = label_at(schedule, elapsed, current_label)
                if scheduled != last_label:
                    current_label = scheduled
                    write_jsonl(fh, {"type": "label_event", "ts": time.time(), "elapsed_seconds": round(elapsed, 3), "label": current_label, "source": "schedule"})
                    print("\nlabel -> %s at %.1fs" % (current_label, elapsed))
                last_label = scheduled
            try:
                sample = serial.sample(include_motion=True)
            except Exception as exc:
                write_jsonl(fh, {"type": "collection_error", "ts": time.time(), "elapsed_seconds": round(elapsed, 3), "error": str(exc)})
                raise
            sample_count += 1
            write_jsonl(fh, {
                "type": "sample",
                "ts": sample.get("sample_ts", time.time()),
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "label": current_label,
                "sample": sample,
            })
            if sample_count % max(1, int(rate_hz * 10)) == 0:
                print("  %.0fs elapsed · %d samples · label=%s" % (elapsed, sample_count, current_label))
            sleep_for = period - (time.monotonic() - loop_started)
            if sleep_for > 0:
                time.sleep(sleep_for)

        ended_wall = time.time()
        # Read the file we just wrote only in memory-light summary form by using
        # the counters already available plus a final scan. The scan is acceptable
        # because annotation sessions are minutes, not continuous production logs.
        fh.flush()
    serial.close()

    # Final scan after close keeps summarize_rows simple and independently checks JSONL integrity.
    rows = []
    with output.open("r", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    summary = summarize_rows(rows)
    summary.update({
        "type": "summary",
        "ended_at": ended_wall,
        "duration_seconds": round(time.monotonic() - started, 3),
        "stop_requested": stop_requested,
    })
    with output.open("a", encoding="utf-8") as fh:
        write_jsonl(fh, summary)
    print("done: %d samples · valid distance %.1f%% · %s" % (summary["samples"], 100.0 * summary["valid_distance_ratio"], output))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Record labeled FocusMate ultrasonic/IMU sessions as JSONL")
    parser.add_argument("--profile", required=True, choices=["desk_copilot", "nightguard_backrest", "roompulse_doorway"])
    parser.add_argument("--output", default="annotations/session.jsonl")
    parser.add_argument("--duration", type=float, default=120.0)
    parser.add_argument("--rate-hz", type=float, default=2.0)
    parser.add_argument("--port", default="auto")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--schedule", default="", help="timed labels such as 0=away,20=present,60=too_close")
    parser.add_argument("--interactive", action="store_true", help="use numeric keys for labels while recording")
    parser.add_argument("--labels", default="away,present,too_close", help="comma-separated labels for --interactive")
    parser.add_argument("--operator", default="")
    parser.add_argument("--mount", default="")
    parser.add_argument("--notes", default="")
    parser.add_argument("--overwrite", action="store_true")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return collect(args)


if __name__ == "__main__":
    raise SystemExit(main())
