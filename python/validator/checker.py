"""Session guarantee violation checker.

Given a trace of operations with incarnation tags, checks all four
session guarantees and reports violations.

USAGE:
    from validator.checker import SessionChecker

    checker = SessionChecker()
    checker.add_op(session="s1", op_type="read", key="x", value="10",
                   incarnation=(1, 3), timestamp=100)
    checker.add_op(session="s1", op_type="read", key="x", value="5",
                   incarnation=(2, 3), timestamp=200)
    violations = checker.check_all()
"""

from dataclasses import dataclass, field
from typing import List, Optional, Tuple
from enum import Enum


class Guarantee(Enum):
    MR = "Monotonic Reads"
    MW = "Monotonic Writes"
    RYW = "Read Your Writes"
    WFR = "Writes Follow Reads"


@dataclass
class Operation:
    """A single operation in the trace."""
    session_id: str
    op_type: str  # "read" or "write"
    key: str
    value: Optional[str]
    incarnation: Tuple[int, int]  # (rc, tid)
    timestamp: float
    sequence: int = 0  # order within session


@dataclass
class Violation:
    """A detected session guarantee violation."""
    guarantee: Guarantee
    session_id: str
    anchor_op: Operation
    violating_op: Operation
    description: str

    def __str__(self):
        return (
            f"[{self.guarantee.value}] session={self.session_id}: "
            f"{self.description}\n"
            f"  anchor: {self.anchor_op.op_type}({self.anchor_op.key})="
            f"{self.anchor_op.value} @ incarnation={self.anchor_op.incarnation}\n"
            f"  violation: {self.violating_op.op_type}({self.violating_op.key})="
            f"{self.violating_op.value} @ incarnation={self.violating_op.incarnation}"
        )


class SessionChecker:
    """Checks session guarantees across a trace of operations."""

    def __init__(self):
        self.operations: List[Operation] = []
        self._seq_counter = 0

    def add_op(
        self,
        session: str,
        op_type: str,
        key: str,
        value: Optional[str],
        incarnation: Tuple[int, int],
        timestamp: float,
    ):
        """Add an operation to the trace."""
        self._seq_counter += 1
        self.operations.append(Operation(
            session_id=session,
            op_type=op_type,
            key=key,
            value=value,
            incarnation=incarnation,
            timestamp=timestamp,
            sequence=self._seq_counter,
        ))

    def _sessions(self) -> dict:
        """Group operations by session, ordered by sequence."""
        sessions = {}
        for op in sorted(self.operations, key=lambda o: o.sequence):
            sessions.setdefault(op.session_id, []).append(op)
        return sessions

    def _same_or_later_incarnation(self, inc1, inc2) -> bool:
        """True if inc2 is same incarnation as inc1 (causal successor possible)."""
        return inc1 == inc2

    def check_monotonic_reads(self) -> List[Violation]:
        """MR: successive reads must not regress (can't observe earlier state)."""
        violations = []
        for session_id, ops in self._sessions().items():
            last_read_inc = None
            last_read_op = None
            for op in ops:
                if op.op_type == "read":
                    if last_read_inc is not None:
                        if op.incarnation != last_read_inc:
                            violations.append(Violation(
                                guarantee=Guarantee.MR,
                                session_id=session_id,
                                anchor_op=last_read_op,
                                violating_op=op,
                                description=(
                                    f"Read moved to different incarnation: "
                                    f"{last_read_inc} -> {op.incarnation}"
                                ),
                            ))
                    last_read_inc = op.incarnation
                    last_read_op = op
        return violations

    def check_read_your_writes(self) -> List[Violation]:
        """RYW: a read after a write to the same key must see the write."""
        violations = []
        for session_id, ops in self._sessions().items():
            last_write = {}  # key -> (value, incarnation, op)
            for op in ops:
                if op.op_type == "write":
                    last_write[op.key] = (op.value, op.incarnation, op)
                elif op.op_type == "read" and op.key in last_write:
                    w_val, w_inc, w_op = last_write[op.key]
                    if op.incarnation != w_inc:
                        violations.append(Violation(
                            guarantee=Guarantee.RYW,
                            session_id=session_id,
                            anchor_op=w_op,
                            violating_op=op,
                            description=(
                                f"Read of '{op.key}' is on different incarnation "
                                f"than prior write (write may be lost)"
                            ),
                        ))
        return violations

    def check_monotonic_writes(self) -> List[Violation]:
        """MW: successive writes must be on the same incarnation."""
        violations = []
        for session_id, ops in self._sessions().items():
            last_write_inc = None
            last_write_op = None
            for op in ops:
                if op.op_type == "write":
                    if last_write_inc is not None:
                        if op.incarnation != last_write_inc:
                            violations.append(Violation(
                                guarantee=Guarantee.MW,
                                session_id=session_id,
                                anchor_op=last_write_op,
                                violating_op=op,
                                description=(
                                    f"Write moved to different incarnation: "
                                    f"{last_write_inc} -> {op.incarnation} "
                                    f"(prior write may not be applied)"
                                ),
                            ))
                    last_write_inc = op.incarnation
                    last_write_op = op
        return violations

    def check_writes_follow_reads(self) -> List[Violation]:
        """WFR: a write after a read must be on the same incarnation as the read."""
        violations = []
        for session_id, ops in self._sessions().items():
            last_read_inc = None
            last_read_op = None
            for op in ops:
                if op.op_type == "read":
                    last_read_inc = op.incarnation
                    last_read_op = op
                elif op.op_type == "write" and last_read_inc is not None:
                    if op.incarnation != last_read_inc:
                        violations.append(Violation(
                            guarantee=Guarantee.WFR,
                            session_id=session_id,
                            anchor_op=last_read_op,
                            violating_op=op,
                            description=(
                                f"Write is on different incarnation than "
                                f"preceding read (write may lack context)"
                            ),
                        ))
        return violations

    def check_all(self) -> List[Violation]:
        """Run all four guarantee checks."""
        return (
            self.check_monotonic_reads()
            + self.check_read_your_writes()
            + self.check_monotonic_writes()
            + self.check_writes_follow_reads()
        )


def check_trace_file(filepath: str) -> List[Violation]:
    """Load a JSON trace file and check for violations.

    Expected format: list of objects with fields:
      session, op_type, key, value, incarnation [rc, tid], timestamp
    """
    import json
    with open(filepath) as f:
        trace = json.load(f)

    checker = SessionChecker()
    for entry in trace:
        checker.add_op(
            session=entry["session"],
            op_type=entry["op_type"],
            key=entry["key"],
            value=entry.get("value"),
            incarnation=tuple(entry["incarnation"]),
            timestamp=entry["timestamp"],
        )

    return checker.check_all()
