package io.github.middlewarelab.shipmentpatch;

public class Shipment {
    private String shipmentId;
    private String warehouseId;
    private String status;
    private String deliveryAddress;
    private String contactPhone;

    public Shipment(String shipmentId, String warehouseId, String status, String deliveryAddress, String contactPhone) {
        this.shipmentId = shipmentId;
        this.warehouseId = warehouseId;
        this.status = status;
        this.deliveryAddress = deliveryAddress;
        this.contactPhone = contactPhone;
    }

    public String getShipmentId() {
        return shipmentId;
    }

    public void setShipmentId(String shipmentId) {
        this.shipmentId = shipmentId;
    }

    public String getWarehouseId() {
        return warehouseId;
    }

    public void setWarehouseId(String warehouseId) {
        this.warehouseId = warehouseId;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getDeliveryAddress() {
        return deliveryAddress;
    }

    public void setDeliveryAddress(String deliveryAddress) {
        this.deliveryAddress = deliveryAddress;
    }

    public String getContactPhone() {
        return contactPhone;
    }

    public void setContactPhone(String contactPhone) {
        this.contactPhone = contactPhone;
    }
}
