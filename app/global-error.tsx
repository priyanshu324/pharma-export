"use client"; // Error boundaries must be Client Components

import { useEffect } from "react";

/**
 * Last-resort boundary for errors in the root layout itself. It replaces the
 * whole document, so it renders its own <html>/<body> with inline styles.
 */
export default function GlobalError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif",
          background: "#f7fbfd",
          color: "#1f2937",
          textAlign: "center",
          padding: "24px",
        }}
      >
        <main>
          <h1 style={{ color: "#082c6b", fontSize: "2rem", margin: 0 }}>Something went wrong</h1>
          <p style={{ color: "#64748b", marginTop: "12px" }}>The website could not be loaded. Please try again.</p>
          <button
            type="button"
            onClick={() => retry()}
            style={{
              marginTop: "24px",
              height: "48px",
              padding: "0 24px",
              border: 0,
              borderRadius: "12px",
              background: "#0b7f8a",
              color: "#ffffff",
              fontWeight: 600,
              fontSize: "1rem",
              cursor: "pointer",
            }}
          >
            Try again
          </button>
        </main>
      </body>
    </html>
  );
}
