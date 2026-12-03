package parcelevent

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"maps"
	"mime"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	cloudevents "github.com/cloudevents/sdk-go/v2"
)

type received struct {
	decoded ParcelEvent
	headers http.Header
	body    []byte
}

func TestHTTPContentModesAndMissingID(t *testing.T) {
	want := ParcelEvent{
		ID: "evt-parcel-101", Source: "urn:example:warehouse:shipping",
		Type: "com.example.parcel.scanned", SpecVersion: "1.0",
		Data: Parcel{ParcelID: "parcel-101", Warehouse: "warehouse-east"},
	}
	event := cloudevents.NewEvent()
	event.SetID(want.ID)
	event.SetSource(want.Source)
	event.SetType(want.Type)
	if err := event.SetData(cloudevents.ApplicationJSON, want.Data); err != nil {
		t.Fatal(err)
	}

	observations := make(chan received, 3)
	server := httptest.NewServer(parcelReceiver(observations))
	defer server.Close()
	client, err := cloudevents.NewClientHTTP()
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	ctx = cloudevents.ContextWithTarget(ctx, server.URL)

	for _, mode := range []struct {
		name string
		set  func(context.Context) context.Context
	}{
		{"structured", cloudevents.WithEncodingStructured},
		{"binary", cloudevents.WithEncodingBinary},
	} {
		t.Run(mode.name, func(t *testing.T) {
			if result := client.Send(mode.set(ctx), event); !cloudevents.IsACK(result) {
				t.Fatalf("expected HTTP acknowledgment, got %v", result)
			}

			var delivery received
			select {
			case delivery = <-observations:
			case <-ctx.Done():
				t.Fatalf("missing receiver observation: %v", ctx.Err())
			}
			if delivery.decoded != want {
				t.Fatalf("decoded %+v, want %+v", delivery.decoded, want)
			}
			checkWire(t, mode.name, delivery, want)
		})
	}

	raw, err := json.Marshal(want.Data)
	if err != nil {
		t.Fatal(err)
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, server.URL, bytes.NewReader(raw))
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("Ce-Specversion", want.SpecVersion)
	request.Header.Set("Ce-Source", want.Source)
	request.Header.Set("Ce-Type", want.Type)

	response, err := server.Client().Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusBadRequest {
		t.Fatalf("missing ce-id: expected HTTP 400, got %d", response.StatusCode)
	}
	select {
	case unexpected := <-observations:
		t.Fatalf("incomplete event reached the parcel consumer: %+v", unexpected.decoded)
	default:
	}
	t.Log("missing ce-id: HTTP 400, no parcel event accepted")
}

func parcelReceiver(observations chan<- received) http.HandlerFunc {
	return func(writer http.ResponseWriter, request *http.Request) {
		if request.Method != http.MethodPost {
			writer.WriteHeader(http.StatusMethodNotAllowed)
			return
		}
		raw, err := io.ReadAll(request.Body)
		if err != nil {
			http.Error(writer, "could not read parcel event", http.StatusBadRequest)
			return
		}
		request.Body = io.NopCloser(bytes.NewReader(raw))
		decoded, err := DecodeParcelEvent(request)
		if err != nil {
			http.Error(writer, "invalid parcel event", http.StatusBadRequest)
			return
		}
		observations <- received{decoded: decoded, headers: request.Header.Clone(), body: raw}
		writer.WriteHeader(http.StatusNoContent)
	}
}

func checkWire(t *testing.T, mode string, delivery received, want ParcelEvent) {
	t.Helper()
	mediaType, _, err := mime.ParseMediaType(delivery.headers.Get("Content-Type"))
	if err != nil {
		t.Fatal(err)
	}
	contextHeaders := map[string]string{
		"ce-id": want.ID, "ce-source": want.Source, "ce-type": want.Type,
		"ce-specversion": want.SpecVersion,
	}
	if mode == "structured" {
		if mediaType != "application/cloudevents+json" {
			t.Fatalf("structured content type: %q", mediaType)
		}
		for name := range contextHeaders {
			if value := delivery.headers.Get(name); value != "" {
				t.Fatalf("structured event unexpectedly has %s=%q", name, value)
			}
		}
		var body struct {
			ID          string `json:"id"`
			Source      string `json:"source"`
			Type        string `json:"type"`
			SpecVersion string `json:"specversion"`
			Data        Parcel `json:"data"`
		}
		if err := json.Unmarshal(delivery.body, &body); err != nil {
			t.Fatal(err)
		}
		if ParcelEvent(body) != want {
			t.Fatalf("unexpected structured envelope: %+v", body)
		}
		t.Logf("structured: %s, id/source/type/data in body, parcel=%s",
			mediaType, body.Data.ParcelID)
		return
	}

	if mediaType != "application/json" {
		t.Fatalf("binary content type: %q", mediaType)
	}
	for name, expected := range contextHeaders {
		if value := delivery.headers.Get(name); value != expected {
			t.Fatalf("binary %s: got %q, want %q", name, value, expected)
		}
	}
	var body map[string]string
	if err := json.Unmarshal(delivery.body, &body); err != nil {
		t.Fatal(err)
	}
	wantBody := map[string]string{"parcel_id": want.Data.ParcelID, "warehouse": want.Data.Warehouse}
	if !maps.Equal(body, wantBody) {
		t.Fatalf("binary body %+v, want %+v", body, wantBody)
	}
	t.Logf("binary: %s, ce-id/source/type/specversion headers, parcel=%s",
		mediaType, body["parcel_id"])
}
