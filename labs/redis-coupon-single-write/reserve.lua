-- KEYS[1]: one activity/generation hash, pre-seeded with a "remaining" field.
-- ARGV: stable request id, canonical decimal quantity (demo: 1..1000000).
local function count(s)
    if type(s) ~= 'string' or #s > 7 or not string.match(s, '^%d+$') then
        return nil
    end
    local n = tonumber(s)
    if n > 1000000 or tostring(n) ~= s then return nil end
    return n
end

local request = ARGV[1]
local qty = count(ARGV[2])
if not request or #request > 64 or not string.match(request, '^[A-Za-z0-9_-]+$')
    or not qty or qty == 0 then
    return 'INVALID_REQUEST'
end
local key = KEYS[1]
if redis.call('TYPE', key).ok ~= 'hash' then return 'UNAVAILABLE' end
local field = 'request:' .. request
local original = redis.call('HGET', key, field)
if original then
    if not count(original) or original == '0' then return 'UNAVAILABLE' end
    if original ~= ARGV[2] then return 'CONFLICT' end
    return 'RESERVED'
end
local remaining = count(redis.call('HGET', key, 'remaining'))
if not remaining then return 'UNAVAILABLE' end
if remaining < qty then return 'SOLD_OUT' end

-- Last operation, sole mutation: quota and receipt belong to the same hash.
redis.call('HSET', key, 'remaining', tostring(remaining - qty), field, ARGV[2])
return 'RESERVED'
