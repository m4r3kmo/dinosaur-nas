import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";

export type ConfirmOptions = {
  title: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: "primary" | "danger";
};

type PendingConfirm = {
  options: ConfirmOptions;
  resolve: (accepted: boolean) => void;
};

type ConfirmFn = (options: ConfirmOptions) => Promise<boolean>;

const ConfirmContext = createContext<ConfirmFn | null>(null);

export function ConfirmProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const [pending, setPending] =
    useState<PendingConfirm | null>(null);

  const pendingRef = useRef<PendingConfirm | null>(null);
  const confirmButtonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    pendingRef.current = pending;
  }, [pending]);

  const close = useCallback((accepted: boolean) => {
    const current = pendingRef.current;

    if (!current) return;

    pendingRef.current = null;
    setPending(null);
    current.resolve(accepted);
  }, []);

  const confirm = useCallback<ConfirmFn>(options => {
    if (pendingRef.current) {
      pendingRef.current.resolve(false);
    }

    return new Promise<boolean>(resolve => {
      const next = { options, resolve };
      pendingRef.current = next;
      setPending(next);
    });
  }, []);

  useEffect(() => {
    if (!pending) return;

    confirmButtonRef.current?.focus();

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        close(false);
      }
    }

    window.addEventListener("keydown", onKeyDown);

    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [pending, close]);

  useEffect(() => {
    return () => {
      if (pendingRef.current) {
        pendingRef.current.resolve(false);
        pendingRef.current = null;
      }
    };
  }, []);

  const tone = pending?.options.tone ?? "primary";

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}

      {pending && (
        <div
          className="dino-confirm-backdrop"
          role="presentation"
          onClick={() => close(false)}
        >
          <section
            className="dino-confirm-dialog"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="dino-confirm-title"
            aria-describedby="dino-confirm-message"
            onClick={event => event.stopPropagation()}
          >
            <h3 id="dino-confirm-title">
              {pending.options.title}
            </h3>

            <p id="dino-confirm-message">
              {pending.options.message}
            </p>

            <div className="dino-confirm-actions">
              <button
                type="button"
                className="dino-confirm-cancel"
                onClick={() => close(false)}
              >
                {pending.options.cancelLabel ?? "Cancel"}
              </button>

              <button
                ref={confirmButtonRef}
                type="button"
                className={`dino-confirm-accept is-${tone}`}
                onClick={() => close(true)}
              >
                {pending.options.confirmLabel ?? "Continue"}
              </button>
            </div>
          </section>
        </div>
      )}
    </ConfirmContext.Provider>
  );
}

export function useConfirm(): ConfirmFn {
  const confirm = useContext(ConfirmContext);

  if (!confirm) {
    throw new Error("useConfirm must be used inside ConfirmProvider");
  }

  return confirm;
}
