# A dedicated, already acquired JSON snapshot per side. IDs are opaque strings.
def one:
  if type == "array" and length == 1 and (.[0] | type == "array")
  then .[0] else error("expected one JSON array") end;

def rows:
  if length == 0 then error("empty snapshot is not approval")
  elif all(.[]; type == "object"
    and (.waybill | type == "string" and test("\\A[0-9]{1,32}\\z"))
    and (.warehouse == "east" or .warehouse == "west")
    and (.pieces | type == "number" and . >= 1 and . <= 100000 and floor == .))
  then map([.warehouse, .waybill, .pieces]) | sort
  else error("invalid waybill, warehouse or pieces") end
  | if (map(.[1]) | unique | length) == length then .
    else error("duplicate waybill in one account") end;

(one | rows) as $actual
| ($expected | one | rows) as $approved
| if $actual == $approved then
    {waybills: ($actual | length), pieces: ($actual | map(.[2]) | add)}
  else error("waybill manifest mismatch") end
