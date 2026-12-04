# jq -s passes every input JSON value as one array.
if length != 1 or (.[0] | type) != "object" then
  false
else
  .[0] as $snapshot
  | if ($snapshot.items | type) != "array" or ($expected | type) != "array" then
      false
    else
      ($expected | length) > 0
      and ($expected | length) == ($expected | unique | length)
      and ($snapshot.revision == $revision)
      and (($snapshot.items | map(.id) | sort) == ($expected | sort))
      and all($snapshot.items[]; .ready == true and .revision == $revision)
    end
end
