package rpaxos

import "fmt"

// StaleEpochError is returned when a client targets a stale incarnation.
type StaleEpochError struct {
	ClientIncarnation  Incarnation
	CurrentIncarnation Incarnation
}

func (e *StaleEpochError) Error() string {
	return fmt.Sprintf("StaleEpoch: client=%s, current=%s",
		e.ClientIncarnation, e.CurrentIncarnation)
}

// Checkpoint is a recorded application state.
type Checkpoint struct {
	ID          int
	State       map[string]interface{}
	CreatedAt   EpochLabel
	LogPosition int
}

// ReplicaStats tracks server-side metrics.
type ReplicaStats struct {
	TotalRequests      int
	Accepted           int
	RejectedStale      int
	RollbacksPerformed int
}

// Replica is an R-Paxos server replica.
type Replica struct {
	ID           int
	NReplicas    int
	KCheckpoints int

	State       map[string]interface{}
	Epoch       EpochLabel
	DecisionLog []map[string]interface{}
	Checkpoints map[int]*Checkpoint
	Stats       ReplicaStats
}

// NewReplica creates a new replica.
func NewReplica(id, nReplicas, kCheckpoints int) *Replica {
	return &Replica{
		ID:           id,
		NReplicas:    nReplicas,
		KCheckpoints: kCheckpoints,
		State:        make(map[string]interface{}),
		Epoch:        InitialEpoch(),
		Checkpoints:  make(map[int]*Checkpoint),
	}
}

// CurrentIncarnation returns the replica's current incarnation.
func (r *Replica) CurrentIncarnation() Incarnation {
	return r.Epoch.Incarnation
}

// Gate is the rejection gate. Returns true if the operation should proceed.
func (r *Replica) Gate(clientInc Incarnation) bool {
	r.Stats.TotalRequests++
	if !clientInc.Equal(r.CurrentIncarnation()) {
		r.Stats.RejectedStale++
		return false
	}
	r.Stats.Accepted++
	return true
}

// HandleRead processes a read request with epoch validation.
func (r *Replica) HandleRead(key string, clientInc Incarnation) Response {
	if !r.Gate(clientInc) {
		return Response{
			Result:      StaleEpoch,
			Incarnation: r.CurrentIncarnation(),
		}
	}
	return Response{
		Result:      Success,
		Value:       r.State[key],
		Incarnation: r.CurrentIncarnation(),
		MetaBits:    EncodingBits(r.KCheckpoints, max(1, r.Epoch.Incarnation.RC)),
	}
}

// HandleWrite processes a write request with epoch validation.
func (r *Replica) HandleWrite(key string, value interface{}, clientInc Incarnation) Response {
	if !r.Gate(clientInc) {
		return Response{
			Result:      StaleEpoch,
			Incarnation: r.CurrentIncarnation(),
		}
	}
	r.State[key] = value
	r.DecisionLog = append(r.DecisionLog, map[string]interface{}{
		"type":  "write",
		"key":   key,
		"value": value,
	})
	return Response{
		Result:      Success,
		Value:       "ack",
		Incarnation: r.CurrentIncarnation(),
		MetaBits:    EncodingBits(r.KCheckpoints, max(1, r.Epoch.Incarnation.RC)),
	}
}

// CreateCheckpoint snapshots the current state.
func (r *Replica) CreateCheckpoint(id int) *Checkpoint {
	stateCopy := make(map[string]interface{})
	for k, v := range r.State {
		stateCopy[k] = v
	}
	cp := &Checkpoint{
		ID:          id,
		State:       stateCopy,
		CreatedAt:   r.Epoch,
		LogPosition: len(r.DecisionLog),
	}
	r.Checkpoints[id] = cp

	// Evict oldest if over capacity
	for len(r.Checkpoints) > r.KCheckpoints {
		minID := -1
		for k := range r.Checkpoints {
			if minID == -1 || k < minID {
				minID = k
			}
		}
		delete(r.Checkpoints, minID)
	}
	return cp
}

// ExecuteRollback rolls back to the given checkpoint.
func (r *Replica) ExecuteRollback(targetID int) (Incarnation, error) {
	cp, ok := r.Checkpoints[targetID]
	if !ok {
		return Incarnation{}, fmt.Errorf("checkpoint %d not found", targetID)
	}

	r.State = make(map[string]interface{})
	for k, v := range cp.State {
		r.State[k] = v
	}
	r.Epoch = r.Epoch.AfterRollback(targetID)
	r.DecisionLog = append(r.DecisionLog, map[string]interface{}{
		"type":   "rollback",
		"target": targetID,
	})
	r.Stats.RollbacksPerformed++
	return r.CurrentIncarnation(), nil
}

func max(a, b int) int {
	if a > b {
		return a
	}
	return b
}
