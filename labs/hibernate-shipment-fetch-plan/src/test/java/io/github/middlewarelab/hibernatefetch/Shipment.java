package io.github.middlewarelab.hibernatefetch;

import jakarta.persistence.CascadeType;
import jakarta.persistence.Entity;
import jakarta.persistence.FetchType;
import jakarta.persistence.Id;
import jakarta.persistence.OneToMany;
import jakarta.persistence.OrderBy;

import java.util.ArrayList;
import java.util.List;

@Entity
public class Shipment {
    @Id
    private Long id;

    @OneToMany(mappedBy = "shipment", fetch = FetchType.LAZY, cascade = CascadeType.PERSIST)
    @OrderBy("id")
    private List<Parcel> parcels = new ArrayList<>();

    protected Shipment() {
    }

    Shipment(long id) {
        this.id = id;
    }

    void addParcel(long id) {
        parcels.add(new Parcel(id, this));
    }

    public Long getId() {
        return id;
    }

    public List<Parcel> getParcels() {
        return parcels;
    }
}
