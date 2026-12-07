import java.util.ServiceLoader;
import java.util.TreeMap;

public class Verify {
    public interface Carrier {
        String area();
        int shippingCents();
    }

    public static final class East implements Carrier {
        public String area() { return "east"; }
        public int shippingCents() { return 900; }
    }

    public static final class West implements Carrier {
        public String area() { return "west"; }
        public int shippingCents() { return 1500; }
    }

    public static void main(String[] args) {
        var fees = new TreeMap<String, Integer>();
        for (var carrier : ServiceLoader.load(Carrier.class)) {
            if (fees.putIfAbsent(carrier.area(), carrier.shippingCents()) != null) {
                throw new IllegalStateException("duplicate carrier area: " + carrier.area());
            }
        }
        if (!fees.keySet().equals(java.util.Set.of("east", "west"))) {
            throw new IllegalStateException("incomplete carrier discovery: " + fees);
        }
        System.out.println(fees);
    }
}
