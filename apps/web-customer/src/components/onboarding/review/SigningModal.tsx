import ReactDOM from "react-dom";
import { useState } from "react";

interface Contract {
  id: string;
  title: string;
  canSign: boolean;
  blockReason?: string;
}

interface SigningModalProps {
  contract: Contract;
  signerName: string;
  signerTitle?: string;
  today: string;
  onSign: (id: string) => void;
  onClose: () => void;
}

export function SigningModal({
  contract,
  signerName,
  signerTitle,
  today,
  onSign,
  onClose,
}: SigningModalProps) {
  const [showSign, setShowSign] = useState(false);

  const modal = (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="relative w-full max-w-lg rounded-2xl bg-white shadow-2xl">
        <button
          type="button"
          onClick={onClose}
          className="absolute right-4 top-4 text-gray-400 hover:text-gray-600"
          aria-label="Close"
        >
          ×
        </button>

        <div className="border-b border-gray-100 px-6 pb-4 pt-6">
          <p className="text-xs font-semibold uppercase tracking-widest text-gray-400">
            Document Review
          </p>
          <h2 className="mt-1 text-lg font-bold text-gray-900">{contract.title}</h2>
        </div>

        <div className="px-6 py-4">
          <div className="h-64 overflow-y-auto rounded-lg border border-gray-200 bg-gray-50">
            <DocumentBody title={contract.title} signerName={signerName} today={today} />
          </div>
        </div>

        <div className="border-t border-gray-100 px-6 py-4">
          <div className="mb-4 flex items-center gap-4 text-sm">
            <div>
              <p className="text-xs text-gray-400">Signer</p>
              <p className="font-semibold text-gray-900">{signerName}</p>
            </div>
            {signerTitle && (
              <div>
                <p className="text-xs text-gray-400">Title</p>
                <p className="font-semibold text-gray-900">{signerTitle}</p>
              </div>
            )}
            <div>
              <p className="text-xs text-gray-400">Date</p>
              <p className="font-semibold text-gray-900">{today}</p>
            </div>
          </div>

          <div className="flex justify-end gap-3">
            {!showSign ? (
              <button
                type="button"
                onClick={() => setShowSign(true)}
                className="rounded-full bg-[#1B3A5C] px-5 py-2 text-sm font-semibold text-white transition-colors hover:bg-[#152e4a]"
              >
                Next Required Field
              </button>
            ) : (
              <button
                type="button"
                onClick={() => onSign(contract.id)}
                className="bg-cta hover:bg-cta-hover rounded-full px-5 py-2 text-sm font-semibold text-white transition-colors"
              >
                Sign
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );

  return ReactDOM.createPortal(modal, document.body);
}

function DocumentBody({
  title,
  signerName,
  today,
}: {
  title: string;
  signerName: string;
  today: string;
}) {
  const body = getDocumentBody(title);
  return (
    <div className="px-6 py-5 font-serif text-xs leading-relaxed text-gray-700">
      {/* Document header */}
      <div className="mb-4 border-b border-gray-200 pb-3 text-center">
        <p className="font-sans text-[10px] font-semibold uppercase tracking-widest text-gray-400">
          McKesson Corporation
        </p>
        <h3 className="mt-1 font-sans text-sm font-bold text-gray-900">{title}</h3>
        <p className="mt-0.5 font-sans text-[10px] text-gray-400">Effective Date: {today}</p>
      </div>

      {/* Body paragraphs */}
      {body.map((para, i) => (
        <p key={i} className="mb-3">
          {para}
        </p>
      ))}

      {/* Signature block */}
      <div className="mt-5 border-t border-gray-200 pt-4">
        <div className="flex gap-8 font-sans text-[10px] text-gray-500">
          <div>
            <p className="mb-4">Authorized Signature</p>
            <div className="w-36 border-b border-gray-400" />
            <p className="mt-1">{signerName}</p>
          </div>
          <div>
            <p className="mb-4">Date</p>
            <div className="w-28 border-b border-gray-400" />
            <p className="mt-1">{today}</p>
          </div>
        </div>
      </div>
    </div>
  );
}

function getDocumentBody(title: string): string[] {
  const t = title.toLowerCase();

  if (t.includes("ach") || t.includes("authorization")) {
    return [
      'This ACH Authorization Agreement (the "Agreement") is entered into between the undersigned customer ("Customer") and McKesson Corporation ("McKesson"), a Delaware corporation, with its principal place of business at One Post Street, San Francisco, CA 94104.',
      'Customer hereby authorizes McKesson to initiate debit entries to the checking or savings account indicated in the Customer\'s onboarding profile (the "Account") at the financial institution named therein, and to credit the same Account as necessary to correct erroneous debits.',
      "This authorization is to remain in full force and effect until McKesson has received written notification from Customer of its termination in such time and manner as to afford McKesson and the financial institution a reasonable opportunity to act on it. Customer may revoke this authorization at any time by providing written notice no less than three (3) business days prior to the scheduled debit date.",
      "McKesson agrees to initiate debits only in accordance with the terms of the applicable sales agreement and applicable NACHA Operating Rules. In the event any debit is returned for insufficient or uncollected funds, Customer shall be liable for any and all bank fees and charges associated with such return.",
      "Customer represents and warrants that it has full authority to enter into this Agreement and that the Account information provided is accurate and complete. Customer further agrees to notify McKesson of any changes to Account information at least five (5) business days before the next scheduled transaction.",
    ];
  }

  if (t.includes("credit") || t.includes("terms")) {
    return [
      'This Credit Terms Agreement (the "Agreement") governs the extension of trade credit by McKesson Corporation ("McKesson") to the undersigned customer ("Customer") for the purchase of pharmaceutical products and related services.',
      "Subject to McKesson's credit approval process and continuing review, McKesson agrees to extend a revolving line of credit to Customer in the amount determined by McKesson's Credit Department (the \"Credit Limit\"). McKesson reserves the right to modify the Credit Limit at any time upon written notice to Customer.",
      "Payment terms are net thirty (30) days from the invoice date unless otherwise agreed in writing. Invoices not paid within terms are subject to a finance charge of 1.5% per month (18% per annum) on the outstanding balance, or the maximum rate permitted by applicable law, whichever is less.",
      "Customer grants McKesson a purchase money security interest in all inventory purchased from McKesson and the proceeds thereof, to secure payment of all amounts owed. Customer authorizes McKesson to file UCC financing statements as McKesson deems necessary to perfect this security interest.",
      "This Agreement shall be governed by and construed in accordance with the laws of the State of Texas, without regard to its conflict of laws provisions. Any dispute arising under this Agreement shall be submitted to binding arbitration in accordance with the rules of the American Arbitration Association.",
    ];
  }

  if (t.includes("hipaa") || t.includes("baa") || t.includes("business associate")) {
    return [
      'This Business Associate Agreement ("BAA") is entered into pursuant to the Health Insurance Portability and Accountability Act of 1996 ("HIPAA"), the Health Information Technology for Economic and Clinical Health Act ("HITECH"), and their implementing regulations (collectively, the "HIPAA Rules").',
      'McKesson Corporation ("Business Associate") agrees to not use or disclose Protected Health Information ("PHI") other than as permitted or required by this BAA or as required by law. Business Associate shall implement appropriate safeguards to prevent use or disclosure of PHI other than as provided herein.',
      "Business Associate agrees to use appropriate administrative, physical, and technical safeguards, and comply with Subpart C of 45 CFR Part 164 with respect to electronic PHI, to prevent use or disclosure of PHI other than as provided for by this BAA.",
      "Business Associate agrees to report to Covered Entity any use or disclosure of PHI not provided for by this BAA of which it becomes aware, including breaches of unsecured PHI as required by 45 CFR 164.410, and any Security Incident of which it becomes aware.",
      "Upon termination of this BAA, Business Associate shall return or destroy all PHI received from, or created or received by Business Associate on behalf of, Covered Entity that Business Associate still maintains in any form and shall retain no copies of such PHI.",
    ];
  }

  return [
    `This ${title} (the "Agreement") is entered into as of the date set forth below between McKesson Corporation ("McKesson"), a Delaware corporation, and the undersigned customer ("Customer").`,
    "Lorem ipsum dolor sit amet, consectetur adipiscing elit. Sed do eiusmod tempor incididunt ut labore et dolore magna aliqua. Ut enim ad minim veniam, quis nostrud exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat.",
    "Duis aute irure dolor in reprehenderit in voluptate velit esse cillum dolore eu fugiat nulla pariatur. Excepteur sint occaecat cupidatat non proident, sunt in culpa qui officia deserunt mollit anim id est laborum. Sed ut perspiciatis unde omnis iste natus error sit voluptatem accusantium doloremque laudantium.",
    "Nemo enim ipsam voluptatem quia voluptas sit aspernatur aut odit aut fugit, sed quia consequuntur magni dolores eos qui ratione voluptatem sequi nesciunt. Neque porro quisquam est qui dolorem ipsum quia dolor sit amet consectetur adipisci velit.",
    "At vero eos et accusamus et iusto odio dignissimos ducimus qui blanditiis praesentium voluptatum deleniti atque corrupti quos dolores et quas molestias excepturi sint occaecati cupiditate non provident.",
  ];
}
