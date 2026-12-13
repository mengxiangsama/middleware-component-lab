import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Objects;

public class BoxListPricing {
    enum Status { SELLING, UPCOMING }
    enum Source { BASE, PUBLIC_PROMO, MEMBER_COUPON }

    // Immutable catalog facts; share these, not the personalized response.
    record Box(long id, Status status, BigDecimal base, BigDecimal promotion) {
        Box {
            Objects.requireNonNull(status);
            base = money(base);
            if (promotion != null) {
                promotion = money(promotion);
                if (promotion.compareTo(base) > 0) {
                    throw new IllegalArgumentException("public promotion exceeds base price");
                }
            }
        }
    }
    // This is the final price already calculated for an eligible coupon after
    // applying business policy, not the face value supplied by a browser.
    interface EligibleCouponPrices {
        Map<Long, BigDecimal> forMember(long memberId, List<Long> boxIds);
    }
    record PriceView(long id, Status status, BigDecimal basePrice, BigDecimal publicPrice,
                     BigDecimal effectivePrice, Source priceSource) {
        String displayPrice() {
            return effectivePrice.toPlainString();
        }
    }

    static List<PriceView> list(List<Box> boxes, Long authenticatedMemberId,
                                EligibleCouponPrices coupons) {
        // Missing map key means no eligible coupon. A failed lookup is not an
        // empty map; propagate it rather than reporting "no eligible coupon".
        var memberPrices = authenticatedMemberId == null ? Map.<Long, BigDecimal>of()
                : Map.copyOf(coupons.forMember(authenticatedMemberId,
                        boxes.stream().map(Box::id).toList()));
        return boxes.stream().map(box -> view(box, memberPrices.get(box.id())))
                .sorted(Comparator.comparingInt((PriceView v) -> v.status() == Status.SELLING ? 0 : 1)
                        .thenComparing(PriceView::effectivePrice).thenComparingLong(PriceView::id))
                .toList();
    }

    static PriceView view(Box box, BigDecimal couponQuote) {
        var publicPrice = box.promotion() == null ? box.base() : box.promotion();
        var eligible = couponQuote == null ? null : money(couponQuote);
        boolean better = eligible != null && eligible.compareTo(publicPrice) < 0;
        var source = better ? Source.MEMBER_COUPON
                : box.promotion() == null ? Source.BASE : Source.PUBLIC_PROMO;
        return new PriceView(box.id(), box.status(), box.base(), publicPrice,
                better ? eligible : publicPrice, source);
    }

    static BigDecimal money(BigDecimal amount) {
        if (amount.signum() < 0) throw new IllegalArgumentException("negative price");
        return amount.setScale(2, RoundingMode.UNNECESSARY);
    }
    static BigDecimal amount(String value) {
        return new BigDecimal(value);
    }
    static void equal(Object actual, Object expected) {
        if (!Objects.equals(actual, expected)) {
            throw new AssertionError("expected " + expected + ", got " + actual);
        }
    }
    static PriceView get(List<PriceView> list, long id) {
        return list.stream().filter(v -> v.id() == id).findFirst().orElseThrow();
    }
    static List<Long> ids(List<PriceView> list) {
        return list.stream().map(PriceView::id).toList();
    }
    static void checkPrice(PriceView view, String base, String publicly, String shown, Source source) {
        equal(view.basePrice(), amount(base));
        equal(view.publicPrice(), amount(publicly));
        equal(view.effectivePrice(), amount(shown));
        equal(view.displayPrice(), shown);
        equal(view.priceSource(), source);
    }
    static void expectFailure(Class<? extends RuntimeException> kind, Runnable action) {
        try {
            action.run();
        } catch (RuntimeException e) {
            if (kind.isInstance(e)) return;
            throw e;
        }
        throw new AssertionError("expected " + kind.getSimpleName());
    }

    public static void main(String[] args) {
        var catalog = List.of(
                new Box(21, Status.SELLING, amount("10.0"), null),
                new Box(41, Status.UPCOMING, amount("1.00"), null),
                new Box(11, Status.SELLING, amount("15"), amount("10.50")),
                new Box(31, Status.SELLING, amount("10.00"), null));
        // Negative control: non-null ZERO selected for a guest while sorting by public price.
        var oldGuestField = BigDecimal.ZERO;
        var oldPublicSortPrice = catalog.get(2).promotion();
        equal(oldGuestField.toPlainString(), "0");
        equal(oldPublicSortPrice.toPlainString(), "10.50");
        System.out.println("old guest: display=" + oldGuestField + " sort=" + oldPublicSortPrice);

        List<Long> lookups = new ArrayList<>();
        EligibleCouponPrices fixture = (who, batch) -> {
            equal(batch.stream().sorted().toList(), List.of(11L, 21L, 31L, 41L));
            lookups.add(who);
            return switch (Math.toIntExact(who)) {
                case 101 -> Map.of(11L, amount("9"), 21L, amount("12"), 31L, amount("10"));
                case 102 -> Map.of(11L, amount("0"));
                case 103 -> Map.of();
                default -> throw new AssertionError("wrong member: " + who);
            };
        };
        var guest = list(catalog, null, fixture);
        equal(lookups, List.of());
        checkPrice(get(guest, 11), "15.00", "10.50", "10.50", Source.PUBLIC_PROMO);
        checkPrice(get(guest, 21), "10.00", "10.00", "10.00", Source.BASE);
        equal(ids(guest), List.of(21L, 31L, 11L, 41L));
        var member = list(catalog, 101L, fixture);
        checkPrice(get(member, 11), "15.00", "10.50", "9.00", Source.MEMBER_COUPON);
        checkPrice(get(member, 21), "10.00", "10.00", "10.00", Source.BASE); // worse
        checkPrice(get(member, 31), "10.00", "10.00", "10.00", Source.BASE); // tied
        equal(ids(member), List.of(11L, 21L, 31L, 41L));
        var free = list(catalog, 102L, fixture);
        checkPrice(get(free, 11), "15.00", "10.50", "0.00", Source.MEMBER_COUPON);
        equal(ids(free), ids(member));
        equal(list(catalog, 103L, fixture), guest);
        equal(list(catalog.reversed(), null, fixture), guest); // logout; tie order remains stable
        equal(list(catalog, 101L, fixture), member); // revisit after another member and guest
        equal(lookups, List.of(101L, 102L, 103L, 101L));
        expectFailure(IllegalStateException.class, () -> list(catalog, 101L,
                (who, batch) -> { throw new IllegalStateException("coupon lookup unavailable"); }));
        expectFailure(IllegalArgumentException.class,
                () -> list(catalog, 101L, (who, batch) -> Map.of(11L, amount("-0.01"))));
        expectFailure(ArithmeticException.class,
                () -> list(catalog, 101L, (who, batch) -> Map.of(11L, amount("9.001"))));

        System.out.printf("guest=%s %s, member=%s %s, free=%s %s%n",
                get(guest, 11).displayPrice(), ids(guest), get(member, 11).displayPrice(),
                ids(member), get(free, 11).displayPrice(), ids(free));
        System.out.println("PASS no-coupon, login/logout, stable ties and invalid/failing quote");
    }
}
