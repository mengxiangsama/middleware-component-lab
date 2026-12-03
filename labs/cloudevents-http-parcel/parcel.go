package parcelevent

import (
	"fmt"
	"net/http"

	cloudevents "github.com/cloudevents/sdk-go/v2"
)

type Parcel struct {
	ParcelID  string `json:"parcel_id"`
	Warehouse string `json:"warehouse"`
}

type ParcelEvent struct {
	ID          string
	Source      string
	Type        string
	SpecVersion string
	Data        Parcel
}

// DecodeParcelEvent accepts either HTTP content mode and validates the parcel event.
func DecodeParcelEvent(request *http.Request) (ParcelEvent, error) {
	event, err := cloudevents.NewEventFromHTTPRequest(request)
	if err != nil {
		return ParcelEvent{}, fmt.Errorf("decode CloudEvent: %w", err)
	}
	if err := event.Validate(); err != nil {
		return ParcelEvent{}, fmt.Errorf("validate CloudEvent: %w", err)
	}

	var parcel Parcel
	if err := event.DataAs(&parcel); err != nil {
		return ParcelEvent{}, fmt.Errorf("decode parcel data: %w", err)
	}
	if parcel.ParcelID == "" || parcel.Warehouse == "" {
		return ParcelEvent{}, fmt.Errorf("parcel_id and warehouse are required")
	}
	return ParcelEvent{
		ID:          event.ID(),
		Source:      event.Source(),
		Type:        event.Type(),
		SpecVersion: event.SpecVersion(),
		Data:        parcel,
	}, nil
}
