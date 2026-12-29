import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { buildings } from "@/data/buildings";
import { colorForTags } from "@/lib/markerColors";
import Footer from "@/components/Footer";

interface PageProps {
  params: Promise<{ id: string }>;
}

export function generateStaticParams() {
  return buildings.map((b) => ({ id: b.id }));
}

export async function generateMetadata({
  params,
}: PageProps): Promise<Metadata> {
  const { id } = await params;
  const building = buildings.find((b) => b.id === id);
  if (!building) return { title: "未找到该建筑" };
  return {
    title: building.name,
    description: `${building.name}（${building.year} · ${building.style}）——${building.description}`,
  };
}

export default async function BuildingDetailPage({ params }: PageProps) {
  const { id } = await params;
  const building = buildings.find((b) => b.id === id);
  if (!building) notFound();

  const color = colorForTags(building.tags);
  const others = buildings.filter((b) => b.id !== building.id);

  return (
    <main
      className="flex min-h-screen w-full flex-col"
      style={{ backgroundColor: "var(--bg-primary)", color: "var(--text-primary)" }}
    >
      <div className="mx-auto w-full max-w-4xl flex-1 px-5 py-8 sm:px-8">
        {/* 顶部导航 */}
        <div className="mb-8 flex items-center justify-between">
          <Link
            href="/"
            className="text-xs opacity-60 transition-opacity hover:opacity-100"
          >
            ← 返回校园地图
          </Link>
          <p className="text-xs tracking-[0.3em] opacity-50">珞珈时光 · WHU</p>
        </div>

        {/* 主视觉 */}
        <div className="overflow-hidden rounded-[20px] border-[0.5px] border-black/10 shadow-xs dark:border-white/10">
          <div
            className="relative flex h-52 items-center justify-center sm:h-64"
            style={{
              background: `linear-gradient(150deg, ${color} 0%, ${color}aa 55%, ${color}66 100%)`,
            }}
          >
            <span className="select-none text-[96px] font-semibold text-white/90 drop-shadow-xs">
              {building.name.slice(0, 1)}
            </span>
            <span className="absolute bottom-3 right-4 text-[10px] tracking-[0.4em] text-white/80">
              插画建筑 · 非实拍
            </span>
          </div>

          <div
            className="p-6 sm:p-8"
            style={{ backgroundColor: "var(--bg-secondary)" }}
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h1 className="font-display text-3xl font-bold tracking-wide">
                {building.name}
              </h1>
              <p className="text-sm opacity-60">
                {building.year} 年 · {building.style}
              </p>
            </div>

            <div className="mt-3 flex flex-wrap gap-1.5">
              {building.tags.map((tag) => (
                <span
                  key={tag}
                  className="rounded-full px-2.5 py-0.5 text-[11px]"
                  style={{ backgroundColor: `${color}1c`, color }}
                >
                  {tag}
                </span>
              ))}
            </div>

            <p className="mt-5 max-w-2xl text-[15px] leading-7 opacity-85">
              {building.description}。{building.name}始建于 {building.year} 年，是
              {building.style}风格的典范。多年以来，它静静伫立在珞珈山间，四季流转，
              见证着一代代武大人的青春印记。点击返回地图，可以把它放在四季与日夜的光影中欣赏，
              或在时光轴上回到它落成的那一年。
            </p>

            {/* 位置信息 */}
            <div className="mt-6 flex items-center gap-2 rounded-[12px] border-[0.5px] border-black/10 bg-black/[0.02] px-4 py-3 text-[11px] opacity-60 dark:border-white/10 dark:bg-white/5">
              <span aria-hidden>📍</span>
              文理学部 · 插画地图坐标（经度 {building.lon.toFixed(5)}°，纬度{" "}
              {building.lat.toFixed(5)}°，WGS84）
            </div>
          </div>
        </div>

        {/* 其他建筑 */}
        <section className="mt-10">
          <h2 className="mb-4 text-sm font-medium tracking-[0.3em] opacity-55">
            继续探索
          </h2>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            {others.map((b) => {
              const c = colorForTags(b.tags);
              return (
                <Link
                  key={b.id}
                  href={`/buildings/${b.id}`}
                  className="group flex flex-col gap-2 rounded-[14px] border-[0.5px] border-black/10 p-3 transition-all hover:-translate-y-0.5 hover:shadow-md dark:border-white/10"
                  style={{ backgroundColor: "var(--bg-secondary)" }}
                >
                  <div
                    className="flex h-16 items-center justify-center rounded-[10px]"
                    style={{
                      background: `linear-gradient(140deg, ${c}33, ${c}0f)`,
                    }}
                  >
                    <span className="text-2xl font-semibold" style={{ color: `${c}aa` }}>
                      {b.name.slice(0, 1)}
                    </span>
                  </div>
                  <div>
                    <p className="text-[13px] font-semibold leading-tight">
                      {b.name}
                    </p>
                    <p className="mt-0.5 text-[10px] opacity-50">
                      {b.year} · {b.style}
                    </p>
                  </div>
                </Link>
              );
            })}
          </div>
        </section>
      </div>

      <Footer />
    </main>
  );
}
