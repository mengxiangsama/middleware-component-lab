package io.github.middlewarelab.woodstox;

import com.ctc.wstx.stax.WstxInputFactory;

import javax.xml.stream.XMLInputFactory;
import javax.xml.stream.XMLStreamException;
import javax.xml.stream.XMLStreamReader;
import java.io.InputStream;
import java.util.function.Consumer;

import static javax.xml.stream.XMLStreamConstants.END_ELEMENT;
import static javax.xml.stream.XMLStreamConstants.START_ELEMENT;

final class ManifestReader {
    private static final String MANIFEST_NAMESPACE = "urn:example:shipment-manifest:1";

    record Shipment(String id, int pieces) {}

    void read(InputStream input, Consumer<Shipment> stage) throws XMLStreamException {
        XMLInputFactory factory = new WstxInputFactory();
        factory.setProperty(XMLInputFactory.SUPPORT_DTD, false);
        factory.setProperty(XMLInputFactory.IS_SUPPORTING_EXTERNAL_ENTITIES, false);
        XMLStreamReader reader = factory.createXMLStreamReader(input);
        try {
            reader.nextTag();
            reader.require(START_ELEMENT, MANIFEST_NAMESPACE, "manifest");
            while (reader.nextTag() == START_ELEMENT) {
                reader.require(START_ELEMENT, MANIFEST_NAMESPACE, "shipment");
                Shipment shipment = readShipment(reader);
                reader.nextTag();
                reader.require(END_ELEMENT, MANIFEST_NAMESPACE, "shipment");
                stage.accept(shipment);
            }
            reader.require(END_ELEMENT, MANIFEST_NAMESPACE, "manifest");
            while (reader.hasNext()) {
                reader.next();
            }
        } finally {
            reader.close();
        }
    }

    private Shipment readShipment(XMLStreamReader reader) throws XMLStreamException {
        String id = reader.getAttributeValue("", "id");
        if (id == null || id.isBlank()) {
            throw new XMLStreamException("Shipment id is missing", reader.getLocation());
        }
        int pieces;
        try {
            pieces = Integer.parseInt(reader.getAttributeValue("", "pieces"));
        } catch (NumberFormatException failure) {
            throw new XMLStreamException("Invalid pieces for " + id, reader.getLocation(), failure);
        }
        if (pieces <= 0) {
            throw new XMLStreamException("Pieces must be positive for " + id, reader.getLocation());
        }
        return new Shipment(id, pieces);
    }
}
