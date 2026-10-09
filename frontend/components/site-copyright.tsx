export function SiteCopyright({ className }: { className?: string }) {
  const year = new Date().getFullYear();
  return (
    <p className={className} suppressHydrationWarning>
      © {year} Aegis Forge
    </p>
  );
}
