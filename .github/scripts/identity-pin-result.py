#!/usr/bin/env python3
"""Identify only a complete, otherwise successful live-manifest drift check."""

import hashlib
import re
import sys
from pathlib import Path

TEST = "gateway::profile::tests::live_version_chain_matches_the_pin"
TARGETS = {"Windows/x64", "Windows/arm64", "MacOs/x64", "MacOs/arm64", "Linux/x64"}
VERSION = re.compile(r"(\w+/\w+): host (\d+(?:\.\d+)+) native (\d+) web \d+")
DRIFT = re.compile(r"(\w+/\w+): host/native pin changed; review runtime versions")
PANIC = re.compile(
    rf"thread '{re.escape(TEST)}'(?: \(\d+\))? panicked at "
    r"crates/fastcord-discord/src/gateway/profile\.rs:\d+:\d+:"
)


def classify(status, log):
    """Return a version fingerprint, None for a pass, or raise on other failures."""
    lines = re.sub(r"\x1b\[[0-9;]*m", "", log).splitlines()
    if lines.count("running 1 test") != 1:
        raise ValueError("the expected live test did not run exactly once")
    results = [line for line in lines if line.startswith("test result: ")]
    if (
        status == 0
        and lines.count(f"test {TEST} ... ok") == 1
        and len(results) == 1
        and results[0].startswith("test result: ok. 1 passed; 0 failed;")
    ):
        return None

    starts = [i for i, line in enumerate(lines) if " panicked at " in line]
    if (
        status != 101
        or lines.count(f"test {TEST} ... FAILED") != 1
        or len(results) != 1
        or not results[0].startswith("test result: FAILED. 0 passed; 1 failed;")
        or len(starts) != 1
        or not PANIC.fullmatch(lines[starts[0]])
    ):
        raise ValueError("live check failed for a reason other than version drift")

    versions = {}
    mismatches = set()
    for line in lines[starts[0] + 1 :]:
        if not line or line.startswith("note: run with "):
            break
        match = DRIFT.fullmatch(line)
        if not match or match[1] not in TARGETS or match[1] in mismatches:
            raise ValueError("unexpected failure in the version assertion")
        mismatches.add(match[1])

    # The asynchronous Rust tasks can print targets in any order.
    for line in lines:
        match = VERSION.fullmatch(line)
        if match:
            if match[1] in versions:
                raise ValueError("duplicate manifest target")
            versions[match[1]] = (match[2], match[3])
    if not mismatches or versions.keys() != TARGETS:
        raise ValueError("drift is not backed by a complete target matrix")

    # The web build is informational and is not part of the host/native pin.
    canonical = "\n".join(
        f"{target} {versions[target][0]} {versions[target][1]}"
        for target in sorted(mismatches)
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def main():
    status, path = sys.argv[1:]
    try:
        fingerprint = classify(int(status), Path(path).read_text())
    except ValueError as exc:
        print(f"Identity pin: {exc}; see the raw check output.", file=sys.stderr)
        return 1
    if fingerprint:
        print(f"drift={fingerprint}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
