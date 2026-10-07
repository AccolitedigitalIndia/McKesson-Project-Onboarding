export function SectionHeading({ title, subtitle }: { title: string; subtitle?: string }) {
  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex flex-col gap-[10px]">
        <h2 className="text-slate text-4xl font-medium leading-[44px]">{title}</h2>
        <div className="bg-cta h-1.5 w-6" />
      </div>
      {subtitle && <p className="text-text-hint text-lg">{subtitle}</p>}
    </div>
  );
}
