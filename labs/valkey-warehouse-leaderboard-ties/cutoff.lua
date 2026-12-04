-- Run read-only: fetch the Kth score and all candidates at or above it
-- in the same execution. Business-specific ID ordering stays with the caller.
local k = tonumber(ARGV[1])
if not k or k < 1 or k ~= math.floor(k) then
    return redis.error_reply("ERR k must be a positive integer")
end
local boundary = redis.call("ZRANGE", KEYS[1], k - 1, k - 1, "REV", "WITHSCORES")
local lower = boundary[2] or "-inf"
return redis.call("ZRANGE", KEYS[1], "+inf", lower, "BYSCORE", "REV", "WITHSCORES")
