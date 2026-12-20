-- Returns {original Unix expiry in milliseconds, binary payload}.
local deadline = redis.call('PEXPIRETIME', KEYS[1])
if deadline <= 0 then return {} end
local dump = redis.call('DUMP', KEYS[1])
if not dump then return {} end
return {deadline, dump}
