-- One SKU aggregate. Events use ARGV: warehouse, revision, units.
-- begin(token) opens a bounded loading epoch; fill(token,east_r,east_q,west_r,west_q)
-- accepts only a full primary snapshot consistent with the pending warehouse floors.
local key, wh, rev, units = KEYS[1], ARGV[1], ARGV[2], ARGV[3]
local function less(a, b)
    return #a < #b or (#a == #b and a < b)
end
local function valid(s, max)
    return s and (s == '0' or string.match(s, '^[1-9]%d*$')) and not less(max, s)
end
local function valid_revision(r)
    return valid(r, '18446744073709551615') and r ~= '0'
end
local function valid_quantity(q)
    return valid(q, '4294967295')
end
local ready, token = unpack(redis.call('HMGET', key, 'ready', 'token'))
if wh == 'begin' then
    if ready == '1' then
        local view = redis.call('HMGET', key, 'east:r', 'east:q', 'west:r', 'west:q', 'total')
        if not valid_revision(view[1]) or not valid_quantity(view[2])
           or not valid_revision(view[3]) or not valid_quantity(view[4])
           or not valid(view[5], '8589934590')
           or tonumber(view[2])+tonumber(view[4]) ~= tonumber(view[5]) then
            return {'INCOMPLETE'}
        end
        return {'HIT', view[5]}
    end
    if token then return {'LOAD', token} end
    if not rev or rev == '' then return {'INVALID'} end
    redis.call('HSET', key, 'token', rev)
    redis.call('PEXPIRE', key, 30000)
    return {'LOAD', rev}
end
if wh == 'fill' then
    if ready == '1' or not token or token ~= rev then return 'TOKEN_LOST' end
    local er, eq, wr, wq = ARGV[3], ARGV[4], ARGV[5], ARGV[6]
    if not valid_revision(er) or not valid_quantity(eq)
       or not valid_revision(wr) or not valid_quantity(wq) then return 'INVALID' end
    local efr, efq, wfr, wfq = unpack(redis.call('HMGET', key,'east:fr','east:fq','west:fr','west:fq'))
    if (efr and less(er, efr)) or (wfr and less(wr, wfr)) then return 'STALE' end
    if (efr == er and efq ~= eq) or (wfr == wr and wfq ~= wq) then return 'CONFLICT' end
    redis.call('HSET', key, 'ready','1','east:r',er,'east:q',eq,'west:r',wr,'west:q',wq,
               'total',string.format('%.0f',tonumber(eq)+tonumber(wq)))
    redis.call('HDEL', key, 'token','east:fr','east:fq','west:fr','west:fq')
    redis.call('PEXPIRE', key, 30000)
    return 'APPLIED'
end
if (wh ~= 'east' and wh ~= 'west') or not valid_revision(rev)
    or not valid_quantity(units) then return 'INVALID' end
if ready ~= '1' then
    if not token then return 'COLD' end
    local fr, fq = unpack(redis.call('HMGET', key, wh..':fr', wh..':fq'))
    if fr == rev and fq ~= units then return 'CONFLICT' end
    if not fr or less(fr, rev) then redis.call('HSET', key, wh..':fr', rev, wh..':fq', units) end
    return 'FENCED'
end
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
