"use client";

import Link from "next/link";
import SeasonToggle from "@/components/SeasonToggle";
import DayNightToggle from "@/components/DayNightToggle";
import OnlineMap from "@/components/OnlineMap";

export default function Home() {
  return (
    <main className="flex h-[100dvh] w-full flex-col overflow-hidden">
      <header
        className="relative z-[600] flex shrink-0 items-center gap-3 border-b border-black/5 px-4 py-2 backdrop-blur-xl dark:border-white/10"
        style={{ backgroundColor: "color-mix(in srgb, var(--bg-primary) 90%, transparent)" }}
      >
        <div className="flex items-center gap-2">
          <span className="flex h-8 w-8 items-center justify-center rounded-xl text-white shadow-xs" style={{ background: "linear-gradient(135deg,#D4537E,#534AB7)" }}>珞</span>
          <div className="leading-tight">
            <p className="font-display text-[15px] font-bold tracking-[0.16em]">武汉大学校园通</p>
            <p className="hidden text-[9px] tracking-[0.28em] text-black/40 sm:block dark:text-white/45">
              真实在线地图 · 全校完整点位
            </p>
          </div>
        </div>
        <div className="ml-auto flex items-center gap-2">
          <SeasonToggle />
          <DayNightToggle />
          <Link href="/3d" className="rounded-full border border-black/10 bg-white/50 px-3 py-1 text-[11px] text-black/60 backdrop-blur transition-colors hover:bg-white/85 dark:border-white/15 dark:bg-white/5 dark:text-white/70">
            3D 校园模型
          </Link>
        </div>
      </header>

      <div className="relative min-h-0 flex-1">
        <OnlineMap />
        <p className="pointer-events-none absolute bottom-1 left-3 z-[400] text-[9px] text-black/30 dark:text-white/25">
          底图来自在线地图服务（加载需联网）· POI 依真实经纬度标注 · 具体通行/开放以现场与官方为准
        </p>
      </div>
    </main>
  );
}
