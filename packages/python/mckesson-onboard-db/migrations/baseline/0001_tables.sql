-- Baseline, part 1: schemas, extension, functions, tables, constraints, foreign keys, triggers
-- Generated from the schema the old migration chain (0001 .. WF24_0001) built. Statements are fully qualified.

-- Name: audit; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA audit;
-- Name: config; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA config;
-- Name: onboard; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA onboard;
-- Name: runtime; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA runtime;
-- Name: btree_gist; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;
-- Name: reject_change(); Type: FUNCTION; Schema: audit; Owner: -
--

CREATE FUNCTION audit.reject_change() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: add a row instead of changing or deleting one', TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
END $$;
-- Name: guard_approved_rule_version(); Type: FUNCTION; Schema: config; Owner: -
--

CREATE FUNCTION config.guard_approved_rule_version() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF OLD.status IN ('approved', 'published') THEN
        IF TG_OP = 'DELETE' OR NEW.expression IS DISTINCT FROM OLD.expression OR NEW.rule_uid <> OLD.rule_uid OR NEW.version_no <> OLD.version_no THEN
            RAISE EXCEPTION 'rule_version % is approved: add a new version instead', OLD.uid USING ERRCODE = 'integrity_constraint_violation';
        END IF;
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
-- Name: guard_pinned_sla_target(); Type: FUNCTION; Schema: config; Owner: -
--

CREATE FUNCTION config.guard_pinned_sla_target() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM config.workflow_version_sla_target p WHERE p.sla_target_uid = OLD.uid) THEN
        RAISE EXCEPTION 'sla_target % is pinned by a workflow version: add a new row instead', OLD.uid USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
-- Name: guard_version_content(); Type: FUNCTION; Schema: config; Owner: -
--

CREATE FUNCTION config.guard_version_content() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    r  jsonb := to_jsonb(CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END);
    v  uuid;
    st text;
BEGIN
    IF TG_ARGV[0] = 'version' THEN
        v := (r ->> 'workflow_version_uid')::uuid;
    ELSIF TG_ARGV[0] = 'step' THEN
        SELECT s.workflow_version_uid INTO v FROM config.workflow_step s WHERE s.uid = (r ->> 'workflow_step_uid')::uuid;
    ELSE
        SELECT s.workflow_version_uid INTO v FROM config.dependency d JOIN config.workflow_step s ON s.uid = d.workflow_step_uid
         WHERE d.uid = (r ->> 'dependency_uid')::uuid;
    END IF;
    SELECT status::text INTO st FROM config.workflow_version WHERE uid = v;
    IF st IS NOT NULL AND NOT (st = ANY (string_to_array(TG_ARGV[1], ','))) THEN
        RAISE EXCEPTION 'workflow version % is %: % cannot change', v, st, TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
-- Name: guard_workflow_kind(); Type: FUNCTION; Schema: config; Owner: -
--

CREATE FUNCTION config.guard_workflow_kind() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF NEW.child_only <> OLD.child_only AND EXISTS (
        SELECT 1 FROM config.workflow_version v WHERE v.workflow_uid = OLD.uid AND v.status IN ('published', 'retired')) THEN
        RAISE EXCEPTION 'workflow % has a published version: its child_only flag cannot change', OLD.uid USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
-- Name: guard_workflow_version(); Type: FUNCTION; Schema: config; Owner: -
--

CREATE FUNCTION config.guard_workflow_version() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION 'only a draft workflow version can be deleted' USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.status IN ('published', 'retired') AND (
           NEW.workflow_uid <> OLD.workflow_uid OR NEW.version_no <> OLD.version_no
        OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
        OR NEW.definition_snapshot IS DISTINCT FROM OLD.definition_snapshot
        OR NEW.snapshot_sha256 IS DISTINCT FROM OLD.snapshot_sha256) THEN
        RAISE EXCEPTION 'a published workflow version cannot be changed, only retired' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF OLD.status = 'published' AND NEW.status NOT IN ('published', 'retired') THEN
        RAISE EXCEPTION 'a published workflow version can only move to retired' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF OLD.status = 'retired' AND NEW.status <> 'retired' THEN
        RAISE EXCEPTION 'a retired workflow version stays retired' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
-- Name: reject_update(); Type: FUNCTION; Schema: config; Owner: -
--

CREATE FUNCTION config.reject_update() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: add a row instead of changing one', TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
END $$;
-- Name: set_deactivated_at(); Type: FUNCTION; Schema: onboard; Owner: -
--

CREATE FUNCTION onboard.set_deactivated_at() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF NEW.is_active THEN
    NEW.deactivated_at = NULL;
  ELSIF TG_OP = 'INSERT' THEN
    NEW.deactivated_at = COALESCE(NEW.deactivated_at, now());
  ELSIF OLD.is_active THEN
    NEW.deactivated_at = now();
  ELSE
    NEW.deactivated_at = COALESCE(OLD.deactivated_at, now());
  END IF;
  RETURN NEW;
END;
$$;
-- Name: set_updated_at(); Type: FUNCTION; Schema: onboard; Owner: -
--

CREATE FUNCTION onboard.set_updated_at() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  NEW.updated_at = now();
  RETURN NEW;
END;
$$;
-- Name: tenant_protect_internal(); Type: FUNCTION; Schema: onboard; Owner: -
--

CREATE FUNCTION onboard.tenant_protect_internal() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF OLD.uid IN ('00000000-0000-0000-0000-000000010000', '00000000-0000-0000-0000-000000020000', '00000000-0000-0000-0000-000000030000') THEN
    RAISE EXCEPTION 'A reserved internal tenant cannot be deleted or renumbered';
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$;
-- Name: tenant_protect_type(); Type: FUNCTION; Schema: onboard; Owner: -
--

CREATE FUNCTION onboard.tenant_protect_type() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM onboard.user_tenant WHERE tenant_uid = OLD.uid) THEN
    RAISE EXCEPTION 'A tenant with members cannot change type'
      USING ERRCODE = 'check_violation', CONSTRAINT = 'user_tenant_type_match';
  END IF;
  RETURN NEW;
END;
$$;
-- Name: user_protect_type(); Type: FUNCTION; Schema: onboard; Owner: -
--

CREATE FUNCTION onboard.user_protect_type() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM onboard.user_tenant WHERE user_uid = OLD.uid) THEN
    RAISE EXCEPTION 'A user with tenant memberships cannot change type'
      USING ERRCODE = 'check_violation', CONSTRAINT = 'user_tenant_type_match';
  END IF;
  RETURN NEW;
END;
$$;
-- Name: user_tenant_check_type(); Type: FUNCTION; Schema: onboard; Owner: -
--

CREATE FUNCTION onboard.user_tenant_check_type() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
  u text;
  t text;
BEGIN
  SELECT user_type INTO u FROM onboard."user" WHERE uid = NEW.user_uid FOR SHARE;
  SELECT tenant_type INTO t FROM onboard.tenant WHERE uid = NEW.tenant_uid FOR SHARE;
  IF u IS NOT NULL AND t IS NOT NULL AND u <> t THEN
    RAISE EXCEPTION 'A % user cannot belong to a % tenant', u, t
      USING ERRCODE = 'check_violation', CONSTRAINT = 'user_tenant_type_match';
  END IF;
  RETURN NEW;
END;
$$;
-- Name: check_child_onboarding(); Type: FUNCTION; Schema: runtime; Owner: -
--

CREATE FUNCTION runtime.check_child_onboarding() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF NEW.parent_onboarding_case_uid IS NULL AND EXISTS (
        SELECT 1 FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid
         WHERE v.uid = NEW.workflow_version_uid AND w.child_only) THEN
        RAISE EXCEPTION 'workflow version % belongs to a child-only workflow: the onboarding needs a parent', NEW.workflow_version_uid USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF NEW.parent_onboarding_case_uid IS NOT NULL AND EXISTS (
        SELECT 1 FROM runtime.onboarding_case p WHERE p.uid = NEW.parent_onboarding_case_uid AND p.parent_onboarding_case_uid IS NOT NULL) THEN
        RAISE EXCEPTION 'onboarding % is already a child: a child cannot have children', NEW.parent_onboarding_case_uid USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
-- Name: check_value_type(); Type: FUNCTION; Schema: runtime; Owner: -
--

CREATE FUNCTION runtime.check_value_type() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    t text;
    ok boolean;
BEGIN
    SELECT data_type INTO t FROM config.data_field WHERE uid = NEW.data_field_uid;
    ok := CASE t
              WHEN 'numeric' THEN NEW.value_numeric IS NOT NULL
              WHEN 'date'    THEN NEW.value_date IS NOT NULL
              WHEN 'boolean' THEN NEW.value_boolean IS NOT NULL
              WHEN 'json'    THEN NEW.value_json IS NOT NULL
              ELSE NEW.value_text IS NOT NULL
          END;
    IF NOT ok THEN
        RAISE EXCEPTION 'the value does not match the data type % of its data field', t USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
-- Name: keep_workflow_version(); Type: FUNCTION; Schema: runtime; Owner: -
--

CREATE FUNCTION runtime.keep_workflow_version() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF NEW.workflow_version_uid <> OLD.workflow_version_uid THEN
        RAISE EXCEPTION 'the workflow version of an onboarding is pinned at start and never changed' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
-- Name: onboarding_case_check_owning_tenant(); Type: FUNCTION; Schema: runtime; Owner: -
--

CREATE FUNCTION runtime.onboarding_case_check_owning_tenant() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
  owner_type text;
BEGIN
  IF NEW.owning_tenant_uid IS NULL THEN
    RETURN NEW;  -- NOT NULL reports it
  END IF;
  SELECT tenant_type INTO owner_type FROM onboard.tenant WHERE uid = NEW.owning_tenant_uid;
  IF owner_type IS DISTINCT FROM 'internal' THEN
    RAISE EXCEPTION 'An onboarding case must be owned by an internal tenant (owning_tenant_uid)'
      USING ERRCODE = 'check_violation', CONSTRAINT = 'onboarding_case_owning_tenant_internal_ck';
  END IF;
  RETURN NEW;
END
$$;

-- Name: audit_log; Type: TABLE; Schema: audit; Owner: -
--

CREATE TABLE audit.audit_log (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    occurred_at timestamp with time zone DEFAULT now() NOT NULL,
    action text NOT NULL,
    entity_type text NOT NULL,
    entity_uid text,
    case_ref text,
    tenant_uid uuid,
    actor_uid uuid,
    actor_service text,
    idp_user_id text,
    session_uid uuid,
    old_values jsonb,
    new_values jsonb,
    changed_fields text[] DEFAULT '{}'::text[] NOT NULL,
    rule_version text,
    reason text,
    request_id text,
    route text,
    CONSTRAINT audit_log_action_ck CHECK ((action = ANY (ARRAY['create'::text, 'update'::text, 'delete'::text, 'status_change'::text, 'override'::text, 'approve'::text, 'publish'::text]))),
    CONSTRAINT audit_log_actor_ck CHECK (((actor_uid IS NOT NULL) OR (actor_service IS NOT NULL))),
    CONSTRAINT audit_log_entity_type_ck CHECK ((length(btrim(entity_type)) > 0)),
    CONSTRAINT audit_log_override_ck CHECK (((action <> 'override'::text) OR ((actor_uid IS NOT NULL) AND (length(btrim(COALESCE(reason, ''::text))) > 0))))
);
-- Name: adapter; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.adapter (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    adapter_key text NOT NULL,
    name text NOT NULL,
    owner_system text NOT NULL,
    CONSTRAINT adapter_adapter_key_ck CHECK ((adapter_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT adapter_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: adapter_operation; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.adapter_operation (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    adapter_uid uuid NOT NULL,
    operation_key text NOT NULL,
    param_schema jsonb NOT NULL,
    idempotent boolean DEFAULT false NOT NULL,
    default_timeout interval,
    max_attempts smallint DEFAULT 5 NOT NULL,
    backoff_seconds integer DEFAULT 30 NOT NULL,
    CONSTRAINT adapter_operation_backoff_seconds_ck CHECK ((backoff_seconds >= 0)),
    CONSTRAINT adapter_operation_max_attempts_ck CHECK ((max_attempts > 0)),
    CONSTRAINT adapter_operation_operation_key_ck CHECK ((operation_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT adapter_operation_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: calendar; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.calendar (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    calendar_key text NOT NULL,
    time_zone text NOT NULL,
    CONSTRAINT calendar_calendar_key_ck CHECK ((calendar_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT calendar_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: calendar_holiday; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.calendar_holiday (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    calendar_uid uuid NOT NULL,
    holiday_date date NOT NULL,
    opens time without time zone,
    closes time without time zone,
    name text NOT NULL,
    CONSTRAINT calendar_holiday_opens_ck CHECK (((opens IS NULL) = (closes IS NULL))),
    CONSTRAINT calendar_holiday_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: calendar_working_period; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.calendar_working_period (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    calendar_uid uuid NOT NULL,
    weekday smallint NOT NULL,
    opens time without time zone NOT NULL,
    closes time without time zone NOT NULL,
    CONSTRAINT calendar_working_period_closes_ck CHECK ((closes > opens)),
    CONSTRAINT calendar_working_period_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT calendar_working_period_weekday_ck CHECK (((weekday >= 1) AND (weekday <= 7)))
);
-- Name: case_view_field; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.case_view_field (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    template_uid uuid NOT NULL,
    data_field_uid uuid NOT NULL,
    "position" integer NOT NULL
);
-- Name: case_view_role; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.case_view_role (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    role text NOT NULL,
    template_code text NOT NULL
);
-- Name: case_view_template; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.case_view_template (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    code text NOT NULL,
    version_no integer NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    name text NOT NULL,
    department text,
    header_fields jsonb DEFAULT '[]'::jsonb NOT NULL,
    published_at timestamp with time zone,
    published_by uuid,
    CONSTRAINT case_view_template_code_ck CHECK ((code ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT case_view_template_status_ck CHECK ((status = ANY (ARRAY['draft'::text, 'published'::text, 'superseded'::text])))
);
-- Name: change_response; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.change_response (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_step_uid uuid NOT NULL,
    response_automated text DEFAULT 'rerun'::text NOT NULL,
    response_with_person text DEFAULT 'flag_person'::text NOT NULL,
    response_committed text DEFAULT 'raise_change'::text NOT NULL,
    freezes_inputs boolean DEFAULT false NOT NULL,
    freeze_note text,
    CONSTRAINT change_response_response_automated_ck CHECK ((response_automated = ANY (ARRAY['rerun'::text, 'flag_person'::text, 'raise_change'::text]))),
    CONSTRAINT change_response_response_automated_ck2 CHECK ((response_automated = ANY (ARRAY['rerun'::text, 'flag_person'::text]))),
    CONSTRAINT change_response_response_committed_ck CHECK ((response_committed = ANY (ARRAY['rerun'::text, 'flag_person'::text, 'raise_change'::text]))),
    CONSTRAINT change_response_response_committed_ck2 CHECK ((response_committed = 'raise_change'::text)),
    CONSTRAINT change_response_response_with_person_ck CHECK ((response_with_person = ANY (ARRAY['rerun'::text, 'flag_person'::text, 'raise_change'::text]))),
    CONSTRAINT change_response_response_with_person_ck2 CHECK ((response_with_person = 'flag_person'::text)),
    CONSTRAINT change_response_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: config_change_log; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.config_change_log (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    retention_days integer,
    table_name text NOT NULL,
    row_uid uuid NOT NULL,
    action text NOT NULL,
    old_values jsonb,
    new_values jsonb,
    txn_id bigint,
    reason text,
    CONSTRAINT config_change_log_action_ck CHECK ((action = ANY (ARRAY['insert'::text, 'update'::text, 'delete'::text, 'approve'::text, 'publish'::text]))),
    CONSTRAINT config_change_log_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: config_parameter; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.config_parameter (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    param_key text NOT NULL,
    config_scope text NOT NULL,
    value_text text NOT NULL,
    unit text,
    CONSTRAINT config_parameter_config_scope_ck CHECK ((config_scope = ANY (ARRAY['foundation'::text, 'provider'::text, 'scs'::text]))),
    CONSTRAINT config_parameter_param_key_ck CHECK ((param_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT config_parameter_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: customer_type; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.customer_type (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    customer_type_key text NOT NULL,
    name text NOT NULL,
    description text,
    CONSTRAINT customer_type_customer_type_key_ck CHECK ((customer_type_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT customer_type_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: data_field; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.data_field (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    field_key text NOT NULL,
    label text NOT NULL,
    data_type text NOT NULL,
    writer_role text NOT NULL,
    sensitivity text DEFAULT 'internal'::text NOT NULL,
    is_pii boolean DEFAULT false NOT NULL,
    lockable boolean DEFAULT false NOT NULL,
    inherit boolean DEFAULT true NOT NULL,
    CONSTRAINT data_field_data_type_ck CHECK ((data_type = ANY (ARRAY['text'::text, 'numeric'::text, 'date'::text, 'boolean'::text, 'code'::text, 'identifier'::text, 'json'::text]))),
    CONSTRAINT data_field_field_key_ck CHECK ((field_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT data_field_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT data_field_sensitivity_ck CHECK ((sensitivity = ANY (ARRAY['public'::text, 'internal'::text, 'confidential'::text, 'restricted'::text])))
);
-- Name: dependency; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.dependency (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_step_uid uuid NOT NULL,
    label text NOT NULL,
    condition jsonb NOT NULL,
    expression_language smallint DEFAULT 1 NOT NULL,
    is_material boolean DEFAULT false NOT NULL,
    "position" integer DEFAULT 1 NOT NULL,
    CONSTRAINT dependency_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: dependency_fact; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.dependency_fact (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    dependency_uid uuid NOT NULL,
    fact_definition_uid uuid NOT NULL,
    CONSTRAINT dependency_fact_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: document_requirement; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.document_requirement (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    customer_type_uid uuid NOT NULL,
    document_type_uid uuid NOT NULL,
    required boolean DEFAULT true NOT NULL,
    CONSTRAINT document_requirement_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: document_type; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.document_type (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    type_key text NOT NULL,
    name text NOT NULL,
    ai_fields text[],
    owner_role text,
    CONSTRAINT document_type_owner_role_ck CHECK (((owner_role IS NULL) OR (owner_role ~ '^[a-z][a-z0-9_.]*$'::text))),
    CONSTRAINT document_type_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT document_type_type_key_ck CHECK ((type_key ~ '^[a-z0-9_]+$'::text))
);
-- Name: document_type_version; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.document_type_version (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    document_type_uid uuid NOT NULL,
    version_no integer NOT NULL,
    content_type_rule text DEFAULT '^(application/pdf|image/(png|jpeg))$'::text NOT NULL,
    max_file_size_bytes bigint NOT NULL,
    coverage_months integer,
    esign_template_ref text,
    ai_check_enabled boolean DEFAULT false NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    approved_by uuid,
    approved_at timestamp with time zone,
    valid_from date DEFAULT CURRENT_DATE NOT NULL,
    valid_to date,
    CONSTRAINT document_type_version_coverage_ck CHECK (((coverage_months IS NULL) OR (coverage_months > 0))),
    CONSTRAINT document_type_version_max_size_ck CHECK ((max_file_size_bytes > 0)),
    CONSTRAINT document_type_version_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT document_type_version_rule_ck CHECK ((content_type_rule <> ''::text)),
    CONSTRAINT document_type_version_status_ck CHECK ((status = ANY (ARRAY['draft'::text, 'in_review'::text, 'approved'::text, 'published'::text, 'retired'::text]))),
    CONSTRAINT document_type_version_status_ck2 CHECK (((status <> ALL (ARRAY['approved'::text, 'published'::text])) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL)))),
    CONSTRAINT document_type_version_valid_ck CHECK (((valid_to IS NULL) OR (valid_to >= valid_from))),
    CONSTRAINT document_type_version_version_no_ck CHECK ((version_no >= 1))
);
-- Name: event_definition; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.event_definition (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    event_type text NOT NULL,
    source_system text NOT NULL,
    topic text,
    correlation_path text NOT NULL,
    status_path text,
    statuses text[],
    description text,
    dedupe_rule jsonb,
    CONSTRAINT event_definition_dedupe_rule_ck CHECK (((dedupe_rule IS NULL) OR (jsonb_typeof(dedupe_rule) = 'object'::text))),
    CONSTRAINT event_definition_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: event_prerequisite_action; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.event_prerequisite_action (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    event_definition_uid uuid NOT NULL,
    "position" integer DEFAULT 1 NOT NULL,
    action_type text NOT NULL,
    params jsonb DEFAULT '{}'::jsonb NOT NULL,
    enabled boolean DEFAULT true NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    approved_by uuid,
    approved_at timestamp with time zone,
    CONSTRAINT event_prerequisite_action_action_type_ck CHECK ((action_type = ANY (ARRAY['create_tenant'::text, 'create_onboarding'::text, 'create_user'::text, 'create_account'::text, 'record_values'::text, 'record_decision'::text, 'record_document'::text, 'add_external_ref'::text, 'record_identifier'::text, 'record_value_check'::text, 'restart_step'::text, 'assign_owner'::text, 'complete_tasks'::text, 'check_start_event'::text]))),
    CONSTRAINT event_prerequisite_action_approved_by_ck CHECK (((approved_by IS NULL) OR (approved_by <> created_by))),
    CONSTRAINT event_prerequisite_action_params_ck CHECK ((jsonb_typeof(params) = 'object'::text)),
    CONSTRAINT event_prerequisite_action_position_ck CHECK (("position" >= 1)),
    CONSTRAINT event_prerequisite_action_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT event_prerequisite_action_status_ck CHECK ((status = ANY (ARRAY['draft'::text, 'in_review'::text, 'approved'::text, 'published'::text, 'retired'::text]))),
    CONSTRAINT event_prerequisite_action_status_ck2 CHECK (((status <> ALL (ARRAY['approved'::text, 'published'::text])) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL))))
);
-- Name: exception_type; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.exception_type (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    type_key text NOT NULL,
    name text NOT NULL,
    default_severity text NOT NULL,
    requires_note boolean DEFAULT true NOT NULL,
    customer_message_template_uid uuid,
    CONSTRAINT exception_type_default_severity_ck CHECK ((default_severity = ANY (ARRAY['low'::text, 'medium'::text, 'high'::text]))),
    CONSTRAINT exception_type_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT exception_type_type_key_ck CHECK ((type_key ~ '^[a-z0-9_]+$'::text))
);
-- Name: expiry_rule; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.expiry_rule (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    dependency_uid uuid NOT NULL,
    counts_from_field_uid uuid,
    counts_from_document_type_uid uuid,
    max_age interval NOT NULL,
    on_expiry text DEFAULT 'resign'::text NOT NULL,
    CONSTRAINT expiry_rule_counts_from_field_uid_ck CHECK ((num_nonnulls(counts_from_field_uid, counts_from_document_type_uid) = 1)),
    CONSTRAINT expiry_rule_on_expiry_ck CHECK ((on_expiry = ANY (ARRAY['resign'::text, 'flag_person'::text]))),
    CONSTRAINT expiry_rule_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: fact_definition; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.fact_definition (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_version_uid uuid NOT NULL,
    fact_key text NOT NULL,
    label text NOT NULL,
    scope text NOT NULL,
    expression jsonb NOT NULL,
    expression_language smallint DEFAULT 1 NOT NULL,
    rule_uid uuid,
    description text,
    CONSTRAINT fact_definition_fact_key_ck CHECK ((fact_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT fact_definition_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT fact_definition_scope_ck CHECK ((scope = ANY (ARRAY['onboarding'::text, 'account'::text, 'document'::text, 'value'::text, 'form'::text])))
);
-- Name: milestone; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.milestone (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_version_uid uuid NOT NULL,
    function_key text NOT NULL,
    function_label text NOT NULL,
    function_position smallint NOT NULL,
    "position" smallint NOT NULL,
    milestone_key text NOT NULL,
    label text NOT NULL,
    fact_key text NOT NULL,
    CONSTRAINT milestone_function_key_ck CHECK ((function_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT milestone_milestone_key_ck CHECK ((milestone_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT milestone_position_ck CHECK ((("position" >= 1) AND (function_position >= 1))),
    CONSTRAINT milestone_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: notification_audience; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.notification_audience (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    audience_key text NOT NULL,
    audience_kind text NOT NULL,
    role_key text,
    CONSTRAINT notification_audience_audience_key_ck CHECK ((audience_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT notification_audience_audience_kind_ck CHECK ((audience_kind = ANY (ARRAY['role'::text, 'customer_contact'::text, 'task_owner'::text, 'team_lead_of_assignee'::text]))),
    CONSTRAINT notification_audience_audience_kind_ck2 CHECK (((audience_kind <> 'role'::text) OR (role_key IS NOT NULL))),
    CONSTRAINT notification_audience_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT notification_audience_role_key_ck CHECK ((role_key ~ '^[a-z0-9_]+$'::text))
);
-- Name: notification_template; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.notification_template (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    template_key text NOT NULL,
    channel text NOT NULL,
    language text DEFAULT 'en'::text NOT NULL,
    subject text,
    body text NOT NULL,
    CONSTRAINT notification_template_channel_ck CHECK ((channel = ANY (ARRAY['email'::text, 'in_app'::text]))),
    CONSTRAINT notification_template_language_ck CHECK ((language ~ '^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$'::text)),
    CONSTRAINT notification_template_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT notification_template_template_key_ck CHECK ((template_key ~ '^[a-z0-9_]+$'::text))
);
-- Name: onboarding_settings; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.onboarding_settings (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    version_no integer NOT NULL,
    settings jsonb NOT NULL,
    status text NOT NULL,
    is_current boolean DEFAULT false NOT NULL,
    hold_reason text,
    base_version_no integer,
    decision_reason text,
    decided_by uuid,
    decided_at timestamp with time zone,
    CONSTRAINT onboarding_settings_decided_by_ck CHECK (((status <> 'current'::text) OR (decided_by IS NULL) OR (decided_by <> created_by))),
    CONSTRAINT onboarding_settings_is_current_ck CHECK ((is_current = (status = 'current'::text))),
    CONSTRAINT onboarding_settings_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT onboarding_settings_settings_ck CHECK ((jsonb_typeof(settings) = 'object'::text)),
    CONSTRAINT onboarding_settings_status_ck CHECK ((status = ANY (ARRAY['current'::text, 'superseded'::text, 'held'::text, 'rejected'::text]))),
    CONSTRAINT onboarding_settings_version_no_ck CHECK ((version_no >= 1))
);
-- Name: queue; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.queue (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    queue_key text NOT NULL,
    name text NOT NULL,
    calendar_uid uuid,
    priority_weight integer DEFAULT 1 NOT NULL,
    roles text[] NOT NULL,
    CONSTRAINT queue_queue_key_ck CHECK ((queue_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT queue_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: reason_code; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.reason_code (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    code_key text NOT NULL,
    scope text NOT NULL,
    name text NOT NULL,
    CONSTRAINT reason_code_code_key_ck CHECK ((code_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT reason_code_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT reason_code_scope_ck CHECK ((scope = ANY (ARRAY['cancel'::text, 'hold'::text])))
);
-- Name: rule; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.rule (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    rule_key text NOT NULL,
    name text NOT NULL,
    kind text NOT NULL,
    owner_function text NOT NULL,
    description text,
    CONSTRAINT rule_kind_ck CHECK ((kind = ANY (ARRAY['decision'::text, 'condition'::text, 'calculation'::text]))),
    CONSTRAINT rule_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT rule_rule_key_ck CHECK ((rule_key ~ '^[a-z0-9_]+$'::text))
);
-- Name: rule_version; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.rule_version (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    rule_uid uuid NOT NULL,
    version_no integer NOT NULL,
    expression jsonb NOT NULL,
    expression_language smallint DEFAULT 1 NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    approved_by uuid,
    approved_at timestamp with time zone,
    CONSTRAINT rule_version_approved_by_ck CHECK (((approved_by IS NULL) OR (approved_by <> created_by))),
    CONSTRAINT rule_version_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT rule_version_status_ck CHECK ((status = ANY (ARRAY['draft'::text, 'in_review'::text, 'approved'::text, 'published'::text, 'retired'::text]))),
    CONSTRAINT rule_version_status_ck2 CHECK (((status <> ALL (ARRAY['approved'::text, 'published'::text])) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL))))
);
-- Name: sla_clock; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.sla_clock (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    clock_key text NOT NULL,
    name text NOT NULL,
    description text,
    CONSTRAINT sla_clock_clock_key_ck CHECK ((clock_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT sla_clock_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: sla_milestone; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.sla_milestone (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    milestone_key text NOT NULL,
    clock_uid uuid NOT NULL,
    name text NOT NULL,
    CONSTRAINT sla_milestone_milestone_key_ck CHECK ((milestone_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT sla_milestone_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: sla_target; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.sla_target (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    clock_uid uuid NOT NULL,
    config_scope text NOT NULL,
    customer_type_uid uuid,
    target_duration interval NOT NULL,
    warn_after interval,
    business_hours boolean DEFAULT true NOT NULL,
    calendar_uid uuid,
    CONSTRAINT sla_target_business_hours_ck CHECK ((business_hours = (calendar_uid IS NOT NULL))),
    CONSTRAINT sla_target_config_scope_ck CHECK ((config_scope = ANY (ARRAY['foundation'::text, 'provider'::text, 'scs'::text]))),
    CONSTRAINT sla_target_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT sla_target_warn_after_ck CHECK (((warn_after IS NULL) OR (warn_after < target_duration)))
);
-- Name: task_type; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.task_type (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    code text NOT NULL,
    name text NOT NULL,
    department text NOT NULL,
    match_title text,
    assign_within_minutes integer NOT NULL,
    repeat_every_minutes integer NOT NULL,
    business_hours_only boolean DEFAULT true NOT NULL,
    enabled boolean DEFAULT true NOT NULL,
    CONSTRAINT task_type_assign_within_ck CHECK ((assign_within_minutes > 0)),
    CONSTRAINT task_type_code_ck CHECK ((code ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT task_type_department_ck CHECK ((department = ANY (ARRAY['credit'::text, 'mdm'::text, 'gpo'::text, 'technology'::text, 'customer_success'::text]))),
    CONSTRAINT task_type_repeat_ck CHECK ((repeat_every_minutes > 0))
);
-- Name: wizard_step; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.wizard_step (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    config_scope text NOT NULL,
    customer_type_uid uuid,
    step_key text NOT NULL,
    name text NOT NULL,
    "position" integer NOT NULL,
    is_enabled boolean DEFAULT true NOT NULL,
    kind text DEFAULT 'questions'::text NOT NULL,
    version_no integer DEFAULT 1 NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    approved_by uuid,
    approved_at timestamp with time zone,
    CONSTRAINT wizard_step_config_scope_ck CHECK ((config_scope = ANY (ARRAY['foundation'::text, 'provider'::text, 'scs'::text]))),
    CONSTRAINT wizard_step_kind_ck CHECK ((kind = ANY (ARRAY['questions'::text, 'documents'::text]))),
    CONSTRAINT wizard_step_position_ck CHECK (("position" >= 1)),
    CONSTRAINT wizard_step_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT wizard_step_status_ck CHECK ((status = ANY (ARRAY['draft'::text, 'in_review'::text, 'approved'::text, 'published'::text, 'retired'::text]))),
    CONSTRAINT wizard_step_status_ck2 CHECK (((status <> ALL (ARRAY['approved'::text, 'published'::text])) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL)))),
    CONSTRAINT wizard_step_step_key_ck CHECK ((step_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT wizard_step_version_no_ck CHECK ((version_no >= 1))
);
-- Name: wizard_step_field; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.wizard_step_field (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    wizard_step_uid uuid NOT NULL,
    data_field_uid uuid NOT NULL,
    "position" integer NOT NULL,
    is_required boolean DEFAULT true NOT NULL,
    CONSTRAINT wizard_step_field_position_ck CHECK (("position" >= 1)),
    CONSTRAINT wizard_step_field_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: workflow; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.workflow (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_key text NOT NULL,
    name text NOT NULL,
    config_scope text NOT NULL,
    description text,
    child_only boolean DEFAULT false NOT NULL,
    CONSTRAINT workflow_config_scope_ck CHECK ((config_scope = ANY (ARRAY['foundation'::text, 'provider'::text, 'scs'::text]))),
    CONSTRAINT workflow_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT workflow_workflow_key_ck CHECK ((workflow_key ~ '^[a-z0-9_]+$'::text))
);
-- Name: workflow_current_version; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.workflow_current_version (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_uid uuid NOT NULL,
    workflow_version_uid uuid NOT NULL,
    CONSTRAINT workflow_current_version_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: workflow_for_customer_type; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.workflow_for_customer_type (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    config_scope text NOT NULL,
    customer_type_uid uuid,
    workflow_uid uuid NOT NULL,
    for_child boolean DEFAULT false NOT NULL,
    valid_from timestamp with time zone DEFAULT now() NOT NULL,
    valid_to timestamp with time zone,
    status text DEFAULT 'draft'::text NOT NULL,
    approved_by uuid,
    approved_at timestamp with time zone,
    CONSTRAINT workflow_for_customer_type_approved_by_ck CHECK (((approved_by IS NULL) OR (approved_by <> created_by))),
    CONSTRAINT workflow_for_customer_type_config_scope_ck CHECK ((config_scope = ANY (ARRAY['foundation'::text, 'provider'::text, 'scs'::text]))),
    CONSTRAINT workflow_for_customer_type_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT workflow_for_customer_type_status_ck CHECK ((status = ANY (ARRAY['draft'::text, 'in_review'::text, 'approved'::text, 'published'::text, 'retired'::text]))),
    CONSTRAINT workflow_for_customer_type_status_ck2 CHECK (((status <> ALL (ARRAY['approved'::text, 'published'::text])) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL))))
);
-- Name: workflow_step; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.workflow_step (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_version_uid uuid NOT NULL,
    step_key text NOT NULL,
    code text NOT NULL,
    name text NOT NULL,
    scope text NOT NULL,
    who text[] NOT NULL,
    done_when jsonb NOT NULL,
    expression_language smallint DEFAULT 1 NOT NULL,
    group_label text,
    "position" integer DEFAULT 1 NOT NULL,
    enabled boolean DEFAULT true NOT NULL,
    description text,
    documents jsonb DEFAULT '[]'::jsonb NOT NULL,
    when_satisfied text DEFAULT 'run'::text NOT NULL,
    CONSTRAINT workflow_step_documents_ck CHECK ((jsonb_typeof(documents) = 'array'::text)),
    CONSTRAINT workflow_step_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT workflow_step_scope_ck CHECK ((scope = ANY (ARRAY['onboarding'::text, 'account'::text, 'document'::text, 'value'::text, 'form'::text]))),
    CONSTRAINT workflow_step_step_key_ck CHECK ((step_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT workflow_step_when_satisfied_ck CHECK ((when_satisfied = ANY (ARRAY['skip'::text, 'run'::text])))
);
-- Name: workflow_step_action; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.workflow_step_action (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_step_uid uuid NOT NULL,
    "position" integer DEFAULT 1 NOT NULL,
    fires_when text DEFAULT 'on_start'::text NOT NULL,
    action_type text NOT NULL,
    queue_uid uuid,
    adapter_operation_uid uuid,
    notification_template_uid uuid,
    notification_audience_uid uuid,
    params jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT workflow_step_action_action_type_ck CHECK ((action_type = ANY (ARRAY['create_task'::text, 'call_adapter'::text, 'send_notice'::text, 'invite_user'::text, 'create_credit_application'::text, 'send_credit_package'::text, 'flag_change'::text, 'schedule_event'::text]))),
    CONSTRAINT workflow_step_action_action_type_ck2 CHECK ((action_type <> 'flag_change'::text)),
    CONSTRAINT workflow_step_action_action_type_ck4 CHECK (((action_type <> 'call_adapter'::text) OR (adapter_operation_uid IS NOT NULL))),
    CONSTRAINT workflow_step_action_action_type_ck5 CHECK (((action_type <> 'send_notice'::text) OR (notification_template_uid IS NOT NULL))),
    CONSTRAINT workflow_step_action_fires_when_ck CHECK ((fires_when = ANY (ARRAY['on_start'::text, 'on_done'::text, 'on_event'::text]))),
    CONSTRAINT workflow_step_action_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: workflow_step_clock_event; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.workflow_step_clock_event (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_step_uid uuid NOT NULL,
    fires_when text DEFAULT 'on_done'::text NOT NULL,
    sla_milestone_uid uuid NOT NULL,
    effect text NOT NULL,
    CONSTRAINT workflow_step_clock_event_effect_ck CHECK ((effect = ANY (ARRAY['start'::text, 'pause'::text, 'stop'::text]))),
    CONSTRAINT workflow_step_clock_event_fires_when_ck CHECK ((fires_when = ANY (ARRAY['on_start'::text, 'on_done'::text, 'on_stale'::text]))),
    CONSTRAINT workflow_step_clock_event_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: workflow_version; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.workflow_version (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_uid uuid NOT NULL,
    version_no integer NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    approved_by uuid,
    approved_at timestamp with time zone,
    published_at timestamp with time zone,
    definition_snapshot jsonb,
    snapshot_sha256 bytea,
    CONSTRAINT workflow_version_approved_by_ck CHECK (((approved_by IS NULL) OR (approved_by <> created_by))),
    CONSTRAINT workflow_version_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT workflow_version_status_ck CHECK ((status = ANY (ARRAY['draft'::text, 'in_review'::text, 'approved'::text, 'published'::text, 'retired'::text]))),
    CONSTRAINT workflow_version_status_ck2 CHECK (((status <> 'published'::text) OR (definition_snapshot IS NOT NULL))),
    CONSTRAINT workflow_version_status_ck3 CHECK (((status <> 'published'::text) OR (snapshot_sha256 IS NOT NULL))),
    CONSTRAINT workflow_version_status_ck4 CHECK (((status <> ALL (ARRAY['approved'::text, 'published'::text])) OR ((approved_by IS NOT NULL) AND (approved_at IS NOT NULL))))
);
-- Name: workflow_version_rule; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.workflow_version_rule (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_version_uid uuid NOT NULL,
    rule_uid uuid NOT NULL,
    rule_version_uid uuid NOT NULL,
    CONSTRAINT workflow_version_rule_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: workflow_version_sla_target; Type: TABLE; Schema: config; Owner: -
--

CREATE TABLE config.workflow_version_sla_target (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    workflow_version_uid uuid NOT NULL,
    sla_target_uid uuid NOT NULL,
    CONSTRAINT workflow_version_sla_target_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: auth_group; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard.auth_group (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    group_name text NOT NULL,
    description text,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    role_type text NOT NULL,
    deactivated_at timestamp with time zone,
    CONSTRAINT auth_group_deactivated_ck CHECK ((is_active = (deactivated_at IS NULL))),
    CONSTRAINT auth_group_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT auth_group_role_type_ck CHECK ((role_type = ANY (ARRAY['internal'::text, 'external'::text])))
);
-- Name: auth_group_permission; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard.auth_group_permission (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    group_uid uuid NOT NULL,
    permission_uid uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    is_active boolean DEFAULT true NOT NULL,
    deactivated_at timestamp with time zone,
    CONSTRAINT auth_group_permission_deactivated_ck CHECK ((is_active = (deactivated_at IS NULL))),
    CONSTRAINT auth_group_permission_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: auth_permission; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard.auth_permission (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    code text NOT NULL,
    description text,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    deactivated_at timestamp with time zone,
    CONSTRAINT auth_permission_deactivated_ck CHECK ((is_active = (deactivated_at IS NULL))),
    CONSTRAINT auth_permission_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: inactive_user_report_item; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard.inactive_user_report_item (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    job_run_uid uuid NOT NULL,
    user_uid uuid NOT NULL,
    user_status text NOT NULL,
    inactive_since timestamp with time zone NOT NULL,
    days_inactive integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    CONSTRAINT inactive_user_report_item_days_ck CHECK ((days_inactive >= 0)),
    CONSTRAINT inactive_user_report_item_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: job_run; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard.job_run (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    job_name text NOT NULL,
    status text DEFAULT 'running'::text NOT NULL,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    finished_at timestamp with time zone,
    error_type text,
    result jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    CONSTRAINT job_run_error_ck CHECK (((error_type IS NULL) OR (status = 'failed'::text))),
    CONSTRAINT job_run_finished_ck CHECK (((status = 'running'::text) = (finished_at IS NULL))),
    CONSTRAINT job_run_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT job_run_status_ck CHECK ((status = ANY (ARRAY['running'::text, 'succeeded'::text, 'failed'::text])))
);
-- Name: tenant; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard.tenant (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_code character varying(25) NOT NULL,
    tenant_type text NOT NULL,
    name text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    CONSTRAINT tenant_code_format_ck CHECK (((tenant_code)::text ~ '^[A-Z][A-Z0-9_]{1,24}$'::text)),
    CONSTRAINT tenant_internal_active_ck CHECK (((uid <> ALL (ARRAY['00000000-0000-0000-0000-000000010000'::uuid, '00000000-0000-0000-0000-000000020000'::uuid, '00000000-0000-0000-0000-000000030000'::uuid])) OR (status = 'active'::text))),
    CONSTRAINT tenant_reserved_uid_ck CHECK (((uid <> ALL (ARRAY['00000000-0000-0000-0000-000000010000'::uuid, '00000000-0000-0000-0000-000000020000'::uuid, '00000000-0000-0000-0000-000000030000'::uuid])) OR (tenant_type = 'internal'::text))),
    CONSTRAINT tenant_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT tenant_status_ck CHECK ((status = ANY (ARRAY['active'::text, 'disabled'::text]))),
    CONSTRAINT tenant_type_ck CHECK ((tenant_type = ANY (ARRAY['internal'::text, 'external'::text])))
);
-- Name: user; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard."user" (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    user_type text NOT NULL,
    email text NOT NULL,
    display_name text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    last_login_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    CONSTRAINT user_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT user_type_ck CHECK ((user_type = ANY (ARRAY['internal'::text, 'external'::text])))
);
-- Name: user_addon_info; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard.user_addon_info (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    user_uid uuid NOT NULL,
    user_type text DEFAULT 'external'::text NOT NULL,
    okta_login text NOT NULL,
    okta_status text,
    okta_created_at timestamp with time zone,
    okta_activated_at timestamp with time zone,
    last_synced_at timestamp with time zone,
    sync_state text DEFAULT 'pending'::text NOT NULL,
    sync_error text,
    is_primary boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    okta_user_id text,
    invitation_bounced_at timestamp with time zone,
    invitation_bounce_event_id text,
    invitation_bounce_cleared_at timestamp with time zone,
    CONSTRAINT user_addon_info_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT user_addon_info_sync_ck CHECK ((sync_state = ANY (ARRAY['pending'::text, 'synced'::text, 'failed'::text]))),
    CONSTRAINT user_addon_info_type_ck CHECK ((user_type = 'external'::text))
);
-- Name: user_group; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard.user_group (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    user_uid uuid NOT NULL,
    group_uid uuid NOT NULL,
    tenant_uid uuid NOT NULL,
    user_type text DEFAULT 'internal'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    role_type text DEFAULT 'internal'::text NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    deactivated_at timestamp with time zone,
    CONSTRAINT user_group_deactivated_ck CHECK ((is_active = (deactivated_at IS NULL))),
    CONSTRAINT user_group_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT user_group_type_role_match_ck CHECK ((user_type = role_type))
);
-- Name: user_okta_status_event; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard.user_okta_status_event (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    user_uid uuid NOT NULL,
    okta_event_id text NOT NULL,
    event_type text NOT NULL,
    okta_user_id text NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    okta_status text,
    status_before text NOT NULL,
    status_after text NOT NULL,
    outcome text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    factors_reset_at timestamp with time zone,
    CONSTRAINT user_okta_status_event_outcome_ck CHECK ((outcome = ANY (ARRAY['applied'::text, 'unchanged'::text, 'superseded'::text]))),
    CONSTRAINT user_okta_status_event_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT user_okta_status_event_status_after_ck CHECK ((status_after = ANY (ARRAY['invited'::text, 'active'::text, 'disabled'::text]))),
    CONSTRAINT user_okta_status_event_status_before_ck CHECK ((status_before = ANY (ARRAY['invited'::text, 'active'::text, 'disabled'::text])))
);
-- Name: user_session; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard.user_session (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    user_uid uuid NOT NULL,
    token_hash bytea NOT NULL,
    idp_issuer text NOT NULL,
    idp_session_id text,
    expires_at timestamp with time zone NOT NULL,
    last_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    role_refreshed_at timestamp with time zone DEFAULT now() NOT NULL,
    idp_refresh_token_enc bytea,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    CONSTRAINT user_session_expiry_ck CHECK ((expires_at > created_at)),
    CONSTRAINT user_session_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: user_tenant; Type: TABLE; Schema: onboard; Owner: -
--

CREATE TABLE onboard.user_tenant (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    user_uid uuid NOT NULL,
    tenant_uid uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    updated_by uuid,
    retention_days integer,
    CONSTRAINT user_tenant_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: customer_addresses; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.customer_addresses (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    customer_id uuid NOT NULL,
    kind text NOT NULL,
    "position" integer DEFAULT 0 NOT NULL,
    line_1 text NOT NULL,
    line_2 text,
    city text NOT NULL,
    state text NOT NULL,
    zip text NOT NULL,
    CONSTRAINT customer_addresses_ck_customer_addresses_kind_ck CHECK ((kind = ANY (ARRAY['legal'::text, 'ship_to'::text])))
);
-- Name: customer_contacts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.customer_contacts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    customer_id uuid NOT NULL,
    "position" integer DEFAULT 0 NOT NULL,
    role text NOT NULL,
    first_name text NOT NULL,
    last_name text NOT NULL,
    title text,
    phone text,
    email text
);
-- Name: customer_insights; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.customer_insights (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    insight_code text NOT NULL,
    customer_id uuid NOT NULL,
    "position" integer DEFAULT 0 NOT NULL,
    type text NOT NULL,
    summary_bullets jsonb DEFAULT '[]'::jsonb NOT NULL,
    field text,
    confidence numeric(4,3) NOT NULL,
    source text NOT NULL,
    CONSTRAINT customer_insights_ck_customer_insights_confidence_ck CHECK (((confidence >= (0)::numeric) AND (confidence <= (1)::numeric))),
    CONSTRAINT customer_insights_ck_customer_insights_type_ck CHECK ((type = ANY (ARRAY['suggestion'::text, 'warning'::text, 'info'::text])))
);
-- Name: customer_users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.customer_users (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    customer_id uuid NOT NULL,
    okta_sub text,
    invited_email text NOT NULL,
    role text DEFAULT 'member'::text NOT NULL,
    status text DEFAULT 'invited'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    bound_at timestamp with time zone,
    CONSTRAINT customer_users_ck_customer_users_role_ck CHECK ((role = ANY (ARRAY['owner'::text, 'member'::text]))),
    CONSTRAINT customer_users_ck_customer_users_status_ck CHECK ((status = ANY (ARRAY['invited'::text, 'active'::text, 'disabled'::text])))
);
-- Name: customers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.customers (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    customer_code text NOT NULL,
    archetype text NOT NULL,
    legal_name text NOT NULL,
    dba text,
    specialty text,
    tax_id text NOT NULL,
    npi text,
    dea text,
    gln text,
    hin text,
    state_license_number text,
    state_license_expiry text,
    website text,
    estimated_annual_purchase_usd numeric(16,2),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_uid uuid
);
-- Name: regulatory_verifications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.regulatory_verifications (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    verification_code text NOT NULL,
    customer_id uuid NOT NULL,
    "position" integer DEFAULT 0 NOT NULL,
    type text NOT NULL,
    identifier text,
    status text NOT NULL,
    source text,
    issues jsonb DEFAULT '[]'::jsonb NOT NULL,
    checked_at timestamp with time zone,
    details text
);
-- Name: change_request; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.change_request (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    workflow_step_instance_uid uuid NOT NULL,
    dependency_uid uuid,
    input_kind text NOT NULL,
    old_value_uid uuid,
    old_document_uid uuid,
    old_decision_uid uuid,
    new_value_uid uuid,
    new_document_uid uuid,
    new_decision_uid uuid,
    reason text NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    due_at timestamp with time zone,
    decided_by text,
    decided_at timestamp with time zone,
    corrective_action text,
    resulting_outbox_action_uid uuid,
    note text,
    CONSTRAINT change_request_input_kind_ck CHECK ((input_kind = ANY (ARRAY['value'::text, 'document'::text, 'decision'::text]))),
    CONSTRAINT change_request_input_kind_ck2 CHECK (((input_kind = 'value'::text) = (new_value_uid IS NOT NULL))),
    CONSTRAINT change_request_input_kind_ck3 CHECK (((input_kind = 'document'::text) = (new_document_uid IS NOT NULL))),
    CONSTRAINT change_request_input_kind_ck4 CHECK (((input_kind = 'decision'::text) = (new_decision_uid IS NOT NULL))),
    CONSTRAINT change_request_old_decision_uid_ck CHECK (((old_decision_uid IS NULL) OR (input_kind = 'decision'::text))),
    CONSTRAINT change_request_old_document_uid_ck CHECK (((old_document_uid IS NULL) OR (input_kind = 'document'::text))),
    CONSTRAINT change_request_old_value_uid_ck CHECK ((num_nonnulls(old_value_uid, old_document_uid, old_decision_uid) <= 1)),
    CONSTRAINT change_request_old_value_uid_ck2 CHECK (((old_value_uid IS NULL) OR (input_kind = 'value'::text))),
    CONSTRAINT change_request_reason_ck CHECK ((reason = ANY (ARRAY['freeze_point'::text, 'external_commitment'::text, 'expiry'::text]))),
    CONSTRAINT change_request_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT change_request_status_ck CHECK ((status = ANY (ARRAY['open'::text, 'accepted'::text, 'rejected'::text])))
);
-- Name: evaluation_log; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.evaluation_log (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    event_inbox_uid uuid,
    trigger_kind text NOT NULL,
    workflow_version_uid uuid NOT NULL,
    evaluated_at timestamp with time zone DEFAULT now() NOT NULL,
    facts jsonb NOT NULL,
    step_results jsonb NOT NULL,
    actions jsonb DEFAULT '[]'::jsonb NOT NULL,
    duration_ms integer,
    CONSTRAINT evaluation_log_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT evaluation_log_trigger_kind_ck CHECK ((trigger_kind = ANY (ARRAY['event'::text, 'timer'::text, 'sweep'::text])))
);
-- Name: event_inbox; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.event_inbox (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid,
    dedupe_key text NOT NULL,
    event_type text NOT NULL,
    event_definition_uid uuid,
    source text NOT NULL,
    external_system text,
    external_id text,
    onboarding_case_uid uuid,
    received_at timestamp with time zone DEFAULT now() NOT NULL,
    status text DEFAULT 'new'::text NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    last_error text,
    processed_at timestamp with time zone,
    payload jsonb,
    description text,
    CONSTRAINT event_inbox_case_tenant_ck CHECK (((onboarding_case_uid IS NULL) = (tenant_uid IS NULL))),
    CONSTRAINT event_inbox_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT event_inbox_status_ck CHECK ((status = ANY (ARRAY['new'::text, 'processed'::text, 'ignored'::text, 'failed'::text])))
);
-- Name: exception_instance; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.exception_instance (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    workflow_step_instance_uid uuid,
    exception_type_uid uuid NOT NULL,
    severity text NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    raised_at timestamp with time zone DEFAULT now() NOT NULL,
    resolved_at timestamp with time zone,
    resolved_by text,
    note text,
    CONSTRAINT exception_instance_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT exception_instance_severity_ck CHECK ((severity = ANY (ARRAY['low'::text, 'medium'::text, 'high'::text]))),
    CONSTRAINT exception_instance_status_ck CHECK ((status = ANY (ARRAY['open'::text, 'resolved'::text]))),
    CONSTRAINT exception_instance_status_ck2 CHECK (((status = 'resolved'::text) = (resolved_at IS NOT NULL)))
);
-- Name: external_ref; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.external_ref (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    onboarding_case_account_uid uuid,
    system text NOT NULL,
    external_id text NOT NULL,
    CONSTRAINT external_ref_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: onboarding_case; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.onboarding_case (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    opportunity_id text NOT NULL,
    customer_type_uid uuid NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    reason_code_uid uuid,
    workflow_version_uid uuid NOT NULL,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    completed_at timestamp with time zone,
    parent_onboarding_case_uid uuid,
    site_account_uid uuid,
    owning_tenant_uid uuid NOT NULL,
    owner_user_uid uuid,
    trashed_at timestamp with time zone,
    primary_user_uid uuid,
    CONSTRAINT onboarding_case_not_own_parent_ck CHECK ((parent_onboarding_case_uid IS DISTINCT FROM uid)),
    CONSTRAINT onboarding_case_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT onboarding_case_site_ck CHECK (((parent_onboarding_case_uid IS NULL) = (site_account_uid IS NULL))),
    CONSTRAINT onboarding_case_status_ck CHECK ((status = ANY (ARRAY['active'::text, 'on_hold'::text, 'postponed'::text, 'cancelled'::text, 'complete'::text])))
);
-- Name: onboarding_case_account; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.onboarding_case_account (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    account_key text NOT NULL,
    name text NOT NULL,
    parent_account_uid uuid,
    sap_account_number text,
    CONSTRAINT onboarding_case_account_account_key_ck CHECK ((account_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT onboarding_case_account_parent_account_uid_ck CHECK ((parent_account_uid <> uid)),
    CONSTRAINT onboarding_case_account_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: onboarding_case_decision; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.onboarding_case_decision (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    onboarding_case_account_uid uuid,
    kind text NOT NULL,
    version_no integer NOT NULL,
    outcome text NOT NULL,
    details jsonb DEFAULT '{}'::jsonb NOT NULL,
    decided_by text NOT NULL,
    decided_at timestamp with time zone DEFAULT now() NOT NULL,
    is_current boolean DEFAULT true NOT NULL,
    CONSTRAINT onboarding_case_decision_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: onboarding_case_document; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.onboarding_case_document (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    onboarding_case_account_uid uuid,
    document_type_uid uuid NOT NULL,
    document_key text NOT NULL,
    version_no integer NOT NULL,
    file_ref text NOT NULL,
    file_size bigint NOT NULL,
    content_type text NOT NULL,
    sha256 bytea NOT NULL,
    uploaded_by text NOT NULL,
    received_at timestamp with time zone DEFAULT now() NOT NULL,
    signed_at timestamp with time zone,
    scan_status text DEFAULT 'pending'::text NOT NULL,
    validation_status text DEFAULT 'pending'::text NOT NULL,
    ai_result jsonb,
    reviewed_by text,
    reviewed_at timestamp with time zone,
    is_current boolean DEFAULT true NOT NULL,
    document_type_version_uid uuid,
    CONSTRAINT onboarding_case_document_document_key_ck CHECK ((document_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT onboarding_case_document_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT onboarding_case_document_scan_status_ck CHECK ((scan_status = ANY (ARRAY['pending'::text, 'clean'::text, 'infected'::text]))),
    CONSTRAINT onboarding_case_document_validation_status_ck CHECK ((validation_status = ANY (ARRAY['pending'::text, 'passed'::text, 'discrepancy'::text, 'resolved'::text, 'rejected'::text])))
);
-- Name: onboarding_case_value; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.onboarding_case_value (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    onboarding_case_account_uid uuid,
    data_field_uid uuid NOT NULL,
    version_no integer NOT NULL,
    value_text text,
    value_numeric numeric,
    value_date date,
    value_boolean boolean,
    value_json jsonb,
    source text NOT NULL,
    source_system text,
    confidence numeric(4,3),
    evidence_document_uid uuid,
    supersedes_uid uuid,
    validation_status text DEFAULT 'pending'::text NOT NULL,
    validated_at timestamp with time zone,
    validated_by text,
    is_current boolean DEFAULT true NOT NULL,
    CONSTRAINT onboarding_case_value_confidence_ck CHECK (((confidence IS NULL) OR ((confidence >= (0)::numeric) AND (confidence <= (1)::numeric)))),
    CONSTRAINT onboarding_case_value_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT onboarding_case_value_source_ck CHECK ((source = ANY (ARRAY['customer'::text, 'sales'::text, 'system'::text, 'employee'::text, 'lookup'::text, 'document_ai'::text]))),
    CONSTRAINT onboarding_case_value_validation_status_ck CHECK ((validation_status = ANY (ARRAY['pending'::text, 'passed'::text, 'discrepancy'::text, 'resolved'::text, 'rejected'::text]))),
    CONSTRAINT onboarding_case_value_value_text_ck CHECK ((num_nonnulls(value_text, value_numeric, value_date, value_boolean, value_json) = 1))
);
-- Name: onboarding_status_history; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.onboarding_status_history (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    from_status text,
    to_status text NOT NULL,
    reason_code_uid uuid,
    changed_by text NOT NULL,
    changed_at timestamp with time zone DEFAULT now() NOT NULL,
    note text,
    CONSTRAINT onboarding_status_history_from_status_ck CHECK ((from_status = ANY (ARRAY['active'::text, 'on_hold'::text, 'postponed'::text, 'cancelled'::text, 'complete'::text]))),
    CONSTRAINT onboarding_status_history_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT onboarding_status_history_to_status_ck CHECK ((to_status = ANY (ARRAY['active'::text, 'on_hold'::text, 'postponed'::text, 'cancelled'::text, 'complete'::text])))
);
-- Name: outbox_action; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.outbox_action (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    workflow_step_instance_uid uuid,
    action_type text NOT NULL,
    adapter_operation_uid uuid,
    queue_uid uuid,
    notification_template_uid uuid,
    notification_audience_uid uuid,
    payload jsonb DEFAULT '{}'::jsonb NOT NULL,
    idempotency_key text NOT NULL,
    status text DEFAULT 'pending'::text NOT NULL,
    retry_count integer DEFAULT 0 NOT NULL,
    claimed_at timestamp with time zone,
    claimed_by text,
    last_error text,
    sent_at timestamp with time zone,
    CONSTRAINT outbox_action_action_type_ck CHECK ((action_type = ANY (ARRAY['create_task'::text, 'call_adapter'::text, 'send_notice'::text, 'invite_user'::text, 'create_credit_application'::text, 'send_credit_package'::text, 'flag_change'::text, 'schedule_event'::text]))),
    CONSTRAINT outbox_action_action_type_ck2 CHECK (((action_type <> 'call_adapter'::text) OR (adapter_operation_uid IS NOT NULL))),
    CONSTRAINT outbox_action_action_type_ck4 CHECK (((action_type <> 'send_notice'::text) OR (notification_template_uid IS NOT NULL))),
    CONSTRAINT outbox_action_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT outbox_action_status_ck CHECK ((status = ANY (ARRAY['pending'::text, 'processing'::text, 'sent'::text, 'done'::text, 'failed'::text, 'dead_letter'::text, 'cancelled'::text])))
);
-- Name: scheduled_event; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.scheduled_event (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    event_type text NOT NULL,
    due_at timestamp with time zone NOT NULL,
    dedupe_key text NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    workflow_step_instance_uid uuid,
    source_kind text NOT NULL,
    source_name text,
    status text DEFAULT 'scheduled'::text NOT NULL,
    delivered_at timestamp with time zone,
    failure_reason text,
    paused_remaining_seconds double precision,
    CONSTRAINT scheduled_event_delivered_ck CHECK (((status = 'delivered'::text) = (delivered_at IS NOT NULL))),
    CONSTRAINT scheduled_event_failure_ck CHECK (((status = 'failed'::text) = (failure_reason IS NOT NULL))),
    CONSTRAINT scheduled_event_paused_ck CHECK (((status = 'paused'::text) = (paused_remaining_seconds IS NOT NULL))),
    CONSTRAINT scheduled_event_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT scheduled_event_source_kind_ck CHECK ((source_kind = ANY (ARRAY['step_action'::text, 'sla_rule'::text, 'sla_clock'::text, 'task_clock'::text]))),
    CONSTRAINT scheduled_event_source_name_ck CHECK (((source_kind = 'step_action'::text) OR (source_name IS NOT NULL))),
    CONSTRAINT scheduled_event_status_ck CHECK ((status = ANY (ARRAY['scheduled'::text, 'delivered'::text, 'cancelled'::text, 'failed'::text, 'paused'::text])))
);
-- Name: sla_clock_event; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.sla_clock_event (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    sla_milestone_uid uuid NOT NULL,
    workflow_step_instance_uid uuid,
    effect text NOT NULL,
    occurred_at timestamp with time zone DEFAULT now() NOT NULL,
    idempotency_key text NOT NULL,
    CONSTRAINT sla_clock_event_effect_ck CHECK ((effect = ANY (ARRAY['start'::text, 'pause'::text, 'stop'::text]))),
    CONSTRAINT sla_clock_event_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: task; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.task (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    workflow_step_instance_uid uuid,
    outbox_action_uid uuid,
    queue_uid uuid,
    title text NOT NULL,
    context jsonb DEFAULT '{}'::jsonb NOT NULL,
    completion_event_type text,
    completion_event_status text,
    completion_event_data jsonb DEFAULT '{}'::jsonb NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    priority integer DEFAULT 1 NOT NULL,
    assigned_to uuid,
    assigned_at timestamp with time zone,
    due_at timestamp with time zone,
    escalation_level integer DEFAULT 0 NOT NULL,
    escalated_at timestamp with time zone,
    outcome text,
    completed_by text,
    completed_at timestamp with time zone,
    completion_note text,
    cancelled_at timestamp with time zone,
    for_role text,
    for_user_type text,
    answers jsonb,
    clock_name text,
    for_user_uid uuid,
    task_type text,
    unassigned_alert_at timestamp with time zone,
    unassigned_alert_count integer DEFAULT 0 NOT NULL,
    unassigned_since timestamp with time zone,
    lead_assigned boolean DEFAULT false NOT NULL,
    CONSTRAINT task_assigned_ck CHECK (((assigned_at IS NULL) OR (assigned_to IS NOT NULL))),
    CONSTRAINT task_cancelled_ck CHECK (((status = 'cancelled'::text) = (cancelled_at IS NOT NULL))),
    CONSTRAINT task_completion_event_data_ck CHECK ((jsonb_typeof(completion_event_data) = 'object'::text)),
    CONSTRAINT task_completion_event_status_ck CHECK (((completion_event_status IS NULL) OR (completion_event_status ~ '^[a-z0-9_]+$'::text))),
    CONSTRAINT task_completion_event_type_ck CHECK (((completion_event_type IS NULL) OR (completion_event_type ~ '^[a-z0-9_]+(\.[a-z0-9_]+){1,3}$'::text))),
    CONSTRAINT task_done_ck CHECK ((((status = 'done'::text) AND (completed_at IS NOT NULL) AND (completed_by IS NOT NULL) AND (outcome IS NOT NULL)) OR ((status <> 'done'::text) AND (completed_at IS NULL) AND (completed_by IS NULL) AND (outcome IS NULL)))),
    CONSTRAINT task_escalation_level_ck CHECK ((escalation_level >= 0)),
    CONSTRAINT task_for_role_and_user_type_ck CHECK (((for_role IS NULL) = (for_user_type IS NULL))),
    CONSTRAINT task_for_role_ck CHECK (((for_role IS NULL) OR (for_role ~ '^[a-z][a-z0-9_.]*$'::text))),
    CONSTRAINT task_for_user_type_ck CHECK (((for_user_type IS NULL) OR (for_user_type = ANY (ARRAY['internal'::text, 'external'::text])))),
    CONSTRAINT task_outcome_ck CHECK (((outcome IS NULL) OR (outcome ~ '^[a-z0-9_]+$'::text))),
    CONSTRAINT task_priority_ck CHECK ((priority >= 1)),
    CONSTRAINT task_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT task_status_ck CHECK ((status = ANY (ARRAY['open'::text, 'in_progress'::text, 'done'::text, 'cancelled'::text]))),
    CONSTRAINT task_title_ck CHECK ((length(btrim(title)) > 0))
);
-- Name: tenant_id; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.tenant_id (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    id_type text NOT NULL,
    id_value text NOT NULL,
    source text NOT NULL,
    status text DEFAULT 'unverified'::text NOT NULL,
    onboarding_case_uid uuid,
    onboarding_case_account_uid uuid,
    CONSTRAINT tenant_id_account_case_ck CHECK (((onboarding_case_account_uid IS NULL) OR (onboarding_case_uid IS NOT NULL))),
    CONSTRAINT tenant_id_id_type_ck CHECK ((id_type = ANY (ARRAY['hin'::text, 'npi'::text, 'salesforce_account'::text]))),
    CONSTRAINT tenant_id_id_value_ck CHECK ((length(btrim(id_value)) > 0)),
    CONSTRAINT tenant_id_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT tenant_id_source_ck CHECK ((source ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT tenant_id_status_ck CHECK ((status = ANY (ARRAY['unverified'::text, 'verified'::text])))
);
-- Name: workflow_step_input_record; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.workflow_step_input_record (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    workflow_step_instance_uid uuid NOT NULL,
    run_no integer DEFAULT 1 NOT NULL,
    input_kind text NOT NULL,
    onboarding_case_value_uid uuid,
    onboarding_case_document_uid uuid,
    onboarding_case_decision_uid uuid,
    is_material boolean NOT NULL,
    CONSTRAINT workflow_step_input_record_input_kind_ck CHECK ((input_kind = ANY (ARRAY['value'::text, 'document'::text, 'decision'::text]))),
    CONSTRAINT workflow_step_input_record_input_kind_ck2 CHECK (((input_kind = 'value'::text) = (onboarding_case_value_uid IS NOT NULL))),
    CONSTRAINT workflow_step_input_record_input_kind_ck3 CHECK (((input_kind = 'document'::text) = (onboarding_case_document_uid IS NOT NULL))),
    CONSTRAINT workflow_step_input_record_input_kind_ck4 CHECK (((input_kind = 'decision'::text) = (onboarding_case_decision_uid IS NOT NULL))),
    CONSTRAINT workflow_step_input_record_onboarding_case_value_uid_ck CHECK ((num_nonnulls(onboarding_case_value_uid, onboarding_case_document_uid, onboarding_case_decision_uid) = 1)),
    CONSTRAINT workflow_step_input_record_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0)))
);
-- Name: workflow_step_instance; Type: TABLE; Schema: runtime; Owner: -
--

CREATE TABLE runtime.workflow_step_instance (
    uid uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid NOT NULL,
    updated_by uuid NOT NULL,
    retention_days integer,
    tenant_uid uuid NOT NULL,
    onboarding_case_uid uuid NOT NULL,
    workflow_version_uid uuid NOT NULL,
    workflow_step_uid uuid NOT NULL,
    scope text NOT NULL,
    onboarding_case_account_uid uuid,
    scope_data_field_uid uuid,
    scope_document_key text,
    status text DEFAULT 'not_started'::text NOT NULL,
    run_no integer DEFAULT 1 NOT NULL,
    waiting_on text[] DEFAULT '{}'::text[] NOT NULL,
    started_at timestamp with time zone,
    done_at timestamp with time zone,
    task_ref text,
    satisfied boolean DEFAULT false NOT NULL,
    CONSTRAINT workflow_step_instance_retention_days_ck CHECK (((retention_days IS NULL) OR (retention_days > 0))),
    CONSTRAINT workflow_step_instance_satisfied_ck CHECK (((NOT satisfied) OR (status = 'done'::text))),
    CONSTRAINT workflow_step_instance_scope_ck CHECK ((scope = ANY (ARRAY['onboarding'::text, 'account'::text, 'document'::text, 'value'::text, 'form'::text]))),
    CONSTRAINT workflow_step_instance_scope_ck2 CHECK ((((scope = 'onboarding'::text) AND (onboarding_case_account_uid IS NULL) AND (scope_data_field_uid IS NULL) AND (scope_document_key IS NULL)) OR ((scope = 'account'::text) AND (onboarding_case_account_uid IS NOT NULL) AND (scope_data_field_uid IS NULL) AND (scope_document_key IS NULL)) OR ((scope = 'value'::text) AND (scope_data_field_uid IS NOT NULL) AND (scope_document_key IS NULL)) OR ((scope = ANY (ARRAY['document'::text, 'form'::text])) AND (scope_document_key IS NOT NULL) AND (scope_data_field_uid IS NULL)))),
    CONSTRAINT workflow_step_instance_scope_document_key_ck CHECK ((scope_document_key ~ '^[a-z0-9_]+$'::text)),
    CONSTRAINT workflow_step_instance_status_ck CHECK ((status = ANY (ARRAY['not_started'::text, 'started'::text, 'waiting'::text, 'done'::text, 'needs_attention'::text])))
);
-- Name: audit_log audit_log_pk; Type: CONSTRAINT; Schema: audit; Owner: -
--

ALTER TABLE ONLY audit.audit_log
    ADD CONSTRAINT audit_log_pk PRIMARY KEY (uid);
-- Name: adapter adapter_adapter_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.adapter
    ADD CONSTRAINT adapter_adapter_key_uk UNIQUE (adapter_key);
-- Name: adapter_operation adapter_operation_adapter_operation_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.adapter_operation
    ADD CONSTRAINT adapter_operation_adapter_operation_key_uk UNIQUE (adapter_uid, operation_key);
-- Name: adapter_operation adapter_operation_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.adapter_operation
    ADD CONSTRAINT adapter_operation_pk PRIMARY KEY (uid);
-- Name: adapter adapter_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.adapter
    ADD CONSTRAINT adapter_pk PRIMARY KEY (uid);
-- Name: calendar calendar_calendar_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar
    ADD CONSTRAINT calendar_calendar_key_uk UNIQUE (calendar_key);
-- Name: calendar_holiday calendar_holiday_calendar_holiday_date_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar_holiday
    ADD CONSTRAINT calendar_holiday_calendar_holiday_date_uk UNIQUE (calendar_uid, holiday_date);
-- Name: calendar_holiday calendar_holiday_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar_holiday
    ADD CONSTRAINT calendar_holiday_pk PRIMARY KEY (uid);
-- Name: calendar calendar_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar
    ADD CONSTRAINT calendar_pk PRIMARY KEY (uid);
-- Name: calendar_working_period calendar_working_period_calendar_weekday_opens_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar_working_period
    ADD CONSTRAINT calendar_working_period_calendar_weekday_opens_uk UNIQUE (calendar_uid, weekday, opens);
-- Name: calendar_working_period calendar_working_period_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar_working_period
    ADD CONSTRAINT calendar_working_period_pk PRIMARY KEY (uid);
-- Name: case_view_field case_view_field_pair_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_field
    ADD CONSTRAINT case_view_field_pair_uk UNIQUE (template_uid, data_field_uid);
-- Name: case_view_field case_view_field_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_field
    ADD CONSTRAINT case_view_field_pk PRIMARY KEY (uid);
-- Name: case_view_role case_view_role_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_role
    ADD CONSTRAINT case_view_role_pk PRIMARY KEY (uid);
-- Name: case_view_role case_view_role_role_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_role
    ADD CONSTRAINT case_view_role_role_uk UNIQUE (role);
-- Name: case_view_template case_view_template_code_version_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_template
    ADD CONSTRAINT case_view_template_code_version_uk UNIQUE (code, version_no);
-- Name: case_view_template case_view_template_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_template
    ADD CONSTRAINT case_view_template_pk PRIMARY KEY (uid);
-- Name: change_response change_response_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.change_response
    ADD CONSTRAINT change_response_pk PRIMARY KEY (uid);
-- Name: change_response change_response_workflow_step_uid_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.change_response
    ADD CONSTRAINT change_response_workflow_step_uid_uk UNIQUE (workflow_step_uid);
-- Name: config_change_log config_change_log_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.config_change_log
    ADD CONSTRAINT config_change_log_pk PRIMARY KEY (uid);
-- Name: config_parameter config_parameter_param_key_config_scope_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.config_parameter
    ADD CONSTRAINT config_parameter_param_key_config_scope_uk UNIQUE (param_key, config_scope);
-- Name: config_parameter config_parameter_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.config_parameter
    ADD CONSTRAINT config_parameter_pk PRIMARY KEY (uid);
-- Name: customer_type customer_type_customer_type_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.customer_type
    ADD CONSTRAINT customer_type_customer_type_key_uk UNIQUE (customer_type_key);
-- Name: customer_type customer_type_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.customer_type
    ADD CONSTRAINT customer_type_pk PRIMARY KEY (uid);
-- Name: data_field data_field_field_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.data_field
    ADD CONSTRAINT data_field_field_key_uk UNIQUE (field_key);
-- Name: data_field data_field_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.data_field
    ADD CONSTRAINT data_field_pk PRIMARY KEY (uid);
-- Name: dependency_fact dependency_fact_dependency_fact_definition_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.dependency_fact
    ADD CONSTRAINT dependency_fact_dependency_fact_definition_uk UNIQUE (dependency_uid, fact_definition_uid);
-- Name: dependency_fact dependency_fact_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.dependency_fact
    ADD CONSTRAINT dependency_fact_pk PRIMARY KEY (uid);
-- Name: dependency dependency_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.dependency
    ADD CONSTRAINT dependency_pk PRIMARY KEY (uid);
-- Name: document_requirement document_requirement_customer_type_document_type_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_requirement
    ADD CONSTRAINT document_requirement_customer_type_document_type_uk UNIQUE (customer_type_uid, document_type_uid);
-- Name: document_requirement document_requirement_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_requirement
    ADD CONSTRAINT document_requirement_pk PRIMARY KEY (uid);
-- Name: document_type document_type_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_type
    ADD CONSTRAINT document_type_pk PRIMARY KEY (uid);
-- Name: document_type document_type_type_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_type
    ADD CONSTRAINT document_type_type_key_uk UNIQUE (type_key);
-- Name: document_type_version document_type_version_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_type_version
    ADD CONSTRAINT document_type_version_pk PRIMARY KEY (uid);
-- Name: document_type_version document_type_version_type_version_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_type_version
    ADD CONSTRAINT document_type_version_type_version_uk UNIQUE (document_type_uid, version_no);
-- Name: event_definition event_definition_event_type_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.event_definition
    ADD CONSTRAINT event_definition_event_type_uk UNIQUE (event_type);
-- Name: event_definition event_definition_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.event_definition
    ADD CONSTRAINT event_definition_pk PRIMARY KEY (uid);
-- Name: event_prerequisite_action event_prerequisite_action_event_position_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.event_prerequisite_action
    ADD CONSTRAINT event_prerequisite_action_event_position_uk UNIQUE (event_definition_uid, "position");
-- Name: event_prerequisite_action event_prerequisite_action_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.event_prerequisite_action
    ADD CONSTRAINT event_prerequisite_action_pk PRIMARY KEY (uid);
-- Name: exception_type exception_type_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.exception_type
    ADD CONSTRAINT exception_type_pk PRIMARY KEY (uid);
-- Name: exception_type exception_type_type_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.exception_type
    ADD CONSTRAINT exception_type_type_key_uk UNIQUE (type_key);
-- Name: expiry_rule expiry_rule_dependency_uid_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.expiry_rule
    ADD CONSTRAINT expiry_rule_dependency_uid_uk UNIQUE (dependency_uid);
-- Name: expiry_rule expiry_rule_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.expiry_rule
    ADD CONSTRAINT expiry_rule_pk PRIMARY KEY (uid);
-- Name: fact_definition fact_definition_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.fact_definition
    ADD CONSTRAINT fact_definition_pk PRIMARY KEY (uid);
-- Name: fact_definition fact_definition_workflow_version_fact_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.fact_definition
    ADD CONSTRAINT fact_definition_workflow_version_fact_key_uk UNIQUE (workflow_version_uid, fact_key);
-- Name: milestone milestone_function_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.milestone
    ADD CONSTRAINT milestone_function_key_uk UNIQUE (workflow_version_uid, function_key, milestone_key);
-- Name: milestone milestone_function_position_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.milestone
    ADD CONSTRAINT milestone_function_position_uk UNIQUE (workflow_version_uid, function_key, "position");
-- Name: milestone milestone_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.milestone
    ADD CONSTRAINT milestone_pk PRIMARY KEY (uid);
-- Name: notification_audience notification_audience_audience_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.notification_audience
    ADD CONSTRAINT notification_audience_audience_key_uk UNIQUE (audience_key);
-- Name: notification_audience notification_audience_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.notification_audience
    ADD CONSTRAINT notification_audience_pk PRIMARY KEY (uid);
-- Name: notification_template notification_template_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.notification_template
    ADD CONSTRAINT notification_template_pk PRIMARY KEY (uid);
-- Name: notification_template notification_template_template_key_channel_language_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.notification_template
    ADD CONSTRAINT notification_template_template_key_channel_language_uk UNIQUE (template_key, channel, language);
-- Name: onboarding_settings onboarding_settings_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.onboarding_settings
    ADD CONSTRAINT onboarding_settings_pk PRIMARY KEY (uid);
-- Name: onboarding_settings onboarding_settings_version_no_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.onboarding_settings
    ADD CONSTRAINT onboarding_settings_version_no_uk UNIQUE (version_no);
-- Name: queue queue_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.queue
    ADD CONSTRAINT queue_pk PRIMARY KEY (uid);
-- Name: queue queue_queue_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.queue
    ADD CONSTRAINT queue_queue_key_uk UNIQUE (queue_key);
-- Name: reason_code reason_code_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.reason_code
    ADD CONSTRAINT reason_code_pk PRIMARY KEY (uid);
-- Name: reason_code reason_code_scope_code_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.reason_code
    ADD CONSTRAINT reason_code_scope_code_key_uk UNIQUE (scope, code_key);
-- Name: rule rule_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.rule
    ADD CONSTRAINT rule_pk PRIMARY KEY (uid);
-- Name: rule rule_rule_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.rule
    ADD CONSTRAINT rule_rule_key_uk UNIQUE (rule_key);
-- Name: rule_version rule_version_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.rule_version
    ADD CONSTRAINT rule_version_pk PRIMARY KEY (uid);
-- Name: rule_version rule_version_rule_version_no_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.rule_version
    ADD CONSTRAINT rule_version_rule_version_no_uk UNIQUE (rule_uid, version_no);
-- Name: sla_clock sla_clock_clock_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_clock
    ADD CONSTRAINT sla_clock_clock_key_uk UNIQUE (clock_key);
-- Name: sla_clock sla_clock_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_clock
    ADD CONSTRAINT sla_clock_pk PRIMARY KEY (uid);
-- Name: sla_milestone sla_milestone_milestone_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_milestone
    ADD CONSTRAINT sla_milestone_milestone_key_uk UNIQUE (milestone_key);
-- Name: sla_milestone sla_milestone_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_milestone
    ADD CONSTRAINT sla_milestone_pk PRIMARY KEY (uid);
-- Name: sla_target sla_target_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_target
    ADD CONSTRAINT sla_target_pk PRIMARY KEY (uid);
-- Name: task_type task_type_code_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.task_type
    ADD CONSTRAINT task_type_code_uk UNIQUE (code);
-- Name: task_type task_type_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.task_type
    ADD CONSTRAINT task_type_pk PRIMARY KEY (uid);
-- Name: wizard_step_field wizard_step_field_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.wizard_step_field
    ADD CONSTRAINT wizard_step_field_pk PRIMARY KEY (uid);
-- Name: wizard_step_field wizard_step_field_step_field_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.wizard_step_field
    ADD CONSTRAINT wizard_step_field_step_field_uk UNIQUE (wizard_step_uid, data_field_uid);
-- Name: wizard_step wizard_step_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.wizard_step
    ADD CONSTRAINT wizard_step_pk PRIMARY KEY (uid);
-- Name: workflow_current_version workflow_current_version_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_current_version
    ADD CONSTRAINT workflow_current_version_pk PRIMARY KEY (uid);
-- Name: workflow_current_version workflow_current_version_workflow_uid_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_current_version
    ADD CONSTRAINT workflow_current_version_workflow_uid_uk UNIQUE (workflow_uid);
-- Name: workflow_for_customer_type workflow_for_customer_type_no_overlap_xc; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_for_customer_type
    ADD CONSTRAINT workflow_for_customer_type_no_overlap_xc EXCLUDE USING gist (config_scope WITH =, COALESCE(customer_type_uid, '00000000-0000-0000-0000-000000000000'::uuid) WITH =, for_child WITH =, tstzrange(valid_from, valid_to) WITH &&) WHERE ((status = ANY (ARRAY['approved'::text, 'published'::text])));
-- Name: workflow_for_customer_type workflow_for_customer_type_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_for_customer_type
    ADD CONSTRAINT workflow_for_customer_type_pk PRIMARY KEY (uid);
-- Name: workflow workflow_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow
    ADD CONSTRAINT workflow_pk PRIMARY KEY (uid);
-- Name: workflow_step_action workflow_step_action_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_action
    ADD CONSTRAINT workflow_step_action_pk PRIMARY KEY (uid);
-- Name: workflow_step_clock_event workflow_step_clock_event_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_clock_event
    ADD CONSTRAINT workflow_step_clock_event_pk PRIMARY KEY (uid);
-- Name: workflow_step_clock_event workflow_step_clock_event_step_when_milestone_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_clock_event
    ADD CONSTRAINT workflow_step_clock_event_step_when_milestone_uk UNIQUE (workflow_step_uid, fires_when, sla_milestone_uid);
-- Name: workflow_step workflow_step_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step
    ADD CONSTRAINT workflow_step_pk PRIMARY KEY (uid);
-- Name: workflow_step workflow_step_workflow_version_code_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step
    ADD CONSTRAINT workflow_step_workflow_version_code_uk UNIQUE (workflow_version_uid, code);
-- Name: workflow_step workflow_step_workflow_version_step_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step
    ADD CONSTRAINT workflow_step_workflow_version_step_key_uk UNIQUE (workflow_version_uid, step_key);
-- Name: workflow_step workflow_step_workflow_version_uid_scope_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step
    ADD CONSTRAINT workflow_step_workflow_version_uid_scope_uk UNIQUE (workflow_version_uid, uid, scope);
-- Name: workflow workflow_uid_child_only_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow
    ADD CONSTRAINT workflow_uid_child_only_uk UNIQUE (uid, child_only);
-- Name: workflow_version workflow_version_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version
    ADD CONSTRAINT workflow_version_pk PRIMARY KEY (uid);
-- Name: workflow_version_rule workflow_version_rule_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_rule
    ADD CONSTRAINT workflow_version_rule_pk PRIMARY KEY (uid);
-- Name: workflow_version_rule workflow_version_rule_workflow_version_rule_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_rule
    ADD CONSTRAINT workflow_version_rule_workflow_version_rule_uk UNIQUE (workflow_version_uid, rule_uid);
-- Name: workflow_version_sla_target workflow_version_sla_target_pk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_sla_target
    ADD CONSTRAINT workflow_version_sla_target_pk PRIMARY KEY (uid);
-- Name: workflow_version_sla_target workflow_version_sla_target_workflow_version_sla_target_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_sla_target
    ADD CONSTRAINT workflow_version_sla_target_workflow_version_sla_target_uk UNIQUE (workflow_version_uid, sla_target_uid);
-- Name: workflow_version workflow_version_workflow_version_no_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version
    ADD CONSTRAINT workflow_version_workflow_version_no_uk UNIQUE (workflow_uid, version_no);
-- Name: workflow workflow_workflow_key_uk; Type: CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow
    ADD CONSTRAINT workflow_workflow_key_uk UNIQUE (workflow_key);
-- Name: auth_group auth_group_name_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_group
    ADD CONSTRAINT auth_group_name_uk UNIQUE (group_name);
-- Name: auth_group_permission auth_group_permission_pair_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_group_permission
    ADD CONSTRAINT auth_group_permission_pair_uk UNIQUE (group_uid, permission_uid);
-- Name: auth_group_permission auth_group_permission_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_group_permission
    ADD CONSTRAINT auth_group_permission_pk PRIMARY KEY (uid);
-- Name: auth_group auth_group_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_group
    ADD CONSTRAINT auth_group_pk PRIMARY KEY (uid);
-- Name: auth_group auth_group_uid_role_type_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_group
    ADD CONSTRAINT auth_group_uid_role_type_uk UNIQUE (uid, role_type);
-- Name: auth_permission auth_permission_code_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_permission
    ADD CONSTRAINT auth_permission_code_uk UNIQUE (code);
-- Name: auth_permission auth_permission_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_permission
    ADD CONSTRAINT auth_permission_pk PRIMARY KEY (uid);
-- Name: inactive_user_report_item inactive_user_report_item_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.inactive_user_report_item
    ADD CONSTRAINT inactive_user_report_item_pk PRIMARY KEY (uid);
-- Name: inactive_user_report_item inactive_user_report_item_run_user_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.inactive_user_report_item
    ADD CONSTRAINT inactive_user_report_item_run_user_uk UNIQUE (job_run_uid, user_uid);
-- Name: job_run job_run_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.job_run
    ADD CONSTRAINT job_run_pk PRIMARY KEY (uid);
-- Name: tenant tenant_code_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.tenant
    ADD CONSTRAINT tenant_code_uk UNIQUE (tenant_code);
-- Name: tenant tenant_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.tenant
    ADD CONSTRAINT tenant_pk PRIMARY KEY (uid);
-- Name: user_addon_info user_addon_info_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_addon_info
    ADD CONSTRAINT user_addon_info_pk PRIMARY KEY (uid);
-- Name: user_addon_info user_addon_info_user_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_addon_info
    ADD CONSTRAINT user_addon_info_user_uk UNIQUE (user_uid);
-- Name: user_group user_group_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_group
    ADD CONSTRAINT user_group_pk PRIMARY KEY (uid);
-- Name: user_group user_group_triple_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_group
    ADD CONSTRAINT user_group_triple_uk UNIQUE (user_uid, group_uid, tenant_uid);
-- Name: user_okta_status_event user_okta_status_event_okta_event_id_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_okta_status_event
    ADD CONSTRAINT user_okta_status_event_okta_event_id_uk UNIQUE (okta_event_id);
-- Name: user_okta_status_event user_okta_status_event_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_okta_status_event
    ADD CONSTRAINT user_okta_status_event_pk PRIMARY KEY (uid);
-- Name: user user_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard."user"
    ADD CONSTRAINT user_pk PRIMARY KEY (uid);
-- Name: user_session user_session_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_session
    ADD CONSTRAINT user_session_pk PRIMARY KEY (uid);
-- Name: user_session user_session_token_hash_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_session
    ADD CONSTRAINT user_session_token_hash_uk UNIQUE (token_hash);
-- Name: user_tenant user_tenant_pair_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_tenant
    ADD CONSTRAINT user_tenant_pair_uk UNIQUE (user_uid, tenant_uid);
-- Name: user_tenant user_tenant_pk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_tenant
    ADD CONSTRAINT user_tenant_pk PRIMARY KEY (uid);
-- Name: user user_uid_type_uk; Type: CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard."user"
    ADD CONSTRAINT user_uid_type_uk UNIQUE (uid, user_type);
-- Name: customer_addresses customer_addresses_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_addresses
    ADD CONSTRAINT customer_addresses_pk PRIMARY KEY (id);
-- Name: customer_contacts customer_contacts_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_contacts
    ADD CONSTRAINT customer_contacts_pk PRIMARY KEY (id);
-- Name: customer_insights customer_insights_insight_code_uk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_insights
    ADD CONSTRAINT customer_insights_insight_code_uk UNIQUE (insight_code);
-- Name: customer_insights customer_insights_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_insights
    ADD CONSTRAINT customer_insights_pk PRIMARY KEY (id);
-- Name: customer_users customer_users_okta_sub_uk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_users
    ADD CONSTRAINT customer_users_okta_sub_uk UNIQUE (okta_sub);
-- Name: customer_users customer_users_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_users
    ADD CONSTRAINT customer_users_pk PRIMARY KEY (id);
-- Name: customers customers_customer_code_uk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customers
    ADD CONSTRAINT customers_customer_code_uk UNIQUE (customer_code);
-- Name: customers customers_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customers
    ADD CONSTRAINT customers_pk PRIMARY KEY (id);
-- Name: regulatory_verifications regulatory_verifications_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.regulatory_verifications
    ADD CONSTRAINT regulatory_verifications_pk PRIMARY KEY (id);
-- Name: regulatory_verifications regulatory_verifications_verification_code_uk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.regulatory_verifications
    ADD CONSTRAINT regulatory_verifications_verification_code_uk UNIQUE (verification_code);
-- Name: regulatory_verifications uq_verifications_customer_type; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.regulatory_verifications
    ADD CONSTRAINT uq_verifications_customer_type UNIQUE (customer_id, type);
-- Name: change_request change_request_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_pk PRIMARY KEY (uid);
-- Name: evaluation_log evaluation_log_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.evaluation_log
    ADD CONSTRAINT evaluation_log_pk PRIMARY KEY (uid);
-- Name: event_inbox event_inbox_dedupe_key_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.event_inbox
    ADD CONSTRAINT event_inbox_dedupe_key_uk UNIQUE (dedupe_key);
-- Name: event_inbox event_inbox_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.event_inbox
    ADD CONSTRAINT event_inbox_pk PRIMARY KEY (uid);
-- Name: exception_instance exception_instance_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.exception_instance
    ADD CONSTRAINT exception_instance_pk PRIMARY KEY (uid);
-- Name: external_ref external_ref_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.external_ref
    ADD CONSTRAINT external_ref_pk PRIMARY KEY (uid);
-- Name: external_ref external_ref_system_external_id_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.external_ref
    ADD CONSTRAINT external_ref_system_external_id_uk UNIQUE (system, external_id);
-- Name: onboarding_case_account onboarding_case_account_onboarding_case_account_key_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_account
    ADD CONSTRAINT onboarding_case_account_onboarding_case_account_key_uk UNIQUE (onboarding_case_uid, account_key);
-- Name: onboarding_case_account onboarding_case_account_onboarding_case_uid_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_account
    ADD CONSTRAINT onboarding_case_account_onboarding_case_uid_uk UNIQUE (onboarding_case_uid, uid);
-- Name: onboarding_case_account onboarding_case_account_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_account
    ADD CONSTRAINT onboarding_case_account_pk PRIMARY KEY (uid);
-- Name: onboarding_case_decision onboarding_case_decision_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_decision
    ADD CONSTRAINT onboarding_case_decision_pk PRIMARY KEY (uid);
-- Name: onboarding_case_document onboarding_case_document_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_document
    ADD CONSTRAINT onboarding_case_document_pk PRIMARY KEY (uid);
-- Name: onboarding_case onboarding_case_opportunity_id_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_opportunity_id_uk UNIQUE (opportunity_id);
-- Name: onboarding_case onboarding_case_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_pk PRIMARY KEY (uid);
-- Name: onboarding_case onboarding_case_uid_tenant_uid_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_uid_tenant_uid_uk UNIQUE (uid, tenant_uid);
-- Name: onboarding_case onboarding_case_uid_workflow_version_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_uid_workflow_version_uk UNIQUE (uid, workflow_version_uid);
-- Name: onboarding_case_value onboarding_case_value_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_value
    ADD CONSTRAINT onboarding_case_value_pk PRIMARY KEY (uid);
-- Name: onboarding_status_history onboarding_status_history_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_status_history
    ADD CONSTRAINT onboarding_status_history_pk PRIMARY KEY (uid);
-- Name: outbox_action outbox_action_idempotency_key_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_idempotency_key_uk UNIQUE (idempotency_key);
-- Name: outbox_action outbox_action_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_pk PRIMARY KEY (uid);
-- Name: scheduled_event scheduled_event_dedupe_key_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.scheduled_event
    ADD CONSTRAINT scheduled_event_dedupe_key_uk UNIQUE (dedupe_key);
-- Name: scheduled_event scheduled_event_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.scheduled_event
    ADD CONSTRAINT scheduled_event_pk PRIMARY KEY (uid);
-- Name: sla_clock_event sla_clock_event_idempotency_key_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.sla_clock_event
    ADD CONSTRAINT sla_clock_event_idempotency_key_uk UNIQUE (idempotency_key);
-- Name: sla_clock_event sla_clock_event_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.sla_clock_event
    ADD CONSTRAINT sla_clock_event_pk PRIMARY KEY (uid);
-- Name: task task_outbox_action_uid_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_outbox_action_uid_uk UNIQUE (outbox_action_uid);
-- Name: task task_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_pk PRIMARY KEY (uid);
-- Name: tenant_id tenant_id_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.tenant_id
    ADD CONSTRAINT tenant_id_pk PRIMARY KEY (uid);
-- Name: tenant_id tenant_id_value_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.tenant_id
    ADD CONSTRAINT tenant_id_value_uk UNIQUE (tenant_uid, id_type, id_value);
-- Name: workflow_step_input_record workflow_step_input_record_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_input_record
    ADD CONSTRAINT workflow_step_input_record_pk PRIMARY KEY (uid);
-- Name: workflow_step_instance workflow_step_instance_pk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_pk PRIMARY KEY (uid);
-- Name: workflow_step_instance workflow_step_instance_uid_tenant_uid_uk; Type: CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_uid_tenant_uid_uk UNIQUE (uid, tenant_uid);
-- Name: audit_log audit_log_no_truncate; Type: TRIGGER; Schema: audit; Owner: -
--

CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit.audit_log FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_change();
-- Name: audit_log audit_log_no_update_delete; Type: TRIGGER; Schema: audit; Owner: -
--

CREATE TRIGGER audit_log_no_update_delete BEFORE DELETE OR UPDATE ON audit.audit_log FOR EACH ROW EXECUTE FUNCTION audit.reject_change();
-- Name: adapter_operation adapter_operation_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER adapter_operation_set_updated_at BEFORE UPDATE ON config.adapter_operation FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: adapter adapter_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER adapter_set_updated_at BEFORE UPDATE ON config.adapter FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: calendar_holiday calendar_holiday_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER calendar_holiday_set_updated_at BEFORE UPDATE ON config.calendar_holiday FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: calendar calendar_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER calendar_set_updated_at BEFORE UPDATE ON config.calendar FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: calendar_working_period calendar_working_period_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER calendar_working_period_set_updated_at BEFORE UPDATE ON config.calendar_working_period FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: change_response change_response_guard_version; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER change_response_guard_version BEFORE INSERT OR DELETE OR UPDATE ON config.change_response FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('step', 'draft');
-- Name: change_response change_response_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER change_response_set_updated_at BEFORE UPDATE ON config.change_response FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: config_change_log config_change_log_no_update; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER config_change_log_no_update BEFORE UPDATE ON config.config_change_log FOR EACH ROW EXECUTE FUNCTION config.reject_update();
-- Name: config_parameter config_parameter_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER config_parameter_set_updated_at BEFORE UPDATE ON config.config_parameter FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: customer_type customer_type_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER customer_type_set_updated_at BEFORE UPDATE ON config.customer_type FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: data_field data_field_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER data_field_set_updated_at BEFORE UPDATE ON config.data_field FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: dependency_fact dependency_fact_guard_version; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER dependency_fact_guard_version BEFORE INSERT OR DELETE OR UPDATE ON config.dependency_fact FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('dependency', 'draft,in_review,approved');
-- Name: dependency_fact dependency_fact_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER dependency_fact_set_updated_at BEFORE UPDATE ON config.dependency_fact FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: dependency dependency_guard_version; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER dependency_guard_version BEFORE INSERT OR DELETE OR UPDATE ON config.dependency FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('step', 'draft');
-- Name: dependency dependency_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER dependency_set_updated_at BEFORE UPDATE ON config.dependency FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: document_requirement document_requirement_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER document_requirement_set_updated_at BEFORE UPDATE ON config.document_requirement FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: document_type document_type_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER document_type_set_updated_at BEFORE UPDATE ON config.document_type FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: document_type_version document_type_version_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER document_type_version_set_updated_at BEFORE UPDATE ON config.document_type_version FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: event_definition event_definition_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER event_definition_set_updated_at BEFORE UPDATE ON config.event_definition FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: event_prerequisite_action event_prerequisite_action_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER event_prerequisite_action_set_updated_at BEFORE UPDATE ON config.event_prerequisite_action FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: exception_type exception_type_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER exception_type_set_updated_at BEFORE UPDATE ON config.exception_type FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: expiry_rule expiry_rule_guard_version; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER expiry_rule_guard_version BEFORE INSERT OR DELETE OR UPDATE ON config.expiry_rule FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('dependency', 'draft');
-- Name: expiry_rule expiry_rule_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER expiry_rule_set_updated_at BEFORE UPDATE ON config.expiry_rule FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: fact_definition fact_definition_guard_version; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER fact_definition_guard_version BEFORE INSERT OR DELETE OR UPDATE ON config.fact_definition FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('version', 'draft');
-- Name: fact_definition fact_definition_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER fact_definition_set_updated_at BEFORE UPDATE ON config.fact_definition FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: milestone milestone_guard_version; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER milestone_guard_version BEFORE INSERT OR DELETE OR UPDATE ON config.milestone FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('version', 'draft');
-- Name: milestone milestone_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER milestone_set_updated_at BEFORE UPDATE ON config.milestone FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: notification_audience notification_audience_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER notification_audience_set_updated_at BEFORE UPDATE ON config.notification_audience FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: notification_template notification_template_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER notification_template_set_updated_at BEFORE UPDATE ON config.notification_template FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: onboarding_settings onboarding_settings_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER onboarding_settings_set_updated_at BEFORE UPDATE ON config.onboarding_settings FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: queue queue_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER queue_set_updated_at BEFORE UPDATE ON config.queue FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: reason_code reason_code_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER reason_code_set_updated_at BEFORE UPDATE ON config.reason_code FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: rule rule_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER rule_set_updated_at BEFORE UPDATE ON config.rule FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: rule_version rule_version_guard_approved; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER rule_version_guard_approved BEFORE DELETE OR UPDATE ON config.rule_version FOR EACH ROW EXECUTE FUNCTION config.guard_approved_rule_version();
-- Name: rule_version rule_version_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER rule_version_set_updated_at BEFORE UPDATE ON config.rule_version FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: sla_clock sla_clock_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER sla_clock_set_updated_at BEFORE UPDATE ON config.sla_clock FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: sla_milestone sla_milestone_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER sla_milestone_set_updated_at BEFORE UPDATE ON config.sla_milestone FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: sla_target sla_target_guard_pinned; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER sla_target_guard_pinned BEFORE DELETE OR UPDATE ON config.sla_target FOR EACH ROW EXECUTE FUNCTION config.guard_pinned_sla_target();
-- Name: sla_target sla_target_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER sla_target_set_updated_at BEFORE UPDATE ON config.sla_target FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: wizard_step_field wizard_step_field_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER wizard_step_field_set_updated_at BEFORE UPDATE ON config.wizard_step_field FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: wizard_step wizard_step_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER wizard_step_set_updated_at BEFORE UPDATE ON config.wizard_step FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: workflow_current_version workflow_current_version_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_current_version_set_updated_at BEFORE UPDATE ON config.workflow_current_version FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: workflow_for_customer_type workflow_for_customer_type_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_for_customer_type_set_updated_at BEFORE UPDATE ON config.workflow_for_customer_type FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: workflow workflow_guard_kind; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_guard_kind BEFORE UPDATE OF child_only ON config.workflow FOR EACH ROW EXECUTE FUNCTION config.guard_workflow_kind();
-- Name: workflow workflow_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_set_updated_at BEFORE UPDATE ON config.workflow FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: workflow_step_action workflow_step_action_guard_version; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_step_action_guard_version BEFORE INSERT OR DELETE OR UPDATE ON config.workflow_step_action FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('step', 'draft');
-- Name: workflow_step_action workflow_step_action_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_step_action_set_updated_at BEFORE UPDATE ON config.workflow_step_action FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: workflow_step_clock_event workflow_step_clock_event_guard_version; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_step_clock_event_guard_version BEFORE INSERT OR DELETE OR UPDATE ON config.workflow_step_clock_event FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('step', 'draft');
-- Name: workflow_step_clock_event workflow_step_clock_event_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_step_clock_event_set_updated_at BEFORE UPDATE ON config.workflow_step_clock_event FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: workflow_step workflow_step_guard_version; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_step_guard_version BEFORE INSERT OR DELETE OR UPDATE ON config.workflow_step FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('version', 'draft');
-- Name: workflow_step workflow_step_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_step_set_updated_at BEFORE UPDATE ON config.workflow_step FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: workflow_version workflow_version_guard; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_version_guard BEFORE DELETE OR UPDATE ON config.workflow_version FOR EACH ROW EXECUTE FUNCTION config.guard_workflow_version();
-- Name: workflow_version_rule workflow_version_rule_guard_version; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_version_rule_guard_version BEFORE INSERT OR DELETE OR UPDATE ON config.workflow_version_rule FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('version', 'draft,in_review,approved');
-- Name: workflow_version_rule workflow_version_rule_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_version_rule_set_updated_at BEFORE UPDATE ON config.workflow_version_rule FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: workflow_version workflow_version_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_version_set_updated_at BEFORE UPDATE ON config.workflow_version FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: workflow_version_sla_target workflow_version_sla_target_guard_version; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_version_sla_target_guard_version BEFORE INSERT OR DELETE OR UPDATE ON config.workflow_version_sla_target FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('version', 'draft,in_review,approved');
-- Name: workflow_version_sla_target workflow_version_sla_target_set_updated_at; Type: TRIGGER; Schema: config; Owner: -
--

CREATE TRIGGER workflow_version_sla_target_set_updated_at BEFORE UPDATE ON config.workflow_version_sla_target FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: auth_group_permission auth_group_permission_set_deactivated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER auth_group_permission_set_deactivated_at BEFORE INSERT OR UPDATE ON onboard.auth_group_permission FOR EACH ROW EXECUTE FUNCTION onboard.set_deactivated_at();
-- Name: auth_group_permission auth_group_permission_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER auth_group_permission_set_updated_at BEFORE UPDATE ON onboard.auth_group_permission FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: auth_group auth_group_set_deactivated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER auth_group_set_deactivated_at BEFORE INSERT OR UPDATE ON onboard.auth_group FOR EACH ROW EXECUTE FUNCTION onboard.set_deactivated_at();
-- Name: auth_group auth_group_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER auth_group_set_updated_at BEFORE UPDATE ON onboard.auth_group FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: auth_permission auth_permission_set_deactivated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER auth_permission_set_deactivated_at BEFORE INSERT OR UPDATE ON onboard.auth_permission FOR EACH ROW EXECUTE FUNCTION onboard.set_deactivated_at();
-- Name: auth_permission auth_permission_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER auth_permission_set_updated_at BEFORE UPDATE ON onboard.auth_permission FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: inactive_user_report_item inactive_user_report_item_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER inactive_user_report_item_set_updated_at BEFORE UPDATE ON onboard.inactive_user_report_item FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: job_run job_run_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER job_run_set_updated_at BEFORE UPDATE ON onboard.job_run FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: tenant tenant_protect_internal; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER tenant_protect_internal BEFORE DELETE OR UPDATE OF uid ON onboard.tenant FOR EACH ROW EXECUTE FUNCTION onboard.tenant_protect_internal();
-- Name: tenant tenant_protect_type; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER tenant_protect_type BEFORE UPDATE OF tenant_type ON onboard.tenant FOR EACH ROW WHEN ((old.tenant_type IS DISTINCT FROM new.tenant_type)) EXECUTE FUNCTION onboard.tenant_protect_type();
-- Name: tenant tenant_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER tenant_set_updated_at BEFORE UPDATE ON onboard.tenant FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: user_addon_info user_addon_info_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER user_addon_info_set_updated_at BEFORE UPDATE ON onboard.user_addon_info FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: user_group user_group_set_deactivated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER user_group_set_deactivated_at BEFORE INSERT OR UPDATE ON onboard.user_group FOR EACH ROW EXECUTE FUNCTION onboard.set_deactivated_at();
-- Name: user_group user_group_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER user_group_set_updated_at BEFORE UPDATE ON onboard.user_group FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: user_okta_status_event user_okta_status_event_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER user_okta_status_event_set_updated_at BEFORE UPDATE ON onboard.user_okta_status_event FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: user user_protect_type; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER user_protect_type BEFORE UPDATE OF user_type ON onboard."user" FOR EACH ROW WHEN ((old.user_type IS DISTINCT FROM new.user_type)) EXECUTE FUNCTION onboard.user_protect_type();
-- Name: user_session user_session_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER user_session_set_updated_at BEFORE UPDATE ON onboard.user_session FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: user user_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER user_set_updated_at BEFORE UPDATE ON onboard."user" FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: user_tenant user_tenant_check_type; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER user_tenant_check_type BEFORE INSERT OR UPDATE OF user_uid, tenant_uid ON onboard.user_tenant FOR EACH ROW EXECUTE FUNCTION onboard.user_tenant_check_type();
-- Name: user_tenant user_tenant_set_updated_at; Type: TRIGGER; Schema: onboard; Owner: -
--

CREATE TRIGGER user_tenant_set_updated_at BEFORE UPDATE ON onboard.user_tenant FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: change_request change_request_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER change_request_set_updated_at BEFORE UPDATE ON runtime.change_request FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: evaluation_log evaluation_log_no_update; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER evaluation_log_no_update BEFORE UPDATE ON runtime.evaluation_log FOR EACH ROW EXECUTE FUNCTION config.reject_update();
-- Name: event_inbox event_inbox_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER event_inbox_set_updated_at BEFORE UPDATE ON runtime.event_inbox FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: exception_instance exception_instance_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER exception_instance_set_updated_at BEFORE UPDATE ON runtime.exception_instance FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: external_ref external_ref_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER external_ref_set_updated_at BEFORE UPDATE ON runtime.external_ref FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: onboarding_case_account onboarding_case_account_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER onboarding_case_account_set_updated_at BEFORE UPDATE ON runtime.onboarding_case_account FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: onboarding_case onboarding_case_check_child; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER onboarding_case_check_child BEFORE INSERT OR UPDATE OF workflow_version_uid, parent_onboarding_case_uid ON runtime.onboarding_case FOR EACH ROW EXECUTE FUNCTION runtime.check_child_onboarding();
-- Name: onboarding_case onboarding_case_check_owning_tenant; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER onboarding_case_check_owning_tenant BEFORE INSERT OR UPDATE OF owning_tenant_uid ON runtime.onboarding_case FOR EACH ROW EXECUTE FUNCTION runtime.onboarding_case_check_owning_tenant();
-- Name: onboarding_case_decision onboarding_case_decision_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER onboarding_case_decision_set_updated_at BEFORE UPDATE ON runtime.onboarding_case_decision FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: onboarding_case_document onboarding_case_document_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER onboarding_case_document_set_updated_at BEFORE UPDATE ON runtime.onboarding_case_document FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: onboarding_case onboarding_case_keep_version; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER onboarding_case_keep_version BEFORE UPDATE ON runtime.onboarding_case FOR EACH ROW EXECUTE FUNCTION runtime.keep_workflow_version();
-- Name: onboarding_case onboarding_case_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER onboarding_case_set_updated_at BEFORE UPDATE ON runtime.onboarding_case FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: onboarding_case_value onboarding_case_value_check_type; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER onboarding_case_value_check_type BEFORE INSERT OR UPDATE ON runtime.onboarding_case_value FOR EACH ROW EXECUTE FUNCTION runtime.check_value_type();
-- Name: onboarding_case_value onboarding_case_value_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER onboarding_case_value_set_updated_at BEFORE UPDATE ON runtime.onboarding_case_value FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: onboarding_status_history onboarding_status_history_no_update; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER onboarding_status_history_no_update BEFORE UPDATE ON runtime.onboarding_status_history FOR EACH ROW EXECUTE FUNCTION config.reject_update();
-- Name: outbox_action outbox_action_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER outbox_action_set_updated_at BEFORE UPDATE ON runtime.outbox_action FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: scheduled_event scheduled_event_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER scheduled_event_set_updated_at BEFORE UPDATE ON runtime.scheduled_event FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: sla_clock_event sla_clock_event_no_update; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER sla_clock_event_no_update BEFORE UPDATE ON runtime.sla_clock_event FOR EACH ROW EXECUTE FUNCTION config.reject_update();
-- Name: task task_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER task_set_updated_at BEFORE UPDATE ON runtime.task FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: tenant_id tenant_id_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER tenant_id_set_updated_at BEFORE UPDATE ON runtime.tenant_id FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: workflow_step_input_record workflow_step_input_record_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER workflow_step_input_record_set_updated_at BEFORE UPDATE ON runtime.workflow_step_input_record FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: workflow_step_instance workflow_step_instance_set_updated_at; Type: TRIGGER; Schema: runtime; Owner: -
--

CREATE TRIGGER workflow_step_instance_set_updated_at BEFORE UPDATE ON runtime.workflow_step_instance FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at();
-- Name: adapter adapter_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.adapter
    ADD CONSTRAINT adapter_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: adapter_operation adapter_operation_adapter_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.adapter_operation
    ADD CONSTRAINT adapter_operation_adapter_uid_fk FOREIGN KEY (adapter_uid) REFERENCES config.adapter(uid);
-- Name: adapter_operation adapter_operation_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.adapter_operation
    ADD CONSTRAINT adapter_operation_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: adapter_operation adapter_operation_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.adapter_operation
    ADD CONSTRAINT adapter_operation_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: adapter adapter_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.adapter
    ADD CONSTRAINT adapter_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: calendar calendar_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar
    ADD CONSTRAINT calendar_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: calendar_holiday calendar_holiday_calendar_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar_holiday
    ADD CONSTRAINT calendar_holiday_calendar_uid_fk FOREIGN KEY (calendar_uid) REFERENCES config.calendar(uid);
-- Name: calendar_holiday calendar_holiday_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar_holiday
    ADD CONSTRAINT calendar_holiday_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: calendar_holiday calendar_holiday_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar_holiday
    ADD CONSTRAINT calendar_holiday_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: calendar calendar_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar
    ADD CONSTRAINT calendar_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: calendar_working_period calendar_working_period_calendar_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar_working_period
    ADD CONSTRAINT calendar_working_period_calendar_uid_fk FOREIGN KEY (calendar_uid) REFERENCES config.calendar(uid);
-- Name: calendar_working_period calendar_working_period_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar_working_period
    ADD CONSTRAINT calendar_working_period_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: calendar_working_period calendar_working_period_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.calendar_working_period
    ADD CONSTRAINT calendar_working_period_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: case_view_field case_view_field_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_field
    ADD CONSTRAINT case_view_field_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: case_view_field case_view_field_data_field_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_field
    ADD CONSTRAINT case_view_field_data_field_fk FOREIGN KEY (data_field_uid) REFERENCES config.data_field(uid);
-- Name: case_view_field case_view_field_template_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_field
    ADD CONSTRAINT case_view_field_template_fk FOREIGN KEY (template_uid) REFERENCES config.case_view_template(uid) ON DELETE CASCADE;
-- Name: case_view_field case_view_field_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_field
    ADD CONSTRAINT case_view_field_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: case_view_role case_view_role_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_role
    ADD CONSTRAINT case_view_role_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: case_view_role case_view_role_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_role
    ADD CONSTRAINT case_view_role_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: case_view_template case_view_template_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_template
    ADD CONSTRAINT case_view_template_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: case_view_template case_view_template_published_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_template
    ADD CONSTRAINT case_view_template_published_by_fk FOREIGN KEY (published_by) REFERENCES onboard."user"(uid);
-- Name: case_view_template case_view_template_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.case_view_template
    ADD CONSTRAINT case_view_template_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: change_response change_response_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.change_response
    ADD CONSTRAINT change_response_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: change_response change_response_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.change_response
    ADD CONSTRAINT change_response_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: change_response change_response_workflow_step_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.change_response
    ADD CONSTRAINT change_response_workflow_step_uid_fk FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step(uid);
-- Name: config_change_log config_change_log_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.config_change_log
    ADD CONSTRAINT config_change_log_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: config_parameter config_parameter_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.config_parameter
    ADD CONSTRAINT config_parameter_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: config_parameter config_parameter_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.config_parameter
    ADD CONSTRAINT config_parameter_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: customer_type customer_type_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.customer_type
    ADD CONSTRAINT customer_type_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: customer_type customer_type_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.customer_type
    ADD CONSTRAINT customer_type_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: data_field data_field_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.data_field
    ADD CONSTRAINT data_field_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: data_field data_field_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.data_field
    ADD CONSTRAINT data_field_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: dependency dependency_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.dependency
    ADD CONSTRAINT dependency_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: dependency_fact dependency_fact_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.dependency_fact
    ADD CONSTRAINT dependency_fact_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: dependency_fact dependency_fact_dependency_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.dependency_fact
    ADD CONSTRAINT dependency_fact_dependency_uid_fk FOREIGN KEY (dependency_uid) REFERENCES config.dependency(uid);
-- Name: dependency_fact dependency_fact_fact_definition_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.dependency_fact
    ADD CONSTRAINT dependency_fact_fact_definition_uid_fk FOREIGN KEY (fact_definition_uid) REFERENCES config.fact_definition(uid);
-- Name: dependency_fact dependency_fact_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.dependency_fact
    ADD CONSTRAINT dependency_fact_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: dependency dependency_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.dependency
    ADD CONSTRAINT dependency_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: dependency dependency_workflow_step_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.dependency
    ADD CONSTRAINT dependency_workflow_step_uid_fk FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step(uid);
-- Name: document_requirement document_requirement_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_requirement
    ADD CONSTRAINT document_requirement_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: document_requirement document_requirement_customer_type_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_requirement
    ADD CONSTRAINT document_requirement_customer_type_uid_fk FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type(uid);
-- Name: document_requirement document_requirement_document_type_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_requirement
    ADD CONSTRAINT document_requirement_document_type_uid_fk FOREIGN KEY (document_type_uid) REFERENCES config.document_type(uid);
-- Name: document_requirement document_requirement_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_requirement
    ADD CONSTRAINT document_requirement_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: document_type document_type_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_type
    ADD CONSTRAINT document_type_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: document_type document_type_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_type
    ADD CONSTRAINT document_type_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: document_type_version document_type_version_approved_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_type_version
    ADD CONSTRAINT document_type_version_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user"(uid);
-- Name: document_type_version document_type_version_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_type_version
    ADD CONSTRAINT document_type_version_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: document_type_version document_type_version_document_type_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_type_version
    ADD CONSTRAINT document_type_version_document_type_uid_fk FOREIGN KEY (document_type_uid) REFERENCES config.document_type(uid);
-- Name: document_type_version document_type_version_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.document_type_version
    ADD CONSTRAINT document_type_version_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: event_definition event_definition_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.event_definition
    ADD CONSTRAINT event_definition_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: event_definition event_definition_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.event_definition
    ADD CONSTRAINT event_definition_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: event_prerequisite_action event_prerequisite_action_approved_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.event_prerequisite_action
    ADD CONSTRAINT event_prerequisite_action_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user"(uid);
-- Name: event_prerequisite_action event_prerequisite_action_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.event_prerequisite_action
    ADD CONSTRAINT event_prerequisite_action_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: event_prerequisite_action event_prerequisite_action_event_definition_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.event_prerequisite_action
    ADD CONSTRAINT event_prerequisite_action_event_definition_uid_fk FOREIGN KEY (event_definition_uid) REFERENCES config.event_definition(uid);
-- Name: event_prerequisite_action event_prerequisite_action_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.event_prerequisite_action
    ADD CONSTRAINT event_prerequisite_action_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: exception_type exception_type_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.exception_type
    ADD CONSTRAINT exception_type_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: exception_type exception_type_customer_message_template_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.exception_type
    ADD CONSTRAINT exception_type_customer_message_template_uid_fk FOREIGN KEY (customer_message_template_uid) REFERENCES config.notification_template(uid);
-- Name: exception_type exception_type_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.exception_type
    ADD CONSTRAINT exception_type_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: expiry_rule expiry_rule_counts_from_document_type_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.expiry_rule
    ADD CONSTRAINT expiry_rule_counts_from_document_type_uid_fk FOREIGN KEY (counts_from_document_type_uid) REFERENCES config.document_type(uid);
-- Name: expiry_rule expiry_rule_counts_from_field_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.expiry_rule
    ADD CONSTRAINT expiry_rule_counts_from_field_uid_fk FOREIGN KEY (counts_from_field_uid) REFERENCES config.data_field(uid);
-- Name: expiry_rule expiry_rule_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.expiry_rule
    ADD CONSTRAINT expiry_rule_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: expiry_rule expiry_rule_dependency_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.expiry_rule
    ADD CONSTRAINT expiry_rule_dependency_uid_fk FOREIGN KEY (dependency_uid) REFERENCES config.dependency(uid);
-- Name: expiry_rule expiry_rule_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.expiry_rule
    ADD CONSTRAINT expiry_rule_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: fact_definition fact_definition_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.fact_definition
    ADD CONSTRAINT fact_definition_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: fact_definition fact_definition_rule_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.fact_definition
    ADD CONSTRAINT fact_definition_rule_uid_fk FOREIGN KEY (rule_uid) REFERENCES config.rule(uid);
-- Name: fact_definition fact_definition_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.fact_definition
    ADD CONSTRAINT fact_definition_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: fact_definition fact_definition_workflow_version_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.fact_definition
    ADD CONSTRAINT fact_definition_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid);
-- Name: milestone milestone_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.milestone
    ADD CONSTRAINT milestone_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: milestone milestone_fact_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.milestone
    ADD CONSTRAINT milestone_fact_fk FOREIGN KEY (workflow_version_uid, fact_key) REFERENCES config.fact_definition(workflow_version_uid, fact_key);
-- Name: milestone milestone_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.milestone
    ADD CONSTRAINT milestone_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: milestone milestone_workflow_version_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.milestone
    ADD CONSTRAINT milestone_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid);
-- Name: notification_audience notification_audience_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.notification_audience
    ADD CONSTRAINT notification_audience_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: notification_audience notification_audience_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.notification_audience
    ADD CONSTRAINT notification_audience_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: notification_template notification_template_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.notification_template
    ADD CONSTRAINT notification_template_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: notification_template notification_template_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.notification_template
    ADD CONSTRAINT notification_template_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_settings onboarding_settings_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.onboarding_settings
    ADD CONSTRAINT onboarding_settings_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_settings onboarding_settings_decided_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.onboarding_settings
    ADD CONSTRAINT onboarding_settings_decided_by_fk FOREIGN KEY (decided_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_settings onboarding_settings_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.onboarding_settings
    ADD CONSTRAINT onboarding_settings_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: queue queue_calendar_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.queue
    ADD CONSTRAINT queue_calendar_uid_fk FOREIGN KEY (calendar_uid) REFERENCES config.calendar(uid);
-- Name: queue queue_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.queue
    ADD CONSTRAINT queue_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: queue queue_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.queue
    ADD CONSTRAINT queue_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: reason_code reason_code_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.reason_code
    ADD CONSTRAINT reason_code_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: reason_code reason_code_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.reason_code
    ADD CONSTRAINT reason_code_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: rule rule_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.rule
    ADD CONSTRAINT rule_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: rule rule_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.rule
    ADD CONSTRAINT rule_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: rule_version rule_version_approved_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.rule_version
    ADD CONSTRAINT rule_version_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user"(uid);
-- Name: rule_version rule_version_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.rule_version
    ADD CONSTRAINT rule_version_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: rule_version rule_version_rule_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.rule_version
    ADD CONSTRAINT rule_version_rule_uid_fk FOREIGN KEY (rule_uid) REFERENCES config.rule(uid);
-- Name: rule_version rule_version_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.rule_version
    ADD CONSTRAINT rule_version_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: sla_clock sla_clock_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_clock
    ADD CONSTRAINT sla_clock_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: sla_clock sla_clock_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_clock
    ADD CONSTRAINT sla_clock_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: sla_milestone sla_milestone_clock_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_milestone
    ADD CONSTRAINT sla_milestone_clock_uid_fk FOREIGN KEY (clock_uid) REFERENCES config.sla_clock(uid);
-- Name: sla_milestone sla_milestone_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_milestone
    ADD CONSTRAINT sla_milestone_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: sla_milestone sla_milestone_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_milestone
    ADD CONSTRAINT sla_milestone_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: sla_target sla_target_calendar_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_target
    ADD CONSTRAINT sla_target_calendar_uid_fk FOREIGN KEY (calendar_uid) REFERENCES config.calendar(uid);
-- Name: sla_target sla_target_clock_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_target
    ADD CONSTRAINT sla_target_clock_uid_fk FOREIGN KEY (clock_uid) REFERENCES config.sla_clock(uid);
-- Name: sla_target sla_target_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_target
    ADD CONSTRAINT sla_target_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: sla_target sla_target_customer_type_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_target
    ADD CONSTRAINT sla_target_customer_type_uid_fk FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type(uid);
-- Name: sla_target sla_target_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.sla_target
    ADD CONSTRAINT sla_target_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: task_type task_type_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.task_type
    ADD CONSTRAINT task_type_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: task_type task_type_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.task_type
    ADD CONSTRAINT task_type_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: wizard_step wizard_step_approved_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.wizard_step
    ADD CONSTRAINT wizard_step_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user"(uid);
-- Name: wizard_step wizard_step_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.wizard_step
    ADD CONSTRAINT wizard_step_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: wizard_step wizard_step_customer_type_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.wizard_step
    ADD CONSTRAINT wizard_step_customer_type_uid_fk FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type(uid);
-- Name: wizard_step_field wizard_step_field_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.wizard_step_field
    ADD CONSTRAINT wizard_step_field_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: wizard_step_field wizard_step_field_data_field_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.wizard_step_field
    ADD CONSTRAINT wizard_step_field_data_field_uid_fk FOREIGN KEY (data_field_uid) REFERENCES config.data_field(uid);
-- Name: wizard_step_field wizard_step_field_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.wizard_step_field
    ADD CONSTRAINT wizard_step_field_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: wizard_step_field wizard_step_field_wizard_step_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.wizard_step_field
    ADD CONSTRAINT wizard_step_field_wizard_step_uid_fk FOREIGN KEY (wizard_step_uid) REFERENCES config.wizard_step(uid);
-- Name: wizard_step wizard_step_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.wizard_step
    ADD CONSTRAINT wizard_step_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow workflow_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow
    ADD CONSTRAINT workflow_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: workflow_current_version workflow_current_version_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_current_version
    ADD CONSTRAINT workflow_current_version_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: workflow_current_version workflow_current_version_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_current_version
    ADD CONSTRAINT workflow_current_version_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_current_version workflow_current_version_workflow_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_current_version
    ADD CONSTRAINT workflow_current_version_workflow_uid_fk FOREIGN KEY (workflow_uid) REFERENCES config.workflow(uid);
-- Name: workflow_current_version workflow_current_version_workflow_version_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_current_version
    ADD CONSTRAINT workflow_current_version_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid);
-- Name: workflow_for_customer_type workflow_for_customer_type_approved_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_for_customer_type
    ADD CONSTRAINT workflow_for_customer_type_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user"(uid);
-- Name: workflow_for_customer_type workflow_for_customer_type_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_for_customer_type
    ADD CONSTRAINT workflow_for_customer_type_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: workflow_for_customer_type workflow_for_customer_type_customer_type_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_for_customer_type
    ADD CONSTRAINT workflow_for_customer_type_customer_type_uid_fk FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type(uid);
-- Name: workflow_for_customer_type workflow_for_customer_type_kind_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_for_customer_type
    ADD CONSTRAINT workflow_for_customer_type_kind_fk FOREIGN KEY (workflow_uid, for_child) REFERENCES config.workflow(uid, child_only);
-- Name: workflow_for_customer_type workflow_for_customer_type_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_for_customer_type
    ADD CONSTRAINT workflow_for_customer_type_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_for_customer_type workflow_for_customer_type_workflow_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_for_customer_type
    ADD CONSTRAINT workflow_for_customer_type_workflow_uid_fk FOREIGN KEY (workflow_uid) REFERENCES config.workflow(uid);
-- Name: workflow_step_action workflow_step_action_adapter_operation_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_action
    ADD CONSTRAINT workflow_step_action_adapter_operation_uid_fk FOREIGN KEY (adapter_operation_uid) REFERENCES config.adapter_operation(uid);
-- Name: workflow_step_action workflow_step_action_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_action
    ADD CONSTRAINT workflow_step_action_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: workflow_step_action workflow_step_action_notification_audience_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_action
    ADD CONSTRAINT workflow_step_action_notification_audience_uid_fk FOREIGN KEY (notification_audience_uid) REFERENCES config.notification_audience(uid);
-- Name: workflow_step_action workflow_step_action_notification_template_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_action
    ADD CONSTRAINT workflow_step_action_notification_template_uid_fk FOREIGN KEY (notification_template_uid) REFERENCES config.notification_template(uid);
-- Name: workflow_step_action workflow_step_action_queue_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_action
    ADD CONSTRAINT workflow_step_action_queue_uid_fk FOREIGN KEY (queue_uid) REFERENCES config.queue(uid);
-- Name: workflow_step_action workflow_step_action_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_action
    ADD CONSTRAINT workflow_step_action_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_step_action workflow_step_action_workflow_step_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_action
    ADD CONSTRAINT workflow_step_action_workflow_step_uid_fk FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step(uid);
-- Name: workflow_step_clock_event workflow_step_clock_event_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_clock_event
    ADD CONSTRAINT workflow_step_clock_event_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: workflow_step_clock_event workflow_step_clock_event_sla_milestone_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_clock_event
    ADD CONSTRAINT workflow_step_clock_event_sla_milestone_uid_fk FOREIGN KEY (sla_milestone_uid) REFERENCES config.sla_milestone(uid);
-- Name: workflow_step_clock_event workflow_step_clock_event_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_clock_event
    ADD CONSTRAINT workflow_step_clock_event_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_step_clock_event workflow_step_clock_event_workflow_step_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step_clock_event
    ADD CONSTRAINT workflow_step_clock_event_workflow_step_uid_fk FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step(uid);
-- Name: workflow_step workflow_step_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step
    ADD CONSTRAINT workflow_step_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: workflow_step workflow_step_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step
    ADD CONSTRAINT workflow_step_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_step workflow_step_workflow_version_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_step
    ADD CONSTRAINT workflow_step_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid);
-- Name: workflow workflow_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow
    ADD CONSTRAINT workflow_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_version workflow_version_approved_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version
    ADD CONSTRAINT workflow_version_approved_by_fk FOREIGN KEY (approved_by) REFERENCES onboard."user"(uid);
-- Name: workflow_version workflow_version_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version
    ADD CONSTRAINT workflow_version_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: workflow_version_rule workflow_version_rule_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_rule
    ADD CONSTRAINT workflow_version_rule_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: workflow_version_rule workflow_version_rule_rule_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_rule
    ADD CONSTRAINT workflow_version_rule_rule_uid_fk FOREIGN KEY (rule_uid) REFERENCES config.rule(uid);
-- Name: workflow_version_rule workflow_version_rule_rule_version_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_rule
    ADD CONSTRAINT workflow_version_rule_rule_version_uid_fk FOREIGN KEY (rule_version_uid) REFERENCES config.rule_version(uid);
-- Name: workflow_version_rule workflow_version_rule_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_rule
    ADD CONSTRAINT workflow_version_rule_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_version_rule workflow_version_rule_workflow_version_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_rule
    ADD CONSTRAINT workflow_version_rule_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid);
-- Name: workflow_version_sla_target workflow_version_sla_target_created_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_sla_target
    ADD CONSTRAINT workflow_version_sla_target_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: workflow_version_sla_target workflow_version_sla_target_sla_target_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_sla_target
    ADD CONSTRAINT workflow_version_sla_target_sla_target_uid_fk FOREIGN KEY (sla_target_uid) REFERENCES config.sla_target(uid);
-- Name: workflow_version_sla_target workflow_version_sla_target_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_sla_target
    ADD CONSTRAINT workflow_version_sla_target_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_version_sla_target workflow_version_sla_target_workflow_version_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version_sla_target
    ADD CONSTRAINT workflow_version_sla_target_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid);
-- Name: workflow_version workflow_version_updated_by_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version
    ADD CONSTRAINT workflow_version_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_version workflow_version_workflow_uid_fk; Type: FK CONSTRAINT; Schema: config; Owner: -
--

ALTER TABLE ONLY config.workflow_version
    ADD CONSTRAINT workflow_version_workflow_uid_fk FOREIGN KEY (workflow_uid) REFERENCES config.workflow(uid);
-- Name: auth_group auth_group_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_group
    ADD CONSTRAINT auth_group_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: auth_group_permission auth_group_permission_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_group_permission
    ADD CONSTRAINT auth_group_permission_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: auth_group_permission auth_group_permission_group_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_group_permission
    ADD CONSTRAINT auth_group_permission_group_fk FOREIGN KEY (group_uid) REFERENCES onboard.auth_group(uid) ON DELETE CASCADE;
-- Name: auth_group_permission auth_group_permission_permission_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_group_permission
    ADD CONSTRAINT auth_group_permission_permission_fk FOREIGN KEY (permission_uid) REFERENCES onboard.auth_permission(uid);
-- Name: auth_group_permission auth_group_permission_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_group_permission
    ADD CONSTRAINT auth_group_permission_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: auth_group auth_group_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_group
    ADD CONSTRAINT auth_group_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: auth_permission auth_permission_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_permission
    ADD CONSTRAINT auth_permission_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: auth_permission auth_permission_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.auth_permission
    ADD CONSTRAINT auth_permission_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: inactive_user_report_item inactive_user_report_item_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.inactive_user_report_item
    ADD CONSTRAINT inactive_user_report_item_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: inactive_user_report_item inactive_user_report_item_job_run_uid_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.inactive_user_report_item
    ADD CONSTRAINT inactive_user_report_item_job_run_uid_fk FOREIGN KEY (job_run_uid) REFERENCES onboard.job_run(uid) ON DELETE CASCADE;
-- Name: inactive_user_report_item inactive_user_report_item_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.inactive_user_report_item
    ADD CONSTRAINT inactive_user_report_item_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: inactive_user_report_item inactive_user_report_item_user_uid_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.inactive_user_report_item
    ADD CONSTRAINT inactive_user_report_item_user_uid_fk FOREIGN KEY (user_uid) REFERENCES onboard."user"(uid) ON DELETE CASCADE;
-- Name: job_run job_run_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.job_run
    ADD CONSTRAINT job_run_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: job_run job_run_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.job_run
    ADD CONSTRAINT job_run_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: tenant tenant_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.tenant
    ADD CONSTRAINT tenant_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: tenant tenant_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.tenant
    ADD CONSTRAINT tenant_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: user_addon_info user_addon_info_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_addon_info
    ADD CONSTRAINT user_addon_info_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: user_addon_info user_addon_info_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_addon_info
    ADD CONSTRAINT user_addon_info_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: user_addon_info user_addon_info_user_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_addon_info
    ADD CONSTRAINT user_addon_info_user_fk FOREIGN KEY (user_uid, user_type) REFERENCES onboard."user"(uid, user_type) ON DELETE CASCADE;
-- Name: user user_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard."user"
    ADD CONSTRAINT user_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: user_group user_group_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_group
    ADD CONSTRAINT user_group_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: user_group user_group_group_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_group
    ADD CONSTRAINT user_group_group_fk FOREIGN KEY (group_uid) REFERENCES onboard.auth_group(uid);
-- Name: user_group user_group_membership_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_group
    ADD CONSTRAINT user_group_membership_fk FOREIGN KEY (user_uid, tenant_uid) REFERENCES onboard.user_tenant(user_uid, tenant_uid) ON DELETE CASCADE;
-- Name: user_group user_group_role_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_group
    ADD CONSTRAINT user_group_role_fk FOREIGN KEY (group_uid, role_type) REFERENCES onboard.auth_group(uid, role_type);
-- Name: user_group user_group_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_group
    ADD CONSTRAINT user_group_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: user_group user_group_user_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_group
    ADD CONSTRAINT user_group_user_fk FOREIGN KEY (user_uid, user_type) REFERENCES onboard."user"(uid, user_type) ON DELETE CASCADE;
-- Name: user_okta_status_event user_okta_status_event_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_okta_status_event
    ADD CONSTRAINT user_okta_status_event_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: user_okta_status_event user_okta_status_event_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_okta_status_event
    ADD CONSTRAINT user_okta_status_event_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: user_okta_status_event user_okta_status_event_user_uid_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_okta_status_event
    ADD CONSTRAINT user_okta_status_event_user_uid_fk FOREIGN KEY (user_uid) REFERENCES onboard."user"(uid) ON DELETE CASCADE;
-- Name: user_session user_session_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_session
    ADD CONSTRAINT user_session_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: user_session user_session_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_session
    ADD CONSTRAINT user_session_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: user_session user_session_user_uid_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_session
    ADD CONSTRAINT user_session_user_uid_fk FOREIGN KEY (user_uid) REFERENCES onboard."user"(uid) ON DELETE CASCADE;
-- Name: user_tenant user_tenant_created_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_tenant
    ADD CONSTRAINT user_tenant_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: user_tenant user_tenant_tenant_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_tenant
    ADD CONSTRAINT user_tenant_tenant_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: user_tenant user_tenant_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_tenant
    ADD CONSTRAINT user_tenant_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: user_tenant user_tenant_user_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard.user_tenant
    ADD CONSTRAINT user_tenant_user_fk FOREIGN KEY (user_uid) REFERENCES onboard."user"(uid) ON DELETE CASCADE;
-- Name: user user_updated_by_fk; Type: FK CONSTRAINT; Schema: onboard; Owner: -
--

ALTER TABLE ONLY onboard."user"
    ADD CONSTRAINT user_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: customer_addresses customer_addresses_customer_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_addresses
    ADD CONSTRAINT customer_addresses_customer_id_fk FOREIGN KEY (customer_id) REFERENCES public.customers(id) ON DELETE CASCADE;
-- Name: customer_contacts customer_contacts_customer_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_contacts
    ADD CONSTRAINT customer_contacts_customer_id_fk FOREIGN KEY (customer_id) REFERENCES public.customers(id) ON DELETE CASCADE;
-- Name: customer_insights customer_insights_customer_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_insights
    ADD CONSTRAINT customer_insights_customer_id_fk FOREIGN KEY (customer_id) REFERENCES public.customers(id) ON DELETE CASCADE;
-- Name: customer_users customer_users_customer_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_users
    ADD CONSTRAINT customer_users_customer_id_fk FOREIGN KEY (customer_id) REFERENCES public.customers(id) ON DELETE CASCADE;
-- Name: customers customers_tenant_uid_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customers
    ADD CONSTRAINT customers_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: regulatory_verifications regulatory_verifications_customer_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.regulatory_verifications
    ADD CONSTRAINT regulatory_verifications_customer_id_fk FOREIGN KEY (customer_id) REFERENCES public.customers(id) ON DELETE CASCADE;
-- Name: change_request change_request_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: change_request change_request_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: change_request change_request_dependency_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_dependency_uid_fk FOREIGN KEY (dependency_uid) REFERENCES config.dependency(uid);
-- Name: change_request change_request_new_decision_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_new_decision_uid_fk FOREIGN KEY (new_decision_uid) REFERENCES runtime.onboarding_case_decision(uid);
-- Name: change_request change_request_new_document_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_new_document_uid_fk FOREIGN KEY (new_document_uid) REFERENCES runtime.onboarding_case_document(uid);
-- Name: change_request change_request_new_value_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_new_value_uid_fk FOREIGN KEY (new_value_uid) REFERENCES runtime.onboarding_case_value(uid);
-- Name: change_request change_request_old_decision_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_old_decision_uid_fk FOREIGN KEY (old_decision_uid) REFERENCES runtime.onboarding_case_decision(uid);
-- Name: change_request change_request_old_document_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_old_document_uid_fk FOREIGN KEY (old_document_uid) REFERENCES runtime.onboarding_case_document(uid);
-- Name: change_request change_request_old_value_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_old_value_uid_fk FOREIGN KEY (old_value_uid) REFERENCES runtime.onboarding_case_value(uid);
-- Name: change_request change_request_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: change_request change_request_resulting_outbox_action_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_resulting_outbox_action_uid_fk FOREIGN KEY (resulting_outbox_action_uid) REFERENCES runtime.outbox_action(uid);
-- Name: change_request change_request_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: change_request change_request_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: change_request change_request_workflow_step_instance_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.change_request
    ADD CONSTRAINT change_request_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid);
-- Name: evaluation_log evaluation_log_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.evaluation_log
    ADD CONSTRAINT evaluation_log_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: evaluation_log evaluation_log_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.evaluation_log
    ADD CONSTRAINT evaluation_log_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: evaluation_log evaluation_log_event_inbox_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.evaluation_log
    ADD CONSTRAINT evaluation_log_event_inbox_uid_fk FOREIGN KEY (event_inbox_uid) REFERENCES runtime.event_inbox(uid);
-- Name: evaluation_log evaluation_log_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.evaluation_log
    ADD CONSTRAINT evaluation_log_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: evaluation_log evaluation_log_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.evaluation_log
    ADD CONSTRAINT evaluation_log_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: evaluation_log evaluation_log_workflow_version_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.evaluation_log
    ADD CONSTRAINT evaluation_log_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid);
-- Name: event_inbox event_inbox_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.event_inbox
    ADD CONSTRAINT event_inbox_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: event_inbox event_inbox_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.event_inbox
    ADD CONSTRAINT event_inbox_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: event_inbox event_inbox_event_definition_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.event_inbox
    ADD CONSTRAINT event_inbox_event_definition_uid_fk FOREIGN KEY (event_definition_uid) REFERENCES config.event_definition(uid);
-- Name: event_inbox event_inbox_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.event_inbox
    ADD CONSTRAINT event_inbox_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: event_inbox event_inbox_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.event_inbox
    ADD CONSTRAINT event_inbox_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: event_inbox event_inbox_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.event_inbox
    ADD CONSTRAINT event_inbox_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: exception_instance exception_instance_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.exception_instance
    ADD CONSTRAINT exception_instance_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: exception_instance exception_instance_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.exception_instance
    ADD CONSTRAINT exception_instance_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: exception_instance exception_instance_exception_type_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.exception_instance
    ADD CONSTRAINT exception_instance_exception_type_uid_fk FOREIGN KEY (exception_type_uid) REFERENCES config.exception_type(uid);
-- Name: exception_instance exception_instance_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.exception_instance
    ADD CONSTRAINT exception_instance_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: exception_instance exception_instance_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.exception_instance
    ADD CONSTRAINT exception_instance_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: exception_instance exception_instance_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.exception_instance
    ADD CONSTRAINT exception_instance_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: exception_instance exception_instance_workflow_step_instance_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.exception_instance
    ADD CONSTRAINT exception_instance_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid);
-- Name: external_ref external_ref_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.external_ref
    ADD CONSTRAINT external_ref_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: external_ref external_ref_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.external_ref
    ADD CONSTRAINT external_ref_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: external_ref external_ref_onboarding_case_account_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.external_ref
    ADD CONSTRAINT external_ref_onboarding_case_account_uid_fk FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(uid);
-- Name: external_ref external_ref_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.external_ref
    ADD CONSTRAINT external_ref_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: external_ref external_ref_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.external_ref
    ADD CONSTRAINT external_ref_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: external_ref external_ref_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.external_ref
    ADD CONSTRAINT external_ref_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_case_account onboarding_case_account_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_account
    ADD CONSTRAINT onboarding_case_account_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: onboarding_case_account onboarding_case_account_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_account
    ADD CONSTRAINT onboarding_case_account_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_case_account onboarding_case_account_onboarding_case_parent_account_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_account
    ADD CONSTRAINT onboarding_case_account_onboarding_case_parent_account_fk FOREIGN KEY (onboarding_case_uid, parent_account_uid) REFERENCES runtime.onboarding_case_account(onboarding_case_uid, uid);
-- Name: onboarding_case_account onboarding_case_account_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_account
    ADD CONSTRAINT onboarding_case_account_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: onboarding_case_account onboarding_case_account_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_account
    ADD CONSTRAINT onboarding_case_account_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: onboarding_case_account onboarding_case_account_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_account
    ADD CONSTRAINT onboarding_case_account_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_case onboarding_case_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_case onboarding_case_customer_type_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_customer_type_uid_fk FOREIGN KEY (customer_type_uid) REFERENCES config.customer_type(uid);
-- Name: onboarding_case_decision onboarding_case_decision_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_decision
    ADD CONSTRAINT onboarding_case_decision_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: onboarding_case_decision onboarding_case_decision_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_decision
    ADD CONSTRAINT onboarding_case_decision_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_case_decision onboarding_case_decision_onboarding_case_account_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_decision
    ADD CONSTRAINT onboarding_case_decision_onboarding_case_account_uid_fk FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(uid);
-- Name: onboarding_case_decision onboarding_case_decision_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_decision
    ADD CONSTRAINT onboarding_case_decision_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: onboarding_case_decision onboarding_case_decision_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_decision
    ADD CONSTRAINT onboarding_case_decision_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: onboarding_case_decision onboarding_case_decision_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_decision
    ADD CONSTRAINT onboarding_case_decision_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_case_document onboarding_case_document_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_document
    ADD CONSTRAINT onboarding_case_document_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: onboarding_case_document onboarding_case_document_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_document
    ADD CONSTRAINT onboarding_case_document_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_case_document onboarding_case_document_document_type_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_document
    ADD CONSTRAINT onboarding_case_document_document_type_uid_fk FOREIGN KEY (document_type_uid) REFERENCES config.document_type(uid);
-- Name: onboarding_case_document onboarding_case_document_document_type_version_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_document
    ADD CONSTRAINT onboarding_case_document_document_type_version_uid_fk FOREIGN KEY (document_type_version_uid) REFERENCES config.document_type_version(uid);
-- Name: onboarding_case_document onboarding_case_document_onboarding_case_account_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_document
    ADD CONSTRAINT onboarding_case_document_onboarding_case_account_uid_fk FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(uid);
-- Name: onboarding_case_document onboarding_case_document_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_document
    ADD CONSTRAINT onboarding_case_document_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: onboarding_case_document onboarding_case_document_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_document
    ADD CONSTRAINT onboarding_case_document_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: onboarding_case_document onboarding_case_document_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_document
    ADD CONSTRAINT onboarding_case_document_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_case onboarding_case_owner_user_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_owner_user_uid_fk FOREIGN KEY (owner_user_uid) REFERENCES onboard."user"(uid);
-- Name: onboarding_case onboarding_case_owning_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_owning_tenant_uid_fk FOREIGN KEY (owning_tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: onboarding_case onboarding_case_parent_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_parent_fk FOREIGN KEY (parent_onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: onboarding_case onboarding_case_primary_user_uid_fkey; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_primary_user_uid_fkey FOREIGN KEY (primary_user_uid) REFERENCES onboard."user"(uid);
-- Name: onboarding_case onboarding_case_reason_code_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_reason_code_uid_fk FOREIGN KEY (reason_code_uid) REFERENCES config.reason_code(uid);
-- Name: onboarding_case onboarding_case_site_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_site_fk FOREIGN KEY (parent_onboarding_case_uid, site_account_uid) REFERENCES runtime.onboarding_case_account(onboarding_case_uid, uid);
-- Name: onboarding_case onboarding_case_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: onboarding_case onboarding_case_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_case_value onboarding_case_value_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_value
    ADD CONSTRAINT onboarding_case_value_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: onboarding_case_value onboarding_case_value_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_value
    ADD CONSTRAINT onboarding_case_value_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_case_value onboarding_case_value_data_field_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_value
    ADD CONSTRAINT onboarding_case_value_data_field_uid_fk FOREIGN KEY (data_field_uid) REFERENCES config.data_field(uid);
-- Name: onboarding_case_value onboarding_case_value_evidence_document_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_value
    ADD CONSTRAINT onboarding_case_value_evidence_document_uid_fk FOREIGN KEY (evidence_document_uid) REFERENCES runtime.onboarding_case_document(uid);
-- Name: onboarding_case_value onboarding_case_value_onboarding_case_account_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_value
    ADD CONSTRAINT onboarding_case_value_onboarding_case_account_uid_fk FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(uid);
-- Name: onboarding_case_value onboarding_case_value_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_value
    ADD CONSTRAINT onboarding_case_value_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: onboarding_case_value onboarding_case_value_supersedes_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_value
    ADD CONSTRAINT onboarding_case_value_supersedes_uid_fk FOREIGN KEY (supersedes_uid) REFERENCES runtime.onboarding_case_value(uid);
-- Name: onboarding_case_value onboarding_case_value_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_value
    ADD CONSTRAINT onboarding_case_value_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: onboarding_case_value onboarding_case_value_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case_value
    ADD CONSTRAINT onboarding_case_value_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_case onboarding_case_workflow_version_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_case
    ADD CONSTRAINT onboarding_case_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid);
-- Name: onboarding_status_history onboarding_status_history_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_status_history
    ADD CONSTRAINT onboarding_status_history_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: onboarding_status_history onboarding_status_history_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_status_history
    ADD CONSTRAINT onboarding_status_history_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: onboarding_status_history onboarding_status_history_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_status_history
    ADD CONSTRAINT onboarding_status_history_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: onboarding_status_history onboarding_status_history_reason_code_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_status_history
    ADD CONSTRAINT onboarding_status_history_reason_code_uid_fk FOREIGN KEY (reason_code_uid) REFERENCES config.reason_code(uid);
-- Name: onboarding_status_history onboarding_status_history_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.onboarding_status_history
    ADD CONSTRAINT onboarding_status_history_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: outbox_action outbox_action_adapter_operation_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_adapter_operation_uid_fk FOREIGN KEY (adapter_operation_uid) REFERENCES config.adapter_operation(uid);
-- Name: outbox_action outbox_action_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: outbox_action outbox_action_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: outbox_action outbox_action_notification_audience_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_notification_audience_uid_fk FOREIGN KEY (notification_audience_uid) REFERENCES config.notification_audience(uid);
-- Name: outbox_action outbox_action_notification_template_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_notification_template_uid_fk FOREIGN KEY (notification_template_uid) REFERENCES config.notification_template(uid);
-- Name: outbox_action outbox_action_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: outbox_action outbox_action_queue_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_queue_uid_fk FOREIGN KEY (queue_uid) REFERENCES config.queue(uid);
-- Name: outbox_action outbox_action_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: outbox_action outbox_action_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: outbox_action outbox_action_workflow_step_instance_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.outbox_action
    ADD CONSTRAINT outbox_action_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid);
-- Name: scheduled_event scheduled_event_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.scheduled_event
    ADD CONSTRAINT scheduled_event_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: scheduled_event scheduled_event_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.scheduled_event
    ADD CONSTRAINT scheduled_event_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: scheduled_event scheduled_event_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.scheduled_event
    ADD CONSTRAINT scheduled_event_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: scheduled_event scheduled_event_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.scheduled_event
    ADD CONSTRAINT scheduled_event_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: scheduled_event scheduled_event_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.scheduled_event
    ADD CONSTRAINT scheduled_event_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: scheduled_event scheduled_event_workflow_step_instance_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.scheduled_event
    ADD CONSTRAINT scheduled_event_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid);
-- Name: sla_clock_event sla_clock_event_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.sla_clock_event
    ADD CONSTRAINT sla_clock_event_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: sla_clock_event sla_clock_event_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.sla_clock_event
    ADD CONSTRAINT sla_clock_event_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: sla_clock_event sla_clock_event_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.sla_clock_event
    ADD CONSTRAINT sla_clock_event_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: sla_clock_event sla_clock_event_sla_milestone_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.sla_clock_event
    ADD CONSTRAINT sla_clock_event_sla_milestone_uid_fk FOREIGN KEY (sla_milestone_uid) REFERENCES config.sla_milestone(uid);
-- Name: sla_clock_event sla_clock_event_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.sla_clock_event
    ADD CONSTRAINT sla_clock_event_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: sla_clock_event sla_clock_event_workflow_step_instance_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.sla_clock_event
    ADD CONSTRAINT sla_clock_event_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid);
-- Name: task task_assigned_to_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_assigned_to_fk FOREIGN KEY (assigned_to) REFERENCES onboard."user"(uid);
-- Name: task task_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: task task_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: task task_for_user_uid_fkey; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_for_user_uid_fkey FOREIGN KEY (for_user_uid) REFERENCES onboard."user"(uid);
-- Name: task task_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: task task_outbox_action_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_outbox_action_uid_fk FOREIGN KEY (outbox_action_uid) REFERENCES runtime.outbox_action(uid);
-- Name: task task_queue_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_queue_uid_fk FOREIGN KEY (queue_uid) REFERENCES config.queue(uid);
-- Name: task task_step_instance_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_step_instance_tenant_fk FOREIGN KEY (workflow_step_instance_uid, tenant_uid) REFERENCES runtime.workflow_step_instance(uid, tenant_uid);
-- Name: task task_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: task task_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: task task_workflow_step_instance_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.task
    ADD CONSTRAINT task_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid);
-- Name: tenant_id tenant_id_case_account_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.tenant_id
    ADD CONSTRAINT tenant_id_case_account_fk FOREIGN KEY (onboarding_case_uid, onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(onboarding_case_uid, uid) ON DELETE SET NULL (onboarding_case_account_uid);
-- Name: tenant_id tenant_id_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.tenant_id
    ADD CONSTRAINT tenant_id_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid) ON DELETE SET NULL (onboarding_case_uid);
-- Name: tenant_id tenant_id_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.tenant_id
    ADD CONSTRAINT tenant_id_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: tenant_id tenant_id_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.tenant_id
    ADD CONSTRAINT tenant_id_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: tenant_id tenant_id_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.tenant_id
    ADD CONSTRAINT tenant_id_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_step_input_record workflow_step_input_record_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_input_record
    ADD CONSTRAINT workflow_step_input_record_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: workflow_step_input_record workflow_step_input_record_instance_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_input_record
    ADD CONSTRAINT workflow_step_input_record_instance_tenant_fk FOREIGN KEY (workflow_step_instance_uid, tenant_uid) REFERENCES runtime.workflow_step_instance(uid, tenant_uid);
-- Name: workflow_step_input_record workflow_step_input_record_onboarding_case_decision_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_input_record
    ADD CONSTRAINT workflow_step_input_record_onboarding_case_decision_uid_fk FOREIGN KEY (onboarding_case_decision_uid) REFERENCES runtime.onboarding_case_decision(uid);
-- Name: workflow_step_input_record workflow_step_input_record_onboarding_case_document_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_input_record
    ADD CONSTRAINT workflow_step_input_record_onboarding_case_document_uid_fk FOREIGN KEY (onboarding_case_document_uid) REFERENCES runtime.onboarding_case_document(uid);
-- Name: workflow_step_input_record workflow_step_input_record_onboarding_case_value_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_input_record
    ADD CONSTRAINT workflow_step_input_record_onboarding_case_value_uid_fk FOREIGN KEY (onboarding_case_value_uid) REFERENCES runtime.onboarding_case_value(uid);
-- Name: workflow_step_input_record workflow_step_input_record_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_input_record
    ADD CONSTRAINT workflow_step_input_record_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: workflow_step_input_record workflow_step_input_record_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_input_record
    ADD CONSTRAINT workflow_step_input_record_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_step_input_record workflow_step_input_record_workflow_step_instance_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_input_record
    ADD CONSTRAINT workflow_step_input_record_workflow_step_instance_uid_fk FOREIGN KEY (workflow_step_instance_uid) REFERENCES runtime.workflow_step_instance(uid);
-- Name: workflow_step_instance workflow_step_instance_case_tenant_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_case_tenant_fk FOREIGN KEY (onboarding_case_uid, tenant_uid) REFERENCES runtime.onboarding_case(uid, tenant_uid);
-- Name: workflow_step_instance workflow_step_instance_created_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user"(uid);
-- Name: workflow_step_instance workflow_step_instance_onboarding_case_account_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_onboarding_case_account_uid_fk FOREIGN KEY (onboarding_case_account_uid) REFERENCES runtime.onboarding_case_account(uid);
-- Name: workflow_step_instance workflow_step_instance_onboarding_case_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_onboarding_case_uid_fk FOREIGN KEY (onboarding_case_uid) REFERENCES runtime.onboarding_case(uid);
-- Name: workflow_step_instance workflow_step_instance_onboarding_case_workflow_version_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_onboarding_case_workflow_version_fk FOREIGN KEY (onboarding_case_uid, workflow_version_uid) REFERENCES runtime.onboarding_case(uid, workflow_version_uid);
-- Name: workflow_step_instance workflow_step_instance_scope_data_field_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_scope_data_field_uid_fk FOREIGN KEY (scope_data_field_uid) REFERENCES config.data_field(uid);
-- Name: workflow_step_instance workflow_step_instance_tenant_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_tenant_uid_fk FOREIGN KEY (tenant_uid) REFERENCES onboard.tenant(uid);
-- Name: workflow_step_instance workflow_step_instance_updated_by_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user"(uid);
-- Name: workflow_step_instance workflow_step_instance_workflow_step_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_workflow_step_uid_fk FOREIGN KEY (workflow_step_uid) REFERENCES config.workflow_step(uid);
-- Name: workflow_step_instance workflow_step_instance_workflow_version_uid_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version(uid);
-- Name: workflow_step_instance workflow_step_instance_workflow_version_workflow_step_scope_fk; Type: FK CONSTRAINT; Schema: runtime; Owner: -
--

ALTER TABLE ONLY runtime.workflow_step_instance
    ADD CONSTRAINT workflow_step_instance_workflow_version_workflow_step_scope_fk FOREIGN KEY (workflow_version_uid, workflow_step_uid, scope) REFERENCES config.workflow_step(workflow_version_uid, uid, scope);

--
-- PostgreSQL database dump complete
--
