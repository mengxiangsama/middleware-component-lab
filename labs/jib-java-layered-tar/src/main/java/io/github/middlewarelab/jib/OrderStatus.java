package io.github.middlewarelab.jib;

import com.google.gson.Gson;

public final class OrderStatus {
    private record Order(String orderId, String status) {}

    public static void main(String[] args) {
        System.out.println(new Gson().toJson(new Order("A-1001", "ready")));
    }
}
