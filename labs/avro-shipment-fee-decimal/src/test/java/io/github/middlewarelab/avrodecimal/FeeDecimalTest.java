package io.github.middlewarelab.avrodecimal;

import org.apache.avro.AvroTypeException;
import org.apache.avro.Conversions;
import org.apache.avro.Schema;
import org.apache.avro.generic.GenericData;
import org.apache.avro.generic.GenericDatumReader;
import org.apache.avro.generic.GenericDatumWriter;
import org.apache.avro.generic.GenericRecord;
import org.apache.avro.io.DecoderFactory;
import org.apache.avro.io.EncoderFactory;
import org.junit.jupiter.api.Test;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.math.BigDecimal;
import java.util.Objects;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class FeeDecimalTest {
    @Test
    void roundTripsChargeAndCreditWithTwoDecimalPlaces() throws IOException {
        Schema schema = loadSchema();
        GenericData data = decimalModel();
        assertEquals(new BigDecimal("138.40"), roundTrip(schema, data, new BigDecimal("138.40")));
        assertEquals(new BigDecimal("-12.30"), roundTrip(schema, data, new BigDecimal("-12.30")));
        assertEquals(new BigDecimal("0.00"), roundTrip(schema, data, new BigDecimal("0.00")));
        System.out.println("Avro round trip amounts: 138.40, -12.30, 0.00");
    }

    @Test
    void rejectsFractionalCentsAndValuesAboveTheSchemaPrecision() throws IOException {
        Schema schema = loadSchema();
        GenericData data = decimalModel();
        assertThrows(AvroTypeException.class, () -> encode(schema, data, new BigDecimal("49.999")));
        assertThrows(AvroTypeException.class, () -> encode(schema, data, new BigDecimal("1000000.00")));
        System.out.println("Avro rejected 49.999 and 1000000.00 through the real writer");
    }

    @Test
    void refusesScaleDriftBeforeReconciliation() throws IOException {
        var current = loadSchema();
        var three = contract(8, 3);
        var wide = contract(9, 2);
        var data = decimalModel();
        byte[] event = encode(three, data, new BigDecimal("138.400"));
        var unchecked = new GenericDatumReader<GenericRecord>(three, current, data)
                .read(null, DecoderFactory.get().binaryDecoder(event, null));
        assertEquals(new BigDecimal("1384.00"), unchecked.get("amount"));
        assertThrows(IllegalArgumentException.class, () -> FeeReader.read(event, three, current));
        assertThrows(IllegalArgumentException.class, () -> FeeReader.read(event, three, three));

        byte[] valid = encode(current, data, new BigDecimal("138.40"));
        assertThrows(IllegalArgumentException.class, () -> FeeReader.read(valid, current, three));
        byte[] wider = encode(wide, data, new BigDecimal("138.40"));
        assertThrows(IllegalArgumentException.class, () -> FeeReader.read(wider, wide, current));
        byte[] usd = encode(current, data, new BigDecimal("138.40"), "USD", "S-101");
        assertThrows(IllegalArgumentException.class, () -> FeeReader.read(usd, current, current));
        byte[] blank = encode(current, data, BigDecimal.ZERO, "CNY", " ");
        assertThrows(IllegalArgumentException.class, () -> FeeReader.read(blank, current, current));
        byte[] extra = java.util.Arrays.copyOf(valid, valid.length + 1);
        assertThrows(IllegalArgumentException.class, () -> FeeReader.read(extra, current, current));
        assertEquals(new BigDecimal("138.40"), FeeReader.read(valid, current, current).get("amount"));
        System.out.println("unchecked 138.400 -> 1384.00; scale, precision and trailing byte blocked; corrected 138.40");
    }

    private static Schema contract(int precision, int scale) throws IOException {
        var original = loadSchema();
        var fields = original.getFields().stream().map(field -> {
            Schema type = field.schema();
            if (field.name().equals("amount")) {
                type = org.apache.avro.LogicalTypes.decimal(precision, scale)
                        .addToSchema(Schema.create(Schema.Type.BYTES));
            }
            return new Schema.Field(field.name(), type);
        }).toList();
        return Schema.createRecord(original.getName(), null, original.getNamespace(), false, fields);
    }

    private static BigDecimal roundTrip(Schema schema, GenericData data, BigDecimal amount) throws IOException {
        byte[] bytes = encode(schema, data, amount);
        GenericRecord record = FeeReader.read(bytes, schema, schema);
        assertEquals("S-101", record.get("shipmentId").toString());
        assertEquals("CNY", record.get("currency").toString());
        return (BigDecimal) record.get("amount");
    }

    private static byte[] encode(Schema schema, GenericData data, BigDecimal amount) throws IOException {
        return encode(schema, data, amount, "CNY", "S-101");
    }

    private static byte[] encode(Schema schema, GenericData data, BigDecimal amount,
                                 String currency, String shipment) throws IOException {
        var record = new GenericData.Record(schema);
        record.put("shipmentId", shipment);
        record.put("currency", currency);
        record.put("amount", amount);
        var output = new ByteArrayOutputStream();
        var encoder = EncoderFactory.get().binaryEncoder(output, null);
        new GenericDatumWriter<GenericRecord>(schema, data).write(record, encoder);
        encoder.flush();
        return output.toByteArray();
    }

    private static Schema loadSchema() throws IOException {
        try (var source = Objects.requireNonNull(FeeDecimalTest.class.getResourceAsStream("/shipment-fee.avsc"))) {
            return new Schema.Parser().parse(source);
        }
    }

    private static GenericData decimalModel() {
        var data = new GenericData();
        data.addLogicalTypeConversion(new Conversions.DecimalConversion());
        return data;
    }
}
