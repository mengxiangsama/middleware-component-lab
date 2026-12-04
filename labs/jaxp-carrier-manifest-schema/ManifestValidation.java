import java.io.File;
import java.io.IOException;
import java.io.StringReader;
import java.math.BigInteger;
import java.util.ArrayList;
import java.util.List;
import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.xml.parsers.ParserConfigurationException;
import javax.xml.validation.Schema;
import javax.xml.validation.SchemaFactory;
import org.w3c.dom.Element;
import org.xml.sax.InputSource;
import org.xml.sax.SAXException;
import org.xml.sax.SAXParseException;
import org.xml.sax.helpers.DefaultHandler;

class ManifestValidation {
    private static final String NS = "urn:lab:carrier:manifest:1";
    record Shipment(String id, BigInteger freightCents) {}

    private final Schema schema;

    ManifestValidation(File xsd) throws SAXException {
        var factory = SchemaFactory.newInstance(XMLConstants.W3C_XML_SCHEMA_NS_URI);
        factory.setFeature(XMLConstants.FEATURE_SECURE_PROCESSING, true);
        factory.setProperty(XMLConstants.ACCESS_EXTERNAL_DTD, "");
        factory.setProperty(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "");
        schema = factory.newSchema(xsd);
    }

    List<Shipment> read(String xml) throws ParserConfigurationException, SAXException, IOException {
        // Schema is reusable; each parse gets its own builder and error handler.
        var factory = DocumentBuilderFactory.newInstance();
        factory.setNamespaceAware(true);
        factory.setSchema(schema);
        factory.setFeature(XMLConstants.FEATURE_SECURE_PROCESSING, true);
        factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
        factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_DTD, "");
        factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "");
        var builder = factory.newDocumentBuilder();
        builder.setErrorHandler(new DefaultHandler() {
            @Override public void error(SAXParseException e) throws SAXException { throw e; }
            @Override public void fatalError(SAXParseException e) throws SAXException { throw e; }
        });
        var doc = builder.parse(new InputSource(new StringReader(xml)));
        var items = doc.getDocumentElement().getElementsByTagNameNS(NS, "shipment");
        var result = new ArrayList<Shipment>();
        for (int i = 0; i < items.getLength(); i++) {
            var shipment = (Element) items.item(i);
            var cents = shipment.getElementsByTagNameNS(NS, "freightCents").item(0).getTextContent();
            result.add(new Shipment(shipment.getAttribute("id").strip(), new BigInteger(cents.strip())));
        }
        return List.copyOf(result);
    }

    static String item(String id, String cents) {
        return "<shipment id=\"" + id + "\"><freightCents>" + cents + "</freightCents></shipment>";
    }

    static String manifest(String children) {
        return "<manifest xmlns=\"" + NS + "\">" + children + "</manifest>";
    }

    void reject(String label, String xml) throws Exception {
        try {
            read(xml);
        } catch (SAXParseException expected) {
            if (expected.getLineNumber() < 1) throw new AssertionError("missing XML error location");
            System.out.println("rejected " + label);
            return;
        }
        throw new AssertionError("unexpected acceptance: " + label);
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 1) throw new IllegalArgumentException("pass the trusted local XSD");
        var validator = new ManifestValidation(new File(args[0]));
        var valid = manifest(item("S-101", "120") + item("S-102", "80"));
        var expected = List.of(new Shipment("S-101", BigInteger.valueOf(120)),
                               new Shipment("S-102", BigInteger.valueOf(80)));
        if (!validator.read(valid).equals(expected)) throw new AssertionError("shipment fields differ");

        validator.reject("duplicate shipment ID", manifest(item("S-101", "120") + item("S-101", "80")));
        validator.reject("blank shipment ID", manifest(item("   ", "80")));
        validator.reject("missing freight", manifest("<shipment id=\"S-104\"/>"));
        validator.reject("negative freight", manifest(item("S-105", "-1")));
        validator.reject("fractional freight", manifest(item("S-106", "1.5")));
        validator.reject("wrong version namespace", valid.replace(NS, "urn:lab:carrier:manifest:2"));

        if (!validator.read(valid).equals(expected)) throw new AssertionError("valid retry failed");
        var total = expected.stream().map(Shipment::freightCents).reduce(BigInteger.ZERO, BigInteger::add);
        System.out.println("accepted 2 shipments; freight_cents=" + total + "; valid retry passed");
    }
}
