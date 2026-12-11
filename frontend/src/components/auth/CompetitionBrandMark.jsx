export function CompetitionBrandMark({ className = "dt-site-brand-mark" }) {
  return (
    <svg
      className={className}
      viewBox="140 80 260 260"
      aria-hidden="true"
      fill="none"
      strokeLinejoin="round"
    >
      <path
        d="M226 122 Q235 107 244 123 L314 241 Q322 255 306 255 H165 Q149 255 158 241Z"
        stroke="#0097bd"
        strokeWidth="17"
      />
      <path
        d="M233 199 H387 L310 326Z"
        stroke="#ffce00"
        strokeWidth="17"
      />
      <circle cx="310" cy="109" r="21" fill="#ff7c0a"/>
      <path
        d="M284 142 H337 Q366 142 352 166 L314 232 L273 163 Q260 142 284 142Z"
        fill="#ff7909"
      />
    </svg>
  );
}
