SELECT w.box_id, w.revision, w.gift AS published_gift, w.state,
       a.gift AS audited_gift
FROM audit_work w LEFT JOIN publication_audit a
  ON a.box_id = w.box_id AND a.revision = w.revision
ORDER BY w.box_id, w.revision;
