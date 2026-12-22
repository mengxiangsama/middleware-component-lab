package quotes

import (
	"context"
	"errors"
	"net/http"
	"net/http/httputil"
	"net/url"
	"time"
)

// ProxyEvent records the proxy decision before copying the body. Status is
// zero on cancellation. Even an upstream 200 does not prove delivery.
type ProxyEvent struct {
	Path   string
	Source string
	Status int
}

var proxyDeadline = errors.New("quote proxy budget exhausted")

// QuoteProxy is for fixed, trusted GET routes to one checkout origin.
// Reuse the transport. The optional observer must be fast and concurrency-safe.
func QuoteProxy(origin *url.URL, transport http.RoundTripper, budget time.Duration, observe func(ProxyEvent)) http.Handler {
	target := *origin
	report := func(r *http.Request, source string, status int) {
		if observe != nil {
			path := ""
			if r != nil && r.URL != nil {
				path = r.URL.Path
			}
			observe(ProxyEvent{path, source, status})
		}
	}
	proxy := &httputil.ReverseProxy{
		Transport: transport,
		Rewrite: func(pr *httputil.ProxyRequest) {
			pr.SetURL(&target) // Keep the cloned request's context.
		},
		ModifyResponse: func(res *http.Response) error {
			report(res.Request, "checkout-headers", res.StatusCode)
			res.Header.Set("Cache-Control", "no-store")
			return nil
		},
		ErrorHandler: func(w http.ResponseWriter, r *http.Request, _ error) {
			ctx := r.Context()
			w.Header().Set("Cache-Control", "no-store")
			switch {
			case errors.Is(context.Cause(ctx), proxyDeadline):
				report(r, "proxy-deadline", http.StatusGatewayTimeout)
				http.Error(w, "quote proxy deadline exceeded", http.StatusGatewayTimeout)
			case errors.Is(ctx.Err(), context.Canceled):
				report(r, "request-canceled", 0)
				panic(http.ErrAbortHandler) // End only this response, never manufacture a 200.
			case errors.Is(ctx.Err(), context.DeadlineExceeded):
				report(r, "parent-deadline", http.StatusGatewayTimeout)
				http.Error(w, "request deadline exceeded", http.StatusGatewayTimeout)
			default:
				report(r, "forward-error", http.StatusBadGateway)
				http.Error(w, "quote forwarding failed", http.StatusBadGateway)
			}
		},
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeoutCause(r.Context(), budget, proxyDeadline)
		defer cancel()
		proxy.ServeHTTP(w, r.WithContext(ctx))
	})
}
