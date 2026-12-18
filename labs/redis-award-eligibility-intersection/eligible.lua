-- Use only with trusted, published immutable version keys.
local prefix = ARGV[1]
if KEYS[1] ~= prefix .. ':sealed' or KEYS[2] ~= prefix .. ':scores'
    or KEYS[3] ~= prefix .. ':eligible' then
  return redis.error_reply('ERR award version mismatch')
end
local counts = redis.call('HMGET', KEYS[1], 'scores', 'eligible')
local scores, eligible = tonumber(counts[1]), tonumber(counts[2])
if not scores or not eligible then
  return redis.error_reply('ERR award version not sealed')
end
if redis.call('ZCARD', KEYS[2]) ~= scores or redis.call('SCARD', KEYS[3]) ~= eligible then
  return redis.error_reply('ERR award snapshot count mismatch')
end
-- A plain SET contributes a score of 1 unless its weight is explicitly zero.
return redis.call('ZINTER', 2, KEYS[2], KEYS[3], 'WEIGHTS', 1, 0, 'WITHSCORES')
