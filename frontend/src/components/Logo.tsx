// Brand mark: an octagonal station seen from above, with the target at its centre.
export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <polygon points="11,2 21,2 30,11 30,21 21,30 11,30 2,21 2,11" fill="var(--lab-base)" stroke="var(--lab-mist)" strokeWidth="1.2" />
      <circle cx="16" cy="16" r="6.5" fill="none" stroke="var(--lab-mist)" strokeWidth="1" strokeDasharray="2 2" />
      <circle cx="16" cy="16" r="3" fill="var(--lab-amber)" />
    </svg>
  );
}

export function Wordmark() {
  return (
    <span className="flex items-center gap-2.5">
      <LogoMark />
      <span className="font-display text-[15px] font-semibold tracking-tight text-ink">
        Agent<span className="text-mist">Tester</span>
      </span>
    </span>
  );
}
