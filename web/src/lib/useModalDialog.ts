"use client";

import { type RefObject, useEffect, useRef } from "react";

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "area[href]",
  "button:not([disabled])",
  'input:not([disabled]):not([type="hidden"])',
  "select:not([disabled])",
  "textarea:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(", ");

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  const nodes = Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR));
  return nodes.filter((el) => {
    if (el.getAttribute("aria-hidden") === "true") return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") return false;
    return el.getClientRects().length > 0;
  });
}

interface UseModalDialogOptions {
  active: boolean;
  containerRef: RefObject<HTMLElement | null>;
  initialFocusRef?: RefObject<HTMLElement | null>;
  returnFocusRef?: RefObject<HTMLElement | null>;
  fallbackFocusRef?: RefObject<HTMLElement | null>;
  restoreFocus?: boolean;
  onClose: () => void;
}

/**
 * Accessible modal dialog behavior:
 * - Moves focus into the dialog on open
 * - Traps Tab / Shift+Tab and guards focusin inside the container
 * - Dismisses on Escape
 * - Locks background body scroll while open
 * - Restores focus to the triggering control on dismissal
 */
export function useModalDialog({
  active,
  containerRef,
  initialFocusRef,
  returnFocusRef,
  fallbackFocusRef,
  restoreFocus = true,
  onClose,
}: UseModalDialogOptions): void {
  const onCloseRef = useRef(onClose);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (!active) return;

    previousFocusRef.current = document.activeElement as HTMLElement | null;

    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const focusInitial = () => {
      const container = containerRef.current;
      if (!container) return;
      if (initialFocusRef?.current && container.contains(initialFocusRef.current)) {
        initialFocusRef.current.focus();
        return;
      }
      const focusables = getFocusableElements(container);
      if (focusables.length > 0) {
        focusables[0].focus();
      } else {
        container.focus();
      }
    };

    focusInitial();

    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        onCloseRef.current();
        return;
      }
      if (e.key !== "Tab") return;

      const container = containerRef.current;
      if (!container) return;
      const focusables = getFocusableElements(container);
      if (focusables.length === 0) {
        e.preventDefault();
        container.focus();
        return;
      }

      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const current = document.activeElement as HTMLElement | null;
      const inside = Boolean(current && container.contains(current));

      if (e.shiftKey) {
        if (!inside || current === first || current === container) {
          e.preventDefault();
          last.focus();
        }
      } else if (!inside || current === last) {
        e.preventDefault();
        first.focus();
      }
    }

    function handleFocusIn(e: FocusEvent) {
      const container = containerRef.current;
      const target = e.target as Node | null;
      if (!container || !target) return;
      if (!container.contains(target)) {
        const focusables = getFocusableElements(container);
        if (focusables.length > 0) {
          focusables[0].focus();
        } else {
          container.focus();
        }
      }
    }

    document.addEventListener("keydown", handleKeyDown, true);
    document.addEventListener("focusin", handleFocusIn, true);

    return () => {
      document.removeEventListener("keydown", handleKeyDown, true);
      document.removeEventListener("focusin", handleFocusIn, true);
      document.body.style.overflow = prevOverflow;

      if (restoreFocus) {
        const target =
          (returnFocusRef?.current?.isConnected ? returnFocusRef.current : null) ||
          (previousFocusRef.current?.isConnected ? previousFocusRef.current : null) ||
          (fallbackFocusRef?.current?.isConnected ? fallbackFocusRef.current : null);
        if (target && target.isConnected) {
          target.focus();
        }
      }
    };
  }, [active, containerRef, initialFocusRef, returnFocusRef, fallbackFocusRef, restoreFocus]);
}
