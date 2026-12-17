-- Run read-only: fetch the Kth score and all candidates at or above it
-- in the same execution. Business-specific ID ordering stays with the caller.
local k = tonumber(ARGV[1])
if not k or k < 1 or k ~= math.floor(k) then
    return redis.error_reply("ERR k must be a positive integer")
end
-- The expected size must come from the closed round, not from a separate live ZCARD.
if ARGV[3] then
    local n = redis.call("ZCARD", KEYS[1])
    if n == 0 then return {} end
    if n ~= tonumber(ARGV[3]) then return {"INCOMPLETE"} end
end
local boundary = redis.call("ZRANGE", KEYS[1], k - 1, k - 1, "REV", "WITHSCORES")
local lower = boundary[2] or "-inf"
-- A bounded settlement must never truncate an equal-score group.
if ARGV[2] then
    local cap = tonumber(ARGV[2])
    if not cap or cap < 1 or cap ~= math.floor(cap) then
        return redis.error_reply("ERR cap must be a positive integer")
    end
    if redis.call("ZCOUNT", KEYS[1], lower, "+inf") > cap then
        return {"TOO_MANY"}
    end
end
return redis.call("ZRANGE", KEYS[1], "+inf", lower, "BYSCORE", "REV", "WITHSCORES")
