"use client";
// Small shadcn-style primitives (Tailwind + Radix).
import * as Dialog from "@radix-ui/react-dialog";
import { cva, type VariantProps } from "class-variance-authority";
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export const cn = (...c: ClassValue[]) => twMerge(clsx(c));

const button = cva("inline-flex items-center justify-center rounded-md text-sm font-medium h-9 px-4 disabled:opacity-40 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2", {
  variants: { variant: { default: "bg-zinc-900 text-white hover:bg-zinc-700", outline: "border border-zinc-300 bg-white hover:bg-zinc-100", ghost: "hover:bg-zinc-100" } },
  defaultVariants: { variant: "default" },
});
export function Button({ className, variant, ...p }: React.ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof button>) {
  return <button type="button" className={cn(button({ variant }), className)} {...p} />;
}

export function Card({ title, aside, children, className }: { title?: React.ReactNode; aside?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={cn("rounded-xl border border-zinc-200 bg-white p-5", className)}>
      {title && <header className="mb-3 flex items-center justify-between gap-2"><h2 className="text-sm font-semibold">{title}</h2>{aside}</header>}
      {children}
    </section>
  );
}

const TONE: Record<string, string> = {
  accept: "bg-emerald-50 text-emerald-700 border-emerald-200", refer: "bg-amber-50 text-amber-800 border-amber-200",
  decline: "bg-red-50 text-red-700 border-red-200", neutral: "bg-zinc-100 text-zinc-700 border-zinc-200",
};
export function Badge({ tone = "neutral", children }: { tone?: string; children: React.ReactNode }) {
  return <span className={cn("inline-block whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium", TONE[tone] ?? TONE.neutral)}>{children}</span>;
}

export const field = "w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm";

export function Table({ head, children }: { head: string[]; children: React.ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm [&_td]:border-t [&_td]:border-zinc-100 [&_td]:px-3 [&_td]:py-2.5 [&_th]:px-3 [&_th]:py-2 [&_th]:text-xs [&_th]:font-medium [&_th]:text-zinc-500">
        <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export function Sheet({ trigger, title, children }: { trigger: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <Dialog.Root>
      <Dialog.Trigger asChild>{trigger}</Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 bg-black/30" />
        <Dialog.Content aria-describedby={undefined} className="fixed right-0 top-0 h-full w-full max-w-md overflow-y-auto bg-white p-6 shadow-xl">
          <div className="mb-4 flex items-center justify-between"><Dialog.Title className="font-semibold">{title}</Dialog.Title><Dialog.Close asChild><Button variant="ghost">Close</Button></Dialog.Close></div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
