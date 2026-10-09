import Link from "next/link";
import { SiteCopyright } from "@/components/site-copyright";

export default function PrivacyPage() {
  return (
    <article className="mx-auto max-w-3xl space-y-6 text-foreground">
      <p className="rounded-md border border-border bg-card px-3 py-2 text-sm text-card-foreground">
        Draft privacy description. It reflects the implemented architecture. It does not invent retention periods,
        deletion SLAs, or certifications. Confirm highlighted items with the operator before launch.
      </p>
      <h1 className="font-serif text-3xl tracking-tight">Privacy Policy</h1>
      <p className="text-sm text-muted-foreground">Aegis Forge · draft</p>

      <section>
        <h2 className="text-lg font-semibold">What this application stores</h2>
        <p className="mt-2 text-sm leading-7 text-muted-foreground">
          Account records live in the local SQLite database: email, display name, password hash and salt for email
          accounts, and a provider label. Google sign-in stores the Google email and name on that account. Session
          state is an httpOnly cookie (`aegis_session`) signed on the API server. Access tokens from Google are used
          only to complete sign-in and are not stored in the browser.
        </p>
      </section>
      <section>
        <h2 className="text-lg font-semibold">Project and memory data</h2>
        <p className="mt-2 text-sm leading-7 text-muted-foreground">
          Software requests, generated files, workflow events, evaluation results, and semantic memory embeddings are
          stored so Planner, Coder, Tester, Reviewer, and the evaluation harness can operate. Files are written under
          the configured generated-projects directory. [Operator: confirm where this host resides and who can access
          the disk.]
        </p>
      </section>
      <section>
        <h2 className="text-lg font-semibold">Third parties</h2>
        <p className="mt-2 text-sm leading-7 text-muted-foreground">
          When Google OAuth is configured, Google processes the sign-in. When a model API key is configured, prompts
          and related context are sent to that provider. Optional GitHub and Docker integrations, if enabled, receive
          only what those features need. This draft does not claim that personal data is never stored.
        </p>
      </section>
      <section>
        <h2 className="text-lg font-semibold">Cookies</h2>
        <p className="mt-2 text-sm leading-7 text-muted-foreground">
          `aegis_session` authenticates API calls. Short-lived `aegis_oauth_state` and `aegis_oauth_next` cookies
          protect Google OAuth and remember the page you asked to open after sign-in. Theme preference is stored in
          the browser under `aegis-theme` by the theme switcher (not an authentication token).
        </p>
      </section>
      <section>
        <h2 className="text-lg font-semibold">Access and deletion</h2>
        <p className="mt-2 text-sm leading-7 text-muted-foreground">
          No automated deletion or data-export workflow is implemented in this revision. [Operator: document how a
          user can request deletion before commercial launch.] Logging out clears the session cookie in this browser.
        </p>
      </section>
      <section>
        <h2 className="text-lg font-semibold">Contact</h2>
        <p className="mt-2 text-sm leading-7 text-muted-foreground">
          No contact email, phone number, or legal entity is listed because none has been supplied. [Operator: insert
          a verified contact method.]
        </p>
      </section>
      <p className="text-sm">
        <Link className="underline underline-offset-2" href="/terms">
          Terms & Conditions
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
