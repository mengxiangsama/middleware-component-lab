package shipmentrequeue

import (
	"context"
	"encoding/json"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"testing"
	"time"

	"github.com/nsqio/go-nsq"
)

const (
	topic        = "shipment-events"
	channel      = "shipment-worker"
	retryDelay   = 3 * time.Second
	retryPayload = "shipment-101 carrier=STANDARD"
	validPayload = "shipment-102 carrier=STANDARD"
)

var (
	tcpListener  = regexp.MustCompile(`TCP: listening on (127\.0\.0\.1:[0-9]+)`)
	httpListener = regexp.MustCompile(`HTTP: listening on (127\.0\.0\.1:[0-9]+)`)
)

type delivery struct {
	id       nsq.MessageID
	payload  string
	attempts uint16
	command  string
}

type channelStats struct {
	Depth         int64  `json:"depth"`
	BackendDepth  int64  `json:"backend_depth"`
	InFlightCount int    `json:"in_flight_count"`
	DeferredCount int    `json:"deferred_count"`
	MessageCount  uint64 `json:"message_count"`
	RequeueCount  uint64 `json:"requeue_count"`
	TimeoutCount  uint64 `json:"timeout_count"`
}

func TestTransientCarrierFailureRequeuesShipment(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	t.Cleanup(cancel)
	httpClient := &http.Client{Timeout: time.Second, Transport: &http.Transport{}}
	defer httpClient.CloseIdleConnections()
	tcp, statsURL := startBroker(t, ctx)

	config := nsq.NewConfig()
	config.MaxInFlight = 1
	config.MaxAttempts = 2
	config.MaxRequeueDelay = retryDelay
	consumer, err := nsq.NewConsumer(topic, channel, config)
	if err != nil {
		t.Fatal(err)
	}
	observations := make(chan delivery, 4)
	consumer.AddHandler(nsq.HandlerFunc(func(message *nsq.Message) error {
		message.DisableAutoResponse()
		payload := string(message.Body)
		command := "FIN"
		if payload == retryPayload && message.Attempts == 1 {
			command = "REQ"
			message.RequeueWithoutBackoff(retryDelay)
		} else {
			message.Finish()
		}
		select {
		case observations <- delivery{message.ID, payload, message.Attempts, command}:
		case <-ctx.Done():
		}
		return nil
	}))
	t.Cleanup(func() {
		consumer.Stop()
		select {
		case <-consumer.StopChan:
		case <-ctx.Done():
		}
	})
	if err := consumer.ConnectToNSQD(tcp); err != nil {
		t.Fatal(err)
	}

	producer, err := nsq.NewProducer(tcp, config)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(producer.Stop)

	if err := producer.Publish(topic, []byte(retryPayload)); err != nil {
		t.Fatal(err)
	}
	first := expectDelivery(t, ctx, observations, retryPayload, 1, "REQ")
	await(t, ctx, "nsqd to record one deferred requeue", func() bool {
		stats, ok := loadStats(ctx, httpClient, statsURL)
		return ok && stats.DeferredCount == 1 && stats.RequeueCount == 1
	})
	t.Log("broker deferred=1 requeued=1")

	if err := producer.Publish(topic, []byte(validPayload)); err != nil {
		t.Fatal(err)
	}
	expectDelivery(t, ctx, observations, validPayload, 1, "FIN")
	await(t, ctx, "nsqd to record the healthy FIN while the requeue is still deferred", func() bool {
		stats, ok := loadStats(ctx, httpClient, statsURL)
		return ok && stats == (channelStats{DeferredCount: 1, MessageCount: 2, RequeueCount: 1})
	})
	t.Log("broker deferred=1 after the healthy FIN")
	retried := expectDelivery(t, ctx, observations, retryPayload, 2, "FIN")
	if retried.id != first.id {
		t.Fatalf("retry message ID = %s, original ID = %s", retried.id, first.id)
	}

	await(t, ctx, "nsqd to finish both messages", func() bool {
		stats, ok := loadStats(ctx, httpClient, statsURL)
		return ok && stats == (channelStats{MessageCount: 2, RequeueCount: 1})
	})
	t.Log("broker messages=2 requeued=1 deferred=0 in_flight=0 depth=0 timeouts=0")
}

func startBroker(t *testing.T, ctx context.Context) (string, string) {
	t.Helper()
	binary := os.Getenv("NSQD_BIN")
	if binary == "" {
		t.Fatal("set NSQD_BIN to the absolute path of a native nsqd executable")
	}
	directory := t.TempDir()
	logFile, err := os.Create(filepath.Join(directory, "nsqd.log"))
	if err != nil {
		t.Fatal(err)
	}
	cmd := exec.CommandContext(ctx, binary,
		"--tcp-address=127.0.0.1:0", "--http-address=127.0.0.1:0",
		"--broadcast-address=127.0.0.1", "--data-path="+directory,
		"--max-req-timeout=5s")
	cmd.Stdout, cmd.Stderr = logFile, logFile
	if err := cmd.Start(); err != nil {
		logFile.Close()
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_ = cmd.Process.Signal(os.Interrupt)
		_ = cmd.Wait()
		_ = logFile.Close()
		if t.Failed() {
			output, _ := os.ReadFile(logFile.Name())
			t.Logf("nsqd output:\n%s", output)
		}
	})

	var tcp, httpAddress string
	await(t, ctx, "both nsqd loopback listeners", func() bool {
		output, _ := os.ReadFile(logFile.Name())
		tcpMatch := tcpListener.FindSubmatch(output)
		httpMatch := httpListener.FindSubmatch(output)
		if len(tcpMatch) == 0 || len(httpMatch) == 0 {
			return false
		}
		tcp, httpAddress = string(tcpMatch[1]), string(httpMatch[1])
		return true
	})
	return tcp, "http://" + httpAddress + "/stats?format=json&topic=" + topic + "&channel=" + channel
}

func loadStats(ctx context.Context, client *http.Client, url string) (channelStats, bool) {
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return channelStats{}, false
	}
	response, err := client.Do(request)
	if err != nil {
		return channelStats{}, false
	}
	defer response.Body.Close()
	var stats struct {
		Topics []struct {
			Channels []channelStats `json:"channels"`
		} `json:"topics"`
	}
	if response.StatusCode != http.StatusOK ||
		json.NewDecoder(response.Body).Decode(&stats) != nil ||
		len(stats.Topics) != 1 || len(stats.Topics[0].Channels) != 1 {
		return channelStats{}, false
	}
	return stats.Topics[0].Channels[0], true
}

func expectDelivery(t *testing.T, ctx context.Context, observations <-chan delivery,
	payload string, attempts uint16, command string) delivery {
	t.Helper()
	select {
	case observed := <-observations:
		if observed.payload != payload || observed.attempts != attempts || observed.command != command {
			t.Fatalf("expected %s %q attempts=%d, got %s %q attempts=%d",
				command, payload, attempts, observed.command, observed.payload, observed.attempts)
		}
		t.Logf("%s %s attempts=%d", observed.command, observed.payload, observed.attempts)
		return observed
	case <-ctx.Done():
		t.Fatalf("waiting for %s %q attempts=%d: %v", command, payload, attempts, ctx.Err())
		return delivery{}
	}
}

func await(t *testing.T, ctx context.Context, description string, ready func() bool) {
	t.Helper()
	ticker := time.NewTicker(25 * time.Millisecond)
	defer ticker.Stop()
	for !ready() {
		select {
		case <-ticker.C:
		case <-ctx.Done():
			t.Fatalf("waiting for %s: %v", description, ctx.Err())
		}
	}
}
