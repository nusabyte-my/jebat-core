import type { AgentState } from "./mock";

/**
 * Agent avatar.
 *
 * Two drawings, because one drawing cannot be right at 22px and at 64px:
 * - below 32px: a compact keris-diamond mark - the state reads from shape and
 *   color, not from a mini illustration that dissolves at rail size;
 * - 32px and up: the wayang warrior medallion.
 *
 * State is semantic in both: waiting turns amber and dashed, error turns red
 * and cracks, acting fills the diamond, thinking spins an arc. Motion is an
 * enhancement, never the only difference - with reduced motion the states are
 * still distinguishable.
 *
 * Decorative by default (`aria-hidden`): in the rail and the thread the name
 * sits right next to it. Pass `label` where the avatar is the only cue.
 */

const COMPACT_BELOW = 32;

export function Avatar(props: {
  state?: AgentState;
  size?: number;
  src?: string;
  /** Accessible name; omit for decorative use. */
  label?: string;
}) {
  const size = () => props.size ?? 40;
  const state = () => props.state ?? "idle";
  const compact = () => size() < COMPACT_BELOW;
  const a11y = (): { role?: "img"; "aria-label"?: string; "aria-hidden"?: "true" } =>
    props.label
      ? { role: "img", "aria-label": `${props.label} · ${state()}` }
      : { "aria-hidden": "true" };

  // An uploaded image keeps its state: the ring and dot overlay it instead of
  // the state being thrown away by an early return.
  if (props.src) {
    return (
      <span
        class={`jebat-avatar-wrap is-${state()}`}
        style={{ width: `${size()}px`, height: `${size()}px` }}
        {...a11y()}
      >
        <img
          class="jebat-avatar-img"
          src={props.src}
          width={size()}
          height={size()}
          style={{ width: `${size()}px`, height: `${size()}px` }}
          alt=""
        />
      </span>
    );
  }

  return (
    <svg
      class={`jebat-avatar is-${state()} ${compact() ? "is-compact" : "is-full"}`}
      width={size()}
      height={size()}
      viewBox={compact() ? "0 0 48 48" : "0 0 256 256"}
      {...a11y()}
    >
      {compact() ? (
        /* One mark: ring + keris diamond + the state's own signal. */
        <>
          <circle class="mark-ring" cx="24" cy="24" r="21" />
          <path class="mark-diamond" d="M24 12 L34 24 L24 36 L14 24 Z" />
          <circle class="mark-dot" cx="24" cy="24" r="4" />
          <path class="mark-arc" d="M24 3 A21 21 0 0 1 45 24" />
          <circle class="mark-glint" cx="38" cy="10" r="2.4" />
          <path class="mark-crack" d="M15 18 L25 26 L20 30 L31 34" />
        </>
      ) : (
        <>
          <circle class="ring" cx="128" cy="128" r="116" />
          <circle class="ring glow" cx="128" cy="128" r="116" />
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
        </>
      )}
    </svg>
  );
}
