// Package rpaxos implements the R-Paxos rollback detection protocol.
package rpaxos

import (
	"fmt"
	"math"
	"math/bits"
)

// Incarnation identifies a branch after rollback: (rc, tid).
type Incarnation struct {
	RC  int // rollback counter (0 = initial epoch)
	TID int // target checkpoint index (0 = initial, no rollback)
}

// Initial returns the initial-epoch incarnation.
func Initial() Incarnation {
	return Incarnation{RC: 0, TID: 0}
}

// AfterRollback returns a new incarnation for rolling back to targetID.
func (inc Incarnation) AfterRollback(targetID int) Incarnation {
	return Incarnation{RC: inc.RC + 1, TID: targetID}
}

// IsInitial returns true if this is the initial epoch (no rollback has occurred).
func (inc Incarnation) IsInitial() bool {
	return inc.RC == 0
}

// Equal returns true if two incarnations are identical.
func (inc Incarnation) Equal(other Incarnation) bool {
	return inc.RC == other.RC && inc.TID == other.TID
}

// EncodingBits returns ceil(log2(k)) + ceil(log2(R)).
func EncodingBits(k, maxR int) int {
	if k < 1 || maxR < 1 {
		return 0
	}
	bitsK := ceilLog2(k)
	bitsR := ceilLog2(maxR)
	return bitsK + bitsR
}

// LowerBoundBits returns ceil(log2(kR)).
func LowerBoundBits(k, maxR int) int {
	universe := k * maxR
	if universe <= 1 {
		return 0
	}
	return ceilLog2(universe)
}

// EncodingGap returns the gap between encoding and lower bound (at most 1 bit).
func EncodingGap(k, maxR int) int {
	return EncodingBits(k, maxR) - LowerBoundBits(k, maxR)
}

// Encode encodes the incarnation as an integer. 0 = initial epoch.
func (inc Incarnation) Encode(k int) int {
	if inc.RC == 0 {
		return 0
	}
	return (inc.RC-1)*k + (inc.TID - 1) + 1
}

// DecodeIncarnation decodes an integer back to an incarnation.
func DecodeIncarnation(code, k int) Incarnation {
	if code == 0 {
		return Initial()
	}
	code--
	rc := code/k + 1
	tid := code%k + 1
	return Incarnation{RC: rc, TID: tid}
}

func (inc Incarnation) String() string {
	if inc.IsInitial() {
		return "(0, ⊥)"
	}
	return fmt.Sprintf("(%d, %d)", inc.RC, inc.TID)
}

// EpochLabel is the full R-Paxos epoch label (ballot, rc, tid).
// Only the incarnation (rc, tid) is client-visible.
type EpochLabel struct {
	Ballot      int
	Incarnation Incarnation
}

// InitialEpoch returns the initial epoch label.
func InitialEpoch() EpochLabel {
	return EpochLabel{Ballot: 0, Incarnation: Initial()}
}

// AfterRollback creates a new epoch label after rolling back to targetID.
func (e EpochLabel) AfterRollback(targetID int) EpochLabel {
	return EpochLabel{
		Ballot:      e.Ballot,
		Incarnation: e.Incarnation.AfterRollback(targetID),
	}
}

// WithNewBallot returns this epoch with a new ballot (leader change).
func (e EpochLabel) WithNewBallot(ballot int) EpochLabel {
	return EpochLabel{Ballot: ballot, Incarnation: e.Incarnation}
}

// Less returns true if e < other in lexicographic (ballot, rc) order.
func (e EpochLabel) Less(other EpochLabel) bool {
	if e.Ballot != other.Ballot {
		return e.Ballot < other.Ballot
	}
	return e.Incarnation.RC < other.Incarnation.RC
}

func ceilLog2(n int) int {
	if n <= 1 {
		return 0
	}
	return bits.Len(uint(n - 1))
}

// MetadataBitsFloat returns the exact floating-point value of log2(kR).
func MetadataBitsFloat(k, maxR int) float64 {
	return math.Log2(float64(k * maxR))
}
