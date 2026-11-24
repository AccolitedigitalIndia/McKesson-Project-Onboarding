// Header for screens before sign-in (Figma 1:2061): the McKesson logo on the
// page background, 72px tall, 80px from the left on desktop.
export function UnauthHeader() {
  return (
    <header className="relative flex h-[72px] shrink-0 items-center px-6 lg:px-20">
      <img
        src="/mckesson-logo.svg"
        alt="McKesson"
        width={160}
        height={22}
        className="h-[22px] w-[160px]"
      />
    </header>
  );
}
