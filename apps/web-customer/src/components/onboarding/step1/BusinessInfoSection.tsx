import type { CustomerProfile } from "@mckesson/api-types";
import { DetailRow, SectionCard, SectionCardHeader } from "../../common";

interface BusinessInfoSectionProps {
  customer: CustomerProfile;
}

function formatCurrency(value: number | null | undefined): string {
  if (value == null) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(value);
}

function formatAddress(addr: CustomerProfile["legalAddress"]): string {
  const parts = [addr.line1, addr.line2, `${addr.city}, ${addr.state} ${addr.zip}`].filter(Boolean);
  return parts.join(", ");
}

function formatContact(c: CustomerProfile["contacts"][number]): string {
  const name = `${c.firstName} ${c.lastName}`;
  const parts = [name, c.title, c.phone, c.email].filter(Boolean);
  return parts.join(" · ");
}

const CONTACT_ROLE_LABELS: Record<CustomerProfile["contacts"][number]["role"], string> = {
  primary: "Primary Contact",
  legal: "Legal Contact",
  secondary: "Secondary Contact",
};

export function BusinessInfoSection({ customer }: BusinessInfoSectionProps) {
  const { businessInfo, legalAddress, shipToAddresses, contacts } = customer;

  return (
    <SectionCard>
      <SectionCardHeader
        title="Business Information"
        action={{ label: "Edit", onClick: () => console.log("edit business info") }}
      />
      <div className="divide-border-light divide-y px-5">
        <DetailRow label="Legal Name" value={businessInfo.legalName} />
        {businessInfo.dba && <DetailRow label="DBA" value={businessInfo.dba} />}
        {businessInfo.specialty && <DetailRow label="Specialty" value={businessInfo.specialty} />}
        <DetailRow label="Tax ID (EIN)" value={businessInfo.taxId} />
        {businessInfo.npi && <DetailRow label="NPI" value={businessInfo.npi} status="success" />}
        {businessInfo.dea && (
          <DetailRow label="DEA Number" value={businessInfo.dea} status="success" />
        )}
        {businessInfo.gln && <DetailRow label="GLN" value={businessInfo.gln} status="success" />}
        {businessInfo.stateLicenseNumber && (
          <DetailRow label="State License No." value={businessInfo.stateLicenseNumber} />
        )}
        {businessInfo.estimatedAnnualPurchaseUsd != null && (
          <DetailRow
            label="Est. Annual Purchase"
            value={formatCurrency(businessInfo.estimatedAnnualPurchaseUsd)}
          />
        )}
        <DetailRow label="Legal Address" value={formatAddress(legalAddress)} status="success" />
        {shipToAddresses.map((addr, i) => (
          <DetailRow
            key={i}
            label={shipToAddresses.length > 1 ? `Ship-to Address ${i + 1}` : "Ship-to Address"}
            value={formatAddress(addr)}
          />
        ))}
        {contacts.map((c, i) => (
          <DetailRow key={i} label={CONTACT_ROLE_LABELS[c.role]} value={formatContact(c)} />
        ))}
      </div>
    </SectionCard>
  );
}
