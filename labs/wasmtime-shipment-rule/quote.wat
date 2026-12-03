(module
  (func (export "quote_cents") (param $parcels i32) (result i64)
    (local $total i64)
    i64.const 500
    local.set $total

    block $done
      loop $per_parcel
        local.get $parcels
        i32.eqz
        br_if $done

        local.get $total
        i64.const 35
        i64.add
        local.set $total

        local.get $parcels
        i32.const 1
        i32.sub
        local.set $parcels
        br $per_parcel
      end
    end

    local.get $total
  )
)
