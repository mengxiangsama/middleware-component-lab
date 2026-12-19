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
 * Fixed UTC windows aligned to the Unix epoch. A grant pays for one outbound attempt.
 * The policy publisher must provision rule v2:seconds:total:perShop and retain through.
 */
public final class QuoteQuota {
    public enum Result { ALLOW, SHOP_LIMIT, ACCOUNT_LIMIT }

    public record Decision(Result result, long retryAfterSeconds) {}

    private static final Pattern ID = Pattern.compile("[A-Za-z0-9_-]{1,64}");
    private static final String SCRIPT = loadScript();
    private final RScript scripts;
    private final List<Object> keys;
    private final int windowSeconds;
    private final int total;
    private final int perShop;

    public QuoteQuota(RedissonClient client, String accountId, int windowSeconds, int total, int perShop) {
        if (!ID.matcher(accountId).matches() || windowSeconds <= 0 || total <= 0 || perShop <= 0) {
            throw new IllegalArgumentException("Invalid quote quota");
        }
        this.scripts = client.getScript(StringCodec.INSTANCE);
        String tag = "{" + accountId + "}";
        this.keys = List.of("quote:fixed:" + tag, "quote:policy:" + tag);
        this.windowSeconds = windowSeconds;
        this.total = total;
        this.perShop = perShop;
    }

    /** On any store error, propagate the failure. The caller must not contact the supplier. */
    public Decision acquire(String verifiedShopId) {
        if (!ID.matcher(verifiedShopId).matches()) {
            throw new IllegalArgumentException("Invalid shop");
        }
        List<Long> reply = scripts.eval(RScript.Mode.READ_WRITE, SCRIPT, RScript.ReturnType.LIST,
                keys, verifiedShopId, windowSeconds, total, perShop);
        var result = switch (Math.toIntExact(reply.get(0))) {
            case 0 -> Result.ALLOW;
            case 1 -> Result.SHOP_LIMIT;
            case 2 -> Result.ACCOUNT_LIMIT;
            default -> throw new IllegalStateException("Unexpected quota response");
        };
        return new Decision(result, reply.get(1));
    }

    private static String loadScript() {
        try (var input = Objects.requireNonNull(QuoteQuota.class.getResourceAsStream("/quote-quota.lua"))) {
            return new String(input.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException ex) {
            throw new UncheckedIOException(ex);
        }
    }
}
