-- Management only. Seal this generation and return its remaining quota.
if #KEYS ~= 1 or #ARGV ~= 0 then return 'INVALID_REQUEST' end
local key = KEYS[1]
if redis.call('TYPE', key).ok ~= 'hash' or redis.call('HEXISTS', key, 'remaining') == 1 then
    return 'UNAVAILABLE'
end
local value = redis.call('HGET', key, 'remaining_v2')
if not value then return 'UNAVAILABLE' end
local frozen = string.match(value, '^frozen:(%d+)$')
local units = frozen or value
if #units > 7 or not string.match(units, '^%d+$') or tostring(tonumber(units)) ~= units
    or tonumber(units) > 1000000 then return 'UNAVAILABLE' end
if not frozen then
    redis.call('HSET', key, 'remaining_v2', 'frozen:' .. units)
end
return 'FROZEN:' .. units
