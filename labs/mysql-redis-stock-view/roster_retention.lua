-- KEYS[1] is the non-expiring floor, KEYS[2] is one exact version key.
-- Epochs are unsigned decimal strings, not Lua doubles.
local function below(a, b)
    return #a < #b or (#a == #b and a < b)
end
local op, epoch = ARGV[1], ARGV[2]
local floor = redis.call('GET', KEYS[1])
if op == 'retire' then
    if floor and below(epoch, floor) then
        redis.call('DEL', KEYS[2])
        return 'ALREADY_FENCED'
    end
    redis.call('SET', KEYS[1], epoch)
    redis.call('DEL', KEYS[2])
    return 'FENCED'
end
if not floor or below(epoch, floor) then
    return false
end
if op == 'get' then
    return redis.call('GET', KEYS[2])
end
if op == 'fill' then
    redis.call('SET', KEYS[2], ARGV[3], 'EX', ARGV[4], 'NX')
    return 'ACTIVE'
end
return redis.error_reply('unknown operation')
