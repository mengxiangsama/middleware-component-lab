-- KEYS[1]: one SKU hash in a new namespace for the finite-TTL policy.
-- ARGV: mode, token or '', version, listed, units, optional fill TTL in milliseconds.
local key = KEYS[1]
local action, token, version, listed, units, ttl = unpack(ARGV)
ttl = ttl or '30000'
local row = redis.call('HMGET', key, 'token', 'revision', 'listed', 'units', 'floor')
local held_token, current, prior_listed, prior_units, floor = unpack(row)

-- Redis Lua numbers cannot distinguish adjacent BIGINT values above 2^53.
local function less(a, b)
    return #a < #b or (#a == #b and a < b)
end
local function unsigned(value, max)
    return value and (value == '0' or string.match(value, '^[1-9]%d*$'))
           and not less(max, value)
end

if action == 'begin' then
    if current then return {'HIT', current, prior_listed, prior_units} end
    if held_token then return {'LOAD', held_token} end
    if not token or token == '' then return {'INVALID'} end
    redis.call('HSET', key, 'token', token)
    redis.call('EXPIRE', key, 30) -- limits lifetime of incomplete markers only
    return {'LOAD', token}
end

if (action ~= 'event' and action ~= 'fill')
   or not unsigned(version, '18446744073709551615') or version == '0'
   or (listed ~= '0' and listed ~= '1')
   or not unsigned(units, '4294967295') then return {'INVALID'} end

if action == 'event' and not current then
    -- Events do not repopulate an empty cache, even when delayed.
    if not held_token then return {'COLD'} end
    if not floor or less(floor, version) then redis.call('HSET', key, 'floor', version) end
    return {'FENCED'}
end

if action == 'fill' then
    if not unsigned(ttl, '300000') or ttl == '0' then return {'INVALID'} end
    if not held_token or held_token ~= token then return {'TOKEN_LOST'} end
    if floor and less(version, floor) then return {'STALE'} end
end
if current then
    if less(version, current) then return {'STALE'} end
    if version == current then
        if listed == prior_listed and units == prior_units then return {'DUPLICATE'} end
        return {'CONFLICT'}
    end
end
redis.call('HSET', key, 'revision', version, 'listed', listed, 'units', units)
if action == 'fill' then
    redis.call('HDEL', key, 'token', 'floor')
    redis.call('PEXPIRE', key, ttl) -- Only a successful primary read starts a new deadline.
end
-- HSET preserves the existing deadline. Do not renew it on event or cache hit.
return {'APPLIED'}
