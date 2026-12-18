-- KEYS[1] is dedicated to one supplier account. All counters share an expiry.
-- ARGV = trusted shop ID, window seconds, total limit, per-shop limit.
local key = KEYS[1]
local shop = 'shop:' .. ARGV[1]
local seconds, totalCap, shopCap = tonumber(ARGV[2]), tonumber(ARGV[3]), tonumber(ARGV[4])
local policy = table.concat(ARGV, ':', 2, 4)
-- KEYS[2] outlives the counter. A stale client must not set a higher
-- limit just because it is the first caller after the window rolled.
local meta = redis.call('HMGET', KEYS[2], 'rule', 'through')
local through = tonumber(meta[2])
if meta[1] ~= policy or not through or through < 0 or through % 1000 ~= 0 then
    return redis.error_reply('quota policy missing or different')
end
local stamp = redis.call('TIME')
local now = tonumber(stamp[1])
local reset = (now - now % seconds + seconds) * 1000
local expires = redis.call('PEXPIRETIME', key)
local total, used = 0, 0

if expires == -2 then
    if through > now * 1000 then
        return redis.error_reply('quota counters lost before reset')
    end
else
    -- A wrong type, missing expiry or mixed rollout must not create new capacity.
    local row = redis.call('HMGET', key, 'policy', 'total', shop)
    if through ~= reset or expires ~= reset or row[1] ~= policy then
        return redis.error_reply('quota policy or expiry mismatch')
    end
    total = tonumber(row[2])
    used = tonumber(row[3] or '0')
    if not total or not used or total < 1 or used < 0 or used > total
       or total > totalCap or used > shopCap or total % 1 ~= 0 or used % 1 ~= 0 then
        return redis.error_reply('invalid quota counters')
    end
end

-- ceil((reset - server time) / 1s) since reset is an exact second.
local wait = reset / 1000 - now
if used >= shopCap then return {1, wait} end
if total >= totalCap then return {2, wait} end

-- Record the deadline first. A script error after this point does not
-- roll back earlier writes. Missing counters then block until reset.
if expires == -2 then redis.call('HSET', KEYS[2], 'through', reset) end
redis.call('HSET', key, 'policy', policy, 'total', total + 1, shop, used + 1)
if expires == -2 and redis.call('PEXPIREAT', key, reset) ~= 1 then
    return redis.error_reply('quota expiry not installed')
end
return {0, 0}
