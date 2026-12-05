import java.io.ByteArrayOutputStream;
import org.apache.avro.*;
import org.apache.avro.generic.*;
import org.apache.avro.io.*;

class Verify {
    static Schema schema(boolean newWriter, String defaultSymbol) {
        var more = newWriter ? ",\"CUSTOMS_HOLD\"" : "";
        var fallback = defaultSymbol == null ? "" : ",\"default\":\"" + defaultSymbol + "\"";
        return new Schema.Parser().parse("""
          {"type":"record","name":"ShipmentUpdate","namespace":"lab.avro",
           "fields":[{"name":"shipmentId","type":"string"},
                     {"name":"status","type":{"type":"enum","name":"ShipmentStatus",
                     "symbols":["UNKNOWN","READY","SHIPPED"%s]%s}}]}
          """.formatted(more, fallback));
    }
    static byte[] write(Schema schema, String id, String symbol) throws Exception {
        var record = new GenericData.Record(schema);
        record.put("shipmentId", id);
        record.put("status", new GenericData.EnumSymbol(schema.getField("status").schema(), symbol));
        var out = new ByteArrayOutputStream();
        var enc = EncoderFactory.get().binaryEncoder(out, null);
        new GenericDatumWriter<GenericRecord>(schema).write(record, enc);
        enc.flush();
        return out.toByteArray();
    }
    static GenericRecord read(Schema writer, Schema target, byte[] bytes) throws Exception {
        return new GenericDatumReader<GenericRecord>(writer, target)
                .read(null, DecoderFactory.get().binaryDecoder(bytes, null));
    }
    static String disposition(GenericRecord record) {
        return switch(record.get("status").toString()) {
            case "READY" -> "await-dispatch";
            case "SHIPPED" -> "notify-shipped";
            default -> "needs-review";
        };
    }
    static void eq(Object got,Object expected) {
        if(!got.equals(expected)) throw new AssertionError("expected "+expected+", got "+got);
    }
    public static void main(String[] unused) throws Exception {
        Schema newWriter = schema(true,null);
        Schema oldStrict = schema(false,null);
        Schema oldSafe = schema(false,"UNKNOWN");
        byte[] shipment = write(newWriter,"000123-1","CUSTOMS_HOLD");
        try {
            read(newWriter,oldStrict,shipment);
            throw new AssertionError("old reader must reject an unfamiliar enum with no default");
        } catch(AvroTypeException expected) {}
        var review = read(newWriter,oldSafe,shipment);
        eq(review.get("shipmentId").toString(),"000123-1");
        eq(review.get("status").toString(),"UNKNOWN");
        eq(disposition(review),"needs-review");
        var original = read(newWriter,newWriter,shipment);
        eq(original.get("status").toString(),"CUSTOMS_HOLD");
        var shipped = read(newWriter,oldSafe,write(newWriter,"000124-1","SHIPPED"));
        eq(disposition(shipped),"notify-shipped");
        var unsafe = read(newWriter,schema(false,"SHIPPED"),shipment);
        eq(disposition(unsafe),"notify-shipped");
        System.out.println("new status: strict reader rejects, UNKNOWN routes to review, SHIPPED default falsely notifies");
        System.out.println("known SHIPPED preserved, original CUSTOMS_HOLD and reference recoverable with writer schema");
    }
}
