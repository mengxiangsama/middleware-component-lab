package io.github.middlewarelab.shipmentpatch;

import org.mapstruct.BeanMapping;
import org.mapstruct.Mapper;
import org.mapstruct.Mapping;
import org.mapstruct.MappingTarget;

import static org.mapstruct.NullValuePropertyMappingStrategy.IGNORE;

@Mapper
public interface ShipmentPatchMapper {
    @BeanMapping(ignoreByDefault = true, nullValuePropertyMappingStrategy = IGNORE)
    @Mapping(target = "deliveryAddress", source = "deliveryAddress")
    @Mapping(target = "contactPhone", source = "contactPhone")
    void update(ShipmentPatch patch, @MappingTarget Shipment shipment);
}
