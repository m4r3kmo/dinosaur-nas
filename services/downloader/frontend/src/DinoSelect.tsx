import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import "./dino-select.css";

export type DinoSelectOption = {
  value: string;
  label: string;
};

type MenuCoords = {
  top: number;
  left: number;
  minWidth: number;
  maxHeight: number;
  openUp: boolean;
};

export default function DinoSelect({
  value,
  options,
  onChange,
  disabled = false,
  id,
  className = "",
  ariaLabel,
  compact = false,
}: {
  value: string | number;
  options: readonly DinoSelectOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
  id?: string;
  className?: string;
  ariaLabel?: string;
  compact?: boolean;
}) {
  const stringValue = String(value);
  const selectedIndex = Math.max(
    0,
    options.findIndex(opt => opt.value === stringValue),
  );
  const selectedOption = options[selectedIndex] ?? options[0];

  const [open, setOpen] = useState(false);
  const [highlighted, setHighlighted] = useState(selectedIndex);
  const [coords, setCoords] = useState<MenuCoords | null>(null);

  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const optionRefs = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    if (disabled && open) {
      setOpen(false);
    }
  }, [disabled, open]);

  useEffect(() => {
    if (open) {
      setHighlighted(selectedIndex);
    }
  }, [open, selectedIndex]);

  function updatePosition() {
    const trigger = triggerRef.current;
    if (!trigger) return;

    const rect = trigger.getBoundingClientRect();
    const margin = 8;
    const gap = 5;
    const desiredHeight = Math.min(280, Math.max(120, options.length * 36 + 12));
    const spaceBelow = window.innerHeight - rect.bottom - margin - gap;
    const spaceAbove = rect.top - margin - gap;
    const openUp = spaceBelow < Math.min(desiredHeight, 180) && spaceAbove > spaceBelow;

    const maxHeight = Math.max(
      110,
      Math.min(280, openUp ? spaceAbove : spaceBelow),
    );
    const minWidth = Math.max(rect.width, 132);
    const maxLeft = Math.max(margin, window.innerWidth - minWidth - margin);
    const left = Math.min(Math.max(margin, rect.left), maxLeft);
    const top = openUp
      ? Math.max(margin, rect.top - gap)
      : rect.bottom + gap;

    setCoords({ top, left, minWidth, maxHeight, openUp });
  }

  useLayoutEffect(() => {
    if (!open) return;
    updatePosition();

    function handleResize() {
      updatePosition();
    }

    function handleScroll(event: Event) {
      if (
        menuRef.current &&
        event.target instanceof Node &&
        menuRef.current.contains(event.target)
      ) {
        return;
      }
      updatePosition();
    }

    window.addEventListener("resize", handleResize);
    window.addEventListener("scroll", handleScroll, true);

    return () => {
      window.removeEventListener("resize", handleResize);
      window.removeEventListener("scroll", handleScroll, true);
    };
  }, [open, options.length]);

  useEffect(() => {
    if (!open) return;

    const activeEl = optionRefs.current[highlighted];
    if (activeEl) {
      activeEl.scrollIntoView({ block: "nearest" });
    }
  }, [open, highlighted]);

  useEffect(() => {
    if (!open) return;

    function handlePointerDown(event: MouseEvent) {
      const target = event.target as Node | null;
      if (!target) return;
      if (triggerRef.current?.contains(target)) return;
      if (menuRef.current?.contains(target)) return;
      setOpen(false);
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
        triggerRef.current?.focus();
      } else if (event.key === "ArrowDown") {
        event.preventDefault();
        setHighlighted(prev =>
          options.length ? (prev + 1) % options.length : 0,
        );
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        setHighlighted(prev =>
          options.length ? (prev - 1 + options.length) % options.length : 0,
        );
      } else if (event.key === "Home") {
        event.preventDefault();
        setHighlighted(0);
      } else if (event.key === "End") {
        event.preventDefault();
        setHighlighted(Math.max(0, options.length - 1));
      } else if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        const chosen = options[highlighted];
        if (chosen) {
          onChange(chosen.value);
        }
        setOpen(false);
        triggerRef.current?.focus();
      } else if (event.key === "Tab") {
        setOpen(false);
      }
    }

    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);

    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open, highlighted, options, onChange]);

  return (
    <div
      className={
        "dino-select" +
        (open ? " is-open" : "") +
        (compact ? " is-compact" : "") +
        (disabled ? " is-disabled" : "") +
        (className ? ` ${className}` : "")
      }
    >
      <button
        ref={triggerRef}
        id={id}
        type="button"
        className="dino-select-trigger"
        disabled={disabled}
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={event => {
          event.stopPropagation();
          if (disabled) return;
          setOpen(prev => !prev);
        }}
        onKeyDown={event => {
          if (disabled) return;
          if (
            !open &&
            (event.key === "ArrowDown" ||
              event.key === "ArrowUp" ||
              event.key === "Enter" ||
              event.key === " ")
          ) {
            event.preventDefault();
            setOpen(true);
          }
        }}
      >
        <span className="dino-select-value">
          {selectedOption?.label ?? ""}
        </span>
        <svg
          className="dino-select-chevron"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="m6 9 6 6 6-6" />
        </svg>
      </button>

      {open && coords && createPortal(
        <div
          ref={menuRef}
          className={
            "dino-select-menu" +
            (coords.openUp ? " is-up" : "")
          }
          role="listbox"
          aria-label={ariaLabel}
          style={{
            top: `${coords.top}px`,
            left: `${coords.left}px`,
            minWidth: `${coords.minWidth}px`,
            maxHeight: `${coords.maxHeight}px`,
          }}
        >
          {options.map((opt, index) => {
            const isSelected = opt.value === stringValue;
            const isFocused = index === highlighted;
            return (
              <button
                key={`${opt.value}:${index}`}
                ref={el => {
                  optionRefs.current[index] = el;
                }}
                type="button"
                role="option"
                aria-selected={isSelected}
                className={
                  "dino-select-option" +
                  (isSelected ? " is-selected" : "") +
                  (isFocused ? " is-focused" : "")
                }
                onMouseEnter={() => setHighlighted(index)}
                onClick={() => {
                  onChange(opt.value);
                  setOpen(false);
                  triggerRef.current?.focus();
                }}
              >
                <span className="dino-select-option-label">
                  {opt.label}
                </span>
                {isSelected && (
                  <span className="dino-select-check" aria-hidden="true">
                    ✓
                  </span>
                )}
              </button>
            );
          })}
        </div>,
        document.body,
      )}
    </div>
  );
}
