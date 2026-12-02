import * as SliderPrimitive from "@radix-ui/react-slider";
import * as SwitchPrimitive from "@radix-ui/react-switch";
import type { ReactNode } from "react";

export function Segmented<T extends string>(props: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  label: string;
}) {
  return (
    <div className="seg" role="radiogroup" aria-label={props.label}>
      {props.options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={props.value === o.value}
          onClick={() => props.onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function SliderField(props: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  unit?: string;
  hint?: string;
  zeroLabel?: string;
  onChange: (value: number) => void;
}) {
  const shown = props.value === 0 && props.zeroLabel ? props.zeroLabel : `${props.value}${props.unit ?? ""}`;
  return (
    <div className="py-2">
      <div className="mb-1.5 flex items-baseline justify-between gap-3 text-sm">
        <span>{props.label}</span>
        <span className="tabular-nums text-muted">{shown}</span>
      </div>
      <SliderPrimitive.Root
        className="relative flex h-5 w-full touch-none items-center select-none"
        value={[props.value]}
        min={props.min}
        max={props.max}
        step={props.step}
        aria-label={props.label}
        onValueChange={([v]) => props.onChange(Math.round(v * 100) / 100)}
      >
        <SliderPrimitive.Track className="relative h-1 grow rounded-full bg-line">
          <SliderPrimitive.Range className="absolute h-full rounded-full bg-accent" />
        </SliderPrimitive.Track>
        <SliderPrimitive.Thumb className="block size-4 rounded-full bg-fg shadow ring-2 ring-bg" />
      </SliderPrimitive.Root>
      {props.hint && <p className="mt-1 text-xs text-muted">{props.hint}</p>}
    </div>
  );
}

export function SwitchField(props: {
  id: string;
  label: string;
  hint?: string;
  checked: boolean;
  onChange: (value: boolean) => void;
}) {
  return (
    <div className="flex items-start justify-between gap-4 py-2">
      <label htmlFor={props.id} className="text-sm">
        {props.label}
        {props.hint && <span className="mt-0.5 block text-xs text-muted">{props.hint}</span>}
      </label>
      <SwitchPrimitive.Root
        id={props.id}
        checked={props.checked}
        onCheckedChange={props.onChange}
        className="relative mt-0.5 h-5 w-9 shrink-0 cursor-pointer rounded-full bg-line transition-colors data-[state=checked]:bg-accent"
      >
        <SwitchPrimitive.Thumb className="block size-4 translate-x-0.5 rounded-full bg-fg transition-transform data-[state=checked]:translate-x-[18px]" />
      </SwitchPrimitive.Root>
    </div>
  );
}

export function Section(props: { title: string; children: ReactNode }) {
  return (
    <section className="border-b border-line py-5 last:border-b-0">
      <h3 className="mb-2 font-serif text-base font-semibold">{props.title}</h3>
      {props.children}
    </section>
  );
}
