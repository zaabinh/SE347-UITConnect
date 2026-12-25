'use client';

import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import { FiCheck, FiChevronDown } from 'react-icons/fi';

type DropdownOption<T extends string> = {
  value: T;
  label: string;
};

type DropdownProps<T extends string> = {
  label: string;
  options: DropdownOption<T>[];
  value: T;
  onChange: (value: T) => void;
};

export default function Dropdown<T extends string>({ label, options, value, onChange }: DropdownProps<T>) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const menuId = useId();

  useEffect(() => {
    if (open) menuRef.current?.querySelector<HTMLElement>('[aria-checked="true"]')?.focus();
  }, [open]);

  const close = () => {
    setOpen(false);
    triggerRef.current?.focus();
  };

  const handleMenuKeys = (event: KeyboardEvent) => {
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitemradio"]') ?? []);
    const current = items.indexOf(document.activeElement as HTMLElement);
    const targets: Record<string, number> = {
      ArrowDown: (current + 1) % items.length,
      ArrowUp: (current - 1 + items.length) % items.length,
      Home: 0,
      End: items.length - 1,
    };
    if (event.key in targets) {
      event.preventDefault();
      items[targets[event.key]].focus();
    } else if (event.key === 'Escape') {
      close();
    }
  };

  return (
    <div
      className="relative inline-block shrink-0"
      onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}
    >
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((prev) => !prev)}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown' && !open) {
            event.preventDefault();
            setOpen(true);
          }
        }}
        className="inline-flex h-14 items-center gap-2 rounded-[22px] bg-forum-surface px-4 py-2.5 text-sm font-medium shadow-card transition-colors hover:bg-uit-50"
      >
        <span className="sr-only text-ink-500 lg:not-sr-only">{label}</span>
        <span className="max-w-24 truncate text-ink-800 sm:max-w-none">{options.find((option) => option.value === value)?.label}</span>
        <FiChevronDown aria-hidden className={`h-4 w-4 text-ink-500 transition-transform duration-200 ${open ? 'rotate-180' : ''}`} />
      </button>
      {open ? (
        <div
          ref={menuRef}
          id={menuId}
          role="menu"
          tabIndex={-1}
          aria-label={label}
          onKeyDown={handleMenuKeys}
          className="absolute right-0 z-20 mt-2 min-w-full rounded-3xl bg-forum-surface p-1.5 shadow-float motion-safe:animate-rise"
        >
          {options.map((option) => {
            const selected = option.value === value;
            return (
              <button
                key={option.value}
                type="button"
                role="menuitemradio"
                aria-checked={selected}
                tabIndex={-1}
                onClick={() => {
                  onChange(option.value);
                  close();
                }}
                className={`flex w-full items-center justify-between gap-6 whitespace-nowrap rounded-2xl px-3 py-2.5 text-left text-sm font-medium outline-none transition-colors hover:bg-uit-100 focus-visible:ring-2 focus-visible:ring-uit-500 ${
                  selected ? 'bg-uit-100 text-uit-700' : 'text-ink-700'
                }`}
              >
                {option.label}
                <FiCheck aria-hidden className={`h-4 w-4 shrink-0 ${selected ? '' : 'invisible'}`} />
              </button>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
