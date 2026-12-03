package quotes

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"reflect"
	"testing"
	"time"
)

func TestFetchQuotesCancelsTheOtherWarehouseAfterAFailure(t *testing.T) {
	eastStarted := make(chan struct{})
	eastCanceled := make(chan struct{})
	east := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		close(eastStarted)
		select {
		case <-request.Context().Done():
			close(eastCanceled)
		case <-time.After(6 * time.Second):
			http.Error(writer, "fixture timeout", http.StatusGatewayTimeout)
		}
	}))
	defer east.Close()
	west := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		select {
		case <-eastStarted:
			http.Error(writer, "warehouse unavailable", http.StatusServiceUnavailable)
		case <-request.Context().Done():
		}
	}))
	defer west.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()

	quotes, err := FetchQuotes(ctx, east.Client(), []Warehouse{{"east", east.URL}, {"west", west.URL}})
	if err == nil || err.Error() != "west quote returned HTTP 503" || quotes != nil {
		t.Fatalf("expected the west failure and no combined quote; got %v, %v", quotes, err)
	}
	select {
	case <-eastCanceled:
		t.Log("East handler observed HTTP request cancellation after the west 503")
	case <-time.After(3 * time.Second):
		t.Fatal("east connection was not canceled")
	}
}

func TestFetchQuotesReturnsBothQuotesIfBothWarehousesSucceed(t *testing.T) {
	east := quoteEndpoint(4900)
	defer east.Close()
	west := quoteEndpoint(5200)
	defer west.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	got, err := FetchQuotes(ctx, east.Client(), []Warehouse{{"east", east.URL}, {"west", west.URL}})
	want := []Quote{{Cents: 4900}, {Cents: 5200}}
	if err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("quotes = %v, err = %v; want %v", got, err, want)
	}
	t.Logf("Both warehouses completed: %+v", got)
}

func quoteEndpoint(cents int) *httptest.Server {
	return httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, _ *http.Request) {
		writer.Header().Set("Content-Type", "application/json")
		fmt.Fprintf(writer, "{\"cents\":%d}", cents)
	}))
}
