// gRPC unary interceptor that gates requests on epoch freshness.
//
// Add this interceptor to your gRPC server. It checks the "x-epoch" metadata
// on every incoming request. If stale, it returns codes.Aborted with the
// current epoch in the response trailer. The client reads the trailer,
// updates its cached epoch, and retries.
//
// Server setup:
//   s := grpc.NewServer(grpc.UnaryInterceptor(EpochGateInterceptor(getEpoch)))
//
// Client setup:
//   conn, _ := grpc.Dial(addr, grpc.WithUnaryInterceptor(EpochRetryInterceptor()))

package examples

import (
	"context"
	"fmt"
	"strconv"
	"strings"
	"sync"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

type Epoch struct {
	RC  int
	TID int
}

func (e Epoch) String() string {
	return fmt.Sprintf("%d.%d", e.RC, e.TID)
}

func ParseEpoch(s string) (Epoch, error) {
	parts := strings.Split(s, ".")
	if len(parts) != 2 {
		return Epoch{}, fmt.Errorf("bad epoch format: %s", s)
	}
	rc, err := strconv.Atoi(parts[0])
	if err != nil {
		return Epoch{}, err
	}
	tid, err := strconv.Atoi(parts[1])
	if err != nil {
		return Epoch{}, err
	}
	return Epoch{RC: rc, TID: tid}, nil
}

// EpochGateInterceptor rejects requests with stale epochs.
// getEpoch returns the server's current epoch.
func EpochGateInterceptor(getEpoch func() Epoch) grpc.UnaryServerInterceptor {
	return func(
		ctx context.Context,
		req interface{},
		info *grpc.UnaryServerInfo,
		handler grpc.UnaryHandler,
	) (interface{}, error) {
		current := getEpoch()

		md, ok := metadata.FromIncomingContext(ctx)
		if ok {
			vals := md.Get("x-epoch")
			if len(vals) > 0 {
				clientEpoch, err := ParseEpoch(vals[0])
				if err == nil && clientEpoch != current {
					// Send current epoch in trailer so client can update
					trailer := metadata.Pairs("x-epoch", current.String())
					grpc.SetTrailer(ctx, trailer)
					return nil, status.Errorf(codes.Aborted, "STALE_EPOCH: server at %s", current.String())
				}
			}
		}

		// Attach current epoch to response trailer
		trailer := metadata.Pairs("x-epoch", current.String())
		grpc.SetTrailer(ctx, trailer)

		return handler(ctx, req)
	}
}

// EpochRetryInterceptor retries once on STALE_EPOCH, updating the cached epoch.
func EpochRetryInterceptor() grpc.UnaryClientInterceptor {
	var mu sync.Mutex
	cachedEpoch := "0.0"

	return func(
		ctx context.Context,
		method string,
		req, reply interface{},
		cc *grpc.ClientConn,
		invoker grpc.UnaryInvoker,
		opts ...grpc.CallOption,
	) error {
		for attempt := 0; attempt < 2; attempt++ {
			mu.Lock()
			epoch := cachedEpoch
			mu.Unlock()

			ctx = metadata.AppendToOutgoingContext(ctx, "x-epoch", epoch)

			var trailer metadata.MD
			err := invoker(ctx, method, req, reply, cc, append(opts, grpc.Trailer(&trailer))...)

			// Update cached epoch from trailer
			if vals := trailer.Get("x-epoch"); len(vals) > 0 {
				mu.Lock()
				cachedEpoch = vals[0]
				mu.Unlock()
			}

			if err == nil {
				return nil
			}

			// Only retry on STALE_EPOCH (Aborted)
			if status.Code(err) != codes.Aborted {
				return err
			}
		}
		return fmt.Errorf("STALE_EPOCH: retry exhausted")
	}
}
