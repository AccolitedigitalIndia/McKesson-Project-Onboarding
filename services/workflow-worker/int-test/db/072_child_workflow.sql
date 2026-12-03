-- The child workflow: the workflow that each child site of a customer runs. Safe to run again while it is a draft.
--   * provider_site is a CHILD-ONLY workflow (config.workflow.child_only): the database refuses an onboarding with no parent on it,
--     and it can only be assigned for children (workflow_for_customer_type.for_child).
--   * By default it has EVERY step of Provider Solutions: this script copies the draft of provider_solutions version 1 (facts,
--     steps, dependencies, change responses, expiry rules, actions, clock events, and the rule and SLA pins). The configurator can then
--     remove or change steps for the child. Run it after 060 to 070, so the copy is complete. A re-run replaces the copy, so a change
--     to the parent shows up here (the child draft is rebuilt; once it is published the database refuses it, like the other scripts).
--   * when_satisfied: what a child step does when its data is already there (inherited from the parent) the first time it could
--     start. skip = mark it done without running its actions; run = run it as usual. In the child everything is skip except
--     S15, which queues the site's own master data task even though its start facts are inherited. S10 is skip: the parent has done
--     the customer's credit work (a child that repeated it would queue a second credit task and notice). The parent keeps run everywhere.
--   * Assigned for children to the default (no customer type) and to each of the five archetypes: a child has its parent's archetype.
--   * The SLA clocks are the parent's (the same pinned targets and clock events), counted from the child's own events. Whether
--     the child needs its own targets is for McKesson.
--   * The child has its OWN, PLAIN S01 (the end of this script). The parent's S01 creates the customer's entities from the start event
--     (071_onboarding_entities.sql) and checks them; a child has no start event, and its records come from the parent and from the
--     event that creates it. So the child's S01 has no actions, is done when its onboarding record exists, and S02 starts then.
--   * Nothing starts a child yet: the event that creates one and its prerequisite actions come with the next stage.

INSERT INTO config.workflow (created_by, updated_by, workflow_key, name, config_scope, description, child_only)
VALUES ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'provider_site', 'Provider Solutions site onboarding', 'provider',
        'The onboarding of one child site of a customer. Runs under the onboarding of the customer (its parent) and reads what the parent already has.', true)
ON CONFLICT (workflow_key) DO NOTHING;

INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no, status)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', w.uid, 1, 'draft'
FROM config.workflow w
WHERE w.workflow_key = 'provider_site'
ON CONFLICT (workflow_uid, version_no) DO NOTHING;

-- ---------------------------------------------------------------- empty the child draft, then copy the parent draft into it
DELETE FROM config.expiry_rule WHERE dependency_uid IN (
  SELECT d.uid FROM config.dependency d JOIN config.workflow_step s ON s.uid = d.workflow_step_uid
  JOIN config.workflow_version v ON v.uid = s.workflow_version_uid JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'provider_site' AND v.version_no = 1);

DELETE FROM config.dependency_fact WHERE dependency_uid IN (
  SELECT d.uid FROM config.dependency d JOIN config.workflow_step s ON s.uid = d.workflow_step_uid
  JOIN config.workflow_version v ON v.uid = s.workflow_version_uid JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'provider_site' AND v.version_no = 1);

DELETE FROM config.dependency WHERE workflow_step_uid IN (
  SELECT s.uid FROM config.workflow_step s
  JOIN config.workflow_version v ON v.uid = s.workflow_version_uid JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'provider_site' AND v.version_no = 1);

DELETE FROM config.change_response WHERE workflow_step_uid IN (
  SELECT s.uid FROM config.workflow_step s
  JOIN config.workflow_version v ON v.uid = s.workflow_version_uid JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'provider_site' AND v.version_no = 1);

DELETE FROM config.workflow_step_action WHERE workflow_step_uid IN (
  SELECT s.uid FROM config.workflow_step s
  JOIN config.workflow_version v ON v.uid = s.workflow_version_uid JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'provider_site' AND v.version_no = 1);

DELETE FROM config.workflow_step_clock_event WHERE workflow_step_uid IN (
  SELECT s.uid FROM config.workflow_step s
  JOIN config.workflow_version v ON v.uid = s.workflow_version_uid JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'provider_site' AND v.version_no = 1);

DELETE FROM config.workflow_step WHERE workflow_version_uid IN (
  SELECT v.uid FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'provider_site' AND v.version_no = 1);

DELETE FROM config.fact_definition WHERE workflow_version_uid IN (
  SELECT v.uid FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'provider_site' AND v.version_no = 1);

DELETE FROM config.workflow_version_rule WHERE workflow_version_uid IN (
  SELECT v.uid FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'provider_site' AND v.version_no = 1);

DELETE FROM config.workflow_version_sla_target WHERE workflow_version_uid IN (
  SELECT v.uid FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid
  WHERE w.workflow_key = 'provider_site' AND v.version_no = 1);

-- facts
INSERT INTO config.fact_definition (created_by, updated_by, workflow_version_uid, fact_key, label, scope, expression, expression_language, rule_uid, description)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', cv.uid, f.fact_key, f.label, f.scope, f.expression, f.expression_language, f.rule_uid, f.description
FROM config.fact_definition f
JOIN config.workflow_version pv ON pv.uid = f.workflow_version_uid JOIN config.workflow pw ON pw.uid = pv.workflow_uid
JOIN config.workflow cw ON cw.workflow_key = 'provider_site'
JOIN config.workflow_version cv ON cv.workflow_uid = cw.uid AND cv.version_no = 1
WHERE pw.workflow_key = 'provider_solutions' AND pv.version_no = 1;

-- steps (when_satisfied: skip everywhere in the child, except S15)
INSERT INTO config.workflow_step (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when, expression_language,
                                  group_label, position, enabled, description, documents, when_satisfied)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', cv.uid, s.step_key, s.code, s.name, s.scope, s.who, s.done_when,
       s.expression_language, s.group_label, s.position, s.enabled, s.description, s.documents,
       CASE s.code WHEN 'S15' THEN 'run' ELSE 'skip' END
FROM config.workflow_step s
JOIN config.workflow_version pv ON pv.uid = s.workflow_version_uid JOIN config.workflow pw ON pw.uid = pv.workflow_uid
JOIN config.workflow cw ON cw.workflow_key = 'provider_site'
JOIN config.workflow_version cv ON cv.workflow_uid = cw.uid AND cv.version_no = 1
WHERE pw.workflow_key = 'provider_solutions' AND pv.version_no = 1;

-- dependencies
INSERT INTO config.dependency (created_by, updated_by, workflow_step_uid, label, condition, expression_language, is_material, position)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', cs.uid, d.label, d.condition, d.expression_language, d.is_material, d.position
FROM config.dependency d
JOIN config.workflow_step ps ON ps.uid = d.workflow_step_uid
JOIN config.workflow_version pv ON pv.uid = ps.workflow_version_uid JOIN config.workflow pw ON pw.uid = pv.workflow_uid
JOIN config.workflow cw ON cw.workflow_key = 'provider_site'
JOIN config.workflow_version cv ON cv.workflow_uid = cw.uid AND cv.version_no = 1
JOIN config.workflow_step cs ON cs.workflow_version_uid = cv.uid AND cs.step_key = ps.step_key
WHERE pw.workflow_key = 'provider_solutions' AND pv.version_no = 1;

-- the facts each dependency reads
INSERT INTO config.dependency_fact (created_by, updated_by, dependency_uid, fact_definition_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', cd.uid, cf.uid
FROM config.dependency_fact df
JOIN config.dependency d ON d.uid = df.dependency_uid
JOIN config.workflow_step ps ON ps.uid = d.workflow_step_uid
JOIN config.fact_definition f ON f.uid = df.fact_definition_uid
JOIN config.workflow_version pv ON pv.uid = ps.workflow_version_uid JOIN config.workflow pw ON pw.uid = pv.workflow_uid
JOIN config.workflow cw ON cw.workflow_key = 'provider_site'
JOIN config.workflow_version cv ON cv.workflow_uid = cw.uid AND cv.version_no = 1
JOIN config.workflow_step cs ON cs.workflow_version_uid = cv.uid AND cs.step_key = ps.step_key
JOIN config.dependency cd ON cd.workflow_step_uid = cs.uid AND cd.label = d.label
JOIN config.fact_definition cf ON cf.workflow_version_uid = cv.uid AND cf.fact_key = f.fact_key
WHERE pw.workflow_key = 'provider_solutions' AND pv.version_no = 1;

-- expiry rules
INSERT INTO config.expiry_rule (created_by, updated_by, dependency_uid, counts_from_field_uid, counts_from_document_type_uid, max_age, on_expiry)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', cd.uid, e.counts_from_field_uid, e.counts_from_document_type_uid, e.max_age, e.on_expiry
FROM config.expiry_rule e
JOIN config.dependency d ON d.uid = e.dependency_uid
JOIN config.workflow_step ps ON ps.uid = d.workflow_step_uid
JOIN config.workflow_version pv ON pv.uid = ps.workflow_version_uid JOIN config.workflow pw ON pw.uid = pv.workflow_uid
JOIN config.workflow cw ON cw.workflow_key = 'provider_site'
JOIN config.workflow_version cv ON cv.workflow_uid = cw.uid AND cv.version_no = 1
JOIN config.workflow_step cs ON cs.workflow_version_uid = cv.uid AND cs.step_key = ps.step_key
JOIN config.dependency cd ON cd.workflow_step_uid = cs.uid AND cd.label = d.label
WHERE pw.workflow_key = 'provider_solutions' AND pv.version_no = 1;

-- change responses
INSERT INTO config.change_response (created_by, updated_by, workflow_step_uid, response_automated, response_with_person, response_committed, freezes_inputs, freeze_note)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', cs.uid, c.response_automated, c.response_with_person, c.response_committed, c.freezes_inputs, c.freeze_note
FROM config.change_response c
JOIN config.workflow_step ps ON ps.uid = c.workflow_step_uid
JOIN config.workflow_version pv ON pv.uid = ps.workflow_version_uid JOIN config.workflow pw ON pw.uid = pv.workflow_uid
JOIN config.workflow cw ON cw.workflow_key = 'provider_site'
JOIN config.workflow_version cv ON cv.workflow_uid = cw.uid AND cv.version_no = 1
JOIN config.workflow_step cs ON cs.workflow_version_uid = cv.uid AND cs.step_key = ps.step_key
WHERE pw.workflow_key = 'provider_solutions' AND pv.version_no = 1;

-- actions
INSERT INTO config.workflow_step_action (created_by, updated_by, workflow_step_uid, position, fires_when, action_type, queue_uid, adapter_operation_uid,
                                         notification_template_uid, notification_audience_uid, params)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', cs.uid, a.position, a.fires_when, a.action_type, a.queue_uid, a.adapter_operation_uid,
       a.notification_template_uid, a.notification_audience_uid, a.params
FROM config.workflow_step_action a
JOIN config.workflow_step ps ON ps.uid = a.workflow_step_uid
JOIN config.workflow_version pv ON pv.uid = ps.workflow_version_uid JOIN config.workflow pw ON pw.uid = pv.workflow_uid
JOIN config.workflow cw ON cw.workflow_key = 'provider_site'
JOIN config.workflow_version cv ON cv.workflow_uid = cw.uid AND cv.version_no = 1
JOIN config.workflow_step cs ON cs.workflow_version_uid = cv.uid AND cs.step_key = ps.step_key
WHERE pw.workflow_key = 'provider_solutions' AND pv.version_no = 1;

-- SLA clock events
INSERT INTO config.workflow_step_clock_event (created_by, updated_by, workflow_step_uid, fires_when, sla_milestone_uid, effect)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', cs.uid, ce.fires_when, ce.sla_milestone_uid, ce.effect
FROM config.workflow_step_clock_event ce
JOIN config.workflow_step ps ON ps.uid = ce.workflow_step_uid
JOIN config.workflow_version pv ON pv.uid = ps.workflow_version_uid JOIN config.workflow pw ON pw.uid = pv.workflow_uid
JOIN config.workflow cw ON cw.workflow_key = 'provider_site'
JOIN config.workflow_version cv ON cv.workflow_uid = cw.uid AND cv.version_no = 1
JOIN config.workflow_step cs ON cs.workflow_version_uid = cv.uid AND cs.step_key = ps.step_key
WHERE pw.workflow_key = 'provider_solutions' AND pv.version_no = 1;

-- the pins: the same rule versions and SLA targets as the parent
INSERT INTO config.workflow_version_rule (created_by, updated_by, workflow_version_uid, rule_uid, rule_version_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', cv.uid, p.rule_uid, p.rule_version_uid
FROM config.workflow_version_rule p
JOIN config.workflow_version pv ON pv.uid = p.workflow_version_uid JOIN config.workflow pw ON pw.uid = pv.workflow_uid
JOIN config.workflow cw ON cw.workflow_key = 'provider_site'
JOIN config.workflow_version cv ON cv.workflow_uid = cw.uid AND cv.version_no = 1
WHERE pw.workflow_key = 'provider_solutions' AND pv.version_no = 1;

INSERT INTO config.workflow_version_sla_target (created_by, updated_by, workflow_version_uid, sla_target_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', cv.uid, p.sla_target_uid
FROM config.workflow_version_sla_target p
JOIN config.workflow_version pv ON pv.uid = p.workflow_version_uid JOIN config.workflow pw ON pw.uid = pv.workflow_uid
JOIN config.workflow cw ON cw.workflow_key = 'provider_site'
JOIN config.workflow_version cv ON cv.workflow_uid = cw.uid AND cv.version_no = 1
WHERE pw.workflow_key = 'provider_solutions' AND pv.version_no = 1;

-- ---------------------------------------------------------------- who gets this workflow, for children: the default and the five archetypes
INSERT INTO config.workflow_for_customer_type
  (created_by, updated_by, config_scope, customer_type_uid, workflow_uid, for_child, status, approved_by, approved_at)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'provider', c.uid, w.uid, true, 'approved', '00000000-0000-0000-0002-000000000001', now()
FROM config.workflow w
CROSS JOIN (SELECT NULL::uuid AS uid UNION ALL SELECT ct.uid FROM config.customer_type ct) c
WHERE w.workflow_key = 'provider_site'
  AND NOT EXISTS (
    SELECT 1 FROM config.workflow_for_customer_type x
    WHERE x.workflow_uid = w.uid AND x.for_child AND x.config_scope = 'provider'
      AND x.customer_type_uid IS NOT DISTINCT FROM c.uid
  );

-- ---------------------------------------------------------------- the child's own, plain S01
-- The copy above has the parent's S01 (071): eight onboard.* actions that read the start event, and S02 waiting for the parent's
-- records to be validated. Neither fits a child, so replace them: no actions, S01 done when the child's onboarding record exists, and
-- S02 starting on that.
DELETE FROM config.workflow_step_action a
USING config.workflow_step s, config.workflow_version wv, config.workflow w
WHERE a.workflow_step_uid = s.uid AND s.workflow_version_uid = wv.uid AND wv.workflow_uid = w.uid
  AND w.workflow_key = 'provider_site' AND wv.version_no = 1 AND s.code = 'S01';

UPDATE config.workflow_step s
SET done_when = '{"fact": "onboarding_exists"}'::jsonb,
    updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM config.workflow_version wv, config.workflow w
WHERE s.workflow_version_uid = wv.uid AND wv.workflow_uid = w.uid
  AND w.workflow_key = 'provider_site' AND wv.version_no = 1 AND s.code = 'S01';

DELETE FROM config.dependency_fact df
USING config.dependency d, config.workflow_step s, config.workflow_version wv, config.workflow w
WHERE df.dependency_uid = d.uid AND d.workflow_step_uid = s.uid AND s.workflow_version_uid = wv.uid AND wv.workflow_uid = w.uid
  AND w.workflow_key = 'provider_site' AND wv.version_no = 1 AND s.step_key = 'external_data_augmentation';

DELETE FROM config.dependency d
USING config.workflow_step s, config.workflow_version wv, config.workflow w
WHERE d.workflow_step_uid = s.uid AND s.workflow_version_uid = wv.uid AND wv.workflow_uid = w.uid
  AND w.workflow_key = 'provider_site' AND wv.version_no = 1 AND s.step_key = 'external_data_augmentation';

INSERT INTO config.dependency (created_by, updated_by, workflow_step_uid, label, condition, is_material, position)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', s.uid, 'The onboarding exists', '{"fact": "onboarding_exists"}'::jsonb, false, 1
FROM config.workflow_step s
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
WHERE w.workflow_key = 'provider_site' AND wv.version_no = 1 AND s.step_key = 'external_data_augmentation';

INSERT INTO config.dependency_fact (created_by, updated_by, dependency_uid, fact_definition_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', d.uid, fd.uid
FROM config.dependency d
JOIN config.workflow_step s ON s.uid = d.workflow_step_uid
JOIN config.workflow_version wv ON wv.uid = s.workflow_version_uid
JOIN config.workflow w ON w.uid = wv.workflow_uid
JOIN config.fact_definition fd ON fd.workflow_version_uid = wv.uid AND fd.fact_key = 'onboarding_exists'
WHERE w.workflow_key = 'provider_site' AND wv.version_no = 1 AND s.step_key = 'external_data_augmentation'
  AND d.label = 'The onboarding exists'
ON CONFLICT (dependency_uid, fact_definition_uid) DO NOTHING;

-- the child's own text for the two steps whose start and finish differ from the parent's
UPDATE config.workflow_step s
SET description = d.description,
    updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM (VALUES
  ('S01',
   'Starts when: The child site''s onboarding is created from its parent: a child has no start request of its own. Done when: The child''s onboarding record exists. A child has no entity actions: its records come from its parent and from the event that creates it. Material inputs: None of its own. If an input changes: Not applicable.'),
  ('S02',
   'Starts when: The child''s onboarding exists (S01). Done when: LexisNexis, HIBCC and the NPI registry (D&B once contracted) have been called for the site and the results checked against what Sales collected. Mismatches are flagged. The three lookups are simulated for now. Material inputs: Legal name, address, NPI. If an input changes: Before launch, call the sources again. After it, value validation (S07).')
) AS d(code, description), config.workflow_version wv, config.workflow w
WHERE s.workflow_version_uid = wv.uid AND wv.workflow_uid = w.uid
  AND w.workflow_key = 'provider_site' AND wv.version_no = 1 AND s.code = d.code;
