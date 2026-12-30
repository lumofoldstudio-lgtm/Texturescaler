// Pictograms — sieben animierte SVG-Glyphen, eine pro (Modus, Variante).
// Jede ist eine eigenständige Komponente; ``ModePikto`` ist der Picker,
// damit Konsumenten nicht selbst switchen müssen.
//
// Inhaltliche Regeln:
//   - viewBox 0 0 100 100, currentColor (Farbe via CSS-Eltern, z. B. ``--accent``)
//   - stroke-width 1.6–2.2 — gut lesbar von 18 px bis 720 px
//   - dezente Loop-Animationen aus :file:`Pictograms.module.css`
//   - keine Fills außer dort, wo sie semantisch nötig sind
//
// Reduced-Motion: Animationen sind im ``.module.css`` per
// ``@media (prefers-reduced-motion: reduce)`` deaktiviert.
//
// Import-Regel: ``ui → ui`` (rein präsentational, kein State-Zugriff).

import type { CSSProperties, ReactElement, SVGProps } from 'react';

import styles from './Pictograms.module.css';

export type PiktoMode = 'seamless' | 'quilting' | 'tile' | 'library' | 'fill';
export type PiktoVariant = 'a' | 'b' | 'c';

const SVG_PROPS: Partial<SVGProps<SVGSVGElement>> = {
  viewBox: '0 0 100 100',
  xmlns: 'http://www.w3.org/2000/svg',
  fill: 'none',
  stroke: 'currentColor',
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  preserveAspectRatio: 'xMidYMid meet',
};

interface PiktoProps extends SVGProps<SVGSVGElement> {
  className?: string;
}

// ────────────────────────────────────────────────────────────────────────
// 1A — Nahtlose Kachel · Vorher/Nachher mit Loop-Pfeil
// ────────────────────────────────────────────────────────────────────────
function Pikto1A({ className = '', ...rest }: PiktoProps) {
  return (
    <svg className={className} {...SVG_PROPS} strokeWidth="2" {...rest}>
      <rect x="8" y="28" width="32" height="32" rx="2" />
      <line x1="24" y1="28" x2="24" y2="60" strokeDasharray="2.5 2.5" opacity="0.85" />
      <line x1="8" y1="44" x2="40" y2="44" strokeDasharray="2.5 2.5" opacity="0.85" />

      <g style={{ animation: 'ts-pulse-arrow 1.6s ease-in-out infinite', transformOrigin: '50px 44px' }}>
        <line x1="46" y1="44" x2="56" y2="44" />
        <path d="M52 40 L56 44 L52 48" />
      </g>

      <rect x="62" y="28" width="32" height="32" rx="2" />

      <g style={{ animation: 'ts-rotate 6s linear infinite', transformOrigin: '78px 44px' }}>
        <path d="M 78 18 A 26 26 0 1 1 51.8 44.7" strokeWidth="1.6" opacity="0.9" />
        <path d="M48.5 41 L51.8 44.7 L55.4 41" strokeWidth="1.6" opacity="0.9" />
      </g>

      <line x1="14" y1="70" x2="34" y2="70" strokeWidth="1.2" opacity="0.4" />
      <line x1="64" y1="70" x2="92" y2="70" strokeWidth="1.2" opacity="0.4" />
    </svg>
  );
}

// ────────────────────────────────────────────────────────────────────────
// 1B — 2×2-Kachelraster mit durchlaufender Welle
// ────────────────────────────────────────────────────────────────────────
function Pikto1B({ className = '', ...rest }: PiktoProps) {
  return (
    <svg className={className} {...SVG_PROPS} strokeWidth="1.8" {...rest}>
      <g>
        <rect x="8" y="22" width="14" height="14" rx="1" />
        <rect x="24" y="22" width="14" height="14" rx="1" />
        <rect x="8" y="38" width="14" height="14" rx="1" />
        <rect x="24" y="38" width="14" height="14" rx="1" />
        <line x1="23" y1="22" x2="23" y2="52" strokeWidth="1.2" stroke="currentColor" opacity="0.35" />
        <line x1="8" y1="37" x2="38" y2="37" strokeWidth="1.2" stroke="currentColor" opacity="0.35" />
      </g>

      <g style={{ animation: 'ts-pulse-arrow 1.6s ease-in-out infinite', transformOrigin: '50px 37px' }}>
        <line x1="44" y1="37" x2="56" y2="37" />
        <path d="M52 33 L56 37 L52 41" />
      </g>

      <g>
        <rect x="62" y="22" width="30" height="30" rx="1" />
        <line x1="77" y1="22" x2="77" y2="52" strokeWidth="0.8" opacity="0.25" />
        <line x1="62" y1="37" x2="92" y2="37" strokeWidth="0.8" opacity="0.25" />

        <defs>
          <clipPath id="ts-clip-1b">
            <rect x="62" y="22" width="30" height="30" />
          </clipPath>
        </defs>
        <g clipPath="url(#ts-clip-1b)">
          <path
            d="M 50 37 q 3 -5 6 0 t 6 0 t 6 0 t 6 0 t 6 0 t 6 0 t 6 0 t 6 0"
            strokeWidth="1.6"
            style={{ animation: 'ts-wave-shift 2.4s linear infinite' }}
          />
          <path
            d="M 50 30 q 3 -5 6 0 t 6 0 t 6 0 t 6 0 t 6 0 t 6 0 t 6 0 t 6 0"
            strokeWidth="1.2"
            opacity="0.5"
            style={{ animation: 'ts-wave-shift 2.4s linear infinite' }}
          />
          <path
            d="M 50 44 q 3 -5 6 0 t 6 0 t 6 0 t 6 0 t 6 0 t 6 0 t 6 0 t 6 0"
            strokeWidth="1.2"
            opacity="0.5"
            style={{ animation: 'ts-wave-shift 2.4s linear infinite' }}
          />
        </g>
      </g>

      <line x1="8" y1="64" x2="38" y2="64" strokeWidth="1" opacity="0.35" />
      <line x1="62" y1="64" x2="92" y2="64" strokeWidth="1" opacity="0.35" />
    </svg>
  );
}

// ────────────────────────────────────────────────────────────────────────
// 1C — Negativer Cutout-Patch mit umlaufenden Wellen (im Uhrzeigersinn)
// ────────────────────────────────────────────────────────────────────────
function Pikto1C({ className = '', ...rest }: PiktoProps) {
  const PERIOD = 8;
  const AMP = 4;
  const HP = PERIOD / 2;
  const QP = PERIOD / 4;

  const waveH = (xStart: number, xEnd: number, y: number, startUp = true): string => {
    let d = `M ${xStart} ${y}`;
    let up = startUp;
    for (let x = xStart; x + HP <= xEnd; x += HP) {
      const cx = x + QP;
      const cy = up ? y - AMP : y + AMP;
      d += ` Q ${cx.toFixed(2)} ${cy.toFixed(2)} ${(x + HP).toFixed(2)} ${y}`;
      up = !up;
    }
    return d;
  };
  const waveV = (yStart: number, yEnd: number, x: number, startRight = true): string => {
    let d = `M ${x} ${yStart}`;
    let right = startRight;
    for (let y = yStart; y + HP <= yEnd; y += HP) {
      const cy = y + QP;
      const cx = right ? x + AMP : x - AMP;
      d += ` Q ${cx.toFixed(2)} ${cy.toFixed(2)} ${x} ${(y + HP).toFixed(2)}`;
      right = !right;
    }
    return d;
  };

  const topWave = waveH(-10, 110, 30);
  const bottomWave = waveH(-10, 110, 70);
  const leftWave = waveV(-10, 110, 30);
  const rightWave = waveV(-10, 110, 70);

  return (
    <svg className={className} {...SVG_PROPS} strokeWidth="1.8" {...rest}>
      <defs>
        <pattern id="ts-1c-hatch" width="3" height="3" patternUnits="userSpaceOnUse">
          <line x1="0" y1="3" x2="3" y2="0" stroke="currentColor" strokeWidth="0.5" />
        </pattern>

        <mask id="ts-1c-cutout-mask">
          <rect x="0" y="0" width="100" height="100" fill="black" />
          <rect x="8" y="8" width="84" height="84" fill="white" />
          <rect x="30" y="30" width="40" height="40" fill="black" />
        </mask>

        <clipPath id="ts-1c-clip-top">
          <rect x="30" y="20" width="40" height="20" />
        </clipPath>
        <clipPath id="ts-1c-clip-right">
          <rect x="60" y="30" width="20" height="40" />
        </clipPath>
        <clipPath id="ts-1c-clip-bottom">
          <rect x="30" y="60" width="40" height="20" />
        </clipPath>
        <clipPath id="ts-1c-clip-left">
          <rect x="20" y="30" width="20" height="40" />
        </clipPath>
      </defs>

      <g mask="url(#ts-1c-cutout-mask)">
        <rect x="8" y="8" width="84" height="84" fill="url(#ts-1c-hatch)" opacity="0.7" stroke="none" />
      </g>

      <g stroke="currentColor" strokeWidth="0.5" opacity="0.7">
        <line x1="8" y1="30" x2="30" y2="30" />
        <line x1="30" y1="8" x2="30" y2="30" />
        <line x1="70" y1="30" x2="92" y2="30" />
        <line x1="70" y1="8" x2="70" y2="30" />
        <line x1="8" y1="70" x2="30" y2="70" />
        <line x1="30" y1="70" x2="30" y2="92" />
        <line x1="70" y1="70" x2="92" y2="70" />
        <line x1="70" y1="70" x2="70" y2="92" />
      </g>

      <g clipPath="url(#ts-1c-clip-top)">
        <g style={{ animation: 'ts-wave-flow-right 2.4s linear infinite' }}>
          <path d={topWave} strokeWidth="1.6" stroke="currentColor" fill="none" />
        </g>
      </g>
      <g clipPath="url(#ts-1c-clip-right)">
        <g style={{ animation: 'ts-wave-flow-down 2.4s linear infinite' }}>
          <path d={rightWave} strokeWidth="1.6" stroke="currentColor" fill="none" />
        </g>
      </g>
      <g clipPath="url(#ts-1c-clip-bottom)">
        <g style={{ animation: 'ts-wave-flow-left 2.4s linear infinite' }}>
          <path d={bottomWave} strokeWidth="1.6" stroke="currentColor" fill="none" />
        </g>
      </g>
      <g clipPath="url(#ts-1c-clip-left)">
        <g style={{ animation: 'ts-wave-flow-up 2.4s linear infinite' }}>
          <path d={leftWave} strokeWidth="1.6" stroke="currentColor" fill="none" />
        </g>
      </g>

      <circle cx="30" cy="30" r="1.4" fill="currentColor" />
      <circle cx="70" cy="30" r="1.4" fill="currentColor" />
      <circle cx="30" cy="70" r="1.4" fill="currentColor" />
      <circle cx="70" cy="70" r="1.4" fill="currentColor" />
    </svg>
  );
}

// ────────────────────────────────────────────────────────────────────────
// 2A — Image Quilting · Patches fliegen ins Raster
// ────────────────────────────────────────────────────────────────────────
function Pikto2A({ className = '', ...rest }: PiktoProps) {
  const patches = [
    { dx: 48, dy: -42, delay: 0.0, size: 7, hatch: 0 },
    { dx: 60, dy: -54, delay: 0.35, size: 7, hatch: 1 },
    { dx: 56, dy: -36, delay: 0.7, size: 7, hatch: 2 },
    { dx: 68, dy: -48, delay: 1.05, size: 7, hatch: 0 },
    { dx: 44, dy: -28, delay: 1.4, size: 7, hatch: 1 },
    { dx: 72, dy: -36, delay: 1.75, size: 7, hatch: 2 },
    { dx: 52, dy: -54, delay: 2.1, size: 7, hatch: 0 },
  ];
  return (
    <svg className={className} {...SVG_PROPS} strokeWidth="1.8" {...rest}>
      <defs>
        <pattern id="ts-h0" width="3" height="3" patternUnits="userSpaceOnUse">
          <line x1="0" y1="3" x2="3" y2="0" stroke="currentColor" strokeWidth="0.5" />
        </pattern>
        <pattern id="ts-h1" width="3" height="3" patternUnits="userSpaceOnUse">
          <line x1="0" y1="0" x2="3" y2="3" stroke="currentColor" strokeWidth="0.5" />
        </pattern>
        <pattern id="ts-h2" width="3" height="3" patternUnits="userSpaceOnUse">
          <circle cx="1.5" cy="1.5" r="0.4" fill="currentColor" />
        </pattern>
      </defs>

      <rect x="6" y="64" width="24" height="24" rx="1.5" />
      <rect x="6" y="64" width="24" height="24" rx="1.5" fill="url(#ts-h2)" opacity="0.6" stroke="none" />
      <text x="8" y="98" fontSize="6" fill="currentColor" stroke="none" opacity="0.55" fontFamily="system-ui">
        QUELLE
      </text>

      <rect x="50" y="10" width="44" height="44" rx="1.5" />
      <g opacity="0.18">
        {[1, 2, 3].map((i) => (
          <line key={'v' + i} x1={50 + i * 11} y1="10" x2={50 + i * 11} y2="54" strokeWidth="0.6" />
        ))}
        {[1, 2, 3].map((i) => (
          <line key={'h' + i} x1="50" y1={10 + i * 11} x2="94" y2={10 + i * 11} strokeWidth="0.6" />
        ))}
      </g>
      <rect x="61" y="10" width="11" height="11" fill="url(#ts-h0)" opacity="0.65" stroke="none" />
      <rect x="72" y="10" width="11" height="11" fill="url(#ts-h1)" opacity="0.65" stroke="none" />
      <rect x="83" y="10" width="11" height="11" fill="url(#ts-h2)" opacity="0.65" stroke="none" />
      <rect x="72" y="21" width="11" height="11" fill="url(#ts-h2)" opacity="0.65" stroke="none" />
      <rect x="83" y="21" width="11" height="11" fill="url(#ts-h0)" opacity="0.65" stroke="none" />

      <g opacity="0.25">
        <path d="M 22 70 Q 40 50 60 22" strokeWidth="0.5" strokeDasharray="1 2" />
        <path d="M 18 68 Q 42 56 70 28" strokeWidth="0.5" strokeDasharray="1 2" />
        <path d="M 22 64 Q 50 50 78 32" strokeWidth="0.5" strokeDasharray="1 2" />
      </g>

      {patches.map((p, i) => (
        <g
          key={i}
          // ``--ts-dest`` ist eine Custom-Property, die das Ziel der
          // ``ts-fly-1``-Keyframe definiert (siehe Pictograms.module.css).
          // TypeScript-Cast, weil CSSProperties keine Custom-Props kennt.
          style={
            {
              transformOrigin: '18px 76px',
              '--ts-dest': `translate(${p.dx}px, ${p.dy}px)`,
              animation: `ts-fly-1 3.4s ease-in-out ${p.delay}s infinite`,
            } as CSSProperties
          }
        >
          <rect
            x={15}
            y={73}
            width={p.size}
            height={p.size}
            fill={`url(#ts-h${p.hatch})`}
            stroke="currentColor"
            strokeWidth="0.6"
            opacity="0.85"
          />
        </g>
      ))}
    </svg>
  );
}

// ────────────────────────────────────────────────────────────────────────
// 2B — Image Quilting · Zickzack-Schnitt mit Schere
// ────────────────────────────────────────────────────────────────────────
function Pikto2B({ className = '', ...rest }: PiktoProps) {
  return (
    <svg className={className} {...SVG_PROPS} strokeWidth="1.8" {...rest}>
      <defs>
        <pattern id="ts-2b-a" width="4" height="4" patternUnits="userSpaceOnUse">
          <line x1="0" y1="4" x2="4" y2="0" stroke="currentColor" strokeWidth="0.6" />
        </pattern>
        <pattern id="ts-2b-b" width="4" height="4" patternUnits="userSpaceOnUse">
          <line x1="0" y1="0" x2="4" y2="4" stroke="currentColor" strokeWidth="0.6" />
        </pattern>
      </defs>

      <rect x="10" y="20" width="46" height="60" rx="1.5" />
      <rect x="10" y="20" width="46" height="60" rx="1.5" fill="url(#ts-2b-a)" opacity="0.55" stroke="none" />

      <rect x="44" y="20" width="46" height="60" rx="1.5" />
      <rect x="44" y="20" width="46" height="60" rx="1.5" fill="url(#ts-2b-b)" opacity="0.55" stroke="none" />

      <path
        d="M 50 20 L 53 28 L 48 36 L 54 44 L 49 52 L 53 60 L 47 68 L 51 76 L 50 80"
        strokeWidth="2.2"
        strokeDasharray="80"
        style={{ animation: 'ts-zigzag-draw 3.2s ease-in-out infinite' }}
      />

      <g
        transform="translate(50 14)"
        style={{ animation: 'ts-scissor-snip 3.2s ease-in-out infinite', transformOrigin: '0 4px' }}
      >
        <circle cx="-3" cy="0" r="2.5" strokeWidth="1.4" />
        <circle cx="3" cy="0" r="2.5" strokeWidth="1.4" />
        <line x1="-1.4" y1="1.4" x2="3" y2="7" strokeWidth="1.4" />
        <line x1="1.4" y1="1.4" x2="-3" y2="7" strokeWidth="1.4" />
      </g>
    </svg>
  );
}

// ────────────────────────────────────────────────────────────────────────
// 3A — Kacheln · 1× Rotation + 3× Spiegelung mit Heilungs-Pinsel
// ────────────────────────────────────────────────────────────────────────
function Pikto3A({ className = '', ...rest }: PiktoProps) {
  const rotArrow = (cx: number, cy: number, rot = 0, r = 4) => (
    <g transform={`translate(${cx} ${cy})`}>
      <g
        style={{
          animation: 'ts-arrow-spin 4s linear infinite',
          transformOrigin: '0px 0px',
        }}
        transform={`rotate(${rot})`}
      >
        <path d={`M 0 ${-r} A ${r} ${r} 0 1 1 ${-r} 0`} strokeWidth="1.4" fill="none" />
        <path d={`M ${-r - 1.5} 1.5 L ${-r} 0 L ${-r + 1.5} 1.5`} strokeWidth="1.4" fill="none" />
      </g>
    </g>
  );

  const mirror = (cx: number, cy: number, axis: 'v' | 'h' = 'v', delay = 0) => {
    if (axis === 'v') {
      return (
        <g>
          <line x1={cx} y1={cy - 4} x2={cx} y2={cy + 4} strokeWidth="1.2" strokeDasharray="1.5 1" />
          <g
            style={{
              animation: `ts-mirror-v-pulse 2.4s ease-in-out ${delay}s infinite`,
              transformOrigin: `${cx}px ${cy}px`,
            }}
          >
            <line x1={cx - 4.5} y1={cy} x2={cx - 1.5} y2={cy} strokeWidth="1.4" />
            <path d={`M ${cx - 2.7} ${cy - 1.1} L ${cx - 1.5} ${cy} L ${cx - 2.7} ${cy + 1.1}`} strokeWidth="1.4" fill="none" />
            <line x1={cx + 4.5} y1={cy} x2={cx + 1.5} y2={cy} strokeWidth="1.4" />
            <path d={`M ${cx + 2.7} ${cy - 1.1} L ${cx + 1.5} ${cy} L ${cx + 2.7} ${cy + 1.1}`} strokeWidth="1.4" fill="none" />
          </g>
        </g>
      );
    }
    return (
      <g>
        <line x1={cx - 4} y1={cy} x2={cx + 4} y2={cy} strokeWidth="1.2" strokeDasharray="1.5 1" />
        <g
          style={{
            animation: `ts-mirror-h-pulse 2.4s ease-in-out ${delay}s infinite`,
            transformOrigin: `${cx}px ${cy}px`,
          }}
        >
          <line x1={cx} y1={cy - 4.5} x2={cx} y2={cy - 1.5} strokeWidth="1.4" />
          <path d={`M ${cx - 1.1} ${cy - 2.7} L ${cx} ${cy - 1.5} L ${cx + 1.1} ${cy - 2.7}`} strokeWidth="1.4" fill="none" />
          <line x1={cx} y1={cy + 4.5} x2={cx} y2={cy + 1.5} strokeWidth="1.4" />
          <path d={`M ${cx - 1.1} ${cy + 2.7} L ${cx} ${cy + 1.5} L ${cx + 1.1} ${cy + 2.7}`} strokeWidth="1.4" fill="none" />
        </g>
      </g>
    );
  };

  return (
    <svg className={className} {...SVG_PROPS} strokeWidth="1.8" {...rest}>
      <rect x="8" y="32" width="24" height="24" rx="1.5" />

      <g style={{ animation: 'ts-pulse-arrow 1.6s ease-in-out infinite', transformOrigin: '40px 44px' }}>
        <line x1="36" y1="44" x2="46" y2="44" strokeWidth="1.6" />
        <path d="M 42 40 L 46 44 L 42 48" strokeWidth="1.6" />
      </g>

      <rect x="50" y="20" width="44" height="44" rx="1.5" />
      {rotArrow(61, 31, 0)}
      {mirror(83, 31, 'v', 0)}
      {mirror(61, 53, 'h', 0.8)}
      {mirror(83, 53, 'v', 1.6)}

      <line x1="72" y1="20" x2="72" y2="64" strokeWidth="1" opacity="0.5" />
      <line x1="50" y1="42" x2="94" y2="42" strokeWidth="1" opacity="0.5" />

      <g
        style={{ animation: 'ts-brush-sweep 2.4s ease-in-out infinite', transformOrigin: '72px 42px' }}
        transform="translate(72 42)"
      >
        <path d="M -6 -10 L -2 -14 L 6 -6 L 2 -2 Z" strokeWidth="1.4" />
        <line x1="2" y1="-2" x2="6" y2="2" strokeWidth="1.4" />
        <g transform="translate(8 -10)" strokeWidth="1.2">
          <line x1="-2" y1="0" x2="2" y2="0" />
          <line x1="0" y1="-2" x2="0" y2="2" />
        </g>
      </g>

      <line x1="14" y1="70" x2="26" y2="70" strokeWidth="1" opacity="0.4" />
      <line x1="56" y1="74" x2="88" y2="74" strokeWidth="1" opacity="0.4" />
    </svg>
  );
}

// ────────────────────────────────────────────────────────────────────────
// 3B — Kacheln · Naht-Linie verblasst (Vorher/Nachher)
// ────────────────────────────────────────────────────────────────────────
function Pikto3B({ className = '', ...rest }: PiktoProps) {
  return (
    <svg className={className} {...SVG_PROPS} strokeWidth="1.8" {...rest}>
      <rect x="8" y="22" width="30" height="30" rx="1.5" />
      <line x1="23" y1="22" x2="23" y2="52" strokeWidth="2.4" />
      <line x1="8" y1="37" x2="38" y2="37" strokeWidth="2.4" />

      <g style={{ animation: 'ts-pulse-arrow 1.6s ease-in-out infinite', transformOrigin: '50px 37px' }}>
        <line x1="44" y1="37" x2="56" y2="37" strokeWidth="1.6" />
        <path d="M 52 33 L 56 37 L 52 41" strokeWidth="1.6" />
        <g transform="translate(50 26)">
          <line x1="-4" y1="4" x2="4" y2="-4" strokeWidth="1.4" />
          <g strokeWidth="1.2">
            <line x1="4" y1="-7" x2="4" y2="-1" />
            <line x1="1" y1="-4" x2="7" y2="-4" />
          </g>
        </g>
      </g>

      <rect x="62" y="22" width="30" height="30" rx="1.5" />
      <line
        x1="77"
        y1="22"
        x2="77"
        y2="52"
        strokeWidth="2.2"
        style={{ animation: 'ts-fade-cross 3s ease-in-out infinite' }}
      />
      <line
        x1="62"
        y1="37"
        x2="92"
        y2="37"
        strokeWidth="2.2"
        style={{ animation: 'ts-fade-cross 3s ease-in-out infinite' }}
      />

      <line x1="14" y1="64" x2="32" y2="64" strokeWidth="1" opacity="0.4" />
      <line x1="68" y1="64" x2="86" y2="64" strokeWidth="1" opacity="0.4" />
    </svg>
  );
}

// ────────────────────────────────────────────────────────────────────────
// LIB — Bibliothek · Thumbnail-Raster mit wanderndem Auswahl-Highlight.
// 3×3 schraffierte Zellen; ein Akzent-Rahmen hüpft im Schlangen-Muster
// von Zelle zu Zelle (Durchstoebern/Vergleichen).
// ────────────────────────────────────────────────────────────────────────
function PiktoLib({ className = '', ...rest }: PiktoProps) {
  const xs = [14, 39, 64];
  const ys = [14, 39, 64];
  const cells: { x: number; y: number; k: number }[] = [];
  ys.forEach((y, r) => xs.forEach((x, c) => cells.push({ x, y, k: r * 3 + c })));
  return (
    <svg className={className} {...SVG_PROPS} strokeWidth="1.6" {...rest}>
      <defs>
        <pattern id="ts-lib-hatch" width="3" height="3" patternUnits="userSpaceOnUse">
          <line x1="0" y1="3" x2="3" y2="0" stroke="currentColor" strokeWidth="0.5" />
        </pattern>
      </defs>
      {cells.map(({ x, y, k }) => (
        <g key={k}>
          <rect x={x} y={y} width="22" height="22" rx="1.5" opacity="0.65" />
          <rect x={x} y={y} width="22" height="22" rx="1.5" fill="url(#ts-lib-hatch)" stroke="none" opacity="0.4" />
        </g>
      ))}
      <rect
        x="14"
        y="14"
        width="22"
        height="22"
        rx="1.5"
        fill="none"
        strokeWidth="2.4"
        style={{ animation: 'ts-lib-scan 7.2s steps(1, end) infinite' }}
      />
    </svg>
  );
}

// ────────────────────────────────────────────────────────────────────────
// FILL — Lücken füllen · gedrehtes Quadrat im Rahmen, Eck-Dreiecke gefüllt.
// Äußerer Rahmen = Ausgabe-Bounds. Inneres Quadrat um 18° gedreht (rotierte
// Quell-Kachel), Ecken berühren die Rahmenkanten mittig. Die 4 leeren
// Eck-Dreiecke werden gestaffelt mit Schraffur aufgefüllt.
// ────────────────────────────────────────────────────────────────────────
function PiktoFill({ className = '', ...rest }: PiktoProps) {
  const A = '31.7,14.1'; // oben
  const B = '85.9,31.7'; // rechts
  const C = '68.3,85.9'; // unten
  const D = '14.1,68.3'; // links
  const corners = [
    { d: `M 14 14 L ${A} L ${D} Z`, delay: 0.0 }, // TL
    { d: `M 86 14 L ${B} L ${A} Z`, delay: 0.4 }, // TR
    { d: `M 86 86 L ${C} L ${B} Z`, delay: 0.8 }, // BR
    { d: `M 14 86 L ${D} L ${C} Z`, delay: 1.2 }, // BL
  ];
  return (
    <svg className={className} {...SVG_PROPS} strokeWidth="1.8" {...rest}>
      <defs>
        <pattern id="ts-fill-hatch" width="3.2" height="3.2" patternUnits="userSpaceOnUse">
          <line x1="0" y1="3.2" x2="3.2" y2="0" stroke="currentColor" strokeWidth="0.6" />
        </pattern>
      </defs>

      {corners.map((corner, i) => (
        <path
          key={i}
          d={corner.d}
          fill="url(#ts-fill-hatch)"
          stroke="none"
          style={{ animation: `ts-fill-in 3.2s ease-in-out ${corner.delay}s infinite` }}
        />
      ))}

      <rect x="14" y="14" width="72" height="72" rx="2" />
      <polygon points={`${A} ${B} ${C} ${D}`} strokeWidth="2" />

      <g opacity="0.7" style={{ animation: 'ts-fill-nudge 3.2s ease-in-out infinite', transformOrigin: '50px 50px' }}>
        <path d="M 44 50 A 6 6 0 1 1 47 55.2" strokeWidth="1.4" fill="none" />
        <path d="M 44.6 51.8 L 44 50 L 45.8 49.4" strokeWidth="1.4" fill="none" />
      </g>
    </svg>
  );
}

// ────────────────────────────────────────────────────────────────────────
// ModePikto — Picker, mapped (mode, variant) -> Pikto-Komponente.
// Bei unbekannter Kombi fällt auf seamless-a zurück.
// ────────────────────────────────────────────────────────────────────────
export interface ModePiktoProps extends PiktoProps {
  mode: PiktoMode;
  variant?: PiktoVariant;
}

const MAP: Record<string, (p: PiktoProps) => ReactElement> = {
  'library-a': PiktoLib,
  'fill-a': PiktoFill,
  'seamless-a': Pikto1A,
  'seamless-b': Pikto1B,
  'seamless-c': Pikto1C,
  'quilting-a': Pikto2A,
  'quilting-b': Pikto2B,
  'tile-a': Pikto3A,
  'tile-b': Pikto3B,
};

export function ModePikto({ mode, variant = 'a', className, ...rest }: ModePiktoProps) {
  const Component = MAP[`${mode}-${variant}`] ?? Pikto1A;
  // ``styles.pikto`` wendet das ``prefers-reduced-motion``-Override an
  // (kein eigener Pikto-Style nötig, der Container reicht).
  const wrapperClass = [styles.pikto, className].filter(Boolean).join(' ');
  return <Component className={wrapperClass} {...rest} />;
}

// Re-Exports — Konsumenten können einzelne Piktos direkt importieren,
// wenn sie das brauchen (z. B. für Snapshot-Tests).
export { Pikto1A, Pikto1B, Pikto1C, Pikto2A, Pikto2B, Pikto3A, Pikto3B, PiktoLib, PiktoFill };
