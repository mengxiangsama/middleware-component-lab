package io.github.middlewarelab.redisson;

import org.redisson.api.RScript;
import org.redisson.api.RedissonClient;
import org.redisson.client.codec.StringCodec;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.Objects;
import java.util.regex.Pattern;

/**
 * A grant pays for one outbound attempt. The constructor uses fixed UTC windows.
 * Both reserved and rolling factories require their own explicitly provisioned policy.
 */
public final class QuoteQuota {
    public enum Result { ALLOW, SHOP_LIMIT, ACCOUNT_LIMIT, RESERVED_FOR_SHOP }

    public record Decision(Result result, long retryAfterSeconds) {}

    private static final Pattern ID = Pattern.compile("[A-Za-z0-9_-]{1,64}");
    private final String script;
    private final RScript scripts;
    private final List<Object> keys;
    private final int windowSeconds;
    private final int total;
    private final int perShop;
    private final List<Object> reservations;

    public QuoteQuota(RedissonClient client, String accountId, int windowSeconds, int total, int perShop) {
        this(client, accountId, windowSeconds, total, perShop, "/quote-quota.lua", List.of());
    }

    /** Fixed windows only. The named shop can also compete for the unreserved share. */
    public static QuoteQuota reserved(RedissonClient client, String accountId, int windowSeconds,
                                      int total, int perShop, String shop, int permits) {
        if (shop == null || !ID.matcher(shop).matches() || permits < 1 || permits > Math.min(perShop, total)) {
            throw new IllegalArgumentException("Invalid reserved shop or permit count");
        }
        return new QuoteQuota(client, accountId, windowSeconds, total, perShop, "/quote-quota.lua",
                List.of(shop, permits));
    }

    /** Small budgets only. Each decision inspects at most total grant records. */
    public static QuoteQuota rolling(RedissonClient client, String accountId, int windowSeconds,
                                     int total, int perShop) {
        return rollingPolicy(client, accountId, windowSeconds, total, perShop, Map.of());
    }

    /** Preserve unused attempts for each named shop, leaving at least one shared permit. */
    public static QuoteQuota rollingReserved(RedissonClient client, String accountId, int windowSeconds,
                                             int total, int perShop, Map<String, Integer> minimums) {
        if (minimums == null || minimums.isEmpty()) {
            throw new IllegalArgumentException("At least one shop must have a reservation");
        }
        return rollingPolicy(client, accountId, windowSeconds, total, perShop, minimums);
    }

    private static QuoteQuota rollingPolicy(RedissonClient client, String accountId, int windowSeconds,
                                            int total, int perShop, Map<String, Integer> minimums) {
        if (windowSeconds > 3600 || total > 256 || perShop > total) {
            throw new IllegalArgumentException("Rolling window must be <= 3600s and perShop <= total <= 256");
        }
        // Copy in canonical ASCII order so independent gateways publish the same rule.
        var ordered = new TreeMap<String, Integer>();
        int shared = total;
        for (var entry : minimums.entrySet()) {
            String shop = entry.getKey();
            Integer count = entry.getValue();
            if (shop == null || !ID.matcher(shop).matches() || count == null || count < 1
                    || count > perShop || count >= shared || ordered.put(shop, count) != null) {
                throw new IllegalArgumentException("Invalid rolling reservation or no shared capacity");
            }
            shared -= count;
        }
        var args = new ArrayList<Object>();
        ordered.forEach((shop, count) -> {
            args.add(shop);
            args.add(count);
        });
        return new QuoteQuota(client, accountId, windowSeconds, total, perShop,
                "/quote-rolling.lua", args);
    }

    private QuoteQuota(RedissonClient client, String accountId, int windowSeconds,
                       int total, int perShop, String resource, List<Object> reservations) {
        if (!ID.matcher(accountId).matches() || windowSeconds <= 0 || total <= 0 || perShop <= 0) {
            throw new IllegalArgumentException("Invalid quote quota");
        }
        this.script = loadScript(resource);
        this.scripts = client.getScript(StringCodec.INSTANCE);
        String tag = "{" + accountId + "}";
        this.keys = List.of("quote:fixed:" + tag, "quote:policy:" + tag);
        this.windowSeconds = windowSeconds;
        this.total = total;
        this.perShop = perShop;
        this.reservations = List.copyOf(reservations);
    }

    /** On any store error, propagate the failure. The caller must not contact the supplier. */
    public Decision acquire(String verifiedShopId) {
        if (!ID.matcher(verifiedShopId).matches()) {
            throw new IllegalArgumentException("Invalid shop");
        }
        var args = new ArrayList<Object>(4 + reservations.size());
        args.add(verifiedShopId);
        args.add(windowSeconds);
        args.add(total);
        args.add(perShop);
        args.addAll(reservations);
        List<Long> reply = scripts.eval(RScript.Mode.READ_WRITE, script, RScript.ReturnType.LIST,
                keys, args.toArray());
        var result = switch (Math.toIntExact(reply.get(0))) {
            case 0 -> Result.ALLOW;
            case 1 -> Result.SHOP_LIMIT;
            case 2 -> Result.ACCOUNT_LIMIT;
            case 3 -> Result.RESERVED_FOR_SHOP;
            default -> throw new IllegalStateException("Unexpected quota response");
        };
        return new Decision(result, reply.get(1));
    }

    private static String loadScript(String resource) {
        try (var input = Objects.requireNonNull(QuoteQuota.class.getResourceAsStream(resource))) {
            return new String(input.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException ex) {
            throw new UncheckedIOException(ex);
        }
    }
}
