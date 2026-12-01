package io.github.middlewarelab.apiversion;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/orders")
class OrderController {
    @GetMapping(path = "/{id}", version = "1.0")
    ResponseEntity<OrderV1> getV1(@PathVariable("id") long id) {
        return ResponseEntity.ok()
                .varyBy("API-Version")
                .body(new OrderV1(id, "PAID"));
    }

    @GetMapping(path = "/{id}", version = "2.0")
    ResponseEntity<OrderV2> getV2(@PathVariable("id") long id) {
        return ResponseEntity.ok()
                .varyBy("API-Version")
                .body(new OrderV2(id, new OrderState("PAID", "Paid")));
    }

    record OrderV1(long id, String status) {}

    record OrderV2(long id, OrderState state) {}

    record OrderState(String code, String label) {}
}
