public class Orders {
    public static void main(String[] args) {
        if (args.length != 1 || !("old".equals(args[0]) || "v2".equals(args[0]))) {
            throw new IllegalArgumentException("usage: java Orders.java old|v2");
        }
        var asText = "v2".equals(args[0]);
        var orders = new long[]{9007199254740992L, 9007199254740993L, Long.MAX_VALUE};
        var json = new StringBuilder("[");
        for (int i = 0; i < orders.length; i++) {
            if (i > 0) json.append(',');
            var id = Long.toString(orders[i]);
            // The exercise only interpolates canonical long decimal literals.
            json.append("{\"orderId\":").append(asText ? "\"" + id + "\"" : id)
                .append(",\"quantity\":").append(i + 1).append('}');
        }
        System.out.println(json.append(']'));
    }
}
