-- KEYS[1] is the expiring hash for one account, KEYS[2] its durable policy.
-- ARGV = trusted shop ID, window seconds, total limit, per-shop limit,
-- optionally a designated shop and its minimum allocation (fixed window only).
local key = KEYS[1]
local shop, copy = 'shop:' .. ARGV[1], 'copy:' .. ARGV[1]
local seconds, totalCap, shopCap = tonumber(ARGV[2]), tonumber(ARGV[3]), tonumber(ARGV[4])
-- Bind the reservation to the published rule. Never open a second budget.
local owner, minimum = ARGV[5], tonumber(ARGV[6])
local policy = 'v2:' .. table.concat(ARGV, ':', 2, 4)
if owner then
    if #ARGV ~= 6 or not owner:match('^[A-Za-z0-9_-]+$') or #owner > 64
       or not minimum or minimum % 1 ~= 0 or minimum < 1 or minimum > math.min(totalCap, shopCap) then
        return redis.error_reply('invalid shop reservation')
    end
    policy = 'v3:' .. table.concat(ARGV, ':', 2, 6)
end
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
local total, used, shops, held = 0, 0, 0, minimum or 0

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
    local function usage(value, mirror)
        if value ~= mirror then return nil end
        if not value then return 0 end
        local n = counter(value, shopCap)
        -- Each other active shop has spent at least one and at most shopCap.
        if n and n + shops - 1 <= total and n + (shops - 1) * shopCap >= total then return n end
    end
    used = usage(row[4], row[5])
    if not used then return redis.error_reply('invalid shop counter') end
    if owner then
        local spent = used
        if owner ~= ARGV[1] then
            local pair = redis.call('HMGET', key, 'shop:' .. owner, 'copy:' .. owner)
            spent = usage(pair[1], pair[2])
            if not spent then return redis.error_reply('invalid reserved shop counter') end
        end
        -- A grant to the owner consumes its reservation first, never twice.
        held = math.max(minimum - spent, 0)
        if total + held > totalCap then return redis.error_reply('reservation no longer covered') end
    end
end

-- Check integrity before returning 429. No denial changes the hash or its TTL.
local wait = reset / 1000 - now
if used >= shopCap then return {1, wait} end
if total >= totalCap then return {2, wait} end
if owner and owner ~= ARGV[1] and total + held >= totalCap then return {3, wait} end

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
