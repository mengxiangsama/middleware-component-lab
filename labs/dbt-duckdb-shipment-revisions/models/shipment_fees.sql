{{ config(materialized='incremental', incremental_strategy='merge', unique_key='shipment_id') }}

with latest_in_batch as (
    select shipment_id, revision, amount_cents
    from {{ source('warehouse_raw', 'shipment_batch') }}
    qualify row_number() over (
        partition by shipment_id
        order by revision desc
    ) = 1
)

select incoming.shipment_id, incoming.revision, incoming.amount_cents
from latest_in_batch as incoming
{% if is_incremental() %}
left join {{ this }} as existing
    on existing.shipment_id = incoming.shipment_id
where existing.shipment_id is null or incoming.revision > existing.revision
{% endif %}
