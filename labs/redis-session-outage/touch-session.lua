-- KEYS[1]: one immutable session identity, never reused after logout.
-- ARGV[1]: idle milliseconds, a server-side policy rather than user input.
local idle = tonumber(ARGV[1])
if not idle or idle < 1 or idle > 86400000 or idle ~= math.floor(idle) then
    return redis.error_reply("invalid idle policy")
end
local fields = redis.call("HMGET", KEYS[1], "user", "hard_until_ms")
if not fields[1] and not fields[2] and redis.call("EXISTS", KEYS[1]) == 0 then
    return false
end
local hard_until = tonumber(fields[2])
if not fields[1] or not hard_until then
    return redis.error_reply("invalid session record")
end
local t = redis.call("TIME")
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
if now >= hard_until then
    redis.call("DEL", KEYS[1])
    return false
end
redis.call("PEXPIREAT", KEYS[1], math.min(now + idle, hard_until))
return fields[1]
