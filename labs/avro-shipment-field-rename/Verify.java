import java.io.ByteArrayOutputStream;
import org.apache.avro.AvroTypeException;
import org.apache.avro.Schema;
import org.apache.avro.generic.GenericData;
import org.apache.avro.generic.GenericDatumReader;
import org.apache.avro.generic.GenericDatumWriter;
import org.apache.avro.generic.GenericRecord;
import org.apache.avro.io.DecoderFactory;
import org.apache.avro.io.EncoderFactory;

public class Verify {
    static Schema event(String field, String extra) {
        String json = """
          {
            "type":"record","name":"Shipment","namespace":"lab.order",
            "fields":[{"name":"%s","type":"string"%s},{"name":"warehouse","type":"string"}]
          }
          """.formatted(field, extra);
        return new Schema.Parser().parse(json);
    }

    static byte[] write(Schema schema, String field) throws Exception {
        var record = new GenericData.Record(schema);
        record.put(field, "000021");
        record.put("warehouse", "WH-42");
        var out = new ByteArrayOutputStream();
        var encoder = EncoderFactory.get().binaryEncoder(out, null);
        new GenericDatumWriter<GenericRecord>(schema).write(record, encoder);
        encoder.flush();
        return out.toByteArray();
    }

    static GenericRecord read(Schema writer, Schema reader, byte[] bytes) throws Exception {
        return new GenericDatumReader<GenericRecord>(writer, reader)
                .read(null, DecoderFactory.get().binaryDecoder(bytes, null));
    }

    static void equal(Object actual, Object expected) {
        if (!expected.equals(actual)) throw new AssertionError(expected + " vs " + actual);
    }

    static void valid(GenericRecord record, String field, boolean preservesID) {
        equal(record.get(field).toString(), preservesID ? "000021" : "");
        equal(record.get("warehouse").toString(), "WH-42");
    }

    public static void main(String[] args) throws Exception {
        Schema old = event("shipment_no", "");
        Schema fresh = event("shipment_id", ",\"aliases\":[\"shipment_no\"]");
        Schema bridge = event("shipment_no", ",\"aliases\":[\"shipment_id\"]");
        Schema defaultOnly = event("shipment_id", ",\"default\":\"\"");
        byte[] historical = write(old, "shipment_no");
        byte[] next = write(fresh, "shipment_id");
        valid(read(old, fresh, historical), "shipment_id", true);
        valid(read(fresh, fresh, next), "shipment_id", true);
        try {
            read(fresh, old, next);
            throw new AssertionError("unchanged old reader should fail on new writer");
        } catch (AvroTypeException expected) {
            if (!expected.getMessage().contains("shipment_no")) throw expected;
        }
        valid(read(old, bridge, historical), "shipment_no", true);
        valid(read(fresh, bridge, next), "shipment_no", true);
        valid(read(old, defaultOnly, historical), "shipment_id", false);
        System.out.println("PASS Avro: new/bridge readers keep 000021; unchanged old reader fails; default-only decode loses ID");
    }
}
