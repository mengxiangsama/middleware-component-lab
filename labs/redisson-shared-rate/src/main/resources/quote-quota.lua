-- KEYS[1] is the expiring hash for one account, KEYS[2] its durable policy.
-- ARGV = trusted shop ID, window seconds, total limit, per-shop limit.
local key = KEYS[1]
local shop, copy = 'shop:' .. ARGV[1], 'copy:' .. ARGV[1]
local seconds, totalCap, shopCap = tonumber(ARGV[2]), tonumber(ARGV[3]), tonumber(ARGV[4])
-- Require an explicit cutover. An older script cannot open a v2 window.
local policy = 'v2:' .. table.concat(ARGV, ':', 2, 4)
local meta = redis.call('HMGET', KEYS[2], 'rule', 'through')
local through = tonumber(meta[2])
if meta[1] ~= policy or not through or through < 0 or through % 1000 ~= 0 then
    return redis.error_reply('quota policy missing or different')
end

-- Only canonical, positive integer strings are written. In particular an
-- existing zero must never be treated as a shop with no previous grants.
local function counter(raw, cap)
    if not raw or #raw > 10 or not raw:match('^[1-9][0-9]*$') then return nil end
    local n = tonumber(raw)
    if n <= cap then return n end
end

local stamp = redis.call('TIME')
local now = tonumber(stamp[1])
local reset = (now - now % seconds + seconds) * 1000
local expires = redis.call('PEXPIRETIME', key)
local total, used, shops = 0, 0, 0

if expires == -2 then
    if through > now * 1000 then
        return redis.error_reply('quota counters lost before reset')
    end
else
    -- Three header fields plus two per shop. Verify the shape even for a
    -- first-time caller. Never rebuild the header from a damaged hash.
    local row = redis.call('HMGET', key, 'policy', 'total', 'check', shop, copy)
    if through ~= reset or expires ~= reset or row[1] ~= policy then
        return redis.error_reply('quota policy or expiry mismatch')
    end
    total = counter(row[2], totalCap)
    shops = (redis.call('HLEN', key) - 3) / 2
    if not total or shops < 1 or shops % 1 ~= 0 or shops > total
       or total > shops * shopCap or row[3] ~= total .. ':' .. shops then
        return redis.error_reply('quota total or shop count mismatch')
    end
    -- Both fields are absent for a new shop. A single lowered value on
    -- another shop will be detected when that shop next tries to spend.
    if row[4] ~= row[5] then
        return redis.error_reply('quota shop counters disagree')
    end
    if row[4] then
        used = counter(row[4], shopCap)
        -- Each other active shop has spent at least one and at most shopCap.
        if not used or used + shops - 1 > total or used + (shops - 1) * shopCap < total then
            return redis.error_reply('invalid shop counter')
        end
    end
end

-- Check integrity before returning 429. No denial changes the hash or its TTL.
local wait = reset / 1000 - now
if used >= shopCap then return {1, wait} end
if total >= totalCap then return {2, wait} end

-- Record the deadline first. A script error after this point does not
-- roll back earlier writes. Missing counters then block until reset.
if expires == -2 then redis.call('HSET', KEYS[2], 'through', reset) end
if used == 0 then shops = shops + 1 end
total = total + 1
redis.call('HSET', key, 'policy', policy, 'total', total, 'check', total .. ':' .. shops,
           shop, used + 1, copy, used + 1)
if expires == -2 and redis.call('PEXPIREAT', key, reset) ~= 1 then
    return redis.error_reply('quota expiry not installed')
end
return {0, 0}
