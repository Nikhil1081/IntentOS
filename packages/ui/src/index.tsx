import { clsx, type ClassValue } from "clsx";
import { Check, X } from "lucide-react";
import { Checkbox as RCheckbox, Dialog as RDialog, Switch as RSwitch, Tooltip as RTooltip } from "radix-ui";
import { useId, type ComponentProps, type ReactNode } from "react";
import { twMerge } from "tailwind-merge";

export const cn = (...c: ClassValue[]) => twMerge(clsx(c));

const VARIANTS = {
  /** Amber: the one thing that is waiting for the user. */
  primary: "bg-amber text-ink font-bold hover:bg-amber-bright",
  default: "bg-raised text-text hover:bg-line",
  quiet: "text-muted hover:text-text hover:bg-raised",
  danger: "bg-transparent text-red ring-1 ring-inset ring-red/50 hover:bg-red/15",
};
export function Button({ variant = "default", size = "md", className, type = "button", ...p }: ComponentProps<"button"> & { variant?: keyof typeof VARIANTS; size?: "sm" | "md" | "icon" }) {
  return <button type={type} {...p} className={cn(
    "inline-flex shrink-0 items-center justify-center gap-2 rounded-md whitespace-nowrap transition-colors disabled:pointer-events-none disabled:opacity-45 [&_svg]:size-4 [&_svg]:shrink-0",
    size === "sm" ? "h-8 px-2.5 text-sm" : size === "icon" ? "size-9" : "h-10 px-4", VARIANTS[variant], className)} />;
}

const FIELD = "w-full rounded-md bg-well px-3 text-text ring-1 ring-inset ring-line placeholder:text-faint hover:ring-faint focus:ring-2 focus:ring-amber focus:outline-none";
export const Input = ({ className, ...p }: ComponentProps<"input">) => <input {...p} className={cn(FIELD, "h-10", className)} />;
export const Textarea = ({ className, ...p }: ComponentProps<"textarea">) => <textarea {...p} className={cn(FIELD, "min-h-20 py-2 leading-snug", className)} />;
export const Select = ({ className, ...p }: ComponentProps<"select">) => <select {...p} className={cn(FIELD, "h-10 pr-8", className)} />;

export function Field({ label, hint, children, className }: { label: string; hint?: ReactNode; children: (id: string) => ReactNode; className?: string }) {
  const id = useId();
  return (
    <div className={cn("space-y-1.5", className)}>
      <label htmlFor={id} className="block text-sm font-bold">{label}</label>
      {children(id)}
      {hint && <p className="text-sm text-muted">{hint}</p>}
    </div>
  );
}

export function Switch({ label, hint, checked, onChange, disabled }: { label: string; hint?: ReactNode; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  const id = useId();
  return (
    <div className="flex items-start justify-between gap-6 py-3">
      <div>
        <label htmlFor={id} className="font-bold">{label}</label>
        {hint && <p className="max-w-prose text-sm text-muted">{hint}</p>}
      </div>
      <RSwitch.Root id={id} checked={checked} onCheckedChange={onChange} disabled={disabled}
        className="mt-1 h-6 w-11 shrink-0 rounded-full bg-line transition-colors data-[state=checked]:bg-teal disabled:opacity-50">
        <RSwitch.Thumb className="block size-5 translate-x-0.5 rounded-full bg-text transition-transform data-[state=checked]:translate-x-[22px] data-[state=checked]:bg-ink" />
      </RSwitch.Root>
    </div>
  );
}

export function Checkbox({ checked, onChange, children }: { checked: boolean; onChange: (v: boolean) => void; children: ReactNode }) {
  const id = useId();
  return (
    <div className="flex items-start gap-3">
      <RCheckbox.Root id={id} checked={checked} onCheckedChange={(v) => onChange(v === true)}
        className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded bg-well ring-1 ring-inset ring-faint data-[state=checked]:bg-amber data-[state=checked]:text-ink data-[state=checked]:ring-amber">
        <RCheckbox.Indicator><Check className="size-4" strokeWidth={3} /></RCheckbox.Indicator>
      </RCheckbox.Root>
      <label htmlFor={id}>{children}</label>
    </div>
  );
}

export function Dialog({ open, onClose, title, description, children, wide }: { open: boolean; onClose: () => void; title: string; description?: string; children: ReactNode; wide?: boolean }) {
  return (
    <RDialog.Root open={open} onOpenChange={(v) => !v && onClose()}>
      <RDialog.Portal>
        <RDialog.Overlay className="fixed inset-0 z-40 bg-black/60" />
        <RDialog.Content {...(description ? {} : { "aria-describedby": undefined })}
          className={cn("fixed top-1/2 left-1/2 z-50 max-h-[88vh] w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-lg bg-panel p-6 shadow-2xl ring-1 ring-line", wide ? "max-w-3xl" : "max-w-lg")}>
          <div className="mb-4 flex items-start justify-between gap-4">
            <div>
              <RDialog.Title className="font-display text-xl">{title}</RDialog.Title>
              {description && <RDialog.Description className="mt-1 text-muted">{description}</RDialog.Description>}
            </div>
            <RDialog.Close asChild><Button variant="quiet" size="icon" aria-label="Close"><X /></Button></RDialog.Close>
          </div>
          {children}
        </RDialog.Content>
      </RDialog.Portal>
    </RDialog.Root>
  );
}

export function Tip({ text, children }: { text: string; children: ReactNode }) {
  return (
    <RTooltip.Provider delayDuration={300}>
      <RTooltip.Root>
        <RTooltip.Trigger asChild>{children}</RTooltip.Trigger>
        <RTooltip.Portal><RTooltip.Content sideOffset={6} className="z-50 max-w-xs rounded bg-text px-2 py-1 text-sm text-ink">{text}</RTooltip.Content></RTooltip.Portal>
      </RTooltip.Root>
    </RTooltip.Provider>
  );
}

/** An empty screen says what would be here and offers the way to get it. */
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="border-t border-line py-10"><p className="font-display text-lg">{title}</p><div className="mt-1 max-w-prose text-muted">{children}</div></div>;
}

export function Section({ title, hint, action, children, className }: { title: string; hint?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn("border-t border-line pt-5 pb-8", className)}>
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="font-display text-lg">{title}</h2>{hint && <p className="max-w-prose text-sm text-muted">{hint}</p>}</div>
        {action}
      </div>
      {children}
    </section>
  );
}

export function Notice({ tone = "amber", children, action }: { tone?: "amber" | "red" | "teal"; children: ReactNode; action?: ReactNode }) {
  const c = { amber: "border-amber bg-amber/10", red: "border-red bg-red/10", teal: "border-teal bg-teal/10" }[tone];
  return <div role={tone === "red" ? "alert" : "status"} className={cn("flex flex-wrap items-center justify-between gap-3 rounded-r border-l-2 px-4 py-3", c)}><div className="min-w-0 max-w-prose break-words">{children}</div>{action}</div>;
}
