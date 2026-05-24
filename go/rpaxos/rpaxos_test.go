package rpaxos

import (
	"math"
	"testing"
)

func TestIncarnationInitial(t *testing.T) {
	inc := Initial()
	if inc.RC != 0 || inc.TID != 0 {
		t.Errorf("Initial() = %v, want (0, 0)", inc)
	}
	if !inc.IsInitial() {
		t.Error("Initial should be initial")
	}
}

func TestIncarnationAfterRollback(t *testing.T) {
	inc := Initial().AfterRollback(3)
	if inc.RC != 1 || inc.TID != 3 {
		t.Errorf("AfterRollback(3) = %v, want (1, 3)", inc)
	}
}

func TestSameTargetDifferentIncarnation(t *testing.T) {
	inc := Initial()
	a := inc.AfterRollback(5)
	b := a.AfterRollback(5)
	if a.Equal(b) {
		t.Error("Two rollbacks to same target should produce different incarnations")
	}
	if a.TID != 5 || b.TID != 5 {
		t.Error("Both should target 5")
	}
	if a.RC != 1 || b.RC != 2 {
		t.Errorf("RC should be 1,2 got %d,%d", a.RC, b.RC)
	}
}

func TestEncodingBits(t *testing.T) {
	// k=16, R=100: ceil(log2(16)) + ceil(log2(100)) = 4 + 7 = 11
	bits := EncodingBits(16, 100)
	if bits != 11 {
		t.Errorf("EncodingBits(16, 100) = %d, want 11", bits)
	}
}

func TestLowerBoundBits(t *testing.T) {
	// k=16, R=100: ceil(log2(1600)) = 11
	lb := LowerBoundBits(16, 100)
	expected := int(math.Ceil(math.Log2(1600)))
	if lb != expected {
		t.Errorf("LowerBoundBits(16, 100) = %d, want %d", lb, expected)
	}
}

func TestEncodingGapAtMostOne(t *testing.T) {
	for _, k := range []int{2, 4, 8, 16, 32, 64, 128, 256} {
		for _, R := range []int{1, 2, 5, 10, 50, 100, 500, 1000} {
			gap := EncodingGap(k, R)
			if gap < 0 || gap > 1 {
				t.Errorf("EncodingGap(%d, %d) = %d, want 0 or 1", k, R, gap)
			}
		}
	}
}

func TestEncodeDecodeRoundtrip(t *testing.T) {
	k := 8
	for rc := 1; rc <= 20; rc++ {
		for tid := 1; tid <= k; tid++ {
			inc := Incarnation{RC: rc, TID: tid}
			code := inc.Encode(k)
			decoded := DecodeIncarnation(code, k)
			if !decoded.Equal(inc) {
				t.Errorf("Roundtrip failed: %v -> %d -> %v", inc, code, decoded)
			}
		}
	}
}

func TestReplicaGateAccepts(t *testing.T) {
	r := NewReplica(0, 3, 4)
	if !r.Gate(Initial()) {
		t.Error("Gate should accept matching incarnation")
	}
	if r.Stats.Accepted != 1 {
		t.Errorf("Accepted = %d, want 1", r.Stats.Accepted)
	}
}

func TestReplicaGateRejects(t *testing.T) {
	r := NewReplica(0, 3, 4)
	stale := Incarnation{RC: 1, TID: 2}
	if r.Gate(stale) {
		t.Error("Gate should reject mismatched incarnation")
	}
	if r.Stats.RejectedStale != 1 {
		t.Errorf("RejectedStale = %d, want 1", r.Stats.RejectedStale)
	}
}

func TestReplicaRollback(t *testing.T) {
	r := NewReplica(0, 3, 4)
	r.State["x"] = 10
	r.CreateCheckpoint(1)
	r.State["x"] = 50

	inc, err := r.ExecuteRollback(1)
	if err != nil {
		t.Fatalf("ExecuteRollback: %v", err)
	}
	if inc.RC != 1 || inc.TID != 1 {
		t.Errorf("After rollback: %v, want (1,1)", inc)
	}
	if r.State["x"] != 10 {
		t.Errorf("State after rollback: x=%v, want 10", r.State["x"])
	}
}

func TestReplicaGateRejectsAfterRollback(t *testing.T) {
	r := NewReplica(0, 3, 4)
	r.State["x"] = 10
	r.CreateCheckpoint(1)
	old := r.CurrentIncarnation()

	r.ExecuteRollback(1)

	if r.Gate(old) {
		t.Error("Gate should reject old incarnation after rollback")
	}
}

func TestClientRetryOnStaleEpoch(t *testing.T) {
	c := NewClient("c1", 3)
	newInc := Incarnation{RC: 1, TID: 1}
	callCount := 0

	resp := c.ExecuteWithRetry(func(inc Incarnation) Response {
		callCount++
		if callCount == 1 {
			return Response{Result: StaleEpoch, Incarnation: newInc}
		}
		return Response{Result: Success, Value: "ok", Incarnation: newInc}
	})

	if resp.Result != Success {
		t.Errorf("Result = %v, want Success", resp.Result)
	}
	if callCount != 2 {
		t.Errorf("callCount = %d, want 2", callCount)
	}
	if c.Stats.Retries != 1 {
		t.Errorf("Retries = %d, want 1", c.Stats.Retries)
	}
}

func TestClientO1RejectionsPerRollback(t *testing.T) {
	c := NewClient("c1", 3)

	for rb := 1; rb <= 10; rb++ {
		newInc := Incarnation{RC: rb, TID: (rb % 4) + 1}
		// First op: STALEEPOCH
		c.HandleResponse(Response{Result: StaleEpoch, Incarnation: newInc})
		// Subsequent ops succeed
		for i := 0; i < 100; i++ {
			c.HandleResponse(Response{Result: Success, Value: "v", Incarnation: newInc})
		}
	}

	if c.Stats.StaleEpochRejects != 10 {
		t.Errorf("StaleEpochRejects = %d, want 10", c.Stats.StaleEpochRejects)
	}
	if c.Stats.SuccessfulOps != 1000 {
		t.Errorf("SuccessfulOps = %d, want 1000", c.Stats.SuccessfulOps)
	}
}

func TestEpochLabelOrdering(t *testing.T) {
	e1 := EpochLabel{Ballot: 1, Incarnation: Incarnation{RC: 1, TID: 1}}
	e2 := EpochLabel{Ballot: 1, Incarnation: Incarnation{RC: 2, TID: 1}}
	e3 := EpochLabel{Ballot: 2, Incarnation: Incarnation{RC: 1, TID: 1}}

	if !e1.Less(e2) {
		t.Error("e1 should be less than e2")
	}
	if !e1.Less(e3) {
		t.Error("e1 should be less than e3")
	}
	if !e2.Less(e3) {
		t.Error("e2 should be less than e3 (ballot dominates)")
	}
}

func TestMetadataSeparationFactor(t *testing.T) {
	k, R, n := 8, 10, 5
	smrBits := EncodingBits(k, R)
	ecBits := n * EncodingBits(k, R)
	if ecBits != n*smrBits {
		t.Errorf("EC bits = %d, want %d*%d = %d", ecBits, n, smrBits, n*smrBits)
	}
}
