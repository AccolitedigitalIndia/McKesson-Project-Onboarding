-- The data dictionary: the 93 fields the rules and facts read and write. Safe to run again (an existing field is updated).
--   * 54 are named by the stage-catalog facts and by the 11 HTML sample rules (inputs, and outcomes written by the rule engine).
--   * 38 come from the data catalog of the Rules Editor POC branch (catalog/facts.yaml: 27, outcomes.yaml: 11).
--     A field in both is defined by the catalog (existing_customer).
-- In the POC, inputs are called "facts". In this schema a fact is a true or false statement, and an input is a data field.
--
-- data_type: yes/no is boolean, number and money are numeric, choice and state are code, choices is json, text and date as they are.
-- The POC catalog also has, per field, a description, the allowed values, aliases, whether it is collected at intake, and the
-- downstream systems. The data_field table has no column for them, so they are kept as the comment above each catalog field.
-- writer_role: customer for what is collected at intake, rule_engine for an outcome or a value looked up in a list, integration for an
-- outside lookup, system for the rest. Sensitivity is a first guess.

INSERT INTO config.data_field (created_by, updated_by, field_key, label, data_type, writer_role, sensitivity, is_pii)
VALUES
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'lexisnexis_result', 'LexisNexis lookup result', 'json', 'integration', 'confidential', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'hibcc_result', 'HIBCC lookup result', 'json', 'integration', 'confidential', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'npi_result', 'NPI lookup result', 'json', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'lexisnexis_failed', 'LexisNexis lookup failed unexpectedly', 'boolean', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'hibcc_failed', 'HIBCC lookup failed unexpectedly', 'boolean', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'npi_failed', 'NPI lookup failed unexpectedly', 'boolean', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'sap_account_number', 'SAP account number', 'identifier', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'primary_contact_email', 'Primary contact email', 'text', 'customer', 'confidential', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'contact_email_check', 'Result of the contact email check (status and reason)', 'json', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'intake_classification', 'The intake answers sorted by data group', 'json', 'integration', 'confidential', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'team_lic_member', 'Member of Licensing and compliance who answers the intake', 'text', 'customer', 'confidential', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'team_ap_member', 'Member of Accounts payable who answers the intake', 'text', 'customer', 'confidential', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'intake_document_set', 'Documents the intake form asks for (full or small set)', 'text', 'customer', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'legal_name', 'Legal name', 'text', 'customer', 'confidential', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'address', 'Business address', 'json', 'customer', 'confidential', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'npi', 'Organization NPI', 'text', 'sales', 'confidential', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'dea_number', 'DEA number', 'text', 'customer', 'confidential', true),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ship_to_confirmed', 'Ship-to address confirmed', 'boolean', 'employee', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'hin_lookup', 'HIN found by lookup', 'identifier', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'hin_declared_none', 'The customer says they have no HIN', 'boolean', 'customer', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'hin_issued', 'HIN issued by HIBCC', 'identifier', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'gpo_status', 'GPO enrollment status', 'code', 'employee', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'pricing_approved', 'Approved pricing has been received', 'boolean', 'integration', 'confidential', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'services', 'Services the customer bought', 'json', 'sales', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'est_drug_spend', 'Estimated annual drug spend', 'numeric', 'sales', 'confidential', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'location_count', 'Number of locations', 'numeric', 'sales', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'site_count', 'Number of sites on the project', 'numeric', 'sales', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'existing_parent_account', 'Existing parent account (an id, or none)', 'identifier', 'sales', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'sap_account_type', 'SAP account type (MSPL or ONCL)', 'code', 'sales', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'specialty', 'Specialty', 'code', 'sales', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'account_hierarchy', 'Account hierarchy (parent or child)', 'code', 'sales', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'customer_group', 'Customer groups (for example 53, 59, 61, TRG, CSH, HPG)', 'json', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'customer_group_count', 'Number of customer groups', 'numeric', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'designations', 'Designations (MID, 340B, 3PL, COT 16, retina, Substance D)', 'json', 'sales', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'distribution_type', 'Distribution type (primary or secondary)', 'code', 'sales', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'gpo_type', 'GPO type (for example Onmark, Unity)', 'code', 'sales', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'documents_received', 'Documents received', 'json', 'system', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'extraction_confidence', 'Extraction confidence, 0.0 to 1.0, per field', 'numeric', 'system', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'parent_account_number', 'Parent account number', 'identifier', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'open_case_count', 'Open cases', 'numeric', 'system', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'underwriting_status', 'Underwriting status', 'code', 'employee', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'hierarchy_depth', 'Depth of the account hierarchy', 'numeric', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'step', 'The step a rule is asked about', 'code', 'system', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'start_date', 'The date the step started', 'date', 'system', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'days_in_queue', 'Days the case has been in the queue', 'numeric', 'system', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'document_type', 'Type of the document', 'code', 'system', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'validation_result', 'Result of the deterministic check (DEA, NPI, licence, HIBCC, address)', 'code', 'integration', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'account_request_type', 'Account request type: parent_only, child_only or parent_plus_child', 'code', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'bulk_upload', 'The locations are loaded in bulk', 'boolean', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'intake_path', 'Intake path: standard or manual', 'code', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'assumption_flag', 'A value was assumed, not stated', 'boolean', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'can_create', 'Whether the account can be created: yes or wait', 'code', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'form_set', 'The list of forms to send', 'json', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'package_complete', 'The credit package is complete', 'boolean', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'missing_documents', 'The documents missing from the credit package', 'json', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'enhanced_docs_required', 'Enhanced credit documentation is required', 'boolean', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'shell_account_eligible', 'A shell account may be created', 'boolean', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'mdm_queue', 'Master data queue: standard or senior', 'code', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'due_date', 'The due date of the step', 'date', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'escalation_threshold', 'When the case is escalated, as an ISO 8601 duration', 'text', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'review_route', 'Review route: human_review or auto_apply', 'code', 'rule_engine', 'internal', false),
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'priority', 'Priority: high or normal', 'code', 'rule_engine', 'internal', false),
  -- catalog type choice; values: Healthcare network | GPO | Independent pharmacy | LTC facility | Other; aliases: archetype, customer archetype; collected at intake; downstream: CRM; The customer archetype chosen at intake.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'archetype', 'Customer type', 'code', 'customer', 'internal', false),
  -- catalog type number; aliases: owners; collected at intake; downstream: CRM, Credit; How many owners the legal entity has.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'number_of_owners', 'Number of owners', 'numeric', 'customer', 'internal', false),
  -- catalog type money; aliases: spend, yearly spend; collected at intake; downstream: CRM; Expected yearly purchase spend.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'annual_spend', 'Annual spend', 'numeric', 'customer', 'confidential', false),
  -- catalog type yes/no; aliases: is a health system; collected at intake; downstream: CRM; Whether the customer is a health system.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'health_system', 'Health system', 'boolean', 'customer', 'internal', false),
  -- catalog type yes/no; aliases: controlled substances ordered, orders controlled; collected at intake; downstream: CRM, Compliance; Whether the customer will order controlled substances.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'orders_controlled_substances', 'Orders controlled substances', 'boolean', 'customer', 'internal', false),
  -- catalog type choice; values: Strong | Weak | No match; aliases: lexis match, lexisnexis; not collected at intake; Strength of the LexisNexis identity match.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'lexisnexis_match', 'LexisNexis match', 'code', 'integration', 'internal', false),
  -- catalog type yes/no; aliases: current customer; collected at intake; downstream: CRM; Whether the customer already has an account.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'existing_customer', 'Existing customer', 'boolean', 'customer', 'internal', false),
  -- catalog type yes/no; aliases: dba matches hibcc; collected at intake; Whether the DBA name matches the HIBCC record.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'dba_matches_hibcc', 'DBA name matches HIBCC', 'boolean', 'customer', 'internal', false),
  -- catalog type yes/no; aliases: bank statement matches, bank statement entity; collected at intake; Whether the bank statement is for the legal entity on the application.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'bank_statement_entity_matches', 'Bank statement entity matches application', 'boolean', 'customer', 'internal', false),
  -- catalog type state; aliases: state, license state; collected at intake; downstream: CRM, Compliance; The US state of the license.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'license_state', 'License state', 'code', 'customer', 'internal', false),
  -- catalog type choice; values: A | B | C | D | E; aliases: state address group; not collected at intake; Address-matching group of the license state, from the state address groups list.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'address_group', 'Address group', 'code', 'rule_engine', 'internal', false),
  -- catalog type choice; values: MD | DO | APRN | Nurse practitioner | Physician assistant | RN | LPN | Facility; aliases: license, type of license; collected at intake; downstream: Compliance; Type of the state license.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'license_type', 'License type', 'code', 'customer', 'internal', false),
  -- catalog type choice; values: Hospital | Pharmacy | Ambulatory Surgical Center; aliases: facility; collected at intake; downstream: Compliance; Kind of facility, for facility licenses.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'facility_type', 'Facility type', 'code', 'customer', 'internal', false),
  -- catalog type yes/no; aliases: address matches license, exact address match; collected at intake; downstream: Compliance; Account address matches the state license address exactly.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'address_matches_license', 'Account address matches license address', 'boolean', 'customer', 'internal', false),
  -- catalog type yes/no; aliases: address matches physician license; collected at intake; downstream: Compliance; Account address matches the physician license address.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'address_matches_physician_license', 'Account address matches physician license address', 'boolean', 'customer', 'internal', false),
  -- catalog type yes/no; aliases: address matches dea; collected at intake; downstream: Compliance; Account address matches the DEA license address.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'address_matches_dea', 'Account address matches DEA address', 'boolean', 'customer', 'internal', false),
  -- catalog type yes/no; aliases: address on state site, listed on the state site; not collected at intake; Account address appears on the licensing site of the state. Comes from an outside lookup.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'address_on_state_site', 'Account address on state site', 'boolean', 'integration', 'internal', false),
  -- catalog type yes/no; aliases: approved attestation, attestation on file; collected at intake; downstream: Compliance; An approved attestation letter is on file.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'approved_attestation', 'Approved attestation on file', 'boolean', 'customer', 'internal', false),
  -- catalog type yes/no; aliases: autonomous practice; collected at intake; downstream: Compliance; The license shows an Autonomous Practice APRN certification or qualification.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'autonomous_practice_aprn', 'Autonomous Practice APRN', 'boolean', 'customer', 'internal', false),
  -- catalog type yes/no; aliases: collaborative-practice agreement, collaborative practice agreement; collected at intake; downstream: Compliance; Collaborative-practice agreement with a supervising physician at the same location.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'collaborative_agreement', 'Collaborative-practice agreement at same location', 'boolean', 'customer', 'internal', false),
  -- catalog type yes/no; aliases: same license holder, same holder; not collected at intake; State license, DEA, NPI and controlled-substance license belong to one holder.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'same_holder', 'All identifiers belong to the same holder', 'boolean', 'system', 'internal', false),
  -- catalog type yes/no; aliases: tddd license; collected at intake; downstream: Compliance; An Ohio TDDD license is on file.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'tddd_license_on_file', 'TDDD license on file', 'boolean', 'customer', 'internal', false),
  -- catalog type yes/no; aliases: tddd address matches; not collected at intake; TDDD address matches the account address exactly.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'tddd_address_matches', 'TDDD address matches account', 'boolean', 'system', 'internal', false),
  -- catalog type yes/no; aliases: tddd supervisor, supervising physician; not collected at intake; The supervising physician on the TDDD is the physician on the account. Comes from an outside lookup.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'tddd_supervisor_is_account_physician', 'TDDD supervisor is account physician', 'boolean', 'integration', 'internal', false),
  -- catalog type yes/no; aliases: tddd exemption signed, exemption signed; collected at intake; downstream: Compliance; A TDDD exemption form signed by the license holder is on file.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'tddd_exemption_signed', 'TDDD exemption signed by license holder', 'boolean', 'customer', 'internal', false),
  -- catalog type date; aliases: exemption signature date, exemption date; collected at intake; downstream: Compliance; Date the TDDD exemption was signed. Valid for one year.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'tddd_exemption_date', 'TDDD exemption signature date', 'date', 'customer', 'internal', false),
  -- catalog type date; aliases: today, date evaluated; not collected at intake; The date a case is evaluated on.
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'evaluation_date', 'Evaluation date', 'date', 'system', 'internal', false),
  -- catalog type choice; values: None | Short form | Full application; aliases: credit application form
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'credit_application', 'Credit application', 'code', 'rule_engine', 'internal', false),
  -- catalog type choice; values: Monitored | Automated; aliases: onboarding path
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'path', 'Path', 'code', 'rule_engine', 'internal', false),
  -- catalog type yes/no; aliases: dea required, ask for a dea
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'dea_required', 'DEA registration required', 'boolean', 'rule_engine', 'internal', false),
  -- catalog type yes/no; aliases: attestation letter
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'attestation_required', 'Attestation required', 'boolean', 'rule_engine', 'internal', false),
  -- catalog type yes/no; aliases: copy of the license
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'license_copy_required', 'License copy required', 'boolean', 'rule_engine', 'internal', false),
  -- catalog type choices; values: W-9 | Bank statement | Credit application | State license copy | DEA registration copy | TDDD license | TDDD exemption | Attestation letter; aliases: documents
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'required_documents', 'Required documents', 'json', 'rule_engine', 'internal', false),
  -- catalog type yes/no; aliases: license is acceptable
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'license_acceptable', 'License acceptable', 'boolean', 'rule_engine', 'internal', false),
  -- catalog type choice; values: Match | Attestation accepted | Blocked | Not required; aliases: address check
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'address_check_result', 'Address check result', 'code', 'rule_engine', 'internal', false),
  -- catalog type yes/no; aliases: controlled substances authorized, authorized for controlled substances
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'controlled_substances_allowed', 'Controlled substances allowed', 'boolean', 'rule_engine', 'internal', false),
  -- catalog type yes/no; aliases: tddd met
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'tddd_requirement_met', 'TDDD requirement met', 'boolean', 'rule_engine', 'internal', false),
  -- catalog type choice; values: None | DBA name mismatch | Bank statement mismatch | Same holder mismatch; aliases: send back
  ('ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'send_back_reason', 'Send-back reason', 'code', 'rule_engine', 'internal', false)
ON CONFLICT (field_key) DO UPDATE SET
  label = EXCLUDED.label,
  data_type = EXCLUDED.data_type,
  writer_role = EXCLUDED.writer_role,
  sensitivity = EXCLUDED.sensitivity,
  is_pii = EXCLUDED.is_pii,
  updated_by = EXCLUDED.updated_by;

-- The site-level fields: a child onboarding (a child site of the customer) never reads them from its parent, it needs its own value.
-- Every other field inherits (config.data_field.inherit defaults to true), and a value set on the child still wins.
UPDATE config.data_field SET inherit = false, updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'
WHERE field_key IN ('legal_name', 'address', 'sap_account_number', 'dea_number', 'license_state', 'license_type')
  AND updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff'; -- a row someone edited since the seed is left alone
