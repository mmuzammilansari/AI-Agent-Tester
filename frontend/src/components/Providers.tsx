"use client";
import { MotionConfig } from "motion/react";
import type { ReactNode } from "react";
import { AuthProvider } from "@/lib/auth";
import { ConfirmProvider } from "./ui";

// reducedMotion="user": every motion animation is skipped for people who ask for less motion.
export function Providers({ children }: { children: ReactNode }) {
  return (
    <MotionConfig reducedMotion="user">
      <AuthProvider>
        <ConfirmProvider>{children}</ConfirmProvider>
      </AuthProvider>
    </MotionConfig>
  );
}
