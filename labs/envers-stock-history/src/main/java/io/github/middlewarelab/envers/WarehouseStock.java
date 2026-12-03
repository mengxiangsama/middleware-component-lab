package io.github.middlewarelab.envers;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import org.hibernate.envers.Audited;

@Entity
@Audited
@Table(name = "warehouse_stock")
public class WarehouseStock {
    @Id
    private String sku;

    @Column(name = "available_units", nullable = false)
    private int availableUnits;

    protected WarehouseStock() {
    }

    public WarehouseStock(String sku, int availableUnits) {
        this.sku = sku;
        this.availableUnits = availableUnits;
    }

    public int availableUnits() {
        return availableUnits;
    }

    public void replaceAvailableUnits(int availableUnits) {
        this.availableUnits = availableUnits;
    }
}
