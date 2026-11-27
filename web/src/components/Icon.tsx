const paths = {
  draft: "M3 4h7v16H3zM14 4h7v16h-7z",
  scouting: "M3 3h18v18H3zM5 19 19 5M7 8h3v3H7zM14 13h3v3h-3z",
  plans: "m3 6 1 1 2-2M9 6h12M3 12l1 1 2-2m3 1h12m-18 6 1 1 2-2m3 1h12",
  league: "M8 3h8v7a4 4 0 0 1-8 0zM8 5H4v2a4 4 0 0 0 4 4m8-6h4v2a4 4 0 0 1-4 4m-4 3v5m-4 1h8",
  rail: "M3 4h18v16H3zM9 4v16",
  search: "M17 10a7 7 0 1 0-14 0 7 7 0 1 0 14 0m-2 5 6 6",
  close: "m6 6 12 12M6 18 18 6",
  error: "M12 8v5m0 3h.01M10.3 4.8l-7.1 12A1.5 1.5 0 0 0 4.5 19h15a1.5 1.5 0 0 0 1.3-2.2l-7.1-12a2 2 0 0 0-3.4 0z",
  empty: "M4 4h16v16H4zM8 12h8",
} as const;

export function Icon(props: { name: keyof typeof paths }) {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor"
      stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d={paths[props.name]} />
    </svg>
  );
}
