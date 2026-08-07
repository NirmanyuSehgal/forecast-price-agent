"use client";

import { useEffect, useRef, useState } from "react";

import { api } from "@/lib/api";

declare global {
  interface Window {
    google?: {
      accounts: {
        id: {
          initialize(config: { client_id: string; callback: (res: { credential: string }) => void }): void;
          renderButton(el: HTMLElement, opts: Record<string, unknown>): void;
        };
      };
    };
  }
}

export function GoogleButton({
  onSuccess,
  onError,
}: {
  onSuccess: () => void;
  onError: (error: unknown) => void;
}) {
  const clientId = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID;
  const containerRef = useRef<HTMLDivElement>(null);
  const callbacksRef = useRef({ onSuccess, onError });
  const [ready, setReady] = useState(false);

  useEffect(() => {
    callbacksRef.current = { onSuccess, onError };
  }, [onSuccess, onError]);

  useEffect(() => {
    if (!clientId) return;
    const script = document.createElement("script");
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.onload = () => {
      window.google?.accounts.id.initialize({
        client_id: clientId,
        callback: async (res) => {
          try {
            await api.googleToken(res.credential);
            callbacksRef.current.onSuccess();
          } catch (error) {
            callbacksRef.current.onError(error);
          }
        },
      });
      if (containerRef.current) {
        window.google?.accounts.id.renderButton(containerRef.current, {
          theme: "outline",
          size: "large",
          text: "continue_with",
        });
      }
      setReady(true);
    };
    document.head.appendChild(script);
    return () => {
      script.remove();
    };
  }, [clientId]);

  if (!clientId) return null;
  return <div ref={containerRef} className={ready ? "" : "hidden"} />;
}
