import { useEffect, useId, useState } from "react";
import { authFetch } from "./authFetch";


function AccountIcon() {
  return (
    <svg
      className="cinema-account-icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="8" r="4" />
      <path d="M5 20a7 7 0 0 1 14 0" />
    </svg>
  );
}

function BinarySpyAvatar({ compact = false }: { compact?: boolean }) {
  const patternId = useId();
  const size = compact
    ? "var(--cinema-avatar-size, 32px)"
    : 42;

  return (
    <svg
      className="identity-avatar identity-bot dinocinema-binary-spy"
      viewBox="0 0 64 64"
      aria-hidden="true"
      style={{
        display: "block",
        width: size,
        height: size,
        minWidth: size,
        flexShrink: 0,
        boxSizing: "border-box",
        border: "1px solid #46533d",
        borderRadius: 9,
        padding: 2,
        background: "#121811",
        overflow: "hidden",
        boxShadow: "inset 0 0 0 1px rgba(0,0,0,.25), 0 1px 3px rgba(0,0,0,.2)",
      }}
    >
      <defs>
        <pattern id={patternId}
          width="64" height="7.6"
          patternUnits="userSpaceOnUse">
          <text x="2" y="3.5"
            fontSize="3.8" fontFamily="monospace"
            fill="#aaaaaa" opacity=".28"
          >10110010110100110101010101</text>
          <text x="2" y="7.3"
            fontSize="3.8" fontFamily="monospace"
            fill="#aaaaaa" opacity=".28"
          >01001101001011001010110110</text>
        </pattern>
      </defs>

      <rect width="64" height="64"
        rx="7" fill="#111111" />
      <rect width="64" height="64"
        rx="7" fill={`url(#${patternId})`} />

      <path
        d="M23 8L32 9L41 8L46 23
           Q59 25 59 29Q59 33 46 34
           L45 43H53L48 50
           Q61 54 61 57H3
           Q3 54 16 50L11 43H19L18 34
           Q5 33 5 29Q5 25 18 23Z"
        fill="#080808"
        stroke="#777777"
        strokeWidth="1"
      />

      <path
        d="M21 34Q25 37 30 39
           Q27 44 23 40Q20 38 21 34Z
           M43 34Q39 37 34 39
           Q37 44 41 40Q44 38 43 34Z"
        fill="#c4c9c2"
      />
    </svg>
  );
}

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
        <summary
          aria-label="Account menu"
          title={identity?.display_name ?? "Account"}
        >
          <AccountIcon />

          <div className="cinema-account-details">
            <span className="cinema-account-name">
              {identity?.display_name ?? "Account"}
            </span>

            {identity && (
              <small className="cinema-account-auth">
                {identity.authentication.toUpperCase() === "OIDC"
                  ? "● SSO AUTHENTICATED"
                  : "● LOCAL ACCESS"}
              </small>
            )}
          </div>

          <span
            className="cinema-account-chevron"
            aria-hidden="true"
          />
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
      <BinarySpyAvatar />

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
