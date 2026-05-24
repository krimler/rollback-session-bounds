"""Tests for client-side epoch caching and retry logic."""

import pytest
from rpaxos.epoch import Incarnation
from rpaxos.client import Client, OpResult, Response, SessionState


class TestSessionState:
    def test_initial_state(self):
        s = SessionState(session_id="test")
        assert s.cached_incarnation == Incarnation.initial()
        assert s.stats.total_ops == 0

    def test_update_incarnation_detects_change(self):
        s = SessionState(session_id="test")
        new_inc = Incarnation(rc=1, tid=3)
        changed = s.update_incarnation(new_inc)
        assert changed is True
        assert s.cached_incarnation == new_inc
        assert s.stats.rollbacks_witnessed == 1

    def test_update_incarnation_no_change(self):
        s = SessionState(session_id="test")
        changed = s.update_incarnation(Incarnation.initial())
        assert changed is False
        assert s.stats.rollbacks_witnessed == 0


class TestClient:
    def test_prepare_request_includes_incarnation(self):
        c = Client(client_id="c1")
        req = c.prepare_request()
        assert req["incarnation"] == Incarnation.initial()

    def test_handle_success_response(self):
        c = Client(client_id="c1")
        inc = Incarnation.initial()
        resp = Response(result=OpResult.SUCCESS, value="hello", incarnation=inc)
        result = c.handle_response(resp)
        assert result == OpResult.SUCCESS
        assert c.session.stats.successful_ops == 1

    def test_handle_stale_epoch_updates_incarnation(self):
        c = Client(client_id="c1")
        new_inc = Incarnation(rc=1, tid=2)
        resp = Response(result=OpResult.STALE_EPOCH, incarnation=new_inc)
        result = c.handle_response(resp)
        assert result == OpResult.STALE_EPOCH
        assert c.incarnation == new_inc
        assert c.session.stats.stale_epoch_rejections == 1

    def test_execute_with_retry_succeeds_after_stale(self):
        c = Client(client_id="c1")
        new_inc = Incarnation(rc=1, tid=1)

        call_count = [0]

        def operation(inc):
            call_count[0] += 1
            if call_count[0] == 1:
                return Response(result=OpResult.STALE_EPOCH, incarnation=new_inc)
            return Response(result=OpResult.SUCCESS, value="ok", incarnation=new_inc)

        resp = c.execute_with_retry(operation)
        assert resp.result == OpResult.SUCCESS
        assert call_count[0] == 2
        assert c.session.stats.retries == 1

    def test_execute_with_retry_exhausts_retries(self):
        c = Client(client_id="c1", max_retries=2)
        new_inc = Incarnation(rc=1, tid=1)

        def always_stale(inc):
            return Response(result=OpResult.STALE_EPOCH, incarnation=new_inc)

        resp = c.execute_with_retry(always_stale)
        assert resp.result == OpResult.STALE_EPOCH
        # 1 initial attempt + 2 retries = 3 total calls, but only retries after first STALE
        assert c.session.stats.retries == 2

    def test_o1_rejections_per_rollback(self):
        """Verify Remark 4.6: well-behaved client gets O(1) rejections per rollback."""
        c = Client(client_id="c1")

        for rollback_num in range(1, 11):
            new_inc = Incarnation(rc=rollback_num, tid=(rollback_num % 4) + 1)

            # First op after rollback: STALEEPOCH
            resp = Response(result=OpResult.STALE_EPOCH, incarnation=new_inc)
            c.handle_response(resp)

            # Subsequent ops succeed (client has refreshed)
            for _ in range(100):
                resp = Response(result=OpResult.SUCCESS, value="v", incarnation=new_inc)
                c.handle_response(resp)

        # 10 rollbacks, each causing exactly 1 rejection
        assert c.session.stats.stale_epoch_rejections == 10
        assert c.session.stats.successful_ops == 1000


class TestSessionStats:
    def test_rejection_rate(self):
        c = Client(client_id="c1")
        inc = Incarnation(rc=1, tid=1)

        # 1 rejection + 9 successes
        c.handle_response(Response(result=OpResult.STALE_EPOCH, incarnation=inc))
        for _ in range(9):
            c.handle_response(Response(result=OpResult.SUCCESS, value="v", incarnation=inc))

        assert c.session.stats.rejection_rate == pytest.approx(0.1)
        assert c.session.stats.effective_throughput == pytest.approx(0.9)
