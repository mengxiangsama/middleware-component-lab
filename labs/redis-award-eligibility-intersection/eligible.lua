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
-- For a small approved snapshot the caller supplies both independent manifests:
-- prefix, score count, eligibility count, (member, score)..., eligible member...
-- A count alone cannot detect replacing one person with another.
if #ARGV > 1 then
  if scores > 100 or eligible > 100 or counts[1] ~= ARGV[2] or counts[2] ~= ARGV[3]
      or #ARGV ~= 3 + 2 * scores + eligible then
    return redis.error_reply('ERR award manifest size mismatch')
  end
  local seen = {}
  for i = 4, 3 + 2 * scores, 2 do
    local member = ARGV[i]
    if seen[member] or redis.call('ZSCORE', KEYS[2], member) ~= ARGV[i + 1] then
      return redis.error_reply('ERR award score mismatch')
    end
    seen[member] = true
  end
  seen = {}
  for i = 4 + 2 * scores, #ARGV do
    local member = ARGV[i]
    if seen[member] or redis.call('SISMEMBER', KEYS[3], member) ~= 1 then
      return redis.error_reply('ERR award eligibility mismatch')
    end
    seen[member] = true
  end
end
-- A plain SET contributes a score of 1 unless its weight is explicitly zero.
return redis.call('ZINTER', 2, KEYS[2], KEYS[3], 'WEIGHTS', 1, 0, 'WITHSCORES')
