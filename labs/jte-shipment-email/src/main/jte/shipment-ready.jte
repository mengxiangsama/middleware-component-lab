@import io.github.middlewarelab.jtemail.ShipmentNotice
@param ShipmentNotice notice

<article>
    <h1>运单 ${notice.shipmentId()} 已发货</h1>
    <p data-recipient="${notice.recipientName()}">收件人 ${notice.recipientName()}</p>
    <p>包裹数量 ${notice.parcelCount()}</p>
</article>
