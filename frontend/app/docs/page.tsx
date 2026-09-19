import Link from "next/link";
import { Card } from "@/components/ui/card";

const pages = [
  ["architecture", "Architecture"],
  ["agents", "Agents"],
  ["memory", "Memory"],
  ["evaluation", "Evaluation harness"],
  ["api", "API"],
  ["workflow", "Workflow"],
  ["configuration", "Configuration"],
  ["security", "Security"],
  ["deployment", "Deployment"],
];

export default function DocsIndex() {
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Documentation</h1>
      <div className="grid gap-3 md:grid-cols-3">
        {pages.map(([slug, title]) => (
          <Link key={slug} href={`/docs/${slug}`}>
            <Card className="hover:border-foreground/30">
              <h2 className="font-semibold">{title}</h2>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  );
}
