package main

import (
	"context"
	"errors"
	"fmt"
	"log"
	"maps"
	"net"
	"os"
	"strings"
	"time"

	"go.etcd.io/etcd/api/v3/v3rpc/rpctypes"
	clientv3 "go.etcd.io/etcd/client/v3"
)

const workerPrefix = "/mcl/dispatch/workers/"

type registry struct {
	workers  map[string]string
	revision int64
}

func main() {
	if len(os.Args) != 3 {
		log.Fatal("run verify.sh to start a disposable etcd instance")
	}
	host, _, err := net.SplitHostPort(os.Args[1])
	if err != nil || host != "127.0.0.1" {
		log.Fatal("the lab requires a disposable 127.0.0.1 endpoint")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
	defer cancel()
	if err := run(ctx, os.Args[1], os.Args[2]); err != nil {
		log.Fatal(err)
	}
}

func run(ctx context.Context, endpoint, expectedMember string) error {
	settings := clientv3.Config{Endpoints: []string{endpoint}, DialTimeout: 3 * time.Second}
	publisher, err := clientv3.New(settings)
	if err != nil {
		return err
	}
	defer publisher.Close()

	membership, err := publisher.MemberList(ctx)
	if err != nil {
		return fmt.Errorf("read lab membership: %w", err)
	}
	if len(membership.Members) != 1 || membership.Members[0].Name != expectedMember {
		return fmt.Errorf("endpoint %s does not belong to this disposable lab", endpoint)
	}

	if _, err := publisher.Txn(ctx).Then(
		clientv3.OpPut(workerPrefix+"worker-a", "capacity=2"),
		clientv3.OpPut(workerPrefix+"worker-b", "capacity=1"),
	).Commit(); err != nil {
		return fmt.Errorf("seed workers: %w", err)
	}
	original, err := clientv3.New(settings)
	if err != nil {
		return err
	}
	local, err := readRegistry(ctx, original)
	closeErr := original.Close()
	if err != nil {
		return fmt.Errorf("read initial registry: %w", err)
	}
	if closeErr != nil {
		return closeErr
	}
	initial := map[string]string{"worker-a": "capacity=2", "worker-b": "capacity=1"}
	if err := local.expect("initial snapshot before consumer went offline", initial); err != nil {
		return err
	}
	resumeRevision := local.revision + 1

	if _, err := publisher.Txn(ctx).Then(
		clientv3.OpPut(workerPrefix+"worker-a", "capacity=3"),
		clientv3.OpDelete(workerPrefix+"worker-b"),
	).Commit(); err != nil {
		return fmt.Errorf("update workers while consumer is offline: %w", err)
	}
	added, err := publisher.Put(ctx, workerPrefix+"worker-c", "capacity=1")
	if err != nil {
		return fmt.Errorf("add worker while consumer is offline: %w", err)
	}
	compactRevision := added.Header.Revision
	if _, err := publisher.Compact(ctx, compactRevision); err != nil {
		return fmt.Errorf("compact revision %d: %w", compactRevision, err)
	}

	consumer, err := clientv3.New(settings)
	if err != nil {
		return err
	}
	defer consumer.Close()
	oldCtx, cancelOld := context.WithCancel(ctx)
	oldWatch := consumer.Watch(oldCtx, workerPrefix, clientv3.WithPrefix(), clientv3.WithRev(resumeRevision))
	oldResponse, err := nextResponse(oldCtx, oldWatch)
	cancelOld()
	if err != nil {
		return fmt.Errorf("read old watch response: %w", err)
	}
	if !oldResponse.Canceled || oldResponse.CompactRevision != compactRevision ||
		!errors.Is(oldResponse.Err(), rpctypes.ErrCompacted) || len(oldResponse.Events) != 0 {
		return fmt.Errorf("watch at %d: expected compaction at %d, got canceled=%v compact_revision=%d events=%d err=%v",
			resumeRevision, compactRevision, oldResponse.Canceled, oldResponse.CompactRevision,
			len(oldResponse.Events), oldResponse.Err())
	}
	fmt.Printf("Watch at revision %d canceled: compact_revision=%d, %v\n",
		resumeRevision, oldResponse.CompactRevision, oldResponse.Err())

	// A prefix read yields the current complete set and a revision for that exact snapshot.
	// Replace the map so keys deleted while we were offline disappear from local state.
	local, err = readRegistry(ctx, consumer)
	if err != nil {
		return fmt.Errorf("refresh registry after compaction: %w", err)
	}
	if err := local.expect("replacement snapshot", map[string]string{"worker-a": "capacity=3", "worker-c": "capacity=1"}); err != nil {
		return err
	}
	watchFrom := local.revision + 1

	// Make an update after the read but before opening the watch to test the handoff.
	between, err := publisher.Put(ctx, workerPrefix+"worker-c", "capacity=2")
	if err != nil {
		return fmt.Errorf("update worker between read and watch: %w", err)
	}
	watch := consumer.Watch(ctx, workerPrefix, clientv3.WithPrefix(), clientv3.WithRev(watchFrom))
	fmt.Printf("Restarted watch at snapshot revision + 1 = %d\n", watchFrom)
	if err := local.applyNext(ctx, watch, between.Header.Revision); err != nil {
		return err
	}
	if err := local.expect("change between snapshot and watch applied", map[string]string{"worker-a": "capacity=3", "worker-c": "capacity=2"}); err != nil {
		return err
	}

	live, err := publisher.Txn(ctx).Then(
		clientv3.OpDelete(workerPrefix+"worker-a"),
		clientv3.OpPut(workerPrefix+"worker-d", "capacity=4"),
	).Commit()
	if err != nil {
		return fmt.Errorf("change workers while resumed watch is active: %w", err)
	}
	if err := local.applyNext(ctx, watch, live.Header.Revision); err != nil {
		return err
	}
	return local.expect("live PUT and DELETE applied", map[string]string{"worker-c": "capacity=2", "worker-d": "capacity=4"})
}

func readRegistry(ctx context.Context, client *clientv3.Client) (registry, error) {
	response, err := client.Get(ctx, workerPrefix, clientv3.WithPrefix())
	if err != nil {
		return registry{}, err
	}
	result := registry{workers: make(map[string]string, len(response.Kvs)), revision: response.Header.Revision}
	for _, entry := range response.Kvs {
		result.workers[strings.TrimPrefix(string(entry.Key), workerPrefix)] = string(entry.Value)
	}
	return result, nil
}

func nextResponse(ctx context.Context, watch clientv3.WatchChan) (clientv3.WatchResponse, error) {
	select {
	case event, open := <-watch:
		if !open {
			return clientv3.WatchResponse{}, errors.New("watch closed")
		}
		return event, nil
	case <-ctx.Done():
		return clientv3.WatchResponse{}, ctx.Err()
	}
}

func (local *registry) applyNext(ctx context.Context, watch clientv3.WatchChan, expectedRevision int64) error {
	response, err := nextResponse(ctx, watch)
	if err != nil {
		return err
	}
	if err := response.Err(); err != nil {
		return err
	}
	for _, event := range response.Events {
		if event.Kv.ModRevision != expectedRevision {
			return fmt.Errorf("received event revision %d, expected %d", event.Kv.ModRevision, expectedRevision)
		}
		worker := strings.TrimPrefix(string(event.Kv.Key), workerPrefix)
		switch event.Type {
		case clientv3.EventTypePut:
			local.workers[worker] = string(event.Kv.Value)
		case clientv3.EventTypeDelete:
			delete(local.workers, worker)
		}
		local.revision = event.Kv.ModRevision
	}
	if local.revision != expectedRevision {
		return fmt.Errorf("no applied event at revision %d", expectedRevision)
	}
	return nil
}

func (local registry) expect(phase string, expected map[string]string) error {
	if !maps.Equal(local.workers, expected) {
		return fmt.Errorf("%s at revision %d: got %v, expected %v", phase, local.revision, local.workers, expected)
	}
	fmt.Printf("%s at revision %d: %v\n", phase, local.revision, local.workers)
	return nil
}
