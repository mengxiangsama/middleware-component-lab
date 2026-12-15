-- KEYS[1]: cart key. ARGV: SKU, expected hold ID, absolute quantity[, expected revision].
-- Three arguments can only edit legacy ID|quantity values.
local sku, wanted, qty, expected = ARGV[1], ARGV[2], ARGV[3], ARGV[4]
local MAX_REVISION = 2147483647

local function valid_revision(value)
    return #value <= 10 and value:match('^[1-9]%d*$') and tonumber(value) <= MAX_REVISION
end

if #KEYS ~= 1 or (#ARGV ~= 3 and #ARGV ~= 4)
    or (expected and not valid_revision(expected))
    or #sku > 64 or not sku:match('^[%w_%-]+$')
    or #wanted > 64 or not wanted:match('^[%w_%-]+$')
    or #qty > 4 or not qty:match('^[1-9]%d*$') or tonumber(qty) > 1000 then
    return 'INVALID'
end
local current = redis.call('HGET', KEYS[1], sku)
if not current then
    return 'MISSING'
end
local id, old_qty, revision = current:match('^([%w_%-]+)|([1-9]%d*)|(%d+)$')
if not id then
    id, old_qty = current:match('^([%w_%-]+)|([1-9]%d*)$')
end
if not id or #id > 64 or #old_qty > 4 or tonumber(old_qty) > 1000
    or (revision and not valid_revision(revision)) then
    return 'BAD_VALUE'
end
if id ~= wanted then
    return 'STALE'
end
if (revision and not expected) or (expected and not revision) then
    return 'FORMAT_MISMATCH'
end
if revision and revision ~= expected then
    return 'VERSION_CONFLICT'
end
local next_value = wanted .. '|' .. qty
if revision then
    if tonumber(revision) == MAX_REVISION then
        return 'VERSION_LIMIT'
    end
    next_value = next_value .. '|' .. string.format('%.0f', tonumber(revision) + 1)
end
local deadline = redis.call('HPEXPIRETIME', KEYS[1], 'FIELDS', 1, sku)[1]
if not deadline or deadline == -2 then
    return 'MISSING'
elseif deadline == -1 then
    return 'NO_DEADLINE'
end
local absolute_ms = string.format('%.0f', deadline)
-- Detect missing privileges before performing the first write.
if not redis.acl_check_cmd('HSET', KEYS[1], sku, next_value)
    or not redis.acl_check_cmd('HPEXPIREAT', KEYS[1], absolute_ms, 'FIELDS', 1, sku) then
    return 'DENIED'
end
redis.call('HSET', KEYS[1], sku, next_value)
local expiry = redis.call('HPEXPIREAT', KEYS[1], absolute_ms, 'FIELDS', 1, sku)[1]
if expiry == 1 then
    return 'UPDATED'
elseif expiry == 2 then
    return 'MISSING'
end
return 'EXPIRY_ERROR'
