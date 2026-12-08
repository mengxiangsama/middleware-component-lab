-- KEYS[1]=stream; ARGV=group, id, owner, exact delivery count from XPENDING.
local pending = redis.call('XPENDING', KEYS[1], ARGV[1], ARGV[2], ARGV[2], 1)
if #pending == 0 or pending[1][2] ~= ARGV[3] or tostring(pending[1][4]) ~= ARGV[4] then
  return 0
end
return redis.call('XACK', KEYS[1], ARGV[1], ARGV[2])
