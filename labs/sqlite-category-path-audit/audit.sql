-- Audit a staged and logically immutable category snapshot before publication.
-- Parameters: :max_depth is the allowed number of parent edges (bounded by the caller).
WITH RECURSIVE walk AS (
    SELECT category_id AS origin_id, parent_id, name AS breadcrumb,
           printf('/%d/', category_id) AS seen, 0 AS depth, 0 AS cycle
      FROM staging_category
    UNION ALL
    SELECT w.origin_id, p.parent_id, p.name || ' / ' || w.breadcrumb,
           w.seen || printf('%d/', p.category_id), w.depth + 1,
           instr(w.seen, printf('/%d/', p.category_id)) > 0
      FROM walk AS w
      JOIN staging_category AS p ON p.category_id = w.parent_id
     WHERE NOT w.cycle AND w.depth < :max_depth
), terminal AS (
    SELECT w.*, row_number() OVER (PARTITION BY origin_id ORDER BY depth DESC) AS pos
      FROM walk AS w
), classification AS (
    SELECT t.origin_id AS category_id, t.breadcrumb, t.depth, t.seen,
           CASE WHEN t.cycle THEN 'cycle'
                WHEN t.parent_id IS NULL THEN 'valid'
                WHEN p.category_id IS NULL THEN 'orphan'
                ELSE 'depth_limit' END AS outcome
      FROM terminal AS t
      LEFT JOIN staging_category AS p ON p.category_id = t.parent_id
     WHERE t.pos = 1
)
SELECT category_id, outcome, CASE WHEN outcome = 'valid' THEN breadcrumb END AS public_path, depth,
       CASE WHEN outcome = 'valid' THEN seen END AS leaf_to_root_ids
  FROM classification
 ORDER BY category_id;
