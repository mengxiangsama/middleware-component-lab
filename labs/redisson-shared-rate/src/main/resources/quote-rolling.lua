-- Exact rolling window. ARGV: shop, seconds, total, per-shop cap, optional sorted shop/minimum pairs.
-- Keep one occurrence per grant, including simultaneous requests from the same shop.
local policy = KEYS[2]
local shop = ARGV[1]
local seconds, total, perShop = tonumber(ARGV[2]), tonumber(ARGV[3]), tonumber(ARGV[4])
local function validShop(id)
    return #id <= 64 and id:match('^[A-Za-z0-9_-]+$')
end
local function positive(n, cap)
    return n and n >= 1 and n <= cap and n == math.floor(n)
end
if not validShop(shop) or not positive(seconds, 3600)
   or not positive(total, 256) or not positive(perShop, total) then
    return redis.error_reply('invalid rolling quota arguments')
end

-- A fixed-window client expects a numeric through. Tie our nonnumeric marker
-- to the complete rule so that changing only the rule cannot reset usage.
local minimum, reserved, lastShop = {}, 0, nil
if #ARGV % 2 ~= 0 or #ARGV > 4 + 2 * (total - 1) then
    return redis.error_reply('invalid rolling reservation list')
end
for i = 5, #ARGV, 2 do
    local id, amount = ARGV[i], tonumber(ARGV[i + 1])
    if not validShop(id) or (lastShop and id <= lastShop) or not positive(amount, perShop)
       or tostring(amount) ~= ARGV[i + 1] or reserved + amount >= total then
        return redis.error_reply('invalid rolling reservation')
    end
    minimum[id], reserved, lastShop = amount, reserved + amount, id
end
local version = reserved > 0 and 'rolling2:' or 'rolling1:'
local rule = version .. table.concat(ARGV, ':', 2)
if redis.call('EXISTS', KEYS[1]) ~= 0 or redis.call('PTTL', policy) ~= -1
   or redis.call('HLEN', policy) ~= 4 then
    return redis.error_reply('missing, expiring or mixed rolling quota')
end
-- Check byte limits before fetching or parsing any potentially damaged field.
local size = redis.call('HSTRLEN', policy, 'grants')
if size < 2 or size > 4 + total * 82 or redis.call('HSTRLEN', policy, 'mirror') ~= size
   or redis.call('HSTRLEN', policy, 'rule') ~= #rule
   or redis.call('HSTRLEN', policy, 'through') ~= #rule then
    return redis.error_reply('invalid rolling quota fields')
end
local row = redis.call('HMGET', policy, 'rule', 'through', 'grants', 'mirror')
if row[1] ~= rule or row[2] ~= rule or row[3] ~= row[4] then
    return redis.error_reply('rolling quota rule or history mismatch')
end

local stamp = redis.call('TIME')
local now = tonumber(stamp[1]) * 1000000 + tonumber(stamp[2])
if now >= 9007199254740992 then return redis.error_reply('clock outside exact range') end
local width = seconds * 1000000
local history = row[3]
local count, start = history:match('^(%d+)|()')
if not count or #count > 3 or tonumber(count) > total or tostring(tonumber(count)) ~= count then
    return redis.error_reply('invalid rolling grant count')
end

-- A grant within a minimum consumes its owner's protected share. Only excess
-- grants compete for shared capacity. Validate the entire last write as well.
local active, counts, stored = {}, {}, {}
local load, storedLoad, previous = reserved, reserved, 0
for i = 1, tonumber(count) do
    local last = history:find(';', start, true)
    if not last then return redis.error_reply('truncated rolling grants') end
    local entry = history:sub(start, last)
    local raw, owner = entry:match('^(%d+):([A-Za-z0-9_-]+);$')
    if not raw or #raw > 16 or raw:sub(1, 1) == '0' or not validShop(owner) then
        return redis.error_reply('invalid rolling grant')
    end
    local granted = tonumber(raw)
    local floor = minimum[owner] or 0
    stored[owner] = (stored[owner] or 0) + 1
    if stored[owner] > floor then storedLoad = storedLoad + 1 end
    if granted < previous or granted > now or stored[owner] > perShop or storedLoad > total then
        return redis.error_reply('unexpected rolling grant order, time or usage')
    end
    previous = granted
    start = last + 1
    -- The active interval is (now - width, now]. Drop each grant separately.
    if granted > now - width then
        active[#active + 1] = entry
        counts[owner] = (counts[owner] or 0) + 1
        if counts[owner] > floor then load = load + 1 end
    end
end
if start ~= #history + 1 then return redis.error_reply('extra rolling grants') end

local function allowed()
    local used = counts[shop] or 0
    return used < perShop and (used < (minimum[shop] or 0) or load < total)
end

if not allowed() then
    local reason = (counts[shop] or 0) >= perShop and 1 or (#active >= total and 2 or 3)
    -- Simulate expiry without writing. An expiry below the owner's minimum
    -- restores only that owner's opportunity, not a shared one.
    for _, entry in ipairs(active) do
        local raw, owner = entry:match('^(%d+):([^;]+);$')
        if counts[owner] > (minimum[owner] or 0) then load = load - 1 end
        counts[owner] = counts[owner] - 1
        if allowed() then
            local left = width - (now - tonumber(raw))
            return {reason, math.ceil(left / 1000000)}
        end
    end
    return redis.error_reply('no shared capacity after expiry')
end

active[#active + 1] = string.format('%.0f', now) .. ':' .. shop .. ';'
local updated = #active .. '|' .. table.concat(active)
redis.call('HSET', policy, 'grants', updated, 'mirror', updated)
return {0, 0}
