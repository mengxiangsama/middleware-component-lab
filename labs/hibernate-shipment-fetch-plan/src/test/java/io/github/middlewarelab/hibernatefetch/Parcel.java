package io.github.middlewarelab.hibernatefetch;

import jakarta.persistence.Entity;
import jakarta.persistence.FetchType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.ManyToOne;

@Entity
public class Parcel {
    @Id
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "shipment_id", nullable = false)
    private Shipment shipment;

    protected Parcel() {
    }

    Parcel(long id, Shipment shipment) {
        this.id = id;
        this.shipment = shipment;
    }

    public Long getId() {
        return id;
    }
}
