import type { Metadata, Viewport } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";
import { AppFrame } from "@/components/app-frame";

const sans = Inter({
  subsets: ["latin"],
  variable: "--font-sans",
});
const mono = JetBrains_Mono({
  subsets: ["latin"],
  weight: ["400", "500"],
  variable: "--font-mono",
});

const site = process.env.NEXT_PUBLIC_SITE_URL || "http://127.0.0.1:43123";

export const metadata: Metadata = {
  metadataBase: new URL(site),
  applicationName: "Aegis Forge",
  title: {
    default: "Aegis Forge | Home",
    template: "%s | Aegis Forge",
  },
  description:
    "Aegis Forge is an AI software engineering command center: plan, approve, code, test, review, evaluate, and preview generated applications.",
  icons: {
    icon: [
      { url: "/icon.svg", type: "image/svg+xml" },
      { url: "/favicon.svg", type: "image/svg+xml" },
    ],
    apple: [{ url: "/apple-icon.svg", type: "image/svg+xml" }],
  },
  openGraph: {
    title: "Aegis Forge | Home",
    description:
      "Aegis Forge is an AI software engineering command center: plan, approve, code, test, review, evaluate, and preview generated applications.",
    siteName: "Aegis Forge",
    type: "website",
  },
};

export const viewport: Viewport = {
  themeColor: "#0b0c0e",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className={`${sans.variable} ${mono.variable} font-sans`}>
        <AppFrame>{children}</AppFrame>
      </body>
    </html>
  );
}
