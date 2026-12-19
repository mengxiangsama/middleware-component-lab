-- Exact rolling window for small accounts. Same keys and arguments as quote-quota.lua.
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
local rule = 'rolling1:' .. table.concat(ARGV, ':', 2, 4)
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

local active, counts = {}, {}
local first, shopFirst, used, previous = nil, nil, 0, 0
for i = 1, tonumber(count) do
    local last = history:find(';', start, true)
    if not last then return redis.error_reply('truncated rolling grants') end
    local entry = history:sub(start, last)
    local raw, owner = entry:match('^(%d+):([A-Za-z0-9_-]+);$')
    if not raw or #raw > 16 or raw:sub(1, 1) == '0' or not validShop(owner) then
        return redis.error_reply('invalid rolling grant')
    end
    local granted = tonumber(raw)
    counts[owner] = (counts[owner] or 0) + 1
    if granted < previous or granted > now or counts[owner] > perShop then
        return redis.error_reply('unexpected rolling grant order, time or usage')
    end
    previous = granted
    start = last + 1
    -- The active interval is (now - width, now]. Drop each grant separately.
    if granted > now - width then
        active[#active + 1] = entry
        first = first or granted
        if owner == shop then
            shopFirst = shopFirst or granted
            used = used + 1
        end
    end
end
if start ~= #history + 1 then return redis.error_reply('extra rolling grants') end

if used >= perShop or #active >= total then
    -- Both quotas must have room. There is no reservation for a retry.
    local oldest = math.max(used >= perShop and shopFirst or 0, #active >= total and first or 0)
    return {used >= perShop and 1 or 2, math.ceil((width - (now - oldest)) / 1000000)}
end

active[#active + 1] = string.format('%.0f', now) .. ':' .. shop .. ';'
local updated = #active .. '|' .. table.concat(active)
redis.call('HSET', policy, 'grants', updated, 'mirror', updated)
return {0, 0}
