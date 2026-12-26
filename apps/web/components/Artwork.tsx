type IconName = "leaf" | "sparkle" | "send" | "cart" | "activity" | "user" |
  "close" | "check" | "plus" | "minus" | "arrow" | "clock" | "bowl";

const paths: Record<IconName, React.ReactNode> = {
  leaf: <><path d="M20 4c-9 0-15 4-15 11a5 5 0 0 0 5 5c7 0 10-7 10-16Z"/><path d="M3 22c3-7 7-11 13-15"/></>,
  sparkle: <><path d="m12 2 2.2 7.8L22 12l-7.8 2.2L12 22l-2.2-7.8L2 12l7.8-2.2Z"/><path d="m20 2 .7 2.3L23 5l-2.3.7L20 8l-.7-2.3L17 5l2.3-.7Z"/></>,
  send: <><path d="m22 2-7 20-4-9-9-4Z"/><path d="m22 2-11 11"/></>,
  cart: <><path d="M3 5h2l2 11h12l2-8H6"/><circle cx="9" cy="20" r="1"/><circle cx="18" cy="20" r="1"/></>,
  activity: <><path d="M3 12h4l3-8 4 16 3-8h4"/></>,
  user: <><circle cx="12" cy="8" r="4"/><path d="M4 21c0-5 4-8 8-8s8 3 8 8"/></>,
  close: <path d="m6 6 12 12M18 6 6 18"/>,
  check: <path d="m4 12 5 5L20 6"/>,
  plus: <path d="M12 5v14M5 12h14"/>,
  minus: <path d="M5 12h14"/>,
  arrow: <path d="M4 12h15m-6-6 6 6-6 6"/>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  bowl: <><path d="M3 12h18c-1 6-4 9-9 9s-8-3-9-9ZM7 8c-2-2 2-3 0-5m5 5c-2-2 2-3 0-5m5 5c-2-2 2-3 0-5"/></>,
};

export function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"
    aria-hidden="true">{paths[name]}</svg>;
}

export function PlateArtwork() {
  return (
    <svg className="plate-art" viewBox="0 0 260 170" role="img" aria-label="Illustrated bowl of food">
      <defs>
        <linearGradient id="bowl" x1="0" y1="0" x2="1" y2="1">
          <stop stopColor="#efaa78"/><stop offset="1" stopColor="#c96b4e"/>
        </linearGradient>
        <pattern id="stripes" width="10" height="10" patternUnits="userSpaceOnUse">
          <path d="M2 0v10" stroke="#a54e39" strokeWidth="2" opacity=".35"/>
        </pattern>
      </defs>
      <ellipse cx="132" cy="148" rx="91" ry="10" fill="#a7694d" opacity=".16"/>
      <path d="M39 85c5 39 35 63 92 63s86-24 92-63Z" fill="url(#bowl)"/>
      <path d="M39 85c5 39 35 63 92 63s86-24 92-63Z" fill="url(#stripes)"/>
      <ellipse cx="131" cy="85" rx="92" ry="31" fill="#f8d5a5" stroke="#ad634c" strokeWidth="3"/>
      <ellipse cx="131" cy="85" rx="79" ry="23" fill="#d89a4a"/>
      <g fill="#f6ce78" stroke="#b67832" strokeWidth="1.2">
        <path d="m60 83 15-10 12 8-8 13Z"/><path d="m92 71 17-7 10 10-12 10Z"/>
        <path d="m139 72 13-8 13 9-8 10Z"/><path d="m168 86 14-13 16 10-11 11Z"/>
        <path d="m110 90 15-10 13 10-10 12Z"/><path d="m139 95 13-9 13 9-14 10Z"/>
      </g>
      <g fill="#487451">
        <path d="M84 76q-14-15-24-9 2 13 24 9Z"/><path d="M84 76q3-18 16-20 3 14-16 20Z"/>
        <path d="M132 75q-9-20-21-17 0 14 21 17Z"/><path d="M132 75q7-18 21-18-1 13-21 18Z"/>
        <path d="M180 76q-5-14-17-16 1 12 17 16Z"/><path d="M180 76q8-15 19-14-2 12-19 14Z"/>
      </g>
      <g fill="#c95a43"><circle cx="94" cy="92" r="5"/><circle cx="165" cy="76" r="5"/><circle cx="116" cy="73" r="4"/></g>
      <g fill="none" stroke="#a67c65" strokeWidth="2.5" strokeLinecap="round" opacity=".65">
        <path d="M109 49c-9-9 8-13 1-23"/><path d="M130 43c-9-9 8-13 1-24"/>
        <path d="M151 48c-9-9 8-13 1-23"/>
      </g>
      <g fill="#79916a"><path d="m25 55 4-9 4 9-4 8Z"/><path d="m229 42 3-7 3 7-3 7Z"/></g>
    </svg>
  );
}
