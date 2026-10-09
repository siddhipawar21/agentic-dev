import Link from "next/link";
import { SiteCopyright } from "@/components/site-copyright";

const SECTIONS: { title: string; body: string }[] = [
  {
    title: "1. Acceptance of terms",
    body: "By accessing Aegis Forge, creating an account, or using workspace features, you agree to these Terms. If you do not agree, do not use the service. This document is a draft for an academic software project and has not been reviewed by a lawyer.",
  },
  {
    title: "2. Description of Aegis Forge",
    body: "Aegis Forge is a multi-agent software engineering workspace. It can plan, write, test, review, evaluate, and preview generated applications. Capabilities depend on server configuration, including whether a language-model provider is connected.",
  },
  {
    title: "3. Account registration and authentication",
    body: "You may sign in with email and password or, when configured, Google OAuth. You are responsible for keeping your credentials confidential. Google authentication is provided by Google; Aegis Forge receives an identifier, email, and name to create a session. [Operator: confirm the Google Cloud project and OAuth consent screen details before public launch.]",
  },
  {
    title: "4. User responsibilities",
    body: "You must provide accurate account information, review generated output before relying on it, and use the workspace only for lawful purposes that you are authorized to pursue.",
  },
  {
    title: "5. Acceptable use",
    body: "You may not attempt to bypass authentication, access another user's projects, overload the service, use the platform to produce malware or unlawful content, or reverse-engineer systems except as permitted by applicable law.",
  },
  {
    title: "6. AI-generated code and content",
    body: "Plans, source files, tests, reviews, and assistant replies may be produced by software agents and third-party models. Output can be incomplete, incorrect, insecure, or biased. Demo or simulated model text is labeled when that mode is active; tests and file writes still execute on this machine.",
  },
  {
    title: "7. User responsibility for reviewing generated code",
    body: "You must inspect generated code, tests, and plans before using them outside this environment. Approving a plan, starting execution, or downloading artifacts is your decision.",
  },
  {
    title: "8. Limitations and risks of generated software",
    body: "Generated applications may fail tests, contain defects, or behave unexpectedly in preview. Live preview runs in an isolation mode reported by the server (Docker when available, otherwise a restricted local mode). Do not treat preview as a production deployment.",
  },
  {
    title: "9. Security and responsible execution",
    body: "The platform applies workspace path limits, a pytest-only subprocess allowlist, and session cookies. These controls reduce risk; they do not guarantee safety. Do not submit secrets you are unwilling to store on the host that runs Aegis Forge.",
  },
  {
    title: "10. User projects and submitted data",
    body: "Project names, requirements, generated files, workflow events, evaluation results, and memory records are stored so the agents can operate. [Operator: confirm hosting location, backup practice, and retention. No specific retention period is promised in this draft.]",
  },
  {
    title: "11. Third-party services, including Google authentication",
    body: "Optional services include Google identity, OpenAI or another configured model provider, GitHub, and Docker. Their terms apply to their processing. Aegis Forge does not control those providers.",
  },
  {
    title: "12. Service availability and changes",
    body: "The service may be interrupted, rate-limited, or changed without notice. No uptime, support, or feature-commitment is made in this draft.",
  },
  {
    title: "13. Suspension or termination of access",
    body: "Access may be suspended if these terms are violated, if authentication fails, or if the operator takes the system offline. Logging out clears the session cookie on this browser.",
  },
  {
    title: "14. Intellectual property and ownership",
    body: "Subject to applicable law and any third-party model licenses, you remain responsible for the rights in material you submit. Ownership of model-generated output is not guaranteed by this draft and may depend on the model provider and local law. [Operator: obtain legal advice before claiming ownership publicly.]",
  },
  {
    title: "15. Disclaimers and limitation of liability",
    body: "The service is provided as-is, without warranties of merchantability, fitness, or non-infringement, to the extent permitted by law. The operator is not liable for lost data, defective generated software, or damages arising from use, except where liability cannot be excluded. This is not a waiver of rights that local law does not allow you to waive.",
  },
  {
    title: "16. Changes to these terms",
    body: "These terms may be updated in the repository or on this page. Continued use after an update constitutes acceptance of the revised draft, except where local law requires additional notice.",
  },
  {
    title: "17. Contact information",
    body: "No company name, registered address, phone number, or contact email is published here because those details have not been supplied. [Operator: insert a verified contact method before commercial launch.]",
  },
];

export default function TermsPage() {
  return (
    <article className="mx-auto max-w-3xl space-y-6 text-foreground">
      <p className="rounded-md border border-border bg-card px-3 py-2 text-sm text-card-foreground">
        Draft for review. This is not legal advice and has not been certified for public commercial launch.
      </p>
      <h1 className="font-serif text-3xl tracking-tight">Terms & Conditions</h1>
      <p className="text-sm text-muted-foreground">Aegis Forge · last updated in this application revision.</p>
      {SECTIONS.map((section) => (
        <section key={section.title}>
          <h2 className="text-lg font-semibold">{section.title}</h2>
          <p className="mt-2 text-sm leading-7 text-muted-foreground">{section.body}</p>
        </section>
      ))}
      <p className="text-sm">
        <Link className="underline underline-offset-2" href="/privacy">
          Privacy Policy
        </Link>
        {" · "}
        <Link className="underline underline-offset-2" href="/">
          Back to bookshelf
        </Link>
      </p>
      <SiteCopyright className="text-xs text-muted-foreground" />
    </article>
  );
}
