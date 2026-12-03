package io.github.middlewarelab.jsoup;

import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.jsoup.nodes.Element;
import org.jsoup.safety.Safelist;

import java.math.BigDecimal;
import java.net.URI;
import java.util.List;

public final class SupplierCatalog {
    private static final Safelist DESCRIPTION_MARKUP = Safelist.none()
            .addTags("p", "strong", "em", "a")
            .addAttributes("a", "href")
            .addProtocols("a", "href", "https");

    public List<Product> readProducts(String html, URI pageUri) {
        Document page = Jsoup.parse(html, pageUri.toString());
        return page.select("main#supplier-catalog article.product-card[data-sku]").stream()
                .map(card -> readProduct(card, pageUri))
                .toList();
    }

    private Product readProduct(Element card, URI pageUri) {
        String sku = card.attr("data-sku");
        String name = card.expectFirst(".product-name").text();
        BigDecimal priceYuan = new BigDecimal(card.attr("data-price-cny"));
        String description = Jsoup.clean(card.expectFirst(".description").html(),
                pageUri.toString(), DESCRIPTION_MARKUP, new Document.OutputSettings().prettyPrint(false));
        return new Product(sku, name, priceYuan, description);
    }

    public record Product(String sku, String name, BigDecimal priceYuan, String descriptionHtml) {
    }
}
