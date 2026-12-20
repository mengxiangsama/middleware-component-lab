local deadline = tonumber(ARGV[1])
if not deadline or deadline ~= math.floor(deadline)
   or deadline <= 0 or deadline > 9007199254740991 then
    return 'BAD_DEADLINE'
end
local now = redis.call('TIME')
local millis = tonumber(now[1]) * 1000 + math.floor(tonumber(now[2]) / 1000)
if deadline <= millis then return 'EXPIRED' end
if redis.call('EXISTS', KEYS[1]) == 1 then return 'TARGET_EXISTS' end
redis.call('RESTORE', KEYS[1], ARGV[1], ARGV[2], 'ABSTTL')
return 'RESTORED'
