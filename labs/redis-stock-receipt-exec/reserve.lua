-- Demo single-SKU quota. Durable order inventory is outside this script.
local key = KEYS[1]
local request = ARGV[1]
local raw = ARGV[2]
if not request or not string.match(request, '^[%w_-]+$') or #request > 60
   or not raw or not string.match(raw, '^[1-9][0-9]*$') or #raw > 9 then
    return {'INVALID'}
end
local receipt = 'request:' .. request
local stock = redis.call('HGET', key, 'available')
if not stock or #stock > 9 or not string.match(stock, '^[0-9]+$') then
    return {'BAD_STOCK'}
end
local prior = redis.call('HGET', key, receipt)
if prior then
    if prior == raw then return {'REPLAY', prior} end
    return {'CONFLICT'}
end
local remaining = tonumber(stock) - tonumber(raw)
if remaining < 0 then return {'INSUFFICIENT'} end
-- No business write before this one command; no second command that can fail after it.
redis.call('HSET', key, 'available', tostring(remaining), receipt, raw)
return {'ACCEPTED', raw}
