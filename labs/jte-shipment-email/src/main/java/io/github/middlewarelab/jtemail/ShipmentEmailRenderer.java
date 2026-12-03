package io.github.middlewarelab.jtemail;

import gg.jte.ContentType;
import gg.jte.TemplateEngine;
import gg.jte.output.StringOutput;

public class ShipmentEmailRenderer {
    private final TemplateEngine templates = TemplateEngine.createPrecompiled(ContentType.Html);

    public String render(ShipmentNotice notice) {
        var output = new StringOutput();
        templates.render("shipment-ready.jte", notice, output);
        return output.toString();
    }
}
