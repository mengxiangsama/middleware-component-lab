import java.io.StringReader;
import javax.xml.namespace.QName;
import javax.xml.stream.XMLInputFactory;
import javax.xml.stream.XMLStreamException;
import javax.xml.stream.XMLStreamReader;
import static javax.xml.stream.XMLStreamConstants.*;

class Tracking {
    static final String NS = "urn:shipment:lab";
    static final QName ROOT = new QName(NS, "shipment");
    static final QName FIELD = new QName(NS, "tracking");

    static XMLStreamReader open(String xml) throws XMLStreamException {
        XMLInputFactory factory = XMLInputFactory.newFactory();
        factory.setProperty(XMLInputFactory.IS_NAMESPACE_AWARE, true);
        factory.setProperty(XMLInputFactory.IS_COALESCING, false);
        factory.setProperty(XMLInputFactory.SUPPORT_DTD, false);
        factory.setProperty(XMLInputFactory.IS_SUPPORTING_EXTERNAL_ENTITIES, false);
        return factory.createXMLStreamReader(new StringReader(xml));
    }

    static String firstChunkOnly(String xml) throws XMLStreamException {
        var r = open(xml);
        try {
            while (r.hasNext()) {
                if (r.next() == START_ELEMENT && FIELD.equals(r.getName())) {
                    int event = r.next();
                    if (event == CHARACTERS || event == CDATA) return r.getText();
                }
            }
            throw new XMLStreamException("missing text");
        } finally {
            r.close();
        }
    }

    static String parse(String xml) throws XMLStreamException {
        var r = open(xml);
        try {
            if (r.nextTag() != START_ELEMENT || !ROOT.equals(r.getName())) {
                throw new XMLStreamException("unexpected shipment root");
            }
            if (r.nextTag() != START_ELEMENT || !FIELD.equals(r.getName())) {
                throw new XMLStreamException("expected one shipment tracking field");
            }
            // Consumes the entire text-only field and leaves the cursor on its END_ELEMENT.
            String number = r.getElementText();
            if (!number.matches("[0-9]{6,32}")) {
                throw new XMLStreamException("invalid tracking number");
            }
            if (r.nextTag() != END_ELEMENT || !ROOT.equals(r.getName())) {
                throw new XMLStreamException("unexpected additional shipment tag");
            }
            while (r.hasNext()) {
                r.next(); // Validate the rest of this document before returning the result.
            }
            return number;
        } finally {
            r.close();
        }
    }

    static void equal(String expected, String actual) {
        if (!expected.equals(actual)) throw new AssertionError("expected " + expected + ", got " + actual);
    }

    static void reject(String xml) {
        try {
            parse(xml);
            throw new AssertionError("invalid document was accepted");
        } catch (XMLStreamException expected) {
            System.out.println("rejected: " + expected.getMessage().split("\n")[0]);
        }
    }

    public static void main(String[] args) throws Exception {
        System.out.println("OpenJDK " + Runtime.version());
        String split = "<s:shipment xmlns:s=\"urn:shipment:lab\">"
                + "<s:tracking>000<![CDATA[021]]></s:tracking></s:shipment>";
        equal("000", firstChunkOnly(split));
        equal("000021", parse(split));
        equal("000021", parse("<shipment xmlns=\"urn:shipment:lab\"><tracking>000021</tracking></shipment>"));
        reject("<shipment xmlns=\"urn:other\"><tracking>000021</tracking></shipment>");
        reject(split.replace("<![CDATA[021]]>", "<part>021</part>"));
        reject(split.replace("</s:tracking>", "</s:tracking><s:tracking>000038</s:tracking>"));
        reject(split.replace("000<![CDATA[021]]>", ""));
        reject(split + "<s:shipment xmlns:s=\"urn:shipment:lab\"/>");
        System.out.println("PASS: first event 000, whole field 000021, context and content checked");
    }
}
