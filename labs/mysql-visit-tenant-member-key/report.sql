SELECT COUNT(*) AS total_pv,
       COUNT(CASE WHEN signed_in = 0 THEN 1 END) AS guest_pv,
       COUNT(CASE WHEN signed_in = 1 THEN 1 END) AS login_pv,
       COUNT(CASE WHEN signed_in = 1 AND (shop_id IS NULL OR member_id IS NULL)
                  THEN 1 END) AS unknown_identity_pv,
       COUNT(DISTINCT CASE WHEN signed_in = 1 THEN shop_id END,
                      CASE WHEN signed_in = 1 THEN member_id END) AS known_login_uv
FROM visit_event
WHERE page_code = %s AND happened_utc >= %s AND happened_utc < %s;
