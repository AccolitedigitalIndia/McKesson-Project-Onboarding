-- The 21 steps of the Provider Solutions workflow: S01 to S20 of the design page, and S21 Contact approval (added, shown second), in version 1 (the draft). Safe to run again: an existing step is updated.
-- From the Model design tab (name, scope, who, what starts it, what finishes it, material inputs, what happens on a change). The
-- description keeps that text. done_when is a condition over facts: the catalog's "done" fact of the step. S10 and S15 are the
-- exception: their catalog fact (credit_package_sent, account_setup_sent) is the step's own result, so it cannot say they are done. Their
-- work is to put the package or the setup in the queue and notify the person, which happens when they start, so they are done when
-- their start inputs are in (the same facts as their dependencies). Not when the person completes the task: the notice is S10's
-- own on_done action, and the credit decision is S11.
-- who is the roles that do the work, in order. Role keys are placeholders until the application's role names are fixed.
-- Dependencies, change responses and actions of each step are in the next scripts.

WITH v AS (
  SELECT wv.uid
  FROM config.workflow_version wv
  JOIN config.workflow w ON w.uid = wv.workflow_uid
  WHERE w.workflow_key = 'provider_solutions' AND wv.version_no = 1
)
INSERT INTO config.workflow_step
  (created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when, group_label, position, description, documents)
SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', v.uid, s.step_key, s.code, s.name, s.scope, s.who::text[], s.done_when::jsonb, s.group_label, s.position, s.description, s.documents::jsonb
FROM v
CROSS JOIN (VALUES
  ('onboarding_started', 'S01', 'Onboarding started', 'onboarding', '{sales,sales_ops,system}', '{"fact": "onboarding_exists"}', 'Start and intake', 1,
   'Starts when: Sales or Sales Ops moves the opportunity to Secure VOC in Salesforce. Done when: OnBoard has consumed the opportunity and created its onboarding record. Material inputs: Specialty, spend, services, legal name, main contact. If an input changes: Before launch (S03) the change is taken in. After it, it goes through value validation (S07).', '[]'),
  ('contact_approval', 'S21', 'Contact approval', 'onboarding', '{sales_ops}', '{"fact": "contact_approved"}', 'Start and intake', 2,
   'Starts when: The onboarding request carried a contact with an email address, and the worker recorded the contact as a user of the customer''s tenant (the primary user, not yet invited). Done when: A person in Sales Ops has checked the contact and approved it. That is what lets the invitation (S05) go out. Material inputs: The primary contact email. If an input changes: If the email changes after approval, the approval is stale and is raised to a person.', '[]'),
  ('external_data_augmentation', 'S02', 'External data augmentation', 'onboarding', '{system}', '{"fact": "augmentation_complete"}', 'Start and intake', 3,
   'Starts when: The onboarding exists (S01). Done when: LexisNexis, HIBCC and NPI (D&B once contracted) have been called and the results checked against what Sales collected. Mismatches are flagged. Material inputs: Legal name, address, NPI. If an input changes: Before launch, call the sources again. After it, value validation (S07).', '[]'),
  ('onboarding_launch', 'S03', 'Onboarding launch', 'onboarding', '{sales_ops}', '{"fact": "launch_confirmed"}', 'Start and intake', 4,
   'Starts when: External data augmentation is done (S02). Done when: Sales Ops has reviewed the augmented record, accepted or changed it, and confirmed the requirements. That triggers the invitation. Material inputs: The augmented record. If an input changes: Not applicable once launched. Later changes go through validation.', '[]'),
  ('account_number_request', 'S04', 'Account number request', 'account', '{system,master_data}', '{"fact": "account_number_exists"}', 'Start and intake', 5,
   'Starts when: The onboarding is launched (S03). Done when: The SAP customer account number has come back to OnBoard through Salesforce. The account stays blocked for ordering until S15 and S16. Material inputs: The identity and address data the request carried. If an input changes: Freeze point. Once requested, a change to the identity is raised to a person as a master data change. It is not a new request.', '[]'),
  ('customer_access', 'S05', 'Customer access', 'onboarding', '{system,customer}', '{"fact": "customer_signed_in"}', 'Start and intake', 6,
   'Starts when: The onboarding is launched (S03) and the primary contact email is known. Done when: The primary contact has signed in. They can then delegate to, and add, other users. Material inputs: Primary contact email. If an input changes: A new primary contact is sent a new invitation.', '[]'),
  ('customer_intake', 'S06', 'Customer intake', 'onboarding', '{customer}', '{"fact": "intake_complete"}', 'Start and intake', 7,
   'Starts when: The customer has signed in (S05). Done when: Every required answer and document is given and the required forms are signed. It can go from done back to not done. Material inputs: None of its own. It consumes the requirements the rules produce. If an input changes: A new requirement reopens the intake and shows as an outstanding item.', '[{"from_rule": "required_documents"}]'),
  ('value_validation', 'S07', 'Value validation', 'value', '{system,onboarding_team}', '{"fact": "value_validated"}', 'Validation', 8,
   'Starts when: The customer enters or changes a value that the intake rules check, such as an address or a license. Done when: The value passes its rules and any source check, or the onboarding team has resolved the discrepancy. Material inputs: The value. If an input changes: Validate again.', '[]'),
  ('document_validation', 'S08', 'Document validation', 'document', '{system,onboarding_team}', '{"fact": "document_validated"}', 'Validation', 9,
   'Starts when: A document is uploaded and has passed the malware scan. Done when: AI validation confirms it is the expected document and complete, or the onboarding team has dealt with it. Material inputs: The document itself. If an input changes: A new version is validated again. Steps that used the old version are checked for staleness.', '[]'),
  ('hin', 'S09', 'HIN', 'onboarding', '{onboarding_specialist,hibcc}', '{"fact": "hin_issued"}', 'Validation', 10,
   'Starts when: The ship-to is confirmed and no matching HIN is found by lookup, or the customer says they have none. Done when: HIBCC has issued the HIN. Material inputs: Legal name, ship-to address, physician. If an input changes: A HIN request already made for different details is raised to the specialist.', '[]'),
  ('credit_package', 'S10', 'Credit package', 'onboarding', '{system}', '{"all": [{"fact": "credit_info_complete"}, {"fact": "credit_application_signed"}]}', 'Credit', 11,
   'Starts when: All information and documents the credit team requires for the customer type are in and validated (S07, S08), and the credit application is signed. Done when: The package is in the credit queue and the assigned credit person is notified. Material inputs: The credit information and documents in the package. If an input changes: Before the decision, it goes to the credit team as a new version. After the decision, see S11.', '[{"type": "credit_application"}]'),
  ('credit_decision', 'S11', 'Credit decision', 'onboarding', '{credit_team}', '{"fact": "credit_decision_entered"}', 'Credit', 12,
   'Starts when: The credit package is sent (S10). Done when: The credit team has entered approved or denied, with limit, terms and payment method. The customer is told of an approval and Sales of a denial. Material inputs: Legal entity, ownership, the package contents. If an input changes: Freeze point. After the decision, a change of legal entity or ownership reopens credit and is raised to a person.', '[]'),
  ('gpo_enrollment', 'S12', 'GPO enrollment', 'account', '{system,customer,gpo_enrollment_team}', '{"fact": "gpo_enrollment_returned"}', 'GPO and manufacturers', 13,
   'Starts when: The rules say the GPO requires enrollment, the information the form needs is validated, and the account number exists (S04). Done when: The GPO team has entered the enrollment in SAP PRD and returned its status, and the customer is told they are enrolled. Material inputs: Every answer on the signed enrollment form. If an input changes: Freeze point. Once signed, an answer cannot be corrected. A change sends the form back to the customer to re-attest.', '[]'),
  ('manufacturer_declarations', 'S13', 'Manufacturer declarations', 'form', '{system,customer,gpo_team,manufacturers}', '{"all": [{"fact": "declaration_form_signed"}, {"fact": "manufacturer_response_captured"}]}', 'GPO and manufacturers', 14,
   'Starts when: The rules have determined which declarations apply, the information is collected and validated, and the account number (S04) and HIN (S09) exist. Done when: The declaration is signed, handed to the GPO team, sent to the manufacturer, and the response captured. Material inputs: Every answer on the signed form, and the HIN. If an input changes: Freeze point, as for S12. Expiry: some manufacturers need a recent signature, such as 30 days for Amgen.', '[]'),
  ('pricing', 'S14', 'Pricing', 'onboarding', '{pricing_team}', '{"fact": "pricing_approved"}', 'Account setup', 15,
   'Starts when: Not started by OnBoard. Pricing runs as today, triggered from the sales cycle. Done when: Approved pricing has reached Salesforce and SAP, and OnBoard has read it from there. Material inputs: None that OnBoard holds. If an input changes: A change to the approved pricing is read again.', '[]'),
  ('account_setup_completion', 'S15', 'Account setup completion', 'account', '{system}', '{"all": [{"fact": "account_values_validated"}, {"fact": "credit_approved"}, {"fact": "pricing_approved"}, {"fact": "hin_present"}]}', 'Account setup', 16,
   'Starts when: Every value the account needs in SAP is validated, credit is approved (S11), approved pricing is available (S14) and the HIN exists (S09). Done when: The account setup is in the master data queue and the assigned master data person is notified. Material inputs: Every value sent to master data, the credit result and the HIN. If an input changes: Freeze point. Once sent, a change becomes a change request to master data, raised to a person. It is not a resend.', '[]'),
  ('account_unblocked', 'S16', 'Account unblocked', 'account', '{master_data}', '{"fact": "account_unblocked"}', 'Account setup', 17,
   'Starts when: Account setup completion is done (S15). Done when: Master data has confirmed the record is complete and lifted the ordering block. Material inputs: None. If an input changes: Not applicable. A rejection returns its reason, which goes to a person.', '[]'),
  ('customer_center_setup', 'S17', 'Customer Center setup', 'account', '{customer_center_team,customer_success}', '{"fact": "customer_center_activated"}', 'Enablement and go-live', 18,
   'Starts when: The information setup needs, such as the users, is validated. Done when: Customer Success has activated the Customer Center accounts and run the training session. Material inputs: The user list. If an input changes: The team is sent the change.', '[]'),
  ('technology_services_setup', 'S18', 'Technology services setup', 'account', '{technology_team}', '{"fact": "tech_setup_done"}', 'Enablement and go-live', 19,
   'Starts when: The customer has bought the service and the information its setup needs is validated. Done when: The team has set the customer up and contacted the practice about next steps. Material inputs: The setup information sent. If an input changes: The team is sent the change.', '[]'),
  ('test_order', 'S19', 'Test order', 'account', '{onboarding_specialist}', '{"fact": "test_order_done"}', 'Enablement and go-live', 20,
   'Starts when: The account is unblocked (S16) and Customer Center is set up (S17). Done when: The specialist has placed a $0.01 test order, cancelled it, and told the account manager the customer is ready. Material inputs: None. If an input changes: Not applicable.', '[]'),
  ('first_order', 'S20', 'First order', 'account', '{customer}', '{"fact": "first_order_placed"}', 'Enablement and go-live', 21,
   'Starts when: The test order is done (S19). Done when: The practice places its first order. Material inputs: None. If an input changes: Not applicable.', '[]')
) AS s(step_key, code, name, scope, who, done_when, group_label, position, description, documents)
ON CONFLICT (workflow_version_uid, step_key) DO UPDATE SET
  code = EXCLUDED.code,
  name = EXCLUDED.name,
  scope = EXCLUDED.scope,
  who = EXCLUDED.who,
  done_when = EXCLUDED.done_when,
  group_label = EXCLUDED.group_label,
  position = EXCLUDED.position,
  description = EXCLUDED.description,
  documents = EXCLUDED.documents,
  updated_by = EXCLUDED.updated_by;
