"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import Timeline from "@/components/Timeline";
import SeasonToggle from "@/components/SeasonToggle";
import DayNightToggle from "@/components/DayNightToggle";
import Footer from "@/components/Footer";
import { buildings, buildingMilestone } from "@/data/buildings";
import { colorForTags } from "@/lib/markerColors";
import { TIMELINE_MIN, TIMELINE_MAX, KEY_EVENTS } from "@/data/timeline";

export default function TimelinePage() {
  const [year, setYear] = useState<number>(TIMELINE_MAX);

  const matched = useMemo(
    () => buildings.filter((b) => b.year === year),
    [year]
  );

  // 事件 + 建筑建成记录，按年份排序
  const records = useMemo(() => {
    const rows: Array<{
      year: number;
      text: string;
      kind: "event" | "building";
      color: string;
    }> = [];
    for (const ev of KEY_EVENTS)
      rows.push({ year: ev.year, text: ev.label, kind: "event", color: "#D4537E" });
    for (const b of buildings)
      rows.push({
        year: b.year,
        text: buildingMilestone(b),
        kind: "building",
        color: colorForTags(b.tags),
      });
    // 去重
    const seen = new Set<string>();
    return rows
      .filter((r) =>
        seen.has(`${r.year}-${r.text}`)
          ? false
          : (seen.add(`${r.year}-${r.text}`), true)
      )
      .sort((a, b) => a.year - b.year);
  }, []);

  const eventLines = useMemo(() => {
    const lines = KEY_EVENTS.filter((e) => e.year === year).map((e) => e.label);
    return lines;
  }, [year]);

  return (
    <main
      className="flex min-h-screen w-full flex-col"
      style={{ backgroundColor: "var(--bg-primary)", color: "var(--text-primary)" }}
    >
      <div className="mx-auto w-full max-w-5xl flex-1 px-5 py-8 sm:px-8">
        {/* 顶部导航 */}
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <Link href="/" className="text-xs opacity-60 transition-opacity hover:opacity-100">
            ← 返回校园地图
          </Link>
          <div className="flex items-center gap-2">
            <SeasonToggle />
            <DayNightToggle />
          </div>
        </div>

        {/* 标题 */}
        <header className="mb-8 text-center">
          <p className="text-[11px] tracking-[0.5em]" style={{ color: "var(--accent)" }}>
            HISTORY OF WHU
          </p>
          <h1 className="font-display mt-2 text-3xl font-bold tracking-[0.2em]">
            珞珈时光轴
          </h1>
          <p className="mt-2 text-xs opacity-55">
            从 1893 到 2026，拖动游标回到任何一年
          </p>
        </header>

        {/* 当前年份展示 */}
        <section className="mb-6 rounded-[18px] border-[0.5px] border-black/10 px-6 py-6 text-center dark:border-white/10" style={{ backgroundColor: "var(--bg-secondary)" }}>
          <p className="text-[10px] tracking-[0.4em] opacity-45">当前年份</p>
          <p className="my-1 text-6xl font-bold tabular-nums" style={{ color: "var(--accent)" }}>
            {year}
          </p>
          <p className="mx-auto mt-1 max-w-md text-xs leading-relaxed opacity-70">
            {eventLines.length > 0
              ? eventLines.join(" · ")
              : matched.length > 0
              ? `这一年，${matched.map((m) => m.name).join("、")}落成`
              : "武大的历史仍在书写…"}
          </p>
          {matched.length > 0 && (
            <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
              {matched.map((b) => {
                const c = colorForTags(b.tags);
                return (
                  <Link
                    key={b.id}
                    href={`/buildings/${b.id}`}
                    className="inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-medium transition-transform hover:scale-105"
                    style={{ backgroundColor: `${c}1c`, color: c }}
                  >
                    <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: c }} />
                    {b.name} · {b.style}
                  </Link>
                );
              })}
            </div>
          )}
        </section>

        {/* 时光轴 */}
        <section className="mb-8 rounded-[16px] border-[0.5px] border-black/10 bg-black/[0.03] px-4 py-5 sm:px-8 dark:border-white/10 dark:bg-white/5">
          <Timeline year={year} onYearChange={setYear} />
          <p className="mt-2 text-center text-[10px] opacity-40">
            范围 {TIMELINE_MIN} — {TIMELINE_MAX} · 也可点击轨道上的刻度跳转
          </p>
        </section>

        {/* 完整年表 */}
        <section>
          <h2 className="mb-3 text-sm font-medium tracking-[0.3em] opacity-55">
            完整年表
          </h2>
          <div className="grid gap-1.5 sm:grid-cols-2">
            {records.map((r, i) => {
              const active = r.year === year;
              return (
                <button
                  key={`${r.year}-${r.text}-${i}`}
                  onClick={() => setYear(r.year)}
                  className={`flex items-center gap-3 rounded-[12px] border-[0.5px] px-3.5 py-2.5 text-left transition-all ${
                    active
                      ? "border-current"
                      : "border-black/10 hover:border-black/20 dark:border-white/10 dark:hover:border-white/25"
                  }`}
                  style={{
                    backgroundColor: active ? `${(r.kind === "event" ? "#D4537E" : "#534AB7")}14` : "transparent",
                  }}
                >
                  <span className="w-14 shrink-0 font-bold tabular-nums text-[13px]">
                    {r.year}
                  </span>
                  <span className="flex-1 truncate text-xs opacity-80">{r.text}</span>
                  <span
                    className="h-1.5 w-1.5 shrink-0 rounded-full"
                    style={{
                      backgroundColor:
                        r.kind === "event" ? "var(--accent)" : r.color,
                    }}
                  />
                </button>
              );
            })}
          </div>
        </section>
      </div>

      <Footer />
    </main>
  );
}
