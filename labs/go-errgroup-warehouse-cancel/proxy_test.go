//go:build nginx

package quotes

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

// One foreground process per case. Never reload or signal an installed service.
func startProxy(t *testing.T, checkout, ignore, readTimeout string) (string, string) {
	t.Helper()
	bin := os.Getenv("NGINX_BIN")
	if !filepath.IsAbs(bin) {
		t.Fatal("set NGINX_BIN to an absolute nginx executable path")
	}
	dir := t.TempDir()
	data, err := os.ReadFile("testdata/quote.conf")
	if err != nil {
		t.Fatal(err)
	}
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	addr := ln.Addr().String()
	conf := strings.NewReplacer(
		"{{LISTEN}}", addr, "{{CHECKOUT}}", checkout,
		"{{IGNORE_ABORT}}", ignore, "{{READ_TIMEOUT}}", readTimeout,
	).Replace(string(data))
	if err := ln.Close(); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "nginx.conf"), []byte(conf), 0600); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(bin, "-p", dir+"/", "-c", "nginx.conf", "-e", "stderr")
	cmd.Env = []string{"TZ=UTC"}
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	done := make(chan struct{})
	go func() {
		cmd.Wait()
		close(done)
	}()
	t.Logf("nginx pid=%d prefix=%s/%s", cmd.Process.Pid, filepath.Base(filepath.Dir(dir)), filepath.Base(dir))
	t.Cleanup(func() {
		_ = cmd.Process.Signal(syscall.SIGTERM)
		select {
		case <-done:
		case <-time.After(2 * time.Second):
			_ = cmd.Process.Kill()
			<-done
			t.Error("nginx did not stop on TERM")
		}
		if !cmd.ProcessState.Success() {
			t.Errorf("nginx exited: %s", stderr.String())
		}
	})
	// Do not send the test request to an unrelated listener if binding failed.
	limit := time.After(5 * time.Second)
	for {
		select {
		case <-done:
			t.Fatalf("nginx startup: %s", stderr.String())
		case <-limit:
			t.Fatal("nginx PID file not ready")
		case <-time.After(10 * time.Millisecond):
			id, err := os.ReadFile(filepath.Join(dir, "nginx.pid"))
			if err == nil && strings.TrimSpace(string(id)) == strconv.Itoa(cmd.Process.Pid) {
				return "http://" + addr, filepath.Join(dir, "quotes.log")
			}
		}
	}
}

// Closing stdin ends the client only after the proxy observations are complete.
func startBuyer(t *testing.T, origin string) func(bool) string {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 12*time.Second)
	t.Cleanup(cancel)
	cmd := exec.CommandContext(ctx, "node", "testdata/buyer.mjs", origin+"/quote")
	cmd.Env = []string{"NO_PROXY=127.0.0.1"}
	input, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	output, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	t.Logf("node pid=%d", cmd.Process.Pid)
	t.Cleanup(func() {
		if t.Failed() {
			cancel()
		}
		input.Close()
		if err := cmd.Wait(); err != nil {
			t.Errorf("node: %v %s", err, stderr.String())
		}
	})
	return func(abort bool) string {
		t.Helper()
		if abort {
			if _, err := fmt.Fprintln(input, "abort"); err != nil {
				t.Fatal(err)
			}
		}
		line, err := bufio.NewReader(output).ReadString('\n')
		if err != nil {
			t.Fatalf("fetch: %q %v", line, err)
		}
		return strings.TrimSpace(line)
	}
}

type statusProbe struct {
	http.ResponseWriter
	status int
}

func (p *statusProbe) WriteHeader(code int) {
	p.status = code
	p.ResponseWriter.WriteHeader(code)
}

func (p *statusProbe) Write(body []byte) (int, error) {
	if p.status == 0 {
		p.status = http.StatusOK
	}
	return p.ResponseWriter.Write(body)
}

// NGINX may append the recovery entry just after the buyer reads the body.
func checkAccess(t *testing.T, path, want string) string {
	t.Helper()
	deadline := time.Now().Add(time.Second)
	for {
		data, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		parts := strings.Fields(string(data))
		if len(parts) >= 4 {
			if len(parts) != 4 || parts[2] != "200" || parts[3] != "200" ||
				strings.Join(parts[:2], " ") != want {
				t.Fatalf("unexpected status and upstream_status: %q", data)
			}
			return strings.TrimSpace(string(data))
		}
		if time.Now().After(deadline) {
			t.Fatalf("incomplete access log: %q", data)
		}
		time.Sleep(10 * time.Millisecond)
	}
}

func TestQuoteProxyAbort(t *testing.T) {
	for _, tc := range []struct {
		name, ignore, readTimeout string
		abort                     bool
		wantFetch, wantAccess     string
		wantCanceled              bool
	}{
		{"abort-forwarded", "off", "8s", true, "AbortError", "499 -", true},
		{"abort-ignored", "on", "8s", true, "AbortError", "504 504", false},
		{"proxy-timeout", "off", "600ms", false, "HTTP 504", "504 504", true},
		{"checkout-timeout", "off", "8s", false, "HTTP 504", "504 504", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			const budget = 2 * time.Second
			east, eastStarted, eastCanceled := stalledWarehouse(t, 4900, true)
			west, westStarted, westCanceled := stalledWarehouse(t, 5200, false)
			route := []Warehouse{{"east", east.URL}, {"west", west.URL}}
			handler := CheckoutHandler(east.Client(), route, budget)
			type observation struct {
				cause   error
				status  int
				elapsed time.Duration
			}
			result := make(chan observation, 2)
			checkout := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				start := time.Now()
				p := &statusProbe{ResponseWriter: w}
				handler.ServeHTTP(p, r)
				// net/http also cancels the context when ServeHTTP returns. Sample inside it.
				select {
				case result <- observation{r.Context().Err(), p.status, time.Since(start)}:
				default:
					t.Error("unexpected extra checkout request")
				}
			}))
			t.Cleanup(checkout.Close)
			origin, logfile := startProxy(t, checkout.URL, tc.ignore, tc.readTimeout)
			buyer := startBuyer(t, origin)
			observe(t, eastStarted, "east flushed JSON")
			observe(t, westStarted, "west waiting for headers")
			if tc.abort {
				select {
				case <-eastCanceled:
					t.Fatal("east canceled before abort")
				case <-westCanceled:
					t.Fatal("west canceled before abort")
				default:
				}
			}
			outcome := buyer(tc.abort)
			if outcome != tc.wantFetch {
				t.Fatalf("fetch=%s, want %s", outcome, tc.wantFetch)
			}
			var first observation
			select {
			case first = <-result:
			case <-time.After(budget + time.Second):
				t.Fatal("checkout did not finish")
			}
			if tc.wantCanceled {
				if !errors.Is(first.cause, context.Canceled) || first.status != 0 || first.elapsed >= budget {
					t.Fatalf("expected incoming cancellation before budget: %+v", first)
				}
			} else if first.cause != nil || first.status != 504 || first.elapsed < budget {
				t.Fatalf("expected checkout budget, not incoming cancellation: %+v", first)
			}
			observe(t, eastCanceled, "east canceled")
			observe(t, westCanceled, "west canceled")
			client := checkout.Client()
			client.Timeout = 3 * time.Second
			res, err := client.Get(origin + "/quote")
			if err != nil {
				t.Fatal(err)
			}
			defer res.Body.Close()
			quote, err := readQuote(res.Body)
			if err != nil || res.StatusCode != 200 || quote.Cents != 10100 {
				t.Fatalf("recovery: %d %+v %v", res.StatusCode, quote, err)
			}
			entries := checkAccess(t, logfile, tc.wantAccess)
			t.Logf("ignore=%s fetch=%s incoming=%v checkoutStatus=%d elapsed=%s bothCanceled=true retry=%d access=%q",
				tc.ignore, outcome, first.cause, first.status, first.elapsed.Round(time.Millisecond), quote.Cents, entries)
		})
	}
}
