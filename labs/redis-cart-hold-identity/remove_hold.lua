-- Only versioned cart intents. KEYS: basket. ARGV: SKU, hold ID, revision.
local function valid_id(s)
    return #s <= 64 and s:match('^[%w_%-]+$')
end

local function valid_revision(s)
    return #s <= 10 and s:match('^[1-9]%d*$') and tonumber(s) <= 2147483647
end

if #KEYS ~= 1 or #ARGV ~= 3 or not valid_id(ARGV[1])
    or not valid_id(ARGV[2]) or not valid_revision(ARGV[3]) then
    return 'INVALID'
end
local sku = ARGV[1]
local value = redis.call('HGET', KEYS[1], sku)
if not value then return 'MISSING' end
local id, qty, revision = value:match('^([%w_%-]+)|([1-9]%d*)|(%d+)$')
if not id or not valid_id(id) or #qty > 4 or tonumber(qty) > 1000
    or not valid_revision(revision) then
    return 'BAD_VALUE'
end
if id ~= ARGV[2] then return 'STALE' end
if revision ~= ARGV[3] then return 'VERSION_CONFLICT' end
local deadline = redis.call('HPEXPIRETIME', KEYS[1], 'FIELDS', 1, sku)[1]
if not deadline or deadline == -2 then return 'MISSING' end
if deadline == -1 then return 'NO_DEADLINE' end
if redis.call('HDEL', KEYS[1], sku) == 1 then return 'REMOVED' end
return 'MISSING'
