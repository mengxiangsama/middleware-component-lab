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

    private static BigDecimal roundTrip(Schema schema, GenericData data, BigDecimal amount) throws IOException {
        byte[] bytes = encode(schema, data, amount);
        var reader = new GenericDatumReader<GenericRecord>(schema, schema, data);
        var decoder = DecoderFactory.get().binaryDecoder(bytes, null);
        GenericRecord record = reader.read(null, decoder);
        assertEquals("S-101", record.get("shipmentId").toString());
        assertEquals("CNY", record.get("currency").toString());
        return (BigDecimal) record.get("amount");
    }

    private static byte[] encode(Schema schema, GenericData data, BigDecimal amount) throws IOException {
        var record = new GenericData.Record(schema);
        record.put("shipmentId", "S-101");
        record.put("currency", "CNY");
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
