# Railclock

An offline reference evaluator for payment-rail cutoffs and availability windows. Use it in tests where a fictional or explicitly supplied rail schedule must answer whether a submission falls inside a window and, if known, when the next window opens. It does not estimate payment arrival or interact with any bank.

## Quick start

Python 3.11+ and system IANA timezone data. No runtime package dependencies.

```sh
python -m railclock examples/fictional-rail.json
python -m unittest discover -s tests -v
```

The sample uses entirely fictional Indian banking rules: a Friday 15:30 IST exclusive cutoff, weekends closed, and a synthetic Monday holiday. At that cutoff (10:00 UTC on January 1, 2027), it is closed; the example's next opening is Tuesday January 5, at 03:30 UTC. This is not evidence of any actual bank schedule.

Install with `python -m pip install .` if desired; the installed command is `railclock examples/fictional-rail.json`.

## Use as a library

```python
import json
from railclock import Rail, parse_instant

with open("examples/fictional-rail.json") as f:
    spec = json.load(f)
result = Rail(spec["profile"]).evaluate(parse_instant(spec["instant"]))
assert result.status == "closed"
assert result.next_open_utc == "2027-01-05T03:30:00+00:00"
```

## Rule contract

A profile specifies an IANA timezone and a list of immutable-version rules. Each has an inclusive local-date effective interval and a narrower or equal inclusive calendar-coverage interval. All seven weekdays must be declared: 0 Monday through 6 Sunday; each lists sorted, disjoint, same-day HH:MM windows or an explicit empty list. Holidays override weekly windows. The caller asserts that all holidays in the entire declared coverage interval have been supplied. Effective versions cannot overlap; dates outside any version or declared coverage remain unknown. Version ID must be unique.

Input timestamps require seconds and a UTC offset; they are converted to the rail timezone before version selection. Window boundaries are converted to UTC; start inclusive, end exclusive. Local civil boundary times with no unique UTC instant (DST folds or gaps) cause the date to be unknown. For a transition crossed between two unique endpoints, the interval is continuous in UTC. No arbitrary choice of DST fold is made. For tests, `local_to_utc` explicitly rejects ambiguous and nonexistent naive local times.

The result contains current local date, selected version, status, reason, as-of UTC timestamp, and next opening UTC/version if known. An open result has no next-opening estimate. Closed results may have a null next opening: unknown rule/calendar or DST coverage stops the search (no skipping unknown intervals), or the bounded horizon expired. Current status unknown is not a closed state; use separate application handling. Up to 366 days can be searched (default 31). No inference beyond provided coverage.

JSON scenario contains profile, instant, lookahead_days. The runner outputs JSON, returns 0 for evaluated results (including unknown), and returns 2 for invalid inputs/unavailable timezone data. Applications must inspect status, not infer availability from exit code. For systems without installed IANA timezone data, use a supplied OS timezone database; the prototype does not bundle it.

## Limits

Technical preview: no real-world financial calendar data, cutoff assertions, service status, SLA, payment execution, settlement or arrival prediction. No multi-day windows, holiday half-days (define a separate effective-date version instead), per-currency routes, mutable versions, DST fold-specific schedules, or dynamic provider fallback. Timezone database revisions can change historical or future conversions; pin the OS database in integration tests. The caller owns rule accuracy and version provenance. Do not enter personal data, credentials or real transaction records. Apache-2.0.
