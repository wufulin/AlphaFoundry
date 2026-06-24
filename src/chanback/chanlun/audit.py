from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Sequence

import pandas as pd

AuditLevel = Literal["error", "warning"]


@dataclass(frozen=True)
class AuditFinding:
    level: AuditLevel
    category: str
    element_id: str
    message: str
    expected: str | None = None
    actual: str | None = None


@dataclass(frozen=True)
class AuditReport:
    findings: list[AuditFinding] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return sum(1 for item in self.findings if item.level == "error")

    @property
    def warnings(self) -> int:
        return sum(1 for item in self.findings if item.level == "warning")

    @property
    def passed(self) -> bool:
        return self.errors == 0


def _confirm_ts(obj) -> pd.Timestamp:
    if hasattr(obj, "confirm_ts"):
        return pd.Timestamp(obj.confirm_ts)
    if hasattr(obj, "end_confirm_ts"):
        return pd.Timestamp(obj.end_confirm_ts)
    if hasattr(obj, "ts"):
        return pd.Timestamp(obj.ts)
    raise TypeError(f"object {obj!r} exposes no confirm_ts")


def audit_fractals(fractals: Sequence, bars_1m: pd.DataFrame | None, derived_bar_close_ts: dict | None = None) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    bar_ts = set(pd.to_datetime(bars_1m["ts"], utc=True)) if bars_1m is not None else set()
    for i, f in enumerate(fractals):
        if not (_confirm_ts(f) > pd.Timestamp(f.pivot_ts)):
            findings.append(AuditFinding("error", "fractal", f"f{i}", "confirm_ts must be strictly after pivot_ts", "confirm_ts > pivot_ts", f"{_confirm_ts(f)} vs {f.pivot_ts}"))
        close = getattr(f, "bar_close_ts", None)
        if close is None and derived_bar_close_ts is not None:
            close = derived_bar_close_ts.get(getattr(f, "pivot_ts", None))
        if close is not None and _confirm_ts(f) < pd.Timestamp(close):
            findings.append(AuditFinding("error", "fractal", f"f{i}", "derived-bar fractal confirm_ts must be >= bar_close_ts", f">= {close}", str(_confirm_ts(f))))
        if bar_ts and _confirm_ts(f) not in bar_ts:
            findings.append(AuditFinding("warning", "fractal", f"f{i}", "confirm_ts does not match any 1m bar ts"))
    return findings


def audit_pens(pens: Sequence) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    for i, p in enumerate(pens):
        if _confirm_ts(p) != _confirm_ts(p.end):
            findings.append(AuditFinding("error", "pen", f"pen{i}", "pen.confirm_ts must equal end fractal confirm_ts"))
        if not (_confirm_ts(p) > _confirm_ts(p.start)):
            findings.append(AuditFinding("error", "pen", f"pen{i}", "pen end must confirm strictly after start"))
        expected = "up" if p.start.kind == "bottom" and p.end.kind == "top" else "down"
        if p.direction != expected:
            findings.append(AuditFinding("error", "pen", f"pen{i}", "pen direction inconsistent with endpoint fractals", expected, p.direction))
    return findings


def audit_centers(centers: Sequence, expected_zd: dict | None = None, expected_zg: dict | None = None) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    for i, c in enumerate(centers):
        key = id(c)
        if getattr(c, "pen_count", 0) < 3:
            findings.append(AuditFinding("error", "center", f"c{i}", "center must comprise >= 3 pens"))
        if expected_zd is not None and key in expected_zd and abs(c.zd - expected_zd[key]) > 1e-9:
            findings.append(AuditFinding("error", "center", f"c{i}", "center zd changed during extension (S1 violation)", str(expected_zd[key]), str(c.zd)))
        if expected_zg is not None and key in expected_zg and abs(c.zg - expected_zg[key]) > 1e-9:
            findings.append(AuditFinding("error", "center", f"c{i}", "center zg changed during extension (S1 violation)", str(expected_zg[key]), str(c.zg)))
    return findings


def audit_signals(signals: Sequence) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    for i, s in enumerate(signals):
        sid = f"sig{i}@{s.ts}"
        source = getattr(s, "source", "strategy")
        evidence = getattr(s, "evidence", None)
        if source == "strategy":
            if not evidence:
                findings.append(AuditFinding("error", "signal", sid, "strategy signal must carry non-empty evidence (unverifiable)"))
                continue
            max_ev = max(_confirm_ts(e) for e in evidence)
            if pd.Timestamp(s.ts) < max_ev:
                findings.append(AuditFinding("error", "signal", sid, "signal produced before its evidence confirmed (lookahead)", f"ts >= {max_ev}", f"ts = {s.ts}"))
    return findings


def audit_trades(trades: Sequence, signals: Sequence) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    sig_by_ts = {pd.Timestamp(s.ts): s for s in signals}
    for i, t in enumerate(trades):
        trigger_ts = getattr(t, "entry_signal_ts", None)
        trigger = sig_by_ts.get(pd.Timestamp(trigger_ts)) if trigger_ts is not None else None
        if trigger is None:
            findings.append(AuditFinding("error", "trade", f"trade{i}", "trade entry_signal_ts has no matching entry signal"))
        else:
            if not (pd.Timestamp(t.entry_ts) > pd.Timestamp(trigger.ts)):
                findings.append(AuditFinding("error", "trade", f"trade{i}", "trade entry_ts must be strictly after its trigger signal ts", f"entry_ts > {trigger.ts}", f"entry_ts = {t.entry_ts}"))
            if getattr(t, "entry_signal_kind", None) != trigger.kind:
                findings.append(AuditFinding("error", "trade", f"trade{i}", "trade entry_signal_kind does not match trigger signal kind", trigger.kind, getattr(t, "entry_signal_kind", None)))
        if hasattr(t, "exit_ts") and pd.Timestamp(t.exit_ts) < pd.Timestamp(t.entry_ts):
            findings.append(AuditFinding("error", "trade", f"trade{i}", "exit_ts before entry_ts"))
    return findings


def audit_resample_config(closed: str, label: str, timeframe_min: int) -> list[AuditFinding]:
    if closed != "left" or label != "left":
        return [AuditFinding("error", "multiframe", "resample", "resample must use closed=left,label=left to match confirm_ts protocol", "closed=left,label=left", f"closed={closed},label={label}")]
    return []


def audit_indicator_config(macd_adjust: bool) -> list[AuditFinding]:
    if macd_adjust is not False:
        return [AuditFinding("error", "indicator", "macd", "MACD must use ewm(adjust=False) to match the online-recursive protocol", "adjust=False", f"adjust={macd_adjust}")]
    return []


def run_full_audit(
    *,
    fractals=None,
    pens=None,
    centers=None,
    signals=None,
    trades=None,
    bars_1m=None,
    derived_bar_close_ts=None,
    resample_config=None,
    macd_adjust=None,
    center_expected_zd=None,
    center_expected_zg=None,
) -> AuditReport:
    findings: list[AuditFinding] = []
    if fractals is not None:
        findings += audit_fractals(fractals, bars_1m, derived_bar_close_ts)
    if pens is not None:
        findings += audit_pens(pens)
    if centers is not None:
        findings += audit_centers(centers, center_expected_zd, center_expected_zg)
    if signals is not None:
        findings += audit_signals(signals)
    if trades is not None and signals is not None:
        findings += audit_trades(trades, signals)
    if resample_config is not None:
        findings += audit_resample_config(*resample_config)
    if macd_adjust is not None:
        findings += audit_indicator_config(macd_adjust)
    return AuditReport(findings)


def assert_no_lookahead(**kwargs) -> AuditReport:
    report = run_full_audit(**kwargs)
    if not report.passed:
        msgs = "\n".join(f"[{f.level}] {f.category}/{f.element_id}: {f.message}" for f in report.findings if f.level == "error")
        raise AssertionError(f"lookahead audit failed with {report.errors} error(s):\n{msgs}")
    return report
