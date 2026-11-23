// Figma spinner asset (wireframes 0.5 / 1.1 / 1.4), rotated with CSS.
// Decorative: the screen's heading and text say what is happening.
export function Spinner({ size = 40 }: { size?: number }) {
  return (
    <img
      src="/images/spinner.svg"
      alt=""
      aria-hidden="true"
      width={size}
      height={size}
      className="animate-spin motion-reduce:animate-none"
      style={{ width: size, height: size }}
    />
  );
}
