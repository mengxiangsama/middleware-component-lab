import com.fasterxml.jackson.annotation.JsonInclude;
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.util.ArrayList;
import java.util.List;
import java.util.Properties;
import tools.jackson.databind.json.JsonMapper;

class PriceResponse {
    // This fixture uses a new response contract, not a replacement for an existing number field.
    record Card(String spuId, String priceState,
                @JsonInclude(JsonInclude.Include.ALWAYS) String displayPrice) {}

    static final JsonMapper JSON = JsonMapper.builder()
        .changeDefaultPropertyInclusion(v -> v.withValueInclusion(JsonInclude.Include.NON_NULL))
        .build();

    static void check(boolean actual, String description) {
        if (!actual) throw new AssertionError(description);
    }

    static Connection db() throws Exception {
        var p = new Properties();
        p.setProperty("user", "root");
        p.setProperty("password", System.getenv("LAB_JDBC_PASSWORD"));
        p.setProperty("sslMode", "VERIFY_CA");
        p.setProperty("trustCertificateKeyStoreUrl", System.getenv("LAB_JDBC_TRUST"));
        p.setProperty("trustCertificateKeyStoreType", "PKCS12");
        p.setProperty("trustCertificateKeyStorePassword", System.getenv("LAB_JDBC_TRUST_PASSWORD"));
        p.setProperty("connectTimeout", "2500");
        p.setProperty("socketTimeout", "8000");
        return DriverManager.getConnection(
            "jdbc:mysql://127.0.0.1:" + System.getenv("LAB_JDBC_PORT") + "/price_dto", p);
    }

    static List<Card> read(Connection c, String query) throws Exception {
        var cards = new ArrayList<Card>();
        try (var q = c.prepareStatement(query); var rows = q.executeQuery()) {
            while (rows.next()) {
                BigDecimal price = rows.getBigDecimal("display_price");
                cards.add(new Card(rows.getString("spu_id"),
                    price == null ? "UNPRICED" : "PRICED",
                    price == null ? null : price.toPlainString()));
            }
        }
        return cards;
    }

    static void expectJson(List<Card> cards, String... prices) {
        var rows = JSON.readTree(JSON.writeValueAsString(cards));
        check(rows.size() == prices.length, "wrong product count");
        for (int i = 0; i < prices.length; i++) {
            var row = rows.get(i);
            var price = row.get("displayPrice");
            check(row.get("spuId").stringValue().equals(Integer.toString(i + 1)), "wrong product");
            check(row.get("priceState").stringValue().equals(prices[i] == null ? "UNPRICED" : "PRICED"),
                  "wrong display state");
            check(price != null && (prices[i] == null ? price.isNull()
                  : price.isString() && prices[i].equals(price.stringValue())), "wrong price contract");
        }
    }

    public static void main(String[] args) throws Exception {
        String query = Files.readString(Path.of(args[0]));
        try (var reader = db(); var writer = db()) {
            check(reader.getMetaData().getDatabaseProductVersion().startsWith("8.0.46"), "server");
            check(reader.getMetaData().getDriverVersion().contains("8.4.0"), "driver");
            try (var q = reader.prepareStatement(query); var row = q.executeQuery()) {
                check(row.next() && row.next(), "fixture zero row");
                check(row.getDouble("display_price") == 0 && !row.wasNull(), "real zero");
                check(row.next() && row.getDouble("display_price") == 0 && row.wasNull(),
                      "primitive converts SQL NULL to the same 0");
            }
            expectJson(read(reader, query), "19.99", "0.00", null);
            writer.setAutoCommit(false);
            try (var q = writer.prepareStatement("""
                UPDATE sku SET mall_price=17.49, mall_status=TRUE, price_state='PUBLISHED',
                               price_version=price_version+1 WHERE id=301 AND price_version=0
                """)) {
                check(q.executeUpdate() == 1, "publish");
            }
            expectJson(read(reader, query), "19.99", "0.00", null);
            writer.commit();
            expectJson(read(reader, query), "19.99", "0.00", "17.49");
            try (var q = writer.prepareStatement("""
                UPDATE sku SET mall_status=FALSE, price_version=price_version+1
                WHERE id=301 AND price_version=1
                """)) {
                check(q.executeUpdate() == 1, "unlist");
            }
            writer.commit();
            expectJson(read(reader, query), "19.99", "0.00", null);
            System.out.println("Connector/J + Jackson: 19.99 / 0.00 / explicit JSON null; "
                + "primitive yields same zero; uncommitted publish still null, then 17.49, "
                + "then null after unlisting; published free item stays 0.00");
        }
    }
}
