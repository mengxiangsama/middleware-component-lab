-- KEYS[1]: one activity/generation hash, pre-seeded with a "remaining_v2" field.
-- ARGV: stable request id, canonical decimal quantity (demo: 1..1000000), authenticated account ID.
local function count(s)
    if type(s) ~= 'string' or #s > 7 or not string.match(s, '^%d+$') then
        return nil
    end
    local n = tonumber(s)
    if n > 1000000 or tostring(n) ~= s then return nil end
    return n
end

local function valid_id(s)
    return type(s) == 'string' and #s <= 64 and string.match(s, '^[A-Za-z0-9_-]+$')
end

local request, account = ARGV[1], ARGV[3]
local qty = count(ARGV[2])
if #KEYS ~= 1 or #ARGV ~= 3 or not valid_id(request) or not valid_id(account)
    or not qty or qty == 0 then
    return 'INVALID_REQUEST'
end
local key = KEYS[1]
if redis.call('TYPE', key).ok ~= 'hash' then return 'UNAVAILABLE' end
if redis.call('HEXISTS', key, 'remaining') == 1 then return 'UNAVAILABLE' end
local value = redis.call('HGET', key, 'remaining_v2')
local frozen = value and string.match(value, '^frozen:(%d+)$')
local remaining = count(frozen or value)
if not remaining then return 'UNAVAILABLE' end
local field = 'request:' .. request
local original = redis.call('HGET', key, field)
if original then
    local owner, units = string.match(original, '^([^:]+):(%d+)$')
    if not valid_id(owner) or not count(units) or units == '0' then return 'UNAVAILABLE' end
    if owner ~= account or units ~= ARGV[2] then return 'CONFLICT' end
    return 'RESERVED'
end
if frozen then return 'FROZEN' end
if remaining < qty then return 'SOLD_OUT' end

-- No writes before this command. The account is opaque, including leading zeros.
redis.call('HSET', key, 'remaining_v2', tostring(remaining - qty), field, account .. ':' .. ARGV[2])
return 'RESERVED'
