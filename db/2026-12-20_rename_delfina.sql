-- Rename Delphina to Delfina in stored data (project rosy-pivot-169701, dataset cs_pov).

-- Part 1: run BEFORE deploying the rename. Safe for the code still deployed, which keeps reading
-- is_delphina. Ran on 2026-12-20.
ALTER TABLE `rosy-pivot-169701.cs_pov.vendor_user` ADD COLUMN IF NOT EXISTS is_delfina BOOL;
UPDATE `rosy-pivot-169701.cs_pov.vendor_user` SET is_delfina = is_delphina WHERE TRUE;
UPDATE `rosy-pivot-169701.cs_pov.discovery_note` SET body = REPLACE(body, 'Delphina', 'Delfina') WHERE body LIKE '%Delphina%';
UPDATE `rosy-pivot-169701.cs_pov.discovery_session` SET framing_question = REPLACE(framing_question, 'Delphina', 'Delfina')
WHERE framing_question LIKE '%Delphina%';

-- Part 2: run AFTER the rename is live in production. Until then the old code keeps writing
-- 'delphina' and reading is_delphina, and anyone added to vendor_user must get both columns set.
UPDATE `rosy-pivot-169701.cs_pov.vendor_user` SET is_delfina = is_delphina WHERE is_delfina IS NULL;
UPDATE `rosy-pivot-169701.cs_pov.pov_change_log` SET actor_kind = 'delfina' WHERE actor_kind = 'delphina';
UPDATE `rosy-pivot-169701.cs_pov.discovery_note` SET author_kind = 'delfina' WHERE author_kind = 'delphina';
ALTER TABLE `rosy-pivot-169701.cs_pov.vendor_user` DROP COLUMN IF EXISTS is_delphina;
