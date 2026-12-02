// Header of the home: the "N" mark and the name on the left (logo placeholder, as the person asked), a small grey
// note on the right that says what is fake.
export function HomeHeader({ note }: { note: string }) {
  return (
    <header className="pointer-events-none absolute inset-x-0 top-0 z-10 flex items-start justify-between px-[57px] pt-[26px]">
      <div className="pointer-events-auto flex items-center gap-2.5">
        <span
          aria-hidden
          className="flex h-[24px] w-[24px] items-center justify-center rounded-[6px] border border-white/25 text-[13px] font-semibold leading-none text-white"
        >
          N
        </span>
        <span className="text-[20px] font-medium leading-none tracking-[-0.01em] text-[var(--h-text)]">nivo</span>
      </div>
      <p className="mt-[3px] max-w-[460px] text-right text-[12.5px] leading-[16px] text-[var(--h-muted)]">{note}</p>
    </header>
  );
}
