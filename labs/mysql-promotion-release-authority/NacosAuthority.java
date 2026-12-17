// Loopback integration: read committed authority at the beginning of each render.
import java.math.BigDecimal;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.SQLException;
import java.time.Duration;
import java.util.Arrays;
import tools.jackson.databind.json.JsonMapper;

public final class NacosAuthority {
    record Candidate(long revision, byte[] body) {}

    static Candidate fetch(String base, String id) throws Exception {
        if (!id.matches("[a-z.-]+")) throw new IllegalArgumentException("unexpected config key");
        var uri = URI.create(base + "/nacos/v3/client/cs/config?namespaceId=public&groupName=PROMOTION_ID&dataId=" + id);
        var request = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(4)).GET().build();
        var response = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build()
                .send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        var root = JsonMapper.shared().readTree(response.body());
        var data = root.path("data");
        if (response.statusCode() != 200 || root.path("code").asInt(-1) != 0
                || !data.path("success").asBoolean(false) || !data.path("content").isString()) return null;
        String content = data.path("content").asString();
        int lf = content.indexOf('\n');
        if (lf < 0 || !content.substring(0, lf).matches("revision=[1-9][0-9]*")) return null;
        return new Candidate(Long.parseLong(content.substring(9, lf)),
                content.substring(lf + 1).getBytes(StandardCharsets.UTF_8));
    }

    static String render(Connection conn, String base, String key, String scope) throws Exception {
        ReleaseCheck.Approved approved;
        try {
            approved = ReleaseCheck.read(conn, scope, false);
        } catch (SQLException failed) {
            return "WITHHELD";
        }
        if (approved == null || !Arrays.equals(approved.hash(), ReleaseCheck.sha(approved.body())))
            return "WITHHELD";
        Candidate remote;
        try {
            remote = fetch(base, key);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw interrupted;
        } catch (Exception rejected) {
            remote = null; // No valid transport candidate; use independently verified approved content.
        }
        boolean matches = remote != null && remote.revision() == approved.revision()
                && Arrays.equals(approved.hash(), ReleaseCheck.sha(remote.body()));
        var content = matches ? remote.body() : approved.body();
        var notices = ReleaseCheck.validate(content).render(new Verify.Notice("10:00", "20:00",
                new BigDecimal("1234.50"), new BigDecimal("12.34")));
        ReleaseCheck.check(notices.get("banner").equals(notices.get("detail")), "mixed template bundle");
        return (matches ? "NACOS_MATCH" : "MYSQL") + " v" + approved.revision() + " " + notices.get("banner");
    }

    public static void main(String[] args) throws Exception {
        try (var c = StockCheckout.connect(ReleaseCheck.DB)) {
            if (args[0].equals("approve")) {
                long rev = Long.parseLong(args[1]);
                System.out.println(ReleaseCheck.publish(c, rev, ReleaseCheck.bundle("v" + rev)));
            } else {
                if (args[0].equals("db-down")) c.close();
                System.out.println(render(c, args[1], args[2], args[3]));
            }
        }
    }
}
