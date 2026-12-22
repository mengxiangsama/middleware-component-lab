package io.github.middlewarelab.redisson;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.redisson.api.RScript;
import org.redisson.api.RedissonClient;
import org.redisson.client.codec.StringCodec;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** Compare the real script with a small exhaustive contract, independent of its counters. */
class RollingReservationTest extends ValkeyFixture {
    private static final List<String> SHOPS = List.of("A", "B", "C", "D");
    private static final String RULE = "rolling2:60:5:3:A:2:B:1";
    private int histories;
    private int decisions;

    private static int count(String history, String shop) {
        return history.length() - history.replace(shop, "").length();
    }

    // Could both contracts still be completed, even if no current grant expires?
    private static boolean fits(String history) {
        if (SHOPS.stream().anyMatch(shop -> count(history, shop) > 3)) return false;
        int owedA = Math.max(0, 2 - count(history, "A"));
        int owedB = Math.max(0, 1 - count(history, "B"));
        return history.length() + owedA + owedB <= 5;
    }

    private static long micros(RedissonClient client) {
        return client.getScript(StringCodec.INSTANCE).eval(RScript.Mode.READ_WRITE,
                "local t=redis.call('TIME'); return t[1]*1000000+t[2]", RScript.ReturnType.LONG, List.of());
    }

    private void visit(String history, RedissonClient client, QuoteQuota quota) {
        if (!fits(history)) return;
        histories++;
        var policy = client.<String, String>getMap("quote:policy:{vendor}", StringCodec.INSTANCE);
        long start = micros(client);
        var grants = new StringBuilder().append(history.length()).append('|');
        for (int i = 0; i < history.length(); i++) {
            grants.append(start - 50_000_000L + i * 8_000_000L).append(':').append(history.charAt(i)).append(';');
        }
        var seed = Map.of("rule", RULE, "through", RULE, "grants", grants.toString(), "mirror", grants.toString());
        for (String shop : SHOPS) {
            policy.putAll(seed); // isolated fixture only, reset before each independent decision
            String label = history + " -> " + shop;
            var decision = quota.acquire(shop);
            decisions++;
            if (fits(history + shop)) {
                assertEquals(new QuoteQuota.Decision(QuoteQuota.Result.ALLOW, 0), decision, label);
                continue;
            }
            var reason = count(history, shop) == 3 ? QuoteQuota.Result.SHOP_LIMIT
                    : history.length() == 5 ? QuoteQuota.Result.ACCOUNT_LIMIT : QuoteQuota.Result.RESERVED_FOR_SHOP;
            assertEquals(reason, decision.result(), label);
            int skip = 1;
            while (!fits(history.substring(skip) + shop)) skip++;
            long seconds = 10L + (skip - 1) * 8L;
            long elapsed = micros(client) - start;
            assertTrue(elapsed >= 0 && elapsed < 10_000_000L, label);
            assertTrue(seconds - elapsed / 1_000_000L <= decision.retryAfterSeconds()
                    && decision.retryAfterSeconds() <= seconds, label);
            assertEquals(seed, policy.readAllMap(), label);
        }
        if (history.length() < 5) {
            for (String shop : SHOPS) visit(history + shop, client, quota);
        }
    }

    @Test
    @Timeout(60)
    void everyFeasibleOrderAndNextShop() {
        var client = connect(address);
        try {
            visit("", client, QuoteQuota.rollingReserved(client, "vendor", 60, 5, 3, Map.of("A", 2, "B", 1)));
            assertEquals(459, histories);
            assertEquals(4 * histories, decisions);
            System.out.println("PROTECTED exhaustive: histories=" + histories + " decisions=" + decisions);
        } finally {
            client.shutdown();
        }
    }
}
