package multipart

import (
	"context"
	"crypto/rand"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/s3"
)

const bucketName = "shipment-reconciliation"

func startSeaweed(t *testing.T, ctx context.Context) *s3.Client {
	t.Helper()
	binary := os.Getenv("WEED_BINARY")
	if binary == "" {
		binary = "weed"
	}
	binary, err := exec.LookPath(binary)
	if err != nil {
		t.Fatal("set WEED_BINARY to the SeaweedFS 4.56 weed executable")
	}
	binary, err = filepath.Abs(binary)
	if err != nil {
		t.Fatal(err)
	}

	portFlags := []string{"s3.port", "s3.port.grpc", "master.port", "master.port.grpc",
		"filer.port", "filer.port.grpc", "volume.port", "volume.port.grpc"}
	ports := localPorts(t, len(portFlags))
	dir := t.TempDir()
	credentials := aws.Credentials{AccessKeyID: rand.Text(), SecretAccessKey: rand.Text()}
	args := []string{"mini", "-dir=" + dir, "-ip=127.0.0.1", "-ip.bind=127.0.0.1",
		"-bucket=" + bucketName, "-s3.autoCreateBucket=false", "-master.telemetry=false",
		"-s3.port.iceberg=0", "-s3.port.lance=0", "-admin.ui=false", "-webdav=false"}
	for i, flag := range portFlags {
		args = append(args, "-"+flag+"="+strconv.Itoa(ports[i]))
	}

	logFile, err := os.Create(filepath.Join(dir, "weed.log"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = logFile.Close() })
	command := exec.Command(binary, args...)
	command.Dir = dir
	command.Env = []string{"HOME=" + dir, "TMPDIR=" + dir, "GOMAXPROCS=2",
		"AWS_ACCESS_KEY_ID=" + credentials.AccessKeyID, "AWS_SECRET_ACCESS_KEY=" + credentials.SecretAccessKey}
	command.Stdout, command.Stderr = logFile, logFile
	if err := command.Start(); err != nil {
		t.Fatalf("start SeaweedFS: %v", err)
	}
	done := make(chan error, 1)
	go func() {
		done <- command.Wait()
		close(done)
	}()
	t.Cleanup(func() {
		select {
		case <-done:
			return
		default:
		}
		_ = command.Process.Signal(os.Interrupt)
		watchdog := time.AfterFunc(3*time.Second, func() { _ = command.Process.Kill() })
		defer watchdog.Stop()
		<-done
	})
	startupLog := func() string {
		data, _ := os.ReadFile(logFile.Name())
		return strings.NewReplacer(credentials.AccessKeyID, "[redacted]", credentials.SecretAccessKey, "[redacted]").Replace(string(data))
	}

	httpClient := &http.Client{Timeout: 8 * time.Second, Transport: &http.Transport{},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	t.Cleanup(httpClient.CloseIdleConnections)
	sdk := s3.New(s3.Options{
		Region:       "us-east-1",
		BaseEndpoint: aws.String(fmt.Sprintf("http://127.0.0.1:%d", ports[0])),
		UsePathStyle: true,
		Credentials:  aws.CredentialsProviderFunc(func(context.Context) (aws.Credentials, error) { return credentials, nil }),
		Retryer:      aws.NopRetryer{},
		HTTPClient:   httpClient,
	})
	startup, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	ticker := time.NewTicker(150 * time.Millisecond)
	defer ticker.Stop()
	for {
		if _, err := sdk.HeadBucket(startup, &s3.HeadBucketInput{Bucket: aws.String(bucketName)}); err == nil {
			return sdk
		}
		select {
		case err := <-done:
			t.Fatalf("SeaweedFS exited before bucket was ready: %v\n%s", err, startupLog())
		case <-startup.Done():
			t.Fatalf("SeaweedFS bucket not ready: %v\n%s", startup.Err(), startupLog())
		case <-ticker.C:
		}
	}
}

func localPorts(t *testing.T, count int) []int {
	t.Helper()
	ports := make([]int, 0, count)
	for range count {
		listener, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		defer listener.Close()
		ports = append(ports, listener.Addr().(*net.TCPAddr).Port)
	}
	return ports
}
