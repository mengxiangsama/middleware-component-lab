-- One SKU aggregate. Events use ARGV: warehouse, revision, units.
-- repair(fresh_token) rechecks a damaged hash before starting a new load.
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
-- The hot and loading shapes are mutually exclusive. Never acknowledge an
-- event using a locally consistent leg of a broken aggregate.
local ready, token, er, eq, wr, wq, total, efr, efq, wfr, wfq = unpack(
    redis.call('HMGET', key, 'ready', 'token', 'east:r', 'east:q', 'west:r', 'west:q',
               'total', 'east:fr', 'east:fq', 'west:fr', 'west:fq'))
local ttl = redis.call('PTTL', key)
local complete = ready == '1' and ttl >= 0 and not token and not (efr or efq or wfr or wfq)
    and valid_revision(er) and valid_quantity(eq) and valid_revision(wr) and valid_quantity(wq)
    and valid(total, '8589934590') and tonumber(eq) + tonumber(wq) == tonumber(total)
local function valid_floor(r, q)
    return (not r and not q) or (valid_revision(r) and valid_quantity(q))
end
local loading = token and token ~= '' and ttl >= 0 and not (ready or er or eq or wr or wq or total)
    and valid_floor(efr, efq) and valid_floor(wfr, wfq)

if wh == 'begin' or wh == 'repair' then
    if complete then return {'HIT', total} end
    if loading then return {'LOAD', token} end
    if ttl ~= -2 and wh ~= 'repair' then return {'INCOMPLETE'} end
    if not rev or rev == '' or rev == token then return {'INVALID'} end
    if ttl ~= -2 then
        -- Rechecked inside the same script. Reset only the fields we own.
        redis.call('HDEL', key, 'ready', 'east:r', 'east:q', 'west:r', 'west:q',
                   'total', 'east:fr', 'east:fq', 'west:fr', 'west:fq')
    end
    redis.call('HSET', key, 'token', rev)
    redis.call('PEXPIRE', key, 30000)
    return {'LOAD', rev}
end
if wh == 'fill' then
    if not token or token ~= rev then return 'TOKEN_LOST' end
    if not loading then return 'INCOMPLETE' end
    local new_er, new_eq, new_wr, new_wq = ARGV[3], ARGV[4], ARGV[5], ARGV[6]
    if not valid_revision(new_er) or not valid_quantity(new_eq)
       or not valid_revision(new_wr) or not valid_quantity(new_wq) then return 'INVALID' end
    if (efr and less(new_er, efr)) or (wfr and less(new_wr, wfr)) then return 'STALE' end
    if (efr == new_er and efq ~= new_eq) or (wfr == new_wr and wfq ~= new_wq) then return 'CONFLICT' end
    redis.call('HSET', key, 'ready','1','east:r',new_er,'east:q',new_eq,'west:r',new_wr,'west:q',new_wq,
               'total',string.format('%.0f',tonumber(new_eq)+tonumber(new_wq)))
    redis.call('HDEL', key, 'token','east:fr','east:fq','west:fr','west:fq')
    redis.call('PEXPIRE', key, 30000)
    return 'APPLIED'
end
if (wh ~= 'east' and wh ~= 'west') or not valid_revision(rev)
    or not valid_quantity(units) then return 'INVALID' end
if ttl == -2 then return 'COLD' end
if loading then
    local fr, fq = efr, efq
    if wh == 'west' then fr, fq = wfr, wfq end
    if fr == rev and fq ~= units then return 'CONFLICT' end
    if not fr or less(fr, rev) then redis.call('HSET', key, wh..':fr', rev, wh..':fq', units) end
    return 'FENCED'
end
if not complete then return 'INCOMPLETE' end
local prior_rev, prior_units = er, eq
if wh == 'west' then prior_rev, prior_units = wr, wq end
if less(rev, prior_rev) then return 'STALE' end
if rev == prior_rev then
    if units == prior_units then return 'DUPLICATE' end
    return 'CONFLICT'
end
-- Quantities and a two-warehouse aggregate are below 2^53; revisions never enter Lua numbers.
local updated = tonumber(total) - tonumber(prior_units) + tonumber(units)
redis.call('HSET', key, wh..':r', rev, wh..':q', units, 'total', string.format('%.0f', updated))
return 'APPLIED'
