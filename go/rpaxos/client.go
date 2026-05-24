package rpaxos

import "fmt"

// OpResult represents the outcome of a client operation.
type OpResult int

const (
	Success   OpResult = iota
	StaleEpoch
	Timeout
)

// Response is what the server returns to the client.
type Response struct {
	Result      OpResult
	Value       interface{}
	Incarnation Incarnation
	MetaBits    int
}

// SessionStats tracks metrics for empirical analysis.
type SessionStats struct {
	TotalOps           int
	SuccessfulOps      int
	StaleEpochRejects  int
	Retries            int
	RollbacksWitnessed int
}

// RejectionRate returns the fraction of operations that got STALEEPOCH.
func (s *SessionStats) RejectionRate() float64 {
	if s.TotalOps == 0 {
		return 0
	}
	return float64(s.StaleEpochRejects) / float64(s.TotalOps)
}

// EffectiveThroughput returns the fraction of successful operations.
func (s *SessionStats) EffectiveThroughput() float64 {
	if s.TotalOps == 0 {
		return 0
	}
	return float64(s.SuccessfulOps) / float64(s.TotalOps)
}

// Client implements the R-Paxos client-side protocol.
type Client struct {
	ID               string
	MaxRetries       int
	CachedIncarnation Incarnation
	Stats            SessionStats
}

// NewClient creates a new R-Paxos client.
func NewClient(id string, maxRetries int) *Client {
	return &Client{
		ID:               id,
		MaxRetries:       maxRetries,
		CachedIncarnation: Initial(),
	}
}

// HandleResponse processes a server response, updating cached incarnation.
func (c *Client) HandleResponse(resp Response) OpResult {
	c.Stats.TotalOps++

	switch resp.Result {
	case Success:
		c.Stats.SuccessfulOps++
		if !resp.Incarnation.Equal(Incarnation{}) {
			c.maybeUpdateIncarnation(resp.Incarnation)
		}
	case StaleEpoch:
		c.Stats.StaleEpochRejects++
		if !resp.Incarnation.Equal(Incarnation{}) {
			c.maybeUpdateIncarnation(resp.Incarnation)
		}
	}

	return resp.Result
}

func (c *Client) maybeUpdateIncarnation(newInc Incarnation) {
	if !newInc.Equal(c.CachedIncarnation) {
		c.CachedIncarnation = newInc
		c.Stats.RollbacksWitnessed++
	}
}

// ExecuteWithRetry executes an operation with automatic STALEEPOCH retry.
func (c *Client) ExecuteWithRetry(op func(Incarnation) Response) Response {
	var resp Response
	for attempt := 0; attempt <= c.MaxRetries; attempt++ {
		resp = op(c.CachedIncarnation)
		result := c.HandleResponse(resp)

		switch result {
		case Success:
			return resp
		case StaleEpoch:
			if attempt < c.MaxRetries {
				c.Stats.Retries++
			}
			continue
		default:
			return resp
		}
	}
	return resp
}

func (c *Client) String() string {
	return fmt.Sprintf("Client{id=%s, incarnation=%s, stats=%+v}",
		c.ID, c.CachedIncarnation, c.Stats)
}
