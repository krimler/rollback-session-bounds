"""Trace validator: detect session guarantee violations in operation logs.

Feed it a trace of operations from your system, and it checks whether
any session guarantees (MR, MW, RYW, WFR) were violated during rollback.
"""
