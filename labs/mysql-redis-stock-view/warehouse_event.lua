-- One warm, full SKU aggregate. ARGV: warehouse, canonical revision, absolute units.
local key, wh, rev, units = KEYS[1], ARGV[1], ARGV[2], ARGV[3]
local function less(a, b)
    return #a < #b or (#a == #b and a < b)
end
local function valid(s, max)
    return s and (s == '0' or string.match(s, '^[1-9]%d*$')) and not less(max, s)
end
if (wh ~= 'east' and wh ~= 'west')
   or not valid(rev, '18446744073709551615') or rev == '0'
   or not valid(units, '4294967295') then return 'INVALID' end
if redis.call('HGET', key, 'ready') ~= '1' then return 'COLD' end
local prior = redis.call('HMGET', key, wh..':r', wh..':q', 'total')
if not valid(prior[1], '18446744073709551615') or prior[1] == '0'
   or not valid(prior[2], '4294967295') or not valid(prior[3], '8589934590') then
    return 'INCOMPLETE'
end
if less(rev, prior[1]) then return 'STALE' end
if rev == prior[1] then
    if units == prior[2] then return 'DUPLICATE' end
    return 'CONFLICT'
end
-- Quantities and a two-warehouse aggregate are below 2^53; revisions never enter Lua numbers.
local total = tonumber(prior[3]) - tonumber(prior[2]) + tonumber(units)
if total < 0 or total > 8589934590 then return 'INCOMPLETE' end
redis.call('HSET', key, wh..':r', rev, wh..':q', units, 'total', string.format('%.0f', total))
return 'APPLIED'
