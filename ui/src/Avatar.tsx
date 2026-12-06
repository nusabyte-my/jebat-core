import type { AgentState } from "./mock";

/**
 * Wayang warrior avatar. Renders the medallion as inline SVG so states can be
 * driven by a class, matching assets/avatar.svg. A custom uploaded avatar
 * (data URL) replaces the glyph.
 */
export function Avatar(props: { state?: AgentState; size?: number; src?: string }) {
  const size = () => props.size ?? 40;
  if (props.src) {
    return (
      <img
        class="jebat-avatar-img"
        src={props.src}
        width={size()}
        height={size()}
        style={{ width: `${size()}px`, height: `${size()}px` }}
        alt="agent avatar"
      />
    );
  }
  return (
    <svg
      class={`jebat-avatar is-${props.state ?? "idle"}`}
      width={size()}
      height={size()}
      viewBox="0 0 256 256"
      role="img"
      aria-label={`JEBAT ${props.state ?? "idle"}`}
    >
      <circle class="ring" cx="128" cy="128" r="118" />
      <circle class="ring glow" cx="128" cy="128" r="118" stroke-width="5" />
      <g class="breath">
        <path
          class="bronze"
          fill-rule="evenodd"
          d="M136 44 C164 48 180 70 176 96 C172 122 163 144 151 160 L146 192 L114 192
             C112 180 114 171 119 163 L109 158 L119 150 L109 142 L121 132
             L82 121 L109 106 L115 90 C111 72 119 54 136 44 Z
             M120 92 l12 10 -12 10 -12 -10 Z"
        />
        <path class="bronze" d="M136 44 L152 28 L160 50 Z" />
        <path class="bronze" d="M114 192 L146 192 C158 204 165 218 168 230 L98 230 C102 217 107 204 114 192 Z" />
      </g>
      <g class="keris">
        <path
          class="bronze"
          d="M92 150 C82 162 100 172 90 186 C80 200 98 210 88 224
             C84 230 82 234 82 238 L102 238 C102 232 100 228 96 224
             C106 210 88 200 98 186 C108 172 90 162 100 150 Z"
        />
        <path class="bronze" d="M80 142 L112 142 L106 152 L86 152 Z" />
        <rect class="bronze" x="92" y="130" width="8" height="14" rx="2" />
        <path class="bronze diamond" d="M96 112 l10 10 -10 10 -10 -10 Z" />
      </g>
      <path class="crack" d="M104 78l16 20-8 12 20 16-6 14 18 12" />
    </svg>
  );
}
