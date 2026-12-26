package io.github.middlewarelab.avrodecimal;

import org.apache.avro.Conversions;
import org.apache.avro.LogicalTypes;
import org.apache.avro.Schema;
import org.apache.avro.generic.GenericData;
import org.apache.avro.generic.GenericDatumReader;
import org.apache.avro.generic.GenericRecord;
import org.apache.avro.io.DecoderFactory;

import java.io.IOException;
import java.math.BigDecimal;

/** One raw datum per message, with its actual writer schema supplied by the envelope layer. */
final class FeeReader {
    private static void requireContract(Schema schema) {
        if (schema.getType() != Schema.Type.RECORD
                || !"example.shipping.ShipmentFeeAdjusted".equals(schema.getFullName())
                || schema.getField("amount") == null) {
            throw new IllegalArgumentException("unexpected fee record");
        }
        for (String name : new String[]{"shipmentId", "currency"}) {
            if (schema.getField(name) == null || schema.getField(name).schema().getType() != Schema.Type.STRING)
                throw new IllegalArgumentException("expected text field " + name);
        }
        Schema amount = schema.getField("amount").schema();
        if (amount.getType() != Schema.Type.BYTES
                || !(amount.getLogicalType() instanceof LogicalTypes.Decimal decimal)
                || decimal.getPrecision() != 8 || decimal.getScale() != 2) {
            throw new IllegalArgumentException("expected decimal(8,2)");
        }
    }

    static GenericRecord read(byte[] message, Schema writer, Schema reader) throws IOException {
        requireContract(writer);
        requireContract(reader);
        var data = new GenericData();
        data.addLogicalTypeConversion(new Conversions.DecimalConversion());
        var decoder = DecoderFactory.get().binaryDecoder(message, null);
        var record = new GenericDatumReader<GenericRecord>(writer, reader, data).read(null, decoder);
        if (!decoder.isEnd() || !(record.get("amount") instanceof BigDecimal amount)
                || amount.precision() > 8 || amount.scale() != 2
                || record.get("shipmentId").toString().isBlank()
                || !"CNY".equals(record.get("currency").toString())) {
            throw new IllegalArgumentException("invalid CNY fee message");
        }
        return record;
    }
}
