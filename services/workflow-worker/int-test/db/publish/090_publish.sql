-- Approve and publish version 1 of Provider Solutions, and make it current. NOT part of the normal run.
--
-- This lives in its own folder because a published version cannot change: once it runs, a re-run of the scripts in the folder
-- above (which update the draft) is refused by the database. Run it last, only when you need a published version.
--   1. approve: status approved, by the dev approver (the author is the system user, and cannot approve their own);
--   2. publish: build definition_snapshot, its SHA-256, status published;
--   3. current: the workflow's current version is this one, so a new onboarding starts on it.
-- It needs 068 and 070 first (the pins), and the trigger and customer-type assignment.
--
-- The snapshot is built here in SQL as a test fixture. In the real system the configuration service builds it. It holds what the
-- workflow controller needs to run without reading the live tables: the pinned rule versions with their markup, the pinned SLA
-- targets, every fact, every step with its dependencies, actions, change response, expiry and clock events, the provider
-- parameters, the data fields, the document types and the calendars. Elapsed times and intervals are written as text.

UPDATE config.workflow_version wv
SET status = 'approved', approved_by = '00000000-0000-0000-0002-000000000001', approved_at = now(), updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM config.workflow w
WHERE w.uid = wv.workflow_uid AND w.workflow_key IN ('provider_solutions', 'provider_site') AND wv.version_no = 1 AND wv.status = 'draft';

WITH v AS (
  SELECT wv.uid, wv.workflow_uid, wv.version_no, w.workflow_key
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key IN ('provider_solutions', 'provider_site') AND wv.version_no = 1
),
snap AS (
  SELECT v.uid, jsonb_build_object(
    'workflow_key', v.workflow_key,
    'version_no', v.version_no,
    'rule_versions', (
      SELECT coalesce(jsonb_agg(jsonb_build_object('rule', r.rule_key, 'version', rv.version_no, 'kind', r.kind,
                                                   'expression', rv.expression) ORDER BY r.rule_key), '[]'::jsonb)
      FROM config.workflow_version_rule p
      JOIN config.rule r ON r.uid = p.rule_uid
      JOIN config.rule_version rv ON rv.uid = p.rule_version_uid
      WHERE p.workflow_version_uid = v.uid),
    'sla_targets', (
      SELECT coalesce(jsonb_agg(jsonb_build_object('clock', c.clock_key, 'scope', t.config_scope,
                                                   'target', t.target_duration::text, 'warn_after', t.warn_after::text,
                                                   'business_hours', t.business_hours, 'calendar', cal.calendar_key)
                               ORDER BY c.clock_key), '[]'::jsonb)
      FROM config.workflow_version_sla_target p
      JOIN config.sla_target t ON t.uid = p.sla_target_uid
      JOIN config.sla_clock c ON c.uid = t.clock_uid
      LEFT JOIN config.calendar cal ON cal.uid = t.calendar_uid
      WHERE p.workflow_version_uid = v.uid),
    'facts', (
      SELECT coalesce(jsonb_agg(jsonb_build_object('fact_key', f.fact_key, 'label', f.label, 'scope', f.scope,
                                                   'rule', r.rule_key, 'expression', f.expression)
                               ORDER BY f.fact_key), '[]'::jsonb)
      FROM config.fact_definition f
      LEFT JOIN config.rule r ON r.uid = f.rule_uid
      WHERE f.workflow_version_uid = v.uid),
    'steps', (
      SELECT coalesce(jsonb_agg(jsonb_build_object(
        'code', s.code, 'step_key', s.step_key, 'name', s.name, 'scope', s.scope, 'who', to_jsonb(s.who),
        'enabled', s.enabled, 'done_when', s.done_when, 'documents', s.documents, 'when_satisfied', s.when_satisfied,
        'dependencies', (
          SELECT coalesce(jsonb_agg(jsonb_build_object(
            'label', d.label, 'condition', d.condition, 'is_material', d.is_material,
            'expiry', (SELECT jsonb_build_object('counts_from_document_type', dt.type_key,
                                                 'max_age', e.max_age::text, 'on_expiry', e.on_expiry)
                       FROM config.expiry_rule e
                       JOIN config.document_type dt ON dt.uid = e.counts_from_document_type_uid
                       WHERE e.dependency_uid = d.uid)) ORDER BY d.position), '[]'::jsonb)
          FROM config.dependency d WHERE d.workflow_step_uid = s.uid),
        'actions', (
          SELECT coalesce(jsonb_agg(jsonb_build_object(
            'position', a.position, 'fires_when', a.fires_when, 'action_type', a.action_type, 'queue', q.queue_key,
            'adapter_operation', ad.adapter_key || '.' || o.operation_key, 'template', t.template_key,
            'audience', au.audience_key, 'params', a.params, 'param_schema', o.param_schema,
            'timers', (
          SELECT coalesce(jsonb_agg(jsonb_build_object('kind', tm.kind, 'after', tm.after_interval::text,
                                                       'calendar', tc.calendar_key, 'repeat_gap', tm.repeat_gap::text,
                                                       'max_repeats', tm.max_repeats, 'effect', tm.effect,
                                                       'params', tm.params) ORDER BY tm.kind), '[]'::jsonb)
          FROM config.action_timer tm
          LEFT JOIN config.calendar tc ON tc.uid = tm.calendar_uid
          WHERE tm.workflow_step_action_uid = a.uid)) ORDER BY a.position), '[]'::jsonb)
          FROM config.workflow_step_action a
          LEFT JOIN config.queue q ON q.uid = a.queue_uid
          LEFT JOIN config.adapter_operation o ON o.uid = a.adapter_operation_uid
          LEFT JOIN config.adapter ad ON ad.uid = o.adapter_uid
          LEFT JOIN config.notification_template t ON t.uid = a.notification_template_uid
          LEFT JOIN config.notification_audience au ON au.uid = a.notification_audience_uid
          WHERE a.workflow_step_uid = s.uid),
        'change_response', (
          SELECT jsonb_build_object('response_automated', c.response_automated, 'response_with_person', c.response_with_person,
                                    'response_committed', c.response_committed, 'freezes_inputs', c.freezes_inputs,
                                    'freeze_note', c.freeze_note)
          FROM config.change_response c WHERE c.workflow_step_uid = s.uid),
        'clock_events', (
          SELECT coalesce(jsonb_agg(jsonb_build_object('fires_when', ce.fires_when, 'milestone', m.milestone_key,
                                                       'clock', ck.clock_key, 'effect', ce.effect)
                                    ORDER BY m.milestone_key), '[]'::jsonb)
          FROM config.workflow_step_clock_event ce
          JOIN config.sla_milestone m ON m.uid = ce.sla_milestone_uid
          JOIN config.sla_clock ck ON ck.uid = m.clock_uid
          WHERE ce.workflow_step_uid = s.uid)
      ) ORDER BY s.position), '[]'::jsonb)
      FROM config.workflow_step s WHERE s.workflow_version_uid = v.uid),
    'parameters', (
      SELECT coalesce(jsonb_object_agg(p.param_key, jsonb_build_object('value', p.value_text, 'unit', p.unit)), '{}'::jsonb)
      FROM config.config_parameter p WHERE p.config_scope = 'provider'),
    'data_fields', (
      SELECT coalesce(jsonb_agg(jsonb_build_object('field_key', d.field_key, 'data_type', d.data_type,
                                                   'writer_role', d.writer_role, 'inherit', d.inherit) ORDER BY d.field_key), '[]'::jsonb)
      FROM config.data_field d),
    'document_types', (
      SELECT coalesce(jsonb_agg(dt.type_key ORDER BY dt.type_key), '[]'::jsonb) FROM config.document_type dt),
    'document_names', (
      SELECT coalesce(jsonb_object_agg(dt.type_key, dt.name), '{}'::jsonb) FROM config.document_type dt),
    'calendars', (
      SELECT coalesce(jsonb_agg(jsonb_build_object(
        'calendar', cal.calendar_key, 'time_zone', cal.time_zone,
        'working_periods', (SELECT coalesce(jsonb_agg(jsonb_build_object('weekday', wp.weekday, 'opens', wp.opens::text,
                                                                         'closes', wp.closes::text)
                                                      ORDER BY wp.weekday, wp.opens), '[]'::jsonb)
                            FROM config.calendar_working_period wp WHERE wp.calendar_uid = cal.uid),
        'holidays', (SELECT coalesce(jsonb_agg(jsonb_build_object('date', h.holiday_date, 'opens', h.opens::text,
                                                                  'closes', h.closes::text, 'name', h.name)
                                               ORDER BY h.holiday_date), '[]'::jsonb)
                     FROM config.calendar_holiday h WHERE h.calendar_uid = cal.uid)
      ) ORDER BY cal.calendar_key), '[]'::jsonb)
      FROM config.calendar cal)
  ) AS j
  FROM v
)
UPDATE config.workflow_version wv
SET definition_snapshot = snap.j,
    snapshot_sha256 = sha256(convert_to(snap.j::text, 'UTF8')),
    status = 'published',
    published_at = now(),
    updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
FROM snap
WHERE wv.uid = snap.uid AND wv.status = 'approved';

INSERT INTO config.workflow_current_version (created_by, updated_by, workflow_uid, workflow_version_uid)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', w.uid, wv.uid
FROM config.workflow w
JOIN config.workflow_version wv ON wv.workflow_uid = w.uid AND wv.version_no = 1
WHERE w.workflow_key IN ('provider_solutions', 'provider_site') AND wv.status = 'published'
ON CONFLICT (workflow_uid) DO UPDATE SET
  workflow_version_uid = EXCLUDED.workflow_version_uid,
  updated_by = EXCLUDED.updated_by;
