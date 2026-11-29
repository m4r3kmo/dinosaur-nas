import { useEffect, useState } from "react";
import { authFetch } from "./authFetch";

interface UserIdentity {
  username: string;
  display_name: string;
  authentication: string;
  role: string;
}

export default function IdentityPanel({
  compact = false,
}: {
  compact?: boolean;
} = {}) {
  const [identity, setIdentity] = useState<UserIdentity | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();

    authFetch("/api/me", {
      cache: "no-store",
      signal: controller.signal,
    })
      .then((response) => {
        if (!response.ok) {
          throw new Error("Identity unavailable");
        }

        return response.json();
      })
      .then(setIdentity)
      .catch(() => {
        if (!controller.signal.aborted) {
          setFailed(true);
        }
      });

    return () => controller.abort();
  }, []);

  if (compact) {
    return (
      <details className="cinema-account">
        <summary aria-label="Account menu">
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="10" />
            <circle cx="12" cy="9" r="3" />
            <path d="M5.5 19c0-4 3-6 6.5-6s6.5 2 6.5 6" />
          </svg>

          <span className="cinema-account-name">
            {identity?.display_name ?? "Account"}
          </span>

          <span aria-hidden="true">⌄</span>
        </summary>

        <div className="cinema-account-menu">
          <strong>
            {identity?.display_name ??
              (failed ? "Identity unavailable" : "Identifying...")}
          </strong>

          {identity && (
            <>
              <small>
                {identity.username} · {identity.role}
              </small>

              <small className="cinema-account-status">
                ● SSO authenticated
              </small>
            </>
          )}

          <form method="POST" action="/logout">
            <button type="submit">↪ Sign out</button>
          </form>
        </div>
      </details>
    );
  }

  return (
    <section className="identity-panel">
      <div className="identity-avatar">
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="10" />
          <circle cx="12" cy="9" r="3" />
          <path d="M5.5 19c0-4 3-6 6.5-6s6.5 2 6.5 6" />
        </svg>
      </div>

      <div className="identity-details">
        <strong>
          {identity?.display_name ??
            (failed ? "IDENTITY UNAVAILABLE" : "IDENTIFYING...")}
        </strong>

        {identity && (
          <>
            <span className="identity-role">
              {identity.username} // {identity.role.toUpperCase()}
            </span>

            <span className="identity-status">
              ● SSO AUTHENTICATED
            </span>
          </>
        )}
      </div>

      <form method="POST" action="/logout">
        <button className="identity-logout" type="submit">
          LOG OUT
        </button>
      </form>
    </section>
  );
}
