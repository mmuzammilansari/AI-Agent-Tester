"use client";
// Counts to a new value only when the value really changes (never on a timer).
import { animate, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";

export function AnimatedNumber({ value, format = (n) => String(Math.round(n)) }: { value: number; format?: (n: number) => string }) {
  const reduced = useReducedMotion();
  const [shown, setShown] = useState(value);
  const from = useRef(value);
  useEffect(() => {
    if (reduced || from.current === value) {
      setShown(value);
      from.current = value;
      return;
    }
    const c = animate(from.current, value, { duration: 0.7, ease: [0.22, 1, 0.36, 1], onUpdate: setShown });
    from.current = value;
    return () => c.stop();
  }, [value, reduced]);
  return <>{format(shown)}</>;
}
