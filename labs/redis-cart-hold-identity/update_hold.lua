-- KEYS[1]: cart key; ARGV: SKU, expected hold ID, new absolute quantity.
local sku, wanted, qty = ARGV[1], ARGV[2], ARGV[3]
if #KEYS ~= 1 or #ARGV ~= 3
    or #sku > 64 or not sku:match('^[%w_%-]+$')
    or #wanted > 64 or not wanted:match('^[%w_%-]+$')
    or #qty > 4 or not qty:match('^[1-9]%d*$') or tonumber(qty) > 1000 then
    return 'INVALID'
end
local current = redis.call('HGET', KEYS[1], sku)
if not current then
    return 'MISSING'
end
local id, old_qty = current:match('^([%w_%-]+)|([1-9]%d*)$')
if not id or #old_qty > 4 or tonumber(old_qty) > 1000 then
    return 'BAD_VALUE'
end
if id ~= wanted then
    return 'STALE'
end
local deadline = redis.call('HPEXPIRETIME', KEYS[1], 'FIELDS', 1, sku)[1]
if not deadline or deadline == -2 then
    return 'MISSING'
elseif deadline == -1 then
    return 'NO_DEADLINE'
end
local absolute_ms = string.format('%.0f', deadline)
-- Detect missing privileges before performing the first write.
if not redis.acl_check_cmd('HSET', KEYS[1], sku, wanted .. '|' .. qty)
    or not redis.acl_check_cmd('HPEXPIREAT', KEYS[1], absolute_ms, 'FIELDS', 1, sku) then
    return 'DENIED'
end
redis.call('HSET', KEYS[1], sku, wanted .. '|' .. qty)
local expiry = redis.call('HPEXPIREAT', KEYS[1], absolute_ms, 'FIELDS', 1, sku)[1]
if expiry == 1 then
    return 'UPDATED'
elseif expiry == 2 then
    return 'MISSING'
end
return 'EXPIRY_ERROR'
