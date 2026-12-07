# Invoke with jq -e -s -f resolve.jq config.json.
def boolean($where):
  if type == "boolean" then . else error($where + " must be boolean") end;

if length != 1 or (.[0] | type) != "object" then
  error("expected one config object")
else .[0] end
| (.default_scan | boolean("default_scan")) as $fallback
| .warehouses
| if type != "array" or length == 0 then error("expected nonempty warehouses") else . end
| map(
    if type != "object" then error("warehouse must be an object") else . end
    | if (.id | type) != "string" or .id == "" then error("warehouse ID required") else . end
    | .id as $id
    | if has("scan_enabled") then
        {id: $id, scan_enabled: (.scan_enabled | boolean($id + " scan_enabled")), source: "override"}
      else {id: $id, scan_enabled: $fallback, source: "default"} end
  )
| if length != ([.[].id] | unique | length) then error("duplicate warehouse ID") else . end
