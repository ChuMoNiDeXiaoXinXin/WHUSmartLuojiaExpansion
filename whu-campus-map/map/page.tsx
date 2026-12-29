"use client";

import { useState } from "react";
import Link from "next/link";
import CampusMap from "@/components/OnlineMap";
import SeasonToggle from "@/components/SeasonToggle";
import DayNightToggle from "@/components/DayNightToggle";
import Timeline, { TIMELINE_MAX } from "@/components/Timeline";
import StorySection from "@/components/StorySection";
import Footer from "@/components/Footer";
import { buildings } from "@/data/buildings";
import { CATS, type CatKey } from "@/data/poi";

const QUICK: Array<{ name: string; hint: string; href: string }> = [
  { name: "老斋舍 · 樱花城堡", hint: "1931 · 登百步梯到樱顶", href: "/buildings/laozhaiShe" },
  { name: "老图书馆", hint: "樱顶之上的民国重檐", href: "/buildings/oldLibrary" },
  { name: "凌波门", hint: "东湖日出 & 天然泳池", href: "/buildings/lingBoMen" },
  { name: "万林艺术博物馆", hint: "山脚卧石 · 常设展", href: "/buildings/wanLinMuseum" },
];
const TIPS: Array<{ icon: string; t: string }> = [
  { icon: "🚇", t: "地铁 2 号线：广埠屯站（近信息/珞喻路）、街道口站（近珞珈门西侧）" },
  { icon: "🚌", t: "进校请留意：文澜门/珞珈门/科技门等人车分时段通行，游客建议从正门牌坊入" },
  { icon: "🌸", t: "樱花季（约 3 月中下旬）需预约入校；看樱优先走樱花大道→樱顶动线" },
];

export default function MapPage() {
  const [year, setYear] = useState(TIMELINE_MAX);
  return (
    <main className="w-full">
      <header className="sticky top-0 z-50 border-b-[0.5px] border-black/10 backdrop-blur-xl dark:border-white/10"
        style={{ backgroundColor: "color-mix(in srgb, var(--bg-primary) 85%, transparent)" }}>
        <div className="mx-auto flex max-w-[1500px] items-center gap-3 px-4 py-2.5 sm:px-6">
          <Link href="/" className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-xl text-white shadow-xs" style={{ background: "linear-gradient(135deg,#D4537E,#534AB7)" }}>珞</span>
            <div className="leading-tight">
              <p className="font-display text-[15px] font-bold tracking-[0.14em]">武大校园通 · 2D 平面导览</p>
              <p className="text-[9px] tracking-[0.3em] text-black/40 dark:text-white/45">返回 3D 校园模型 ↗</p>
            </div>
          </Link>
          <div className="ml-auto flex items-center gap-2">
            <SeasonToggle />
            <DayNightToggle />
            <Link href="/timeline" className="hidden rounded-full border border-black/10 bg-white/50 px-3 py-1 text-[11px] text-black/60 backdrop-blur hover:bg-white/85 sm:inline-block dark:border-white/15 dark:bg-white/5 dark:text-white/70">
              时光轴
            </Link>
          </div>
        </div>
      </header>

      <section className="mx-auto grid w-full max-w-[1500px] gap-5 px-4 py-5 sm:px-6 lg:grid-cols-[296px_minmax(0,1fr)] lg:items-start">
        <aside className="flex flex-col gap-4">
          <div className="rounded-2xl border border-black/10 bg-white/60 p-3.5 backdrop-blur dark:border-white/10 dark:bg-white/5">
            <p className="mb-2 text-[10.5px] font-bold tracking-[0.3em] text-black/45 dark:text-white/50">图 例 · 图层颜色</p>
            <div className="grid grid-cols-2 gap-x-2 gap-y-1.5">
              {(Object.keys(CATS) as CatKey[]).map((k) => (
                <div key={k} className="flex items-center gap-1.5 text-[10px] text-black/60 dark:text-white/70">
                  <span className="flex h-4 w-4 items-center justify-center rounded-full text-[8px] text-white" style={{ backgroundColor: CATS[k].color }}>{CATS[k].glyph}</span>
                  {CATS[k].label}
                </div>
              ))}
            </div>
          </div>
          <div className="rounded-2xl border border-black/10 bg-white/60 p-3.5 backdrop-blur dark:border-white/10 dark:bg-white/5">
            <p className="mb-2 text-[10.5px] font-bold tracking-[0.3em] text-black/45 dark:text-white/50">热 门 · 必打卡</p>
            <div className="flex flex-col gap-1.5">
              {QUICK.map((q) => (
                <Link key={q.name} href={q.href} className="rounded-xl border border-black/5 bg-white/70 px-2.5 py-2 transition-all hover:-translate-y-px hover:shadow-md dark:border-white/10 dark:bg-white/5">
                  <p className="text-[12px] font-semibold text-black/75 hover:text-[#534AB7] dark:text-white/80">{q.name}</p>
                  <p className="text-[9.5px] text-black/40 dark:text-white/40">{q.hint}</p>
                </Link>
              ))}
            </div>
          </div>
          <div className="rounded-2xl border border-black/10 bg-white/60 p-3.5 backdrop-blur dark:border-white/10 dark:bg-white/5">
            <p className="mb-2 text-[10.5px] font-bold tracking-[0.3em] text-black/45 dark:text-white/50">出 行 · 小贴士</p>
            <ul className="flex flex-col gap-2">
              {TIPS.map((t, i) => (
                <li key={i} className="flex gap-2 text-[10.5px] leading-snug text-black/60 dark:text-white/65">
                  <span className="shrink-0">{t.icon}</span><span>{t.t}</span>
                </li>
              ))}
            </ul>
          </div>
        </aside>

        <div>
          <div className="relative h-[74vh] min-h-[540px] w-full">
            <CampusMap />
          </div>
          <p className="mt-2 text-center text-[9.5px] text-black/35 dark:text-white/35">
            真实在线地图底图 · POI 依真实经纬度标注 · 需联网加载
          </p>
        </div>
      </section>

      <section className="mx-auto mb-10 w-full max-w-[1500px] px-4 sm:px-6">
        <div className="rounded-2xl border border-black/10 bg-black/[0.02] px-3 py-4 dark:border-white/10 dark:bg-white/5 sm:px-6">
          <p className="font-display mb-1 text-center text-xs font-semibold tracking-[0.35em] opacity-60">珞珈时光轴 · 1893 — 2026</p>
          <Timeline year={year} onYearChange={setYear} />
        </div>
      </section>

      <section id="stories" className="mx-auto mb-6 w-full max-w-[1000px] scroll-mt-20 px-4 sm:px-6">
        <p className="font-display mb-4 text-center text-xs tracking-[0.5em] opacity-45">—— 珞 珈 故 事 ——</p>
        <div className="flex flex-col gap-24">
          {buildings.map((b, i) => (
            <StorySection key={b.id} building={b} index={i} />
          ))}
        </div>
      </section>

      <Footer />
    </main>
  );
}
