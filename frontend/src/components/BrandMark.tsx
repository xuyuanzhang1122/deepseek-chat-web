interface BrandMarkProps {
  size?: number;
  className?: string;
}

/** Original mark — not copied from any third-party brand: a speech bubble with a reply bubble behind it. */
export function BrandMark({ size = 44, className }: BrandMarkProps) {
  return (
    <svg
      aria-hidden
      className={className}
      fill="none"
      height={size}
      viewBox="0 0 48 48"
      width={size}
      xmlns="http://www.w3.org/2000/svg"
    >
      <defs>
        <linearGradient id="dsBrandGrad" x1="6" x2="42" y1="8" y2="40" gradientUnits="userSpaceOnUse">
          <stop stopColor="#4F8CFF" />
          <stop offset="1" stopColor="#7B61FF" />
        </linearGradient>
      </defs>
      <rect fill="url(#dsBrandGrad)" fillOpacity="0.14" height="34" rx="10" width="34" x="7" y="7" />
      <rect
        className="ds-logo-stroke ds-logo-glow"
        fill="none"
        height="34"
        pathLength={100}
        rx="10"
        stroke="url(#dsBrandGrad)"
        strokeLinecap="round"
        strokeWidth="2.4"
        width="34"
        x="7"
        y="7"
      />
      {/* back (reply) bubble */}
      <path
        className="ds-logo-stroke"
        d="M27 14.5h5.5a3.5 3.5 0 0 1 3.5 3.5v6a3.5 3.5 0 0 1-3.5 3.5H32v3.2l-3.2-3.2"
        pathLength={100}
        stroke="url(#dsBrandGrad)"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeOpacity="0.55"
        strokeWidth="2.2"
        style={{ animationDelay: '320ms' }}
      />
      {/* front speech bubble */}
      <path
        className="ds-logo-stroke"
        d="M15.5 17h10A3.5 3.5 0 0 1 29 20.5v6a3.5 3.5 0 0 1-3.5 3.5H19l-4 3.8V30h.5a3.5 3.5 0 0 1-3.5-3.5v-6A3.5 3.5 0 0 1 15.5 17z"
        pathLength={100}
        stroke="url(#dsBrandGrad)"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2.4"
        style={{ animationDelay: '140ms' }}
      />
      {/* two short message lines inside the front bubble */}
      <path
        className="ds-logo-stroke"
        d="M18 21.5h7.5M18 25.5h5"
        pathLength={100}
        stroke="url(#dsBrandGrad)"
        strokeLinecap="round"
        strokeWidth="2"
        style={{ animationDelay: '520ms' }}
      />
    </svg>
  );
}

export function EmptyOrbitMark({ size = 72 }: { size?: number }) {
  return (
    <svg
      aria-hidden
      fill="none"
      height={size}
      viewBox="0 0 80 80"
      width={size}
      xmlns="http://www.w3.org/2000/svg"
    >
      <circle cx="40" cy="40" fill="currentColor" fillOpacity="0.06" r="28" />
      <circle
        className="ds-empty-orbit"
        cx="40"
        cy="40"
        pathLength={100}
        r="28"
        stroke="currentColor"
        strokeLinecap="round"
        strokeOpacity="0.35"
        strokeWidth="1.6"
      />
      {/* back reply bubble */}
      <path
        className="ds-empty-path"
        d="M45 27h8a5 5 0 0 1 5 5v8a5 5 0 0 1-5 5h-1v4.5l-4.5-4.5"
        pathLength={100}
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeOpacity="0.35"
        strokeWidth="1.8"
        style={{ animationDelay: '280ms' }}
      />
      {/* front speech bubble */}
      <path
        className="ds-empty-path"
        d="M27 30h15a5 5 0 0 1 5 5v8a5 5 0 0 1-5 5h-8l-6 5.5V48h-1a5 5 0 0 1-5-5v-8a5 5 0 0 1 5-5z"
        pathLength={100}
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeOpacity="0.75"
        strokeWidth="2"
      />
      {/* message lines */}
      <path
        className="ds-empty-path"
        d="M28.5 36.5h12M28.5 41.5h8"
        pathLength={100}
        stroke="currentColor"
        strokeLinecap="round"
        strokeOpacity="0.6"
        strokeWidth="1.8"
        style={{ animationDelay: '420ms' }}
      />
    </svg>
  );
}
