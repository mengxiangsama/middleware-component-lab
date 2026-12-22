-- Temporary SKU quota only. Keep terminal receipts for the entire round.
local key, round, request, op, raw = KEYS[1], ARGV[1], ARGV[2], ARGV[3], ARGV[4]

local function token(s)
    return s and #s <= 60 and string.match(s, '^[%w_-]+$')
end

local function quantity(s)
    if not s or #s > 9 or not string.match(s, '^[0-9]+$') then return nil end
    if #s > 1 and string.sub(s, 1, 1) == '0' then return nil end
    return tonumber(s)
end

local wanted = quantity(raw)
if not token(round) or not token(request)
   or (op ~= 'reserve' and op ~= 'cancel')
   or (op == 'reserve' and (not wanted or wanted == 0))
   or (op == 'cancel' and raw ~= nil) then
    return {'INVALID'}
end

local receipt = 'request:' .. request
local fields = redis.call('HMGET', key, 'round', 'available', 'capacity', receipt)
if not fields[1] then return {'MISSING_ROUND'} end
if round ~= fields[1] then return {'STALE_ROUND'} end
local left, capacity = quantity(fields[2]), quantity(fields[3])
if not left or not capacity or left > capacity then return {'BAD_STOCK'} end
local prior = fields[4]
local state, count
if prior then
    local text
    state, text = string.match(prior, '^([HC]):(%d+)$')
    count = quantity(text)
    if not count or count == 0 or count > capacity then return {'BAD_RECEIPT'} end
end

if op == 'reserve' then
    if prior then
        if count ~= wanted then return {'CONFLICT'} end
        if state == 'C' then return {'CANCELLED', count} end
        return {'HELD_REPLAY', count}
    end
    if wanted > left then return {'INSUFFICIENT'} end
    redis.call('HSET', key, 'available', tostring(left-wanted), receipt, 'H:' .. raw)
    return {'HELD', wanted}
end

if not prior then return {'UNKNOWN_REQUEST'} end
if state == 'C' then return {'CANCEL_REPLAY', count} end
if left+count > capacity then return {'BAD_STOCK'} end
-- Return the amount from the original reservation, then mark that same receipt terminal.
redis.call('HSET', key, 'available', tostring(left+count), receipt, 'C:' .. tostring(count))
return {'CANCELLED', count}
