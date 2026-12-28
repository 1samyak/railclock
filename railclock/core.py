"""Versioned, coverage-aware payment window evaluator. No network or ETA claims."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import re
from zoneinfo import ZoneInfo

UTC = timezone.utc


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("date must be YYYY-MM-DD")
    return date.fromisoformat(value)


def _clock(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}", value):
        raise ValueError("window bounds must be HH:MM")
    return time.fromisoformat(value)


def parse_instant(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", value):
        raise ValueError("instant must be ISO timestamp with seconds and UTC offset")
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


class UnresolvedLocalTime(ValueError):
    """No unique UTC interpretation for this civil time."""


def local_to_utc(naive, zone):
    """Resolve one civil datetime only if the zone maps it to exactly one instant."""
    if not isinstance(naive, datetime) or naive.tzinfo is not None:
        raise ValueError("naive datetime required")
    if not isinstance(zone, ZoneInfo):
        raise ValueError("ZoneInfo required")
    candidates = set()
    for fold in (0, 1):
        instant = naive.replace(tzinfo=zone, fold=fold).astimezone(UTC)
        if instant.astimezone(zone).replace(tzinfo=None) == naive:
            candidates.add(instant)
    if len(candidates) != 1:
        raise UnresolvedLocalTime("ambiguous or nonexistent local time")
    return candidates.pop()


def _fields(value, fields):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ValueError("unexpected or missing fields")


@dataclass(frozen=True)
class Rule:
    version: str
    effective_from: date
    effective_until: date
    coverage_from: date
    coverage_until: date
    weekdays: tuple
    holidays: frozenset

    @classmethod
    def parse(cls, spec):
        _fields(spec, ("version", "effective_from", "effective_until", "coverage_from", "coverage_until", "weekdays", "holidays"))
        version = spec["version"]
        if not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", version):
            raise ValueError("invalid rule version")
        ef, eu, cf, cu = (_date(spec[key]) for key in ("effective_from", "effective_until", "coverage_from", "coverage_until"))
        if not ef <= cf <= cu <= eu:
            raise ValueError("calendar coverage must lie within effective interval")
        weekdays = spec["weekdays"]
        if not isinstance(weekdays, dict) or set(weekdays) != {str(i) for i in range(7)}:
            raise ValueError("weekdays must explicitly define all seven days (0 Monday)")
        windows = []
        for day in range(7):
            intervals = weekdays[str(day)]
            if not isinstance(intervals, list) or len(intervals) > 24:
                raise ValueError("invalid windows")
            parsed = []
            for interval in intervals:
                if not isinstance(interval, list) or len(interval) != 2:
                    raise ValueError("window must have two bounds")
                start, end = map(_clock, interval)
                if start >= end or (parsed and start < parsed[-1][1]):
                    raise ValueError("windows must be sorted non-overlapping, same-day and nonempty")
                parsed.append((start, end))
            windows.append(tuple(parsed))
        hol = spec["holidays"]
        if not isinstance(hol, list) or len(hol) > 10000:
            raise ValueError("invalid holidays")
        days = [_date(h) for h in hol]
        if any(not cf <= h <= cu for h in days) or len(days) != len(set(days)):
            raise ValueError("holiday outside calendar coverage or duplicated")
        return cls(version, ef, eu, cf, cu, tuple(windows), frozenset(days))


@dataclass(frozen=True)
class Availability:
    status: str
    as_of: str
    local_date: str
    version: str | None
    next_open_utc: str | None
    next_open_version: str | None
    reason: str


class Rail:
    """Evaluate fictional or user-supplied local windows (start inclusive, end exclusive)."""
    def __init__(self, profile):
        _fields(profile, ("timezone", "rules"))
        if not isinstance(profile["timezone"], str) or not profile["timezone"]:
            raise ValueError("timezone required")
        self.zone = ZoneInfo(profile["timezone"])
        rules = profile["rules"]
        if not isinstance(rules, list) or not rules or len(rules) > 200:
            raise ValueError("rules must contain 1–200 versions")
        self.rules = tuple(sorted((Rule.parse(r) for r in rules), key=lambda x: x.effective_from))
        if len({r.version for r in self.rules}) != len(self.rules):
            raise ValueError("duplicate version")
        for a, b in zip(self.rules, self.rules[1:]):
            if a.effective_until >= b.effective_from:
                raise ValueError("overlapping effective dates")

    def _windows(self, day):
        for r in self.rules:
            if r.effective_from <= day <= r.effective_until:
                if not r.coverage_from <= day <= r.coverage_until:
                    return r, None, "calendar_uncovered"
                if day in r.holidays:
                    return r, (), "holiday"
                try:
                    windows = tuple((local_to_utc(datetime.combine(day, start), self.zone),
                                     local_to_utc(datetime.combine(day, end), self.zone))
                                    for start, end in r.weekdays[day.weekday()])
                except UnresolvedLocalTime:
                    return r, None, "unresolved_local_boundary"
                if any(a >= b for a, b in windows) or any(a[1] > b[0] for a, b in zip(windows, windows[1:])):
                    return r, None, "invalid_utc_windows"
                return r, windows, "outside_window"
        return None, None, "rule_uncovered"

    def evaluate(self, instant, *, lookahead_days=31):
        if not isinstance(instant, datetime) or instant.tzinfo is None or instant.utcoffset() is None:
            raise ValueError("aware instant required")
        if type(lookahead_days) is not int or not 0 <= lookahead_days <= 366:
            raise ValueError("lookahead_days must be 0–366")
        now = instant.astimezone(UTC)
        today = now.astimezone(self.zone).date()
        current, windows, why = self._windows(today)
        version = current.version if current else None
        def result(status, next_open=None, next_version=None, reason=why):
            return Availability(status, now.isoformat(), today.isoformat(), version,
                                next_open.isoformat() if next_open else None, next_version, reason)
        if windows is None:
            return result("unknown")
        if any(start <= now < end for start, end in windows):
            return result("open", reason="within_window")
        for day_offset in range(lookahead_days + 1):
            day = today + timedelta(days=day_offset)
            rule, day_windows, reason = self._windows(day)
            if day_windows is None:
                # Current closed state is certain, but cannot predict beyond a gap.
                return result("closed", reason="next_open_unknown:" + reason)
            for start, end in day_windows:
                if start > now:
                    return result("closed", start, rule.version)
        return result("closed", reason="next_open_unknown:lookahead_exhausted")
