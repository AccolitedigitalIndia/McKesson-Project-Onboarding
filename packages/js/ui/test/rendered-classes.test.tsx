// Author: Mehzabeen Malik
//
// Renders every component in each of its states and checks that every class
// in the output is a real Tailwind utility once the design tokens are loaded,
// like classes.test.ts does for the Button and Link class helpers.

import { dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "@tailwindcss/node";
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  Alert,
  ButtonAnchor,
  CodeInput,
  Divider,
  Heading,
  Intro,
  LegalEmbed,
  LegalPage,
  LegalSection,
  LegalText,
  Modal,
  PasswordField,
  ProgressRing,
  RadioCard,
  RadioCardGroup,
  RequirementList,
  StatusPage,
  StatusMessage,
  StepLabel,
  TextAnchor,
  TextButton,
  TextField,
  UnauthFooter,
  UnauthLayout,
  WorkspaceLoading,
} from "../src";

const here = dirname(fileURLToPath(import.meta.url));

// Marker classes that other utilities refer to and that emit no CSS themselves.
const MARKERS = new Set(["peer", "group", "group/field"]);

function Gallery() {
  return (
    <UnauthLayout
      logo={{ src: "/logo.svg", alt: "McKesson" }}
      photoSrc="/photo.jpg"
      glowSrc="/glow.svg"
      eyebrow="McKESSON ONBOARD"
      cardFooter={
        <LegalText>
          Agree to the{" "}
          <TextAnchor variant="inline" href="https://example.com/terms">
            Terms
          </TextAnchor>
        </LegalText>
      }
      footer={
        <>
          <UnauthFooter
            copyright="©2026"
            links={[{ href: "https://example.com", label: "Contact" }]}
          />
          <UnauthFooter copyright="©2026" links={[{ href: undefined, label: "Not configured" }]} />
        </>
      }
    >
      <StepLabel>Step 1 of 3</StepLabel>
      <Heading>Title</Heading>
      <Intro>Intro</Intro>
      <TextField id="a" label="Email" />
      <TextField id="b" label="Email" errorText="Wrong" errorPlacement="overlay" />
      <TextField id="c" label="Email" invalid />
      <TextField id="e" label="First name" helperText="Please provide your first name" />
      <TextField id="f" label="First name" status="valid" defaultValue="Paul" />
      <TextField id="g" label="First name" status="success" defaultValue="Paul" />
      <TextField id="h" label="First name" disabled helperText="Locked" />
      <PasswordField id="d" label="Password" showLabel="Show" hideLabel="Hide" />
      <CodeInput value="12" onChange={() => {}} label="Code" digitLabel={(n) => `Digit ${n}`} />
      <CodeInput
        value=""
        onChange={() => {}}
        label="Code"
        digitLabel={(n) => `Digit ${n}`}
        invalid
      />
      <Alert title="That code isn't right">Try again.</Alert>
      <Alert>Too many attempts.</Alert>
      <Alert type="info" title="Info">
        Text
      </Alert>
      <Alert type="warning" title="Warning">
        Text
      </Alert>
      <Alert type="success">Text</Alert>
      <CodeInput value="1" onChange={() => {}} label="Code" digitLabel={(n) => `D ${n}`} disabled />
      <RadioCardGroup name="m" legend="Method" value="a" onChange={() => {}}>
        <RadioCard value="a" title="Passkey" tag="Recommended" description="Use your face." />
        <RadioCard value="b" title="Password" description="Create one." />
        <RadioCard value="c" title="Other" disabled />
      </RadioCardGroup>
      <RadioCardGroup
        name="n"
        legend="Method"
        hideLegend
        value={null}
        onChange={() => {}}
        errorText="Choose one"
      >
        <RadioCard value="a" title="Passkey" />
      </RadioCardGroup>
      <StatusMessage>Sent.</StatusMessage>
      <Divider />
      <TextButton chevron="right">Resend</TextButton>
      <TextButton aria-disabled="true">Resend</TextButton>
      <ButtonAnchor href={undefined} unavailableHint="Not yet" fullWidth>
        Support
      </ButtonAnchor>
      <ProgressRing size={48} />
      <WorkspaceLoading title="Setting up" body="Reading your access" />
      <Modal open onClose={() => {}} title="Session" description="Why">
        Body
      </Modal>
      <Modal open onClose={() => {}} title="Form" align="start">
        Body
      </Modal>
      <RequirementList
        title="Password must include"
        metLabel="met"
        notMetLabel="not met"
        items={[
          { id: "a", label: "At least 10 characters", met: true },
          { id: "b", label: "One number", met: false },
        ]}
      />
      <StatusPage
        logo={{ src: "/logo.svg", alt: "McKesson" }}
        account={{ initials: "DT", name: "Dr. Patel", detail: "Patel Ophthalmology" }}
        notifications={{ label: "Notifications" }}
        accountMenu={[{ label: "Sign out", onSelect: () => {} }]}
        title="No access"
        description="Why"
      >
        <TextButton>Sign out</TextButton>
      </StatusPage>
      <LegalPage
        logo={{ src: "/logo.svg", alt: "McKesson" }}
        back={<TextAnchor href="/">Back</TextAnchor>}
        title="Terms of Use"
        lastUpdated={{ label: "Last updated:", date: "May 12, 2023" }}
        footer={<UnauthFooter copyright="©2026" links={[]} />}
      >
        <LegalEmbed src="https://forms.example.com" title="Form" />
        <LegalSection heading="1. Introduction">
          <p>
            Text with <a href="/x">a link</a> and <strong>bold</strong>.
          </p>
          <ul>
            <li>Item</li>
          </ul>
        </LegalSection>
      </LegalPage>
    </UnauthLayout>
  );
}

describe("rendered component classes", () => {
  it("all compile to CSS against the design tokens", async () => {
    const { container } = render(<Gallery />);
    const classes = new Set<string>();
    container.querySelectorAll("[class]").forEach((el) => {
      for (const c of (el.getAttribute("class") ?? "").split(/\s+/)) {
        if (c && !MARKERS.has(c)) classes.add(c);
      }
    });
    expect(classes.size).toBeGreaterThan(50);

    const compiler = await compile(`@import "tailwindcss";\n@import "../styles.css";`, {
      base: here,
      onDependency: () => {},
    });
    // One build for every class, then a text check: a class is known when Tailwind emits a rule for it.
    // The selector is the class with every character except letters, digits, "-" and "_" escaped.
    const escapeClass = (c: string) => c.replace(/[^A-Za-z0-9_-]/g, (ch) => `\\${ch}`);
    const escapeRegExp = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const css = compiler.build([...classes]);
    // The selector must not just be the start of a longer one (".p-1" inside ".p-10" or ".p-1\.5"): the character
    // after it must not continue a class name (a letter, digit, "-", "_" or an escaping "\").
    const emitted = (c: string) =>
      new RegExp(`\\.${escapeRegExp(escapeClass(c))}(?![A-Za-z0-9_\\\\-])`).test(css);
    const unknown = [...classes].filter((c) => !emitted(c));
    expect(unknown).toEqual([]);
  });
});
