const BAR_HEIGHTS = [35, 65, 90, 50, 80, 40, 95, 60, 75, 45, 85, 55, 70, 38, 88, 52];

export function AudioWaveform({ isActive }) {
  return (
    <div
      className="flex h-14 items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-4"
      aria-label={isActive ? 'Audio capture waveform active' : 'Audio capture waveform paused'}
    >
      {BAR_HEIGHTS.map((height, index) => (
        <span
          key={index}
          className={`w-1.5 rounded-full transition-all duration-300 ${
            isActive ? 'bg-[#0F766E] animate-pulse' : 'bg-slate-300'
          }`}
          style={{
            height: isActive ? `${height}%` : '20%',
            animationDelay: isActive ? `${(index % 5) * 120}ms` : '0ms',
          }}
        />
      ))}
    </div>
  );
}
