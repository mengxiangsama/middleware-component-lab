package io.github.middlewarelab.jtemail;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentEmailRendererTest {
    @Test
    void rendersTheCompiledShipmentTemplateAndEscapesBothHtmlContexts() {
        var notice = new ShipmentNotice(42, "A&B <北仓> \"Liu\"", 2);

        var html = new ShipmentEmailRenderer().render(notice);

        assertTrue(html.contains("<h1>运单 42 已发货</h1>"), html);
        assertTrue(html.contains("<p>包裹数量 2</p>"), html);
        assertTrue(html.contains(">收件人 A&amp;B &lt;北仓&gt; \"Liu\"</p>"), html);
        assertTrue(html.contains("data-recipient=\"A&amp;B &lt;北仓> &#34;Liu&#34;\""), html);
        assertFalse(html.contains("A&B <北仓>"), html);
        System.out.println(html);
    }
}
