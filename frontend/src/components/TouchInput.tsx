import { useId, useLayoutEffect, useRef, useState } from "react";
import type { ChangeEvent, FocusEvent, InputHTMLAttributes, KeyboardEvent, MouseEvent, PointerEvent, ReactNode } from "react";
import { createPortal } from "react-dom";
import { Delete, Keyboard, X } from "lucide-react";

type Layout = "letters" | "numbers" | "symbols";

const LAYOUTS: Record<Layout, string[]> = {
  letters: ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"],
  numbers: ["123", "456", "789", "-0."],
  symbols: ["~!@#$%^&*()", "`_-+=[]{}\\", "|;:'\",.<>/?"],
};

// Keep action buttons in place until their click is handled, even on a touch screen.
export function keepTouchInputFocus(event: PointerEvent<HTMLButtonElement>) {
  if (document.documentElement.style.getPropertyValue("--touch-keyboard-height")) event.preventDefault();
}

function TouchKeyboard({ id, label, numeric, multiline, onKey, onClose }: {
  id: string;
  label: string;
  numeric: boolean;
  multiline: boolean;
  onKey: (key: string) => void;
  onClose: () => void;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const [layout, setLayout] = useState<Layout>(numeric ? "numbers" : "letters");
  const [shift, setShift] = useState(false);

  useLayoutEffect(() => {
    const element = panel.current;
    if (!element) return;
    const root = document.documentElement;
    const resize = () => {
      root.style.setProperty("--touch-keyboard-height", `${element.offsetHeight}px`);
      const active = document.activeElement;
      if (active instanceof HTMLElement && active.getBoundingClientRect().bottom > element.getBoundingClientRect().top) {
        active.scrollIntoView({ block: "nearest" });
      }
    };
    const observer = new ResizeObserver(resize);
    resize();
    observer.observe(element);
    return () => {
      observer.disconnect();
      root.style.removeProperty("--touch-keyboard-height");
    };
  }, []);

  const key = (name: string, action: () => void, content: ReactNode = name, pressed?: boolean) => (
    <button type="button" key={name} aria-label={name} aria-pressed={pressed}
      className={`btn h-10 min-w-0 px-1.5 flex-1 ${pressed ? "bg-brand-50 border-brand-500" : ""}`}
      onClick={action}>
      {content}
    </button>
  );

  return createPortal(
    <div ref={panel} id={id} role="group" aria-label={label}
      className="touch-keyboard no-print fixed inset-x-0 bottom-0 z-[60] max-h-[48dvh] overflow-y-auto border-t border-slate-300 bg-slate-100 p-2 shadow-2xl"
      onPointerDown={(event) => event.preventDefault()}>
      <div className={`mx-auto space-y-1.5 ${layout === "numbers" ? "max-w-xs" : "max-w-3xl"}`}>
        {LAYOUTS[layout].map((row) => (
          <div key={row} className="flex gap-1.5">
            {[...row].map((character) => {
              const value = layout === "letters" && shift ? character.toUpperCase() : character;
              return key(value, () => onKey(value));
            })}
          </div>
        ))}
        <div className="flex gap-1.5">
          {layout === "letters" && key("Shift", () => setShift(!shift), "Shift", shift)}
          {layout !== "letters" && key("Letters", () => setLayout("letters"), "ABC")}
          {numeric && layout !== "numbers" && key("Numbers", () => setLayout("numbers"), "123")}
          {layout !== "symbols" && key("Symbols", () => setLayout("symbols"), "?#+")}
          {layout !== "numbers" && key("Space", () => onKey(" "))}
          {multiline && key("New line", () => onKey("\n"))}
          {key("Backspace", () => onKey("Backspace"), <Delete size={18} />)}
          {key("Hide keyboard", onClose, <X size={18} />)}
        </div>
      </div>
    </div>,
    document.body,
  );
}

type Editable = HTMLInputElement | HTMLTextAreaElement;
type TouchInputProps = Omit<InputHTMLAttributes<Editable>, "onChange" | "onClick" | "onFocus" | "onKeyDown" | "value"> & {
  value: string;
  onValueChange: (value: string) => void;
  keyboardLabel: string;
  manualKeypad?: boolean;
  numeric?: boolean;
  multiline?: boolean;
  containerClassName?: string;
  onKeyDown?: (event: KeyboardEvent<Editable>) => void;
  onFocus?: (event: FocusEvent<Editable>) => void;
  onClick?: (event: MouseEvent<Editable>) => void;
};

export default function TouchInput({
  value, onValueChange, keyboardLabel, manualKeypad = false, numeric = manualKeypad, multiline = false,
  containerClassName = "flex-1", disabled, maxLength,
  onKeyDown, onFocus, onClick, ...inputProps
}: TouchInputProps) {
  const input = useRef<Editable | null>(null);
  const uniqueId = useId();
  const [open, setOpen] = useState(false);
  const keyboardId = `${inputProps.id ?? uniqueId}-keyboard`;
  const visible = open && !disabled;

  const press = (key: string) => {
    const field = input.current;
    if (!field) return;
    const start = field.selectionStart ?? value.length;
    const end = field.selectionEnd ?? start;
    const deleting = key === "Backspace";
    const previous = deleting && start === end ? [...value.slice(0, start)].pop()?.length ?? 0 : 0;
    const from = start - previous;
    const inserted = deleting ? "" : key;
    const next = value.slice(0, from) + inserted + value.slice(end);
    if (maxLength != null && next.length > maxLength) return;
    onValueChange(next);
    requestAnimationFrame(() => {
      if (input.current === field && document.activeElement === field) {
        field.setSelectionRange(from + inserted.length, from + inserted.length);
      }
    });
  };

  const fieldProps = {
    ...inputProps, value, disabled, maxLength,
    inputMode: inputProps.inputMode ?? "none" as const,
    onChange: (event: ChangeEvent<Editable>) => onValueChange(event.currentTarget.value),
    onFocus: (event: FocusEvent<Editable>) => {
      if (!manualKeypad) setOpen(true);
      onFocus?.(event);
    },
    onClick: (event: MouseEvent<Editable>) => {
      if (!manualKeypad) setOpen(true);
      onClick?.(event);
    },
    onKeyDown: (event: KeyboardEvent<Editable>) => {
      if (event.key === "Escape" && visible) {
        setOpen(false);
        event.preventDefault();
        return;
      }
      onKeyDown?.(event);
    },
  };
  const attach = (element: Editable | null) => { input.current = element; };
  return (
    <div className={`flex min-w-0 items-center gap-2 ${containerClassName}`}
      onBlur={(event) => {
        const target = event.relatedTarget;
        if (target && (event.currentTarget.contains(target) || document.getElementById(keyboardId)?.contains(target))) return;
        setOpen(false);
      }}>
      {multiline ? <textarea {...fieldProps} ref={attach} /> : <input {...fieldProps} ref={attach} />}
      {manualKeypad && <button type="button" disabled={disabled}
        className={`btn h-14 shrink-0 ${visible ? "bg-brand-50 border-brand-500" : ""}`}
        aria-pressed={visible} aria-controls={visible ? keyboardId : undefined}
        onPointerDown={(event) => event.preventDefault()}
        onClick={() => { input.current?.focus(); setOpen(!visible); }}>
        <Keyboard size={19} aria-hidden="true" /> Keypad
      </button>}
      {visible && <TouchKeyboard id={keyboardId} label={keyboardLabel} numeric={numeric} multiline={multiline}
        onKey={press} onClose={() => { input.current?.focus(); setOpen(false); }} />}
    </div>
  );
}
