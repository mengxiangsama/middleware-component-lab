package io.github.middlewarelab.redisson;

import org.redisson.api.RScript;
import org.redisson.api.RedissonClient;
import org.redisson.client.codec.StringCodec;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.util.List;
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
    private final Reservation reservation;

    private record Reservation(String shop, int permits) {}

    public QuoteQuota(RedissonClient client, String accountId, int windowSeconds, int total, int perShop) {
        this(client, accountId, windowSeconds, total, perShop, "/quote-quota.lua", null);
    }

    /** Fixed windows only. The named shop can also compete for the unreserved share. */
    public static QuoteQuota reserved(RedissonClient client, String accountId, int windowSeconds,
                                      int total, int perShop, String shop, int permits) {
        if (shop == null || !ID.matcher(shop).matches() || permits < 1 || permits > Math.min(perShop, total)) {
            throw new IllegalArgumentException("Invalid reserved shop or permit count");
        }
        return new QuoteQuota(client, accountId, windowSeconds, total, perShop, "/quote-quota.lua",
                new Reservation(shop, permits));
    }

    /** Small budgets only. Each decision inspects at most total grant records. */
    public static QuoteQuota rolling(RedissonClient client, String accountId, int windowSeconds,
                                     int total, int perShop) {
        if (windowSeconds > 3600 || total > 256 || perShop > total) {
            throw new IllegalArgumentException("Rolling window must be <= 3600s and perShop <= total <= 256");
        }
        return new QuoteQuota(client, accountId, windowSeconds, total, perShop, "/quote-rolling.lua", null);
    }

    private QuoteQuota(RedissonClient client, String accountId, int windowSeconds,
                       int total, int perShop, String resource, Reservation reservation) {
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
        this.reservation = reservation;
    }

    /** On any store error, propagate the failure. The caller must not contact the supplier. */
    public Decision acquire(String verifiedShopId) {
        if (!ID.matcher(verifiedShopId).matches()) {
            throw new IllegalArgumentException("Invalid shop");
        }
        Object[] args = reservation == null
                ? new Object[]{verifiedShopId, windowSeconds, total, perShop}
                : new Object[]{verifiedShopId, windowSeconds, total, perShop, reservation.shop(), reservation.permits()};
        List<Long> reply = scripts.eval(RScript.Mode.READ_WRITE, script, RScript.ReturnType.LIST,
                keys, args);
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
