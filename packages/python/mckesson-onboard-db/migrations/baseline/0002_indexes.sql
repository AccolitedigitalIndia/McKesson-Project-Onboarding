-- Baseline, part 2: indexes
-- Generated from the schema the old migration chain (0001 .. WF24_0001) built. Statements are fully qualified.

-- Name: audit_log_actor_uid_idx; Type: INDEX; Schema: audit; Owner: -
--

CREATE INDEX audit_log_actor_uid_idx ON audit.audit_log USING btree (actor_uid, occurred_at) WHERE (actor_uid IS NOT NULL);
-- Name: audit_log_case_ref_idx; Type: INDEX; Schema: audit; Owner: -
--

CREATE INDEX audit_log_case_ref_idx ON audit.audit_log USING btree (case_ref, occurred_at, uid) WHERE (case_ref IS NOT NULL);
-- Name: audit_log_entity_idx; Type: INDEX; Schema: audit; Owner: -
--

CREATE INDEX audit_log_entity_idx ON audit.audit_log USING btree (entity_type, entity_uid, occurred_at, uid);
-- Name: audit_log_tenant_idx; Type: INDEX; Schema: audit; Owner: -
--

CREATE INDEX audit_log_tenant_idx ON audit.audit_log USING btree (tenant_uid, case_ref, occurred_at);
-- Name: case_view_template_one_draft; Type: INDEX; Schema: config; Owner: -
--

CREATE UNIQUE INDEX case_view_template_one_draft ON config.case_view_template USING btree (code) WHERE (status = 'draft'::text);
-- Name: case_view_template_one_published; Type: INDEX; Schema: config; Owner: -
--

CREATE UNIQUE INDEX case_view_template_one_published ON config.case_view_template USING btree (code) WHERE (status = 'published'::text);
-- Name: document_type_version_one_draft_uk; Type: INDEX; Schema: config; Owner: -
--

CREATE UNIQUE INDEX document_type_version_one_draft_uk ON config.document_type_version USING btree (document_type_uid) WHERE (status = 'draft'::text);
-- Name: document_type_version_one_published_uk; Type: INDEX; Schema: config; Owner: -
--

CREATE UNIQUE INDEX document_type_version_one_published_uk ON config.document_type_version USING btree (document_type_uid) WHERE (status = 'published'::text);
-- Name: milestone_version; Type: INDEX; Schema: config; Owner: -
--

CREATE INDEX milestone_version ON config.milestone USING btree (workflow_version_uid, function_position, "position");
-- Name: onboarding_settings_one_current_uk; Type: INDEX; Schema: config; Owner: -
--

CREATE UNIQUE INDEX onboarding_settings_one_current_uk ON config.onboarding_settings USING btree (is_current) WHERE is_current;
-- Name: sla_target_one; Type: INDEX; Schema: config; Owner: -
--

CREATE UNIQUE INDEX sla_target_one ON config.sla_target USING btree (clock_uid, config_scope, COALESCE(customer_type_uid, '00000000-0000-0000-0000-000000000000'::uuid));
-- Name: wizard_step_published_key_uk; Type: INDEX; Schema: config; Owner: -
--

CREATE UNIQUE INDEX wizard_step_published_key_uk ON config.wizard_step USING btree (config_scope, COALESCE(customer_type_uid, '00000000-0000-0000-0000-000000000000'::uuid), step_key) WHERE (status = 'published'::text);
-- Name: auth_group_permission_permission_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE INDEX auth_group_permission_permission_idx ON onboard.auth_group_permission USING btree (permission_uid);
-- Name: inactive_user_report_item_user_uid_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE INDEX inactive_user_report_item_user_uid_idx ON onboard.inactive_user_report_item USING btree (user_uid);
-- Name: job_run_job_name_started_at_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE INDEX job_run_job_name_started_at_idx ON onboard.job_run USING btree (job_name, started_at DESC);
-- Name: user_addon_info_okta_user_id_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE UNIQUE INDEX user_addon_info_okta_user_id_idx ON onboard.user_addon_info USING btree (okta_user_id) WHERE (okta_user_id IS NOT NULL);
-- Name: user_email_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE INDEX user_email_idx ON onboard."user" USING btree (lower(email));
-- Name: user_external_email_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE UNIQUE INDEX user_external_email_idx ON onboard."user" USING btree (lower(email)) WHERE (user_type = 'external'::text);
-- Name: user_group_group_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE INDEX user_group_group_idx ON onboard.user_group USING btree (group_uid);
-- Name: user_group_tenant_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE INDEX user_group_tenant_idx ON onboard.user_group USING btree (tenant_uid);
-- Name: user_internal_email_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE UNIQUE INDEX user_internal_email_idx ON onboard."user" USING btree (lower(email)) WHERE (user_type = 'internal'::text);
-- Name: user_okta_status_event_okta_user_id_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE INDEX user_okta_status_event_okta_user_id_idx ON onboard.user_okta_status_event USING btree (okta_user_id);
-- Name: user_okta_status_event_user_uid_occurred_at_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE INDEX user_okta_status_event_user_uid_occurred_at_idx ON onboard.user_okta_status_event USING btree (user_uid, occurred_at);
-- Name: user_session_expires_at_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE INDEX user_session_expires_at_idx ON onboard.user_session USING btree (expires_at);
-- Name: user_session_user_uid_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE INDEX user_session_user_uid_idx ON onboard.user_session USING btree (user_uid);
-- Name: user_tenant_tenant_idx; Type: INDEX; Schema: onboard; Owner: -
--

CREATE INDEX user_tenant_tenant_idx ON onboard.user_tenant USING btree (tenant_uid);
-- Name: customers_tenant_uid_uk; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX customers_tenant_uid_uk ON public.customers USING btree (tenant_uid);
-- Name: ix_customer_addresses_customer_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customer_addresses_customer_id ON public.customer_addresses USING btree (customer_id);
-- Name: ix_customer_contacts_customer_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customer_contacts_customer_id ON public.customer_contacts USING btree (customer_id);
-- Name: ix_customer_insights_customer_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customer_insights_customer_id ON public.customer_insights USING btree (customer_id);
-- Name: ix_customer_users_customer_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customer_users_customer_id ON public.customer_users USING btree (customer_id);
-- Name: ix_customer_users_invited_email; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customer_users_invited_email ON public.customer_users USING btree (lower(invited_email));
-- Name: uq_customer_users_customer_email; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_customer_users_customer_email ON public.customer_users USING btree (customer_id, lower(invited_email));
-- Name: change_request_case; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX change_request_case ON runtime.change_request USING btree (onboarding_case_uid);
-- Name: change_request_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX change_request_tenant ON runtime.change_request USING btree (tenant_uid);
-- Name: evaluation_log_onboarding; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX evaluation_log_onboarding ON runtime.evaluation_log USING btree (onboarding_case_uid, evaluated_at DESC);
-- Name: evaluation_log_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX evaluation_log_tenant ON runtime.evaluation_log USING btree (tenant_uid);
-- Name: event_inbox_case; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX event_inbox_case ON runtime.event_inbox USING btree (onboarding_case_uid);
-- Name: event_inbox_new; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX event_inbox_new ON runtime.event_inbox USING btree (received_at) WHERE (status = 'new'::text);
-- Name: event_inbox_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX event_inbox_tenant ON runtime.event_inbox USING btree (tenant_uid);
-- Name: exception_instance_case; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX exception_instance_case ON runtime.exception_instance USING btree (onboarding_case_uid);
-- Name: exception_instance_open; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX exception_instance_open ON runtime.exception_instance USING btree (raised_at) WHERE (status = 'open'::text);
-- Name: exception_instance_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX exception_instance_tenant ON runtime.exception_instance USING btree (tenant_uid);
-- Name: external_ref_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX external_ref_tenant ON runtime.external_ref USING btree (tenant_uid);
-- Name: onboarding_case_account_one_parent_uk; Type: INDEX; Schema: runtime; Owner: -
--

CREATE UNIQUE INDEX onboarding_case_account_one_parent_uk ON runtime.onboarding_case_account USING btree (onboarding_case_uid) WHERE (parent_account_uid IS NULL);
-- Name: onboarding_case_account_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_case_account_tenant ON runtime.onboarding_case_account USING btree (tenant_uid);
-- Name: onboarding_case_created_at_idx; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_case_created_at_idx ON runtime.onboarding_case USING btree (created_at, uid);
-- Name: onboarding_case_decision_current; Type: INDEX; Schema: runtime; Owner: -
--

CREATE UNIQUE INDEX onboarding_case_decision_current ON runtime.onboarding_case_decision USING btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), kind) WHERE is_current;
-- Name: onboarding_case_decision_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_case_decision_tenant ON runtime.onboarding_case_decision USING btree (tenant_uid);
-- Name: onboarding_case_decision_version; Type: INDEX; Schema: runtime; Owner: -
--

CREATE UNIQUE INDEX onboarding_case_decision_version ON runtime.onboarding_case_decision USING btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), kind, version_no);
-- Name: onboarding_case_document_current; Type: INDEX; Schema: runtime; Owner: -
--

CREATE UNIQUE INDEX onboarding_case_document_current ON runtime.onboarding_case_document USING btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), document_key) WHERE is_current;
-- Name: onboarding_case_document_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_case_document_tenant ON runtime.onboarding_case_document USING btree (tenant_uid);
-- Name: onboarding_case_document_version; Type: INDEX; Schema: runtime; Owner: -
--

CREATE UNIQUE INDEX onboarding_case_document_version ON runtime.onboarding_case_document USING btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), document_key, version_no);
-- Name: onboarding_case_one_per_site; Type: INDEX; Schema: runtime; Owner: -
--

CREATE UNIQUE INDEX onboarding_case_one_per_site ON runtime.onboarding_case USING btree (site_account_uid) WHERE (site_account_uid IS NOT NULL);
-- Name: onboarding_case_owner_user_uid_idx; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_case_owner_user_uid_idx ON runtime.onboarding_case USING btree (owner_user_uid);
-- Name: onboarding_case_owning_tenant_uid_idx; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_case_owning_tenant_uid_idx ON runtime.onboarding_case USING btree (owning_tenant_uid);
-- Name: onboarding_case_parent; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_case_parent ON runtime.onboarding_case USING btree (parent_onboarding_case_uid) WHERE (parent_onboarding_case_uid IS NOT NULL);
-- Name: onboarding_case_primary_user_uid_idx; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_case_primary_user_uid_idx ON runtime.onboarding_case USING btree (primary_user_uid);
-- Name: onboarding_case_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_case_tenant ON runtime.onboarding_case USING btree (tenant_uid);
-- Name: onboarding_case_value_current; Type: INDEX; Schema: runtime; Owner: -
--

CREATE UNIQUE INDEX onboarding_case_value_current ON runtime.onboarding_case_value USING btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), data_field_uid) WHERE is_current;
-- Name: onboarding_case_value_field; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_case_value_field ON runtime.onboarding_case_value USING btree (data_field_uid);
-- Name: onboarding_case_value_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_case_value_tenant ON runtime.onboarding_case_value USING btree (tenant_uid);
-- Name: onboarding_case_value_version; Type: INDEX; Schema: runtime; Owner: -
--

CREATE UNIQUE INDEX onboarding_case_value_version ON runtime.onboarding_case_value USING btree (onboarding_case_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), data_field_uid, version_no);
-- Name: onboarding_status_history_case; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_status_history_case ON runtime.onboarding_status_history USING btree (onboarding_case_uid, changed_at);
-- Name: onboarding_status_history_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX onboarding_status_history_tenant ON runtime.onboarding_status_history USING btree (tenant_uid);
-- Name: outbox_action_case; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX outbox_action_case ON runtime.outbox_action USING btree (onboarding_case_uid);
-- Name: outbox_action_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX outbox_action_tenant ON runtime.outbox_action USING btree (tenant_uid);
-- Name: scheduled_event_due; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX scheduled_event_due ON runtime.scheduled_event USING btree (due_at) WHERE (status = 'scheduled'::text);
-- Name: scheduled_event_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX scheduled_event_tenant ON runtime.scheduled_event USING btree (tenant_uid);
-- Name: sla_clock_event_case; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX sla_clock_event_case ON runtime.sla_clock_event USING btree (onboarding_case_uid, sla_milestone_uid, occurred_at);
-- Name: sla_clock_event_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX sla_clock_event_tenant ON runtime.sla_clock_event USING btree (tenant_uid);
-- Name: task_assigned; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX task_assigned ON runtime.task USING btree (assigned_to) WHERE ((assigned_to IS NOT NULL) AND (status = ANY (ARRAY['open'::text, 'in_progress'::text])));
-- Name: task_case; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX task_case ON runtime.task USING btree (onboarding_case_uid);
-- Name: task_for_role_open_idx; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX task_for_role_open_idx ON runtime.task USING btree (for_role) WHERE (status = ANY (ARRAY['open'::text, 'in_progress'::text]));
-- Name: task_for_user_uid_created_at_idx; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX task_for_user_uid_created_at_idx ON runtime.task USING btree (for_user_uid, created_at DESC) WHERE (for_user_uid IS NOT NULL);
-- Name: task_open; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX task_open ON runtime.task USING btree (for_role, priority DESC, due_at) WHERE (status = ANY (ARRAY['open'::text, 'in_progress'::text]));
-- Name: task_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX task_tenant ON runtime.task USING btree (tenant_uid);
-- Name: tenant_id_account; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX tenant_id_account ON runtime.tenant_id USING btree (onboarding_case_account_uid) WHERE (onboarding_case_account_uid IS NOT NULL);
-- Name: tenant_id_salesforce_account_uk; Type: INDEX; Schema: runtime; Owner: -
--

CREATE UNIQUE INDEX tenant_id_salesforce_account_uk ON runtime.tenant_id USING btree (id_value) WHERE (id_type = 'salesforce_account'::text);
-- Name: workflow_step_input_record_instance; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX workflow_step_input_record_instance ON runtime.workflow_step_input_record USING btree (workflow_step_instance_uid);
-- Name: workflow_step_input_record_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX workflow_step_input_record_tenant ON runtime.workflow_step_input_record USING btree (tenant_uid);
-- Name: workflow_step_instance_scope; Type: INDEX; Schema: runtime; Owner: -
--

CREATE UNIQUE INDEX workflow_step_instance_scope ON runtime.workflow_step_instance USING btree (onboarding_case_uid, workflow_step_uid, COALESCE(onboarding_case_account_uid, '00000000-0000-0000-0000-000000000000'::uuid), COALESCE(scope_data_field_uid, '00000000-0000-0000-0000-000000000000'::uuid), COALESCE(scope_document_key, ''::text));
-- Name: workflow_step_instance_status; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX workflow_step_instance_status ON runtime.workflow_step_instance USING btree (onboarding_case_uid, status);
-- Name: workflow_step_instance_step; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX workflow_step_instance_step ON runtime.workflow_step_instance USING btree (workflow_step_uid);
-- Name: workflow_step_instance_tenant; Type: INDEX; Schema: runtime; Owner: -
--

CREATE INDEX workflow_step_instance_tenant ON runtime.workflow_step_instance USING btree (tenant_uid);