"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import SeasonToggle from "@/components/SeasonToggle";
import DayNightToggle from "@/components/DayNightToggle";

const Experience = dynamic(() => import("@/components/campus3d/Experience"), {
  ssr: false,
  loading: () => (
    <div className="flex h-full w-full items-center justify-center">
      <p className="rounded-xl bg-white/85 px-4 py-3 text-[13px] text-black/60 shadow-lg dark:bg-[#131a30]/85 dark:text-white/70">
        正在加载 3D 校园模型…
      </p>
    </div>
  ),
});

export default function Model3DPage() {
  return (
    <main className="flex h-[100dvh] w-full flex-col overflow-hidden">
      <header
        className="relative z-[600] flex shrink-0 items-center gap-3 border-b border-black/5 px-4 py-2 backdrop-blur-xl dark:border-white/10"
        style={{ backgroundColor: "color-mix(in srgb, var(--bg-primary) 88%, transparent)" }}
      >
        <div className="flex items-center gap-2">
          <span className="flex h-8 w-8 items-center justify-center rounded-xl text-white shadow-xs" style={{ background: "linear-gradient(135deg,#D4537E,#534AB7)" }}>珞</span>
          <div className="leading-tight">
            <p className="font-display text-[15px] font-bold tracking-[0.16em]">珞珈时光 · 3D 校园</p>
            <p className="hidden text-[9px] tracking-[0.28em] text-black/40 sm:block dark:text-white/45">
              示意级三维模型（非测绘）
            </p>
          </div>
        </div>
        <div className="ml-auto flex items-center gap-2">
          <SeasonToggle />
          <DayNightToggle />
          <Link href="/" className="rounded-full border border-black/10 bg-white/50 px-3 py-1 text-[11px] text-black/60 backdrop-blur transition-colors hover:bg-white/85 dark:border-white/15 dark:bg-white/5 dark:text-white/70">
            真实地图
          </Link>
        </div>
      </header>
      <div className="relative min-h-0 flex-1">
        <Experience />
        <div className="pointer-events-none absolute bottom-2 left-2 z-10 hidden max-w-[300px] rounded-xl bg-white/70 px-2.5 py-1.5 text-[10px] leading-relaxed text-black/45 backdrop-blur sm:block dark:bg-[#131a30]/70 dark:text-white/45">
          示意级 3D · 真实经纬度布局 · 想定位准确请用「真实地图」
        </div>
      </div>
    </main>
  );
}
