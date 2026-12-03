package io.github.middlewarelab.jsoup;

import org.jsoup.Jsoup;
import org.jsoup.nodes.Element;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.math.BigDecimal;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class SupplierCatalogTest {
    private static final URI PAGE_URI = URI.create("https://catalog.example/catalog/current.html");

    @Test
    void extractsOnlyCatalogCardsWithNormalizedNamesAndExactCnyPrices() throws IOException {
        List<SupplierCatalog.Product> products = importFixture();

        assertEquals(List.of("CRATE-42", "PAD-08"), products.stream().map(SupplierCatalog.Product::sku).toList());
        assertEquals(List.of("周转箱 & 分隔板", "防撞衬垫"),
                products.stream().map(SupplierCatalog.Product::name).toList());
        assertEquals(List.of(new BigDecimal("29.90"), new BigDecimal("8.05")),
                products.stream().map(SupplierCatalog.Product::priceYuan).toList());
        System.out.println("Catalog products: " + products.stream()
                .map(product -> product.sku() + " " + product.name() + " ¥" + product.priceYuan()).toList());
    }

    @Test
    void keepsOnlyAllowedDescriptionMarkupAndHttpsLinks() throws IOException {
        List<SupplierCatalog.Product> products = importFixture();
        Element description = Jsoup.parseBodyFragment(products.get(0).descriptionHtml()).body();

        assertEquals(List.of("p", "strong", "p", "a", "a"), description.select("*").stream()
                .filter(element -> element != description)
                .map(Element::normalName)
                .toList());
        assertEquals("常温配送", description.expectFirst("strong").text());
        assertTrue(description.text().contains("可叠放"));
        assertTrue(description.select("[class], [data-source], mark").isEmpty());
        var links = description.select("a");
        assertEquals("https://catalog.example/docs/crate-42", links.get(0).attr("href"));
        assertFalse(links.get(1).hasAttr("href"));
        assertEquals("旧版说明", links.get(1).text());
        assertEquals("小件", Jsoup.parseBodyFragment(products.get(1).descriptionHtml()).expectFirst("em").text());
        System.out.println("Clean description: " + description.html().replaceAll("\\s+", " "));
    }

    private List<SupplierCatalog.Product> importFixture() throws IOException {
        try (var html = getClass().getResourceAsStream("/supplier-catalog.html")) {
            return new SupplierCatalog().readProducts(new String(html.readAllBytes(), StandardCharsets.UTF_8), PAGE_URI);
        }
    }
}
