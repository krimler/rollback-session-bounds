# Rollback Session Bounds

Companion code for "Branch Identification: Tight Metadata Bounds for Session Guarantees Under Rollback".

## Problem

You run a replicated key-value store (think etcd, ZooKeeper, Consul). Sometimes an operator rolls back the cluster to a previous checkpoint, maybe because a bad config got pushed.

After rollback, your clients can hit these bugs silently:
- A client writes `x=10`, then reads `x` back and gets `5` (the old value). No error.
- A client's write disappears because it landed on a branch that got rolled back.
- Two writes get reordered because one was on the old branch.

These are violations of session guarantees (monotonic reads, read-your-writes, etc). The system doesn't raise any error. The client just sees wrong data.

## Solution

Tag every response with a pair: `(rollback_counter, checkpoint_target)`. This takes 1-2 bytes.

When a client sends a request, it includes the tag from its last response. If the server's current tag is different (because a rollback happened), it rejects with STALE_EPOCH. The client reads the new tag from the rejection, retries, and succeeds. One extra round trip.

This repo implements that protocol (R-Paxos) and runs experiments to show:
- The overhead is tiny (1-2 bytes per response regardless of cluster size)
- During a rollback, each client gets exactly 1 rejection then recovers
- Without consensus, you'd need n times more bytes (one tag per replica)

## Running

```bash
# run all tests (python, go, rust, node)
make test

# run experiments and generate plots
make experiments

# just python
cd python && pip install -e ".[dev,experiments]" && pytest
```

## Structure

```
python/
  rpaxos/        - the protocol library
  simulator/     - event-driven cluster simulation
  validator/     - checks operation logs for guarantee violations
  experiments/   - 5 experiments, outputs to plots/
  tests/         - 73 tests
go/rpaxos/       - Go implementation (13 tests)
rust/src/        - Rust implementation (19 tests)
node/            - Node.js implementation (17 tests)
examples/        - integration examples (FastAPI, gRPC, Express)
proto/           - protobuf wire format
docs/            - operations guide, real-systems comparison
```

## Usage

The core idea: server rejects if client tag != server tag.

Python:
```python
from rpaxos import Client, Replica

# server side
replica = Replica(id=0, n_replicas=5, k_checkpoints=16)
resp = replica.handle_read("config/db_host", client_incarnation)
# if client is on old branch: returns STALE_EPOCH + current tag
# if client is current: returns the value + current tag

# client side (handles retry automatically)
client = Client(client_id="web-api-1")
resp = client.execute_with_retry(lambda inc: replica.handle_read("key", inc))
```

Go:
```go
replica := rpaxos.NewReplica(0, 5, 16)
resp := replica.HandleRead("config/db_host", clientInc)
if resp.Result == rpaxos.StaleEpoch {
    // update clientInc from resp.Incarnation, retry
}
```

## Trace validator

You have operation logs from your system. Want to check if any session guarantees were broken?

```python
from validator.checker import SessionChecker

checker = SessionChecker()
checker.add_op(session="s1", op_type="write", key="x", value="10",
               incarnation=(1, 3), timestamp=100)
checker.add_op(session="s1", op_type="read", key="x", value="5",
               incarnation=(2, 1), timestamp=200)

violations = checker.check_all()
for v in violations:
    print(v)
# RYW violation: read is on a different branch than the prior write
```

## Experiments

Run with `make experiments` or individually:

1. **Metadata size**: How many bytes per response? R-Paxos vs version vectors.
2. **Rollback disruption**: How many requests fail when a rollback fires?
3. **Throughput curve**: At what rollback rate does performance degrade?
4. **Fingerprint tradeoff**: Can smaller probabilistic tags save bandwidth?
5. **Latency impact**: What is the p50/p99/p99.9 cost across LAN, cross-AZ, cross-region?

Results go into `python/plots/`.

## Integration examples

Working server examples that show exactly where the epoch tag goes on the wire:

- `examples/python_http_middleware.py` - FastAPI middleware using `X-Epoch` header
- `examples/fastapi_epoch_propagation.py` - FastAPI gateway that validates and propagates `X-Epoch` to downstream services
- `examples/go_grpc_interceptor.go` - gRPC server/client interceptors using metadata
- `examples/node_express_middleware.js` - Express middleware using `X-Epoch` header

Each example runs standalone. The HTTP convention:
```
Request header:   X-Epoch: 3.7
Response header:  X-Epoch: 3.7
On stale epoch:   HTTP 409 + X-Epoch with current value
```

The protobuf definition is in `proto/epoch.proto`.

## Wire format

Two options depending on your transport:

**HTTP header** (simplest): `X-Epoch: <rc>.<tid>`. Two integers separated by a dot. Parse from every response. On 409, update your cached value and retry.

**Protobuf field**: Add `uint32 epoch_rc` and `uint32 epoch_tid` to your response message. See `proto/epoch.proto`.

Total on-wire cost: 2-4 bytes depending on your k and R values.

## Operations

See `docs/operations.md` for:
- How to pick k (number of checkpoints)
- How to pick R (rollback budget)
- Deployment checklist
- What to monitor

Short version: k=16, R=256, 2 bytes per response, one extra RTT per client per rollback.

## How this maps to etcd, ZooKeeper, CockroachDB

See `docs/real-systems.md`.

Every system handles leader election. None of them handle rollback to a prior state. That is the gap this fills.

## License

MIT
